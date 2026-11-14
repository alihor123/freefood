"""Отправка ожидающих уведомлений в Telegram.

Задача запускается планировщиком раз в минуту. Событие отправляется только
если правило ещё существует, активно и порог выполняется, иначе cancelled.
Временная ошибка переносит попытку по графику RETRY_DELAYS, постоянная
сразу даёт failed. События одного правила категории, готовые к отправке
в одном проходе, уходят одним сообщением.
"""

import asyncio
import html
import logging
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    ClientDecodeError,
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramMigrateToChat,
    TelegramRetryAfter,
)
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    WebAppInfo,
)
from aiohttp_socks import ProxyConnectionError, ProxyError, ProxyTimeoutError
from sqlalchemy import and_, or_, select, update

from app.auth.models import User
from app.catalog.models import AppCategory as Category, Product, ProductOffer, StoreLocation
from app.config import settings
from app.database import AsyncSessionLocal, utc_now
from app.favorites.models import FavoriteLocation
from app.notifications.models import Notification
from app.notifications.service import rule_matches
from app.tracking.models import TrackingRule


logger = logging.getLogger(__name__)

# Паузы между попытками, после последней попытки повторяются раз в час.
RETRY_DELAYS = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15)]
HOURLY_RETRY = timedelta(hours=1)
MAX_AGE = timedelta(hours=24)
BATCH_SIZE = 100
# Telegram разрешает боту около 30 сообщений в секунду.
SEND_DELAY_SECONDS = 0.05
CLAIM_TIMEOUT = timedelta(minutes=5)


class TemporaryError(Exception):
    """Сбой, после которого стоит попробовать ещё раз."""

    def __init__(self, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class PermanentError(Exception):
    """Сбой, который повтор не исправит: бот заблокирован или чата нет."""


def next_attempt_at(created_at: datetime, now: datetime) -> datetime:
    """Время следующей попытки по графику от создания события.

    Счётчика попыток в таблице нет, поэтому график отсчитывается от created_at:
    1, 6 и 21 минута после создания, дальше каждый час.
    """
    attempt_at = created_at
    for delay in RETRY_DELAYS:
        attempt_at += delay
        if attempt_at > now:
            return attempt_at
    while attempt_at <= now:
        attempt_at += HOURLY_RETRY
    return attempt_at


def _percent_label(percent: Decimal | str) -> str:
    return f"{Decimal(percent).normalize():f}"


def format_message(notification: Notification) -> str:
    """Текст сообщения в HTML-разметке Telegram."""
    discount = _percent_label(notification.discount_percent)
    product_name = html.escape(notification.product_name)
    return (
        f"🔥 Скидка {discount}%\n<b>{product_name}</b>\n\n"
        "Откройте приложение, чтобы посмотреть подробности"
    )


def format_category_message(category_name: str) -> str:
    """Короткое сообщение о скидках в отслеживаемой категории."""
    return (
        f"🔥 Скидки в категории <b>{html.escape(category_name)}</b>\n\n"
        "Откройте приложение, чтобы посмотреть подробности"
    )


async def send_message(
    bot: Bot, chat_id: int, text: str, product_id: int | None = None, notification_id: int | None = None
) -> None:
    """Отправляет уведомление через aiogram и различает ошибки доставки."""
    keyboard = None
    if settings.TELEGRAM_MINI_APP_URL is not None:
        parts = urlsplit(str(settings.TELEGRAM_MINI_APP_URL))
        base_path = parts.path.rstrip("/")
        path = (
            f"{base_path}/products/{product_id}"
            if product_id is not None
            else f"{base_path}/notifications"
        )
        query = list(parse_qsl(parts.query, keep_blank_values=True))
        if product_id is not None and notification_id is not None:
            query.append(("notification", str(notification_id)))
        app_url = urlunsplit((parts.scheme, parts.netloc, path, urlencode(query), parts.fragment))
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Подробнее",
                        web_app=WebAppInfo(url=app_url),
                    )
                ]
            ]
        )

    try:
        await bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode=ParseMode.HTML,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
            reply_markup=keyboard,
            request_timeout=10,
        )
    except TelegramRetryAfter as exc:
        raise TemporaryError(
            "Telegram ограничил частоту отправки", exc.retry_after
        ) from None
    except (TelegramBadRequest, TelegramForbiddenError, TelegramMigrateToChat) as exc:
        raise PermanentError(type(exc).__name__) from None
    except (
        TelegramAPIError,
        ClientDecodeError,
        ProxyConnectionError,
        ProxyError,
        ProxyTimeoutError,
        OSError,
    ) as exc:
        # Сообщение сетевой ошибки может содержать URL с токеном.
        raise TemporaryError(type(exc).__name__) from None


