from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.catalog.models import Product, ProductOffer, StoreLocation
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
    assert counts == {"Молочные продукты и яйца": 2, "Сладости и десерты": 2}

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


def test_category_selection_uses_union_and_empty_selection_means_all(client, catalog):
    """Несколько категорий объединяются, без выбора выдаётся весь каталог."""
    all_items = client.get("/api/products").json()["items"]
    sweets = client.get("/api/products", params={"category_ids": catalog["sweets"]})
    assert {item["category_id"] for item in sweets.json()["items"]} == {catalog["sweets"]}
    selected = client.get("/api/products", params=[
        ("category_ids", catalog["sweets"]), ("category_ids", catalog["dairy"]),
        ("category_ids", catalog["sweets"]),
    ])
    assert selected.status_code == 200
    assert {item["id"] for item in selected.json()["items"]} == {item["id"] for item in all_items}
    assert selected.json()["total"] == len(all_items)
    assert client.get("/api/products", params={"category_ids": -1}).status_code == 422
    assert client.get("/api/products", params={"category_ids": 999999}).json()["items"] == []
    categories = client.get("/api/categories").json()["items"]
    assert all(item["store_id"] is None and item["code"] for item in categories)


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
    assert card["total_locations"] == 10
    assert card["price_location_address"] == "ул. Энгельса, 1"
    assert card["offers"][0]["address"] == "ул. Энгельса, 1"

    unknown = client.get(f"/api/products/{catalog['unknown']}").json()
    assert unknown["current_price"] is None
    assert unknown["discount_percent"] is None
    assert unknown["in_stock"] is None
    assert unknown["offers"] == []
    assert unknown["checked_locations"] == 0
    assert unknown["total_locations"] == 10

    assert client.get("/api/products/999999").status_code == 404


def test_card_uses_best_city_price_without_adding_its_address_to_favorites(
    client, catalog
):
    card_before = client.get(
        f"/api/products/{catalog['chocolate']}"
    ).json()
    location_id = card_before["price_location_id"]
    response = client.put(
        f"/api/favorite-locations/{location_id}",
        json={"selected": False},
    )
    assert response.status_code == 200

    card = client.get(f"/api/products/{catalog['chocolate']}").json()
    assert card["current_price"] == "129.99"
    assert card["price_location_id"] == location_id
    assert card["price_location_address"] == "ул. Энгельса, 1"
    assert card["offers"] == []
    assert card["checked_locations"] == 0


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
                existing = await db.scalar(
                    select(ProductOffer).where(
                        ProductOffer.product_id == product_id,
                        ProductOffer.location_id == locations[code].id,
                    )
                )
                if existing is None:
                    existing = ProductOffer(
                        product_id=product_id, location_id=locations[code].id
                    )
                    db.add(existing)
                for name, value in values.items():
                    setattr(existing, name, value)
            await db.commit()

    client.portal.call(add_offers)


