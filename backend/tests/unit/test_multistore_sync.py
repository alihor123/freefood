"""Проверка синхронизации, цен и правил на временной SQLite без внешней сети."""

import asyncio

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.models import User
from app.catalog import queries, sync
from app.catalog.adapters import registry
from app.catalog.adapters.lenta import monetka
from app.catalog.adapters.schemas import ProductData
from app.catalog.category_mapping import UNIVERSAL_CATEGORIES
from app.catalog.models import AppCategory, Product, ProductOffer, Store, StoreLocation
from app.catalog.offer_refresh import refresh_product_offer
from app.catalog.schemas import ProductFilters
from app.cities.models import City, CityCatalogState
from app.database import Base
from app.favorites.models import FavoriteLocation
from app.notifications.models import Notification
from app.tracking.models import TrackingRule


class FakeSource:

    def __init__(self):
        self.catalog_calls = []
        self.price = 6000
        self.fail = False
        self.point_calls = []

    def item(self, store_code):
        return ProductData(
            external_id="42", name="Молоко", external_category_id="3",
            category_name="Молочные продукты, яйцо", in_stock=True,
            current_price_kopecks=self.price + int(store_code) * 100,
            previous_price_kopecks=10000, discount_percent=35, loyalty_card=True,
        )

    async def request(self, store_code, **kwargs):
        self.catalog_calls.append(store_code)
        if self.fail:
            response = httpx.Response(429, headers={"Retry-After": "120"},
                                      request=httpx.Request("GET", "https://example.org"))
            response.raise_for_status()
        yield [self.item(store_code)]

    async def fetch_product(self, store_code, external_id, **kwargs):
        self.point_calls.append((store_code, external_id))
        assert external_id == "42"
        return self.item(store_code)


@pytest.fixture
async def catalog(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path.as_posix()}/catalog.db")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(sync, "AsyncSessionLocal", sessions)
    monkeypatch.setattr(sync, "_write_lock", asyncio.Lock())
    monkeypatch.setattr(sync.settings, "CITY_PILOT_CODES", "")
    monkeypatch.setattr(sync.settings, "EXPANDED_CITY_CODES", "khanty-mansiysk")
    sources = {}
    async with sessions() as db:
        db.add(City(id=1, name="Ханты-Мансийск", region="Югра", code="khanty-mansiysk"))
        db.add_all(AppCategory(code=code, name=name) for code, name in UNIVERSAL_CATEGORIES)
        db.add(User(id=1, city_id=1, external_id=123, first_name="Тест", onboarding_completed=True))
        for store_id, code in enumerate(("lenta", "monetka", "pyaterochka"), 1):
            db.add(Store(id=store_id, code=code, name=code))
            sources[code] = FakeSource()
            monkeypatch.setitem(registry.ADAPTERS, code, sources[code])
            monkeypatch.setitem(registry.SOURCES, code, registry.SourceState())
            if store_id == 3:
                db.add(Product(store_id=3, external_id="42", name="Нет сети в городе"))
                continue
            for n in (1, 2):
                db.add(StoreLocation(id=store_id * 10 + n, city_id=1, store_id=store_id,
                                     external_id=str(n), address=f"Улица {n}"))
        await db.commit()
    try:
        yield sessions, sources
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_failure_does_not_erase_prices_or_stop_another_chain(catalog, monkeypatch):
    sessions, sources = catalog
    monkeypatch.setattr(sync.settings, "EXPANDED_CITY_CODES", "")
    await sync.update_catalog(city_id=1, force=True)
    assert sources["lenta"].catalog_calls == ["1"]
    sources["lenta"].fail = True
    sources["monetka"].price = 5000
    await sync.update_catalog(city_id=1, force=True)
    assert registry.SOURCES["lenta"].retry_after() > 0
    assert registry.SOURCES["monetka"].retry_after() == 0
    async with sessions() as db:
        assert (await db.get(CityCatalogState, (1, 1))).status == "failed"
        assert (await db.get(CityCatalogState, (1, 2))).status == "ready"
        page = await queries.list_products(ProductFilters(), 1, db, {11, 21})
        assert page.total == 2
        filters = await queries.get_catalog_filters(1, db)
        assert filters.locations is None
        assert {store.code for store in filters.stores} == {"lenta", "monetka"}
        assert [(c.code, c.product_count) for c in filters.categories] == [("dairy", 2)]
        assert {p.store_id: p.current_price for p in page.items} == {1: 61, 2: 51}
        assert all(p.loyalty_card for p in page.items)


@pytest.mark.anyio
async def test_expanded_catalog_tracking_and_manual_refresh(catalog):
    sessions, sources = catalog
    await sync.update_expanded_catalog()
    assert sources["lenta"].catalog_calls == ["1", "2"]
    assert sources["monetka"].catalog_calls == ["1", "2"]
    async with sessions() as db:
        filters = await queries.get_catalog_filters(1, db)
        assert {point.id for point in filters.locations} == {11, 12, 21, 22}
        page = await queries.list_products(ProductFilters(location_ids=[12]), 1, db, {11, 21})
        assert {p.store_id: p.current_price for p in page.items} == {1: 62, 2: 61}
        product = await db.scalar(select(Product).where(Product.store_id == 1))
        product_id = product.id
        detail = await queries.get_product(product_id, 1, db, location_ids={11}, selected_location_ids={12})
        assert detail.current_price == 62 and detail.catalog_offer.loyalty_card
        db.add_all(FavoriteLocation(user_id=1, location_id=n) for n in (11, 12, 21))
        db.add(TrackingRule(user_id=1, product_id=product_id, min_discount_percent=25))
        db.add(TrackingRule(user_id=1, category_id=product.app_category_id, min_discount_percent=20))
        await db.commit()

    # Две подписки на один товар и два обхода дают одно уведомление на сеть.
    await sync.update_expanded_tracked_offers()
    await sync.update_expanded_tracked_offers()
    async with sessions() as db:
        messages = list(await db.scalars(select(Notification)))
        assert len(messages) == 2
        assert {m.store_name: len(m.offers) for m in messages} == {"lenta": 2, "monetka": 1}
        offer = await db.scalar(select(ProductOffer).where(ProductOffer.location_id == 11))
        offer.last_checked = None
        await db.commit()
        sources["lenta"].price = 3900
        result = await refresh_product_offer(product_id, 1, 0, 1, db)
        assert result.product.current_price == 40
        assert result.after_location_id == 11
        assert not result.failed_locations