def _vk_app_url(product_id: int | None, notification_id: int | None) -> str | None:
    base_url = getattr(settings, "VK_MINI_APP_URL", None) or settings.TELEGRAM_MINI_APP_URL
    if base_url is None:
        return None
    parts = urlsplit(str(base_url))
    route = f"/products/{product_id}" if product_id is not None else "/notifications"
    query = [("notification_id", str(notification_id))] if product_id is not None and notification_id is not None else []
    fragment = f"/{route.lstrip('/')}"
    if query:
        fragment += "?" + urlencode(query)
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), parts.query, fragment))


async def send_vk_message(api, user_id: int, text: str, product_id: int | None = None, notification_id: int | None = None) -> None:
    """Отправляет обычный текст в VK с кнопкой перехода в приложение."""
    import json

    app_hash = f"/{'products/' + str(product_id) if product_id is not None else 'notifications'}"
    if product_id is not None and notification_id is not None:
        app_hash += f"?notification_id={notification_id}"
    keyboard = json.dumps({"inline": True, "buttons": [[{
        "action": {
            "type": "open_app",
            "label": "Подробнее",
            "app_id": settings.VK_APP_ID,
            "owner_id": -settings.VK_GROUP_ID,
            "hash": app_hash,
        },
        "color": "primary",
    }]]}, ensure_ascii=False)
    try:
        await api.messages.send(user_id=user_id, random_id=notification_id or 0, message=text, keyboard=keyboard)
    except Exception as exc:
        error = getattr(exc, "error", None)
        code = (
            getattr(exc, "code", None)
            or getattr(exc, "error_code", None)
            or getattr(error, "error_code", None)
            or getattr(error, "code", None)
        )
        if code in {5, 7, 9, 15, 18, 30, 103, 900, 901}:
            raise PermanentError(f"VK API error {code}") from None
        if code in {6, 10} or getattr(exc, "status", None) == 429:
            raise TemporaryError("VK ограничил частоту отправки", 60) from None
        raise TemporaryError(type(exc).__name__) from None


def _skip_reason(
    notification: Notification, rule: TrackingRule | None, product: Product | None
) -> str | None:
    """Почему событие больше не нужно отправлять, или None, если нужно."""
    if rule is None:
        return "правило удалено"
    if not rule.is_active:
        return "правило выключено"
    if notification.offers is not None:
        return None
    if not rule_matches(rule, notification.discount_percent):
        return "скидка ниже нового порога"
    if (
        product is not None
        and product.discount_percent != notification.discount_percent
    ):
        # О новой скидке, если она подходит, создано своё событие.
        return "скидка уже изменилась"
    if product is None or product.in_stock is not True:
        return "товара нет в наличии"
    return None


def _status_update(
    notification_id: int,
    claim: datetime,
    status: str,
    attempt_at: datetime | None = None,
    offers: list[dict] | None = None,
):
    values = {"status": status, "next_attempt_at": attempt_at, "claimed_at": None}
    if offers is not None:
        values["offers"] = offers
        cheapest_offer = min(offers, key=lambda offer: offer["price_kopecks"])
        values["price_kopecks"] = cheapest_offer["price_kopecks"]
        values["previous_price_kopecks"] = cheapest_offer.get("previous_price_kopecks")
        values["discount_percent"] = max(
            Decimal(offer["discount_percent"]) for offer in offers
        )
    return (
        update(Notification)
        .where(Notification.id == notification_id, Notification.claimed_at == claim)
        .values(**values)
    )


async def _set_status(notification_id: int, claim: datetime, status: str) -> None:
    """Записывает итог для события, отменённого до отправки."""
    async with AsyncSessionLocal() as db:
        await db.execute(_status_update(notification_id, claim, status))
        await db.commit()


