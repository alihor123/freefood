"""Чтение каталога из локальной БД."""

import math
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Category, Product, Store, normalize_search_text
from app.catalog.schemas import (
    CategoryFilters,
    CategoryListResponse,
    CategoryRead,
    ProductDetail,
    ProductFilters,
    ProductListResponse,
    ProductSummary,
    StoreListResponse,
    StoreRead,
)


def kopecks_to_rubles(kopecks: int | None) -> Decimal | None:
    """Переводит целые копейки из БД в рубли API."""
    if kopecks is None:
        return None
    return Decimal(kopecks) / 100


def rubles_to_kopecks(rubles: Decimal, *, round_up: bool) -> int:
    """Переводит границу фильтра в копейки, не расширяя заданный диапазон."""
    kopecks = rubles * 100
    return math.ceil(kopecks) if round_up else math.floor(kopecks)


def product_summary(product: Product) -> ProductSummary:
    return ProductSummary(
        id=product.id,
        store_id=product.store_id,
        category_id=product.category_id,
        name=product.name,
        image_url=product.image_url,
        current_price=kopecks_to_rubles(product.current_price_kopecks),
        previous_price=kopecks_to_rubles(product.previous_price_kopecks),
        discount_percent=product.discount_percent,
        in_stock=product.in_stock,
        last_checked=product.last_checked,
    )


async def list_stores(db: AsyncSession) -> StoreListResponse:
    stores = (
        await db.scalars(select(Store).where(Store.is_active).order_by(Store.name))
    ).all()
    items = [StoreRead.model_validate(store) for store in stores]
    return StoreListResponse(items=items, total=len(items))


async def list_categories(
    filters: CategoryFilters, db: AsyncSession
) -> CategoryListResponse:
    """Категории активных магазинов с числом товаров в каждой."""
    product_count = (
        select(func.count(Product.id))
        .where(Product.category_id == Category.id)
        .scalar_subquery()
    )
    query = (
        select(Category, product_count)
        .join(Store, Store.id == Category.store_id)
        .where(Store.is_active)
        .order_by(Category.name, Category.id)
    )
    if filters.store_id is not None:
        query = query.where(Category.store_id == filters.store_id)

    rows = (await db.execute(query)).all()
    items = [
        CategoryRead(
            id=category.id,
            store_id=category.store_id,
            name=category.name,
            product_count=count,
        )
        for category, count in rows
    ]
    return CategoryListResponse(items=items, total=len(items))


def _filtered_products(filters: ProductFilters) -> Select[tuple[Product]]:
    query = (
        select(Product)
        .join(Store, Store.id == Product.store_id)
        .where(Store.is_active)
    )
    if filters.search is not None:
        query = query.where(
            Product.search_name.contains(
                normalize_search_text(filters.search), autoescape=True
            )
        )
    if filters.store_id is not None:
        query = query.where(Product.store_id == filters.store_id)
    if filters.category_id is not None:
        query = query.where(Product.category_id == filters.category_id)
    if filters.min_discount_percent is not None:
        query = query.where(Product.discount_percent >= filters.min_discount_percent)
    if filters.min_price is not None:
        query = query.where(
            Product.current_price_kopecks
            >= rubles_to_kopecks(filters.min_price, round_up=True)
        )
    if filters.max_price is not None:
        query = query.where(
            Product.current_price_kopecks
            <= rubles_to_kopecks(filters.max_price, round_up=False)
        )
    if filters.in_stock is not None:
        query = query.where(Product.in_stock == filters.in_stock)
    return query


SORT_ORDER = {
    "discount_desc": Product.discount_percent.desc().nulls_last(),
    "price_asc": Product.current_price_kopecks.asc().nulls_last(),
    "price_desc": Product.current_price_kopecks.desc().nulls_last(),
    "recently_checked": Product.last_checked.desc().nulls_last(),
}


async def list_products(
    filters: ProductFilters, db: AsyncSession
) -> ProductListResponse:
    query = _filtered_products(filters)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))

    # id в конце сортировки делает порядок страниц стабильным при равных значениях.
    page_query = (
        query.order_by(SORT_ORDER[filters.sort], Product.id)
        .offset((filters.page - 1) * filters.page_size)
        .limit(filters.page_size)
    )
    products = (await db.scalars(page_query)).all()
    return ProductListResponse(
        items=[product_summary(product) for product in products],
        total=total,
        page=filters.page,
        page_size=filters.page_size,
        pages=math.ceil(total / filters.page_size),
    )


async def get_product(product_id: int, db: AsyncSession) -> ProductDetail:
    product = await db.scalar(
        select(Product)
        .join(Store, Store.id == Product.store_id)
        .where(Product.id == product_id, Store.is_active)
    )
    if product is None:
        raise HTTPException(status_code=404, detail="Товар не найден")
    return ProductDetail(
        **product_summary(product).model_dump(),
        description=product.description,
    )
