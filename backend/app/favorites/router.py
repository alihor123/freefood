import random

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.catalog.models import StoreLocation
from app.database import get_db
from app.favorites import service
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
    return await service.list_stores(city_id, db, selected)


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
                .where(StoreLocation.store_id == store_id)
            )
        ).all()
    )
    return await service.location_page(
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
    await service.set_favorite(db, user, location_id, payload.selected)
    return {"selected": payload.selected}


@registration_router.post("/cities")
async def registration_cities(
    payload: RegistrationCityRequest, db: AsyncSession = Depends(get_db)
):
    """Возвращает страницу городов после проверки Telegram initData."""
    await service.registration_user(payload.init_data, db)
    return await service.city_directory(
        payload.search, payload.page, payload.page_size, db
    )


@registration_router.post("/stores")
async def registration_stores(
    payload: RegistrationStoresRequest, db: AsyncSession = Depends(get_db)
):
    """Возвращает сети и временный случайный выбор точек."""
    await service.registration_user(payload.init_data, db)
    result = await service.list_stores(payload.city_id, db)
    for store in result["items"]:
        all_ids = (
            await db.scalars(
                select(StoreLocation.id)
                .where(
                    StoreLocation.city_id == payload.city_id,
                    StoreLocation.store_id == store["id"],
                    StoreLocation.is_active,
                )
                .order_by(StoreLocation.id)
            )
        ).all()
        store["selected_location_ids"] = random.sample(
            list(all_ids), min(len(all_ids), result["limit"])
        )
    return result


@registration_router.post("/locations")
async def registration_locations(
    payload: RegistrationLocationsRequest, db: AsyncSession = Depends(get_db)
):
    """Возвращает страницу точек для выбранного города и сети."""
    await service.registration_user(payload.init_data, db)
    return await service.location_page(
        payload.city_id,
        payload.store_id,
        db,
        search=payload.search,
        page=payload.page,
        page_size=payload.page_size,
        selected_ids=payload.selected_location_ids,
    )


favorites_router.include_router(registration_router)
