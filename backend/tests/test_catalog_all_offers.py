from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.catalog.models import Product, ProductOffer, Store, StoreLocation
from app.config import settings
from app.database import AsyncSessionLocal, utc_now


@pytest.fixture(autouse=True)
def authenticate_requests(client, login):
    """Добавляет авторизацию к запросам теста и удаляет её после теста."""
    client.headers.update(login())
    yield
    client.headers.pop("Authorization", None)


async def _locations_for_city(city_id: int) -> list[StoreLocation]:
    """Возвращает активные адреса выбранного города."""
    async with AsyncSessionLocal() as db:
        return list(
            await db.scalars(
                select(StoreLocation)
                .where(StoreLocation.city_id == city_id, StoreLocation.is_active)
                .order_by(StoreLocation.id)
            )
        )


async def _locations_for_product(product_id: int) -> list[StoreLocation]:
    """Возвращает активные адреса сети товара в городе."""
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
    """Читает адрес, закреплённый за товаром в каталоге."""
    from app.catalog.models import Product

    async with AsyncSessionLocal() as db:
        return await db.scalar(
            select(Product.catalog_location_id).where(Product.id == product_id)
        )


def _save_offers(client, product_id: int, offers: dict[int, dict]) -> None:
    """Создаёт или обновляет предложения товара по адресам."""
    async def save():
        """Сохраняет предложения товара в базе."""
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


def _set_favorites(client, locations: list[StoreLocation], selected_ids: set[int]) -> None:
    """Выбирает избранные адреса пользователя."""
    for location in locations:
        response = client.put(
            f"/api/favorite-locations/{location.id}",
            json={"selected": location.id in selected_ids},
        )
        assert response.status_code == 200


def _create_other_network_location(client) -> tuple[int, int]:
    """Создаёт адрес отдельной торговой сети."""
    async def create():
        """Создаёт тестовую сеть и её адрес."""
        async with AsyncSessionLocal() as db:
            store = Store(code=f"test{uuid4().hex[:12]}", name="Тестовая сеть")
            db.add(store)
            await db.flush()
            location = StoreLocation(
                store_id=store.id,
                city_id=1,
                external_id="test-location",
                address="Тестовый адрес",
            )
            db.add(location)
            await db.commit()
            return store.id, location.id

    return client.portal.call(create)


def _delete_other_network_location(client, store_id: int, location_id: int) -> None:
    """Удаляет созданные тестом адрес и сеть."""
    async def delete_rows():
        """Удаляет тестовую локацию и связанную сеть."""
        async with AsyncSessionLocal() as db:
            location = await db.get(StoreLocation, location_id)
            if location is not None:
                await db.delete(location)
            store = await db.get(Store, store_id)
            if store is not None:
                await db.delete(store)
            await db.commit()

    client.portal.call(delete_rows)


