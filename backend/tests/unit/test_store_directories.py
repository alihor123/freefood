"""Пакетный импорт адресов и включение точек после проверки цены."""

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.catalog import import_store_directories as bulk
from app.catalog.adapters.schemas import ProductData
from app.catalog.category_mapping import UNIVERSAL_CATEGORIES
from app.catalog.models import AppCategory, ProductOffer, Store, StoreLocation
from app.catalog.store_directories import ShopsPage, fetch_perekrestok_directory, lenta_directory_rows, shop_address
from app.cities.models import City
from app.database import Base


@pytest.fixture
async def directory_db(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(bulk, "AsyncSessionLocal", sessions)
    async with sessions() as db:
        db.add_all([
            City(id=1, name="Ханты-Мансийск", region="Югра", code="khanty-mansiysk"),
            City(id=2, name="Ярославль", region="Ярославская область"),
            City(id=3, name="Киров", region="Кировская область"),
            City(id=4, name="Киров", region="Калужская область"),
            Store(id=1, code="lenta", name="Лента", is_active=False),
        ])
        db.add_all(AppCategory(code=code, name=name) for code, name in UNIVERSAL_CATEGORIES)
        await db.commit()
    try:
        yield sessions
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_addresses_can_be_imported_without_codes_for_each_city(directory_db):
    points = lenta_directory_rows({"stores": [
        {"id": "0100", "address": "ул. Объездная 9", "cityName": "Ханты-Мансийск",
         "type": "hypermarket", "isPickupAvailable": True},
        {"id": "0127", "address": "пр-т Фрунзе 56Д", "cityName": "Ярославль",
         "type": "hypermarket", "isPickupAvailable": False},
        {"id": "0128", "address": "ул. Тихая 1", "cityName": "Киров", "type": "supermarket"},
        {"id": "0129", "address": "ул. Тихая 2", "cityName": "Ярославль",
         "type": "supermarket", "publishing-status": "closed"},
    ]})
    preview = await bulk.sync_directory("lenta", points, apply=False)
    assert (preview["matched"], preview["cities"], preview["added"]) == (2, 2, 2)
    assert [row["city"] for row in preview["unmatched"]] == ["Киров"]
    async with directory_db() as db:
        assert not list(await db.scalars(select(StoreLocation)))
    await bulk.sync_directory("lenta", points, apply=True)
    again = await bulk.sync_directory("lenta", points, apply=True)
    assert again["added"] == 0
    moved = {**points[0], "address": "Другой адрес, 10"}
    assert (await bulk.sync_directory("lenta", [moved], apply=True))["conflicts"]

    async with directory_db() as db:
        rows = list(await db.scalars(select(StoreLocation).order_by(StoreLocation.id)))
        assert [(row.external_id, row.city_id, row.is_active) for row in rows] == [
            ("100", 1, False), ("127", 2, False),
        ]
        assert rows[0].address == "ул. Объездная 9"
        assert rows[1].store_type == "directory"


@pytest.mark.anyio
async def test_probe_stops_on_block_and_preserves_a_confirmed_price(directory_db, monkeypatch):
    points = [
        {"external_id": "100", "city": "Ханты-Мансийск", "address": "ул. Объездная, 9"},
        {"external_id": "127", "city": "Ярославль", "address": "пр-т Фрунзе, 56Д"},
        {"external_id": "128", "city": "Ярославль", "address": "ул. Тихая, 1"},
        {"external_id": "129", "city": "Ханты-Мансийск", "address": "ул. Мира, 50",
         "store_type": "directory"},
    ]
    await bulk.sync_directory("lenta", points, apply=True)
    calls = []

    async def confirm(code, external_id):
        assert code == "lenta"
        calls.append(external_id)
        if external_id == "127":
            httpx.Response(403, request=httpx.Request("GET", "https://example.org")).raise_for_status()
        return ProductData(external_id="42", name="Молоко", in_stock=True, current_price_kopecks=10099)

    monkeypatch.setattr(bulk, "confirmed_product", confirm)
    report = await bulk.probe_pending("lenta", 10, delay=0)
    assert calls == ["100", "127"]
    assert report == {"checked": 2, "activated": 1, "errors": [{"external_id": "127", "error": "HTTP 403"}]}
    async with directory_db() as db:
        active = list(await db.scalars(select(StoreLocation).where(StoreLocation.is_active)))
        assert [row.external_id for row in active] == ["100"]
        assert active[0].catalog_checked_at is None
        assert (await db.get(Store, 1)).is_active
        offer = await db.scalar(select(ProductOffer))
        assert offer.location_id == active[0].id and offer.current_price_kopecks == 10099


@pytest.mark.anyio
async def test_perekrestok_recovers_saved_addresses_after_a_block():
    pages = {
        "/shops": '<a href="/shops/hanty-mansijsk">Ханты-Мансийск</a>'
                  '<a href="/shops/yaroslavl">Ярославль</a>',
        "/shops/hanty-mansijsk": '<a href="/shops/shop/321">ТЦ Nebo</a>',
        "/shops/shop/321": "<h1>ХМАО, Ханты-Мансийск, ул. Мира, 45</h1>",
    }
    paths = []

    def handler(request):
        paths.append(request.url.path)
        html = pages.get(request.url.path)
        return httpx.Response(200, text=html) if html else httpx.Response(403)

    transport = httpx.MockTransport(handler)
    points, errors = await fetch_perekrestok_directory([], delay=0, transport=transport)
    assert points == [{"external_id": "321", "city": "Ханты-Мансийск",
                       "address": "ХМАО, Ханты-Мансийск, ул. Мира, 45", "store_type": "1"}]
    assert errors == ["/shops/yaroslavl: HTTP 403"]
    pages["/shops/yaroslavl"] = '<a href="https://www.perekrestok.ru/shops/shop/450">Адрес</a>'
    pages["/shops/shop/450"] = "<h1>Ярославль, ул. Калинина, 31</h1>"
    paths.clear()
    points, errors = await fetch_perekrestok_directory(points, delay=0, transport=transport)
    assert [point["external_id"] for point in points] == ["321", "450"]
    assert "/shops/shop/321" not in paths
    assert errors == []


def test_coordinates_prevent_using_a_city_with_the_same_name_far_away():
    near = City(id=10, name="Троицк", region="Москва")
    far = City(id=11, name="Троицк", region="Челябинская область")
    point = {"city": "Троицк", "latitude": 55.48, "longitude": 37.30}
    coordinates = {near.id: [(55.48, 37.30)], far.id: [(54.08, 61.56)]}
    assert bulk.match_city(point, {"троицк": [far]}, coordinates) is None
    assert bulk.match_city(point, {"троицк": [near, far]}, coordinates) is near


def test_store_page_title_must_look_like_an_address():
    assert shop_address(ShopsPage('<h1>Ошибка 404</h1>'), 'Ярославль') is None
    page = ShopsPage('<h1>ТЦ № 12</h1><meta itemprop="streetAddress" content="Новая ул., 11">')
    assert shop_address(page, 'Ярославль') == 'Новая ул., 11'
