import asyncio
import json
from decimal import Decimal

import httpx
import pytest

from app.catalog.adapters import magnit


def _category(category_id: int, name: str, children: list[dict] | None = None):
    return {"id": category_id, "name": name, "children": children or []}


TREE = {
    "items": [
        _category(
            1, "Полка находок", [_category(11, "Подборка", [_category(111, "x")])]
        ),
        _category(
            2,
            "Молочный прилавок",
            [
                _category(21, "Вкуснее с Фетакса"),
                _category(22, "Йогурты", [_category(221, "Питьевые")]),
            ],
        ),
    ]
}


def _item(product_id: str, **fields) -> dict:
    return {
        "productId": product_id,
        "name": f"Товар {product_id}",
        "storeCode": "860497",
        "price": 5999,
        "quantity": 5,
        "promotion": {
            "discountPercent": None,
            "oldPrice": None,
            "isPromotion": False,
        },
        "gallery": [{"type": "IMAGE", "url": f"https://img.example/{product_id}"}],
        **fields,
    }


# Товары по категории и offset. Товар 1 лежит и на рекламной полке 21.
GOODS = {
    (22, 0): ([_item("1"), _item("2")], True, 2),
    (22, 2): ([_item("3")], False, None),
    (21, 0): ([_item("1"), _item("4")], False, None),
}


@pytest.fixture(autouse=True)
def no_delays(monkeypatch):
    async def instant(_seconds):
        return None

    monkeypatch.setattr(magnit.asyncio, "sleep", instant)


def _catalog_handler(calls: list):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.headers["x-client-name"] == "magnit"
        if request.url.path.startswith("/webgate/v3/categories/store/860497"):
            return httpx.Response(200, json=TREE)
        body = json.loads(request.content)
        category = body["categories"][0]
        assert category not in (1, 11), "рекламный раздел не обходится"
        items, has_more, next_offset = GOODS[(category, body["pagination"]["offset"])]
        return httpx.Response(
            200,
            json={
                "items": items,
                "pagination": {"hasMore": has_more, "nextOffset": next_offset},
            },
        )

    return handler


async def _collect(transport) -> list[list[dict]]:
    return [page async for page in magnit.request("860497", transport=transport)]


def test_request_skips_marketing_and_crawls_real_categories_first():
    calls = []
    pages = asyncio.run(_collect(httpx.MockTransport(_catalog_handler(calls))))

    found = [
        (raw["productId"], raw["category"]["name"]) for page in pages for raw in page
    ]
    assert found == [
        ("1", "Йогурты"),
        ("2", "Йогурты"),
        ("3", "Йогурты"),
        ("1", "Вкуснее с Фетакса"),
        ("4", "Вкуснее с Фетакса"),
    ]
    searched = [
        json.loads(call.content)["categories"][0]
        for call in calls
        if call.method == "POST"
    ]
    assert searched == [22, 22, 21]


