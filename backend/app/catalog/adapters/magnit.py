"""Адаптер каталога Магнита.

Данные берутся из внутреннего API сайта magnit.ru. Оно неофициальное и может
измениться без предупреждения. Описание запросов и полей — в разделе
«Источник Магнита» файла PROJECT_CONTEXT_BACKEND.md.
"""

import asyncio
import logging
from collections import OrderedDict
from collections.abc import AsyncIterator
from decimal import Decimal
from uuid import uuid4

import httpx

from app.catalog.adapters.schemas import ProductData
from app.config import settings
from app.telegram_bot import send_magnit_debug_alert


logger = logging.getLogger(__name__)

BASE_URL = "https://magnit.ru/webgate"
PRODUCT_URL = "https://magnit.ru/product/{product_id}?shopCode={store_code}"
# Сайт запрашивает каталог магазина у дома с такими параметрами.
STORE_TYPE = "1"
CATALOG_TYPE = "1"
PAGE_SIZE = 50  # Больший limit API отклоняет.
MAX_ATTEMPTS = 3
_request_lock = asyncio.Lock()
_category_page_counts: OrderedDict[tuple[str, str], int] = OrderedDict()
_PAGE_COUNT_CACHE_SIZE = 2_000


def category_page_count(store_code: str, category_id: str) -> int | None:
    """Возвращает число страниц последнего полного обхода категории."""
    key = (store_code, str(category_id))
    value = _category_page_counts.get(key)
    if value is not None:
        _category_page_counts.move_to_end(key)
    return value


def _remember_category_page_count(
    store_code: str, category_id: str, page_count: int
) -> None:
    """Сохраняет число страниц категории в ограниченном кэше."""
    key = (store_code, str(category_id))
    _category_page_counts[key] = page_count
    _category_page_counts.move_to_end(key)
    while len(_category_page_counts) > _PAGE_COUNT_CACHE_SIZE:
        _category_page_counts.popitem(last=False)


class MagnitRateLimitError(RuntimeError):
    """Обход нужно отложить из-за ограничения частоты запросов."""

    def __init__(self, path: str, retry_after: str | None):
        """Инициализирует объект и его параметры."""
        super().__init__(f"Магнит ограничил запросы на {path}")
        self.retry_after = retry_after


class LocationBoxTooLarge(ValueError):
    """Карта ограничила счётчик выдачи, область нужно разбить."""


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