def test_stale_favorite_offer_has_no_display_price(client, catalog):
    """Проверяет, что устаревшее предложение не показывается как цена."""
    locations = client.portal.call(_locations_for_city, 1)
    location = locations[1]
    _set_favorites(client, locations, {location.id})
    old_checked = utc_now() - timedelta(days=3)
    _save_offers(
        client,
        catalog["chocolate"],
        {
            location.id: {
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
    detail = client.get(f"/api/products/{catalog['chocolate']}").json()

    assert item["current_price"] is None
    assert item["price_status"] == "check_price"
    assert item["price_location_id"] is None
    assert item["price_location_address"] is None
    assert detail["current_price"] is None
    assert detail["price_status"] == "check_price"


def test_catalog_and_detail_choose_lowest_fresh_favorite_offer(client, catalog):
    """Проверяет выбор самой низкой свежей цены среди избранных адресов."""
    locations = client.portal.call(_locations_for_city, 1)
    favorites = {locations[1].id, locations[2].id}
    _set_favorites(client, locations, favorites)
    now = utc_now()
    _save_offers(
        client,
        catalog["chocolate"],
        {
            locations[1].id: dict(
                current_price_kopecks=9000,
                discount_percent=Decimal("10"),
                in_stock=True,
                last_checked=now,
            ),
            locations[2].id: dict(
                current_price_kopecks=5000,
                discount_percent=Decimal("50"),
                in_stock=True,
                last_checked=now,
            ),
            locations[3].id: dict(
                current_price_kopecks=1000,
                discount_percent=Decimal("90"),
                in_stock=True,
                last_checked=now,
            ),
        },
    )

    summary = next(
        row
        for row in client.get("/api/products", params={"search": "шоколад"}).json()["items"]
        if row["id"] == catalog["chocolate"]
    )
    detail = client.get(f"/api/products/{catalog['chocolate']}").json()

    for result in (summary, detail):
        assert result["price_status"] == "available"
        assert result["current_price"] == "50"
        assert result["price_location_id"] == locations[2].id
        assert result["price_location_address"] == locations[2].address


def test_valid_explicit_addresses_override_favorites_for_catalog_and_detail(
    client, catalog, monkeypatch
):
    """Проверяет приоритет явно выбранного адреса в расширенном городе."""
    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "khanty-mansiysk")
    locations = client.portal.call(_locations_for_city, 1)
    favorite = locations[1]
    explicit = locations[2]
    _set_favorites(client, locations, {favorite.id})
    now = utc_now()
    _save_offers(
        client,
        catalog["chocolate"],
        {
            favorite.id: dict(
                current_price_kopecks=5000,
                in_stock=True,
                last_checked=now,
            ),
            explicit.id: dict(
                current_price_kopecks=9000,
                in_stock=True,
                last_checked=now,
            ),
        },
    )

    listing = client.get(
        "/api/products",
        params=[("search", "шоколад"), ("location_ids", explicit.id)],
    ).json()
    summary = next(row for row in listing["items"] if row["id"] == catalog["chocolate"])
    detail = client.get(
        f"/api/products/{catalog['chocolate']}", params={"location_ids": explicit.id}
    ).json()

    for result in (summary, detail):
        assert result["current_price"] == "90"
        assert result["price_location_id"] == explicit.id
        assert result["price_status"] == "available"


def test_explicit_addresses_are_ignored_when_city_is_not_expanded(
    client, catalog, monkeypatch
):
    """Проверяет игнорирование адресного фильтра вне расширенного города."""
    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "")
    locations = client.portal.call(_locations_for_city, 1)
    favorite = locations[1]
    requested = locations[2]
    _set_favorites(client, locations, {favorite.id})
    now = utc_now()
    _save_offers(
        client,
        catalog["chocolate"],
        {
            favorite.id: dict(
                current_price_kopecks=5000,
                in_stock=True,
                last_checked=now,
            ),
            requested.id: dict(
                current_price_kopecks=9000,
                in_stock=True,
                last_checked=now,
            ),
        },
    )

    listing = client.get(
        "/api/products",
        params=[("search", "шоколад"), ("location_ids", requested.id)],
    ).json()
    summary = next(row for row in listing["items"] if row["id"] == catalog["chocolate"])
    detail = client.get(
        f"/api/products/{catalog['chocolate']}", params={"location_ids": requested.id}
    ).json()

    for result in (summary, detail):
        assert result["price_status"] == "available"
        assert result["current_price"] == "50"
        assert result["price_location_id"] == favorite.id


def test_selected_address_for_another_network_falls_back_to_favorites(
    client, catalog, monkeypatch
):
    """Проверяет возврат к избранным адресам при выборе чужой сети."""
    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "khanty-mansiysk")
    locations = client.portal.call(_locations_for_city, 1)
    favorite = locations[1]
    _set_favorites(client, locations, {favorite.id})
    now = utc_now()
    _save_offers(
        client,
        catalog["chocolate"],
        {
            favorite.id: dict(
                current_price_kopecks=5000,
                in_stock=True,
                last_checked=now,
            )
        },
    )
    store_id, other_location_id = _create_other_network_location(client)
    try:
        listing = client.get(
            "/api/products",
            params=[("search", "шоколад"), ("location_ids", other_location_id)],
        ).json()
        summary = next(
            row for row in listing["items"] if row["id"] == catalog["chocolate"]
        )
        # Фронт передаёт карточке только выбранные адреса этой сети.
        detail = client.get(f"/api/products/{catalog['chocolate']}").json()

        for result in (summary, detail):
            assert result["price_status"] == "available"
            assert result["current_price"] == "50"
            assert result["price_location_id"] == favorite.id
    finally:
        _delete_other_network_location(client, store_id, other_location_id)


