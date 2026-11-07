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

import httpx
from sqlalchemy import select, update

from app.auth.models import User
from app.catalog.models import Product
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


class TemporaryError(Exception):
    """Сбой, после которого стоит попробовать ещё раз."""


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
    try:
        description = response.json().get("description", "")
    except ValueError:
        description = ""
    error = f"HTTP {response.status_code} {description}".strip()
    # 403 — пользователь заблокировал бота или не запускал его,
    # 400 — чата нет или сообщение некорректно. Повтор не поможет.
    if response.status_code in (400, 403):
        raise PermanentError(error)
    # 429, 5xx и 401 при неверном токене: ошибка не на стороне пользователя.
    raise TemporaryError(error)


def _skip_reason(
    notification: Notification, rule: TrackingRule | None, product: Product | None
) -> str | None:
    """Почему событие больше не нужно отправлять, или None, если нужно."""
    if rule is None:
        return "правило удалено"
    if not rule.is_active:
        return "правило выключено"
    if not rule_matches(rule, notification.discount_percent):
        return "скидка ниже нового порога"
    if (
        product is not None
        and product.discount_percent != notification.discount_percent
    ):
        # О новой скидке, если она подходит, создано своё событие.
        return "скидка уже изменилась"
    return None


async def _set_status(
    notification_id: int, status: str, attempt_at: datetime | None = None
) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(Notification)
            .where(Notification.id == notification_id)
            .values(status=status, next_attempt_at=attempt_at)
        )
        await db.commit()


async def send_pending_notifications(
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Отправляет события, время попытки которых наступило.

    Пачка читается одной короткой сессией, статус каждого события пишется
    отдельно после ответа Telegram, HTTP-запрос транзакцию не держит.
    """
    now = utc_now()
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(Notification, User.telegram_id, TrackingRule, Product)
                .join(User, User.id == Notification.user_id)
                .outerjoin(TrackingRule, TrackingRule.id == Notification.rule_id)
                .outerjoin(Product, Product.id == Notification.product_id)
                .where(
                    Notification.status == "pending",
                    Notification.next_attempt_at <= now,
                )
                .order_by(Notification.next_attempt_at, Notification.id)
                .limit(BATCH_SIZE)
            )
        ).all()
    if not rows:
        return

    sent = cancelled = failed = postponed = 0
    async with httpx.AsyncClient(
        base_url=TELEGRAM_API_URL, timeout=10, transport=transport
    ) as client:
        for notification, telegram_id, rule, product in rows:
            reason = _skip_reason(notification, rule, product)
            if reason is not None:
                logger.info("Уведомление %s отменено: %s", notification.id, reason)
                await _set_status(notification.id, "cancelled")
                cancelled += 1
                continue
            if now - notification.created_at >= MAX_AGE:
                logger.warning("Уведомление %s не доставлено за сутки", notification.id)
                await _set_status(notification.id, "failed")
                failed += 1
                continue

            text = format_message(
                notification, product.source_url if product is not None else None
            )
            try:
                await send_message(client, telegram_id, text)
            except PermanentError as exc:
                logger.warning("Уведомление %s не доставлено: %s", notification.id, exc)
                await _set_status(notification.id, "failed")
                failed += 1
            except TemporaryError as exc:
                attempt_at = next_attempt_at(notification.created_at, utc_now())
                logger.warning(
                    "Уведомление %s отложено до %s: %s",
                    notification.id,
                    attempt_at.isoformat(timespec="seconds"),
                    exc,
                )
                await _set_status(notification.id, "pending", attempt_at)
                postponed += 1
            else:
                await _set_status(notification.id, "sent")
                sent += 1
            await asyncio.sleep(SEND_DELAY_SECONDS)

    logger.info(
        "Отправка уведомлений: отправлено %s, отложено %s, отменено %s, не доставлено %s",
        sent,
        postponed,
        cancelled,
        failed,
    )
