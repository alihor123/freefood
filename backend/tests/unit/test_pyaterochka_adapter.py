import asyncio
from decimal import Decimal

import httpx
import pytest

from app.catalog.adapters import pyaterochka


def test_parse_product_maps_price_card_discount_and_weight_unit():
    product = pyaterochka.parse_product(
        {
            "plu": 12345,
            "name": "Яблоки",
            "unit": "кг",
            "prices": {"regular": 199.90, "cpd_promo_price": 149.50},
            "loyalty_card": True,
            "image_links": {"normal": "https://img.example/apple.jpg"},
            "is_available": True,
        },
        store_code="S105",
        category={"id": "fruit", "name": "Фрукты"},
    )

    assert product.external_id == "12345"
    assert product.external_category_id == "fruit"
    assert product.current_price_kopecks == 14950
    assert product.previous_price_kopecks == 19990
    assert product.discount_percent == Decimal("25.21")
    assert product.in_stock is True
    assert product.image_url == "https://img.example/apple.jpg"
    assert product.loyalty_card is True
    assert product.price_unit == "кг"


def test_parse_product_rejects_missing_identity():
    with pytest.raises(ValueError):
        pyaterochka.parse_product({"prices": {"regular": 10}}, store_code="S105")


def test_request_reads_sap_store_categories_and_products():
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/categories"):
            return httpx.Response(200, json=[{"id": 9, "name": "Молоко"}])
        return httpx.Response(
            200,
            json={"products": [{"plu": "777", "name": "Молоко", "prices": {"regular": 89.9}}]},
        )

    async def run():
        transport = httpx.MockTransport(handler)
        pages = [page async for page in pyaterochka.request("S105", transport=transport)]
        return pages

    pages = asyncio.run(run())

    assert len(pages) == 1
    assert pages[0][0].external_id == "777"
    assert pages[0][0].current_price_kopecks == 8990
    assert calls[0].url.params["mode"] == "store"
    assert calls[1].url.params["limit"] == "499"
    assert "/stores/S105/" in str(calls[0].url)
    assert pyaterochka.category_page_count("S105", "9") == 1


def test_request_propagates_429_as_http_status_error():
    def handler(request):
        return httpx.Response(429, request=request)

    async def run():
        async for _ in pyaterochka.request("S105", transport=httpx.MockTransport(handler)):
            pass

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(run())


def test_request_paginates_and_caches_complete_page_count():
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/categories"):
            return httpx.Response(200, json=[{"id": "dairy", "name": "Молочные"}])
        offset = int(request.url.params["offset"])
        if offset == 0:
            products = [
                {"plu": index, "name": f"Товар {index}", "prices": {"regular": 89.9}}
                for index in range(1, 31)
            ]
        else:
            products = [
                {"plu": index, "name": f"Товар {index}", "prices": {"regular": 89.9}}
                for index in range(31, 36)
            ]
        return httpx.Response(200, json={"total": 35, "products": products})

    async def run():
        return [
            page async for page in pyaterochka.request(
                "S106", transport=httpx.MockTransport(handler)
            )
        ]

    pages = asyncio.run(run())
    assert [len(page) for page in pages] == [30, 5]
    assert [int(call.url.params["offset"]) for call in calls[1:]] == [0, 30]
    assert pyaterochka.category_page_count("S106", "dairy") == 2


def test_request_rejects_repeated_pages():
    def handler(request):
        if request.url.path.endswith("/categories"):
            return httpx.Response(200, json=[{"id": "dairy", "name": "Молочные"}])
        return httpx.Response(
            200,
            json={
                "total": 61,
                "products": [
                    {"plu": index, "name": f"Товар {index}", "prices": {"regular": 89.9}}
                    for index in range(1, 31)
                ],
            },
        )

    async def run():
        async for _ in pyaterochka.request(
            "S107", transport=httpx.MockTransport(handler)
        ):
            pass

    with pytest.raises(ValueError, match="повторила страницу"):
        asyncio.run(run())


def test_point_price_rows_and_bundle_price():
    raw = {"plu": 55, "name": "Кофе", "is_available": True}
    detail = pyaterochka.parse_product(
        {**raw, "prices": [{"placement_type": "regular_primary", "value": "999.99"}]},
        store_code="S105",
    )
    assert detail.current_price_kopecks == 99999
    bundle = pyaterochka.parse_product(
        {**raw, "prices": {"regular": "119.98", "cpd_promo_price": "59.99"},
         "promo": {"n_plus_m": {"units_to_activate": 1, "units_to_add": 1}}},
        store_code="S105",
    )
    assert bundle.current_price_kopecks == 11998
    assert bundle.discount_percent == 0 and not bundle.loyalty_card


def test_promotion_matches_list_and_detail():
    raw = {"plu": 3671633, "name": "Сливки", "is_available": True}
    listing = pyaterochka.parse_product(
        {**raw, "prices": {"regular": "374.99", "discount": "289.99"}}, store_code="39HZ",
    )
    detail = pyaterochka.parse_product(
        {**raw, "prices": [
            {"placement_type": "promotional_primary", "value": "289.99"},
            {"placement_type": "regular_secondary", "value": "374.99"},
        ]}, store_code="39HZ",
    )
    assert detail == listing
    assert detail.current_price_kopecks == 28999
    assert detail.previous_price_kopecks == 37499


def test_conditional_discount_is_not_the_price_of_one_item():
    product = pyaterochka.parse_product({
        "plu": 12, "name": "Молоко", "promo": {"rebate": {"units_to_activate": 2}},
        "prices": [
            {"placement_type": "promotional_primary", "value": "121.49", "price_signature": "от 2 шт"},
            {"placement_type": "regular_secondary", "value": "134.99"},
        ],
    }, store_code="39HZ")
    assert product.current_price_kopecks == 13499
    assert product.discount_percent == 0


@pytest.mark.anyio
@pytest.mark.parametrize("selection, expected", [(None, "parent"), (["child"], "child")])
async def test_full_scan_does_not_repeat_subcategories(selection, expected):
    def handler(request):
        if request.url.path.endswith("/categories"):
            return httpx.Response(200, json=[{
                "id": "parent", "name": "Молочные продукты, яйца",
                "categories": [{"id": "child", "name": "Молоко"}],
            }])
        assert request.url.path.endswith(f"/{expected}/products")
        return httpx.Response(200, json={"products": [
            {"plu": 1, "name": "Молоко", "prices": {"regular": 99}},
        ]})

    pages = [page async for page in pyaterochka.request(
        "39HZ", categories=selection, transport=httpx.MockTransport(handler),
    )]
    assert len(pages) == 1
    assert pages[0][0].external_category_id == expected
