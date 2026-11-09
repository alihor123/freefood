"""Чтение каталога из локальной БД."""

import math
from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import Row, Select, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import (
    Category,
    Product,
    ProductOffer,
    Store,
    StoreLocation,
    normalize_search_text,
)
from app.catalog.schemas import (
    CategoryFilters,
    CategoryListResponse,
    CategoryRead,
    CatalogProductSummary,
    ProductDetail,
    ProductFilters,
    ProductListResponse,
    ProductOfferRead,
    ProductSummary,
    StoreListResponse,
    StoreRead,
)
from app.config import settings
from app.database import utc_now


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
    if filters.store_ids:
        query = query.where(Category.store_id.in_(filters.store_ids))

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


def _location_observations(now: datetime, product_id: int | None = None):
    """Собирает свежие данные по точкам и подставляет суточный снимок его адреса."""
    offer_since = now - timedelta(hours=2 * settings.TRACKED_UPDATE_INTERVAL_HOURS)
    catalog_since = now - timedelta(hours=settings.CATALOG_UPDATE_INTERVAL_HOURS)
    newer_offer = (
        select(ProductOffer.id)
        .where(
            ProductOffer.product_id == Product.id,
            ProductOffer.location_id == Product.catalog_location_id,
            ProductOffer.last_checked >= Product.last_checked,
        )
        .correlate(Product)
        .exists()
    )
    fresh_offers = (
        select(
            ProductOffer.product_id,
            ProductOffer.location_id,
            StoreLocation.address,
            ProductOffer.current_price_kopecks,
            ProductOffer.previous_price_kopecks,
            ProductOffer.discount_percent,
            ProductOffer.in_stock,
            ProductOffer.last_checked,
        )
        .join(StoreLocation, StoreLocation.id == ProductOffer.location_id)
        .where(
            StoreLocation.is_active,
            ProductOffer.last_checked >= offer_since,
            or_(
                ProductOffer.current_price_kopecks.is_not(None),
                ProductOffer.in_stock.is_not(None),
            ),
        )
    )
    newer_catalog = (
        select(Product.id)
        .where(
            Product.id == ProductOffer.product_id,
            Product.catalog_location_id == ProductOffer.location_id,
            Product.last_checked > ProductOffer.last_checked,
        )
        .correlate(ProductOffer)
        .exists()
    )
    catalog_offer = (
        select(
            Product.id.label("product_id"),
            Product.catalog_location_id.label("location_id"),
            StoreLocation.address,
            Product.current_price_kopecks,
            Product.previous_price_kopecks,
            Product.discount_percent,
            Product.in_stock,
            Product.last_checked,
        )
        .join(StoreLocation, StoreLocation.id == Product.catalog_location_id)
        .where(
            StoreLocation.is_active,
            Product.last_checked >= catalog_since,
            or_(
                Product.current_price_kopecks.is_not(None),
                Product.in_stock.is_not(None),
            ),
            ~newer_offer,
        )
    )
    fresh_offers = fresh_offers.where(~newer_catalog)
    if product_id is not None:
        fresh_offers = fresh_offers.where(ProductOffer.product_id == product_id)
        catalog_offer = catalog_offer.where(Product.id == product_id)
    return fresh_offers.union_all(catalog_offer).subquery()


def _offer_order(offers):
    return (
        offers.in_stock.desc().nulls_last(),
        offers.discount_percent.desc().nulls_last(),
        offers.current_price_kopecks.asc().nulls_last(),
        offers.location_id,
    )


def _catalog_summary(product: Product, offer: Row | None) -> CatalogProductSummary:
    return CatalogProductSummary(
        id=product.id,
        store_id=product.store_id,
        category_id=product.category_id,
        name=product.name,
        image_url=product.image_url,
        current_price=kopecks_to_rubles(offer.current_price_kopecks) if offer else None,
        previous_price=kopecks_to_rubles(offer.previous_price_kopecks)
        if offer
        else None,
        discount_percent=offer.discount_percent
        if offer and offer.in_stock is True
        else None,
        in_stock=offer.in_stock if offer else None,
        last_checked=offer.last_checked if offer else None,
        price_location_id=offer.location_id if offer else None,
        price_location_address=offer.address if offer else None,
    )


