"""Маршруты каталога."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import PositiveInt
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.catalog import offer_refresh, queries
from app.catalog.schemas import (
    CategoryFilters,
    CategoryListResponse,
    CatalogFiltersResponse,
    LocationListResponse,
    ProductDetail,
    ProductFilters,
    ProductListResponse,
    ProductOfferRefreshRequest,
    ProductOfferRefreshResponse,
    StoreListResponse,
)
from app.database import get_db
from app.favorites.models import FavoriteLocation
from app.cities.availability import city_is_enabled


async def require_catalog_city(user: User = Depends(get_current_user)) -> None:
    """Проверяет уже загруженный город профиля без дополнительного SQL-запроса."""
    if not city_is_enabled(user.city.code):
        raise HTTPException(status_code=403, detail="Город недоступен")


catalog_router = APIRouter(
    tags=["Каталог"], dependencies=[Depends(require_catalog_city)]
)


@catalog_router.get("/locations", response_model=LocationListResponse)
async def get_locations(
    store_ids: Annotated[list[PositiveInt] | None, Query()] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> LocationListResponse:
    """Активные точки города для фильтра по адресу."""
    return await queries.list_locations(user.city_id, db, store_ids)


@catalog_router.get("/catalog/filters", response_model=CatalogFiltersResponse)
async def get_catalog_filters(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> CatalogFiltersResponse:
    """Справочники фильтров каталога для выбранного города."""
    return await queries.get_catalog_filters(user.city_id, db)


@catalog_router.get("/stores", response_model=StoreListResponse)
async def get_stores(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> StoreListResponse:
    """Список магазинов каталога."""
    return await queries.list_stores(user.city_id, db)


@catalog_router.get("/categories", response_model=CategoryListResponse)
async def get_categories(
    filters: Annotated[CategoryFilters, Query()],
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CategoryListResponse:
    """Категории каталога."""
    return await queries.list_categories(filters, user.city_id, db)


@catalog_router.get("/products", response_model=ProductListResponse)
async def get_products(
    filters: Annotated[ProductFilters, Query()],
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProductListResponse:
    """Страница товаров по заданным фильтрам."""
    favorite_location_ids = set(
        await db.scalars(
            select(FavoriteLocation.location_id).where(
                FavoriteLocation.user_id == user.id
            )
        )
    )
    return await queries.list_products(
        filters, user.city_id, db, favorite_location_ids
    )


@catalog_router.get("/products/{product_id}", response_model=ProductDetail)
async def get_product(
    product_id: int = Path(gt=0),
    location_ids: Annotated[list[PositiveInt] | None, Query()] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProductDetail:
    """Карточка товара."""
    favorite_location_ids = set(
        await db.scalars(
            select(FavoriteLocation.location_id).where(
                FavoriteLocation.user_id == user.id
            )
        )
    )
    return await queries.get_product(
        product_id,
        user.city_id,
        db,
        location_ids=favorite_location_ids,
        selected_location_ids=(set(location_ids) if location_ids is not None else None),
    )


@catalog_router.post(
    "/products/{product_id}/offers/refresh",
    response_model=ProductOfferRefreshResponse,
)
async def refresh_product_offer(
    payload: ProductOfferRefreshRequest,
    product_id: int = Path(gt=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProductOfferRefreshResponse:
    """Проверяет следующую устаревшую точку товара."""
    return await offer_refresh.refresh_product_offer(
        product_id,
        user.city_id,
        payload.after_location_id,
        user.id,
        db,
        scope=payload.scope,
        location_ids=(set(payload.location_ids) if payload.location_ids is not None else None),
    )
