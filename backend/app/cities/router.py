import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.catalog.sync import update_catalog
from app.cities.models import City, CityCatalogState
from app.cities.schemas import CitySelection, CityStatus
from app.cities.service import city_has_locations, city_is_enabled
from app.config import settings
from app.database import get_db
from app.notifications.models import Notification
from app.favorites.service import city_directory, replace_favorites
from app.favorites.models import UserCitySettings


logger = logging.getLogger(__name__)
cities_router = APIRouter(prefix="/cities", tags=["Cities"])


async def _load_city_catalog(city_id: int, jobs: dict) -> None:
    """Загружает первый каталог и освобождает запись о выполняемой задаче."""
    try:
        await update_catalog(city_id=city_id)
    except Exception:
        logger.exception("Не удалось загрузить каталог города %s", city_id)
    finally:
        jobs.pop(city_id, None)


async def _city_status(
    city: City, request: Request, db: AsyncSession, *, retry: bool = False
) -> CityStatus:
    """Первый визит запускает одну общую загрузку для всех пользователей города."""
    if not city_is_enabled(city.code):
        return CityStatus(city=city, status="failed")
    states = list(
        await db.scalars(
            select(CityCatalogState).where(CityCatalogState.city_id == city.id)
        )
    )
    if any(state.last_success_at is not None for state in states):
        return CityStatus(city=city, status="ready")
    has_preview = any(state.status == "partial" for state in states)
    if not await db.scalar(
        select(City.id).where(City.id == city.id, city_has_locations())
    ):
        return CityStatus(city=city, status="failed")
    jobs = request.app.state.city_catalog_jobs
    if city.id in jobs:
        return CityStatus(city=city, status="ready" if has_preview else "loading")
    if not settings.CATALOG_UPDATE_ENABLED or (
        not retry and any(state.status == "failed" for state in states)
    ):
        return CityStatus(city=city, status="ready" if has_preview else "failed")
    jobs[city.id] = asyncio.create_task(_load_city_catalog(city.id, jobs))
    return CityStatus(city=city, status="ready" if has_preview else "loading")


@cities_router.get("")
async def cities(
    search: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Ищет города по названию и возвращает одну страницу."""
    return await city_directory(search, page, page_size, db)


@cities_router.get("/current/status")
async def current_city_status(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CityStatus:
    """Возвращает город пользователя и состояние первой загрузки."""
    return await _city_status(user.city, request, db)


@cities_router.post("/select")
async def select_city(
    body: CitySelection,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CityStatus:
    """Переключает каталог и отслеживания пользователя на выбранный город."""
    city = await db.scalar(
        select(City).where(City.id == body.city_id, city_has_locations())
    )
    if city is None:
        raise HTTPException(status_code=404, detail="Город недоступен")
    # Сериализуем смену города с изменениями избранного этого пользователя.
    await db.execute(update(User).where(User.id == user.id).values(id=User.id))
    await db.refresh(user, ["city_id"])
    if user.city_id != city.id:
        user.city = city
        if await db.get(UserCitySettings, (user.id, city.id)) is None:
            await replace_favorites(db, user, city.id, [], randomize=True)
        await db.execute(
            update(Notification)
            .where(
                Notification.user_id == user.id,
                Notification.city_id != city.id,
                Notification.status.in_(("pending", "sending")),
            )
            .values(status="cancelled", claimed_at=None, next_attempt_at=None)
        )
        await db.commit()
    return await _city_status(city, request, db, retry=True)