def _filtered_products(filters: ProductFilters, best_offer) -> Select:
    """Применяет фильтры товара к выдаче с одним предложением на товар."""
    query = (
        select(Product, *best_offer.c)
        .join(Store, Store.id == Product.store_id)
        .outerjoin(
            best_offer,
            (best_offer.c.product_id == Product.id) & (best_offer.c.position == 1),
        )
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
    if filters.store_ids:
        query = query.where(Product.store_id.in_(filters.store_ids))
    if filters.category_id is not None:
        query = query.where(Product.category_id == filters.category_id)
    return query


async def list_products(
    filters: ProductFilters, db: AsyncSession
) -> ProductListResponse:
    observations = _location_observations(utc_now()).c
    conditions = []
    if filters.min_discount_percent is not None:
        conditions.extend(
            (
                observations.in_stock.is_(True),
                observations.discount_percent >= filters.min_discount_percent,
            )
        )
    if filters.min_price is not None:
        conditions.append(
            observations.current_price_kopecks
            >= rubles_to_kopecks(filters.min_price, round_up=True)
        )
    if filters.max_price is not None:
        conditions.append(
            observations.current_price_kopecks
            <= rubles_to_kopecks(filters.max_price, round_up=False)
        )
    if filters.in_stock is not None:
        conditions.append(observations.in_stock.is_(filters.in_stock))
    best_offer = (
        select(
            *observations,
            func.row_number()
            .over(
                partition_by=observations.product_id,
                order_by=_offer_order(observations),
            )
            .label("position"),
        )
        .where(*conditions)
        .subquery()
    )

    query = _filtered_products(filters, best_offer)
    if conditions:
        query = query.where(best_offer.c.product_id.is_not(None))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    offer = best_offer.c
    sort_order = {
        "discount_desc": case((offer.in_stock.is_(True), offer.discount_percent))
        .desc()
        .nulls_last(),
        "price_asc": offer.current_price_kopecks.asc().nulls_last(),
        "price_desc": offer.current_price_kopecks.desc().nulls_last(),
        "recently_checked": offer.last_checked.desc().nulls_last(),
    }

    # id в конце сортировки делает порядок страниц стабильным при равных значениях.
    page_query = (
        query.order_by(sort_order[filters.sort], Product.id)
        .offset((filters.page - 1) * filters.page_size)
        .limit(filters.page_size)
    )
    rows = (await db.execute(page_query)).all()
    return ProductListResponse(
        items=[
            _catalog_summary(row[0], row if row.location_id else None) for row in rows
        ],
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
    location = (
        await db.get(StoreLocation, product.catalog_location_id)
        if product.catalog_location_id
        else None
    )
    observations = _location_observations(utc_now(), product.id).c
    rows = (
        await db.execute(select(*observations).order_by(*_offer_order(observations)))
    ).all()
    locations = (
        await db.execute(
            select(StoreLocation.id, StoreLocation.address)
            .where(StoreLocation.store_id == product.store_id, StoreLocation.is_active)
            .order_by(StoreLocation.id)
        )
    ).all()
    checked_ids = {offer.location_id for offer in rows}
    offers = [
        ProductOfferRead(
            location_id=offer.location_id,
            address=offer.address,
            current_price=kopecks_to_rubles(offer.current_price_kopecks),
            discount_percent=offer.discount_percent,
            in_stock=offer.in_stock,
            last_checked=offer.last_checked,
        )
        for offer in rows
    ]
    offers.extend(
        ProductOfferRead(location_id=location_id, address=address)
        for location_id, address in locations
        if location_id not in checked_ids
    )
    return ProductDetail(
        **_catalog_summary(product, rows[0] if rows else None).model_dump(),
        description=product.description,
        catalog_location_id=product.catalog_location_id,
        catalog_location_address=location.address if location else None,
        offers=offers,
        checked_locations=len(checked_ids),
        total_locations=len(locations),
    )
