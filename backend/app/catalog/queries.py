"""Чтение каталога из локальной БД."""

import math
from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import Row, Select, and_, case, func, or_, select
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
    """Преобразует товар в краткое представление каталога."""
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


def _city_store_ids(city_id: int):
    """Каталог общий для страны, но сети показываем только в городах их присутствия."""
    return select(StoreLocation.store_id).where(
        StoreLocation.city_id == city_id, StoreLocation.is_active
    )


async def list_stores(city_id: int, db: AsyncSession) -> StoreListResponse:
    """Возвращает активные магазины выбранного города."""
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
    """Справочные адреса видны в списке, но у них нельзя запросить цены."""
    query = (
        select(StoreLocation)
        .join(Store, Store.id == StoreLocation.store_id)
        .where(
            StoreLocation.city_id == city_id, Store.is_active,
            StoreLocation.is_active | (StoreLocation.store_type == "directory"),
        )
    )
    if store_ids:
        query = query.where(StoreLocation.store_id.in_(store_ids))
    locations = (await db.scalars(query.order_by(
        Store.name, StoreLocation.is_active.desc(), StoreLocation.address, StoreLocation.id
    ))).all()
    items = [
        LocationRead(
            id=location.id, address=location.address, store_id=location.store_id,
            is_active=location.is_active,
        )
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
        .where(Store.is_active, Store.id.in_(_city_store_ids(city_id)))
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
            ProductOffer.loyalty_card,
            ProductOffer.price_unit,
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
                ProductOffer.loyalty_card,
                ProductOffer.price_unit,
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
    """Формирует порядок предложений по наличию и цене."""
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


def _catalog_summary(
    product: Product,
    offer: Row | None,
    price_status: str,
    has_fresh_stock: bool = False,
) -> CatalogProductSummary:
    """Формирует краткое представление товара и предложения."""
    has_price = offer is not None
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
        in_stock=(
            True
            if has_price or has_fresh_stock
            else False
            if price_status == "out_of_stock"
            else None
        ),
        last_checked=offer.last_checked if offer else None,
        price_status=price_status,
        loyalty_card=bool(offer.loyalty_card) if has_price else False,
        price_unit=offer.price_unit if has_price else None,
        price_location_id=offer.location_id if has_price else None,
        price_location_address=offer.address if has_price else None,
    )


def _effective_locations(
    city_id: int,
    favorite_location_ids: set[int],
    selected_location_ids: set[int],
):
    """Выбирает выбранные точки сети или, если их нет, избранные точки."""
    from_candidates = favorite_location_ids | selected_location_ids
    if not from_candidates:
        return select(
            StoreLocation.id.label("location_id"),
            StoreLocation.store_id,
            StoreLocation.address,
            StoreLocation.catalog_checked_at,
        ).where(False).subquery()

    candidates = (
        select(
            StoreLocation.id.label("location_id"),
            StoreLocation.store_id,
            StoreLocation.address,
            StoreLocation.catalog_checked_at,
            case((StoreLocation.id.in_(selected_location_ids), 1), else_=0).label(
                "is_selected"
            ),
        )
        .join(Store, Store.id == StoreLocation.store_id)
        .where(
            Store.is_active,
            StoreLocation.is_active,
            StoreLocation.city_id == city_id,
            StoreLocation.id.in_(from_candidates),
        )
        .subquery()
    )
    selected_by_store = (
        select(
            candidates.c.store_id,
            func.max(candidates.c.is_selected).label("has_selected"),
        )
        .group_by(candidates.c.store_id)
        .subquery()
    )
    return (
        select(
            candidates.c.location_id,
            candidates.c.store_id,
            candidates.c.address,
            candidates.c.catalog_checked_at,
        )
        .join(selected_by_store, selected_by_store.c.store_id == candidates.c.store_id)
        .where(
            or_(
                and_(selected_by_store.c.has_selected == 1, candidates.c.is_selected == 1),
                and_(selected_by_store.c.has_selected == 0, candidates.c.location_id.in_(favorite_location_ids)),
            )
        )
        .subquery()
    )


