"""Отправка ожидающих уведомлений в Telegram.

Задача запускается планировщиком раз в минуту. Событие отправляется только
если правило ещё существует, активно и порог выполняется, иначе cancelled.
Временная ошибка переносит попытку по графику RETRY_DELAYS, постоянная
сразу даёт failed.
"""

import asyncio
import html
import logging
from datetime import datetime, timedelta
from decimal import Decimal

import httpx
from sqlalchemy import or_, select, update

from app.auth.models import User
from app.catalog.models import Product, ProductOffer, StoreLocation
from app.catalog.service import kopecks_to_rubles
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


def format_message(notification: Notification, product_url: str | None) -> str:
    """Текст сообщения в HTML-разметке Telegram."""
    discount = f"{notification.discount_percent.normalize():f}"
    lines = [
        f"Скидка {discount}% в {html.escape(notification.store_name)}",
        f"<b>{html.escape(notification.product_name)}</b>",
    ]
    if notification.offers:
        for offer in notification.offers:
            price = kopecks_to_rubles(offer["price_kopecks"])
            percent = f"{Decimal(offer['discount_percent']).normalize():f}"
            price_label = f"{price:.2f}".replace(".", ",")
            lines.append(
                f"{html.escape(offer['address'])} — {price_label} ₽, −{percent}%"
            )
    else:
        price = kopecks_to_rubles(notification.price_kopecks)
        if price is not None:
            lines.append(f"Цена {price:.2f} ₽".replace(".", ","))
    if product_url:
        lines.append(f'<a href="{html.escape(product_url)}">Открыть товар</a>')
    return "\n".join(lines)


async def send_message(client: httpx.AsyncClient, chat_id: int, text: str) -> None:
    """Отправляет сообщение и сводит ответ Telegram к двум видам ошибок."""
    try:
        response = await client.post(
            f"/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            },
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


async def _set_status(
    notification_id: int,
    claim: datetime,
    status: str,
    attempt_at: datetime | None = None,
    offers: list[dict] | None = None,
) -> None:
    values = {"status": status, "next_attempt_at": attempt_at, "claimed_at": None}
    if offers is not None:
        values["offers"] = offers
        cheapest_offer = min(offers, key=lambda offer: offer["price_kopecks"])
        values["price_kopecks"] = cheapest_offer["price_kopecks"]
        values["previous_price_kopecks"] = cheapest_offer.get("previous_price_kopecks")
        values["discount_percent"] = max(
            Decimal(offer["discount_percent"]) for offer in offers
        )
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(Notification)
            .where(Notification.id == notification_id, Notification.claimed_at == claim)
            .values(**values)
        )
        await db.commit()


