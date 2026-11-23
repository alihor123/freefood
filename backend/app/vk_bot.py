"""VK-бот: приветствие и обработка разрешения на сообщения."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from vkbottle import BotPolling, Keyboard, VKApps
from vkbottle.bot import Bot, Message

from app.admin_stats import authorized_vk_message, stats_report, users_report
from app.config import BACKEND_DIR, settings

logger = logging.getLogger(__name__)
WELCOME = (
    "👋 Добро пожаловать в Продукты Даром!\n"
    "🛒 Находи скидки в магазине и получай уведомления о снижении цен."
)


class VkBotPolling(BotPolling):
    """Хранит позицию очереди рядом с БД, а не в защищённом каталоге релиза."""

    @property
    def ts_state_path(self) -> Path:
        """Возвращает путь к файлу состояния бота."""
        database = Path(settings.DATABASE_NAME)
        folder = database.parent if database.is_absolute() else BACKEND_DIR / database.parent
        return folder / "vk-bot" / f"{self.group_id}.json"


def create_vk_bot() -> Bot:
    """Создаёт бота и регистрирует обработчик приветствия."""
    bot = Bot(
        token=settings.VK_BOT_TOKEN,
        polling=VkBotPolling(group_id=settings.VK_GROUP_ID),
        skip_old_events=False,
    )

    @bot.on.message(text=["Начать", "начать", "/start"])
    async def welcome(message: Message):
        """Отправляет приветствие с кнопкой мини-приложения."""
        keyboard = Keyboard(one_time=False, inline=False)
        keyboard.add(
            VKApps(
                app_id=settings.VK_APP_ID,
                owner_id=-settings.VK_GROUP_ID,
                label="Открыть приложение",
            )
        )
        await message.answer(WELCOME, keyboard=keyboard.get_json())

    @bot.on.message(text=["/users", "/stats"])
    async def admin_report(message: Message):
        """Отправляет отчёт о пользователях или статистике."""
        if not authorized_vk_message(message):
            return
        if message.text == "/users":
            for chunk in await users_report():
                await message.answer(chunk)
        else:
            await message.answer(await stats_report())

    return bot


async def _poll(bot: Bot) -> None:
    """Запускает long poll и пишет ошибку без остановки FastAPI."""
    try:
        await bot.run_polling()
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("VK-бот остановился из-за ошибки long poll")


@asynccontextmanager
async def vk_bot_lifespan() -> AsyncIterator[object | None]:
    """Запускает long poll только при наличии основных настроек сообщества."""
    if not all((settings.VK_BOT_TOKEN, settings.VK_GROUP_ID, settings.VK_APP_ID)):
        yield None
        return

    try:
        bot = create_vk_bot()
    except Exception:
        logger.exception("VK-бот не удалось создать")
        yield None
        return

    task = asyncio.create_task(_poll(bot), name="vk-bot")
    try:
        yield bot.api
    finally:
        if not task.done():
            task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        api = getattr(bot, "api", None)
        if api is not None and hasattr(api, "http_client"):
            await api.http_client.close()
