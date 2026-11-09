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
from urllib.parse import urlsplit, urlunsplit

import httpx
from sqlalchemy import and_, or_, select, update

from app.auth.models import User
from app.catalog.models import Category, Product, ProductOffer, StoreLocation
from app.config import settings
from app.database import AsyncSessionLocal, utc_now
from app.notifications.models import Notification
from app.notifications.service import rule_matches
from app.tracking.models import TrackingRule


logger = logging.getLogger(__name__)

TELEGRAM_API_URL = "https://api.telegram.org"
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


async def send_message(client: httpx.AsyncClient, chat_id: int, text: str) -> None:
    """Отправляет сообщение и сводит ответ Telegram к двум видам ошибок."""
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
    }
    if settings.TELEGRAM_MINI_APP_URL is not None:
        parts = urlsplit(str(settings.TELEGRAM_MINI_APP_URL))
        path = f"{parts.path.rstrip('/')}/notifications"
        app_url = urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))
        payload["reply_markup"] = {
            "inline_keyboard": [
                [
                    {
                        "text": "Открыть Продукты Даром",
                        "web_app": {"url": app_url},
                    }
                ]
            ]
        }
    try:
        response = await client.post(
            f"/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage", json=payload
        )
    except httpx.TransportError as exc:
        # В repr ошибки нет адреса запроса, токен в лог не попадёт.
        raise TemporaryError(repr(exc)) from None

    if response.status_code == 200:
        return
    retry_after = None
    try:
        payload = response.json()
        description = payload.get("description", "")
        seconds = (payload.get("parameters") or {}).get("retry_after")
        if response.status_code == 429 and type(seconds) is int and seconds >= 0:
            retry_after = seconds
    except (AttributeError, ValueError):
        description = ""
    error = f"HTTP {response.status_code} {description}".strip()
    # 403 — пользователь заблокировал бота или не запускал его,
    # 400 — чата нет или сообщение некорректно. Повтор не поможет.
    if response.status_code in (400, 403):
        raise PermanentError(error)
    # 429, 5xx и 401 при неверном токене: ошибка не на стороне пользователя.
    raise TemporaryError(error, retry_after=retry_after)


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
    snapshots = {offer["location_id"]: offer for offer in notification.offers}
    fresh_since = utc_now() - timedelta(
        hours=2 * settings.TRACKED_UPDATE_INTERVAL_HOURS
    )
    async with AsyncSessionLocal() as db:
        query = (
            select(ProductOffer, StoreLocation.address)
            .join(StoreLocation, StoreLocation.id == ProductOffer.location_id)
            .where(
                ProductOffer.product_id == notification.product_id,
                ProductOffer.location_id.in_(snapshots),
                ProductOffer.in_stock.is_(True),
                ProductOffer.last_checked >= fresh_since,
                ProductOffer.current_price_kopecks.is_not(None),
                StoreLocation.is_active,
            )
        )
        if notification.city_id is not None:
            query = query.where(StoreLocation.city_id == notification.city_id)
        current = await db.execute(query)
        valid = {}
        for offer, address in current:
            snapshot = snapshots[offer.location_id]
            if offer.discount_percent == Decimal(
                snapshot["discount_percent"]
            ) and rule_matches(rule, offer.discount_percent):
                valid[offer.location_id] = {
                    **snapshot,
                    "address": address,
                    "price_kopecks": offer.current_price_kopecks,
                    "previous_price_kopecks": offer.previous_price_kopecks,
                }
    return [valid[location_id] for location_id in snapshots if location_id in valid]


@dataclass
class ReadyNotification:
    """Захваченное событие, прошедшее проверки перед отправкой."""

    notification: Notification
    claim: datetime
    telegram_id: int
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
                    User.telegram_id,
                    User.telegram_notifications_enabled,
                    User.city_id,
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
        city_id,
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
    reason = _skip_reason(notification, rule, product)
    if notification.city_id is not None and notification.city_id != city_id:
        reason = "пользователь сменил город"
    offers = None
    if reason is None and notification.offers is not None:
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
                select(User.telegram_notifications_enabled, User.city_id).where(
                    User.id == notification.user_id
                )
            )
        ).one_or_none()
    if (
        current_user is None
        or not current_user[0]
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
        category_name=category_name,
        offers=offers,
    )


async def _send_group(
    client: httpx.AsyncClient, group: list[ReadyNotification], stats: Counter
) -> None:
    """Отправляет одно сообщение и ставит общий итог всем его событиям."""
    first = group[0]
    if first.category_name is not None:
        text = format_category_message(first.category_name)
    else:
        text = format_message(first.notification)
    ids = ", ".join(str(item.notification.id) for item in group)
    attempt_at = None
    try:
        await send_message(client, first.telegram_id, text)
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


async def send_pending_notifications(
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Отправляет готовые события, захватывая каждую категорию целиком."""
    now = utc_now()
    async with AsyncSessionLocal() as db:
        candidates = (
            await db.execute(
                select(
                    Notification.id,
                    Notification.user_id,
                    Notification.rule_id,
                    Notification.store_name,
                    Notification.city_id,
                    TrackingRule.category_id,
                )
                .outerjoin(TrackingRule, TrackingRule.id == Notification.rule_id)
                .where(_ready_at(now))
                .order_by(Notification.next_attempt_at, Notification.id)
                .limit(BATCH_SIZE)
            )
        ).all()
    if not candidates:
        return

    stats = Counter()
    seen_categories = set()
    async with httpx.AsyncClient(
        base_url=TELEGRAM_API_URL, timeout=10, transport=transport
    ) as client:
        for (
            notification_id,
            user_id,
            rule_id,
            store_name,
            city_id,
            category_id,
        ) in candidates:
            scope = Notification.id == notification_id
            if category_id is not None:
                key = (user_id, rule_id, store_name, city_id)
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
                await _send_group(client, group, stats)
                await asyncio.sleep(SEND_DELAY_SECONDS)

    logger.info(
        "Отправка уведомлений: отправлено %s, отложено %s, отменено %s, не доставлено %s",
        stats["sent"],
        stats["postponed"],
        stats["cancelled"],
        stats["failed"],
    )