async def _current_offers(notification: Notification, rule: TrackingRule) -> list[dict]:
    snapshots = {offer["location_id"]: offer for offer in notification.offers}
    fresh_since = utc_now() - timedelta(
        hours=2 * settings.TRACKED_UPDATE_INTERVAL_HOURS
    )
    async with AsyncSessionLocal() as db:
        current = await db.scalars(
            select(ProductOffer)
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
        valid = {}
        for offer in current:
            snapshot = snapshots[offer.location_id]
            if offer.discount_percent == Decimal(
                snapshot["discount_percent"]
            ) and rule_matches(rule, offer.discount_percent):
                valid[offer.location_id] = {
                    **snapshot,
                    "price_kopecks": offer.current_price_kopecks,
                    "previous_price_kopecks": offer.previous_price_kopecks,
                }
    return [valid[location_id] for location_id in snapshots if location_id in valid]


async def send_pending_notifications(
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Отправляет события, время попытки которых наступило.

    Пачка читается одной короткой сессией, статус каждого события пишется
    отдельно после ответа Telegram, HTTP-запрос транзакцию не держит.
    """
    now = utc_now()
    async with AsyncSessionLocal() as db:
        # Берём события по одному. После сбоя старый захват истечёт.
        notification_ids = (
            await db.scalars(
                select(Notification.id)
                .where(
                    Notification.status.in_(("pending", "sending")),
                    Notification.next_attempt_at <= now,
                    or_(
                        Notification.claimed_at.is_(None),
                        Notification.claimed_at <= now - CLAIM_TIMEOUT,
                    ),
                )
                .order_by(Notification.next_attempt_at, Notification.id)
                .limit(BATCH_SIZE)
            )
        ).all()
    if not notification_ids:
        return

    sent = cancelled = failed = postponed = 0
    async with httpx.AsyncClient(
        base_url=TELEGRAM_API_URL, timeout=10, transport=transport
    ) as client:
        for notification_id in notification_ids:
            claim = utc_now()
            async with AsyncSessionLocal() as db:
                claimed = await db.execute(
                    update(Notification)
                    .where(
                        Notification.id == notification_id,
                        Notification.status.in_(("pending", "sending")),
                        Notification.next_attempt_at <= claim,
                        or_(
                            Notification.claimed_at.is_(None),
                            Notification.claimed_at <= claim - CLAIM_TIMEOUT,
                        ),
                    )
                    .values(status="sending", claimed_at=claim)
                )
                await db.commit()
                if not claimed.rowcount:
                    continue
                row = (
                    await db.execute(
                        select(
                            Notification,
                            User.telegram_id,
                            User.telegram_notifications_enabled,
                            TrackingRule,
                            Product,
                        )
                        .join(User, User.id == Notification.user_id)
                        .outerjoin(
                            TrackingRule, TrackingRule.id == Notification.rule_id
                        )
                        .outerjoin(Product, Product.id == Notification.product_id)
                        .where(Notification.id == notification_id)
                    )
                ).one_or_none()
            if row is None:
                continue
            notification, telegram_id, notifications_enabled, rule, product = row
            if not notifications_enabled:
                logger.info(
                    "Уведомление %s отменено: пользователь отключил уведомления",
                    notification.id,
                )
                await _set_status(notification.id, claim, "cancelled")
                cancelled += 1
                continue
            reason = _skip_reason(notification, rule, product)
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
                cancelled += 1
                continue
            if claim - notification.created_at >= MAX_AGE:
                logger.warning("Уведомление %s не доставлено за сутки", notification.id)
                await _set_status(notification.id, claim, "failed")
                failed += 1
                continue

            # Скидки по точкам требуют повторной проверки, пользователь мог
            # выключить уведомления пока выполнялся запрос к каталогу.
            async with AsyncSessionLocal() as db:
                notifications_enabled = await db.scalar(
                    select(User.telegram_notifications_enabled).where(
                        User.id == notification.user_id
                    )
                )
            if not notifications_enabled:
                await _set_status(notification.id, claim, "cancelled")
                cancelled += 1
                continue

            text = format_message(
                notification,
                product.source_url if product is not None and offers is None else None,
            )
            try:
                await send_message(client, telegram_id, text)
            except PermanentError as exc:
                logger.warning("Уведомление %s не доставлено: %s", notification.id, exc)
                await _set_status(notification.id, claim, "failed")
                failed += 1
            except TemporaryError as exc:
                attempt_at = next_attempt_at(notification.created_at, utc_now())
                if exc.retry_after is not None:
                    attempt_at = max(
                        attempt_at, utc_now() + timedelta(seconds=exc.retry_after)
                    )
                logger.warning(
                    "Уведомление %s отложено до %s: %s",
                    notification.id,
                    attempt_at.isoformat(timespec="seconds"),
                    exc,
                )
                await _set_status(notification.id, claim, "pending", attempt_at)
                postponed += 1
            else:
                await _set_status(notification.id, claim, "sent", offers=offers)
                sent += 1
            await asyncio.sleep(SEND_DELAY_SECONDS)

    logger.info(
        "Отправка уведомлений: отправлено %s, отложено %s, отменено %s, не доставлено %s",
        sent,
        postponed,
        cancelled,
        failed,
    )
