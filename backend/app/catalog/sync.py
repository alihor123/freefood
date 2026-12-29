"""Обновление общего каталога и проверка отслеживаний по адресам."""

import asyncio
import logging
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

import httpx
from pydantic import ValidationError
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from app.auth.models import User
from app.catalog.adapters import magnit
from app.catalog.adapters.registry import ADAPTERS, SOURCES, fetch_point, pause_if_limited
from app.catalog.adapters.schemas import ProductData
from app.catalog.category_mapping import product_category_code, source_category_code
from app.catalog.models import AppCategory, Category, Product, ProductOffer, Store, StoreLocation
from app.cities.models import City, CityCatalogState
from app.cities.availability import city_is_enabled_query
from app.config import settings
from app.database import AsyncSessionLocal, utc_now
from app.favorites.models import FavoriteLocation
from app.notifications.creation import create_offer_notifications
from app.tracking.models import TrackingRule


logger = logging.getLogger(__name__)
# В SQLite в один момент пишет одна транзакция. HTTP выполняется вне этой блокировки.
_write_lock = asyncio.Lock()


async def _location_groups(city_ids: set[int] | None = None, location_ids: set[int] | None = None):
    """Сначала разделяем точки по сетям, затем по городам. ID товара у сетей могут совпадать."""
    query = (
        select(Store.code, StoreLocation)
        .join(Store, Store.id == StoreLocation.store_id)
        .where(
            Store.code.in_(ADAPTERS),
            Store.is_active,
            StoreLocation.is_active,
            StoreLocation.city_id.in_(select(City.id).where(city_is_enabled_query())),
        )
        .order_by(StoreLocation.city_id, StoreLocation.id)
    )
    if city_ids is not None:
        query = query.where(StoreLocation.city_id.in_(city_ids))
    if location_ids is not None:
        query = query.where(StoreLocation.id.in_(location_ids))
    groups = {}
    async with AsyncSessionLocal() as db:
        for code, location in await db.execute(query):
            groups.setdefault(code, {}).setdefault(location.city_id, []).append(location)
    return groups


async def _catalog_cities() -> set[int]:
    """Берёт города, выбранные пользователями."""
    async with AsyncSessionLocal() as db:
        return set(
            await db.scalars(
                select(User.city_id)
                .where(
                    User.city_id.in_(select(City.id).where(city_is_enabled_query()))
                )
                .distinct()
            )
        )


async def _expanded_city_ids() -> set[int]:
    """Возвращает активные города, настроенные для расширенного обхода."""
    async with AsyncSessionLocal() as db:
        cities = (await db.scalars(select(City).where(city_is_enabled_query()))).all()
        return {
            city.id
            for city in cities
            if city.code and settings.is_expanded_city_code(city.code)
        }


async def _city_is_expanded(city_id: int) -> bool:
    """Проверяет расширенный режим по коду города."""
    async with AsyncSessionLocal() as db:
        city_code = await db.scalar(select(City.code).where(City.id == city_id))
    return bool(city_code and settings.is_expanded_city_code(city_code))


async def _city_proxy(city_id: int) -> str | None:
    """Возвращает прокси только для города расширенного режима."""
    if await _city_is_expanded(city_id):
        return settings.EXPANDED_MAGNIT_PROXY_URL or None
    return None


async def update_expanded_catalog() -> None:
    """Обновляет каталоги только городов с расширенным режимом."""
    for city_id in sorted(await _expanded_city_ids()):
        await update_catalog(city_id=city_id, force=True)


async def update_expanded_tracked_offers() -> None:
    """Проверяет отслеживания только в расширенных городах."""
    await update_tracked_offers(expanded_only=True)


