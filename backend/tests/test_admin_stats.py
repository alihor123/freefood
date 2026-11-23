from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.admin_stats import (
    _authorized,
    authorized_vk_message,
    send_stats,
    send_users,
    stats_report,
)
from app.auth.models import AuthSession, User
from app.config import settings
from app.database import AsyncSessionLocal
from app.vk_bot import vk_bot_lifespan


class FakeMessage:
    def __init__(self, user_id: int, chat_type: str = "private"):
        """Инициализирует объект и его параметры."""
        self.from_user = SimpleNamespace(id=user_id)
        self.chat = SimpleNamespace(type=chat_type)
        self.answers: list[str] = []
        self.answer_options: list[dict] = []

    async def answer(self, text: str, **kwargs):
        """Сохраняет ответ тестового сообщения."""
        self.answers.append(text)
        self.answer_options.append(kwargs)


async def _add_account(
    *,
    platform: str,
    external_id: int,
    first_name: str,
    last_name: str | None,
    username: str | None,
    created_at: datetime,
    last_login: datetime | None,
) -> None:
    """Добавляет тестовый аккаунт с заданными данными."""
    async with AsyncSessionLocal() as db:
        user = User(
            platform=platform,
            external_id=external_id,
            first_name=first_name,
            last_name=last_name,
            username=username,
            created_at=created_at,
        )
        db.add(user)
        await db.flush()
        if last_login is not None:
            db.add(
                AuthSession(
                    id=f"session-{platform}-{external_id}",
                    user_id=user.id,
                    device_id=f"device-{platform}-{external_id}",
                    refresh_token_hash=f"hash-{platform}-{external_id}",
                    created_at=last_login,
                    expires_at=last_login
                    + timedelta(days=settings.JWT_REFRESH_TTL_DAYS),
                )
            )
        await db.commit()


@pytest.fixture
def stats_accounts(client):
    """Создаёт аккаунты и события для тестов статистики."""
    now = datetime.now(timezone.utc)
    created = now - timedelta(days=30)
    client.portal.call(
        lambda: _add_account(
            platform="telegram",
            external_id=101,
            first_name="Алексей",
            last_name="Петров",
            username="alex",
            created_at=created,
            last_login=now - timedelta(minutes=10),
        )
    )
    client.portal.call(
        lambda: _add_account(
            platform="telegram",
            external_id=102,
            first_name="Мария",
            last_name=None,
            username=None,
            created_at=created,
            last_login=now - timedelta(days=3),
        )
    )
    client.portal.call(
        lambda: _add_account(
            platform="telegram",
            external_id=103,
            first_name="Давид",
            last_name=None,
            username="old_user",
            created_at=created,
            last_login=now - timedelta(days=8),
        )
    )
    client.portal.call(
        lambda: _add_account(
            platform="vk",
            external_id=201,
            first_name="Ирина",
            last_name="Сидорова",
            username="irina_vk",
            created_at=created,
            last_login=now - timedelta(minutes=20),
        )
    )
    client.portal.call(
        lambda: _add_account(
            platform="vk",
            external_id=202,
            first_name="Олег",
            last_name=None,
            username=None,
            created_at=created,
            last_login=now - timedelta(days=8),
        )
    )


def test_users_lists_platform_sections_and_account_details(client, stats_accounts):
    """Проверяет сценарий: users lists platform sections and account details."""
    message = FakeMessage(1745772441)

    client.portal.call(send_users, message)

    text = "\n".join(message.answers)
    assert text.index("Telegram:") < text.index("VK:")
    assert "Алексей Петров\n@alex\nID: 101" in text
    assert "Ирина Сидорова\n@irina_vk\nID: 201" in text
    assert "Мария\nнет тега\nID: 102" in text
    assert "Регистрация:" in text
    assert "Последний вход:" in text
    assert "Пользователей: 5" in text
    assert "Обновляли вход сегодня: 2" in text
    assert "Обновляли вход за 7 дней: 3" in text


