"""Проверка одной точки при открытой карточке товара."""

import asyncio
import logging
from datetime import datetime, timedelta
from weakref import WeakValueDictionary

import httpx
from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import sync
from app.catalog.adapters.registry import SOURCES, fetch_point, pause_if_limited
from app.catalog.adapters.schemas import ProductData
from app.favorites.models import FavoriteLocation
from app.catalog.models import Product, ProductOffer, Store, StoreLocation
from app.catalog.schemas import ProductOfferRefreshResponse
from app.catalog.queries import get_product, validate_product_location_ids
from app.config import settings
from app.database import utc_now


def _unchecked_locations(
    product_id: int,
    city_id: int,
    after_location_id: int,
    offer_since: datetime,
    location_ids: set[int],
):
    """Находит точки без свежего результата, начиная после курсора."""
    return (
        select(StoreLocation)
        .join(Product, Product.store_id == StoreLocation.store_id)
        .outerjoin(
            ProductOffer,
            (ProductOffer.product_id == Product.id)
            & (ProductOffer.location_id == StoreLocation.id),
        )
        .where(
            Product.id == product_id,
            StoreLocation.city_id == city_id,
            StoreLocation.is_active,
            StoreLocation.id > after_location_id,
            StoreLocation.id.in_(location_ids),
            or_(
                (
                    ProductOffer.id.is_(None)
                    & (
                        StoreLocation.catalog_checked_at.is_(None)
                        | (StoreLocation.catalog_checked_at < offer_since)
                    )
                ),
                and_(
                    ProductOffer.id.is_not(None),
                    or_(
                        ProductOffer.last_checked.is_(None),
                        ProductOffer.last_checked < offer_since,
                    ),
                ),
            ),
        )
    )


logger = logging.getLogger(__name__)
# Блокировка исчезает, когда последний ожидающий завершает проверку этой пары.
_checks: WeakValueDictionary[tuple[int, int], asyncio.Lock] = WeakValueDictionary()


def _check_source_pause(code: str) -> None:
    if code not in SOURCES:
        raise HTTPException(503, "Магазин временно недоступен")
    retry_after = SOURCES[code].retry_after()
    if retry_after:
        raise HTTPException(
            429,
            "Источник временно ограничил запросы",
            headers={"Retry-After": str(retry_after)},
        )


async def _fetch_offer(
    code: str, location: StoreLocation, external_id: str
) -> tuple[ProductData | None, bool]:
    """Не считаем сбой источника доказательством отсутствия товара."""
    try:
        async with asyncio.timeout(20):
            proxy = await sync._city_proxy(location.city_id) if code == "magnit" else None
            item = await fetch_point(code, location, external_id, proxy)
            # У Магнита None означает неверную карточку. Остальные адаптеры
            # возвращают None только при ответе 404 для выбранного товара.
            return item, item is None and code != "magnit"
    except Exception as exc:
        if code == "magnit" and isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
            return None, True
        logger.warning(
            "Сеть %s, город %s, точка %s: ручное обновление товара %s: %s",
            code, location.city_id, location.external_id, external_id, exc,
        )
        if pause_if_limited(code, exc):
            _check_source_pause(code)
        return None, False


async def _refresh_location(
    db: AsyncSession, code: str, location: StoreLocation, product_id: int,
    external_id: str, target,
) -> bool:
    """Повторно проверяет дату цены перед запросом и перед записью."""
    pending = target.where(StoreLocation.id == location.id).with_only_columns(StoreLocation.id)
    still_needed = await db.scalar(pending)
    await db.rollback()
    if still_needed is None:
        return True
    _check_source_pause(code)
    item, not_listed = await _fetch_offer(code, location, external_id)
    if item is None and not_listed is False:
        return False

    async with sync._write_lock:
        # Плановый обход мог записать свежую цену за время HTTP-запроса.
        if await db.scalar(pending) is None:
            await db.rollback()
            return True
        if not_listed:
            offer = await db.scalar(
                select(ProductOffer).where(
                    ProductOffer.product_id == product_id, ProductOffer.location_id == location.id
                )
            )
            if offer is None:
                offer = ProductOffer(product_id=product_id, location_id=location.id)
                db.add(offer)
            offer.current_price_kopecks = None
            offer.previous_price_kopecks = None
            offer.discount_percent = None
            offer.quantity = None
            offer.in_stock = None if code == "magnit" else False
            offer.loyalty_card = False
            offer.price_unit = None
            offer.last_checked = utc_now()
        else:
            await sync.save_manual_offer_observation(db, location, item)
        await db.commit()
    return True


async def refresh_product_offer(
    product_id: int,
    city_id: int,
    after_location_id: int,
    user_id: int,
    db: AsyncSession,
    *,
    scope: str = "favorites",
    location_ids: set[int] | None = None,
) -> ProductOfferRefreshResponse:
    """Проверяет один адрес и возвращает карточку с новым прогрессом."""
    offer_since = utc_now() - timedelta(hours=settings.PRODUCT_OFFER_MAX_AGE_HOURS)
    target_product = (await db.execute(
        select(Product.external_id, Store.code)
        .join(Store, Store.id == Product.store_id)
        .where(Product.id == product_id, Store.is_active)
    )).first()
    if target_product is None:
        raise HTTPException(404, "Товар не найден")
    external_id, code = target_product
    if scope == "selected" and not location_ids:
        raise HTTPException(422, "Для выбранного обхода укажите адреса")

    favorite_location_ids = set(
        await db.scalars(
            select(FavoriteLocation.location_id)
            .join(StoreLocation, StoreLocation.id == FavoriteLocation.location_id)
            .join(Product, Product.id == product_id)
            .where(
                FavoriteLocation.user_id == user_id,
                StoreLocation.city_id == city_id,
                StoreLocation.is_active,
                StoreLocation.store_id == Product.store_id,
            )
        )
    )
    selected_location_ids = None
    if location_ids is not None:
        selected_location_ids = await validate_product_location_ids(
            product_id, city_id, db, location_ids
        )
    refresh_location_ids = (
        selected_location_ids if scope == "selected" else favorite_location_ids
    )
    target = _unchecked_locations(
        product_id, city_id, after_location_id, offer_since, refresh_location_ids
    )
    location = await db.scalar(target.order_by(StoreLocation.id).limit(1))
    failed_locations = 0
    if location is not None:
        after_location_id = location.id
        db.expunge(location)
        await db.rollback()
        # Не задерживаем другие магазины или товары во время HTTP-запроса.
        lock = _checks.setdefault((product_id, location.id), asyncio.Lock())
        async with lock:
            success = await _refresh_location(
                db, code, location, product_id, external_id, target
            )
            failed_locations = int(not success)

    remaining = _unchecked_locations(
        product_id, city_id, after_location_id, offer_since, refresh_location_ids
    )
    return ProductOfferRefreshResponse(
        product=await get_product(
            product_id,
            city_id,
            db,
            offer_since=offer_since,
            location_ids=favorite_location_ids,
            selected_location_ids=selected_location_ids,
        ),
        after_location_id=after_location_id,
        remaining_locations=await db.scalar(
            select(func.count()).select_from(remaining.subquery())
        )
        or 0,
        failed_locations=failed_locations,
    )
