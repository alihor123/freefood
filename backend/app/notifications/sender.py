"""Фоновая публикация уведомлений и отправка сообщений в Telegram и VK."""

import asyncio
import html
import logging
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
from sqlalchemy import select, update

from app.auth.models import User
from app.catalog.models import AppCategory
from app.config import settings
from app.database import AsyncSessionLocal, utc_now
from app.notifications.models import Notification
from app.tracking.models import TrackingRule


logger = logging.getLogger(__name__)

RETRY_DELAY = timedelta(minutes=15)
MAX_AGE = timedelta(hours=24)
BATCH_SIZE = 100
# Telegram разрешает боту около 30 сообщений в секунду.
SEND_DELAY_SECONDS = 0.05


class TemporaryError(Exception):
    """Сбой, после которого стоит попробовать ещё раз."""

    def __init__(self, message: str, retry_after: int | None = None):
        """Инициализирует объект и его параметры."""
        super().__init__(message)
        self.retry_after = retry_after


class PermanentError(Exception):
    """Сбой, который повтор не исправит: бот заблокирован или чата нет."""


def _percent_label(percent: Decimal | str) -> str:
    """Преобразует процент в строку без лишних нулей."""
    return f"{Decimal(percent).normalize():f}"


def format_message(notification: Notification) -> str:
    """Текст сообщения в HTML-разметке Telegram."""
    discount = _percent_label(notification.discount_percent)
    product_name = html.escape(notification.product_name)
    price = ""
    if notification.price_kopecks is not None:
        value = Decimal(notification.price_kopecks) / 100
        price_text = f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")
        unit = (notification.offers or [{}])[0].get("price_unit")
        suffix = f"/{html.escape(unit)}" if unit else ""
        card = " по карте" if any(
            offer.get("loyalty_card", False) for offer in notification.offers or []
        ) else ""
        price = f"\nЦена{card}: {price_text} ₽{suffix}"
    return (
        f"🔥 Скидка {discount}%\n<b>{product_name}</b>{price}\n\n"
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


async def _send_group(
    bot: Bot | None,
    vk_api,
    notification: Notification,
    platform: str,
    external_id: int,
    category_name: str | None,
) -> None:
    """Отправляет один товар или общее сообщение для категории."""
    product_id = notification.product_id if category_name is None else None
    if platform == "vk":
        title = (
            f"🔥 Скидки в категории {category_name}"
            if category_name is not None
            else f"🔥 Скидка {_percent_label(notification.discount_percent)}%\n{notification.product_name}"
        )
        if category_name is None and notification.price_kopecks is not None:
            price = Decimal(notification.price_kopecks) / 100
            price_text = f"{price:.2f}".rstrip("0").rstrip(".").replace(".", ",")
            unit = (notification.offers or [{}])[0].get("price_unit")
            suffix = f"/{unit}" if unit else ""
            card = " по карте" if any(
                offer.get("loyalty_card", False)
                for offer in notification.offers or []
            ) else ""
            title += f"\nЦена{card}: {price_text} ₽{suffix}"
        await send_vk_message(
            vk_api, external_id, f"{title}\n\nОткройте приложение, чтобы посмотреть подробности",
            product_id=product_id, notification_id=notification.id,
        )
    else:
        text = (
            format_category_message(category_name)
            if category_name is not None
            else format_message(notification)
        )
        await send_message(
            bot, external_id, text, product_id=product_id,
            notification_id=notification.id if category_name is None else None,
        )


async def _load_pending_batch(platforms: list[str], now: datetime):
    """Загружает готовую пачку уведомлений и сохраняет условия её отбора."""
    retry_cutoff = now - MAX_AGE
    ready = (
        Notification.status == "pending",
        Notification.next_attempt_at <= now,
    )
    async with AsyncSessionLocal() as db:
        candidates = (
            await db.execute(
                select(Notification, User.platform, AppCategory.name)
                .join(User, User.id == Notification.user_id)
                .outerjoin(TrackingRule, TrackingRule.id == Notification.rule_id)
                .outerjoin(AppCategory, AppCategory.id == TrackingRule.category_id)
                .where(*ready, User.platform.in_(platforms))
                .order_by(Notification.next_attempt_at, Notification.id)
                .limit(BATCH_SIZE)
            )
        ).all()
    return ready, retry_cutoff, candidates


async def _load_delivery_data(
    notification: Notification,
    category_name: str | None,
    ready,
    retry_cutoff: datetime,
    expired: bool,
    seen_categories: set[tuple],
):
    """Загружает события категории и проверяет актуальность получателя."""
    ids = [notification.id]
    async with AsyncSessionLocal() as db:
        if category_name is not None:
            # Собираем всю готовую группу даже за границей первой сотни.
            key = (
                notification.user_id,
                notification.rule_id,
                notification.store_name,
                notification.city_id,
                expired,
            )
            if key in seen_categories:
                return None
            seen_categories.add(key)
            group = (
                await db.scalars(
                    select(Notification)
                    .where(
                        *ready,
                        Notification.user_id == notification.user_id,
                        Notification.rule_id == notification.rule_id,
                        Notification.store_name == notification.store_name,
                        Notification.city_id == notification.city_id,
                        Notification.created_at <= retry_cutoff
                        if expired
                        else Notification.created_at > retry_cutoff,
                    )
                    .order_by(Notification.id)
                )
            ).all()
            if not group:
                return None
            # Первый ID группы используется VK для защиты от повторной отправки.
            notification = group[0]
            ids = [item.id for item in group]
        # Пользователь мог выключить отправку или сменить город, пока очередь шла.
        recipient = (
            await db.execute(
                select(User.external_id, User.notifications_enabled, User.city_id)
                .where(User.id == notification.user_id)
            )
        ).one_or_none()
        if recipient is None or recipient.city_id != notification.city_id:
            return None
    return notification, ids, recipient


async def send_pending_notifications(bot: Bot | None = None, vk_api=None) -> None:
    """Публикует сохранённые скидки и при необходимости отправляет их в чат."""
    platforms = []
    if bot is not None:
        platforms.append("telegram")
    if vk_api is not None:
        platforms.append("vk")
    if not platforms:
        return

    now = utc_now()
    # Дата первой попытки выставляется при создании. После ошибки она сдвигается.
    ready, retry_cutoff, candidates = await _load_pending_batch(platforms, now)

    sent = postponed = 0
    seen_categories = set()
    for notification, platform, category_name in candidates:
        expired = notification.created_at <= retry_cutoff
        delivery_data = await _load_delivery_data(
            notification, category_name, ready, retry_cutoff, expired, seen_categories
        )
        if delivery_data is None:
            continue
        notification, ids, recipient = delivery_data

        attempt_at = None
        should_send = recipient.notifications_enabled and not expired
        if should_send:
            try:
                await _send_group(
                    bot, vk_api, notification, platform, recipient.external_id, category_name
                )
            except PermanentError as exc:
                logger.warning("Уведомление %s не доставлено в чат: %s", notification.id, exc)
            except TemporaryError as exc:
                attempt_at = utc_now() + max(
                    RETRY_DELAY, timedelta(seconds=exc.retry_after or 0)
                )
                logger.warning("Уведомление %s отложено: %s", notification.id, exc)

        async with AsyncSessionLocal() as db:
            result = await db.execute(
                update(Notification)
                .where(Notification.id.in_(ids), Notification.status == "pending")
                .values(
                    status="pending" if attempt_at is not None else "sent",
                    next_attempt_at=attempt_at,
                )
            )
            await db.commit()
        if attempt_at is None:
            sent += result.rowcount
        else:
            postponed += result.rowcount
        if should_send:
            await asyncio.sleep(SEND_DELAY_SECONDS)

    if sent or postponed:
        logger.info("Уведомления: опубликовано %s, отложено %s", sent, postponed)
