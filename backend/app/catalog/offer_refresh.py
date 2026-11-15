"""Проверка одной точки при открытой карточке товара."""

import asyncio
from datetime import datetime, timedelta
from decimal import InvalidOperation

import httpx
from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import sync
from app.catalog.adapters import magnit
from app.catalog.adapters.schemas import ProductData
from app.favorites.models import FavoriteLocation
from app.catalog.models import Product, ProductOffer, Store, StoreLocation
from app.catalog.schemas import ProductOfferRefreshResponse
from app.catalog.service import get_product, validate_product_location_ids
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


def _check_source_pause() -> None:
    """Возвращает срок ожидания, пока действует общая пауза Магнита."""
    retry_after = sync.source_retry_after()
    if retry_after:
        raise HTTPException(
            429,
            "Источник временно ограничил запросы",
            headers={"Retry-After": str(retry_after)},
        )


async def _fetch_offer(location: StoreLocation, external_id: str) -> tuple[ProductData | None, bool]:
    """Принимает только известное наличие нужного товара в запрошенной точке."""
    try:
        # Оставляем запас до 30-секундного таймаута фронтенда.
        async with asyncio.timeout(20):
            raw = await magnit.fetch_product(
                location.external_id,
                external_id,
                store_type=location.store_type,
                proxy=(
                    settings.EXPANDED_MAGNIT_PROXY_URL or None
                    if await sync._city_is_expanded(location.city_id)
                    else None
                ),
            )
        item = magnit.parse_point_offer(
            raw, store_code=location.external_id, product_id=external_id
        )
        return item, False
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 404:
            return None, True
        return None, False
    except magnit.MagnitRateLimitError as error:
        sync.pause_source(error)
        raise HTTPException(
            429,
            "Источник временно ограничил запросы",
            headers={"Retry-After": str(sync.source_retry_after())},
        ) from error
    except (
        httpx.HTTPError,
        TimeoutError,
        RuntimeError,
        KeyError,
        TypeError,
        ValueError,
        InvalidOperation,
    ):
        return None, False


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
    external_id = await db.scalar(
        select(Product.external_id)
        .join(Store, Store.id == Product.store_id)
        .where(Product.id == product_id, Store.is_active)
    )
    if external_id is None:
        raise HTTPException(404, "Товар не найден")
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
    has_target = await db.scalar(target.with_only_columns(StoreLocation.id).limit(1))
    failed_locations = 0
    if has_target is not None:
        await db.rollback()
        # Плановый обход не задерживает ручную проверку выбранного адреса.
        # Перечитываем точку: другой запрос мог успеть сохранить свежий результат.
        _check_source_pause()
        location = await db.scalar(target.order_by(StoreLocation.id).limit(1))
        if location is not None:
            after_location_id = location.id
            # Отсоединяем точку, чтобы закрыть транзакцию на время HTTP-запроса.
            db.expunge(location)
            await db.rollback()
            item, not_listed = await _fetch_offer(location, external_id)
            if not_listed:
                offer = await db.scalar(select(ProductOffer).where(ProductOffer.product_id == product_id, ProductOffer.location_id == location.id))
                if offer is None:
                    offer = ProductOffer(product_id=product_id, location_id=location.id)
                    db.add(offer)
                offer.current_price_kopecks = None
                offer.previous_price_kopecks = None
                offer.discount_percent = None
                offer.quantity = None
                offer.in_stock = None
                offer.last_checked = utc_now()
                await db.commit()
            elif item is None:
                failed_locations = 1
            else:
                await sync.save_manual_offer_observation(db, location, item)
                await db.commit()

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
