from decimal import Decimal
from functools import partial

import pytest
from sqlalchemy import select

from app.catalog import sync
from app.catalog.models import Category, Product, ProductOffer, StoreLocation
from app.cities.models import CityCatalogState
from app.database import AsyncSessionLocal
from app.notifications.models import Notification

SWEETS = {"id": 22, "name": "Шоколад и конфеты"}
DAIRY = {"id": 33, "name": "Молоко, масло, яйца"}


def _raw(product_id: str, discount: int | None, category=SWEETS, **fields) -> dict:
    """Формирует исходную карточку для имитации ответа сети."""
    return {
        "productId": product_id,
        "name": f"Товар {product_id}",
        "storeCode": "860497",
        "price": 10000,
        "quantity": 3,
        "promotion": {
            "discountPercent": discount,
            "oldPrice": 15000 if discount else None,
            "isPromotion": bool(discount),
        },
        "gallery": [],
        "category": category,
        **fields,
    }


@pytest.fixture(autouse=True)
def catalog_city(monkeypatch):
    """Подготавливает город для тестов синхронизации."""
    async def selected_cities():
        """Подменяет список городов для обхода."""
        return {1}

    monkeypatch.setattr(sync, "_catalog_cities", selected_cities)


@pytest.fixture
def run_sync(client, monkeypatch):
    """Запускает обход на заданных страницах, fail обрывает его после них."""

    active_locations = sync._active_locations

    async def first_location():
        """Возвращает первый активный адрес города."""
        return (await active_locations())[:1]

    monkeypatch.setattr(sync, "_active_locations", first_location)

    def _run(*pages: list[dict], fail: bool = False, tracked: bool = False) -> None:
        """Запускает синхронизацию каталога в тесте."""
        async def fake_request(**_):
            """Имитирует запрос каталога внешнего сервиса."""
            for page in pages:
                yield [dict(raw) for raw in page]
            if fail:
                raise RuntimeError("Магнит не ответил")

        monkeypatch.setattr(sync.magnit, "request", fake_request)

        async def fake_product(_store_code, external_id, **_):
            """Имитирует запрос отдельного товара."""
            return next(
                raw for page in pages for raw in page if raw["productId"] == external_id
            )

        monkeypatch.setattr(sync.magnit, "fetch_product", fake_product)
        client.portal.call(
            sync.update_tracked_offers if tracked else sync.update_catalog
        )

    return _run


def _query(client, statement):
    """Выполняет запрос к тестовой базе приложения."""
    async def run():
        """Запускает синхронизацию с заданными карточками."""
        async with AsyncSessionLocal() as db:
            return (await db.scalars(statement)).all()

    return client.portal.call(run)


def _product(client, external_id: str) -> Product:
    """Находит товар по внешнему идентификатору."""
    return _query(client, select(Product).where(Product.external_id == external_id))[0]


def _offer(client, external_id: str) -> ProductOffer:
    """Находит предложение товара по внешнему идентификатору."""
    return _query(
        client,
        select(ProductOffer).where(
            ProductOffer.product_id == _product(client, external_id).id
        ),
    )[0]


def _notifications(client) -> list[tuple[int, str, Decimal]]:
    """Возвращает созданные уведомления."""
    return [
        (item.user_id, item.product_name, item.discount_percent)
        for item in _query(client, select(Notification).order_by(Notification.id))
    ]


def _user_id(client, headers) -> int:
    """Читает идентификатор пользователя из авторизации."""
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _track(client, headers, **target) -> dict:
    """Создаёт правило отслеживания товара или категории."""
    response = client.post("/api/tracking", json=target, headers=headers)
    assert response.status_code == 201
    return response.json()


def test_first_import_creates_categories_and_products(client, run_sync):
    """Проверяет создание категорий и товаров при первом импорте."""
    run_sync([_raw("1", 35), _raw("2", None, DAIRY, quantity=0)])

    categories = _query(client, select(Category).order_by(Category.external_id))
    assert [(c.external_id, c.name) for c in categories] == [
        ("22", "Шоколад и конфеты"),
        ("33", "Молоко, масло, яйца"),
    ]
    chocolate = _product(client, "1")
    assert chocolate.search_name == "товар 1"
    assert _offer(client, "1").discount_percent == Decimal("35.00")
    assert _offer(client, "1").previous_price_kopecks == 15000
    assert _offer(client, "1").last_checked is not None
    assert _offer(client, "2").in_stock is False
    assert _notifications(client) == []


