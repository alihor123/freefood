import asyncio

from sqlalchemy import select

from app.catalog.models import ProductOffer, StoreLocation
from app.cities import router as city_router
from app.cities.models import CityCatalogState
from app.config import settings
from app.database import AsyncSessionLocal, utc_now
from app.notifications.models import Notification


async def _moscow_location(store_id):
    """Создаёт точку другого города и возвращает её ID."""
    async with AsyncSessionLocal() as db:
        existing = await db.scalar(
            select(StoreLocation).where(StoreLocation.external_id == "test-moscow")
        )
        if existing is not None:
            return existing.id
        location = StoreLocation(
            store_id=store_id,
            city_id=2,
            external_id="test-moscow",
            address="Москва, Тверская",
        )
        db.add(location)
        await db.commit()
        return location.id


def test_changing_city_keeps_tracking_and_isolates_catalog(client, catalog, login):
    """Проверяет сохранение правил и каталог нового города после смены города."""
    headers = login()
    moscow_location = client.portal.call(_moscow_location, catalog["store"])
    response = client.post(
        "/api/tracking",
        headers=headers,
        json={"product_id": catalog["chocolate"], "min_discount_percent": 30},
    )
    assert response.status_code == 201
    rule_id = response.json()["id"]

    async def create_offer():
        """Добавляет предложение для магазина в Москве."""
        async with AsyncSessionLocal() as db:
            db.add(
                ProductOffer(
                    product_id=catalog["chocolate"],
                    location_id=moscow_location,
                    current_price_kopecks=9500,
                    in_stock=True,
                    last_checked=utc_now(),
                )
            )
            await db.commit()

    client.portal.call(create_offer)
    url = f"/api/products/{catalog['chocolate']}"
    assert client.get(url, headers=headers).json()["current_price"] == "129.99"
    assert (
        client.post(
            "/api/cities/select", headers=headers, json={"city_id": 2}
        ).status_code
        == 200
    )
    assert client.get("/api/auth/me", headers=headers).json()["city"]["id"] == 2
    assert client.get(url, headers=headers).json()["current_price"] == "95"
    page = client.get("/api/products", headers=headers).json()
    assert page["total"] == 4
    by_id = {product["id"]: product for product in page["items"]}
    assert set(by_id) == {
        catalog["chocolate"],
        catalog["candy"],
        catalog["milk"],
        catalog["unknown"],
    }
    assert by_id[catalog["chocolate"]]["current_price"] == "95"
    assert all(
        by_id[product_id]["current_price"] is None
        for product_id in (catalog["candy"], catalog["milk"], catalog["unknown"])
    )
    assert (
        client.get("/api/tracking", headers=headers).json()["items"][0]["id"] == rule_id
    )

    async def old_city_notification():
        """Находит уведомление, созданное для правила прежнего города."""
        async with AsyncSessionLocal() as db:
            return await db.scalar(
                select(Notification.id).where(Notification.rule_id == rule_id)
            )

    assert client.portal.call(old_city_notification) is None


def test_first_catalog_load_is_shared_and_new_users_default_to_moscow(
    client, catalog, login, monkeypatch
):
    """Проверяет совместное использование первой загрузки каталога и выбор Москвы для новых пользователей."""
    headers = login()
    other_headers = login(987654321)
    client.portal.call(_moscow_location, catalog["store"])
    monkeypatch.setattr(settings, "CATALOG_UPDATE_ENABLED", True)
    gate = client.portal.call(asyncio.Event)
    calls = []

    async def load_catalog(*, city_id):
        """Записывает город и приостанавливает имитацию загрузки каталога."""
        calls.append(city_id)
        await gate.wait()
        async with AsyncSessionLocal() as db:
            db.add(
                CityCatalogState(
                    city_id=city_id,
                    store_id=catalog["store"],
                    status="ready",
                    last_success_at=utc_now(),
                )
            )
            await db.commit()

    monkeypatch.setattr(city_router, "update_catalog", load_catalog)
    for auth in (headers, other_headers):
        result = client.post("/api/cities/select", headers=auth, json={"city_id": 2})
        assert result.json()["status"] == "loading"

    async def finish_job():
        """Освобождает загрузку каталога и дожидается фоновых задач."""
        jobs = list(client.app.state.city_catalog_jobs.values())
        gate.set()
        await asyncio.gather(*jobs)

    client.portal.call(finish_job)
    assert calls == [2]
    assert (
        client.get("/api/cities/current/status", headers=headers).json()["status"]
        == "ready"
    )
    assert (
        client.get("/api/auth/me", headers=login(777777777)).json()["city"]["id"] == 1
    )


def test_city_status_and_selection_report_expanded_catalog(client, login, monkeypatch):
    """Проверяет статус города и полный охват расширенного каталога."""
    headers = login()
    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "khanty-mansiysk")

    current = client.get("/api/cities/current/status", headers=headers)
    assert current.status_code == 200
    assert current.json()["catalog_scan_all_locations"] is True

    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "")
    selected = client.post(
        "/api/cities/select", headers=headers, json={"city_id": 2}
    )
    assert selected.status_code == 200
    assert selected.json()["catalog_scan_all_locations"] is False


def test_favorites_are_preserved_per_city_even_when_empty(client, catalog, init_data_factory):
    """Пустой выбор не заполняется заново при возвращении в город."""
    init_data = init_data_factory(telegram_id=77112233)
    response = client.post("/api/auth/register", json={
        "init_data": init_data, "city_id": 1, "selected_location_ids": [], "skip": False
    })
    assert response.status_code == 200
    moscow_location = client.portal.call(_moscow_location, catalog["store"])
    assert client.post("/api/cities/select", json={"city_id": 2}).status_code == 200
    result = client.get("/api/favorite-locations", params={"store_id": catalog["store"]}).json()
    assert result["selected_count"] == 1
    assert result["items"][0]["id"] == moscow_location
    assert client.post("/api/cities/select", json={"city_id": 1}).status_code == 200
    result = client.get("/api/favorite-locations", params={"store_id": catalog["store"]}).json()
    assert result["selected_count"] == 0
    assert client.post("/api/cities/select", json={"city_id": 2}).status_code == 200
    result = client.get("/api/favorite-locations", params={"store_id": catalog["store"]}).json()
    assert result["selected_count"] == 1