async def _read_catalog(
    code: str,
    location: StoreLocation,
    categories: list[str] | None = None,
    *,
    products: dict[str, ProductData] | None = None,
    max_pages: int | None = None,
    max_pages_per_category: int | None = None,
    stop_after_ids: set[str] | None = None,
) -> tuple[dict[str, ProductData], bool]:
    """Оставляет первую валидную карточку товара и отмечает пробелы в обходе."""
    if products is None:
        products = {}
    invalid_ids = set()
    invalid_without_id = False
    async for page in ADAPTERS[code].request(
        store_code=location.external_id,
        categories=categories,
        store_type=location.store_type,
        proxy=await _city_proxy(location.city_id) if code == "magnit" else None,
        **({"max_pages": max_pages} if max_pages is not None else {}),
        **(
            {"max_pages_per_category": max_pages_per_category}
            if max_pages_per_category is not None
            else {}
        ),
    ):
        for raw in page:
            # Остальные адаптеры нормализуют карточки на этапе чтения страницы.
            if isinstance(raw, ProductData):
                if raw.external_id not in products or products[raw.external_id].in_stock is None:
                    products[raw.external_id] = raw
                continue
            external_id = (
                str(raw["productId"]) if raw.get("productId") is not None else None
            )
            if external_id in products and (
                categories is None or products[external_id].in_stock is not None
            ):
                continue
            try:
                if str(raw.get("storeCode")) != location.external_id:
                    raise ValueError("в карточке указан другой магазин")
                item = magnit.parse_product(raw)
            except (
                KeyError,
                TypeError,
                ValueError,
                InvalidOperation,
                ValidationError,
            ) as exc:
                if external_id is None:
                    invalid_without_id = True
                else:
                    invalid_ids.add(external_id)
                logger.warning("Магнит: карточка %s не разобрана: %s", external_id, exc)
            else:
                products[item.external_id] = item
                invalid_ids.discard(item.external_id)
        if stop_after_ids and all(
            product_id in products and products[product_id].in_stock is not None
            for product_id in stop_after_ids
        ):
            break
    return products, not invalid_without_id and not invalid_ids


async def _read_tracking_categories(
    code: str,
    location: StoreLocation,
    category_ids: list[str],
    items: dict[str, ProductData],
    *,
    wanted_ids: set[str] | None = None,
) -> None:
    """Оставляет полученные товары, даже если следующая страница не загрузилась."""
    try:
        await _read_catalog(
            code, location,
            category_ids,
            products=items,
            max_pages_per_category=len(wanted_ids) if wanted_ids else None,
            stop_after_ids=wanted_ids,
        )
    except (httpx.HTTPError, RuntimeError, KeyError, TypeError, ValueError, InvalidOperation) as exc:
        if pause_if_limited(code, exc):
            raise
        logger.warning(
            "Сеть %s, город %s, точка %s: категории %s проверены не полностью: %s",
            code, location.city_id, location.external_id, category_ids, exc,
        )


def _optional_category_groups(
    product_categories: dict[str, str],
    explicit_category_ids: list[str],
    outstanding_product_ids: set[str],
) -> dict[str, set[str]]:
    """Объединяет ещё не проверенные точечные цели по категориям."""
    groups = {}
    explicit = set(explicit_category_ids)
    for product_id, category_id in product_categories.items():
        if product_id in outstanding_product_ids and category_id not in explicit:
            groups.setdefault(category_id, set()).add(product_id)
    return groups


async def _save_products(
    db: AsyncSession,
    store_id: int,
    items: dict[str, ProductData],
    *,
    update_category: bool,
) -> dict[str, Product]:
    """Обновляет общие карточки товаров сети."""
    # ID справочника загружаем одним запросом на пачку, а не на каждый товар.
    app_ids = {category.code: category.id for category in await db.scalars(select(AppCategory))}
    store = await db.get(Store, store_id)
    names = {
        item.external_category_id: item.category_name
        for item in items.values()
        if item.external_category_id is not None and item.category_name
    }
    categories = {
        category.external_id: category
        for category in await db.scalars(
            select(Category).where(
                Category.store_id == store_id, Category.external_id.in_(names)
            )
        )
    }
    for external_id, name in names.items():
        if external_id not in categories:
            category = Category(
                store_id=store_id, external_id=external_id, name=name or external_id
            )
            db.add(category)
            categories[external_id] = category
        elif name:
            categories[external_id].name = name
    # Разделы вроде «Фермерские продукты» понятны только внутри своего дерева.
    roots = {item.external_category_id: item.root_category_name
             for item in items.values() if item.root_category_name}
    for category in categories.values():
        title = roots.get(category.external_id, category.name)
        category.app_category_id = app_ids[source_category_code(store.code, title)]
    await db.flush()

    products = {
        product.external_id: product
        for product in await db.scalars(
            select(Product).where(
                Product.store_id == store_id, Product.external_id.in_(items)
            )
        )
    }
    for item in items.values():
        product = products.get(item.external_id)
        is_new = product is None
        if product is None:
            product = Product(store_id=store_id, external_id=item.external_id)
            db.add(product)
            products[item.external_id] = product
        product.name = item.name
        product.image_url = item.image_url or product.image_url
        product.description = item.description or product.description
        product.source_url = product.source_url or item.source_url
        category = categories.get(item.external_category_id)
        if is_new or (update_category and category is not None):
            product.category_id = category.id if category is not None else None
            product.app_category_id = app_ids[product_category_code(
                store.code, item.root_category_name or item.category_name or "", item.name
            )]
    await db.flush()
    return products