def test_discount_changes_follow_agreed_table(client, run_sync, login):
    """Проверяет обработку изменений скидки по заданным условиям."""
    run_sync([_raw("1", 35)])
    headers = login()
    user_id = _user_id(client, headers)
    product_id = _product(client, "1").id
    _track(client, headers, product_id=product_id, min_discount_percent=30)
    run_sync([_raw("1", 35)], tracked=True)
    assert _notifications(client) == [(user_id, "Товар 1", Decimal("35.00"))]

    for discount in (50, 30, 30, 0, 50, 15):
        run_sync([_raw("1", discount)], tracked=True)

    assert [item[2] for item in _notifications(client)] == [
        Decimal("35.00"),
        Decimal("50.00"),  # 35 → 50
        Decimal("30.00"),  # 50 → 30, повтор 30 → 30 молчит
        # 30 → 0 только обновляет товар
        Decimal("50.00"),  # 0 → 50, повторная акция
        # 50 → 15 ниже порога
    ]


def test_product_and_category_rules_give_one_message_per_user(client, run_sync, login):
    """Проверяет объединение уведомлений по правилам товара и категории."""
    run_sync([_raw("1", 10), _raw("2", 0)])
    first = login()
    second = login(987654321)
    sweets_id = _product(client, "1").app_category_id
    product_id = _product(client, "1").id
    _track(client, first, product_id=product_id, min_discount_percent=20)
    _track(client, first, category_id=sweets_id, min_discount_percent=5)
    _track(client, second, category_id=sweets_id, min_discount_percent=40)
    assert _notifications(client) == []

    run_sync([_raw("1", 25), _raw("2", 0)], tracked=True)

    notifications = _query(client, select(Notification))
    assert len(notifications) == 1
    assert notifications[0].user_id == _user_id(client, first)
    assert notifications[0].rule_id is not None
    assert notifications[0].store_name == "Магнит"
    assert notifications[0].status == "pending"
    assert notifications[0].next_attempt_at is not None


def test_new_product_in_tracked_category_notifies(client, run_sync, login):
    """Проверяет уведомление о новом товаре отслеживаемой категории."""
    run_sync([_raw("1", 0)])
    headers = login()
    _track(
        client,
        headers,
        category_id=_product(client, "1").app_category_id,
        min_discount_percent=10,
    )

    run_sync([_raw("1", 0), _raw("2", 20), _raw("3", 5)], tracked=True)

    assert [item[1] for item in _notifications(client)] == ["Товар 2"]


@pytest.mark.parametrize("page_failed", [False, True])
def test_tracked_product_reuses_valid_category_item(
    client, run_sync, login, monkeypatch, page_failed
):
    """Проверяет использование товара из уже загруженной категории."""
    run_sync([_raw("1", 0), _raw("2", 0)])
    headers = login()
    first = _product(client, "1")
    second = _product(client, "2")
    _track(client, headers, category_id=first.app_category_id, min_discount_percent=10)
    for product in (first, second):
        _track(client, headers, product_id=product.id, min_discount_percent=10)

    async def request(**_):
        """Имитирует постраничный запрос каталога."""
        yield [_raw("1", 30), _raw("2", 20, price=-5)]
        if page_failed:
            raise RuntimeError("Следующая страница не загрузилась")

    requested = []

    async def fetch_product(_store_code, external_id, **_):
        """Имитирует запрос карточки товара."""
        requested.append(external_id)
        return _raw(external_id, 20)

    monkeypatch.setattr(sync.magnit, "request", request)
    monkeypatch.setattr(sync.magnit, "fetch_product", fetch_product)
    client.portal.call(sync.update_tracked_offers)

    assert requested == ["2"]
    assert {item[1] for item in _notifications(client)} == {"Товар 1", "Товар 2"}


