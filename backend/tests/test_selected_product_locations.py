from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.catalog.models import Product, ProductOffer, Store, StoreLocation
from app.config import settings
from app.database import AsyncSessionLocal, utc_now


@pytest.fixture(autouse=True)
def authenticate_requests(client, login):
    """Добавляет авторизацию на время теста и затем удаляет её."""
    client.headers.update(login())
    yield
    client.headers.pop("Authorization", None)


async def _locations(city_id: int) -> list[StoreLocation]:
    """Возвращает активные магазины указанного города."""
    async with AsyncSessionLocal() as db:
        return list(
            await db.scalars(
                select(StoreLocation)
                .where(StoreLocation.city_id == city_id, StoreLocation.is_active)
                .order_by(StoreLocation.id)
            )
        )


async def _catalog_location(product_id: int) -> int | None:
    """Возвращает место каталога товара."""
    async with AsyncSessionLocal() as db:
        return await db.scalar(
            select(Product.catalog_location_id).where(Product.id == product_id)
        )


def _save_offers(client, product_id: int, values: dict[int, dict]) -> None:
    """Сохраняет тестовые предложения для местоположений."""
    async def save():
        """Сохраняет тестовые предложения в базе данных."""
        async with AsyncSessionLocal() as db:
            for location_id, fields in values.items():
                offer = await db.scalar(
                    select(ProductOffer).where(
                        ProductOffer.product_id == product_id,
                        ProductOffer.location_id == location_id,
                    )
                )
                if offer is None:
                    offer = ProductOffer(product_id=product_id, location_id=location_id)
                    db.add(offer)
                for name, value in fields.items():
                    setattr(offer, name, value)
            await db.commit()

    client.portal.call(save)


def test_selected_offers_are_separate_and_drive_product_summary(
    client, catalog, monkeypatch
):
    """Проверяет раздельное хранение выбранных предложений и сводку товара."""
    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "khanty-mansiysk")
    locations = client.portal.call(_locations, 1)
    catalog_location = client.portal.call(_catalog_location, catalog["chocolate"])
    candidates = [location for location in locations if location.id != catalog_location]
    selected, other = candidates[:2]
    now = utc_now()
    _save_offers(
        client,
        catalog["chocolate"],
        {
            selected.id: {
                "current_price_kopecks": 5000,
                "previous_price_kopecks": 8000,
                "discount_percent": Decimal("37.5"),
                "in_stock": True,
                "last_checked": now,
            },
            other.id: {
                "current_price_kopecks": 8000,
                "in_stock": True,
                "last_checked": now,
            },
        },
    )

    default = client.get(f"/api/products/{catalog['chocolate']}").json()
    assert default["selected_offers"] is None
    assert default["offers"] == default["favorite_offers"]

    selected_result = client.get(
        f"/api/products/{catalog['chocolate']}", params={"location_ids": selected.id}
    )
    assert selected_result.status_code == 200
    detail = selected_result.json()
    assert [offer["location_id"] for offer in detail["selected_offers"]] == [selected.id]
    assert [offer["location_id"] for offer in detail["favorite_offers"]] != [selected.id]
    assert detail["offers"] == detail["favorite_offers"]
    assert detail["current_price"] == "50"
    assert detail["price_location_id"] == selected.id
    assert detail["selected_checked_locations"] == 1
    assert detail["selected_total_locations"] == 1

    _save_offers(
        client,
        catalog["chocolate"],
        {
            selected.id: {
                "current_price_kopecks": 7500,
                "in_stock": True,
                "last_checked": now - timedelta(days=2),
            },
            other.id: {
                "current_price_kopecks": 3000,
                "in_stock": True,
                "last_checked": now,
            },
        },
    )
    stale_selected = client.get(
        f"/api/products/{catalog['chocolate']}", params={"location_ids": selected.id}
    ).json()
    assert stale_selected["selected_offers"] == []
    assert stale_selected["current_price"] is None
    assert stale_selected["price_status"] == "check_price"
    assert stale_selected["price_location_id"] is None