async def _save_catalog_state(
    db: AsyncSession, city_id: int, store_id: int, status: str
) -> None:
    """Сохраняет результат обхода, сохраняя дату последнего успеха."""
    state = await db.get(CityCatalogState, (city_id, store_id))
    if state is None:
        state = CityCatalogState(city_id=city_id, store_id=store_id)
        db.add(state)
    elif status == "failed" and state.status == "partial":
        return
    state.status = status
    state.updated_at = utc_now()
    if status == "ready":
        state.last_success_at = state.updated_at


async def _save_catalog_location(
    code: str,
    location: StoreLocation,
    items: dict[str, ProductData],
    complete: bool,
    *,
    preview: bool,
) -> None:
    """Сохраняет предложения точки и соответствующие маркеры каталога."""
    async with AsyncSessionLocal() as db:
        # У новых витрин могут быть скрытые разделы. Только для полного обхода
        # Магнита отсутствие в списке считаем подтверждением отсутствия в точке.
        if complete and not preview and code == "magnit":
            await db.execute(
                update(ProductOffer)
                .where(
                    ProductOffer.location_id == location.id,
                    ProductOffer.product_id.in_(
                        select(Product.id).where(
                            Product.store_id == location.store_id,
                            Product.external_id.not_in(items),
                        )
                    ),
                )
                .values(
                    in_stock=False,
                    current_price_kopecks=None,
                    previous_price_kopecks=None,
                    discount_percent=None,
                    quantity=None,
                    last_checked=utc_now(),
                )
            )
        # Большой гипермаркет может превысить лимит параметров SQLite в IN.
        # Все части одной точки фиксируем вместе, когда последняя уже сохранена.
        ids = list(items)
        for start in range(0, len(ids), 2000):
            batch = {key: items[key] for key in ids[start:start + 2000]}
            await _save_offers(db, location, batch, [], defer_tracking=True, update_category=True)
        if preview:
            await _save_catalog_state(
                db, location.city_id, location.store_id, "partial"
            )
        elif complete:
            saved_location = await db.get(StoreLocation, location.id)
            if saved_location is not None and code == "magnit":
                saved_location.catalog_checked_at = utc_now()
            await _save_catalog_state(db, location.city_id, location.store_id, "ready")
        await db.commit()


async def _refresh_city_catalog(
    code: str, locations: list[StoreLocation], *, preview: bool = False
) -> None:
    """Обычному городу хватает одной успешной точки каждой сети."""
    first = locations[0]
    expanded = await _city_is_expanded(first.city_id)
    successes = 0
    partial = False
    for location in locations[:3] if preview else locations:
        if SOURCES[code].retry_after():
            break
        items = {}
        complete = False
        try:
            _, complete = await _read_catalog(
                code, location, products=items, max_pages=3 if preview else None
            )
            if not items:
                raise ValueError("Пустой каталог")
        except Exception as exc:
            # Успешные страницы сохраняем, но пропуск не означает отсутствие товара.
            complete = False
            pause_if_limited(code, exc)
            logger.exception(
                "Сеть %s, город %s, точка %s: каталог прерван, получено %s товаров",
                code, location.city_id, location.external_id, len(items),
            )
        if not items:
            continue
        async with _write_lock:
            await _save_catalog_location(code, location, items, complete, preview=preview)
        logger.info(
            "Сеть %s, город %s, точка %s: %s товаров, полный обход: %s",
            code, location.city_id, location.external_id, len(items), complete and not preview,
        )
        if preview:
            return
        if complete:
            successes += 1
            if not expanded:
                return
        else:
            partial = True

    if not preview and successes < len(locations):
        async with _write_lock, AsyncSessionLocal() as db:
            status = "partial" if successes or partial else "failed"
            await _save_catalog_state(db, first.city_id, first.store_id, status)
            await db.commit()


async def _run_groups(groups: dict, job) -> None:
    """Сети работают независимо. Сбой одного города не отменяет остальные."""
    async def run_source(code: str, cities: dict) -> None:
        source = SOURCES[code]
        for city_id, locations in cities.items():
            async with source.lock:
                if source.retry_after():
                    break
                try:
                    await job(code, locations)
                except Exception:
                    logger.exception("Сеть %s, город %s: ошибка задачи %s", code, city_id, job.__name__)

    await asyncio.gather(*(run_source(code, cities) for code, cities in groups.items()))


