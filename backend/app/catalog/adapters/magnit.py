"""Адаптер каталога Магнита.

Данные берутся из внутреннего API сайта magnit.ru. Оно неофициальное и может
измениться без предупреждения. Описание запросов и полей — в разделе
«Источник Магнита» файла PROJECT_CONTEXT_BACKEND.md.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from decimal import Decimal
from uuid import uuid4

import httpx

from app.catalog.adapters.schemas import ProductData
from app.config import settings


logger = logging.getLogger(__name__)

BASE_URL = "https://magnit.ru/webgate"
PRODUCT_URL = "https://magnit.ru/product/{product_id}?shopCode={store_code}"
# Сайт запрашивает каталог магазина у дома с такими параметрами.
STORE_TYPE = "1"
CATALOG_TYPE = "1"
PAGE_SIZE = 50  # Больший limit API отклоняет.
MAX_ATTEMPTS = 3

# Верхние разделы с подборками товаров из других разделов.
MARKETING_SECTIONS = {
    "Только у нас",
    "Стоит попробовать",
    "Промокод МАГНИТ",
    "Полка находок",
    "Что ещё интересного",
}


def _headers() -> dict[str, str]:
    """Без этих заголовков API отвечает 400, значения версий не проверяются."""
    return {
        "accept": "application/json",
        "x-client-name": "magnit",
        "x-device-platform": "Web",
        "x-app-version": "freefood",
        "x-platform-version": "freefood",
        "x-device-id": str(uuid4()),
        "user-agent": "freefood-backend",
    }


async def _call(
    client: httpx.AsyncClient, method: str, path: str, **kwargs
) -> dict:
    """Выполняет запрос с паузой и повторяет его при временной ошибке."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        await asyncio.sleep(settings.MAGNIT_REQUEST_DELAY_SECONDS)
        try:
            response = await client.request(method, path, **kwargs)
            if response.status_code != 429 and response.status_code < 500:
                response.raise_for_status()
                return response.json()
            error = f"HTTP {response.status_code}"
        except httpx.TransportError as exc:
            error = repr(exc)

        if attempt == MAX_ATTEMPTS:
            raise RuntimeError(f"Магнит не ответил на {path}: {error}")
        logger.warning("Магнит: %s %s, попытка %s: %s", method, path, attempt, error)
        await asyncio.sleep(2**attempt)


def _categories_to_crawl(tree: list[dict]) -> list[dict]:
    """Подкатегории второго уровня в порядке обхода.

    Подкатегории со своими детьми — настоящий ассортимент. Бездетные бывают
    и настоящими («Смузи»), и рекламными полками («Вкуснее с Фетакса»),
    поэтому их обходим последними: товар достаётся первой встреченной категории.
    """
    sections = [
        section for section in tree if section["name"] not in MARKETING_SECTIONS
    ]
    subcategories = [child for section in sections for child in section["children"]]
    return sorted(subcategories, key=lambda category: not category["children"])


async def request(
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[list[dict]]:
    """Отдаёт товары магазина по страницам за один полный обход каталога.

    К каждой исходной карточке добавляется ключ category с id и name категории,
    по которой товар найден: в самой карточке списка категории нет.
    Товар, найденный в нескольких категориях, отдаётся один раз.
    transport нужен только тестам.
    """
    store_code = settings.MAGNIT_STORE_CODE
    async with httpx.AsyncClient(
        base_url=BASE_URL, headers=_headers(), timeout=20, transport=transport
    ) as client:
        tree = await _call(
            client,
            "GET",
            f"/v3/categories/store/{store_code}",
            params={"storetype": STORE_TYPE, "catalogtype": CATALOG_TYPE},
        )
        seen_ids: set[str] = set()
        for category in _categories_to_crawl(tree["items"]):
            offset = 0
            while True:
                page = await _call(
                    client,
                    "POST",
                    "/v2/goods/search",
                    json={
                        "sort": {"order": "desc", "type": "popularity"},
                        "pagination": {"limit": PAGE_SIZE, "offset": offset},
                        "categories": [category["id"]],
                        "includeAdultGoods": True,
                        "storeCode": store_code,
                        "storeType": STORE_TYPE,
                        "catalogType": CATALOG_TYPE,
                    },
                )
                items = []
                for raw in page["items"]:
                    if raw["productId"] in seen_ids:
                        continue
                    seen_ids.add(raw["productId"])
                    raw["category"] = {"id": category["id"], "name": category["name"]}
                    items.append(raw)
                if items:
                    yield items

                pagination = page["pagination"]
                if not pagination["hasMore"]:
                    break
                offset = pagination["nextOffset"]

        logger.info("Магнит: обход завершён, товаров %s", len(seen_ids))


def parse_product(raw: dict) -> ProductData:
    """Преобразует одну карточку из request в ProductData.

    Акция «По карте» приходит без процента и старой цены, её скидка считается 0%.
    """
    promotion = raw.get("promotion") or {}
    discount = promotion.get("discountPercent")
    has_discount = bool(discount)
    quantity = raw.get("quantity")
    images = [item["url"] for item in raw.get("gallery") or [] if item["type"] == "IMAGE"]

    return ProductData(
        external_id=str(raw["productId"]),
        external_category_id=str(raw["category"]["id"]),
        category_name=raw["category"]["name"],
        name=raw["name"],
        image_url=images[0] if images else None,
        source_url=PRODUCT_URL.format(
            product_id=raw["productId"], store_code=raw["storeCode"]
        ),
        current_price_kopecks=raw.get("price"),
        previous_price_kopecks=promotion.get("oldPrice") if has_discount else None,
        discount_percent=Decimal(discount) if has_discount else Decimal(0),
        in_stock=quantity > 0 if quantity is not None else None,
    )