@pytest.mark.anyio
async def test_recent_product_reused_and_partial_scan_preserves_old_offer(catalog, monkeypatch):
    sessions, sources = catalog
    await sync.update_expanded_catalog()
    async with sessions() as db:
        product_id = await db.scalar(select(Product.id).where(Product.store_id == 1))
        db.add(FavoriteLocation(user_id=1, location_id=11))
        db.add(TrackingRule(user_id=1, product_id=product_id, min_discount_percent=25))
        await db.commit()
    await sync.update_expanded_tracked_offers()
    assert sources["lenta"].point_calls == []

    async def interrupted(store_code, **kwargs):
        item = sources["lenta"].item(store_code)
        yield [item.model_copy(update={"external_id": "another"})]
        raise ValueError("Неполная вторая страница")

    monkeypatch.setattr(sources["lenta"], "request", interrupted)
    await sync.update_expanded_catalog()
    async with sessions() as db:
        assert (await db.get(CityCatalogState, (1, 1))).status == "partial"
        detail = await queries.get_product(product_id, 1, db, location_ids={11})
        assert detail.current_price == 61
        assert await db.scalar(select(Product.id).where(Product.external_id == "another"))
        assert await db.scalar(select(Notification.product_id)) == product_id


@pytest.mark.anyio
async def test_favorites_stay_separate_across_chains(catalog):
    from app.favorites.locations import replace_favorites

    sessions, _ = catalog
    async with sessions() as db:
        user = await db.get(User, 1)
        await replace_favorites(db, user, 1, [11, 12, 21])
        await db.commit()
        assert set(await db.scalars(select(FavoriteLocation.location_id))) == {11, 12, 21}
        await replace_favorites(db, user, 1, [11, 22])
        await db.commit()
        assert set(await db.scalars(select(FavoriteLocation.location_id))) == {11, 22}


@pytest.mark.anyio
async def test_two_manual_checks_share_one_network_request(catalog):
    sessions, sources = catalog
    await sync.update_expanded_catalog()
    async with sessions() as db:
        product_id = await db.scalar(select(Product.id).where(Product.store_id == 1))
        offer = await db.scalar(select(ProductOffer).where(ProductOffer.location_id == 11))
        offer.last_checked = None
        db.add(FavoriteLocation(user_id=1, location_id=11))
        await db.commit()

    async def open_product():
        async with sessions() as db:
            return await refresh_product_offer(product_id, 1, 0, 1, db)

    results = await asyncio.gather(open_product(), open_product())
    assert all(result.product.current_price == 61 for result in results)
    assert sources["lenta"].point_calls == [("1", "42")]


@pytest.mark.anyio
async def test_monetka_missing_catalog_does_not_clear_saved_offer(catalog, monkeypatch):
    sessions, sources = catalog
    await sync.update_expanded_catalog()

    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(404, json={"code": "NOT_FOUND", "message": "Товар не найден"})

    async def fetch(store_code, external_id, **kwargs):
        return await monetka.fetch_product(
            store_code, external_id, transport=httpx.MockTransport(handler), **kwargs
        )

    monkeypatch.setattr(sources["monetka"], "fetch_product", fetch)
    async with sessions() as db:
        query = select(ProductOffer).where(ProductOffer.location_id == 21)
        offer = await db.scalar(query)
        product_id = offer.product_id
        offer.last_checked = None
        db.add(FavoriteLocation(user_id=1, location_id=21))
        await db.commit()

        result = await refresh_product_offer(product_id, 1, 0, 1, db)
        assert [r.url.params["retailBrand"] for r in requests] == ["mntk"]
        assert result.failed_locations == 1
        await db.refresh(offer)
        assert offer.in_stock is True
        assert offer.current_price_kopecks == 6100
        assert offer.last_checked is None


@pytest.mark.anyio
async def test_directory_only_locations_are_visible_but_not_polled(catalog):
    from app.catalog.import_stores import import_points
    from app.favorites.locations import list_stores, location_page

    sessions, sources = catalog
    async with sessions() as db:
        city = await db.get(City, 1)
        point = dict(external_id="rting:123", address="Тестовая, 1", store_type="directory",
                     city_code=city.code, is_grocery=True)
        for activate in (False, True):
            await import_points(db, store_code="lenta", city_code=city.code, points=[point],
                                apply=True, activate_reviewed=activate)
        await db.commit()
        filters = await queries.get_catalog_filters(1, db)
        assert [p.address for p in filters.locations if not p.is_active] == ["Тестовая, 1"]
        page = await location_page(1, 1, db, search="Тестовая", page=1, page_size=20)
        assert page["items"][0]["is_active"] is False
        assert page["selection_limit"] == 2
        directory = await list_stores(1, db)
        chain = next(item for item in directory["items"] if item["id"] == 1)
        assert chain["total_locations"] == 3
        assert chain["active_locations"] == chain["selection_limit"] == 2

    await sync.update_expanded_catalog()
    assert sources["lenta"].catalog_calls == ["1", "2"]
