from datetime import timedelta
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
from sqlalchemy import event, select, update

from app.catalog.models import Product, ProductOffer, StoreLocation
from app.database import AsyncSessionLocal, engine, utc_now
from app.notifications import sender
from app.notifications.models import Notification
from app.notifications.creation import build_offer_notification
from app.tracking.models import TrackingRule


@pytest.fixture(autouse=True)
def no_send_delay(monkeypatch):
    """Отключает задержку отправки уведомлений."""
    monkeypatch.setattr(sender, "SEND_DELAY_SECONDS", 0)


@pytest.fixture
def notification(client, catalog, login):
    """Правило на шоколад со скидкой 35% сразу создаёт событие."""

    async def add_offer():
        """Добавляет тестовое предложение товара."""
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
    """Создаёт тестового Telegram-бота с заданным обработчиком."""
    bot = Mock(spec=Bot)
    bot.send_message.side_effect = handler
    return bot


@pytest.fixture
def run_sender(client):
    """Запускает отправку, Telegram отвечает заданным кодом или ошибкой сети."""

    def _run(error_type=None) -> list[dict]:
        """Запускает отправитель и возвращает отправленные запросы."""
        requests = []

        def handler(**kwargs):
            """Имитирует ответ Telegram на отправку сообщения."""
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
    """Возвращает сохранённое уведомление."""
    async def run():
        """Читает сохранённое уведомление из базы данных."""
        async with AsyncSessionLocal() as db:
            return (await db.scalars(select(Notification))).one()

    return client.portal.call(run)


def _change(client, **values) -> None:
    """Изменяет сохранённое уведомление."""
    async def run():
        """Обновляет уведомление в базе данных."""
        async with AsyncSessionLocal() as db:
            await db.execute(update(Notification).values(**values))
            await db.commit()

    client.portal.call(run)


def test_pending_notification_is_sent(client, notification, run_sender):
    """Проверяет отправку ожидающего уведомления."""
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


def test_disabled_telegram_notifications_still_appear_in_mini_app(
    client, notification, run_sender
):
    """Проверяет доступность уведомления в приложении при отключённом Telegram."""
    response = client.patch(
        "/api/auth/me",
        json={"telegram_notifications_enabled": False},
        headers=notification["headers"],
    )

    assert response.status_code == 200
    assert client.get("/api/notifications", headers=notification["headers"]).json() == []
    assert run_sender() == []
    stored = _stored(client)
    assert stored.status == "sent"
    response = client.get("/api/notifications", headers=notification["headers"])
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [stored.id]


def test_blocked_bot_does_not_hide_notification_or_retry(client, notification, run_sender):
    """Проверяет публикацию уведомления без повторной отправки заблокированному боту."""
    assert len(run_sender(TelegramForbiddenError)) == 1

    stored = _stored(client)
    assert stored.status == "sent"
    assert stored.next_attempt_at is None
    assert run_sender() == []


@pytest.mark.parametrize(
    "error_type", [TelegramServerError, TelegramNetworkError, ProxyError]
)
def test_temporary_error_postpones_attempt(
    client, notification, run_sender, error_type, monkeypatch
):
    """Проверяет перенос отправки после временной ошибки."""
    now = utc_now() + timedelta(minutes=7)
    monkeypatch.setattr(sender, "utc_now", lambda: now)
    assert len(run_sender(error_type)) == 1

    stored = _stored(client)
    assert stored.status == "pending"
    assert stored.next_attempt_at == now + timedelta(minutes=15)
    # До следующей попытки событие не трогается.
    assert run_sender() == []
    now = stored.next_attempt_at + timedelta(minutes=2)
    assert len(run_sender(error_type)) == 1
    assert _stored(client).next_attempt_at == now + timedelta(minutes=15)


@pytest.mark.parametrize(
    "rule_change",
    [{"is_active": False}, {"min_discount_percent": 40}, None],
    ids=["disabled", "threshold", "deleted"],
)
def test_rule_changes_do_not_discard_saved_notification(
    client, notification, run_sender, rule_change
):
    """Проверяет сохранение уведомления после изменения правила."""
    url = f"/api/tracking/{notification['rule_id']}"
    if rule_change is None:
        client.delete(url, headers=notification["headers"])
    else:
        client.patch(url, json=rule_change, headers=notification["headers"])

    assert len(run_sender()) == 1
    assert _stored(client).status == "sent"