def test_inactive_rules_and_low_discount_do_not_notify(client, run_sync, login):
    """Проверяет отсутствие уведомлений для неактивных правил и малой скидки."""
    run_sync([_raw("1", 15)])
    headers = login()
    product_id = _product(client, "1").id
    rule = _track(client, headers, product_id=product_id, min_discount_percent=20)
    assert _notifications(client) == []

    client.patch(
        f"/api/tracking/{rule['id']}", json={"is_active": False}, headers=headers
    )
    run_sync([_raw("1", 40)], tracked=True)
    assert _notifications(client) == []


def test_only_full_crawl_marks_missing_products_out_of_stock(client, run_sync):
    """Проверяет отметку отсутствующих товаров только после полного обхода."""
    run_sync([_raw("1", 10), _raw("2", 20)])

    run_sync([_raw("1", 10)], fail=True)
    assert _offer(client, "2").in_stock is True

    run_sync([_raw("1", 10)])
    assert _offer(client, "1").in_stock is True
    assert _offer(client, "2").in_stock is False
    assert _offer(client, "2").discount_percent is None


def test_partial_catalog_updates_valid_items_and_preserves_missing_offer(
    client, run_sync
):
    """Проверяет частичное обновление без потери предложения при ошибке."""
    run_sync([_raw("1", 10), _raw("2", 20)])
    previous_check = _offer(client, "2").last_checked
    run_sync([_raw("1", 40), _raw("2", 10, price=-5)])

    assert _offer(client, "1").discount_percent == Decimal("40.00")
    assert _offer(client, "2").in_stock is True
    assert _offer(client, "2").discount_percent == Decimal("20.00")
    assert _offer(client, "2").last_checked == previous_check


def test_valid_duplicate_repairs_invalid_card(client, run_sync):
    """Проверяет замену некорректной карточки корректным дублем."""
    run_sync([_raw("1", 20, price=-5)], [_raw("1", 30)])

    assert _offer(client, "1").discount_percent == Decimal("30.00")


def test_daily_crawl_uses_first_successful_location(client, monkeypatch):
    """Проверяет переход к следующему адресу после ошибки обхода."""
    calls = []

    async def request(*, store_code, **_):
        """Имитирует постраничный запрос каталога."""
        calls.append(store_code)
        if store_code == "860497":
            yield [_raw("1", 10)]
            raise RuntimeError("Точка не ответила")
        yield [_raw("1", 25, storeCode=store_code)]

    monkeypatch.setattr(sync.magnit, "request", request)
    client.portal.call(sync.update_catalog)
    locations = _query(client, select(StoreLocation).order_by(StoreLocation.id))

    assert calls == [locations[0].external_id, locations[1].external_id]
    assert _offer(client, "1").location_id == locations[1].id
    assert _offer(client, "1").discount_percent == Decimal("25.00")


def test_first_load_keeps_existing_catalog(client, run_sync):
    """Проверяет сохранение каталога при предварительной загрузке."""
    run_sync([_raw("1", 10)])
    last_checked = _offer(client, "1").last_checked

    client.portal.call(partial(sync.update_catalog, city_id=1))

    assert _offer(client, "1").last_checked == last_checked


def test_preload_keeps_missing_offers_until_full_refresh_confirms_absence(
    client, monkeypatch
):
    """Проверяет ожидание полного обхода перед удалением отсутствующих предложений."""
    location = _query(
        client, select(StoreLocation).where(StoreLocation.external_id == "860497")
    )[0]
    calls = []

    async def active_locations():
        """Возвращает настроенные активные адреса."""
        return [location]

    async def request(**kwargs):
        """Имитирует постраничный запрос каталога."""
        calls.append(kwargs.get("max_pages"))
        yield [_raw("1" if kwargs.get("max_pages") else "2", 30)]

    monkeypatch.setattr(sync, "_active_locations", active_locations)
    monkeypatch.setattr(sync.magnit, "request", request)
    client.portal.call(partial(sync.update_catalog, preview=True))
    client.portal.call(partial(sync.update_catalog, preview=True))
    assert calls == [3]
    assert _query(client, select(CityCatalogState))[0].status == "partial"
    preview_offer = _offer(client, "1")
    assert preview_offer.in_stock is True
    assert preview_offer.current_price_kopecks == 10000

    client.portal.call(partial(sync.update_catalog, city_id=location.city_id))
    assert calls == [3, None]
    assert _query(client, select(CityCatalogState))[0].last_success_at is not None
    full_offer = _offer(client, "2")
    assert full_offer.in_stock is True
    assert full_offer.current_price_kopecks == 10000
    missing_offer = _offer(client, "1")
    assert missing_offer.in_stock is False
    assert missing_offer.current_price_kopecks is None


