"""Обновление общего каталога и проверка отслеживаний по адресам."""

import asyncio
import logging
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime

import httpx
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.adapters import magnit
from app.catalog.adapters.schemas import ProductData
from app.catalog.models import Category, Product, ProductOffer, Store, StoreLocation
from app.config import settings
from app.database import AsyncSessionLocal, utc_now
from app.notifications.service import create_offer_notifications
from app.tracking.models import TrackingRule


logger = logging.getLogger(__name__)
STORE_CODE = "magnit"
_source_lock = asyncio.Lock()
_paused_until = None
_next_location_id = None


async def _active_locations() -> list[StoreLocation]:
    async with AsyncSessionLocal() as db:
        return list(
            await db.scalars(
                select(StoreLocation)
                .join(Store)
                .where(
                    Store.code == STORE_CODE, Store.is_active, StoreLocation.is_active
                )
                .order_by(StoreLocation.id)
            )
        )


def _pause_source(error: magnit.MagnitRateLimitError) -> None:
    global _paused_until
    now = utc_now()
    retry_after = error.retry_after or ""
    try:
        resume = now + timedelta(seconds=int(retry_after))
    except (ValueError, OverflowError):
        try:
            resume = parsedate_to_datetime(retry_after)
            if resume.tzinfo is None:
                resume = resume.replace(tzinfo=now.tzinfo)
        except (TypeError, ValueError, OverflowError):
            resume = now + timedelta(minutes=15)
    _paused_until = max(now + timedelta(seconds=1), resume)
    logger.warning("Магнит ограничил запросы. Пауза до %s", _paused_until)


async def _read_catalog(
    location: StoreLocation, categories: list[str] | None = None
) -> tuple[dict[str, ProductData], bool]:
    """Оставляет первую валидную карточку товара и отмечает пробелы в обходе."""
    products = {}
    invalid_ids = set()
    invalid_without_id = False
    async for page in magnit.request(
        store_code=location.external_id,
        categories=categories,
        store_type=location.store_type,
    ):
        for raw in page:
            external_id = (
                str(raw["productId"]) if raw.get("productId") is not None else None
            )
            if external_id in products:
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
    return products, not invalid_without_id and not invalid_ids