async def _current_offers(notification: Notification, rule: TrackingRule) -> list[dict]:
    snapshots = {
        offer["location_id"]: offer for offer in (notification.offers or [])
    }
    fresh_since = utc_now() - timedelta(
        hours=settings.tracked_offer_max_age_hours
    )
    async with AsyncSessionLocal() as db:
        query = (
            select(ProductOffer, StoreLocation.address, StoreLocation.id)
            .join(StoreLocation, StoreLocation.id == ProductOffer.location_id)
            .join(
                FavoriteLocation,
                (FavoriteLocation.location_id == StoreLocation.id)
                & (FavoriteLocation.user_id == notification.user_id),
            )
            .where(
                ProductOffer.product_id == notification.product_id,
                ProductOffer.in_stock.is_(True),
                ProductOffer.last_checked >= fresh_since,
                ProductOffer.current_price_kopecks.is_not(None),
                StoreLocation.is_active,
            )
        )
        if notification.city_id is not None:
            query = query.where(StoreLocation.city_id == notification.city_id)
        if snapshots:
            query = query.where(ProductOffer.location_id.in_(snapshots))
        current = await db.execute(query)
        valid = {}
        for offer, address, location_id in current:
            snapshot = snapshots.get(location_id)
            if (
                rule_matches(rule, offer.discount_percent)
                and (
                    snapshot is None
                    or offer.discount_percent == Decimal(snapshot["discount_percent"])
                )
            ):
                valid[location_id] = {
                    **(snapshot or {}),
                    "location_id": location_id,
                    "address": address,
                    "price_kopecks": offer.current_price_kopecks,
                    "previous_price_kopecks": offer.previous_price_kopecks,
                    "discount_percent": str(offer.discount_percent),
                }
    return [valid[location_id] for location_id in snapshots if location_id in valid] if snapshots else list(valid.values())


@dataclass
class ReadyNotification:
    """Захваченное событие, прошедшее проверки перед отправкой."""

    notification: Notification
    claim: datetime
    telegram_id: int
    platform: str
    # Название категории, если событие создано правилом категории.
    category_name: str | None
    offers: list[dict] | None


def _ready_at(now: datetime):
    """Условие для готового события, включая истёкший захват."""
    return and_(
        Notification.status.in_(("pending", "sending")),
        Notification.next_attempt_at <= now,
        or_(
            Notification.claimed_at.is_(None),
            Notification.claimed_at <= now - CLAIM_TIMEOUT,
        ),
    )


async def _claim_group(scope, now: datetime, claim: datetime):
    """Атомарно захватывает весь готовый список одной категории или один товар."""
    async with AsyncSessionLocal() as db:
        claimed = await db.execute(
            update(Notification)
            .where(scope, _ready_at(now))
            .values(status="sending", claimed_at=claim)
        )
        if not claimed.rowcount:
            return []
        rows = (
            await db.execute(
                select(
                    Notification,
                    User.external_id,
                    User.notifications_enabled,
                    User.platform,
                    User.city_id,
                    User.onboarding_completed,
                    TrackingRule,
                    Product,
                    Category.name,
                )
                .join(User, User.id == Notification.user_id)
                .outerjoin(TrackingRule, TrackingRule.id == Notification.rule_id)
                .outerjoin(Product, Product.id == Notification.product_id)
                .outerjoin(Category, Category.id == TrackingRule.category_id)
                .where(scope, Notification.claimed_at == claim)
                .order_by(Notification.id)
            )
        ).all()
        await db.commit()
        return rows


async def _check_notification(
    row, claim: datetime, stats: Counter
) -> ReadyNotification | None:
    """Проверяет захваченное событие и отменяет его, если скидка устарела."""
    (
        notification,
        telegram_id,
        notifications_enabled,
        platform,
        city_id,
        onboarding_completed,
        rule,
        product,
        category_name,
    ) = row
    if not notifications_enabled:
        logger.info(
            "Уведомление %s отменено: пользователь отключил уведомления",
            notification.id,
        )
        await _set_status(notification.id, claim, "cancelled")
        stats["cancelled"] += 1
        return None
    if not onboarding_completed:
        await _set_status(notification.id, claim, "cancelled")
        stats["cancelled"] += 1
        return None
    reason = _skip_reason(notification, rule, product)
    if notification.city_id is not None and notification.city_id != city_id:
        reason = "пользователь сменил город"
    offers = None
    if reason is None:
        offers = await _current_offers(notification, rule)
        if not offers:
            reason = "подтверждённых предложений больше нет"
        else:
            notification.offers = offers
            notification.discount_percent = max(
                Decimal(offer["discount_percent"]) for offer in offers
            )
    if reason is not None:
        logger.info("Уведомление %s отменено: %s", notification.id, reason)
        await _set_status(notification.id, claim, "cancelled")
        stats["cancelled"] += 1
        return None
    if claim - notification.created_at >= MAX_AGE:
        logger.warning("Уведомление %s не доставлено за сутки", notification.id)
        await _set_status(notification.id, claim, "failed")
        stats["failed"] += 1
        return None

    # Скидки по точкам требуют повторной проверки, пользователь мог
    # выключить уведомления пока выполнялся запрос к каталогу.
    async with AsyncSessionLocal() as db:
        current_user = (
            await db.execute(
                select(
                    User.notifications_enabled,
                    User.city_id,
                    User.onboarding_completed,
                ).where(User.id == notification.user_id)
            )
        ).one_or_none()
    if (
        current_user is None
        or not current_user[0]
        or not current_user[2]
        or (
            notification.city_id is not None and notification.city_id != current_user[1]
        )
    ):
        await _set_status(notification.id, claim, "cancelled")
        stats["cancelled"] += 1
        return None

    return ReadyNotification(
        notification=notification,
        claim=claim,
        telegram_id=telegram_id,
        platform=platform,
        category_name=category_name,
        offers=offers,
    )


