from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.catalog.models import Product, ProductOffer, StoreLocation
from app.database import AsyncSessionLocal, utc_now


@pytest.fixture(autouse=True)
def authenticate_catalog_requests(client, login):
    """Авторизует запросы каталога на время теста."""
    client.headers.update(login())
    yield
    client.headers.pop("Authorization", None)


def test_catalog_requires_authenticated_user(client, catalog, login):
    """Проверяет требование авторизации для каталога."""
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
    """Возвращает имена элементов ответа каталога."""
    assert response.status_code == 200
    return [item["name"] for item in response.json()["items"]]


def test_stores_and_categories_with_product_counts(client, catalog):
    """Проверяет сети и категории с количеством товаров."""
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
    """Проверяет поиск без учёта регистра и экранирование шаблонов."""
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
    """Проверяет преобразование ценовых фильтров в копейки."""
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
    ) == []


def test_filters_accept_multiple_store_ids(client, catalog):
    """Проверяет фильтрацию по нескольким сетям."""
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


def test_global_product_without_city_offer_is_listed_openable_and_trackable(
    client, catalog, monkeypatch
):
    """Товар другого города виден без цены и остаётся доступен для действий."""
    product_id = _create_product_with_city_offer(client, catalog)

    listing = client.get("/api/products", params={"search": "только москва"})
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    item = listing.json()["items"][0]
    assert item["id"] == product_id
    assert item["current_price"] is None
    assert item["previous_price"] is None
    assert item["discount_percent"] is None
    assert item["in_stock"] is None
    assert item["price_status"] == "check_price"
    assert item["price_location_id"] is None
    assert item["price_location_address"] is None

    detail = client.get(f"/api/products/{product_id}")
    assert detail.status_code == 200
    assert detail.json()["current_price"] is None
    assert detail.json()["price_status"] == "check_price"
    assert all(offer["current_price"] is None for offer in detail.json()["offers"])

    tracked = client.post(
        "/api/tracking",
        json={"product_id": product_id, "min_discount_percent": 10},
    )
    assert tracked.status_code == 201

    from app.catalog.adapters import magnit

    locations = _locations_for_city(client, 1)
    calls = []

    async def fetch_product(store_code, external_id, **_):
        """Имитирует получение данных о товаре."""
        calls.append(store_code)
        return {
            "productId": external_id,
            "name": "Только Москва товар",
            "storeCode": store_code,
            "price": 4900,
            "quantity": 3,
            "promotion": {
                "discountPercent": None,
                "oldPrice": None,
                "isPromotion": False,
            },
            "gallery": [],
            "category": {"id": 22, "name": "Сладости"},
        }

    monkeypatch.setattr(magnit, "fetch_product", fetch_product)
    refreshed = client.post(
        f"/api/products/{product_id}/offers/refresh",
        json={
            "scope": "selected",
            "location_ids": [locations[0].id],
        },
    )
    assert refreshed.status_code == 200
    assert calls == [locations[0].external_id]
    assert refreshed.json()["product"]["current_price"] == "49"


def test_global_product_does_not_leak_other_city_price(client, catalog):
    """Проверяет изоляцию цен товаров между городами."""
    product_id = _create_product_with_city_offer(client, catalog)
    selected = client.post("/api/cities/select", json={"city_id": 2})
    assert selected.status_code == 200

    moscow = client.get(f"/api/products/{product_id}")
    assert moscow.status_code == 200
    assert moscow.json()["current_price"] == "42.5"
    assert moscow.json()["price_status"] == "available"
    assert moscow.json()["price_location_address"] == "Москва, Тверская"

    restored = client.post("/api/cities/select", json={"city_id": 1})
    assert restored.status_code == 200
    yekaterinburg = client.get(f"/api/products/{product_id}")
    assert yekaterinburg.status_code == 200
    assert yekaterinburg.json()["current_price"] is None
    assert yekaterinburg.json()["price_status"] == "check_price"
    assert yekaterinburg.json()["price_location_address"] is None


