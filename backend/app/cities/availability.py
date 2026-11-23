from fastapi import HTTPException
from sqlalchemy import select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Store, StoreLocation
from app.cities.models import City, CityCatalogState, KHANTY_CITY_ID, MOSCOW_CITY_ID
from app.config import settings


async def default_city(db: AsyncSession) -> City:
    """Выбирает доступный город, предпочитая готовую Москву и Ханты-Мансийск."""
    available = list(
        await db.scalars(
            select(City)
            .where(city_has_locations())
            .order_by(City.id)
        )
    )
    if not available:
        raise HTTPException(status_code=503, detail="Нет доступных городов")

    available_by_id = {city.id: city for city in available}
    moscow_ready = await db.scalar(
        select(CityCatalogState.city_id).where(
            CityCatalogState.city_id == MOSCOW_CITY_ID,
            CityCatalogState.last_success_at.is_not(None),
        )
    )
    if moscow_ready in available_by_id:
        return available_by_id[moscow_ready]
    if KHANTY_CITY_ID in available_by_id:
        return available_by_id[KHANTY_CITY_ID]
    return available[0]


def city_has_locations():
    """Показывает города, где сеть поддерживает хотя бы одну точку."""
    locations = (
        select(StoreLocation.id)
        .join(Store)
        .where(
            StoreLocation.city_id == City.id, StoreLocation.is_active, Store.is_active
        )
        .exists()
    )
    return locations & city_is_enabled_query()


def city_is_enabled(code: str | None) -> bool:
    """Проверяет, разрешён ли город текущим списком пилотных кодов."""
    allowed_codes = settings.city_pilot_codes
    return not allowed_codes or (code is not None and code in allowed_codes)


def city_is_enabled_query(code_column=City.code):
    """Возвращает SQL-условие для общего фильтра пилотных городов."""
    allowed_codes = settings.city_pilot_codes
    return code_column.in_(allowed_codes) if allowed_codes else true()
