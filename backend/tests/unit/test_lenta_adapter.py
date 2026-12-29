from decimal import Decimal

import httpx
import pytest

from app.catalog.adapters import lenta as adapter


@pytest.fixture
def product_raw():
    return {
        "id": 71,
        "count": 3,
        "storeId": 100,
        "slug": "milk-71",
        "name": "Молоко 2,5%",
        "categoryId": 3,
        "isWeight": True,
        "images": [{"pathMedium": "https://img.example/milk.jpg"}],
        "prices": {
            "cost": 12990,
            "costRegular": 14990,
            "discountPercentage": 13,
            "isLoyaltyCardPrice": True,
        },
    }


def test_parse_product_maps_price_weight_and_loyalty(product_raw):
    product = adapter.parse_product(product_raw, "3", "Молочные продукты")

    assert product.external_id == "71"
    assert product.external_category_id == "3"
    assert product.category_name == "Молочные продукты"
    assert product.name == "Молоко 2,5%"
    assert product.current_price_kopecks == 12990
    assert product.previous_price_kopecks == 14990
    assert product.discount_percent == Decimal("13")
    assert product.loyalty_card is True
    assert product.price_unit == "кг"
    assert product.in_stock is True


def test_parse_product_rejects_missing_price(product_raw):
    product_raw["prices"] = {}
    with pytest.raises(ValueError):
        adapter.parse_product(product_raw)


@pytest.mark.anyio
async def test_request_reads_products_with_brand_and_channel(product_raw):
    calls = []

    async def handler(request):
        calls.append(request)
        if request.url.path.endswith("/categories"):
            return httpx.Response(200, json={"categories": [
                {"id": 999, "parentId": 0, "name": "Новинки"},
                {"id": 3, "parentId": 0, "name": "Молоко"},
            ]})
        return httpx.Response(200, json={"items": [product_raw], "total": 1})

    client = adapter.CatalogAdapter("lo", "locc")
    pages = [page async for page in client.request("100", transport=httpx.MockTransport(handler))]

    assert len(pages) == 1
    assert pages[0][0].external_id == "71"
    assert all(request.url.params["retailBrand"] == "lo" for request in calls)
    assert all(request.url.params["channel"] == "locc" for request in calls)


@pytest.mark.anyio
async def test_request_splits_category_at_api_total_cap(product_raw):
    requested_categories = []

    async def handler(request):
        if request.url.path.endswith("/categories"):
            return httpx.Response(200, json={"categories": [
                {"id": 3, "parentId": 0, "name": "Молоко"},
                {"id": 4, "parentId": 3, "name": "Йогурты"},
            ]})
        params = dict(request.url.params)
        category_id = params["categoryId"]
        requested_categories.append(category_id)
        if category_id == "3":
            return httpx.Response(200, json={"items": [product_raw], "total": 1_000})
        return httpx.Response(200, json={"items": [product_raw], "total": 1})

    client = adapter.CatalogAdapter("mntk", "lo")
    pages = [page async for page in client.request("100", transport=httpx.MockTransport(handler))]

    assert "4" in requested_categories
    assert "3" in requested_categories  # Первичный запрос определяет ограниченный счётчик.
    assert len(pages) == 1
    assert pages[0][0].category_name == "Йогурты"
    assert pages[0][0].root_category_name == "Молоко"


@pytest.mark.anyio
async def test_request_rejects_partial_page():
    async def handler(request):
        if request.url.path.endswith("/categories"):
            return httpx.Response(200, json={"categories": [{"id": 3, "parentId": 0, "name": "Молоко"}]})
        return httpx.Response(200, json={"items": [], "total": 2})

    client = adapter.CatalogAdapter("lo", "locc")
    with pytest.raises(ValueError):
        async for _ in client.request("100", transport=httpx.MockTransport(handler)):
            pass


@pytest.mark.anyio
async def test_429_is_http_status_error():
    async def handler(request):
        return httpx.Response(429, request=request)

    client = adapter.CatalogAdapter("lo", "locc")
    with pytest.raises(httpx.HTTPStatusError):
        async for _ in client.request("100", transport=httpx.MockTransport(handler)):
            pass


@pytest.mark.anyio
async def test_fetch_product_returns_none_on_404():
    async def handler(request):
        return httpx.Response(404, request=request)

    client = adapter.CatalogAdapter("lo", "locc")
    result = await client.fetch_product("100", "999", transport=httpx.MockTransport(handler))

    assert result is None


@pytest.mark.anyio
async def test_request_skips_empty_split_category_and_fails_if_all_empty():
    async def handler(request):
        if request.url.path.endswith("/categories"):
            return httpx.Response(200, json={"categories": [
                {"id": 3, "parentId": 0, "name": "Молоко"},
                {"id": 4, "parentId": 3, "name": "Пустая ветка"},
                {"id": 5, "parentId": 3, "name": "Тоже пустая"},
            ]})
        return httpx.Response(200, json={"items": [], "total": 0})

    client = adapter.CatalogAdapter("lo", "locc")
    with pytest.raises(ValueError, match="пустую"):
        async for _ in client.request("100", categories=["3"], transport=httpx.MockTransport(handler)):
            pass


@pytest.mark.anyio
async def test_request_rejects_capped_category_without_children():
    async def handler(request):
        if request.url.path.endswith("/categories"):
            return httpx.Response(200, json={"categories": [{"id": 3, "parentId": 0, "name": "Молоко"}]})
        return httpx.Response(200, json={"items": [], "total": 1_000})

    client = adapter.CatalogAdapter("lo", "locc")
    with pytest.raises(ValueError, match="лимита API"):
        async for _ in client.request("100", categories=["3"], transport=httpx.MockTransport(handler)):
            pass


@pytest.mark.anyio
async def test_fetch_product_checks_store_and_requested_id(product_raw):
    async def handler(request):
        return httpx.Response(200, json={**product_raw, "id": 72})

    client = adapter.CatalogAdapter("lo", "locc")
    with pytest.raises(ValueError, match="другой точки"):
        await client.fetch_product("100", "71", transport=httpx.MockTransport(handler))


def test_point_price_and_stock_without_discount_field(product_raw):
    product_raw.update(isWeight=False, count=0)
    product_raw["prices"] = {"cost": 9999, "costRegular": 16842, "isPromoactionPrice": True}
    item = adapter.parse_product(product_raw)
    assert item.discount_percent == 41
    assert item.quantity == 0 and item.in_stock is False
    del product_raw["count"]
    assert adapter.parse_product(product_raw).in_stock is None


def test_point_price_is_per_kg_even_without_weight_flag(product_raw):
    del product_raw["isWeight"]
    product_raw.update(weight={"net": 200}, prices={"cost": 20999, "price": 4200})
    item = adapter.parse_product(product_raw)
    assert item.current_price_kopecks == 20999 and item.price_unit == "кг"
    assert item.quantity is None


@pytest.mark.anyio
async def test_missing_category_does_not_hide_other_subscriptions(product_raw):
    calls = []

    def handler(request):
        if request.url.path.endswith("/categories"):
            return httpx.Response(200, json={"categories": [
                {"id": 3, "parentId": 0, "name": "Молоко"},
                {"id": 7, "parentId": 3, "name": "Молоко пастеризованное"},
            ]})
        calls.append(request.url.params["categoryId"])
        return httpx.Response(200, json={"items": [product_raw], "total": 1})

    pages = [page async for page in adapter.lenta.request(
        "100", categories=["3", "7", "99"], transport=httpx.MockTransport(handler)
    )]
    assert len(pages) == 1 and calls == ["3"]
