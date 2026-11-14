"""Чтение каталога из локальной БД."""

import math
from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import Row, Select, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import (
    AppCategory,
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
        category_id=product.app_category_id,
        name=product.name,
        image_url=product.image_url,
        current_price=kopecks_to_rubles(product.current_price_kopecks),
        previous_price=kopecks_to_rubles(product.previous_price_kopecks),
        discount_percent=product.discount_percent,
        in_stock=product.in_stock,
        last_checked=product.last_checked,
    )


async def list_stores(city_id: int, db: AsyncSession) -> StoreListResponse:
    query = (
        select(Store)
        .join(StoreLocation)
        .where(
            Store.is_active, StoreLocation.city_id == city_id, StoreLocation.is_active
        )
        .distinct()
    )
    stores = (await db.scalars(query.order_by(Store.name))).all()
    items = [StoreRead.model_validate(store) for store in stores]
    return StoreListResponse(items=items, total=len(items))


async def list_categories(
    filters: CategoryFilters, city_id: int, db: AsyncSession
) -> CategoryListResponse:
    """Общие категории с количеством товаров выбранных сетей в городе."""
    offers = _location_observations(utc_now(), city_id)
    counts = (
        select(Product.app_category_id.label("category_id"), func.count(func.distinct(Product.id)).label("total"))
        .join(offers, offers.c.product_id == Product.id)
        .join(Store, Store.id == Product.store_id)
        .where(Store.is_active)
    )
    if filters.store_id is not None:
        counts = counts.where(Product.store_id == filters.store_id)
    if filters.store_ids:
        counts = counts.where(Product.store_id.in_(filters.store_ids))
    counts = counts.group_by(Product.app_category_id).subquery()
    # Категорию «Другое» показываем последней, остальные — по алфавиту.
    rows = (await db.execute(
        select(AppCategory, counts.c.total)
        .join(counts, counts.c.category_id == AppCategory.id)
        .order_by(AppCategory.code == "other", AppCategory.name, AppCategory.id)
    )).all()
    items = [CategoryRead(id=category.id, code=category.code, name=category.name, product_count=count)
             for category, count in rows]
    return CategoryListResponse(items=items, total=len(items))


def _location_observations(
    now: datetime,
    city_id: int,
    product_id: int | None = None,
    *,
    offer_since: datetime | None = None,
    location_ids: set[int] | None = None,
):
    """Берёт последний снимок города и свежие адресные предложения."""
    if offer_since is None:
        offer_since = now - timedelta(hours=settings.tracked_offer_max_age_hours)
    offers = (
        select(
            ProductOffer.product_id,
            ProductOffer.location_id,
            StoreLocation.address,
            ProductOffer.current_price_kopecks,
            ProductOffer.previous_price_kopecks,
            ProductOffer.discount_percent,
            ProductOffer.in_stock,
            ProductOffer.last_checked,
            ProductOffer.is_catalog,
        )
        .join(StoreLocation, StoreLocation.id == ProductOffer.location_id)
        .where(
            StoreLocation.is_active,
            StoreLocation.city_id == city_id,
            or_(ProductOffer.is_catalog, ProductOffer.last_checked >= offer_since),
        )
    )
    if product_id is not None:
        offers = offers.where(ProductOffer.product_id == product_id)
    if location_ids is not None:
        offers = offers.where(StoreLocation.id.in_(location_ids))
    return offers.subquery()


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
        category_id=product.app_category_id,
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
        .join(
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
    category_ids = set(filters.category_ids)
    if filters.category_id is not None:
        category_ids.add(filters.category_id)
    if category_ids:
        query = query.where(Product.app_category_id.in_(category_ids))
    return query


async def list_products(
    filters: ProductFilters, city_id: int, db: AsyncSession
) -> ProductListResponse:
    observations = _location_observations(utc_now(), city_id).c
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


async def get_product(
    product_id: int,
    city_id: int,
    db: AsyncSession,
    *,
    offer_since: datetime | None = None,
    location_ids: set[int] | None = None,
) -> ProductDetail:
    """Собирает карточку со свежими предложениями по адресам города."""
    product = await db.scalar(
        select(Product)
        .join(Store, Store.id == Product.store_id)
        .where(Product.id == product_id, Store.is_active)
    )
    if product is None:
        raise HTTPException(status_code=404, detail="Товар не найден")
    now = utc_now()
    cutoff = offer_since or now - timedelta(hours=settings.PRODUCT_OFFER_MAX_AGE_HOURS)
    observations = _location_observations(
        now,
        city_id,
        product.id,
        offer_since=cutoff,
        location_ids=location_ids,
    ).c
    rows = (
        await db.execute(select(*observations).order_by(*_offer_order(observations)))
    ).all()
    locations_query = select(func.count(StoreLocation.id)).where(
        StoreLocation.store_id == product.store_id,
        StoreLocation.is_active,
        StoreLocation.city_id == city_id,
    )
    total_locations = await db.scalar(locations_query)
    if location_ids is not None:
        total_locations = await db.scalar(
            select(func.count(StoreLocation.id)).where(
                StoreLocation.store_id == product.store_id,
                StoreLocation.is_active,
                StoreLocation.city_id == city_id,
                StoreLocation.id.in_(location_ids),
            )
        )

    def read_offer(offer: Row) -> ProductOfferRead:
        """Преобразует цены конкретной точки из копеек в рубли."""
        return ProductOfferRead(
            location_id=offer.location_id,
            address=offer.address,
            current_price=kopecks_to_rubles(offer.current_price_kopecks),
            previous_price=kopecks_to_rubles(offer.previous_price_kopecks),
            discount_percent=offer.discount_percent,
            in_stock=offer.in_stock,
            last_checked=offer.last_checked,
        )

    fresh_rows = [
        offer
        for offer in rows
        if offer.last_checked is not None and offer.last_checked >= cutoff
    ]
    offers = [read_offer(offer) for offer in fresh_rows]
    # Цена каталога доступна и тогда, когда его точка не входит в избранное.
    catalog_observations = _location_observations(now, city_id, product.id).c
    catalog_offer = (
        await db.execute(
            select(*catalog_observations)
            .where(
                catalog_observations.is_catalog,
                catalog_observations.last_checked.is_not(None),
            )
            .order_by(catalog_observations.last_checked.desc())
            .limit(1)
        )
    ).first()
    summary_offer = (
        fresh_rows[0]
        if fresh_rows and fresh_rows[0].current_price_kopecks is not None
        else catalog_offer
    )
    return ProductDetail(
        **_catalog_summary(product, summary_offer).model_dump(),
        description=product.description,
        catalog_location_id=catalog_offer.location_id if catalog_offer else None,
        catalog_location_address=catalog_offer.address if catalog_offer else None,
        catalog_offer=read_offer(catalog_offer) if catalog_offer else None,
        offers=offers,
        checked_locations=len(offers),
        total_locations=total_locations,
    )
