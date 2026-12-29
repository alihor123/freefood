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
