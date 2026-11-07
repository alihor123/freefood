"""Маршруты каталога."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import service
from app.catalog.schemas import (
    CategoryFilters,
    CategoryListResponse,
    ProductDetail,
    ProductFilters,
    ProductListResponse,
    StoreListResponse,
)
from app.database import get_db


catalog_router = APIRouter(tags=["Каталог"])


@catalog_router.get("/stores", response_model=StoreListResponse)
async def get_stores(db: AsyncSession = Depends(get_db)) -> StoreListResponse:
    """Список магазинов каталога."""
    return await service.list_stores(db)


@catalog_router.get("/categories", response_model=CategoryListResponse)
async def get_categories(
    filters: Annotated[CategoryFilters, Query()],
    db: AsyncSession = Depends(get_db),
) -> CategoryListResponse:
    """Категории каталога."""
    return await service.list_categories(filters, db)


@catalog_router.get("/products", response_model=ProductListResponse)
async def get_products(
    filters: Annotated[ProductFilters, Query()],
    db: AsyncSession = Depends(get_db),
) -> ProductListResponse:
    """Страница товаров по заданным фильтрам."""
    return await service.list_products(filters, db)


@catalog_router.get("/products/{product_id}", response_model=ProductDetail)
async def get_product(
    product_id: int = Path(gt=0),
    db: AsyncSession = Depends(get_db),
) -> ProductDetail:
    """Карточка товара."""
    return await service.get_product(product_id, db)
