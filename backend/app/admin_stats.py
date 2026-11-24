"""Обработчики административных отчётов Telegram и VK."""

from datetime import datetime, timedelta, timezone

from aiogram.enums import ParseMode
from aiogram.types import Message
from sqlalchemy import select

from app.auth.models import AuthSession, User
from app.config import settings
from app.database import AsyncSessionLocal

LOCAL_TIMEZONE = timezone(timedelta(hours=5))


def _admin_ids(value: str) -> set[int]:
    """Преобразует список ID из настройки в числа."""
    result = set()
    for item in value.split(","):
        try:
            result.add(int(item.strip()))
        except ValueError:
            continue
    return result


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
    """Проверяет ID администратора Telegram и ограничивает команды личным чатом."""
    return (
        message.from_user is not None
        and message.chat.type == "private"
        and message.from_user.id in _admin_ids(settings.TELEGRAM_ADMIN_IDS)
    )


def authorized_vk_message(message) -> bool:
    """Проверяет администратора VK и личный диалог с ботом."""
    return (
        message.peer_id == message.from_id
        and message.from_id in _admin_ids(settings.VK_ADMIN_IDS)
    )


def _login_activity(last_login: datetime, now: datetime) -> tuple[bool, bool]:
    """Определяет активность пользователя за день и последние семь суток."""
    is_today = last_login.astimezone(LOCAL_TIMEZONE).date() == now.astimezone(LOCAL_TIMEZONE).date()
    is_within_week = last_login >= now - timedelta(days=7)
    return is_today, is_within_week


def _activity_counts(
    users: list[User], last_logins: dict[int, datetime]
) -> tuple[int, int]:
    """Считает входы за текущий день и последние семь суток."""
    now = datetime.now(timezone.utc)
    active_today = 0
    active_week = 0
    for user in users:
        last_login = last_logins.get(user.id)
        if last_login is None:
            continue
        is_today, is_within_week = _login_activity(last_login, now)
        if is_today:
            active_today += 1
        if is_within_week:
            active_week += 1
    return active_today, active_week


async def users_report() -> list[str]:
    """Собирает текстовый список пользователей для обеих платформ."""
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
    return chunks


async def send_users(message: Message) -> None:
    """Отправляет список пользователей администратору Telegram."""
    if not _authorized(message):
        return
    for chunk in await users_report():
        await message.answer(chunk)


async def stats_report(html: bool = False) -> str:
    """Собирает общую статистику в plain text или HTML для Telegram."""
    async with AsyncSessionLocal() as db:
        users = (await db.scalars(select(User))).all()
        sessions = (await db.scalars(select(AuthSession))).all()

    last_logins = _last_logins(sessions)
    platform_totals = {"telegram": 0, "vk": 0}
    active_today_counts = {"telegram": 0, "vk": 0}
    active_week_counts = {"telegram": 0, "vk": 0}
    now = datetime.now(timezone.utc)
    for user in users:
        if user.platform not in platform_totals:
            continue
        platform_totals[user.platform] += 1
        last_login = last_logins.get(user.id)
        if last_login is None:
            continue
        is_today, is_within_week = _login_activity(last_login, now)
        if is_today:
            active_today_counts[user.platform] += 1
        if is_within_week:
            active_week_counts[user.platform] += 1
    total_today = sum(active_today_counts.values())
    total_week = sum(active_week_counts.values())
    # В Telegram выделяются только слова заголовка, а эмодзи остаются обычным текстом.
    def title(text: str) -> str:
        """Возвращает заголовок с HTML-разметкой, если она включена."""
        return f"<b>{text}</b>" if html else text

    message_text = (
        f"👥 {title('Пользователей')}\n"
        f"Telegram: {platform_totals['telegram']}\n"
        f"VK: {platform_totals['vk']}\n"
        f"Всего: {sum(platform_totals.values())}\n\n"
        f"📅 {title('Активных сегодня')}\n"
        f"Telegram: {active_today_counts['telegram']}\n"
        f"VK: {active_today_counts['vk']}\n"
        f"Всего: {total_today}\n\n"
        f"📊 {title('Активных за 7 дней')}\n"
        f"Telegram: {active_week_counts['telegram']}\n"
        f"VK: {active_week_counts['vk']}\n"
        f"Всего: {total_week}"
    )
    return message_text


async def send_stats(message: Message) -> None:
    """Отправляет статистику администратору Telegram."""
    if not _authorized(message):
        return
    await message.answer(await stats_report(html=True), parse_mode=ParseMode.HTML)
