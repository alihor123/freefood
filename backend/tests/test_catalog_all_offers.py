from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.catalog.models import Product, ProductOffer, StoreLocation
from app.config import settings
from app.database import AsyncSessionLocal, utc_now


@pytest.fixture(autouse=True)
def authenticate_requests(client, login):
    client.headers.update(login())
    yield
    client.headers.pop("Authorization", None)


async def _locations_for_city(city_id: int) -> list[StoreLocation]:
    async with AsyncSessionLocal() as db:
        return list(
            await db.scalars(
                select(StoreLocation)
                .where(StoreLocation.city_id == city_id, StoreLocation.is_active)
                .order_by(StoreLocation.id)
            )
        )


async def _locations_for_product(product_id: int) -> list[StoreLocation]:
    async with AsyncSessionLocal() as db:
        store_id = await db.scalar(
            select(Product.store_id).where(Product.id == product_id)
        )
        return list(
            await db.scalars(
                select(StoreLocation)
                .where(
                    StoreLocation.city_id == 1,
                    StoreLocation.store_id == store_id,
                    StoreLocation.is_active,
                )
                .order_by(StoreLocation.id)
            )
        )


async def _catalog_location_id(product_id: int) -> int | None:
    from app.catalog.models import Product

    async with AsyncSessionLocal() as db:
        return await db.scalar(
            select(Product.catalog_location_id).where(Product.id == product_id)
        )


def _save_offers(client, product_id: int, offers: dict[int, dict]) -> None:
    async def save():
        async with AsyncSessionLocal() as db:
            for location_id, values in offers.items():
                offer = await db.scalar(
                    select(ProductOffer).where(
                        ProductOffer.product_id == product_id,
                        ProductOffer.location_id == location_id,
                    )
                )
                if offer is None:
                    offer = ProductOffer(product_id=product_id, location_id=location_id)
                    db.add(offer)
                for name, value in values.items():
                    setattr(offer, name, value)
            await db.commit()

    client.portal.call(save)


def test_catalog_includes_stale_non_catalog_observations(client, catalog):
    locations = client.portal.call(_locations_for_city, 1)
    old_checked = utc_now() - timedelta(days=3)
    _save_offers(
        client,
        catalog["chocolate"],
        {
            locations[1].id: {
                "current_price_kopecks": 7000,
                "previous_price_kopecks": 9000,
                "discount_percent": Decimal("22"),
                "in_stock": True,
                "last_checked": old_checked,
            }
        },
    )

    products = client.get("/api/products", params={"search": "шоколад"}).json()
    item = next(row for row in products["items"] if row["id"] == catalog["chocolate"])

    assert Decimal(item["current_price"]) == Decimal("70")
    assert item["price_location_id"] == locations[1].id
    assert item["price_location_address"] == locations[1].address


def test_catalog_chooses_cheapest_in_stock_offer_before_filters(client, catalog):
    locations = client.portal.call(_locations_for_city, 1)
    now = utc_now()
    _save_offers(
        client,
        catalog["chocolate"],
        {
            locations[1].id: {
                "current_price_kopecks": 9000,
                "previous_price_kopecks": 10000,
                "discount_percent": Decimal("10"),
                "in_stock": True,
                "last_checked": now,
            },
            locations[2].id: {
                "current_price_kopecks": 5000,
                "previous_price_kopecks": 10000,
                "discount_percent": Decimal("50"),
                "in_stock": True,
                "last_checked": now,
            },
            locations[3].id: {
                "current_price_kopecks": 1000,
                "discount_percent": Decimal("90"),
                "in_stock": False,
                "last_checked": now,
            },
        },
    )

    response = client.get("/api/products", params={"search": "шоколад"})
    card = next(row for row in response.json()["items"] if row["id"] == catalog["chocolate"])
    assert Decimal(card["current_price"]) == Decimal("50")
    assert Decimal(card["previous_price"]) == Decimal("100")
    assert Decimal(card["discount_percent"]) == Decimal("50")
    assert card["in_stock"] is True
    assert card["price_location_id"] == locations[2].id

    # Низкая скидка и цена дороже не могут выбрать другую точку товара.
    assert client.get(
        "/api/products", params={"search": "шоколад", "min_discount_percent": 60}
    ).json()["total"] == 0
    assert client.get(
        "/api/products", params={"search": "шоколад", "min_price": 80}
    ).json()["total"] == 0


