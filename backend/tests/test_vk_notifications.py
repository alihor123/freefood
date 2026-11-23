import asyncio
import json
from unittest.mock import AsyncMock, Mock

import pytest

from app.notifications import sender


def test_vk_product_message_uses_open_app_hash(monkeypatch):
    """Проверяет ссылка на товар через хэш открытия приложения в сообщении VK."""
    monkeypatch.setattr(sender.settings, "VK_APP_ID", 123, raising=False)
    monkeypatch.setattr(sender.settings, "VK_GROUP_ID", 456, raising=False)
    api = Mock()
    api.messages.send = AsyncMock()

    asyncio.run(
        sender.send_vk_message(
            api,
            987,
            "Скидка 20%",
            product_id=17,
            notification_id=33,
        )
    )

    params = api.messages.send.await_args.kwargs
    keyboard = json.loads(params["keyboard"])
    button = keyboard["buttons"][0][0]
    action = button["action"]
    assert params["user_id"] == 987
    assert params["random_id"] == 33
    assert params["message"] == "Скидка 20%"
    assert "color" not in button
    assert action == {
        "type": "open_app",
        "label": "Подробнее",
        "app_id": 123,
        "owner_id": -456,
        "hash": "/products/17?notification_id=33",
    }


def test_vk_category_message_opens_notifications_without_notification_id(monkeypatch):
    """Проверяет переход к уведомлениям категории без ID уведомления."""
    monkeypatch.setattr(sender.settings, "VK_APP_ID", 123, raising=False)
    monkeypatch.setattr(sender.settings, "VK_GROUP_ID", 456, raising=False)
    api = Mock()
    api.messages.send = AsyncMock()

    asyncio.run(sender.send_vk_message(api, 987, "Скидки в категории", notification_id=33))

    params = api.messages.send.await_args.kwargs
    action = json.loads(params["keyboard"])["buttons"][0][0]["action"]
    assert params["random_id"] == 33
    assert action["hash"] == "/notifications"


def test_telegram_send_message_remains_html(monkeypatch):
    """Проверяет сохранение HTML-разметки в сообщении Telegram."""
    monkeypatch.setattr(sender.settings, "TELEGRAM_MINI_APP_URL", None)
    bot = Mock()
    bot.send_message = AsyncMock()

    asyncio.run(sender.send_message(bot, 987, "<b>Скидка</b>"))

    params = bot.send_message.await_args.kwargs
    assert params["chat_id"] == 987
    assert params["parse_mode"] == "HTML"
    assert params["text"] == "<b>Скидка</b>"


@pytest.mark.parametrize("code", [5, 15, 900, 901])
def test_vk_permission_errors_are_permanent(monkeypatch, code):
    """Проверяет постоянную классификацию ошибок прав VK."""
    monkeypatch.setattr(sender.settings, "VK_APP_ID", 123, raising=False)
    monkeypatch.setattr(sender.settings, "VK_GROUP_ID", 456, raising=False)
    api = Mock()
    error = RuntimeError("VK request failed")
    error.error = Mock(error_code=code)
    api.messages.send = AsyncMock(side_effect=error)

    with pytest.raises(sender.PermanentError, match=f"VK API error {code}"):
        asyncio.run(sender.send_vk_message(api, 987, "Уведомление"))


def test_vk_rate_limit_is_temporary(monkeypatch):
    """Проверяет временную классификацию ошибки ограничения частоты VK."""
    monkeypatch.setattr(sender.settings, "VK_APP_ID", 123, raising=False)
    monkeypatch.setattr(sender.settings, "VK_GROUP_ID", 456, raising=False)
    error = RuntimeError("VK request failed")
    error.error = Mock(error_code=6)
    api = Mock()
    api.messages.send = AsyncMock(side_effect=error)

    with pytest.raises(sender.TemporaryError) as raised:
        asyncio.run(sender.send_vk_message(api, 987, "Уведомление"))
    assert raised.value.retry_after == 60
