"""Чтение каталога из локальной БД."""

import math
from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import Row, Select, case, func, select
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
    CatalogFiltersResponse,
    CatalogProductSummary,
    LocationListResponse,
    LocationRead,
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


async def list_locations(
    city_id: int, db: AsyncSession, store_ids: list[int] | None = None
) -> LocationListResponse:
    """Возвращает активные точки выбранного города для фильтра каталога."""
    query = (
        select(StoreLocation)
        .join(Store, Store.id == StoreLocation.store_id)
        .where(StoreLocation.city_id == city_id, StoreLocation.is_active, Store.is_active)
    )
    if store_ids:
        query = query.where(StoreLocation.store_id.in_(store_ids))
    locations = (await db.scalars(query.order_by(Store.name, StoreLocation.address, StoreLocation.id))).all()
    items = [
        LocationRead(id=location.id, address=location.address, store_id=location.store_id)
        for location in locations
    ]
    return LocationListResponse(items=items, total=len(items))


async def get_catalog_filters(
    city_id: int, db: AsyncSession
) -> CatalogFiltersResponse:
    """Собирает справочники каталога и доступные фильтры города."""
    stores = await list_stores(city_id, db)
    categories = await list_categories(CategoryFilters(), city_id, db)
    locations = None
    if await _city_has_expanded_catalog(city_id, db):
        locations = (await list_locations(city_id, db)).items
    return CatalogFiltersResponse(
        stores=stores.items,
        categories=categories.items,
        locations=locations,
    )


async def list_categories(
    filters: CategoryFilters, city_id: int, db: AsyncSession
) -> CategoryListResponse:
    """Общие категории с количеством товаров активных сетей."""
    counts = (
        select(Product.app_category_id.label("category_id"), func.count(func.distinct(Product.id)).label("total"))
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
    include_stale: bool = False,
):
    """Берёт свежие адресные предложения или все известные снимки города."""
    if offer_since is None:
        offer_since = now - timedelta(hours=settings.tracked_offer_max_age_hours)
    offers = (
        select(
            func.coalesce(ProductOffer.product_id, product_id).label("product_id"),
            func.coalesce(ProductOffer.location_id, StoreLocation.id).label("location_id"),
            StoreLocation.address,
            ProductOffer.current_price_kopecks,
            ProductOffer.previous_price_kopecks,
            ProductOffer.discount_percent,
            ProductOffer.quantity,
            case(
                (ProductOffer.id.is_(None), False),
                else_=ProductOffer.in_stock,
            ).label("in_stock"),
            func.coalesce(
                ProductOffer.last_checked,
                case(
                    (ProductOffer.id.is_(None), StoreLocation.catalog_checked_at),
                    else_=None,
                ),
            ).label("last_checked"),
        )
        .select_from(StoreLocation)
        .outerjoin(
            ProductOffer,
            (ProductOffer.location_id == StoreLocation.id)
            & (ProductOffer.product_id == product_id),
        )
        .where(StoreLocation.is_active, StoreLocation.city_id == city_id)
    )
    if product_id is not None:
        offers = offers.join(Product, Product.id == product_id).where(
            StoreLocation.store_id == Product.store_id
        )
        offers = offers.add_columns(ProductOffer.id.label("offer_id"))
        offers = offers.where(
            ProductOffer.id.is_not(None)
            | StoreLocation.catalog_checked_at.is_not(None)
        )
        if not include_stale:
            offers = offers.where(
                (ProductOffer.last_checked >= offer_since)
                | (
                    ProductOffer.id.is_(None)
                    & (StoreLocation.catalog_checked_at >= offer_since)
                )
            )
    else:
        # Агрегатные запросы сохраняют прежнюю выборку только по предложениям.
        offers = (
            select(
                ProductOffer.product_id,
                ProductOffer.location_id,
                StoreLocation.address,
                ProductOffer.current_price_kopecks,
                ProductOffer.previous_price_kopecks,
                ProductOffer.discount_percent,
                ProductOffer.quantity,
                ProductOffer.in_stock,
                ProductOffer.last_checked,
            )
            .join(StoreLocation, StoreLocation.id == ProductOffer.location_id)
            .where(StoreLocation.is_active, StoreLocation.city_id == city_id)
        )
        if not include_stale:
            offers = offers.where(ProductOffer.last_checked >= offer_since)
    if location_ids is not None:
        offers = offers.where(StoreLocation.id.in_(location_ids))
    return offers.subquery()