def test_rate_limit_stops_fallback_and_pauses_tracked_job(client, monkeypatch):
    """Проверяет остановку при лимите запросов и паузу задачи."""
    calls = []
    monkeypatch.setattr(sync, "_paused_until", None)

    async def request(*, store_code, **_):
        """Имитирует постраничный запрос каталога."""
        calls.append(store_code)
        yield [_raw("1", 10)]
        raise sync.magnit.MagnitRateLimitError("/test", "120")

    monkeypatch.setattr(sync.magnit, "request", request)
    client.portal.call(sync.update_catalog)
    client.portal.call(sync.update_catalog)
    client.portal.call(sync.update_tracked_offers)

    assert calls == ["860497"]
    assert _query(client, select(Product)) == []


def test_tracked_product_is_requested_once_per_location_and_addresses_are_grouped(
    client, run_sync, login, monkeypatch
):
    """Проверяет запрос товара по адресам и группировку уведомлений."""
    run_sync([_raw("1", 0)])
    product = _product(client, "1")
    for user in (login(), login(987654321)):
        _track(client, user, product_id=product.id, min_discount_percent=20)
    locations = _query(client, select(StoreLocation).order_by(StoreLocation.id))[:3]
    calls = []

    async def active_locations():
        """Возвращает настроенные активные адреса."""
        return locations

    async def lookup(store_code, external_id, **_):
        """Имитирует поиск товара по адресу."""
        calls.append((store_code, external_id))
        return _raw(
            external_id,
            30,
            storeCode=store_code,
            quantity=0 if store_code == locations[2].external_id else 2,
        )

    monkeypatch.setattr(sync, "_active_locations", active_locations)
    monkeypatch.setattr(sync.magnit, "fetch_product", lookup)
    client.portal.call(sync.update_tracked_offers)

    assert calls == [(location.external_id, "1") for location in locations]
    assert len(_query(client, select(ProductOffer))) == 3
    notifications = _query(client, select(Notification))
    assert len(notifications) == 2
    for notification in notifications:
        assert {row["location_id"] for row in notification.offers} == {
            location.id for location in locations[:2]
        }
    client.portal.call(sync.update_tracked_offers)
    assert len(_notifications(client)) == 2


def test_unknown_category_size_uses_direct_product_request(
    client, run_sync, login, monkeypatch
):
    """Проверяет прямой запрос при неизвестном размере категории."""
    run_sync([_raw("1", 0)])
    product = _product(client, "1")
    headers = login()
    _track(client, headers, product_id=product.id, min_discount_percent=20)
    monkeypatch.setattr(sync.magnit, "category_page_count", lambda *_: None)
    category_requests = []
    product_requests = []

    async def request(**kwargs):
        """Имитирует постраничный запрос каталога."""
        category_requests.append(kwargs.get("categories"))
        yield []

    async def fetch_product(store_code, external_id, **_):
        """Имитирует запрос карточки товара."""
        product_requests.append((store_code, external_id))
        return _raw(external_id, 25, storeCode=store_code)

    monkeypatch.setattr(sync.magnit, "request", request)
    monkeypatch.setattr(sync.magnit, "fetch_product", fetch_product)
    client.portal.call(sync.update_tracked_offers)

    assert category_requests == []
    assert len(product_requests) == 1
    assert _notifications(client)[0][1] == "Товар 1"


