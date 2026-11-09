from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.catalog.models import ProductOffer, StoreLocation
from app.database import AsyncSessionLocal, utc_now


@pytest.fixture(autouse=True)
def authenticate_catalog_requests(client, login):
    client.headers.update(login())
    yield
    client.headers.pop("Authorization", None)


def test_catalog_requires_authenticated_user(client, catalog, login):
    client.headers.pop("Authorization", None)
    paths = [
        "/api/stores",
        "/api/categories",
        "/api/products",
        f"/api/products/{catalog['chocolate']}",
    ]

    for path in paths:
        assert client.get(path).status_code == 401

    client.headers.update({"Authorization": "Bearer invalid-token"})
    for path in paths:
        assert client.get(path).status_code == 401

    client.headers.update(login())
    assert client.get("/api/stores").status_code == 200
    assert client.get("/api/categories").status_code == 200
    assert client.get("/api/products").status_code == 200
    assert client.get(f"/api/products/{catalog['chocolate']}").status_code == 200


def _names(response) -> list[str]:
    assert response.status_code == 200
    return [item["name"] for item in response.json()["items"]]


def test_stores_and_categories_with_product_counts(client, catalog):
    stores = client.get("/api/stores").json()
    assert stores["total"] == 1
    assert stores["items"][0]["name"] == "Магнит"

    categories = client.get("/api/categories", params={"store_id": catalog["store"]})
    assert categories.status_code == 200
    counts = {
        item["name"]: item["product_count"] for item in categories.json()["items"]
    }
    assert counts == {"Молочное": 2, "Сладости": 2}

    other_store = client.get("/api/categories", params={"store_id": 999})
    assert other_store.json() == {"items": [], "total": 0}


def test_search_ignores_case_and_yo_and_escapes_like_wildcards(client, catalog):
    assert _names(client.get("/api/products", params={"search": "темный шоколад"})) == [
        "Тёмный ШОКОЛАД 70%"
    ]
    assert _names(client.get("/api/products", params={"search": "ТЁМН"})) == [
        "Тёмный ШОКОЛАД 70%"
    ]
    # % и _ ищутся как обычные символы, а не как шаблоны LIKE.
    assert _names(client.get("/api/products", params={"search": "70%"})) == [
        "Тёмный ШОКОЛАД 70%"
    ]
    assert _names(client.get("/api/products", params={"search": "_"})) == [
        "Конфеты_ассорти"
    ]


def test_filters_convert_rubles_to_kopecks(client, catalog):
    by_price = client.get(
        "/api/products", params={"min_price": "89.5", "max_price": "130"}
    )
    assert sorted(_names(by_price)) == ["Молоко 3,2%", "Тёмный ШОКОЛАД 70%"]

    # Граница с долей копейки не расширяет диапазон.
    assert _names(client.get("/api/products", params={"max_price": "89.499"})) == []

    assert sorted(
        _names(client.get("/api/products", params={"min_discount_percent": "10"}))
    ) == ["Молоко 3,2%", "Тёмный ШОКОЛАД 70%"]
    assert _names(
        client.get(
            "/api/products",
            params={"category_id": catalog["sweets"], "in_stock": "false"},
        )
    ) == ["Конфеты_ассорти"]


def test_filters_accept_multiple_store_ids(client, catalog):
    params = [("store_ids", 999), ("store_ids", catalog["store"])]
    assert len(_names(client.get("/api/products", params=params))) == 4
    assert len(_names(client.get("/api/categories", params=params))) == 2
    assert client.get("/api/products", params={"store_ids": 0}).status_code == 422


def test_sorting_keeps_unknown_values_last_and_paginates(client, catalog):
    assert _names(client.get("/api/products")) == [
        "Тёмный ШОКОЛАД 70%",
        "Молоко 3,2%",
        "Конфеты_ассорти",
        "Кефир",
    ]
    assert _names(client.get("/api/products", params={"sort": "price_asc"})) == [
        "Молоко 3,2%",
        "Тёмный ШОКОЛАД 70%",
        "Конфеты_ассорти",
        "Кефир",
    ]
    assert _names(client.get("/api/products", params={"sort": "recently_checked"}))[
        :2
    ] == ["Конфеты_ассорти", "Тёмный ШОКОЛАД 70%"]

    page = client.get("/api/products", params={"page": 2, "page_size": 3}).json()
    assert page["total"] == 4
    assert page["pages"] == 2
    assert [item["name"] for item in page["items"]] == ["Кефир"]


