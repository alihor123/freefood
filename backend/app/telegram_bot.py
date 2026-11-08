"""Telegram-бот для открытия Mini App через /start."""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)


logger = logging.getLogger(__name__)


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


async def poll_bot(token: str, dispatcher: Dispatcher) -> None:
    """Получает команды, пока FastAPI работает, и закрывает сессию бота."""
    try:
        async with Bot(token).context() as bot:
            await dispatcher.start_polling(
                bot,
                handle_signals=False,
                close_bot_session=False,
                handle_as_tasks=False,
            )
    except Exception as error:
        logger.error("Telegram-бот остановлен: %s", type(error).__name__)


@asynccontextmanager
async def telegram_bot_lifespan(token: str, mini_app_url: str | None):
    """Запускает бота с настроенным адресом и останавливает его вместе с API."""
    if mini_app_url is None:
        yield
        return

    dispatcher = Dispatcher(mini_app_url=mini_app_url)
    dispatcher.message.register(send_welcome, CommandStart(), F.chat.type == "private")
    task = asyncio.create_task(poll_bot(token, dispatcher), name="telegram-bot")
    try:
        yield
    finally:
        if not task.done():
            try:
                await asyncio.wait_for(dispatcher.stop_polling(), timeout=5)
            except (RuntimeError, TimeoutError):
                task.cancel()
        with suppress(asyncio.CancelledError):
            await task