async def _send_group(
    bot: Bot | None, group: list[ReadyNotification], stats: Counter, vk_api=None
) -> None:
    """Отправляет одно сообщение и ставит общий итог всем его событиям."""
    first = group[0]
    if first.category_name is not None:
        text = f"🔥 Скидки в категории {first.category_name}\n\nОткройте приложение, чтобы посмотреть подробности" if first.platform == "vk" else format_category_message(first.category_name)
    else:
        text = f"🔥 Скидка {_percent_label(first.notification.discount_percent)}%\n{first.notification.product_name}\n\nОткройте приложение, чтобы посмотреть подробности" if first.platform == "vk" else format_message(first.notification)
    ids = ", ".join(str(item.notification.id) for item in group)
    attempt_at = None
    try:
        sender = send_vk_message if first.platform == "vk" else send_message
        if first.platform == "vk":
            await sender(
                vk_api, first.telegram_id, text,
                product_id=first.notification.product_id if first.category_name is None else None,
                notification_id=first.notification.id,
            )
        else:
            await sender(
                bot, first.telegram_id, text,
                product_id=first.notification.product_id if first.category_name is None else None,
                notification_id=first.notification.id if first.category_name is None else None,
            )
    except PermanentError as exc:
        logger.warning("Уведомление %s не доставлено: %s", ids, exc)
        status = "failed"
    except TemporaryError as exc:
        status = "pending"
        now = utc_now()
        attempt_at = max(
            next_attempt_at(item.notification.created_at, now) for item in group
        )
        if exc.retry_after is not None:
            attempt_at = max(attempt_at, now + timedelta(seconds=exc.retry_after))
        logger.warning("Уведомление %s отложено: %s", ids, exc)
    else:
        status = "sent"
    async with AsyncSessionLocal() as db:
        for item in group:
            await db.execute(
                _status_update(
                    item.notification.id,
                    item.claim,
                    status,
                    attempt_at,
                    item.offers if status == "sent" else None,
                )
            )
        await db.commit()
    stats["postponed" if status == "pending" else status] += len(group)


async def send_pending_notifications(bot: Bot | None = None, vk_api=None) -> None:
    """Отправляет готовые события, захватывая каждую категорию целиком."""
    now = utc_now()
    async with AsyncSessionLocal() as db:
        candidate_query = (
            select(
                    Notification.id,
                    Notification.user_id,
                    Notification.rule_id,
                    Notification.store_name,
                    Notification.city_id,
                    TrackingRule.category_id,
                    User.platform,
                )
                .outerjoin(TrackingRule, TrackingRule.id == Notification.rule_id)
                .join(User, User.id == Notification.user_id)
                .where(_ready_at(now))
                .order_by(Notification.next_attempt_at, Notification.id)
                .limit(BATCH_SIZE)
            )
        if vk_api is None:
            candidate_query = candidate_query.where(User.platform != "vk")
        if bot is None:
            candidate_query = candidate_query.where(User.platform != "telegram")
        candidates = (await db.execute(candidate_query)).all()
    if not candidates:
        return

    stats = Counter()
    seen_categories = set()
    for (
        notification_id,
        user_id,
        rule_id,
        store_name,
        city_id,
        category_id,
        platform,
    ) in candidates:
        scope = Notification.id == notification_id
        if category_id is not None:
            key = (platform, user_id, rule_id, store_name, city_id)
            if key in seen_categories:
                continue
            seen_categories.add(key)
            scope = and_(
                Notification.user_id == user_id,
                Notification.rule_id == rule_id,
                Notification.store_name == store_name,
                Notification.city_id == city_id,
            )
        claim = utc_now()
        group = []
        for row in await _claim_group(scope, now, claim):
            item = await _check_notification(row, claim, stats)
            if item is not None:
                group.append(item)
        if group:
            await _send_group(bot, group, stats, vk_api)
            await asyncio.sleep(SEND_DELAY_SECONDS)

    logger.info(
        "Отправка уведомлений: отправлено %s, отложено %s, отменено %s, не доставлено %s",
        stats["sent"],
        stats["postponed"],
        stats["cancelled"],
        stats["failed"],
    )