async def update_catalog(
    *, city_id: int | None = None, preview: bool = False, force: bool = False
) -> None:
    """Запускает полный или предварительный обход каждой активной сети."""
    cities = {city_id} if city_id is not None else await _catalog_cities()
    if city_id is None:
        cities.difference_update(await _expanded_city_ids())
    groups = await _location_groups(None if preview and city_id is None else cities)

    async def load_catalog(code: str, locations: list[StoreLocation]) -> None:
        if not force and (preview or city_id is not None):
            first = locations[0]
            async with AsyncSessionLocal() as db:
                state = await db.get(CityCatalogState, (first.city_id, first.store_id))
                if state and state.last_success_at is not None:
                    return
                has_preview = state and state.status == "partial"
            if not has_preview:
                await _refresh_city_catalog(code, locations, preview=True)
            if preview:
                return
        await _refresh_city_catalog(code, locations)

    await _run_groups(groups, load_catalog)


async def _tracking_targets(
    store_id: int, city_id: int, location_id: int
) -> tuple[list[str], list[str]]:
    """Возвращает внешние ID целей только для пользователей, выбравших эту точку."""
    users_at_location = select(User.id).join(
        FavoriteLocation, FavoriteLocation.user_id == User.id
    ).where(
        User.city_id == city_id,
        User.onboarding_completed.is_(True),
        FavoriteLocation.location_id == location_id,
    )
    active_rules = (
        TrackingRule.is_active,
        TrackingRule.user_id.in_(users_at_location),
    )
    async with AsyncSessionLocal() as db:
        products = await db.scalars(
            select(Product.external_id)
            .join(TrackingRule, TrackingRule.product_id == Product.id)
            .where(
                Product.store_id == store_id,
                *active_rules,
            )
            .distinct()
        )
        # Одна категория приложения включает несколько исходных категорий сети.
        app_categories = select(TrackingRule.category_id).where(
            *active_rules, TrackingRule.category_id.is_not(None)
        )
        # Смешанные подборки тоже проверяем, если в них есть товары нужного типа.
        mixed_sources = select(Product.category_id).where(
            Product.store_id == store_id,
            Product.app_category_id.in_(app_categories),
        )
        categories = await db.scalars(
            select(Category.external_id)
            .where(
                Category.store_id == store_id,
                or_(
                    Category.app_category_id.in_(app_categories),
                    Category.id.in_(mixed_sources),
                ),
            )
            .distinct()
        )
        return list(products), list(categories)


async def _product_category_targets(
    store_id: int, product_ids: list[str]
) -> dict[str, str]:
    """Группирует точечные правила по категориям каталога."""
    if not product_ids:
        return {}
    async with AsyncSessionLocal() as db:
        rows = await db.execute(
            select(Product.external_id, Category.external_id)
            .join(Category, Category.id == Product.category_id)
            .where(
                Product.store_id == store_id,
                Product.external_id.in_(product_ids),
            )
        )
        return {product_id: category_id for product_id, category_id in rows}


async def _save_offers(
    db: AsyncSession,
    location: StoreLocation,
    items: dict[str, ProductData],
    observations: list[tuple[Product, ProductOffer, StoreLocation, datetime | None]],
    *,
    defer_tracking: bool = False,
    update_category: bool = False,
) -> None:
    """Сохраняет предложения товаров и связанные наблюдения."""
    if not items:
        return
    products = await _save_products(
        db, location.store_id, items, update_category=update_category
    )
    offers = {
        offer.product_id: offer
        for offer in await db.scalars(
            select(ProductOffer).where(
                ProductOffer.location_id == location.id,
                ProductOffer.product_id.in_(
                    [product.id for product in products.values()]
                ),
            )
        )
    }
    checked_at = utc_now()
    for external_id, item in items.items():
        product = products[external_id]
        offer = offers.get(product.id)
        if offer is None:
            offer = ProductOffer(location_id=location.id, product_id=product.id)
            db.add(offer)
        discount = item.discount_percent
        if discount is not None:
            discount = discount.quantize(Decimal("0.01"))
        changed = (
            offer.discount_percent != discount
            or offer.current_price_kopecks != item.current_price_kopecks
            or (offer.in_stock is not True and item.in_stock is True)
        )
        old_check = offer.last_checked
        offer.current_price_kopecks = item.current_price_kopecks
        offer.previous_price_kopecks = item.previous_price_kopecks
        offer.discount_percent = discount
        offer.quantity = item.quantity
        offer.loyalty_card = item.loyalty_card
        offer.price_unit = item.price_unit
        offer.in_stock = item.in_stock
        offer.last_checked = checked_at
        if defer_tracking:
            # Суточный снимок не должен поглотить изменение до обхода правил.
            offer.needs_tracking_check = (changed and old_check is not None) or bool(
                offer.needs_tracking_check
            )
        else:
            observations.append(
                (
                    product,
                    offer,
                    location,
                    checked_at
                    if changed
                    else old_check
                    if offer.needs_tracking_check
                    else None,
                )
            )
            offer.needs_tracking_check = False


