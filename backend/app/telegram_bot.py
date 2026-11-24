"""Telegram-бот для открытия Mini App через /start."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)
from aiogram.utils.token import TokenValidationError
from app.config import settings
from app.admin_stats import send_stats, send_users


logger = logging.getLogger(__name__)
MAGNIT_DEBUG_CHAT_ID = 1745772441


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
                await bot.send_message(chat_id=MAGNIT_DEBUG_CHAT_ID, text=message)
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
        "👋 Добро пожаловать в Продукты Даром!\n"
        "🛒 Находи скидки в магазине и получай уведомления о снижении цен.",
        reply_markup=keyboard,
    )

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
    if not settings.TELEGRAM_BOT_TOKEN.strip():
        yield None
        return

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
        dispatcher.message.register(send_stats, Command("stats"), F.chat.type == "private")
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
