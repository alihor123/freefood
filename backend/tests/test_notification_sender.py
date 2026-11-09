import asyncio
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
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


@pytest.fixture
def run_sender(client):
    """Запускает отправку, Telegram отвечает заданным кодом или ошибкой сети."""

    def _run(status_code: int = 200, *, network_error: bool = False) -> list[dict]:
        requests = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(json.loads(request.content))
            if network_error:
                raise httpx.ConnectTimeout("timeout")
            return httpx.Response(
                status_code, json={"ok": status_code == 200, "description": "x"}
            )

        client.portal.call(
            sender.send_pending_notifications, httpx.MockTransport(handler)
        )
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
        "🔥 Скидка 35% в магазине «Магнит»\n<b>Тёмный ШОКОЛАД 70%</b>\n\n"
        "<blockquote>ул. Энгельса, 1\n<b>−35%</b> · 129,99 ₽</blockquote>"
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
    run_sender(403)

    assert _stored(client).status == "failed"


@pytest.mark.parametrize("network_error", [False, True])
def test_temporary_error_postpones_attempt(
    client, notification, run_sender, network_error
):
    run_sender(500, network_error=network_error)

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
    def handler(_request):
        return httpx.Response(429, json={"parameters": {"retry_after": 600}})

    before = utc_now()
    client.portal.call(sender.send_pending_notifications, httpx.MockTransport(handler))
    stored = _stored(client)
    assert stored.status == "pending"
    assert stored.next_attempt_at >= before + timedelta(seconds=600)


def test_concurrent_senders_send_one_message(client, notification):
    calls = []

    async def handler(request):
        calls.append(request)
        await asyncio.sleep(0.05)
        return httpx.Response(200, json={"ok": True})

    async def send_both():
        transport = httpx.MockTransport(handler)
        await asyncio.gather(
            sender.send_pending_notifications(transport),
            sender.send_pending_notifications(transport),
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


def test_message_escapes_html_and_links_product():
    item = Notification(
        product_name="Сыр <Российский> & Ко",
        store_name="Магнит",
        price_kopecks=None,
        discount_percent=Decimal("50.00"),
    )
    text = sender.format_message(item, "https://magnit.ru/product/1?shopCode=2&x=1")

    assert text == (
        "Скидка 50% в Магнит\n<b>Сыр &lt;Российский&gt; &amp; Ко</b>\n"
        '<a href="https://magnit.ru/product/1?shopCode=2&amp;x=1">Открыть товар</a>'
    )


def test_product_offer_addresses_use_separate_quotes():
    item = Notification(
        product_name="Сыр <Российский>",
        store_name="Магнит",
        discount_percent=Decimal("35"),
        offers=[
            {
                "address": "ул. Первая, 1",
                "price_kopecks": 12999,
                "discount_percent": "35",
            },
            {
                "address": "ТЦ <Город> & Ко",
                "price_kopecks": 14999,
                "discount_percent": "25",
            },
        ],
    )

    assert sender.format_message(item, "https://example.com/product").split("\n\n") == [
        "🔥 Скидка 35% в магазине «Магнит»\n<b>Сыр &lt;Российский&gt;</b>",
        "<blockquote>ул. Первая, 1\n<b>−35%</b> · 129,99 ₽</blockquote>",
        "<blockquote>ТЦ &lt;Город&gt; &amp; Ко\n<b>−25%</b> · 149,99 ₽</blockquote>",
        '<a href="https://example.com/product">Открыть товар</a>',
    ]


def test_product_offer_message_reserves_space_for_hidden_addresses_and_link():
    item = Notification(
        product_name="Сыр",
        store_name="Магнит",
        discount_percent=Decimal("35"),
        offers=[
            {"address": "А" * 250, "price_kopecks": 12999, "discount_percent": "35"}
            for _ in range(30)
        ],
    )

    text = sender.format_message(item, "https://example.com/product")
    quoted_count = text.count("<blockquote>")

    assert 0 < quoted_count < len(item.offers)
    assert text.count("</blockquote>") == quoted_count
    assert f"Остальные адреса в приложении ({len(item.offers) - quoted_count})" in text
    assert text.endswith('<a href="https://example.com/product">Открыть товар</a>')
    assert sender._visible_text_length(text) <= sender.TELEGRAM_MESSAGE_LIMIT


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
        "🔥 Новые скидки в магазине «Магнит»\n<b>Сладости</b> — 2 товара\n\n"
        "<blockquote>Конфеты_ассорти\n<b>−40%</b> · 250,00 ₽</blockquote>\n\n"
        "<blockquote>Тёмный ШОКОЛАД 70%\n<b>−35%</b> · 129,99 ₽</blockquote>"
    )
    assert _statuses(client) == ["sent", "sent"]
    assert run_sender() == []


def test_category_message_failure_applies_to_all_events(
    client, category_notifications, run_sender
):
    run_sender(500)

    assert _statuses(client) == ["pending", "pending"]


def test_category_message_includes_all_items_that_fit():
    items = [
        Notification(
            product_name=f"Товар {index}",
            store_name="Магнит",
            price_kopecks=10000,
            discount_percent=Decimal(10 + index),
            offers=[
                {"price_kopecks": 10000, "discount_percent": str(10 + index)},
                {"price_kopecks": 12000, "discount_percent": "10"},
            ],
        )
        for index in range(12)
    ]
    blocks = sender.format_category_message("Сладости <&>", "Магнит", items).split(
        "\n\n"
    )

    assert blocks[0] == (
        "🔥 Новые скидки в магазине «Магнит»\n"
        "<b>Сладости &lt;&amp;&gt;</b> — 12 товаров"
    )
    assert blocks[1] == "<blockquote>Товар 11\n<b>−21%</b> · от 100,00 ₽</blockquote>"
    assert len(blocks) == 1 + len(items)
    assert all(f"Товар {index}" in "\n\n".join(blocks) for index in range(12))


def test_category_message_reserves_suffix_within_telegram_limit():
    items = [
        Notification(
            product_name="А" * 3900,
            store_name="Магнит",
            price_kopecks=10000,
            discount_percent=Decimal(50),
        ),
        Notification(
            product_name="Б" * 3900,
            store_name="Магнит",
            price_kopecks=10000,
            discount_percent=Decimal(40),
        ),
    ]

    text = sender.format_category_message("Сладости", "Магнит", items)
    blocks = text.split("\n\n")

    assert len(blocks) == 3
    assert blocks[-1] == "И ещё 1 товар — в приложении"
    assert "А" * 3900 in blocks[1]
    assert "Б" * 3900 not in text
    assert sender._visible_text_length(text) <= sender.TELEGRAM_MESSAGE_LIMIT


def test_message_has_mini_app_button(client, notification, run_sender, monkeypatch):
    monkeypatch.setattr(
        sender.settings, "TELEGRAM_MINI_APP_URL", "https://freefood.example/"
    )
    requests = run_sender()

    assert requests[0]["reply_markup"] == {
        "inline_keyboard": [
            [
                {
                    "text": "Открыть Продукты Даром",
                    "web_app": {"url": "https://freefood.example/"},
                }
            ]
        ]
    }