def test_request_retries_temporary_errors_and_gives_up_after_three_attempts():
    attempts = []

    def flaky(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        if len(attempts) < 3:
            return httpx.Response(503)
        return _catalog_handler([])(request)

    pages = asyncio.run(_collect(httpx.MockTransport(flaky)))
    assert sum(len(page) for page in pages) == 5

    def broken(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("нет сети")

    with pytest.raises(RuntimeError, match="Магнит не ответил"):
        asyncio.run(_collect(httpx.MockTransport(broken)))


def test_client_errors_are_not_retried():
    attempts = []

    def bad_request(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(400, json={"code": "validation_error"})

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(_collect(httpx.MockTransport(bad_request)))
    assert len(attempts) == 1


def test_request_accepts_store_and_category_selection():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if "/categories/store/123" in request.url.path:
            return httpx.Response(200, json=TREE)
        return httpx.Response(200, json={"items": [], "pagination": {"hasMore": False}})

    asyncio.run(_collect_selected(httpx.MockTransport(handler)))
    assert calls[0].url.path.endswith("/categories/store/123")
    assert json.loads(calls[1].content)["categories"] == [22]


def test_request_passes_optional_proxy_to_http_client(monkeypatch):
    proxies = []

    class FakeClient:
        def __init__(self, **kwargs):
            proxies.append(kwargs.get("proxy"))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

    async def call(_client, method, path, **_kwargs):
        if method == "GET":
            return TREE
        return {"items": [], "pagination": {"hasMore": False}}

    monkeypatch.setattr(magnit.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(magnit, "_call", call)
    asyncio.run(_collect_with_proxy(None, "http://127.0.0.1:8888"))

    assert proxies == ["http://127.0.0.1:8888"]


async def _collect_selected(transport):
    return [
        page
        async for page in magnit.request(
            transport=transport, store_code="123", categories=[22]
        )
    ]


async def _collect_with_proxy(transport, proxy):
    return [
        page
        async for page in magnit.request(
            store_code="860497", transport=transport, proxy=proxy
        )
    ]


def test_fetch_locations_uses_offset_for_next_page():
    offsets = []

    def handler(request):
        assert request.url.path == "/webgate/v1/stores-facade/search/detail"
        offset = json.loads(request.content)["pagination"]["offset"]
        offsets.append(offset)
        return httpx.Response(
            200,
            json={
                "totalCount": 2,
                "data": [
                    {"externalId": {"owner": "OWNER_MAGNIT", "storeCode": str(offset)}}
                ],
            },
        )

    locations = asyncio.run(
        magnit.fetch_locations(
            north=61.21,
            west=68.75,
            south=60.86,
            east=69.48,
            transport=httpx.MockTransport(handler),
        )
    )

    assert offsets == [0, 1]
    assert [item["externalId"]["storeCode"] for item in locations] == ["0", "1"]


def test_fetch_product_uses_documented_lookup_and_preserves_404():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(404)

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(magnit.fetch_product("123", "456", httpx.MockTransport(handler)))
    assert calls[0].url.path.endswith("/v2/goods/456/stores/123")
    assert calls[0].url.params["storetype"] == "1"


def test_rate_limit_exposes_retry_after():
    def limited(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "15"})

    with pytest.raises(magnit.MagnitRateLimitError) as error:
        asyncio.run(_collect(httpx.MockTransport(limited)))
    assert error.value.retry_after == "15"


def test_parse_detail_reads_numeric_categories_and_explicit_missing():
    item = magnit.parse_product(
        {
            "id": "8000068049",
            "name": "Йогурт Epica",
            "storeCode": "508957",
            "categories": [115419],
            "quantity": 2,
            "isMissing": True,
            "price": 5999,
            "promotion": {"discountPercent": 11},
        }
    )
    assert item.external_id == "8000068049"
    assert item.external_category_id is None
    assert item.in_stock is False
    assert item.quantity == Decimal("2")


def test_parse_product_with_percent_discount():
    raw = _item(
        "8000068049",
        name="Йогурт Epica 130г",
        quantity=5,
        promotion={"discountPercent": 11, "oldPrice": 6799, "isPromotion": True},
        category={"id": 22, "name": "Йогурты"},
    )

    product = magnit.parse_product(raw)

    assert product.external_id == "8000068049"
    assert product.external_category_id == "22"
    assert product.category_name == "Йогурты"
    assert product.current_price_kopecks == 5999
    assert product.previous_price_kopecks == 6799
    assert product.discount_percent == Decimal(11)
    assert product.in_stock is True
    assert product.quantity == Decimal("5")
    assert product.image_url == "https://img.example/8000068049"
    assert product.source_url == (
        "https://magnit.ru/product/8000068049?shopCode=860497"
    )
    assert product.description is None


@pytest.mark.parametrize(
    ("promotion", "quantity", "expected_in_stock"),
    [
        # Акция «По карте» без процента и старой цены.
        ({"discountPercent": None, "oldPrice": None, "isPromotion": True}, 0, False),
        (None, None, None),
        (None, 1.25, True),
        (None, -1, False),
    ],
)
def test_parse_product_without_percent_counts_as_zero_discount(
    promotion, quantity, expected_in_stock
):
    raw = _item(
        "1",
        promotion=promotion,
        quantity=quantity,
        gallery=[],
        category={"id": 22, "name": "Йогурты"},
    )

    product = magnit.parse_product(raw)

    assert product.discount_percent == Decimal(0)
    assert product.previous_price_kopecks is None
    assert product.in_stock is expected_in_stock
    expected_quantity = Decimal(str(quantity)) if quantity is not None and quantity >= 0 else None
    assert product.quantity == expected_quantity
    assert product.image_url is None
