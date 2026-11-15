import asyncio
import logging
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import uvicorn
from alembic import command
from alembic.config import Config
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse

from app.auth.router import auth_router
from app.catalog.router import catalog_router
from app.catalog.sync import (
    update_catalog,
    update_expanded_catalog,
    update_expanded_tracked_offers,
    update_tracked_offers,
)
from app.cities.router import cities_router
from app.config import BACKEND_DIR, settings
from app.database import engine, utc_now
from app.deploy import deploy_router
from app.exceptions import register_exception_handlers
from app.favorites.router import favorites_router
from app.notifications.router import notifications_router
from app.logging_config import setup_logging
from app.notifications.sender import send_pending_notifications
from app.tasks.cleanup import cleanup_old_sessions
from app.tracking.router import tracking_router
from app.telegram_bot import telegram_bot_lifespan
from app.vk_bot import vk_bot_lifespan


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Запускает фоновые задачи и освобождает ресурсы при остановке."""
    setup_logging()
    logger.info("API запущено")
    scheduler = AsyncIOScheduler(timezone="UTC")
    app.state.city_catalog_jobs = {}
    try:
        if settings.SESSION_CLEANUP_ENABLED:
            await cleanup_old_sessions()
            scheduler.add_job(
                cleanup_old_sessions,
                "interval",
                hours=settings.SESSION_CLEANUP_INTERVAL_HOURS,
                id="cleanup_auth_sessions",
                max_instances=1,
                coalesce=True,
            )
        if settings.CATALOG_UPDATE_ENABLED and settings.CATALOG_SCHEDULE_ENABLED:
            if settings.CATALOG_PRELOAD_ENABLED:
                scheduler.add_job(
                    update_catalog,
                    "interval",
                    hours=24,
                    next_run_time=utc_now(),
                    kwargs={"preview": True},
                    id="preload_city_catalogs",
                    max_instances=1,
                    coalesce=True,
                )
            scheduler.add_job(
                update_catalog,
                "cron",
                hour=settings.catalog_update_schedule_hours,
                minute=0,
                timezone="Europe/Moscow",
                id="update_catalog",
                max_instances=1,
                coalesce=True,
            )
            scheduler.add_job(
                update_tracked_offers,
                "cron",
                hour=settings.tracked_update_schedule_hours,
                minute=0,
                timezone="Europe/Moscow",
                id="update_tracked_offers",
                max_instances=1,
                coalesce=True,
            )
            if settings.expanded_city_codes:
                scheduler.add_job(
                    update_expanded_catalog,
                    "cron",
                    hour=settings.CATALOG_EXPANDED_UPDATE_HOURS_MSK
                    or settings.catalog_update_schedule_hours,
                    minute=0,
                    timezone="Europe/Moscow",
                    id="update_expanded_catalog",
                    max_instances=1,
                    coalesce=True,
                )
                scheduler.add_job(
                    update_expanded_tracked_offers,
                    "cron",
                    hour=settings.TRACKED_EXPANDED_UPDATE_HOURS_MSK
                    or settings.tracked_update_schedule_hours,
                    minute=0,
                    timezone="Europe/Moscow",
                    id="update_expanded_tracked_offers",
                    max_instances=1,
                    coalesce=True,
                )
        async with telegram_bot_lifespan() as bot, vk_bot_lifespan() as vk_api:
            if (bot is not None or vk_api is not None) and settings.NOTIFICATIONS_SEND_ENABLED:
                scheduler.add_job(
                    send_pending_notifications,
                    "interval",
                    args=(bot,),
                    kwargs={"vk_api": vk_api},
                    seconds=settings.NOTIFICATIONS_SEND_INTERVAL_SECONDS,
                    id="send_notifications",
                    max_instances=1,
                    coalesce=True,
                )
            if scheduler.get_jobs():
                scheduler.start()
            try:
                yield
            finally:
                if scheduler.running:
                    scheduler.shutdown(wait=False)
    finally:
        city_jobs = tuple(app.state.city_catalog_jobs.values())
        for job in city_jobs:
            job.cancel()
        await asyncio.gather(*city_jobs, return_exceptions=True)
        await engine.dispose()
        logger.info("API остановлено")


app = FastAPI(
    title="Продукты Даром — серверное API",
    version="0.1.0",
    lifespan=lifespan,
)
register_exception_handlers(app)


@app.middleware("http")
async def check_cookie_origin(request: Request, call_next):
    """Не даёт стороннему сайту менять данные с cookie пользователя."""
    if (
        settings.JWT_COOKIE_SAMESITE.lower() == "none"
        and request.method not in {"GET", "HEAD", "OPTIONS"}
        and (
            "access_token_cookie" in request.cookies
            or "refresh_token_cookie" in request.cookies
        )
    ):
        app_urls = (settings.TELEGRAM_MINI_APP_URL, settings.VK_MINI_APP_URL)
        allowed_origins = set()
        for app_url in app_urls:
            if app_url is not None:
                parsed = urlsplit(str(app_url))
                allowed_origins.add(f"{parsed.scheme}://{parsed.netloc}")
        if not allowed_origins:
            return JSONResponse({"detail": "Адрес приложения не настроен"}, status_code=503)
        # Origin принадлежит нашему фронтенду даже внутри фрейма VK или Telegram.
        if request.headers.get("origin") not in allowed_origins:
            return JSONResponse({"detail": "Недопустимый источник запроса"}, status_code=403)
    return await call_next(request)

api_router = APIRouter(prefix="/api")

api_router.include_router(auth_router)
api_router.include_router(deploy_router)
api_router.include_router(catalog_router)
api_router.include_router(cities_router)
api_router.include_router(favorites_router)
api_router.include_router(notifications_router)
api_router.include_router(tracking_router)

app.include_router(api_router)


if __name__ == "__main__":
    command.upgrade(Config(str(BACKEND_DIR / "alembic.ini")), "head")
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