def test_tracked_category_is_scanned_to_end_even_without_page_count(
    client, run_sync, login, monkeypatch
):
    """Проверяет полный обход категории без числа страниц."""
    run_sync([_raw("1", 0), _raw("2", 0)])
    first = _product(client, "1")
    _track(client, login(), category_id=first.app_category_id, min_discount_percent=20)
    _track(client, login(), product_id=first.id, min_discount_percent=20)
    monkeypatch.setattr(sync.magnit, "category_page_count", lambda *_: None)
    requested_pages = []

    async def request(**kwargs):
        """Имитирует постраничный запрос каталога."""
        requested_pages.append(kwargs.get("categories"))
        yield [_raw("1", 25)]
        yield [_raw("2", 30)]

    async def fetch_product(_store_code, external_id, **_):
        """Имитирует запрос карточки товара."""
        pytest.fail(f"category result should satisfy {external_id}")

    monkeypatch.setattr(sync.magnit, "request", request)
    monkeypatch.setattr(sync.magnit, "fetch_product", fetch_product)
    client.portal.call(sync.update_tracked_offers)

    assert requested_pages == [[str(SWEETS["id"])]]
    assert {item[1] for item in _notifications(client)} == {"Товар 1", "Товар 2"}


def test_manual_observation_is_not_lost_before_scheduled_notification(
    client, run_sync, login, monkeypatch
):
    """Проверяет обработку ручного наблюдения плановой задачей."""
    run_sync([_raw("1", 0)])
    product = _product(client, "1")
    headers = login()
    _track(client, headers, product_id=product.id, min_discount_percent=20)
    location = _query(client, select(StoreLocation))[0]

    async def save_observation():
        """Сохраняет ручное наблюдение предложения."""
        async with AsyncSessionLocal() as db:
            offer = await sync.save_manual_offer_observation(
                db, location, sync.magnit.parse_product(_raw("1", 30))
            )
            assert offer.needs_tracking_check is True
            await db.commit()

    client.portal.call(save_observation)
    assert _notifications(client) == []

    requested = []

    async def fetch_product(store_code, external_id, **_):
        """Имитирует запрос карточки товара."""
        requested.append(external_id)
        return _raw(external_id, 30, storeCode=store_code)

    monkeypatch.setattr(sync.magnit, "fetch_product", fetch_product)
    client.portal.call(sync.update_tracked_offers)

    assert requested == []
    assert _notifications(client)[0][1] == "Товар 1"
    assert _offer(client, "1").needs_tracking_check is False
    client.portal.call(sync.update_tracked_offers)
    assert len(_notifications(client)) == 1


def test_catalog_scan_defers_notification_until_tracked_offer_check(
    client, run_sync, login, monkeypatch
):
    """Проверяет отложенную отправку до проверки отслеживаемых предложений."""
    run_sync([_raw("1", 0)])
    product = _product(client, "1")
    headers = login()
    user_id = _user_id(client, headers)
    _track(client, headers, product_id=product.id, min_discount_percent=20)
    location = _query(client, select(StoreLocation))[0]

    async def read_catalog(_location, **_):
        """Имитирует чтение каталога выбранного адреса."""
        item = sync.magnit.parse_product(
            _raw("1", 30, storeCode=location.external_id)
        )
        return {item.external_id: item}, True

    monkeypatch.setattr(sync, "_read_catalog", read_catalog)
    client.portal.call(sync._refresh_city_catalog, [location])

    assert _notifications(client) == []
    assert _offer(client, "1").needs_tracking_check is True

    client.portal.call(sync.update_tracked_offers)

    assert _notifications(client) == [(user_id, "Товар 1", Decimal("30.00"))]


def test_individual_rules_share_cheaper_category_and_stop_early(
    client, run_sync, login, monkeypatch
):
    """Проверяет общий обход категории и раннее завершение запросов."""
    goods = ["1", "2", "3", "4"]
    run_sync([_raw(code, 0) for code in goods])
    headers = login()
    for code in goods:
        _track(client, headers, product_id=_product(client, code).id, min_discount_percent=20)

    monkeypatch.setattr(sync.magnit, "category_page_count", lambda *_: 2)

    async def request(**kwargs):
        """Имитирует постраничный запрос каталога."""
        assert kwargs["categories"] == [str(SWEETS["id"])]
        yield [_raw(code, 30) for code in goods]
        pytest.fail("the remaining category pages should be skipped")

    async def fetch_product(*_args, **_kwargs):
        """Имитирует запрос карточки товара."""
        pytest.fail("the category already returned all tracked products")

    monkeypatch.setattr(sync.magnit, "request", request)
    monkeypatch.setattr(sync.magnit, "fetch_product", fetch_product)
    client.portal.call(sync.update_tracked_offers)

    assert len(_notifications(client)) == len(goods)
