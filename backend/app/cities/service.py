from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Store, StoreLocation
from app.cities.models import City, CityCatalogState, KHANTY_CITY_ID, MOSCOW_CITY_ID
from app.config import settings


async def default_city(db: AsyncSession) -> City:
    """Выбирает Москву после первой успешной загрузки её каталога."""
    moscow_ready = await db.scalar(
        select(CityCatalogState.city_id)
        .where(
            CityCatalogState.city_id == MOSCOW_CITY_ID,
            CityCatalogState.last_success_at.is_not(None),
        )
        .limit(1)
    )
    return await db.get_one(City, moscow_ready or KHANTY_CITY_ID)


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
    if settings.CITY_PILOT_CODES:
        return locations & City.code.in_(settings.CITY_PILOT_CODES.split(","))
    return locations