async def _save_products(
    db: AsyncSession,
    store_id: int,
    items: dict[str, ProductData],
    location: StoreLocation | None = None,
) -> dict[str, Product]:
    """Обновляет карточки. Цены общего каталога меняет только полный обход."""
    names = {
        item.external_category_id: item.category_name
        for item in items.values()
        if item.external_category_id is not None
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
    await db.flush()

    products = {
        product.external_id: product
        for product in await db.scalars(
            select(Product).where(
                Product.store_id == store_id, Product.external_id.in_(items)
            )
        )
    }
    checked_at = utc_now()
    for item in items.values():
        product = products.get(item.external_id)
        if product is None:
            product = Product(store_id=store_id, external_id=item.external_id)
            db.add(product)
            products[item.external_id] = product
            category = categories.get(item.external_category_id)
            product.category_id = category.id if category is not None else None
        product.name = item.name
        product.image_url = item.image_url or product.image_url
        product.description = item.description or product.description
        product.source_url = (
            item.source_url if location else product.source_url or item.source_url
        )
        if location is not None:
            category = categories.get(item.external_category_id)
            product.category_id = category.id if category is not None else None
            product.catalog_location_id = location.id
            product.current_price_kopecks = item.current_price_kopecks
            product.previous_price_kopecks = item.previous_price_kopecks
            product.discount_percent = item.discount_percent
            product.in_stock = item.in_stock
            product.last_checked = checked_at
    await db.flush()
    return products


async def catalog_next_run_at() -> datetime:
    """После перезапуска продолжает суточное расписание последнего снимка."""
    now = utc_now()
    async with AsyncSessionLocal() as db:
        last_update = await db.scalar(select(func.max(Product.last_checked)))
    if last_update is None:
        return now
    return max(
        now, last_update + timedelta(hours=settings.CATALOG_UPDATE_INTERVAL_HOURS)
    )


async def update_catalog() -> None:
    """Берёт полный ассортимент из первой точки, которая ответила без ошибок."""
    async with _source_lock:
        if _paused_until and utc_now() < _paused_until:
            return
        for location in await _active_locations():
            try:
                items, complete = await _read_catalog(location)
            except magnit.MagnitRateLimitError as exc:
                _pause_source(exc)
                return
            except (httpx.HTTPError, RuntimeError, KeyError, TypeError, ValueError):
                logger.exception(
                    "Магнит: обход точки %s не завершён", location.external_id
                )
                continue
            if not items or not complete:
                logger.warning(
                    "Магнит: неполный каталог точки %s", location.external_id
                )
                continue

            async with AsyncSessionLocal() as db:
                await _save_products(db, location.store_id, items, location)
                await db.execute(
                    update(Product)
                    .where(
                        Product.store_id == location.store_id,
                        Product.external_id.not_in(items),
                    )
                    .values(
                        catalog_location_id=location.id,
                        current_price_kopecks=None,
                        previous_price_kopecks=None,
                        discount_percent=None,
                        in_stock=False,
                        last_checked=utc_now(),
                        source_url=None,
                    )
                )
                await db.commit()
            logger.info(
                "Каталог Магнита обновлён из точки %s: %s",
                location.external_id,
                len(items),
            )
            return


async def _tracking_targets(store_id: int) -> tuple[list[str], list[str]]:
    async with AsyncSessionLocal() as db:
        products = await db.scalars(
            select(Product.external_id)
            .join(TrackingRule, TrackingRule.product_id == Product.id)
            .where(Product.store_id == store_id, TrackingRule.is_active)
            .distinct()
        )
        categories = await db.scalars(
            select(Category.external_id)
            .join(TrackingRule, TrackingRule.category_id == Category.id)
            .where(Category.store_id == store_id, TrackingRule.is_active)
            .distinct()
        )
        return list(products), list(categories)


async def _save_offers(
    db: AsyncSession,
    location: StoreLocation,
    items: dict[str, ProductData],
    observations: list[tuple[Product, ProductOffer, StoreLocation, bool]],
) -> None:
    if not items:
        return
    products = await _save_products(db, location.store_id, items)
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
        changed = offer.discount_percent != discount or (
            offer.in_stock is not True and item.in_stock is True
        )
        offer.current_price_kopecks = item.current_price_kopecks
        offer.previous_price_kopecks = item.previous_price_kopecks
        offer.discount_percent = discount
        offer.in_stock = item.in_stock
        offer.last_checked = checked_at
        observations.append((product, offer, location, changed))


async def update_tracked_offers() -> None:
    """Проверяет каждую активную цель один раз на точку и группирует адреса."""
    global _next_location_id
    async with _source_lock:
        if _paused_until and utc_now() < _paused_until:
            return
        locations = await _active_locations()
        if not locations:
            return
        product_ids, category_ids = await _tracking_targets(locations[0].store_id)
        if not product_ids and not category_ids:
            return

        if _next_location_id is not None:
            # После ограничения начинаем с точки, на которой остановились.
            locations.sort(
                key=lambda location: (location.id < _next_location_id, location.id)
            )
        checked = []
        for location in locations:
            items = {}
            try:
                if category_ids:
                    try:
                        category_items, complete = await _read_catalog(
                            location, category_ids
                        )
                        if complete:
                            items = {
                                code: item
                                for code, item in category_items.items()
                                if item.in_stock is not None
                            }
                    except magnit.MagnitRateLimitError:
                        raise
                    except (
                        httpx.HTTPError,
                        RuntimeError,
                        KeyError,
                        TypeError,
                        ValueError,
                    ):
                        logger.warning(
                            "Магнит: категории точки %s не проверены",
                            location.external_id,
                        )
                for external_id in product_ids:
                    if external_id in items:
                        continue
                    try:
                        raw = await magnit.fetch_product(
                            location.external_id,
                            external_id,
                            store_type=location.store_type,
                        )
                        item = magnit.parse_product(raw)
                        if (
                            item.external_id == external_id
                            and str(raw.get("storeCode")) == location.external_id
                            and item.in_stock is not None
                        ):
                            items[external_id] = item
                    except magnit.MagnitRateLimitError:
                        raise
                    except (
                        httpx.HTTPError,
                        RuntimeError,
                        KeyError,
                        TypeError,
                        ValueError,
                        InvalidOperation,
                    ):
                        logger.warning(
                            "Магнит: товар %s в точке %s не проверен",
                            external_id,
                            location.external_id,
                        )
            except magnit.MagnitRateLimitError as exc:
                _pause_source(exc)
                _next_location_id = location.id
                checked.append((location, items))
                break
            checked.append((location, items))
        else:
            _next_location_id = None

        async with AsyncSessionLocal() as db:
            store = await db.get(Store, locations[0].store_id)
            observations = []
            for location, items in checked:
                await _save_offers(db, location, items, observations)
            await create_offer_notifications(db, store.name, observations)
            await db.commit()
