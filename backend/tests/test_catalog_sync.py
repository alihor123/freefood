from decimal import Decimal

import pytest
from sqlalchemy import select

from app.catalog import sync
from app.catalog.models import Category, Product
from app.database import AsyncSessionLocal
from app.notifications.models import Notification

SWEETS = {"id": 22, "name": "Сладости"}
DAIRY = {"id": 33, "name": "Молочное"}


def _raw(product_id: str, discount: int | None, category=SWEETS, **fields) -> dict:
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


@pytest.fixture
def run_sync(client, monkeypatch):
    """Запускает обход на заданных страницах, fail обрывает его после них."""

    def _run(*pages: list[dict], fail: bool = False) -> None:
        async def fake_request():
            for page in pages:
                yield [dict(raw) for raw in page]
            if fail:
                raise RuntimeError("Магнит не ответил")

        monkeypatch.setattr(sync.magnit, "request", fake_request)
        client.portal.call(sync.update_catalog)

    return _run


def _query(client, statement):
    async def run():
        async with AsyncSessionLocal() as db:
            return (await db.scalars(statement)).all()

    return client.portal.call(run)


def _product(client, external_id: str) -> Product:
    return _query(client, select(Product).where(Product.external_id == external_id))[0]


def _notifications(client) -> list[tuple[int, str, Decimal]]:
    return [
        (item.user_id, item.product_name, item.discount_percent)
        for item in _query(client, select(Notification).order_by(Notification.id))
    ]


def _user_id(client, headers) -> int:
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _track(client, headers, **target) -> dict:
    response = client.post("/api/tracking", json=target, headers=headers)
    assert response.status_code == 201
    return response.json()


def test_first_import_creates_categories_and_products(client, run_sync):
    run_sync([_raw("1", 35), _raw("2", None, DAIRY, quantity=0)])

    categories = _query(client, select(Category).order_by(Category.external_id))
    assert [(c.external_id, c.name) for c in categories] == [
        ("22", "Сладости"),
        ("33", "Молочное"),
    ]
    chocolate = _product(client, "1")
    assert chocolate.search_name == "товар 1"
    assert chocolate.discount_percent == Decimal("35.00")
    assert chocolate.previous_price_kopecks == 15000
    assert chocolate.last_checked is not None
    assert _product(client, "2").in_stock is False
    assert _notifications(client) == []


def test_discount_changes_follow_agreed_table(client, run_sync, login):
    run_sync([_raw("1", 35)])
    headers = login()
    user_id = _user_id(client, headers)
    product_id = _product(client, "1").id
    _track(client, headers, product_id=product_id, min_discount_percent=30)
    # Скидка 35% уже подходит под порог 30%, сообщение приходит сразу.
    assert _notifications(client) == [(user_id, "Товар 1", Decimal("35.00"))]

    for discount in (50, 30, 30, 0, 50, 15):
        run_sync([_raw("1", discount)])

    assert [item[2] for item in _notifications(client)] == [
        Decimal("35.00"),
        Decimal("50.00"),  # 35 → 50
        Decimal("30.00"),  # 50 → 30, повтор 30 → 30 молчит
        # 30 → 0 только обновляет товар
        Decimal("50.00"),  # 0 → 50, повторная акция
        # 50 → 15 ниже порога
    ]


def test_product_and_category_rules_give_one_message_per_user(
    client, run_sync, login
):
    run_sync([_raw("1", 10), _raw("2", 0)])
    first = login()
    second = login(987654321)
    sweets_id = _product(client, "1").category_id
    product_id = _product(client, "1").id
    _track(client, first, product_id=product_id, min_discount_percent=20)
    _track(client, first, category_id=sweets_id, min_discount_percent=5)
    _track(client, second, category_id=sweets_id, min_discount_percent=40)
    assert _notifications(client) == []

    run_sync([_raw("1", 25), _raw("2", 0)])

    notifications = _query(client, select(Notification))
    assert len(notifications) == 1
    assert notifications[0].user_id == _user_id(client, first)
    assert notifications[0].rule_id is not None
    assert notifications[0].store_name == "Магнит"
    assert notifications[0].status == "pending"
    assert notifications[0].next_attempt_at is not None


def test_new_product_in_tracked_category_notifies(client, run_sync, login):
    run_sync([_raw("1", 0)])
    headers = login()
    _track(
        client,
        headers,
        category_id=_product(client, "1").category_id,
        min_discount_percent=10,
    )

    run_sync([_raw("1", 0), _raw("2", 20), _raw("3", 5)])

    assert [item[1] for item in _notifications(client)] == ["Товар 2"]


def test_inactive_rules_and_low_discount_do_not_notify(client, run_sync, login):
    run_sync([_raw("1", 15)])
    headers = login()
    product_id = _product(client, "1").id
    rule = _track(client, headers, product_id=product_id, min_discount_percent=20)
    assert _notifications(client) == []

    client.patch(f"/api/tracking/{rule['id']}", json={"is_active": False}, headers=headers)
    run_sync([_raw("1", 40)])
    assert _notifications(client) == []


def test_only_full_crawl_marks_missing_products_out_of_stock(client, run_sync):
    run_sync([_raw("1", 10), _raw("2", 20)])

    run_sync([_raw("1", 10)], fail=True)
    assert _product(client, "2").in_stock is True

    run_sync([_raw("1", 10)])
    assert _product(client, "1").in_stock is True
    assert _product(client, "2").in_stock is False
    # Цена и скидка при этом сохраняются как последнее известное состояние.
    assert _product(client, "2").discount_percent == Decimal("20.00")


def test_invalid_card_is_skipped_without_stopping_import(client, run_sync):
    run_sync([_raw("1", 10), _raw("2", 10, price=-5), {"productId": "3"}])

    assert [p.external_id for p in _query(client, select(Product))] == ["1"]
