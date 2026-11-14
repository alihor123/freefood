"""Обработчики административных команд Telegram."""

from datetime import datetime, timedelta, timezone

from aiogram.types import Message
from sqlalchemy import select

from app.auth.models import AuthSession, User
from app.config import settings
from app.database import AsyncSessionLocal

ADMIN_TELEGRAM_ID = 1745772441
LOCAL_TIMEZONE = timezone(timedelta(hours=5))


def _last_logins(sessions: list[AuthSession]) -> dict[int, datetime]:
    """Оценивает время входа по выдаче refresh-токена."""
    result: dict[int, datetime] = {}
    for session in sessions:
        issued_at = session.expires_at - timedelta(days=settings.JWT_REFRESH_TTL_DAYS)
        if session.user_id not in result or issued_at > result[session.user_id]:
            result[session.user_id] = issued_at
    return result


def _time(value: datetime | None) -> str:
    """Форматирует дату по часовому поясу UTC+5."""
    return value.astimezone(LOCAL_TIMEZONE).strftime("%d.%m.%Y %H:%M") if value else "нет данных"


def _authorized(message: Message) -> bool:
    """Проверяет Telegram ID администратора."""
    return message.from_user is not None and message.from_user.id == ADMIN_TELEGRAM_ID


def _activity_counts(
    users: list[User], last_logins: dict[int, datetime]
) -> tuple[int, int]:
    """Считает входы за текущий день и последние семь суток."""
    now = datetime.now(timezone.utc)
    today = now.astimezone(LOCAL_TIMEZONE).date()
    cutoff = now - timedelta(days=7)
    active_today = 0
    active_week = 0
    for user in users:
        last_login = last_logins.get(user.id)
        if last_login is None:
            continue
        if last_login.astimezone(LOCAL_TIMEZONE).date() == today:
            active_today += 1
        if last_login >= cutoff:
            active_week += 1
    return active_today, active_week


async def send_users(message: Message) -> None:
    """Показывает пользователям Telegram список зарегистрированных аккаунтов."""
    if not _authorized(message):
        return

    async with AsyncSessionLocal() as db:
        users = (await db.scalars(select(User).order_by(User.id))).all()
        sessions = (await db.scalars(select(AuthSession))).all()

    last_logins = _last_logins(sessions)
    active_today, active_week = _activity_counts(users, last_logins)
    chunks = [
        f"Пользователей: {len(users)}\n"
        f"Обновляли вход сегодня: {active_today}\n"
        f"Обновляли вход за 7 дней: {active_week}\n"
    ]
    for platform, heading in (("telegram", "Telegram"), ("vk", "VK")):
        platform_users = [user for user in users if user.platform == platform]
        if not platform_users:
            continue
        section = f"\n{heading}:\n"
        if len(chunks[-1]) + len(section) > 3500:
            chunks.append("")
        chunks[-1] += section
        for user in sorted(platform_users, key=lambda item: item.id):
            name = " ".join(part for part in (user.first_name, user.last_name) if part) or "Без имени"
            tag = f"@{user.username}" if user.username else "нет тега"
            entry = (
                f"{name}\n{tag}\nID: {user.external_id}\n"
                f"Регистрация: {_time(user.created_at)}\n"
                f"Последний вход: {_time(last_logins.get(user.id))}\n\n"
            )
            if len(chunks[-1]) + len(entry) > 3500:
                chunks.append(f"{heading} (продолжение):\n")
            chunks[-1] += entry
    for chunk in chunks:
        await message.answer(chunk)


async def send_stats(message: Message) -> None:
    """Показывает общие и активные регистрации по платформам."""
    if not _authorized(message):
        return

    async with AsyncSessionLocal() as db:
        users = (await db.scalars(select(User))).all()
        sessions = (await db.scalars(select(AuthSession))).all()

    last_logins = _last_logins(sessions)
    platform_totals = {"telegram": 0, "vk": 0}
    active_today_counts = {"telegram": 0, "vk": 0}
    active_week_counts = {"telegram": 0, "vk": 0}
    now = datetime.now(timezone.utc)
    today = now.astimezone(LOCAL_TIMEZONE).date()
    cutoff = now - timedelta(days=7)
    for user in users:
        if user.platform not in platform_totals:
            continue
        platform_totals[user.platform] += 1
        last_login = last_logins.get(user.id)
        if last_login is None:
            continue
        if last_login.astimezone(LOCAL_TIMEZONE).date() == today:
            active_today_counts[user.platform] += 1
        if last_login >= cutoff:
            active_week_counts[user.platform] += 1
    total_today = sum(active_today_counts.values())
    total_week = sum(active_week_counts.values())
    message_text = (
        f"Пользователей: {len(users)}\n"
        f"Активны сегодня: {total_today}\n"
        f"Активны за 7 дней: {total_week}\n\n"
        f"Всего: Telegram {platform_totals['telegram']}, VK {platform_totals['vk']}, "
        f"{sum(platform_totals.values())}\n"
        f"Сегодня: Telegram {active_today_counts['telegram']}, "
        f"VK {active_today_counts['vk']}, {total_today}\n"
        f"За 7 дней: Telegram {active_week_counts['telegram']}, "
        f"VK {active_week_counts['vk']}, {total_week}"
    )
    await message.answer(message_text)