def test_selected_address_without_offer_keeps_product_with_unknown_price(
    client, catalog, monkeypatch
):
    """Проверяет товар без предложения на выбранном адресе."""
    from app.catalog import service

    async def expanded_catalog(*_args):
        """Возвращает подготовленные страницы расширенного каталога."""
        return True

    monkeypatch.setattr(service, "_city_has_expanded_catalog", expanded_catalog)
    product_id = catalog["chocolate"]
    locations = _locations_for_city(client, 1)
    offered_location = locations[0]
    empty_location = locations[1]
    _set_catalog_checked_at(client, empty_location.id, None)
    _save_offers(
        client,
        product_id,
        {
            offered_location.external_id: dict(
                current_price_kopecks=12345,
                in_stock=True,
                last_checked=utc_now(),
            )
        },
    )

    response = client.get(
        "/api/products",
        params={"search": "шоколад", "location_ids": empty_location.id},
    )
    assert response.status_code == 200
    assert response.json()["total"] == 1
    item = response.json()["items"][0]
    assert item["id"] == product_id
    assert item["current_price"] is None
    assert item["price_status"] == "check_price"
    assert item["price_location_id"] is None
    assert item["price_location_address"] is None


def test_price_filters_exclude_products_with_unknown_display_price(client, catalog):
    """Проверяет исключение товаров с неизвестной отображаемой ценой."""
    locations = _locations_for_city(client, 1)
    _save_offers(
        client,
        catalog["unknown"],
        {
            locations[0].external_id: dict(
                current_price_kopecks=1000,
                discount_percent=Decimal("99"),
                in_stock=None,
                last_checked=utc_now(),
            )
        },
    )

    for params in (
        {"min_price": 1},
        {"max_price": 1000},
        {"min_discount_percent": 1},
        {"in_stock": "true"},
        {"in_stock": "false"},
    ):
        response = client.get("/api/products", params=params)
        assert response.status_code == 200
        assert catalog["unknown"] not in {
            item["id"] for item in response.json()["items"]
        }


@pytest.mark.parametrize("sort", ["price_asc", "price_desc"])
def test_price_sorting_keeps_unknowns_last_without_duplicates_across_pages(
    client, catalog, sort
):
    """Проверяет сортировку неизвестных цен и пагинацию без дублей."""
    first = client.get(
        "/api/products", params={"sort": sort, "page": 1, "page_size": 2}
    ).json()
    second = client.get(
        "/api/products", params={"sort": sort, "page": 2, "page_size": 2}
    ).json()
    first_ids = [item["id"] for item in first["items"]]
    second_ids = [item["id"] for item in second["items"]]

    assert len(first_ids) == len(set(first_ids)) == 2
    assert len(second_ids) == len(set(second_ids)) == 2
    assert set(first_ids).isdisjoint(second_ids)
    assert first["total"] == second["total"] == 4
    assert first["items"][0]["current_price"] is not None
    assert first["items"][1]["current_price"] is not None
    assert all(item["current_price"] is None for item in second["items"])


def test_category_counts_include_global_product_without_city_offer(client, catalog):
    """Проверяет подсчёт общих товаров без предложения в городе."""
    product_id = _create_product_with_city_offer(client, catalog)
    listing = client.get(
        "/api/products", params={"category_ids": catalog["sweets"]}
    ).json()
    assert product_id in {item["id"] for item in listing["items"]}
    category = next(
        item
        for item in client.get("/api/categories").json()["items"]
        if item["id"] == catalog["sweets"]
    )
    assert category["product_count"] == 3


