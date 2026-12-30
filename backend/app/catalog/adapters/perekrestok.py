"""Каталог Перекрёстка через JSON API сайта."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import AsyncIterator
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.catalog.adapters.schemas import ProductData

BASE_URL = "https://www.perekrestok.ru"
API_VERSION = "1.4.1.0"
API_PREFIX = f"/api/customer/{API_VERSION}"
PAGE_SIZE = 100

_category_page_counts: OrderedDict[tuple[str, str], int] = OrderedDict()


def category_page_count(store_code: str, category_id: str) -> int | None:
    """Возвращает число страниц последнего полного обхода категории."""
    return _category_page_counts.get((store_code, str(category_id)))


def _remember_page_count(store_code: str, category_id: str, page_count: int) -> None:
    key = (store_code, str(category_id))
    _category_page_counts[key] = page_count
    _category_page_counts.move_to_end(key)
    while len(_category_page_counts) > 2_000:
        _category_page_counts.popitem(last=False)


def _headers() -> dict[str, str]:
    return {
        "accept": "application/json, text/plain, */*",
        "content-type": "application/json",
        "origin": BASE_URL,
        "referer": f"{BASE_URL}/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    }


async def _json(client: httpx.AsyncClient, method: str, path: str, **kwargs: Any) -> Any:
    response = await client.request(method, f"{API_PREFIX}{path}", **kwargs)
    if response.status_code == 429:
        response.raise_for_status()
    if response.status_code == 403:
        raise httpx.HTTPStatusError(
            "Перекрёсток отклонил гостевой запрос (HTTP 403)",
            request=response.request,
            response=response,
        )
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as exc:
        raise ValueError(f"Перекрёсток вернул не JSON: {path}") from exc


async def _session(client: httpx.AsyncClient, store_code: str) -> str:
    """Создаёт обычную гостевую сессию и выбирает точку самовывоза."""
    response = await client.get("/")
    if response.status_code == 403:
        raise httpx.HTTPStatusError(
            "Перекрёсток отклонил создание гостевой сессии (HTTP 403)",
            request=response.request,
            response=response,
        )
    response.raise_for_status()
    path = f"/delivery/mode/pickup/{store_code}"
    result = await _json(client, "PUT", path)
    # Если выбор не применился, сайт может продолжить показывать магазин по умолчанию.
    shop = _content(result, path).get("shop")
    if not isinstance(shop, dict) or str(shop.get("id")) != store_code or not shop.get("sapId"):
        raise ValueError("Перекрёсток не подтвердил выбранную точку")
    return str(shop["sapId"])


def _content(payload: Any, path: str) -> dict[str, Any]:
    if not isinstance(payload, dict) or not isinstance(payload.get("content"), dict):
        raise ValueError(f"Некорректный ответ Перекрёстка: {path}")
    return payload["content"]


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, dict):
        value = value.get("value", value.get("amount"))
    try:
        return int(Decimal(str(value)))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _category_tree(content: dict[str, Any]) -> list[dict[str, str]]:
    items = content.get("items")
    if not isinstance(items, list):
        raise ValueError("В ответе Перекрёстка нет списка категорий")
    result = []
    for item in items:
        category = item.get("category") if isinstance(item, dict) else None
        if not isinstance(category, dict):
            continue
        category_id = category.get("id")
        title = category.get("title") or category.get("name")
        if category_id is not None and title:
            result.append({"id": str(category_id), "name": str(title)})
    if not result:
        raise ValueError("Перекрёсток вернул пустое дерево категорий")
    return result


def _find_products(content: dict[str, Any]) -> tuple[list[dict[str, Any]], int | None]:
    items = content.get("items")
    if items is None:
        groups = content.get("groups")
        if isinstance(groups, list):
            items = [product for group in groups if isinstance(group, dict)
                     for product in group.get("items", [])]
    if not isinstance(items, list):
        raise ValueError("В ответе фида Перекрёстка нет списка товаров")
    pagination = content.get("pagination") or {}
    if not isinstance(pagination, dict):
        raise ValueError("Некорректная пагинация фида Перекрёстка")
    total = pagination.get("total", pagination.get("totalCount", content.get("total")))
    return items, _as_int(total)


def parse_product(raw: dict[str, Any], category: dict[str, str] | None = None) -> ProductData:
    """Преобразует товар каталога в общую схему приложения."""
    # В ленте id — внутренний номер. Отдельная карточка открывается по PLU.
    master = raw.get("masterData") or {}
    product_id = raw.get("plu") or master.get("plu")
    if product_id is None:
        raise ValueError("У товара Перекрёстка нет идентификатора")
    product_id = str(product_id).removeprefix("plu")
    name = raw.get("title") or raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"У товара {product_id} нет названия")

    tag = raw.get("priceTag") or {}
    price = _as_int(tag.get("price", raw.get("price")))
    old_price = _as_int(tag.get("grossPrice") or raw.get("oldPrice") or raw.get("regularPrice"))
    discount = raw.get("discountPercent") or raw.get("discount")
    if isinstance(discount, dict):
        discount = discount.get("percent")
    # Цена «от 2 шт.» не должна вызывать уведомление о скидке за одну штуку.
    if tag.get("discountMinimumAmount") and tag.get("unitPriceWithConditionalDiscount") is None:
        price, old_price, discount = old_price, None, 0
    elif discount is None and old_price and price and old_price > price:
        # В витрине процент округляется вниз до целого.
        discount = (old_price - price) * 100 // old_price
    discount_value = Decimal(str(discount or 0))

    image = raw.get("image") or raw.get("primaryImage") or raw.get("imageUrl")
    if not image and raw.get("images"):
        image = raw["images"][0]
    if isinstance(image, dict):
        template = image.get("cropUrlTemplate") or ""
        # CDN X5 принимает только поддерживаемые размеры. Для 450x450-fit он возвращает 404.
        image = image.get("publicUrl") or image.get("url") or template.replace("%s", "400x400-fit")
    primary = raw.get("primaryCategory") or {}
    category_id = (category or {}).get("id") or raw.get("categoryId") or primary.get("id")
    category_name = (category or {}).get("name") or raw.get("categoryName") or primary.get("title")
    measure = master.get("unitName") or raw.get("measure") or raw.get("unit")
    is_weighted = raw.get("isWeighted") is True or str(measure).lower() in {"кг", "kg", "килограмм"}
    availability = raw.get("available", raw.get("isAvailable"))
    if availability is None and raw.get("balanceStock") is not None:
        availability = raw["balanceStock"] > 0
    if availability is None:
        availability = {"many": True, "few": True, "none": False}.get(raw.get("balanceState"))

    return ProductData(
        external_id=product_id,
        external_category_id=str(category_id) if category_id is not None else None,
        category_name=str(category_name) if category_name else None,
        name=name.strip(),
        image_url=str(image) if image else None,
        source_url=f"https://www.perekrestok.ru/cat/p/{product_id}",
        current_price_kopecks=price,
        previous_price_kopecks=old_price if old_price and price and old_price > price else None,
        discount_percent=discount_value,
        in_stock=availability if isinstance(availability, bool) else None,
        loyalty_card=bool(raw.get("loyaltyCard") or raw.get("isLoyaltyPrice")),
        price_unit="кг" if is_weighted else None,
    )


async def request(
    store_code: str,
    *,
    categories: list[str] | None = None,
    store_type: str = "1",
    max_pages: int | None = None,
    max_pages_per_category: int | None = None,
    proxy: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[list[ProductData]]:
    """Обходит категории точки самовывоза и отдаёт нормализованные страницы."""
    del store_type  # API Перекрёстка задаёт тип магазина через pickup точку.
    async with httpx.AsyncClient(
        base_url=BASE_URL, headers=_headers(), timeout=20, transport=transport, proxy=proxy
    ) as client:
        sap_id = await _session(client, store_code)
        tree = _category_tree(_content(await _json(client, "POST", "/catalog/tree"), "/catalog/tree"))
        if categories is not None:
            selected = {str(value) for value in categories}
            tree = [item for item in tree if item["id"] in selected]
        if not tree:
            raise ValueError("Перекрёсток не вернул выбранные категории")

        total_pages = 0
        for category in tree:
            page_number = 1
            category_pages = 0
            seen = set()
            while True:
                payload = await _json(
                    client,
                    "POST",
                    "/catalog/product/feed",
                    json={
                        "filter": {"category": int(category["id"])},
                        "page": page_number,
                        "perPage": PAGE_SIZE,
                        "withBestProductReviews": False,
                        "orderBy": "popularity",
                        "orderDirection": "asc",
                    },
                )
                content = _content(payload, "/catalog/product/feed")
                if str(content.get("sapId")) != sap_id:
                    raise ValueError("Перекрёсток вернул каталог другой точки")
                raw_items, total_items = _find_products(content)
                # Сервер может вернуть 48 товаров даже при perPage=100.
                next_page = (content.get("paginator") or {}).get("nextPageExists")
                if not raw_items and (next_page or (next_page is None and total_items != 0)):
                    raise ValueError(f"Пустая или неполная страница категории {category['id']}")
                products = [parse_product(raw, category) for raw in raw_items]
                ids = {item.external_id for item in products}
                if len(ids) != len(products) or seen.intersection(ids):
                    raise ValueError(f"Перекрёсток повторил товары категории {category['id']}")
                seen.update(ids)
                if products:
                    yield products
                total_pages += 1
                category_pages += 1
                if max_pages is not None and total_pages >= max_pages:
                    return
                if max_pages_per_category is not None and category_pages >= max_pages_per_category:
                    break
                if isinstance(next_page, bool):
                    if not next_page:
                        break
                elif total_items is not None:
                    if len(seen) >= total_items:
                        break
                elif len(raw_items) < PAGE_SIZE:
                    break
                page_number += 1
            if max_pages is None and max_pages_per_category is None:
                _remember_page_count(store_code, category["id"], category_pages)


async def fetch_product(
    store_code: str,
    external_id: str,
    *,
    store_type: str = "1",
    proxy: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ProductData | None:
    """Читает карточку товара для заданной точки самовывоза."""
    del store_type
    product_id = str(external_id).removeprefix("plu")
    async with httpx.AsyncClient(
        base_url=BASE_URL, headers=_headers(), timeout=20, transport=transport, proxy=proxy
    ) as client:
        await _session(client, store_code)
        response = await client.get(f"{API_PREFIX}/catalog/product/plu{product_id}")
        if response.status_code == 404:
            return None
        if response.status_code == 429:
            response.raise_for_status()
        if response.status_code == 403:
            raise httpx.HTTPStatusError(
                "Перекрёсток отклонил гостевой запрос (HTTP 403)",
                request=response.request,
                response=response,
            )
        response.raise_for_status()
        content = _content(response.json(), "/catalog/product/{plu}")
        raw = content.get("product", content)
        if not isinstance(raw, dict):
            raise ValueError("Некорректная карточка товара Перекрёстка")
        item = parse_product(raw)
        if item.external_id != product_id:
            raise ValueError("Перекрёсток вернул другой PLU")
        return item
