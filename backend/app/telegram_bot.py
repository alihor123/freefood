"""Telegram-бот для открытия Mini App через /start."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from html import escape

from aiogram import Bot, Dispatcher, F
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)
from aiogram.utils.token import TokenValidationError
from sqlalchemy import select

from app.auth.models import AuthSession, User
from app.config import settings
from app.database import AsyncSessionLocal


logger = logging.getLogger(__name__)


async def send_magnit_debug_alert(
    status: int, reason: str, method: str, path: str, retry_after: str | None
) -> None:
    """Отправляет отладочное сообщение при ограничении со стороны Магнита."""
    occurred_at = datetime.now(timezone(timedelta(hours=5)))
    message = (
        f"Магнит ответил HTTP {status}\n"
        f"Причина: {reason}\n"
        f"Запрос: {method} {path}\n"
        f"Время: {occurred_at:%d.%m.%Y %H:%M:%S} (UTC+5)"
    )
    if retry_after:
        message += f"\nRetry-After: {retry_after}"

    try:
        async with asyncio.timeout(3):
            session = AiohttpSession(proxy=settings.TELEGRAM_PROXY_URL.strip() or None)
            async with session:
                bot = Bot(settings.TELEGRAM_BOT_TOKEN, session=session)
                await bot.send_message(chat_id=1745772441, text=message)
    except Exception as error:
        logger.warning("Отладочное уведомление Магнита не доставлено: %s", type(error).__name__)


async def send_welcome(message: Message, mini_app_url: str) -> None:
    """Отправляет краткое приветствие и кнопку открытия приложения."""
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Открыть приложение", web_app=WebAppInfo(url=mini_app_url)
                )
            ]
        ]
    )
    await message.answer(
        "👋 Добро пожаловать в <b>Продукты Даром</b>!\n"
        "🛒 Находи скидки в магазине и получай уведомления о снижении цен.",
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


ADMIN_TELEGRAM_ID = 1745772441
LOCAL_TIMEZONE = timezone(timedelta(hours=5))


def format_user_time(value: datetime | None) -> str:
    """Показывает время в часовом поясе владельца бота."""
    return value.astimezone(LOCAL_TIMEZONE).strftime("%d.%m.%Y %H:%M") if value else "нет данных"


async def send_users(message: Message) -> None:
    """Показывает владельцу пользователей и последнюю выдачу их токена."""
    if message.from_user is None or message.from_user.id != ADMIN_TELEGRAM_ID:
        return

    async with AsyncSessionLocal() as db:
        users = (await db.scalars(select(User).order_by(User.id))).all()
        sessions = (await db.scalars(select(AuthSession))).all()

    last_auth: dict[int, datetime] = {}
    for session in sessions:
        token_issued_at = session.expires_at - timedelta(days=settings.JWT_REFRESH_TTL_DAYS)
        if session.user_id not in last_auth or token_issued_at > last_auth[session.user_id]:
            last_auth[session.user_id] = token_issued_at

    now = datetime.now(timezone.utc)
    today = now.astimezone(LOCAL_TIMEZONE).date()
    active_today = sum(value.astimezone(LOCAL_TIMEZONE).date() == today for value in last_auth.values())
    active_week = sum(value >= now - timedelta(days=7) for value in last_auth.values())
    header = (
        f"Пользователей: {len(users)}\n"
        f"Обновляли вход сегодня: {active_today}\n"
        f"Обновляли вход за 7 дней: {active_week}\n\n"
    )
    lines = []
    for user in users:
        name = escape(" ".join(part for part in (user.first_name, user.last_name) if part))
        tag = f"@{escape(user.username)}" if user.username else "тега нет"
        lines.append(
            f"<b>{name}</b> — {tag}\n"
            f"Telegram ID: <code>{user.telegram_id}</code> · ID в БД: {user.id}\n"
            f"Регистрация: {format_user_time(user.created_at)}\n"
            f"Последняя выдача токена: {format_user_time(last_auth.get(user.id))}\n\n"
        )

    # Telegram ограничивает длину сообщения, поэтому длинный список делим на части.
    chunk = header
    for line in lines:
        if len(chunk) + len(line) > 3500:
            await message.answer(chunk, parse_mode=ParseMode.HTML)
            chunk = ""
        chunk += line
    if chunk:
        await message.answer(chunk, parse_mode=ParseMode.HTML)

async def poll_bot(bot: Bot, dispatcher: Dispatcher) -> None:
    """Получает команды, пока FastAPI работает."""
    try:
        await dispatcher.start_polling(
            bot,
            handle_signals=False,
            close_bot_session=False,
            handle_as_tasks=False,
        )
    except Exception as error:
        logger.error("Telegram-бот остановлен: %s", type(error).__name__)


@asynccontextmanager
async def telegram_bot_lifespan() -> AsyncIterator[Bot | None]:
    """Открывает общую сессию для команд и уведомлений."""
    mini_app_url = settings.TELEGRAM_MINI_APP_URL
    if mini_app_url is None and not settings.NOTIFICATIONS_SEND_ENABLED:
        yield None
        return

    session = AiohttpSession(proxy=settings.TELEGRAM_PROXY_URL.strip() or None)
    try:
        bot = Bot(settings.TELEGRAM_BOT_TOKEN, session=session)
    except TokenValidationError:
        logger.error("Telegram-бот не запущен: некорректный токен")
        yield None
        return

    async with bot.context():
        if mini_app_url is None:
            yield bot
            return

        dispatcher = Dispatcher(mini_app_url=str(mini_app_url))
        dispatcher.message.register(
            send_welcome, CommandStart(), F.chat.type == "private"
        )
        dispatcher.message.register(send_users, Command("users"), F.chat.type == "private")
        task = asyncio.create_task(poll_bot(bot, dispatcher), name="telegram-bot")
        try:
            yield bot
        finally:
            if not task.done():
                try:
                    await asyncio.wait_for(dispatcher.stop_polling(), timeout=5)
                except (RuntimeError, TimeoutError):
                    task.cancel()
            with suppress(asyncio.CancelledError):
                await task