def test_sorting_keeps_unknown_values_last_and_paginates(client, catalog):
    """Проверяет сортировку неизвестных значений и пагинацию."""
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
    """Проверяет цену в рублях и ответ 404 для отсутствующего товара."""
    response = client.get(f"/api/products/{catalog['chocolate']}")
    assert response.status_code == 200
    card = response.json()
    assert card["current_price"] == "129.99"
    assert card["previous_price"] == "199.99"
    assert card["discount_percent"] == "35.00"
    assert card["category_id"] == catalog["sweets"]
    assert "description" in card
    assert card["checked_locations"] == len(card["offers"])
    assert card["checked_locations"] >= 1
    assert card["total_locations"] == 10
    assert card["price_location_address"] == "ул. Энгельса, 1"
    assert card["offers"][0]["address"] == "ул. Энгельса, 1"

    unknown = client.get(f"/api/products/{catalog['unknown']}").json()
    assert unknown["current_price"] is None
    assert unknown["discount_percent"] is None
    assert unknown["in_stock"] is None
    assert unknown["price_status"] == "check_price"
    assert unknown["offers"] == []
    assert unknown["checked_locations"] == 0
    assert unknown["total_locations"] == 10

    assert client.get("/api/products/999999").status_code == 404


def test_detail_does_not_use_nonfavorite_offer_for_summary(
    client, catalog
):
    """Проверяет, что сводка не использует предложение вне избранного."""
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
    assert card["current_price"] is None
    assert card["price_status"] == "check_price"
    assert card["price_location_id"] is None
    assert card["price_location_address"] is None
    assert all(offer["location_id"] != location_id for offer in card["offers"])
    assert card["checked_locations"] == 0


def _save_offers(client, product_id, offers):
    """Сохраняет предложения товара по указанным адресам."""
    async def add_offers():
        """Добавляет тестовые предложения в базу."""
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


def _create_product_with_city_offer(client, catalog):
    """Создаёт товар с предложением в тестовом городе."""
    async def create():
        """Создаёт товар и предложение для сценария теста."""
        async with AsyncSessionLocal() as db:
            location = await db.scalar(
                select(StoreLocation).where(
                    StoreLocation.external_id == "test-moscow"
                )
            )
            if location is None:
                location = StoreLocation(
                    store_id=catalog["store"],
                    city_id=2,
                    external_id="test-moscow",
                    address="Москва, Тверская",
                )
                db.add(location)
            product = Product(
                store_id=catalog["store"],
                category_id=catalog["source_sweets"],
                app_category_id=catalog["sweets"],
                external_id=f"global-{uuid4().hex}",
                name="Только Москва товар",
            )
            db.add(product)
            await db.flush()
            db.add(
                ProductOffer(
                    product_id=product.id,
                    location_id=location.id,
                    current_price_kopecks=4250,
                    in_stock=True,
                    last_checked=utc_now(),
                )
            )
            await db.commit()
            return product.id

    return client.portal.call(create)


def test_product_detail_uses_best_fresh_offer_and_keeps_stale_fallback_separate(
    client, catalog
):
    """Проверяет свежую лучшую цену и отдельное хранение устаревшей."""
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
    assert products["total"] == 0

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
    """Проверяет замену предложения отсутствующим товаром по адресу."""
    locations = _locations_for_city(client, 1)
    location = next(item for item in locations if item.external_id == "860497")
    _set_favorite_locations(client, locations, {location.id})
    product_id = catalog["chocolate"]
    _save_offers(
        client,
        product_id,
        {location.external_id: dict(in_stock=False, last_checked=utc_now())},
    )
    card = client.get(f"/api/products/{product_id}").json()

    assert card["checked_locations"] == 1
    assert card["discount_percent"] is None
    assert card["in_stock"] is False
    assert card["price_status"] == "out_of_stock"
    assert card["offers"][0]["in_stock"] is False
    assert (
        _names(client.get("/api/products", params={"min_discount_percent": 30})) == []
    )