def _product_scope_status(effective_locations, cutoff: datetime):
    """Считает подтверждённые отсутствия без связи каждого товара со всеми точками."""
    store_targets = (
        select(
            effective_locations.c.store_id,
            func.count(effective_locations.c.location_id).label("target_count"),
            func.sum(
                case((effective_locations.c.catalog_checked_at >= cutoff, 1), else_=0)
            ).label("fresh_scan_count"),
            func.max(
                case(
                    (
                        effective_locations.c.catalog_checked_at >= cutoff,
                        effective_locations.c.catalog_checked_at,
                    ),
                    else_=None,
                )
            ).label("latest_scan"),
        )
        .group_by(effective_locations.c.store_id)
        .subquery()
    )
    offer_stats = (
        select(
            ProductOffer.product_id,
            func.sum(
                case(
                    (
                        effective_locations.c.catalog_checked_at >= cutoff,
                        1,
                    ),
                    else_=0,
                )
            ).label("offers_at_fresh_scans"),
            func.sum(
                case(
                    (
                        (ProductOffer.last_checked >= cutoff)
                        & ProductOffer.in_stock.is_(False),
                        1,
                    ),
                    else_=0,
                )
            ).label("fresh_absent_count"),
            func.max(
                case(
                    (
                        (ProductOffer.last_checked >= cutoff)
                        & ProductOffer.in_stock.is_(True),
                        1,
                    ),
                    else_=0,
                )
            ).label("has_in_stock"),
            func.max(
                case(
                    (ProductOffer.last_checked >= cutoff, ProductOffer.last_checked),
                    else_=None,
                )
            ).label("latest_offer_check"),
        )
        .join(Product, Product.id == ProductOffer.product_id)
        .join(
            effective_locations,
            (effective_locations.c.store_id == Product.store_id)
            & (effective_locations.c.location_id == ProductOffer.location_id),
        )
        .group_by(ProductOffer.product_id)
        .subquery()
    )
    return (
        select(
            Product.id.label("product_id"),
            store_targets.c.target_count,
            (
                store_targets.c.fresh_scan_count
                - func.coalesce(offer_stats.c.offers_at_fresh_scans, 0)
                + func.coalesce(offer_stats.c.fresh_absent_count, 0)
            ).label("absent_count"),
            func.coalesce(offer_stats.c.has_in_stock, 0).label("has_in_stock"),
            case(
                (offer_stats.c.latest_offer_check.is_(None), store_targets.c.latest_scan),
                (store_targets.c.latest_scan.is_(None), offer_stats.c.latest_offer_check),
                (
                    offer_stats.c.latest_offer_check >= store_targets.c.latest_scan,
                    offer_stats.c.latest_offer_check,
                ),
                else_=store_targets.c.latest_scan,
            ).label("last_checked"),
        )
        .join(store_targets, store_targets.c.store_id == Product.store_id)
        .outerjoin(
            offer_stats, offer_stats.c.product_id == Product.id
        )
        .subquery()
    )


def _filtered_products(filters: ProductFilters, best_offer, status_rows, city_id: int) -> Select:
    """Применяет фильтры к глобальному каталогу и свежим адресным данным."""
    query = (
        select(Product, *best_offer.c, status_rows.c.has_in_stock.label("has_in_stock"))
        .join(Store, Store.id == Product.store_id)
        .outerjoin(
            best_offer,
            (best_offer.c.product_id == Product.id) & (best_offer.c.position == 1),
        )
        .outerjoin(status_rows, status_rows.c.product_id == Product.id)
        .where(Store.is_active, Store.id.in_(_city_store_ids(city_id)))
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
    filters: ProductFilters,
    city_id: int,
    db: AsyncSession,
    favorite_location_ids: set[int] | None = None,
) -> ProductListResponse:
    """Возвращает глобальный каталог с ценой из свежих целевых точек."""
    expanded_city = await _city_has_expanded_catalog(city_id, db)
    favorite_location_ids = favorite_location_ids or set()
    selected_location_ids = (
        set(filters.location_ids) if expanded_city and filters.location_ids else set()
    )
    effective_locations = _effective_locations(
        city_id, favorite_location_ids, selected_location_ids
    )
    cutoff = utc_now() - timedelta(hours=settings.PRODUCT_OFFER_MAX_AGE_HOURS)
    status_rows = _product_scope_status(effective_locations, cutoff)
    observations = (
        select(
            ProductOffer.product_id,
            ProductOffer.location_id,
            effective_locations.c.address,
            ProductOffer.current_price_kopecks,
            ProductOffer.previous_price_kopecks,
            ProductOffer.discount_percent,
            ProductOffer.quantity,
            ProductOffer.loyalty_card,
            ProductOffer.price_unit,
            ProductOffer.in_stock,
            ProductOffer.last_checked,
        )
        .join(Product, Product.id == ProductOffer.product_id)
        .join(
            effective_locations,
            (effective_locations.c.location_id == ProductOffer.location_id)
            & (effective_locations.c.store_id == Product.store_id),
        )
        .where(
            ProductOffer.last_checked >= cutoff,
            ProductOffer.in_stock.is_(True),
            ProductOffer.current_price_kopecks > 0,
        )
        .subquery()
    )
    best_offer = (
        select(
            *observations.c,
            func.row_number()
            .over(
                partition_by=observations.c.product_id,
                order_by=_offer_order(observations.c),
            )
            .label("position"),
        )
        .subquery()
    )

    query = _filtered_products(filters, best_offer, status_rows, city_id)
    offer = best_offer.c
    display_price = offer.current_price_kopecks
    display_discount = offer.discount_percent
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
    if filters.in_stock is True:
        query = query.where(status_rows.c.has_in_stock == 1)
    elif filters.in_stock is False:
        query = query.where(
            status_rows.c.target_count > 0,
            status_rows.c.absent_count == status_rows.c.target_count,
        )
    price_status = case(
        (offer.location_id.is_not(None), "available"),
        (status_rows.c.target_count.is_(None), "choose_stores"),
        (
            status_rows.c.absent_count == status_rows.c.target_count,
            "out_of_stock",
        ),
        else_="check_price",
    )
    query = query.add_columns(price_status.label("price_status"))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    sort_order = {
        "discount_desc": display_discount.desc().nulls_last(),
        "price_asc": display_price.asc().nulls_last(),
        "price_desc": display_price.desc().nulls_last(),
        "recently_checked": status_rows.c.last_checked.desc().nulls_last(),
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
            _catalog_summary(
                row[0],
                row if row.location_id else None,
                row.price_status,
                row.has_in_stock == 1,
            )
            for row in rows
        ],
        total=total,
        page=filters.page,
        page_size=filters.page_size,
        pages=math.ceil(total / filters.page_size),
    )