def test_stats_counts_platform_and_activity_without_names(client, stats_accounts):
    """Проверяет сценарий: stats counts platform and activity without names."""
    message = FakeMessage(1745772441)

    client.portal.call(send_stats, message)

    result = "\n".join(message.answers)
    assert result == (
        "👥 <b>Пользователей</b>\n"
        "Telegram: 3\nVK: 2\nВсего: 5\n\n"
        "📅 <b>Активных сегодня</b>\n"
        "Telegram: 1\nVK: 1\nВсего: 2\n\n"
        "📊 <b>Активных за 7 дней</b>\n"
        "Telegram: 2\nVK: 1\nВсего: 3"
    )
    assert message.answer_options == [{"parse_mode": "HTML"}]
    assert "Алексей" not in result
    assert "irina_vk" not in result


def test_vk_stats_report_is_plain_text(client, stats_accounts):
    """Проверяет сценарий: vk stats report is plain text."""
    result = client.portal.call(stats_report)

    assert result.startswith("👥 Пользователей\n")
    assert "<b>" not in result
    assert "</b>" not in result


@pytest.mark.parametrize("handler", [send_users, send_stats])
def test_admin_commands_ignore_non_admin(client, handler):
    """Проверяет сценарий: admin commands ignore non admin."""
    message = FakeMessage(123)

    client.portal.call(handler, message)

    assert message.answers == []


def test_admin_ids_are_separate_comma_separated_lists(monkeypatch):
    """Проверяет сценарий: admin ids are separate comma separated lists."""
    monkeypatch.setattr(settings, "TELEGRAM_ADMIN_IDS", "11, 22")
    monkeypatch.setattr(settings, "VK_ADMIN_IDS", "33")

    assert _authorized(FakeMessage(22))
    assert not _authorized(FakeMessage(33))
    assert authorized_vk_message(SimpleNamespace(peer_id=33, from_id=33))
    assert not authorized_vk_message(SimpleNamespace(peer_id=22, from_id=22))


@pytest.mark.parametrize("handler", [send_users, send_stats])
def test_telegram_admin_commands_ignore_group_chats(client, handler):
    """Проверяет сценарий: telegram admin commands ignore group chats."""
    message = FakeMessage(1745772441, chat_type="group")

    client.portal.call(handler, message)

    assert message.answers == []


def test_vk_admin_commands_require_private_chat(monkeypatch):
    """Проверяет сценарий: vk admin commands require private chat."""
    monkeypatch.setattr(settings, "VK_ADMIN_IDS", "33")

    assert authorized_vk_message(SimpleNamespace(peer_id=33, from_id=33))
    assert not authorized_vk_message(SimpleNamespace(peer_id=987, from_id=33))


def test_vk_lifespan_yields_none_without_credentials(monkeypatch):
    """Проверяет сценарий: vk lifespan yields none without credentials."""
    monkeypatch.setattr(settings, "VK_BOT_TOKEN", "")
    monkeypatch.setattr(settings, "VK_GROUP_ID", 0)
    monkeypatch.setattr(settings, "VK_APP_ID", 0)

    async def run():
        """Запускает переданную асинхронную операцию."""
        async with vk_bot_lifespan() as api:
            assert api is None

    import asyncio

    asyncio.run(run())


def test_vk_bot_constructs_with_configured_community(monkeypatch):
    """Ловит несовместимое создание polling до запуска реальных запросов VK."""
    from vkbottle import BotPolling
    from app.vk_bot import create_vk_bot

    monkeypatch.setattr(settings, "VK_BOT_TOKEN", "test-community-token")
    monkeypatch.setattr(settings, "VK_GROUP_ID", 123456)
    monkeypatch.setattr(settings, "VK_APP_ID", 654321)
    bot = create_vk_bot()
    assert isinstance(bot.polling, BotPolling)
    assert bot.polling.api is bot.api


def test_vk_polling_saves_position_next_to_database(monkeypatch, tmp_path):
    """Позиция Long Poll переживает смену релиза и не требует записи в его папку."""
    import json
    from app.vk_bot import VkBotPolling

    monkeypatch.setattr(settings, "DATABASE_NAME", str(tmp_path / "freefood.db"))
    polling = VkBotPolling(group_id=123456, skip_old_events=False)
    polling.save_server_ts({"ts": "42"})
    assert polling.ts_state_path == tmp_path / "vk-bot" / "123456.json"
    assert json.loads(polling.ts_state_path.read_text()) == {"ts": "42"}
    assert polling.restore_server_ts({"ts": "43"})["ts"] == "42"