def test_zero_and_missing_prices_do_not_create_product_price_summary(client, catalog):
    locations = client.portal.call(_locations_for_product, catalog["chocolate"])
    _save_offers(
        client,
        catalog["chocolate"],
        {
            locations[0].id: {
                "current_price_kopecks": 0,
                "previous_price_kopecks": 10000,
                "discount_percent": Decimal("100"),
                "in_stock": False,
                "last_checked": utc_now(),
            },
            locations[1].id: {
                "current_price_kopecks": None,
                "previous_price_kopecks": None,
                "discount_percent": Decimal("100"),
                "in_stock": True,
                "last_checked": utc_now(),
            },
        },
    )

    detail = client.get(f"/api/products/{catalog['chocolate']}").json()
    summary = next(
        item
        for item in client.get("/api/products", params={"search": "шоколад"}).json()["items"]
        if item["id"] == catalog["chocolate"]
    )

    assert detail["current_price"] is None
    assert detail["previous_price"] is None
    assert detail["discount_percent"] is None
    assert detail["price_location_id"] is None
    assert summary["current_price"] is None
    assert summary["discount_percent"] is None


def test_selected_out_of_stock_zero_price_has_no_summary(client, catalog):
    locations = client.portal.call(_locations_for_product, catalog["chocolate"])
    location = locations[0]
    _save_offers(
        client,
        catalog["chocolate"],
        {
            location.id: {
                "current_price_kopecks": 0,
                "previous_price_kopecks": 10000,
                "discount_percent": Decimal("100"),
                "in_stock": False,
                "last_checked": utc_now(),
            }
        },
    )

    detail = client.get(
        f"/api/products/{catalog['chocolate']}", params={"location_ids": location.id}
    ).json()

    assert detail["selected_checked_locations"] == 1
    assert detail["selected_offers"][0]["in_stock"] is False
    assert detail["current_price"] is None
    assert detail["discount_percent"] is None


def test_location_endpoint_and_optional_location_filter(client, catalog, monkeypatch):
    locations = client.portal.call(_locations_for_city, 1)
    response = client.get("/api/locations")
    assert response.status_code == 200
    assert response.json()["total"] == len(locations)
    assert all("store_id" in item for item in response.json()["items"])
    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "")
    assert client.get("/api/auth/me").json()["catalog_scan_all_locations"] is False

    catalog_location_id = client.portal.call(_catalog_location_id, catalog["chocolate"])
    location = next(item for item in locations if item.id != catalog_location_id)
    _save_offers(
        client,
        catalog["chocolate"],
        {
            location.id: {
                "current_price_kopecks": 5000,
                "in_stock": True,
                "last_checked": utc_now(),
            }
        },
    )
    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "")
    ignored = client.get("/api/products", params={"location_ids": location.id})
    assert ignored.status_code == 200

    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "khanty-mansiysk")
    filtered = client.get("/api/products", params={"location_ids": location.id})
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 4
    items = filtered.json()["items"]
    chocolate = next(item for item in items if item["id"] == catalog["chocolate"])
    assert chocolate["price_location_id"] == location.id
    assert chocolate["current_price"] == "50"
    assert all(item["current_price"] is None for item in items if item["id"] != catalog["chocolate"])


def test_catalog_routes_reject_city_outside_pilot(client, monkeypatch):
    monkeypatch.setattr(settings, "CITY_PILOT_CODES", "not-enabled")
    response = client.get("/api/products")
    assert response.status_code == 403
    assert response.json()["detail"] == "Город недоступен"


def test_catalog_filters_include_locations_only_for_expanded_city(
    client, catalog, monkeypatch
):
    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "khanty-mansiysk")
    response = client.get("/api/catalog/filters")
    assert response.status_code == 200
    filters = response.json()
    assert filters["stores"]
    assert filters["categories"]
    assert filters["locations"] == client.get("/api/locations").json()["items"]

    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "")
    disabled = client.get("/api/catalog/filters").json()
    assert disabled["locations"] is None