def _offer_order(offers):
    return (
        case(
            (offers.in_stock.is_(True) & (offers.current_price_kopecks > 0), 0),
            (offers.in_stock.is_(False) & (offers.current_price_kopecks > 0), 1),
            (offers.in_stock.is_(True), 2),
            (offers.in_stock.is_(False), 3),
            else_=4,
        ),
        offers.current_price_kopecks.asc().nulls_last(),
        offers.location_id,
    )


def _catalog_summary(product: Product, offer: Row | None) -> CatalogProductSummary:
    has_price = bool(
        offer
        and offer.in_stock is True
        and offer.current_price_kopecks
        and offer.current_price_kopecks > 0
    )
    return CatalogProductSummary(
        id=product.id,
        store_id=product.store_id,
        category_id=product.app_category_id,
        name=product.name,
        image_url=product.image_url,
        current_price=kopecks_to_rubles(offer.current_price_kopecks) if has_price else None,
        previous_price=kopecks_to_rubles(offer.previous_price_kopecks)
        if has_price
        else None,
        discount_percent=offer.discount_percent
        if has_price
        else None,
        in_stock=offer.in_stock if offer else None,
        last_checked=offer.last_checked if offer else None,
        price_location_id=offer.location_id if has_price else None,
        price_location_address=offer.address if has_price else None,
    )


def _filtered_products(filters: ProductFilters, best_offer) -> Select:
    """Применяет фильтры к глобальному каталогу и одному предложению города."""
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
    category_ids = set(filters.category_ids)
    if filters.category_id is not None:
        category_ids.add(filters.category_id)
    if category_ids:
        query = query.where(Product.app_category_id.in_(category_ids))
    return query