def test_sender_uses_saved_snapshot_after_offer_changes(client, notification, run_sender):
    """Проверяет отправку сохранённого снимка после изменения предложения."""
    before = _stored(client)

    async def change_offer():
        """Изменяет тестовое предложение товара."""
        async with AsyncSessionLocal() as db:
            await db.execute(
                update(ProductOffer).values(discount_percent=50, in_stock=False)
            )
            await db.commit()

    client.portal.call(change_offer)

    statements = []

    def record_query(conn, cursor, statement, parameters, context, executemany):
        """Записывает SQL-запрос для проверки."""
        statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", record_query)
    try:
        requests = run_sender()
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record_query)

    assert len(requests) == 1
    assert "Скидка 35%" in requests[0]["text"]
    assert all("product_offers" not in statement.lower() for statement in statements)
    stored = _stored(client)
    assert stored.status == "sent"
    assert stored.offers == before.offers
    assert stored.price_kopecks == before.price_kopecks


@pytest.mark.parametrize("retry_after", [600, 1_200])
def test_telegram_retry_after_can_extend_retry(
    client, notification, monkeypatch, retry_after
):
    """Проверяет увеличение задержки повтора по ответу Telegram."""
    def handler(chat_id, text, **_kwargs):
        """Обрабатывает тестовый HTTP-запрос."""
        method = SendMessage(chat_id=chat_id, text=text)
        raise TelegramRetryAfter(method, "too many requests", retry_after=retry_after)

    now = utc_now()
    monkeypatch.setattr(sender, "utc_now", lambda: now)
    client.portal.call(sender.send_pending_notifications, _fake_bot(handler))
    stored = _stored(client)
    assert stored.status == "pending"
    assert stored.next_attempt_at == now + timedelta(seconds=max(900, retry_after))


def test_notification_older_than_day_is_published_without_retry(
    client, notification, run_sender
):
    """Проверяет публикацию старого уведомления без повтора."""
    _change(client, created_at=utc_now() - timedelta(hours=25))

    assert run_sender() == []
    stored = _stored(client)
    assert stored.status == "sent"
    assert stored.next_attempt_at is None


def test_message_escapes_product_name():
    """Проверяет экранирование названия товара в сообщении."""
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
        """Создаёт события уведомлений по категории."""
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
    """Возвращает статусы сохранённых уведомлений."""
    async def run():
        """Выполняет асинхронную операцию с тестовой базой данных."""
        async with AsyncSessionLocal() as db:
            return (
                await db.scalars(select(Notification.status).order_by(Notification.id))
            ).all()

    return client.portal.call(run)


def test_category_events_are_sent_as_one_message(
    client, category_notifications, run_sender, monkeypatch
):
    """Проверяет объединение событий категории в одно сообщение."""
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
    """Проверяет применение ошибки отправки ко всем событиям категории."""
    run_sender(TelegramServerError)

    assert _statuses(client) == ["pending", "pending"]


def test_single_category_match_uses_category_message(
    client, category_notifications, run_sender
):
    """Проверяет формат сообщения для одного совпадения категории."""
    async def remove_last_event():
        """Удаляет последнее событие уведомления."""
        async with AsyncSessionLocal() as db:
            notification = await db.scalar(select(Notification).order_by(Notification.id.desc()))
            await db.delete(notification)
            await db.commit()

    client.portal.call(remove_last_event)
    requests = run_sender()

    assert len(requests) == 1
    assert requests[0]["text"] == sender.format_category_message("Сладости и десерты")


def test_category_message_escapes_category_name():
    """Проверяет экранирование названия категории."""
    assert "<b>Сладости &lt;&amp;&gt;</b>" in sender.format_category_message("Сладости <&>")


def test_message_has_mini_app_button(client, notification, run_sender, monkeypatch):
    """Проверяет наличие кнопки мини-приложения в сообщении."""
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