def test_product_detail_uses_best_fresh_offer_and_keeps_stale_fallback_separate(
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
                quantity=Decimal("7"),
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
                quantity=Decimal("1.250"),
                in_stock=True,
                last_checked=now,
            ),
            "730503": dict(
                current_price_kopecks=1000,
                discount_percent=Decimal("99"),
                in_stock=True,
                last_checked=now - timedelta(days=2),
            ),
            "867039": dict(current_price_kopecks=1000, last_checked=now),
        },
    )
    card = client.get(f"/api/products/{product_id}").json()

    assert card["price_location_address"] == "ул. Пионерская, 70"
    assert card["discount_percent"] == "10.00"
    assert card["current_price"] == "109.5"
    assert card["previous_price"] is None
    assert card["checked_locations"] == 5
    assert card["total_locations"] == 10
    # Fresh offers stay address-specific and sort before out-of-stock or unknown rows.
    assert card["offers"][1]["previous_price"] == "209.5"
    assert card["offers"][1]["quantity"] == "7.000"
    assert card["offers"][0]["quantity"] == "1.250"
    assert card["offers"][4]["previous_price"] is None
    assert [(row["address"], row["in_stock"]) for row in card["offers"][:4]] == [
        ("ул. Пионерская, 70", True),
        ("ул. Уральская, 7", True),
        ("ул. Энгельса, 1", True),
        ("ул. Светлая, 67", False),
    ]

    products = client.get("/api/products", params={"min_discount_percent": 40}).json()
    assert products["total"] == 1
    assert products["items"][0]["price_location_address"] == "ул. Доронина, 19"
    assert products["items"][0]["current_price"] == "10"

    mismatched = client.get(
        "/api/products",
        params={
            "search": "шоколад",
            "min_discount_percent": 100,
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


def test_stale_snapshot_remains_summary_but_is_not_a_fresh_offer(client, catalog):
    product_id = catalog["chocolate"]
    checked_at = (utc_now() - timedelta(days=2)).replace(microsecond=0)
    _save_offers(
        client,
        product_id,
        {
            "860497": dict(
                last_checked=checked_at,
            ),
        },
    )
    card = client.get(f"/api/products/{product_id}").json()
    products = client.get("/api/products", params={"search": "шоколад"}).json()
    summary = next(item for item in products["items"] if item["id"] == product_id)

    assert summary["discount_percent"] == "35.00"
    assert summary["current_price"] == "129.99"
    assert summary["price_location_address"] == "ул. Энгельса, 1"
    assert card["checked_locations"] == 0
    assert card["offers"] == []
    assert card["price_location_address"] == "ул. Энгельса, 1"
    assert card["current_price"] == "129.99"
    assert card["last_checked"] == checked_at.isoformat().replace(
        "+00:00", "Z"
    )


def test_manual_refresh_skips_fresh_out_of_stock_offer_and_refreshes_stale(
    client, catalog, monkeypatch
):
    from app.catalog.adapters import magnit

    locations = _locations_for_city(client, 1)
    now = utc_now()
    _save_offers(
        client,
        catalog["chocolate"],
        {
            locations[0].external_id: dict(in_stock=False, last_checked=now),
            locations[1].external_id: dict(
                current_price_kopecks=5000,
                in_stock=True,
                last_checked=now - timedelta(days=2),
            ),
        },
    )
    calls = []

    async def fetch_product(store_code, product_id, **_):
        calls.append(store_code)
        return {
            "productId": product_id,
            "name": "Тёмный ШОКОЛАД 70%",
            "storeCode": store_code,
            "price": 9000,
            "quantity": 0,
            "promotion": {"discountPercent": None, "oldPrice": None, "isPromotion": False},
            "gallery": [],
            "category": {"id": 22, "name": "Сладости"},
        }

    monkeypatch.setattr(magnit, "fetch_product", fetch_product)
    response = client.post(
        f"/api/products/{catalog['chocolate']}/offers/refresh",
        json={"after_location_id": 0},
    )

    assert response.status_code == 200
    result = response.json()
    assert calls == [locations[1].external_id]
    assert result["after_location_id"] == locations[1].id
    assert result["failed_locations"] == 0
    assert result["product"]["checked_locations"] == 2
    assert any(
        offer["location_id"] == locations[0].id and offer["in_stock"] is False
        for offer in result["product"]["offers"]
    )

    async def refreshed_offer():
        async with AsyncSessionLocal() as db:
            return await db.scalar(
                select(ProductOffer).where(
                    ProductOffer.product_id == catalog["chocolate"],
                    ProductOffer.location_id == locations[1].id,
                )
            )

    saved = client.portal.call(refreshed_offer)
    assert saved.in_stock is False
    assert saved.quantity == Decimal("0.000")
    assert saved.current_price_kopecks == 9000
    assert saved.last_checked > now - timedelta(minutes=1)


def test_manual_refresh_skips_missing_offer_after_fresh_full_scan(
    client, catalog, monkeypatch
):
    locations = _locations_for_city(client, 1)
    missing = _locations_for_product(client, catalog["chocolate"], locations)[-1]
    _set_catalog_checked_at(client, missing.id, utc_now())
    calls = []

    async def fetch_product(*_args, **_kwargs):
        calls.append(True)
        raise AssertionError("A fresh full scan already checked this missing product")

    from app.catalog.adapters import magnit

    monkeypatch.setattr(magnit, "fetch_product", fetch_product)
    response = client.post(
        f"/api/products/{catalog['chocolate']}/offers/refresh",
        json={
            "scope": "selected",
            "location_ids": [missing.id],
            "after_location_id": missing.id - 1,
        },
    )

    assert response.status_code == 200
    result = response.json()
    assert calls == []
    assert result["after_location_id"] == missing.id - 1
    assert result["remaining_locations"] == 0
    assert result["product"]["checked_locations"] >= 1


def test_manual_refresh_does_not_trust_stale_full_scan_marker(
    client, catalog, monkeypatch
):
    locations = _locations_for_city(client, 1)
    stale = _locations_for_product(client, catalog["chocolate"], locations)[-1]
    _set_catalog_checked_at(client, stale.id, utc_now() - timedelta(days=2))
    calls = []

    async def fetch_product(store_code, product_id, **_kwargs):
        calls.append(store_code)
        return {
            "productId": product_id,
            "name": "Тёмный ШОКОЛАД 70%",
            "storeCode": store_code,
            "price": 9000,
            "quantity": 1,
            "promotion": {"discountPercent": None, "oldPrice": None, "isPromotion": False},
            "gallery": [],
            "category": {"id": 22, "name": "Сладости"},
        }

    from app.catalog.adapters import magnit

    monkeypatch.setattr(magnit, "fetch_product", fetch_product)
    response = client.post(
        f"/api/products/{catalog['chocolate']}/offers/refresh",
        json={
            "scope": "selected",
            "location_ids": [stale.id],
            "after_location_id": stale.id - 1,
        },
    )

    assert response.status_code == 200
    assert calls == [stale.external_id]
    assert response.json()["after_location_id"] == stale.id


def _locations_for_city(client, city_id):
    async def query():
        async with AsyncSessionLocal() as db:
            return list(
                await db.scalars(
                    select(StoreLocation)
                    .where(StoreLocation.city_id == city_id)
                    .order_by(StoreLocation.id)
                )
            )

    return client.portal.call(query)


def _set_catalog_checked_at(client, location_id, checked_at):
    async def save():
        async with AsyncSessionLocal() as db:
            location = await db.get(StoreLocation, location_id)
            location.catalog_checked_at = checked_at
            await db.commit()

    client.portal.call(save)


def _locations_for_product(client, product_id, locations):
    async def query():
        async with AsyncSessionLocal() as db:
            store_id = await db.scalar(
                select(Product.store_id).where(Product.id == product_id)
            )
            return [location for location in locations if location.store_id == store_id]

    return client.portal.call(query)


def test_manual_refresh_failure_preserves_offer_and_advances_cursor(
    client, catalog, monkeypatch
):
    from app.catalog.adapters import magnit

    locations = _locations_for_city(client, 1)
    stale_check = utc_now() - timedelta(days=2)
    _save_offers(
        client,
        catalog["chocolate"],
        {
            locations[0].external_id: dict(in_stock=False, last_checked=utc_now()),
            locations[1].external_id: dict(
                current_price_kopecks=5000,
                discount_percent=Decimal("40"),
                in_stock=True,
                last_checked=stale_check,
            ),
        },
    )

    async def fail_fetch(*_args, **_kwargs):
        raise RuntimeError("Магнит не ответил")

    monkeypatch.setattr(magnit, "fetch_product", fail_fetch)
    response = client.post(
        f"/api/products/{catalog['chocolate']}/offers/refresh",
        json={"after_location_id": locations[0].id},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["after_location_id"] == locations[1].id
    assert result["failed_locations"] == 1

    async def saved_offer():
        async with AsyncSessionLocal() as db:
            return await db.scalar(
                select(ProductOffer).where(
                    ProductOffer.product_id == catalog["chocolate"],
                    ProductOffer.location_id == locations[1].id,
                )
            )

    saved = client.portal.call(saved_offer)
    assert saved.current_price_kopecks == 5000
    assert saved.discount_percent == Decimal("40.00")
    assert saved.in_stock is True
    assert saved.last_checked.replace(tzinfo=stale_check.tzinfo) == stale_check