async def _call(client: httpx.AsyncClient, method: str, path: str, **kwargs) -> dict:
    """Выполняет запрос с паузой и повторяет его при временной ошибке."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            async with _request_lock:
                await asyncio.sleep(settings.MAGNIT_REQUEST_DELAY_SECONDS)
                response = await client.request(method, path, **kwargs)
            if response.status_code in (403, 429):
                retry_after = response.headers.get("Retry-After")
                await send_magnit_debug_alert(
                    response.status_code, response.reason_phrase, method, path, retry_after
                )
                raise MagnitRateLimitError(path, retry_after)
            if response.status_code < 500:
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


async def fetch_locations(
    *,
    north: float,
    west: float,
    south: float,
    east: float,
    store_types: tuple[str, ...] = (),
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict]:
    """Читает адреса с карты Магнита постранично в заданных границах."""
    geo = {
        "typeName": "box",
        "leftTopPoint": {"latitude": north, "longitude": west},
        "rightBottomPoint": {"latitude": south, "longitude": east},
    }
    filters = {"geo": geo}
    if store_types:
        filters["storeTypeListV2"] = list(store_types)
    locations = []
    seen = set()
    offset = 0
    async with httpx.AsyncClient(
        base_url=BASE_URL, timeout=20, transport=transport
    ) as client:
        while True:
            result = await _call(
                client,
                "POST",
                "/v1/stores-facade/search/detail",
                json={
                    "filters": filters,
                    "pagination": {"size": 100, "offset": offset},
                },
            )
            if result["totalCount"] >= 10_000:
                raise LocationBoxTooLarge("Карта Магнита вернула ограниченный счётчик")
            page = result["data"]
            before = len(seen)
            for item in page:
                key = (item["externalId"]["owner"], item["externalId"]["storeCode"])
                if key not in seen:
                    seen.add(key)
                    locations.append(item)
            offset += len(page)
            if offset >= result["totalCount"]:
                return locations
            if not page:
                raise ValueError("Магнит вернул неполный список точек")
            if len(seen) == before:
                raise LocationBoxTooLarge("Карта Магнита повторяет одну страницу")


async def request(
    store_code: str,
    *,
    categories: list[str] | None = None,
    store_type: str = STORE_TYPE,
    max_pages: int | None = None,
    max_pages_per_category: int | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    proxy: str | None = None,
) -> AsyncIterator[list[dict]]:
    """Отдаёт товары магазина по страницам за один полный обход каталога.

    К каждой исходной карточке добавляется ключ category с id и name категории,
    по которой товар найден: в самой карточке списка категории нет.
    Дубликаты остаются до разбора карточек, чтобы некорректная первая запись
    не скрыла следующую валидную.
    transport нужен только тестам.
    """
    async with httpx.AsyncClient(
        base_url=BASE_URL, headers=_headers(), timeout=20, transport=transport,
        proxy=proxy,
    ) as client:
        tree = await _call(
            client,
            "GET",
            f"/v3/categories/store/{store_code}",
            params={"storetype": store_type, "catalogtype": CATALOG_TYPE},
        )
        category_list = _categories_to_crawl(tree["items"])
        if categories is not None:
            selected_ids = {str(category_id) for category_id in categories}
            category_list = [
                category
                for category in category_list
                if str(category["id"]) in selected_ids
            ]
        pages = 0
        for category in category_list:
            offset = 0
            category_pages = 0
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
                        "storeType": store_type,
                        "catalogType": CATALOG_TYPE,
                    },
                )
                pages += 1
                category_pages += 1
                items = []
                for raw in page["items"]:
                    items.append(
                        {
                            **raw,
                            "category": {
                                "id": category["id"],
                                "name": category["name"],
                            },
                        }
                    )
                if items:
                    yield items
                if max_pages is not None and pages >= max_pages:
                    return
                if max_pages_per_category is not None and category_pages >= max_pages_per_category:
                    break

                pagination = page["pagination"]
                if not pagination["hasMore"]:
                    break
                next_offset = pagination["nextOffset"]
                if next_offset <= offset:
                    raise ValueError("Магнит вернул повторяющийся номер страницы")
                offset = next_offset
            # Сохраняем число страниц только после полного обхода категории.
            if max_pages is None and max_pages_per_category is None:
                _remember_category_page_count(
                    store_code, str(category["id"]), category_pages
                )

        logger.info("Магнит: обход завершён")


async def fetch_product(
    store_code: str,
    external_id: str,
    transport: httpx.AsyncBaseTransport | None = None,
    store_type: str = STORE_TYPE,
    proxy: str | None = None,
) -> dict:
    """Возвращает исходную карточку товара; 404 оставляется неопределённым."""
    async with httpx.AsyncClient(
        base_url=BASE_URL, headers=_headers(), timeout=20, transport=transport,
        proxy=proxy,
    ) as client:
        return await _call(
            client,
            "GET",
            f"/v2/goods/{external_id}/stores/{store_code}",
            params={"storetype": store_type, "catalogtype": CATALOG_TYPE},
        )


def parse_product(raw: dict) -> ProductData:
    """Преобразует одну карточку из request в ProductData.

    Признак цены по карте берётся из явного текста бейджа, а не из полей
    акции: Магнит может отдавать карточную цену вместе с обычной скидкой.
    """
    promotion = raw.get("promotion") or {}
    discount = promotion.get("discountPercent")
    has_discount = bool(discount)
    badges = raw.get("badges")
    loyalty_card = any(
        isinstance(badge, dict)
        and isinstance(badge.get("text"), str)
        and (
            badge["text"].strip().casefold() == "по карте"
            or badge["text"].strip().casefold().endswith(" по карте")
        )
        for badge in badges
    ) if isinstance(badges, list) else False
    quantity = raw.get("quantity")
    images = [
        item["url"]
        for item in raw.get("gallery") or []
        if item.get("url") and item.get("type", "IMAGE") == "IMAGE"
    ]
    category = raw.get("category")
    product_id = raw.get("productId", raw.get("id"))
    if product_id is None:
        raise KeyError("productId")

    return ProductData(
        external_id=str(product_id),
        external_category_id=str(category["id"]) if category else None,
        category_name=category["name"] if category else None,
        name=raw["name"],
        image_url=images[0] if images else None,
        source_url=PRODUCT_URL.format(
            product_id=product_id, store_code=raw["storeCode"]
        ),
        current_price_kopecks=raw.get("price"),
        previous_price_kopecks=promotion.get("oldPrice") if has_discount else None,
        discount_percent=Decimal(discount) if has_discount else Decimal(0),
        in_stock=False
        if raw.get("isMissing") is True
        else (quantity > 0 if quantity is not None else None),
        quantity=Decimal(str(quantity)) if quantity is not None and quantity >= 0 else None,
        loyalty_card=loyalty_card,
    )


def parse_point_offer(raw: object, *, store_code: str, product_id: str) -> ProductData | None:
    """Проверяет, что ответ относится к запрошенному товару и точке."""
    if not isinstance(raw, dict) or str(raw.get("storeCode")) != store_code:
        return None
    item = parse_product(raw)
    if item.external_id != product_id or item.in_stock is None:
        return None
    return item
