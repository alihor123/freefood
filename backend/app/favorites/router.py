from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.catalog.models import StoreLocation
from app.database import get_db
from app.favorites import locations
from app.favorites.models import FavoriteLocation
from app.favorites.schemas import (
    FavoriteSelection,
    LocationListResponse,
    RegistrationCityRequest,
    RegistrationLocationsRequest,
    RegistrationStoresRequest,
    StoreDirectoryResponse,
)


favorites_router = APIRouter(tags=["Избранные магазины"])
registration_router = APIRouter(prefix="/registration", tags=["Первичная настройка"])


@favorites_router.get(
    "/favorite-locations/stores", response_model=StoreDirectoryResponse
)
async def favorite_stores(
    city_id: int = Query(gt=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Возвращает сети и выбранные точки пользователя в его городе."""
    if city_id != user.city_id:
        raise HTTPException(status_code=400, detail="Город не совпадает с профилем")
    selected = list(
        (
            await db.scalars(
                select(FavoriteLocation.location_id).where(
                    FavoriteLocation.user_id == user.id
                )
            )
        ).all()
    )
    return await locations.list_stores(city_id, db, selected)


@favorites_router.get("/favorite-locations", response_model=LocationListResponse)
async def favorite_locations(
    store_id: int = Query(gt=0),
    search: str | None = Query(default=None, min_length=1, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Возвращает страницу точек выбранной сети."""
    ids = list(
        (
            await db.scalars(
                select(FavoriteLocation.location_id)
                .where(FavoriteLocation.user_id == user.id)
                .join(StoreLocation, StoreLocation.id == FavoriteLocation.location_id)
                .where(StoreLocation.store_id == store_id, StoreLocation.city_id == user.city_id)
            )
        ).all()
    )
    return await locations.location_page(
        user.city_id,
        store_id,
        db,
        search=search,
        page=page,
        page_size=page_size,
        selected_ids=ids,
    )


@favorites_router.put("/favorite-locations/{location_id}")
async def update_favorite(
    payload: FavoriteSelection,
    location_id: int = Path(gt=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Изменяет избранное и возвращает новое состояние точки."""
    await locations.set_favorite(db, user, location_id, payload.selected)
    return {"selected": payload.selected}


@registration_router.post("/cities")
async def registration_cities(
    payload: RegistrationCityRequest, db: AsyncSession = Depends(get_db)
):
    """Возвращает страницу городов после проверки подписанных данных платформы."""
    await locations.registration_user(payload.init_data, db, payload.platform)
    return await locations.city_directory(
        payload.search, payload.page, payload.page_size, db
    )


@registration_router.post("/stores")
async def registration_stores(
    payload: RegistrationStoresRequest, db: AsyncSession = Depends(get_db)
):
    """Возвращает сети без предварительно выбранных точек."""
    await locations.registration_user(payload.init_data, db, payload.platform)
    return await locations.list_stores(payload.city_id, db)


@registration_router.post("/locations")
async def registration_locations(
    payload: RegistrationLocationsRequest, db: AsyncSession = Depends(get_db)
):
    """Возвращает страницу точек для выбранного города и сети."""
    await locations.registration_user(payload.init_data, db, payload.platform)
    return await locations.location_page(
        payload.city_id,
        payload.store_id,
        db,
        search=payload.search,
        page=payload.page,
        page_size=payload.page_size,
        selected_ids=payload.selected_location_ids,
    )


favorites_router.include_router(registration_router)