async def save_manual_offer_observation(
    db: AsyncSession, location: StoreLocation, item: ProductData
) -> ProductOffer | None:
    """Сохраняет наблюдение для последующей проверки уведомлений планировщиком."""
    observations = []
    await _save_offers(db, location, {item.external_id: item}, observations)
    if observations:
        offer = observations[0][1]
        offer.needs_tracking_check = observations[0][3] is not None
        return offer
    return None


async def update_tracked_offers(*, expanded_only: bool = False) -> None:
    """Проверяет активные правила в объединении избранных точек."""
    expanded_ids = await _expanded_city_ids()
    async with AsyncSessionLocal() as db:
        query = (
            select(FavoriteLocation.location_id)
            .join(User, User.id == FavoriteLocation.user_id)
            .join(StoreLocation, StoreLocation.id == FavoriteLocation.location_id)
            .join(TrackingRule, TrackingRule.user_id == User.id)
            .where(
                TrackingRule.is_active,
                User.onboarding_completed,
                StoreLocation.city_id == User.city_id,
                StoreLocation.is_active,
                User.city_id.in_(expanded_ids) if expanded_only else User.city_id.not_in(expanded_ids),
            )
            .distinct()
        )
        location_ids = set(await db.scalars(query))
    if location_ids:
        await _run_groups(await _location_groups(location_ids=location_ids), _update_city_offers)


async def _read_point_targets(
    code: str,
    location: StoreLocation,
    category_ids: list[str],
    product_categories: dict[str, str],
    remaining_products: set[str],
    items: dict[str, ProductData],
) -> None:
    """Сначала обходит подписки на категории, затем проверяет оставшиеся товары."""
    if category_ids:
        await _read_tracking_categories(code, location, category_ids, items)

    # Сравниваем только товары, по которым ещё нет известного наличия.
    groups = _optional_category_groups(product_categories, category_ids, remaining_products)
    for category_id, products in groups.items():
        wanted = {
            pid for pid in products if pid not in items or items[pid].in_stock is None
        }
        if not wanted:
            continue
        pages = ADAPTERS[code].category_page_count(location.external_id, category_id)
        # Кроме страниц, понадобится один запрос дерева категорий.
        if pages is not None and pages + 1 < len(wanted):
            await _read_tracking_categories(code, location, [category_id], items, wanted_ids=wanted)

    proxy = await _city_proxy(location.city_id) if code == "magnit" else None
    for external_id in sorted(remaining_products):
        if external_id in items and items[external_id].in_stock is not None:
            continue
        try:
            item = await fetch_point(code, location, external_id, proxy)
            if item is not None:
                items[external_id] = item
        except (httpx.HTTPError, RuntimeError, KeyError, TypeError, ValueError, InvalidOperation) as exc:
            if pause_if_limited(code, exc):
                raise
            logger.warning(
                "Сеть %s, город %s, точка %s: товар %s не проверен: %s",
                code, location.city_id, location.external_id, external_id, exc,
            )


