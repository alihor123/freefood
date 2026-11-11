"""Маршруты каталога."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.catalog import offer_refresh, service
from app.catalog.schemas import (
    CategoryFilters,
    CategoryListResponse,
    ProductDetail,
    ProductFilters,
    ProductListResponse,
    ProductOfferRefreshRequest,
    ProductOfferRefreshResponse,
    StoreListResponse,
)
from app.database import get_db
from app.favorites.models import FavoriteLocation


catalog_router = APIRouter(tags=["Каталог"])


@catalog_router.get("/stores", response_model=StoreListResponse)
async def get_stores(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> StoreListResponse:
    """Список магазинов каталога."""
    return await service.list_stores(user.city_id, db)


@catalog_router.get("/categories", response_model=CategoryListResponse)
async def get_categories(
    filters: Annotated[CategoryFilters, Query()],
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CategoryListResponse:
    """Категории каталога."""
    return await service.list_categories(filters, user.city_id, db)


@catalog_router.get("/products", response_model=ProductListResponse)
async def get_products(
    filters: Annotated[ProductFilters, Query()],
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProductListResponse:
    """Страница товаров по заданным фильтрам."""
    return await service.list_products(filters, user.city_id, db)


@catalog_router.get("/products/{product_id}", response_model=ProductDetail)
async def get_product(
    product_id: int = Path(gt=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProductDetail:
    """Карточка товара."""
    location_ids = set(
        await db.scalars(
            select(FavoriteLocation.location_id).where(
                FavoriteLocation.user_id == user.id
            )
        )
    )
    return await service.get_product(
        product_id, user.city_id, db, location_ids=location_ids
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
        product_id, user.city_id, payload.after_location_id, user.id, db
    )