async def _city_has_expanded_catalog(city_id: int, db: AsyncSession) -> bool:
    """Проверяет, включён ли расширенный каталог для города."""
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
        .where(Product.id == product_id, Store.is_active, Store.id.in_(_city_store_ids(city_id)))
    )
    if product is None:
        raise HTTPException(status_code=404, detail="Товар не найден")
    expanded_city = await _city_has_expanded_catalog(city_id, db)
    selected_for_product: set[int] = set()
    if selected_location_ids is not None:
        selected_for_product = await validate_product_location_ids(
            product.id, city_id, db, selected_location_ids, store_id=product.store_id
        )
    favorite_for_product = set()
    if location_ids:
        favorite_for_product = set(
            await db.scalars(
                select(StoreLocation.id).where(
                    StoreLocation.id.in_(location_ids),
                    StoreLocation.city_id == city_id,
                    StoreLocation.store_id == product.store_id,
                    StoreLocation.is_active,
                )
            )
        )
    effective_ids = (
        selected_for_product if expanded_city and selected_for_product else favorite_for_product
    )
    now = utc_now()
    cutoff = offer_since or now - timedelta(hours=settings.PRODUCT_OFFER_MAX_AGE_HOURS)
    all_target_ids = favorite_for_product | selected_for_product
    observations = _location_observations(
        now,
        city_id,
        product.id,
        location_ids=all_target_ids,
        include_stale=True,
    ).c
    rows = (
        await db.execute(
            select(*observations).order_by(*_offer_order(observations))
        )
    ).all()

    def read_offer(offer: Row) -> ProductOfferRead:
        """Преобразует цены конкретной точки из копеек в рубли."""
        return ProductOfferRead(
            location_id=offer.location_id,
            address=offer.address,
            current_price=kopecks_to_rubles(offer.current_price_kopecks),
            previous_price=kopecks_to_rubles(offer.previous_price_kopecks),
            discount_percent=offer.discount_percent,
            quantity=offer.quantity,
            loyalty_card=bool(offer.loyalty_card),
            price_unit=offer.price_unit,
            in_stock=offer.in_stock,
            last_checked=offer.last_checked,
        )

    fresh_rows = [
        offer
        for offer in rows
        if offer.last_checked is not None and offer.last_checked >= cutoff
    ]
    favorite_fresh_rows = [
        offer for offer in fresh_rows if offer.location_id in favorite_for_product
    ]
    selected_fresh_rows = [
        offer for offer in fresh_rows if offer.location_id in selected_for_product
    ]
    effective_rows = [
        offer for offer in fresh_rows if offer.location_id in effective_ids
    ]
    price_rows = [
        offer
        for offer in effective_rows
        if offer.in_stock is True
        and offer.current_price_kopecks is not None
        and offer.current_price_kopecks > 0
    ]
    summary_offer = min(
        price_rows,
        key=lambda offer: (offer.current_price_kopecks, offer.location_id),
        default=None,
    )
    # Отсутствующий товар превращается в свежий in_stock=False только после полной проверки каталога.
    confirmed_absent = sum(offer.in_stock is False for offer in effective_rows)
    if summary_offer is not None:
        price_status = "available"
    elif not effective_ids:
        price_status = "choose_stores"
    elif confirmed_absent == len(effective_ids):
        price_status = "out_of_stock"
    else:
        price_status = "check_price"
    total_locations = len(favorite_for_product)
    selected_total_locations = len(selected_for_product) if selected_location_ids is not None else None
    return ProductDetail(
        **_catalog_summary(
            product,
            summary_offer,
            price_status,
            any(offer.in_stock is True for offer in effective_rows),
        ).model_dump(),
        description=product.description,
        catalog_location_id=summary_offer.location_id if summary_offer else None,
        catalog_location_address=summary_offer.address if summary_offer else None,
        catalog_offer=read_offer(summary_offer) if summary_offer else None,
        offers=[read_offer(offer) for offer in favorite_fresh_rows],
        favorite_offers=[read_offer(offer) for offer in favorite_fresh_rows],
        selected_offers=(
            [read_offer(offer) for offer in selected_fresh_rows]
            if selected_location_ids is not None
            else None
        ),
        checked_locations=len(favorite_fresh_rows),
        total_locations=total_locations,
        selected_checked_locations=(
            len(selected_fresh_rows) if selected_location_ids is not None else None
        ),
        selected_total_locations=selected_total_locations,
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
            .where(Product.id == product_id, Store.is_active, Store.id.in_(_city_store_ids(city_id)))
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