def test_no_favorites_means_choose_stores(client, catalog):
    """Проверяет статус выбора магазинов при пустом списке избранного."""
    locations = client.portal.call(_locations_for_city, 1)
    _set_favorites(client, locations, set())

    summary = next(
        row
        for row in client.get("/api/products", params={"search": "шоколад"}).json()["items"]
        if row["id"] == catalog["chocolate"]
    )
    detail = client.get(f"/api/products/{catalog['chocolate']}").json()

    for result in (summary, detail):
        assert result["price_status"] == "choose_stores"
        assert result["current_price"] is None
        assert result["in_stock"] is None
        assert result["price_location_id"] is None


def test_price_status_requires_every_favorite_location_to_be_known_absent(
    client, catalog
):
    """Проверяет, что отсутствие цены подтверждается для каждого избранного адреса."""
    locations = client.portal.call(_locations_for_city, 1)
    targets = locations[:2]
    _set_favorites(client, locations, {item.id for item in targets})
    now = utc_now()
    _save_offers(
        client,
        catalog["chocolate"],
        {
            targets[0].id: dict(
                current_price_kopecks=0,
                in_stock=False,
                last_checked=now,
            )
        },
    )

    unknown_summary = next(
        row
        for row in client.get("/api/products", params={"search": "шоколад"}).json()["items"]
        if row["id"] == catalog["chocolate"]
    )
    assert unknown_summary["price_status"] == "check_price"
    assert unknown_summary["current_price"] is None
    assert unknown_summary["in_stock"] is None

    async def mark_other_target_checked():
        """Отмечает второй избранный адрес проверенным без предложения."""
        async with AsyncSessionLocal() as db:
            location = await db.get(StoreLocation, targets[1].id)
            location.catalog_checked_at = now
            await db.commit()

    client.portal.call(mark_other_target_checked)
    out_of_stock_summary = next(
        row
        for row in client.get("/api/products", params={"search": "шоколад"}).json()["items"]
        if row["id"] == catalog["chocolate"]
    )
    out_of_stock_detail = client.get(f"/api/products/{catalog['chocolate']}").json()

    for result in (out_of_stock_summary, out_of_stock_detail):
        assert result["price_status"] == "out_of_stock"
        assert result["current_price"] is None
        assert result["in_stock"] is False


def test_catalog_chooses_cheapest_in_stock_offer_before_filters(client, catalog):
    """Проверяет выбор минимальной цены до применения фильтров каталога."""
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
    """Проверяет, что нулевая и неизвестная цены не попадают в сводку товара."""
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
    assert detail["price_status"] == "check_price"
    assert detail["previous_price"] is None
    assert detail["discount_percent"] is None
    assert detail["price_location_id"] is None
    assert summary["current_price"] is None
    assert summary["discount_percent"] is None
    assert summary["price_status"] == "check_price"


def test_selected_out_of_stock_zero_price_has_no_summary(client, catalog, monkeypatch):
    """Проверяет отсутствие сводной цены для выбранного адреса без товара."""
    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "khanty-mansiysk")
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
    """Проверяет список адресов и фильтрацию по выбранному адресу."""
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
    assert all(
        item["current_price"] is None
        for item in items
        if item["id"] != catalog["chocolate"]
    )


def test_catalog_routes_reject_city_outside_pilot(client, monkeypatch):
    """Проверяет запрет каталога для города вне пилотного списка."""
    monkeypatch.setattr(settings, "CITY_PILOT_CODES", "not-enabled")
    response = client.get("/api/products")
    assert response.status_code == 403
    assert response.json()["detail"] == "Город недоступен"


def test_catalog_filters_include_locations_only_for_expanded_city(
    client, catalog, monkeypatch
):
    """Проверяет доступность адресных фильтров только в расширенном городе."""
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
