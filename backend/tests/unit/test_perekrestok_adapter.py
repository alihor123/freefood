from decimal import Decimal

import httpx
import pytest

from app.catalog.adapters import perekrestok


@pytest.fixture
def product_raw():
    return {
        "id": 71,
        "plu": 12345,
        "title": "Молоко 2,5%",
        "price": 12990,
        "oldPrice": 14990,
        "discountPercent": 13,
        "image": {"url": "https://img.example/milk.jpg"},
        "isAvailable": True,
        "measure": "кг",
    }


def test_parse_product_maps_perekrestok_fields(product_raw):
    product = perekrestok.parse_product(product_raw, {"id": "10", "name": "Молоко"})

    assert product.external_id == "12345"
    assert product.external_category_id == "10"
    assert product.category_name == "Молоко"
    assert product.name == "Молоко 2,5%"
    assert product.current_price_kopecks == 12990
    assert product.previous_price_kopecks == 14990
    assert product.discount_percent == Decimal("13")
    assert product.in_stock is True
    assert product.price_unit == "кг"


def test_image_uses_supported_cdn_size(product_raw):
    product_raw["image"] = {"cropUrlTemplate": "https://tsx.x5static.net/i/%s/xdelivery/files/milk.jpg"}
    product = perekrestok.parse_product(product_raw)
    assert product.image_url == "https://tsx.x5static.net/i/400x400-fit/xdelivery/files/milk.jpg"


def test_parse_product_requires_identifier_and_name():
    with pytest.raises(ValueError):
        perekrestok.parse_product({"title": "Товар"})
    with pytest.raises(ValueError):
        perekrestok.parse_product({"plu": 1})


def test_page_count_cache():
    perekrestok._remember_page_count("shop-test", "cat-test", 4)

    assert perekrestok.category_page_count("shop-test", "cat-test") == 4
    assert perekrestok.category_page_count("shop-other", "cat-test") is None


@pytest.mark.anyio
async def test_request_selects_shop_and_yields_products(product_raw):
    calls = []

    async def handler(request):
        calls.append((request.method, request.url.path))
        if request.url.path == "/":
            return httpx.Response(200, text="guest")
        if request.url.path.endswith("/delivery/mode/pickup/shop-1"):
            return httpx.Response(200, json={"content": {"shop": {"id": "shop-1", "sapId": "A"}}})
        if request.url.path.endswith("/catalog/tree"):
            return httpx.Response(200, json={"content": {"items": [
                {"category": {"id": 10, "title": "Молоко"}}
            ]}})
        if request.url.path.endswith("/catalog/product/feed"):
            return httpx.Response(200, json={"content": {"sapId": "A", "items": [product_raw], "pagination": {"total": 1}}})
        return httpx.Response(404)

    pages = [page async for page in perekrestok.request(
        "shop-1", categories=["10"], max_pages=1, transport=httpx.MockTransport(handler)
    )]

    assert len(pages) == 1
    assert pages[0][0].external_id == "12345"
    assert ("PUT", "/api/customer/1.4.1.0/delivery/mode/pickup/shop-1") in calls


@pytest.mark.anyio
async def test_429_is_http_status_error():
    async def handler(request):
        if request.url.path == "/":
            return httpx.Response(200)
        return httpx.Response(429, request=request)

    with pytest.raises(httpx.HTTPStatusError):
        async for _ in perekrestok.request("shop-1", transport=httpx.MockTransport(handler)):
            pass


@pytest.mark.anyio
async def test_repeated_page_cannot_loop_forever(product_raw):
    def handler(request):
        path = request.url.path
        if path.endswith("/tree"):
            return httpx.Response(200, json={"content": {"items": [
                {"category": {"id": 10, "title": "Сыры"}}
            ]}})
        if path.endswith("/feed"):
            return httpx.Response(200, json={"content": {"sapId": "A", "items": [product_raw], "total": 2}})
        return httpx.Response(200, json={"content": {"shop": {"id": 1, "sapId": "A"}}})

    with pytest.raises(ValueError, match="повторил"):
        async for _ in perekrestok.request("1", transport=httpx.MockTransport(handler)):
            pass


def test_feed_uses_plu_price_tag_and_balance():
    raw = {
        "id": 13, "masterData": {"plu": "77", "unitName": "кг"}, "title": "Лук",
        "priceTag": {"price": 9999, "grossPrice": 11999, "discountMinimumAmount": 0},
        "balanceState": "many",
    }
    product = perekrestok.parse_product(raw)
    assert product.external_id == "77" and product.price_unit == "кг"
    assert product.in_stock and product.current_price_kopecks == 9999
    assert product.discount_percent == 16
    raw["priceTag"]["discountMinimumAmount"] = 2000
    product = perekrestok.parse_product(raw)
    assert product.current_price_kopecks == 11999 and product.discount_percent == 0


@pytest.mark.anyio
async def test_server_paginator_overrides_page_length(product_raw):
    def handler(request):
        path = request.url.path
        if path.endswith("/tree"):
            return httpx.Response(200, json={"content": {"items": [
                {"category": {"id": 3, "title": "Молоко"}}
            ]}})
        if path.endswith("/feed"):
            import json
            page = json.loads(request.content)["page"]
            return httpx.Response(200, json={"content": {
                "sapId": "A", "items": [{**product_raw, "plu": page}],
                "paginator": {"current": page, "nextPageExists": page == 1},
            }})
        return httpx.Response(200, json={"content": {"shop": {"id": 1, "sapId": "A"}}})

    pages = [page async for page in perekrestok.request("1", transport=httpx.MockTransport(handler))]
    assert [page[0].external_id for page in pages] == ["1", "2"]


def test_separate_conditional_price_leaves_single_item_price():
    product = perekrestok.parse_product({
        "masterData": {"plu": 77}, "title": "Сыр",
        "priceTag": {"price": 18499, "discountMinimumAmount": 2000,
                     "unitPriceWithConditionalDiscount": 15724, "grossPrice": None},
    })
    assert product.current_price_kopecks == 18499
    assert product.discount_percent == 0


@pytest.mark.anyio
@pytest.mark.parametrize("shop_id, sap_id", [(7, "B250"), (321, "2053"), (321, None)])
async def test_rejects_another_or_unconfirmed_shop(shop_id, sap_id, product_raw):
    def handler(request):
        path = request.url.path
        if path == "/":
            return httpx.Response(200)
        if path.endswith("/pickup/321"):
            content = {"shop": {"id": shop_id, "sapId": "B250"}}
        elif path.endswith("/tree"):
            content = {"items": [{"category": {"id": 113, "title": "Сыры"}}]}
        else:
            content = {"sapId": sap_id, "items": [product_raw]}
        return httpx.Response(200, json={"content": content})

    with pytest.raises(ValueError, match="точк"):
        async for _ in perekrestok.request("321", transport=httpx.MockTransport(handler)):
            pytest.fail("Нельзя сохранять чужие цены")
