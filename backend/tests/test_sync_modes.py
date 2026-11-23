from decimal import Decimal

from sqlalchemy import select

from app.catalog import sync
from app.catalog.models import Product, ProductOffer, StoreLocation
from app.database import AsyncSessionLocal


SWEETS = {"id": 22, "name": "Шоколад и конфеты"}


def _raw(product_id: str, discount: int, store_code: str) -> dict:
    """Создаёт исходные данные товара Magnit."""
    return {
        "productId": product_id,
        "name": f"Товар {product_id}",
        "storeCode": store_code,
        "price": 10000,
        "quantity": 3,
        "promotion": {
            "discountPercent": discount,
            "oldPrice": 15000 if discount else None,
            "isPromotion": bool(discount),
        },
        "gallery": [],
        "category": SWEETS,
    }


async def _add_offer(location: StoreLocation, product_id: int) -> None:
    """Добавляет предложение товара в базу данных."""
    async with AsyncSessionLocal() as db:
        offer = await db.scalar(
            select(ProductOffer).where(
                ProductOffer.product_id == product_id,
                ProductOffer.location_id == location.id,
            )
        )
        if offer is None:
            offer = ProductOffer(
                location_id=location.id,
                product_id=product_id,
                current_price_kopecks=10000,
                discount_percent=Decimal("0"),
            )
            db.add(offer)
        offer.in_stock = True
        await db.commit()


async def _offer(product_id: int, location_id: int) -> ProductOffer:
    """Возвращает сохранённое предложение товара."""
    async with AsyncSessionLocal() as db:
        return await db.scalar(
            select(ProductOffer).where(
                ProductOffer.product_id == product_id,
                ProductOffer.location_id == location_id,
            )
        )


def test_default_scan_continues_after_failure_then_stops_at_first_complete(
    client, catalog, monkeypatch
):
    """Проверяет продолжение сканирования после ошибки и остановку после полного результата."""
    locations = [
        location
        for location in client.portal.call(sync._active_locations)
        if location.city_id == 1
    ][:3]
    assert len(locations) >= 2

    async def get_missing_product():
        """Ищет товар, отсутствующий в каталоге."""
        async with AsyncSessionLocal() as db:
            return await db.scalar(select(Product).where(Product.external_id == "p-2"))

    missing = client.portal.call(get_missing_product)
    client.portal.call(_add_offer, locations[0], missing.id)
    client.portal.call(_add_offer, locations[1], missing.id)
    markers_before = client.portal.call(
        _catalog_markers, [location.id for location in locations[:2]]
    )
    calls = []
    monkeypatch.setattr(sync.settings, "EXPANDED_CITY_CODES", "")

    async def read(location, **_):
        """Читает предложения для местоположений в тестовом сценарии."""
        calls.append(location.id)
        if location.id == locations[0].id:
            raise RuntimeError("point unavailable")
        item = sync.magnit.parse_product(_raw("p-1", 25, location.external_id))
        return {item.external_id: item}, True

    monkeypatch.setattr(sync, "_read_catalog", read)
    client.portal.call(sync._refresh_city_catalog, locations)

    assert calls == [locations[0].id, locations[1].id]
    unchanged = client.portal.call(_offer, missing.id, locations[0].id)
    absent = client.portal.call(_offer, missing.id, locations[1].id)
    markers = client.portal.call(_catalog_markers, [location.id for location in locations[:2]])
    assert unchanged.in_stock is True
    assert absent.in_stock is False
    assert markers[locations[0].id] == markers_before[locations[0].id]
    assert markers[locations[1].id] is not None


def test_all_locations_scan_continues_after_first_complete(client, catalog, monkeypatch):
    """Проверяет сканирование всех местоположений после первого полного результата."""
    locations = [
        location
        for location in client.portal.call(sync._active_locations)
        if location.city_id == 1
    ][:2]
    assert len(locations) == 2
    calls = []
    monkeypatch.setattr(sync.settings, "EXPANDED_CITY_CODES", "khanty-mansiysk")

    async def read(location, **_):
        """Читает предложения для местоположений в тестовом сценарии."""
        calls.append(location.id)
        discount = 20 if location.id == locations[0].id else 35
        item = sync.magnit.parse_product(_raw("p-1", discount, location.external_id))
        return {item.external_id: item}, True

    monkeypatch.setattr(sync, "_read_catalog", read)
    client.portal.call(sync._refresh_city_catalog, locations)

    assert calls == [location.id for location in locations]
    async def discounts_by_location():
        """Возвращает скидки товара по местоположениям."""
        async with AsyncSessionLocal() as db:
            product = await db.scalar(select(Product).where(Product.external_id == "p-1"))
            offers = await db.scalars(
                select(ProductOffer).where(
                    ProductOffer.product_id == product.id,
                    ProductOffer.location_id.in_([location.id for location in locations]),
                )
            )
            return {offer.location_id: offer.discount_percent for offer in offers}

    discounts = client.portal.call(discounts_by_location)
    assert discounts[locations[0].id] == Decimal("20.00")
    assert discounts[locations[1].id] == Decimal("35.00")


def test_partial_response_does_not_invalidate_and_catalog_preserves_pending_change(
    client, catalog, monkeypatch
):
    """Проверяет сохранение данных при частичном ответе и ожидаемом изменении."""
    locations = [
        location
        for location in client.portal.call(sync._active_locations)
        if location.city_id == 1
    ][:2]

    async def mark_pending():
        """Отмечает предложение как ожидающее обновления."""
        async with AsyncSessionLocal() as db:
            product = await db.scalar(select(Product).where(Product.external_id == "p-1"))
            offer = await db.scalar(
                select(ProductOffer).where(
                    ProductOffer.product_id == product.id,
                    ProductOffer.location_id == locations[0].id,
                )
            )
            offer.needs_tracking_check = True
            await db.commit()
            return product.id

    product_id = client.portal.call(mark_pending)
    client.portal.call(_add_offer, locations[0], catalog["candy"])
    client.portal.call(_add_offer, locations[1], catalog["candy"])
    markers_before = client.portal.call(
        _catalog_markers, [location.id for location in locations]
    )
    monkeypatch.setattr(sync.settings, "EXPANDED_CITY_CODES", "khanty-mansiysk")

    async def read(location, **_):
        """Читает предложения для местоположений в тестовом сценарии."""
        item = sync.magnit.parse_product(_raw("p-1", 30, location.external_id))
        return {item.external_id: item}, location.id == locations[1].id

    monkeypatch.setattr(sync, "_read_catalog", read)
    client.portal.call(sync._refresh_city_catalog, locations)

    stale = client.portal.call(_offer, catalog["candy"], locations[0].id)
    absent = client.portal.call(_offer, catalog["candy"], locations[1].id)
    changed = client.portal.call(_offer, product_id, locations[0].id)
    markers = client.portal.call(_catalog_markers, [location.id for location in locations])
    assert stale.in_stock is True
    assert absent.in_stock is False
    assert markers[locations[0].id] == markers_before[locations[0].id]
    assert markers[locations[1].id] is not None
    assert changed.needs_tracking_check is True
    assert changed.discount_percent == Decimal("30.00")


async def _catalog_markers(location_ids: list[int]) -> dict[int, object]:
    """Возвращает маркеры каталога для местоположений."""
    async with AsyncSessionLocal() as db:
        locations = await db.scalars(
            select(StoreLocation).where(StoreLocation.id.in_(location_ids))
        )
        return {location.id: location.catalog_checked_at for location in locations}
