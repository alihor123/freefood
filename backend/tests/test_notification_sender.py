import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, update

from app.database import AsyncSessionLocal, utc_now
from app.notifications import sender
from app.notifications.models import Notification


@pytest.fixture(autouse=True)
def no_send_delay(monkeypatch):
    monkeypatch.setattr(sender, "SEND_DELAY_SECONDS", 0)


@pytest.fixture
def notification(client, catalog, login):
    """Правило на шоколад со скидкой 35% сразу создаёт событие."""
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
        "Скидка 35% в Магнит\n<b>Тёмный ШОКОЛАД 70%</b>\nЦена 129,99 ₽"
    )
    assert _stored(client).status == "sent"
    assert run_sender() == []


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
    _change(client, discount_percent=50)

    assert run_sender() == []
    assert _stored(client).status == "cancelled"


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
