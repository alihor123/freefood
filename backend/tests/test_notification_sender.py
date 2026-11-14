import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import Mock

import pytest
from aiogram import Bot
from aiogram.exceptions import (
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from aiogram.methods import SendMessage
from aiohttp_socks import ProxyError
from sqlalchemy import select, update

from app.catalog.models import Product, ProductOffer, StoreLocation
from app.database import AsyncSessionLocal, utc_now
from app.notifications import sender
from app.notifications.models import Notification
from app.notifications.service import build_offer_notification
from app.tracking.models import TrackingRule


@pytest.fixture(autouse=True)
def no_send_delay(monkeypatch):
    monkeypatch.setattr(sender, "SEND_DELAY_SECONDS", 0)


@pytest.fixture
def notification(client, catalog, login):
    """Правило на шоколад со скидкой 35% сразу создаёт событие."""

    async def add_offer():
        async with AsyncSessionLocal() as db:
            location_id = await db.scalar(
                select(StoreLocation.id).where(StoreLocation.external_id == "860497")
            )
            await db.execute(
                update(ProductOffer)
                .where(
                    ProductOffer.product_id == catalog["chocolate"],
                    ProductOffer.location_id == location_id,
                )
                .values(previous_price_kopecks=None, last_checked=utc_now())
            )
            await db.commit()

    client.portal.call(add_offer)
    headers = login()
    rule = client.post(
        "/api/tracking",
        json={"product_id": catalog["chocolate"], "min_discount_percent": 30},
        headers=headers,
    ).json()
    return {"headers": headers, "rule_id": rule["id"]}


def _fake_bot(handler):
    bot = Mock(spec=Bot)
    bot.send_message.side_effect = handler
    return bot


@pytest.fixture
def run_sender(client):
    """Запускает отправку, Telegram отвечает заданным кодом или ошибкой сети."""

    def _run(error_type=None) -> list[dict]:
        requests = []

        def handler(**kwargs):
            kwargs.pop("request_timeout")
            method = SendMessage(**kwargs)
            requests.append(method.model_dump(exclude_none=True))
            if error_type is ProxyError:
                raise ProxyError("proxy refused the connection")
            if error_type is not None:
                raise error_type(method, "Telegram request failed")

        client.portal.call(sender.send_pending_notifications, _fake_bot(handler))
        return requests

    return _run


def _stored(client) -> Notification:
    async def run():
        async with AsyncSessionLocal() as db:
            return (await db.scalars(select(Notification))).one()

    return client.portal.call(run)


def _change(client, **values) -> None:
    async def run():
        async with AsyncSessionLocal() as db:
            await db.execute(update(Notification).values(**values))
            await db.commit()

    client.portal.call(run)


def test_pending_notification_is_sent(client, notification, run_sender):
    requests = run_sender()

    assert len(requests) == 1
    assert requests[0]["chat_id"] == 123456789
    assert requests[0]["parse_mode"] == "HTML"
    assert requests[0]["text"] == (
        "🔥 Скидка 35%\n<b>Тёмный ШОКОЛАД 70%</b>\n\n"
        "Откройте приложение, чтобы посмотреть подробности"
    )
    assert _stored(client).status == "sent"
    assert run_sender() == []


def test_disabled_telegram_notifications_cancel_pending_event(
    client, notification, run_sender
):
    client.patch(
        "/api/auth/me",
        json={"telegram_notifications_enabled": False},
        headers=notification["headers"],
    )

    assert run_sender() == []
    assert _stored(client).status == "cancelled"


def test_blocked_bot_fails_at_once(client, notification, run_sender):
    run_sender(TelegramForbiddenError)

    assert _stored(client).status == "failed"


@pytest.mark.parametrize(
    "error_type", [TelegramServerError, TelegramNetworkError, ProxyError]
)
def test_temporary_error_postpones_attempt(client, notification, run_sender, error_type):
    run_sender(error_type)

    stored = _stored(client)
    assert stored.status == "pending"
    assert stored.next_attempt_at == stored.created_at + timedelta(minutes=1)
    # До следующей попытки событие не трогается.
    assert run_sender() == []


@pytest.mark.parametrize(
    "rule_change",
    [{"is_active": False}, {"min_discount_percent": 40}, None],
    ids=["disabled", "threshold", "deleted"],
)
def test_outdated_rule_cancels_notification(
    client, notification, run_sender, rule_change
):
    url = f"/api/tracking/{notification['rule_id']}"
    if rule_change is None:
        client.delete(url, headers=notification["headers"])
    else:
        client.patch(url, json=rule_change, headers=notification["headers"])

    assert run_sender() == []
    assert _stored(client).status == "cancelled"


def test_changed_discount_cancels_stale_notification(client, notification, run_sender):
    async def change_offer():
        async with AsyncSessionLocal() as db:
            await db.execute(update(ProductOffer).values(discount_percent=50))
            await db.commit()

    client.portal.call(change_offer)

    assert run_sender() == []
    assert _stored(client).status == "cancelled"


def test_unavailable_offer_is_not_sent(client, notification, run_sender):
    async def change_offer():
        async with AsyncSessionLocal() as db:
            await db.execute(update(ProductOffer).values(in_stock=False))
            await db.commit()

    client.portal.call(change_offer)
    assert run_sender() == []
    assert _stored(client).status == "cancelled"


def test_telegram_retry_after_sets_earliest_retry(client, notification):
    def handler(chat_id, text, **_kwargs):
        method = SendMessage(chat_id=chat_id, text=text)
        raise TelegramRetryAfter(method, "too many requests", retry_after=600)

    before = utc_now()
    client.portal.call(sender.send_pending_notifications, _fake_bot(handler))
    stored = _stored(client)
    assert stored.status == "pending"
    assert stored.next_attempt_at >= before + timedelta(seconds=600)


def test_concurrent_senders_send_one_message(client, notification):
    calls = []

    async def handler(**kwargs):
        calls.append(kwargs)
        await asyncio.sleep(0.05)

    async def send_both():
        bot = _fake_bot(handler)
        await asyncio.gather(
            sender.send_pending_notifications(bot),
            sender.send_pending_notifications(bot),
        )

    client.portal.call(send_both)
    assert len(calls) == 1
    assert _stored(client).status == "sent"


def test_notification_older_than_day_fails(client, notification, run_sender):
    _change(client, created_at=utc_now() - timedelta(hours=25))

    assert run_sender() == []
    assert _stored(client).status == "failed"


def test_retry_schedule():
    created = datetime(2026, 11, 7, 10, tzinfo=timezone.utc)

    def after(minutes: int) -> int:
        attempt = sender.next_attempt_at(created, created + timedelta(minutes=minutes))
        return int((attempt - created).total_seconds() // 60)

    assert [after(m) for m in (0, 1, 3, 6, 21, 50, 81, 90)] == [
        1,
        6,
        6,
        21,
        81,
        81,
        141,
        141,
    ]


def test_message_escapes_product_name():
    item = Notification(
        product_name="Сыр <Российский> & Ко",
        discount_percent=Decimal("50.00"),
    )

    assert sender.format_message(item) == (
        "🔥 Скидка 50%\n<b>Сыр &lt;Российский&gt; &amp; Ко</b>\n\n"
        "Откройте приложение, чтобы посмотреть подробности"
    )


@pytest.fixture
def category_notifications(client, catalog, login):
    """Правило на «Сладости» и по событию на шоколад и конфеты."""
    headers = login()
    rule = client.post(
        "/api/tracking",
        json={"category_id": catalog["sweets"], "min_discount_percent": 30},
        headers=headers,
    ).json()

    async def add_events():
        async with AsyncSessionLocal() as db:
            location = await db.scalar(
                select(StoreLocation).where(StoreLocation.external_id == "860497")
            )
            user_id = await db.scalar(
                select(TrackingRule.user_id).where(TrackingRule.id == rule["id"])
            )
            for key, price, discount in (
                ("chocolate", 12999, 35),
                ("candy", 25000, 40),
            ):
                product = await db.get(Product, catalog[key])
                offer = await db.scalar(
                    select(ProductOffer).where(
                        ProductOffer.product_id == product.id,
                        ProductOffer.location_id == location.id,
                    )
                )
                offer.current_price_kopecks = price
                offer.previous_price_kopecks = None
                offer.discount_percent = Decimal(discount)
                offer.in_stock = True
                offer.last_checked = utc_now()
                db.add(
                    build_offer_notification(
                        product, "Магнит", user_id, rule["id"], [(offer, location)]
                    )
                )
            await db.commit()

    client.portal.call(add_events)
    return rule


def _statuses(client) -> list[str]:
    async def run():
        async with AsyncSessionLocal() as db:
            return (
                await db.scalars(select(Notification.status).order_by(Notification.id))
            ).all()

    return client.portal.call(run)


def test_category_events_are_sent_as_one_message(
    client, category_notifications, run_sender, monkeypatch
):
    monkeypatch.setattr(sender, "BATCH_SIZE", 1)
    requests = run_sender()

    assert len(requests) == 1
    assert requests[0]["text"] == (
        "🔥 Скидки в категории <b>Сладости и десерты</b>\n\n"
        "Откройте приложение, чтобы посмотреть подробности"
    )
    assert _statuses(client) == ["sent", "sent"]
    assert run_sender() == []


def test_category_message_failure_applies_to_all_events(
    client, category_notifications, run_sender
):
    run_sender(TelegramServerError)

    assert _statuses(client) == ["pending", "pending"]


def test_single_category_match_uses_category_message(
    client, category_notifications, run_sender
):
    async def cancel_last_event():
        async with AsyncSessionLocal() as db:
            notification = await db.scalar(select(Notification).order_by(Notification.id.desc()))
            notification.status = "cancelled"
            await db.commit()

    client.portal.call(cancel_last_event)
    requests = run_sender()

    assert len(requests) == 1
    assert requests[0]["text"] == sender.format_category_message("Сладости и десерты")


def test_category_message_escapes_category_name():
    assert "<b>Сладости &lt;&amp;&gt;</b>" in sender.format_category_message("Сладости <&>")


def test_message_has_mini_app_button(client, notification, run_sender, monkeypatch):
    monkeypatch.setattr(
        sender.settings, "TELEGRAM_MINI_APP_URL", "https://freefood.example/?source=bot#app"
    )
    requests = run_sender()

    assert requests[0]["reply_markup"] == {
        "inline_keyboard": [
            [
                {
                    "text": "Подробнее",
                    "web_app": {"url": "https://freefood.example/products/1?source=bot&notification=1#app"},
                }
            ]
        ]
    }