async def list_products(
    filters: ProductFilters, city_id: int, db: AsyncSession
) -> ProductListResponse:
    expanded_city = await _city_has_expanded_catalog(city_id, db)
    location_ids = (
        set(filters.location_ids)
        if filters.location_ids and expanded_city
        else None
    )
    observations = _location_observations(
        utc_now(), city_id, location_ids=location_ids, include_stale=True
    ).c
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
        .subquery()
    )

    query = _filtered_products(filters, best_offer)
    offer = best_offer.c
    # Цена в каталоге доступна только при известном наличии и положительной цене.
    # Эти выражения совпадают с условиями формирования DTO.
    display_price = case(
        (
            offer.in_stock.is_(True) & (offer.current_price_kopecks > 0),
            offer.current_price_kopecks,
        )
    )
    display_discount = case(
        (
            offer.in_stock.is_(True) & (offer.current_price_kopecks > 0),
            offer.discount_percent,
        )
    )
    if filters.min_discount_percent is not None:
        query = query.where(
            display_discount >= filters.min_discount_percent,
        )
    if filters.min_price is not None:
        query = query.where(
            display_price >= rubles_to_kopecks(filters.min_price, round_up=True)
        )
    if filters.max_price is not None:
        query = query.where(
            display_price <= rubles_to_kopecks(filters.max_price, round_up=False)
        )
    if filters.in_stock is not None:
        query = query.where(offer.in_stock.is_(filters.in_stock))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    sort_order = {
        "discount_desc": display_discount.desc().nulls_last(),
        "price_asc": display_price.asc().nulls_last(),
        "price_desc": display_price.desc().nulls_last(),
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


async def _city_has_expanded_catalog(city_id: int, db: AsyncSession) -> bool:
    from app.cities.models import City

    city_code = await db.scalar(select(City.code).where(City.id == city_id))
    return bool(city_code and settings.is_expanded_city_code(city_code))


async def get_product(
    product_id: int,
    city_id: int,
    db: AsyncSession,
    *,
    offer_since: datetime | None = None,
    location_ids: set[int] | None = None,
    selected_location_ids: set[int] | None = None,
) -> ProductDetail:
    """Собирает карточку со свежими предложениями по адресам города."""
    product = await db.scalar(
        select(Product)
        .join(Store, Store.id == Product.store_id)
        .where(Product.id == product_id, Store.is_active)
    )
    if product is None:
        raise HTTPException(status_code=404, detail="Товар не найден")
    if selected_location_ids is not None:
        selected_location_ids = await validate_product_location_ids(
            product.id, city_id, db, selected_location_ids, store_id=product.store_id
        )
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
            quantity=offer.quantity,
            in_stock=offer.in_stock,
            last_checked=offer.last_checked,
        )

    fresh_rows = [
        offer
        for offer in rows
        if offer.last_checked is not None and offer.last_checked >= cutoff
    ]
    offers = [read_offer(offer) for offer in fresh_rows]
    selected_fresh_rows = None
    best_selected_offer = None
    if selected_location_ids is not None:
        selected_observations = _location_observations(
            now,
            city_id,
            product.id,
            offer_since=cutoff,
            location_ids=selected_location_ids,
        ).c
        selected_rows = (
            await db.execute(
                select(*selected_observations).order_by(*_offer_order(selected_observations))
            )
        ).all()
        selected_fresh_rows = [
            offer
            for offer in selected_rows
            if offer.last_checked is not None and offer.last_checked >= cutoff
        ]
        selected_all = _location_observations(
            now,
            city_id,
            product.id,
            location_ids=selected_location_ids,
            include_stale=True,
        ).c
        best_selected_offer = (
            await db.execute(
                select(*selected_all)
                .order_by(*_offer_order(selected_all))
                .limit(1)
            )
        ).first()
    # Сводка берёт свежую точку избранного города, затем лучший известный снимок.
    all_observations = _location_observations(
        now, city_id, product.id, include_stale=True
    ).c
    best_city_offer = (
        await db.execute(
            select(*all_observations)
            .order_by(*_offer_order(all_observations))
            .limit(1)
        )
    ).first()
    if selected_location_ids is not None:
        summary_offer = next(
            (
                offer
                for offer in selected_fresh_rows or []
                if offer.in_stock is True
                and offer.current_price_kopecks is not None
                and offer.current_price_kopecks > 0
            ),
            best_selected_offer,
        )
    else:
        summary_offer = next(
            (
                offer
                for offer in fresh_rows
                if offer.in_stock is True
                and offer.current_price_kopecks is not None
                and offer.current_price_kopecks > 0
            ),
            best_city_offer,
        )
    return ProductDetail(
        **_catalog_summary(product, summary_offer).model_dump(),
        description=product.description,
        catalog_location_id=summary_offer.location_id if summary_offer else None,
        catalog_location_address=summary_offer.address if summary_offer else None,
        catalog_offer=read_offer(summary_offer) if summary_offer else None,
        offers=offers,
        favorite_offers=offers,
        selected_offers=(
            [read_offer(offer) for offer in selected_fresh_rows or []]
            if selected_location_ids is not None
            else None
        ),
        checked_locations=len(offers),
        total_locations=total_locations,
        selected_checked_locations=(
            len(selected_fresh_rows or []) if selected_location_ids is not None else None
        ),
        selected_total_locations=(
            len(selected_location_ids) if selected_location_ids is not None else None
        ),
    )


async def validate_product_location_ids(
    product_id: int,
    city_id: int,
    db: AsyncSession,
    location_ids: set[int],
    *,
    store_id: int | None = None,
) -> set[int]:
    """Проверяет, что выбранные адреса принадлежат активному магазину товара."""
    selected_ids = set(location_ids)
    if not selected_ids:
        return set()
    if store_id is None:
        product = await db.execute(
            select(Product.store_id)
            .join(Store, Store.id == Product.store_id)
            .where(Product.id == product_id, Store.is_active)
        )
        store_id = product.scalar_one_or_none()
    if store_id is None:
        raise HTTPException(status_code=404, detail="Товар не найден")
    valid_ids = set(
        await db.scalars(
            select(StoreLocation.id).where(
                StoreLocation.id.in_(selected_ids),
                StoreLocation.city_id == city_id,
                StoreLocation.store_id == store_id,
                StoreLocation.is_active,
            )
        )
    )
    if valid_ids != selected_ids:
        raise HTTPException(status_code=422, detail="Выбранный адрес недоступен")
    return valid_ids