def test_stale_snapshot_remains_summary_but_is_not_a_fresh_offer(client, catalog):
    """Проверяет сохранение устаревшего снимка без статуса свежего предложения."""
    product_id = catalog["chocolate"]
    locations = _locations_for_city(client, 1)
    location = next(item for item in locations if item.external_id == "860497")
    _set_favorite_locations(client, locations, {location.id})
    checked_at = (utc_now() - timedelta(days=2)).replace(microsecond=0)
    _save_offers(
        client,
        product_id,
        {
            location.external_id: dict(
                last_checked=checked_at,
            ),
        },
    )
    card = client.get(f"/api/products/{product_id}").json()
    products = client.get("/api/products", params={"search": "шоколад"}).json()
    summary = next(item for item in products["items"] if item["id"] == product_id)

    assert summary["discount_percent"] is None
    assert summary["current_price"] is None
    assert summary["price_status"] == "check_price"
    assert summary["price_location_address"] is None
    assert card["checked_locations"] == 0
    assert card["offers"] == []
    assert card["price_location_address"] is None
    assert card["current_price"] is None
    assert card["price_status"] == "check_price"
    assert card["last_checked"] is None


def test_manual_refresh_skips_fresh_out_of_stock_offer_and_refreshes_stale(
    client, catalog, monkeypatch
):
    """Проверяет пропуск свежего отсутствующего товара и обновление старого."""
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
        """Имитирует получение данных о товаре."""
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
        """Читает обновлённое предложение из базы."""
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
    """Проверяет пропуск отсутствующего товара после полного обхода."""
    locations = _locations_for_city(client, 1)
    missing = _locations_for_product(client, catalog["chocolate"], locations)[-1]
    _set_catalog_checked_at(client, missing.id, utc_now())
    calls = []

    async def fetch_product(*_args, **_kwargs):
        """Имитирует получение данных о товаре."""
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
    """Проверяет повторное обновление при старой отметке обхода."""
    locations = _locations_for_city(client, 1)
    stale = _locations_for_product(client, catalog["chocolate"], locations)[-1]
    _set_catalog_checked_at(client, stale.id, utc_now() - timedelta(days=2))
    calls = []

    async def fetch_product(store_code, product_id, **_kwargs):
        """Имитирует получение данных о товаре."""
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
    """Возвращает активные адреса выбранного города."""
    async def query():
        """Получает адреса товара из тестовой базы."""
        async with AsyncSessionLocal() as db:
            return list(
                await db.scalars(
                    select(StoreLocation)
                    .where(StoreLocation.city_id == city_id)
                    .order_by(StoreLocation.id)
                )
            )

    return client.portal.call(query)


def _set_favorite_locations(client, locations, selected_ids):
    """Устанавливает избранные адреса пользователя."""
    for location in locations:
        response = client.put(
            f"/api/favorite-locations/{location.id}",
            json={"selected": location.id in selected_ids},
        )
        assert response.status_code == 200


def _set_catalog_checked_at(client, location_id, checked_at):
    """Обновляет время проверки каталога для адреса."""
    async def save():
        """Сохраняет предложение товара в базе."""
        async with AsyncSessionLocal() as db:
            location = await db.get(StoreLocation, location_id)
            location.catalog_checked_at = checked_at
            await db.commit()

    client.portal.call(save)


def _locations_for_product(client, product_id, locations):
    """Возвращает адреса сети товара."""
    async def query():
        """Получает адреса товара из тестовой базы."""
        async with AsyncSessionLocal() as db:
            store_id = await db.scalar(
                select(Product.store_id).where(Product.id == product_id)
            )
            return [location for location in locations if location.store_id == store_id]

    return client.portal.call(query)


def test_manual_refresh_failure_preserves_offer_and_advances_cursor(
    client, catalog, monkeypatch
):
    """Проверяет сохранение предложения и продвижение курсора после сбоя."""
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
        """Имитирует ошибку запроса товара."""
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
        """Читает сохранённое предложение после обновления."""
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