def test_product_card_returns_rubles_and_404_for_missing(client, catalog):
    response = client.get(f"/api/products/{catalog['chocolate']}")
    assert response.status_code == 200
    card = response.json()
    assert card["current_price"] == "129.99"
    assert card["previous_price"] == "199.99"
    assert card["discount_percent"] == "35.00"
    assert card["category_id"] == catalog["sweets"]
    assert "description" in card
    assert card["checked_locations"] == 1
    assert card["total_locations"] == 24
    assert card["price_location_address"] == "ул. Энгельса, 1"
    assert card["offers"][0]["address"] == "ул. Энгельса, 1"

    unknown = client.get(f"/api/products/{catalog['unknown']}").json()
    assert unknown["current_price"] is None
    assert unknown["discount_percent"] is None
    assert unknown["in_stock"] is None
    assert len(unknown["offers"]) == 24
    assert all(
        offer["in_stock"] is None and offer["last_checked"] is None
        for offer in unknown["offers"]
    )
    assert unknown["checked_locations"] == 0
    assert unknown["total_locations"] == 24

    assert client.get("/api/products/999999").status_code == 404


def _save_offers(client, product_id, offers):
    async def add_offers():
        async with AsyncSessionLocal() as db:
            locations = {
                location.external_id: location
                for location in await db.scalars(
                    select(StoreLocation).where(StoreLocation.external_id.in_(offers))
                )
            }
            for code, values in offers.items():
                db.add(
                    ProductOffer(
                        product_id=product_id, location_id=locations[code].id, **values
                    )
                )
            await db.commit()

    client.portal.call(add_offers)


def test_catalog_uses_best_available_discount_and_counts_known_addresses(
    client, catalog
):
    product_id = catalog["chocolate"]
    now = utc_now()
    _save_offers(
        client,
        product_id,
        {
            "508957": dict(
                current_price_kopecks=11950,
                previous_price_kopecks=20950,
                discount_percent=Decimal("40"),
                in_stock=True,
                last_checked=now,
            ),
            "860471": dict(
                current_price_kopecks=10000,
                discount_percent=Decimal("90"),
                in_stock=False,
                last_checked=now,
            ),
            "860493": dict(
                current_price_kopecks=10950,
                discount_percent=Decimal("10"),
                in_stock=True,
                last_checked=now,
            ),
            "730503": dict(
                current_price_kopecks=1000,
                discount_percent=Decimal("99"),
                in_stock=True,
                last_checked=now - timedelta(days=2),
            ),
        },
    )
    card = client.get(f"/api/products/{product_id}").json()

    assert card["catalog_location_address"] == "ул. Энгельса, 1"
    assert card["price_location_address"] == "ул. Уральская, 7"
    assert card["discount_percent"] == "40.00"
    assert card["current_price"] == "119.5"
    assert card["previous_price"] == "209.5"
    assert card["checked_locations"] == 4
    assert card["total_locations"] == 24
    assert len(card["offers"]) == 24
    assert len({row["location_id"] for row in card["offers"]}) == 24
    assert [(row["address"], row["in_stock"]) for row in card["offers"][:4]] == [
        ("ул. Уральская, 7", True),
        ("ул. Энгельса, 1", True),
        ("ул. Пионерская, 70", True),
        ("ул. Светлая, 67", False),
    ]
    assert all(row["in_stock"] is None for row in card["offers"][4:])
    stale = next(row for row in card["offers"] if row["address"] == "ул. Доронина, 19")
    assert stale["current_price"] is None
    assert stale["last_checked"] is None

    products = client.get("/api/products", params={"min_discount_percent": 40}).json()
    assert products["total"] == 1
    assert products["items"][0]["price_location_address"] == "ул. Уральская, 7"
    assert products["items"][0]["current_price"] == "119.5"

    mismatched = client.get(
        "/api/products",
        params={
            "search": "шоколад",
            "min_discount_percent": 40,
            "max_price": 110,
        },
    ).json()
    assert mismatched["total"] == 0


def test_newer_out_of_stock_offer_replaces_catalog_at_same_address(client, catalog):
    product_id = catalog["chocolate"]
    _save_offers(
        client, product_id, {"860497": dict(in_stock=False, last_checked=utc_now())}
    )
    card = client.get(f"/api/products/{product_id}").json()

    assert card["checked_locations"] == 1
    assert card["discount_percent"] is None
    assert card["in_stock"] is False
    assert card["offers"][0]["in_stock"] is False
    assert (
        _names(client.get("/api/products", params={"min_discount_percent": 30})) == []
    )


def test_newer_catalog_at_same_address_replaces_older_offer(client, catalog):
    product_id = catalog["chocolate"]
    _save_offers(
        client,
        product_id,
        {
            "860497": dict(
                current_price_kopecks=8000,
                discount_percent=Decimal("50"),
                in_stock=True,
                last_checked=utc_now() - timedelta(hours=3),
            ),
        },
    )
    card = client.get(f"/api/products/{product_id}").json()

    assert card["checked_locations"] == 1
    assert card["discount_percent"] == "35.00"
    assert card["offers"][0]["current_price"] == "129.99"