def test_selected_offer_ids_cannot_cross_cities_or_stores(client, catalog):
    """Проверяет запрет выбора предложений из другого города или магазина."""
    async def create_invalid_locations():
        """Создаёт местоположения для проверки недопустимого выбора."""
        async with AsyncSessionLocal() as db:
            store_id = await db.scalar(select(Store.id).where(Store.is_active))
            other_city = StoreLocation(
                store_id=store_id,
                city_id=2,
                address="Тестовый чужой город",
                external_id="selected-test-other-city",
            )
            inactive = StoreLocation(
                store_id=store_id,
                city_id=1,
                address="Неактивная тестовая точка",
                external_id="selected-test-inactive",
                is_active=False,
            )
            other_store = Store(code="selected-test", name="Тестовая другая сеть")
            db.add_all([other_city, inactive, other_store])
            await db.flush()
            wrong_store = StoreLocation(
                store_id=other_store.id,
                city_id=1,
                address="Точка другой тестовой сети",
                external_id="selected-test-wrong-store",
            )
            db.add(wrong_store)
            await db.flush()
            await db.commit()
            return other_city.id, inactive.id, wrong_store.id, other_store.id

    other_city_id, inactive_id, wrong_store_id, other_store_id = client.portal.call(
        create_invalid_locations
    )
    try:
        for location_id in (other_city_id, inactive_id, wrong_store_id):
            response = client.get(
                f"/api/products/{catalog['chocolate']}",
                params={"location_ids": location_id},
            )
            assert response.status_code == 422
    finally:
        async def remove_location():
            """Удаляет последнее тестовое местоположение."""
            async with AsyncSessionLocal() as db:
                await db.execute(
                    delete(StoreLocation).where(
                        StoreLocation.id.in_((other_city_id, inactive_id, wrong_store_id))
                    )
                )
                await db.execute(delete(Store).where(Store.id == other_store_id))
                await db.commit()

        client.portal.call(remove_location)


def test_selected_refresh_uses_only_requested_locations(client, catalog, monkeypatch):
    """Проверяет обновление только выбранных местоположений."""
    from app.catalog.adapters import magnit

    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "khanty-mansiysk")
    locations = client.portal.call(_locations, 1)
    catalog_location = client.portal.call(_catalog_location, catalog["chocolate"])
    selected = next(location for location in locations if location.id != catalog_location)
    _save_offers(
        client,
        catalog["chocolate"],
        {
            selected.id: {
                "current_price_kopecks": 8000,
                "in_stock": True,
                "last_checked": utc_now() - timedelta(days=2),
            }
        },
    )

    async def fetch_product(store_code, product_id, **_kwargs):
        """Возвращает тестовый товар из адаптера."""
        return {
            "productId": product_id,
            "name": "Тёмный ШОКОЛАД 70%",
            "storeCode": store_code,
            "price": 4900,
            "quantity": 1,
            "promotion": {"discountPercent": 20, "oldPrice": 6100, "isPromotion": True},
            "gallery": [],
            "category": {"id": 22, "name": "Сладости"},
        }

    monkeypatch.setattr(magnit, "fetch_product", fetch_product)
    response = client.post(
        f"/api/products/{catalog['chocolate']}/offers/refresh",
        json={"scope": "selected", "location_ids": [selected.id]},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["after_location_id"] == selected.id
    assert result["remaining_locations"] == 0
    assert [offer["location_id"] for offer in result["product"]["selected_offers"]] == [selected.id]
    assert result["product"]["selected_checked_locations"] == 1

    favorite_refresh = client.post(
        f"/api/products/{catalog['chocolate']}/offers/refresh",
        json={"scope": "favorites", "location_ids": [selected.id]},
    )
    assert favorite_refresh.status_code == 200
    favorite_product = favorite_refresh.json()["product"]
    assert [offer["location_id"] for offer in favorite_product["selected_offers"]] == [selected.id]
    assert favorite_product["price_location_id"] == selected.id

    empty_selected = client.post(
        f"/api/products/{catalog['chocolate']}/offers/refresh",
        json={"scope": "selected", "location_ids": []},
    )
    assert empty_selected.status_code == 422