async def _collect_city_offer_checks(
    code: str,
    locations: list[StoreLocation],
    store_id: int,
    city_id: int,
    cutoff: datetime,
) -> list[tuple[StoreLocation, dict[str, ProductData], set[str]]]:
    """Собирает проверенные и свежие предложения по точкам города."""
    source = SOURCES[code]
    if source.next_location_id is not None:
        # После ограничения начинаем с точки, на которой остановились.
        locations.sort(key=lambda point: (point.id < source.next_location_id, point.id))

    checked = []
    # При совпадении расписаний заново не скачиваем только что проверенные позиции.
    recent = max(cutoff, utc_now() - timedelta(minutes=15))
    for location in locations:
        product_ids, category_ids = await _tracking_targets(
            store_id, city_id, location.id
        )
        if not product_ids and not category_ids:
            continue
        tracked_products = set(product_ids)
        tracked_categories = set(category_ids)
        async with AsyncSessionLocal() as db:
            reused = await _fresh_product_ids(
                db, location, tracked_products, tracked_categories, cutoff, recent
            )
        remaining = tracked_products - reused
        if location.catalog_checked_at and location.catalog_checked_at >= recent:
            # Полный обход Магнита уже проверил и товары, которых не было в выдаче.
            category_ids = []
            remaining.clear()
        product_categories = await _product_category_targets(store_id, list(remaining))
        items = {}
        try:
            await _read_point_targets(
                code, location,
                category_ids,
                product_categories,
                remaining,
                items,
            )
        except Exception:
            logger.exception(
                "Сеть %s, город %s, точка %s: не все подписки проверены",
                code, city_id, location.external_id,
            )

        known = {pid: item for pid, item in items.items() if item.in_stock is not None}
        checked.append((location, known, reused - known.keys()))
        if source.retry_after():
            source.next_location_id = location.id
            break
    else:
        source.next_location_id = None
    return checked


async def _save_city_offer_checks(
    store_id: int,
    city_id: int,
    checked: list[tuple[StoreLocation, dict[str, ProductData], set[str]]],
    cutoff: datetime,
) -> None:
    """Сохраняет предложения и создаёт общие уведомления по городу."""
    async with AsyncSessionLocal() as db:
        store = await db.get(Store, store_id)
        # Все известные точки передаём вместе, чтобы уведомление содержало список адресов.
        observations = []
        for location, items, reused in checked:
            observations.extend(
                await _fresh_observations(db, location, reused, cutoff)
            )
            await _save_offers(db, location, items, observations)
        await create_offer_notifications(db, store.name, observations, city_id=city_id)
        for _, offer, _, updated in observations:
            if updated is not None:
                offer.needs_tracking_check = False
        await db.commit()


async def _update_city_offers(code: str, locations: list[StoreLocation]) -> None:
    """Проверяет уникальные цели в каждой точке и объединяет адреса для уведомлений."""
    if not locations:
        return
    city_id = locations[0].city_id
    store_id = locations[0].store_id
    cutoff = utc_now() - timedelta(hours=settings.tracked_offer_max_age_hours)
    checked = await _collect_city_offer_checks(code, locations, store_id, city_id, cutoff)
    async with _write_lock:
        await _save_city_offer_checks(store_id, city_id, checked, cutoff)


async def _fresh_product_ids(
    db: AsyncSession,
    location: StoreLocation,
    product_ids: set[str],
    category_ids: set[str],
    cutoff: datetime,
    recent: datetime,
) -> set[str]:
    """Находит свежие ожидающие предложения, чтобы пропустить сетевой запрос."""
    if not product_ids and not category_ids:
        return set()
    targets = []
    if product_ids:
        targets.append(Product.external_id.in_(product_ids))
    if category_ids:
        targets.append(Category.external_id.in_(category_ids))
    rows = await db.scalars(
        select(Product.external_id)
        .join(ProductOffer, ProductOffer.product_id == Product.id)
        .outerjoin(Category, Category.id == Product.category_id)
        .where(
            ProductOffer.location_id == location.id,
            ProductOffer.in_stock.is_not(None),
            ProductOffer.last_checked >= cutoff,
            or_(ProductOffer.needs_tracking_check, ProductOffer.last_checked >= recent),
            or_(*targets),
        )
    )
    return set(rows)


async def _fresh_observations(
    db: AsyncSession,
    location: StoreLocation,
    product_ids: set[str],
    cutoff: datetime,
) -> list[tuple[Product, ProductOffer, StoreLocation, datetime | None]]:
    """Загружает привязанные свежие наблюдения без карточек из текущего обхода."""
    if not product_ids:
        return []
    rows = await db.execute(
        select(Product, ProductOffer)
        .join(ProductOffer, ProductOffer.product_id == Product.id)
        .where(
            ProductOffer.location_id == location.id,
            ProductOffer.last_checked >= cutoff,
            Product.external_id.in_(product_ids),
        )
    )
    observations = []
    for product, offer in rows:
        observations.append((product, offer, location, offer.last_checked))
    return observations
