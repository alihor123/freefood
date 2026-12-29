"""Адаптер каталога Пятёрочки через JSON API 5ka.ru."""

from collections import OrderedDict
from collections.abc import AsyncIterator
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import quote

import httpx

from app.catalog.adapters.schemas import ProductData

BASE_URL = "https://5d.5ka.ru/api"
STORE_MODE = "store"
# Верхняя граница клиента pyaterochka-api 0.2.2 не включает 500.
PAGE_SIZE = 499
_CACHE_LIMIT = 2_000
_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "ru-RU,ru;q=0.9",
    "user-agent": "freefood-backend",
}
_category_page_counts: OrderedDict[tuple[str, str], int] = OrderedDict()


def category_page_count(store_code: str, category_id: str) -> int | None:
    """Возвращает число страниц последнего полного обхода категории."""
    key = (store_code, str(category_id))
    value = _category_page_counts.get(key)
    if value is not None:
        _category_page_counts.move_to_end(key)
    return value


def _remember_page_count(store_code: str, category_id: str, pages: int) -> None:
    key = (store_code, category_id)
    _category_page_counts[key] = pages
    _category_page_counts.move_to_end(key)
    while len(_category_page_counts) > _CACHE_LIMIT:
        _category_page_counts.popitem(last=False)


def _items(payload: object, key: str) -> list[dict]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict) and isinstance(payload.get(key), list):
        return [item for item in payload[key] if isinstance(item, dict)]
    raise ValueError(f"Пятёрочка вернула ответ без списка {key}")


def _total(payload: object) -> int | None:
    if not isinstance(payload, dict):
        return None
    for key in ("total", "total_count", "totalCount", "count"):
        value = payload.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    pagination = payload.get("pagination")
    if isinstance(pagination, dict):
        for key in ("total", "total_count", "totalCount", "count"):
            value = pagination.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return value
    return None


def _flatten_categories(items: list[dict]) -> list[dict]:
    result = []
    for item in items:
        if item.get("id") is not None and item.get("name"):
            result.append(item)
        children = item.get("categories") or item.get("children") or []
        if isinstance(children, list):
            result.extend(_flatten_categories([child for child in children if isinstance(child, dict)]))
    return result


def _price_kopecks(value: object) -> int | None:
    if value is None:
        return None
    try:
        price = Decimal(str(value))
    except Exception as exc:
        raise ValueError("Пятёрочка вернула некорректную цену") from exc
    if not price.is_finite() or price < 0:
        raise ValueError("Пятёрочка вернула некорректную цену")
    return int((price * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def parse_product(raw: dict, *, store_code: str, category: dict | None = None) -> ProductData:
    """Преобразует товар каталога в общую модель."""
    product_id = raw.get("plu", raw.get("id"))
    name = raw.get("name", raw.get("title"))
    if product_id is None or not isinstance(name, str) or not name.strip():
        raise ValueError("Пятёрочка вернула карточку без id или названия")

    prices = raw.get("prices") or {}
    if isinstance(prices, list):
        # У карточки отдельная строка для каждой цены, в каталоге приходит словарь.
        prices = {
            row["placement_type"].removesuffix("_primary").removesuffix("_secondary"): row["value"]
            for row in prices if row.get("placement_type") and row.get("value") is not None
        }
    regular = prices.get("regular", prices.get("price"))
    discount = prices.get("discount")
    # В карточке даже цена «от 2 шт.» называется promotional_primary.
    # В списке она вынесена в cpd_promo_price, её тоже не берём за одну штуку.
    if discount is None and not raw.get("promo"):
        discount = prices.get("promotional")
    # В cpd_promo_price встречаются и «1+1», и акции от нескольких штук.
    # До подтверждения условий показываем обычную цену одной единицы.
    card_price = prices.get("loyalty_price")
    if raw.get("loyalty_card") is True and not raw.get("promo"):
        card_price = prices.get("cpd_promo_price", card_price)
    markdown = prices.get("markdown")
    current_price = raw.get("price")
    if current_price is None:
        current_price = card_price if card_price is not None else discount
    if current_price is None:
        current_price = markdown if markdown is not None else regular
    previous_price = raw.get("old_price", raw.get("oldPrice"))
    if previous_price is None and regular is not None and current_price is not None:
        if Decimal(str(regular)) > Decimal(str(current_price)):
            previous_price = regular

    if previous_price is not None and current_price is not None:
        if Decimal(str(previous_price)) <= Decimal(str(current_price)):
            previous_price = None

    image_links = raw.get("image_links") if isinstance(raw.get("image_links"), dict) else {}
    media = raw.get("media") if isinstance(raw.get("media"), dict) else {}
    media_links = media.get("image_links") if isinstance(media.get("image_links"), dict) else {}
    image_url = (image_links.get("normal") or image_links.get("small")
                 or media_links.get("normal") or media_links.get("small")
                 or raw.get("image_link") or raw.get("image_url"))
    if isinstance(image_url, list):
        image_url = image_url[0] if image_url else None

    unit = str(raw.get("unit", raw.get("uom", raw.get("measure", ""))) or "").lower()
    price_unit = "кг" if unit in {"кг", "kg", "килограмм", "килограмма", "кг."} else None
    slug = str(raw.get("slug") or raw.get("url_key") or raw.get("seo_url") or "").strip("/")
    source_url = f"https://5ka.ru/product/{slug}-{product_id}" if slug else f"https://5ka.ru/product/{product_id}"
    category = category or {}
    available = raw.get("is_available")
    # Лимит покупки не равен реальному остатку на полке.
    stock = raw.get("stock_quantity")
    if available is None and stock is not None:
        available = Decimal(str(stock)) > 0
    return ProductData(
        external_id=str(product_id),
        external_category_id=str(category["id"]) if category.get("id") is not None else None,
        category_name=category.get("name") or raw.get("category_name"),
        name=name.strip(),
        image_url=str(image_url) if image_url else None,
        source_url=source_url,
        current_price_kopecks=_price_kopecks(current_price),
        previous_price_kopecks=_price_kopecks(previous_price),
        discount_percent=(
            ((Decimal(str(previous_price)) - Decimal(str(current_price))) * 100 / Decimal(str(previous_price))).quantize(Decimal("0.01"))
            if previous_price is not None and current_price is not None and Decimal(str(previous_price)) > 0
            else Decimal(0)
        ),
        in_stock=available if isinstance(available, bool) else None,
        quantity=Decimal(str(stock)) if stock is not None else None,
        loyalty_card=card_price is not None and current_price == card_price,
        price_unit=price_unit,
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
    """Отдаёт товары по категориям; store_code передаётся как SAP-код."""
    del store_type  # У Пятёрочки режим каталога называется store, не числовым типом.
    async with httpx.AsyncClient(base_url=BASE_URL, headers=_HEADERS, timeout=20, proxy=proxy, transport=transport) as client:
        response = await client.get(
            f"/catalog/v2/stores/{quote(store_code, safe='')}/categories",
            params={"mode": STORE_MODE, "include_subcategories": "1", "include_restrict": "true"},
        )
        response.raise_for_status()
        # Весь раздел уже содержит товары его подразделов. Раскрываем
        # дерево только для поиска конкретных ID из отслеживаний.
        tree = _items(response.json(), "categories")
        if not tree:
            raise ValueError("Пятёрочка вернула пустой список категорий")
        if categories is not None:
            selected = {str(category_id) for category_id in categories}
            tree = [item for item in _flatten_categories(tree) if str(item["id"]) in selected]
        else:
            # Подборка акций повторяет обычные разделы. Сначала сохраняем
            # товар в его основной категории и только потом ищем новые PLU.
            tree.sort(key=lambda item: "выручает" in item["name"].lower())
        if not tree:
            raise ValueError("Пятёрочка не вернула выбранные категории")
        pages = 0
        for category in tree:
            category_id = str(category["id"])
            offset = 0
            category_pages = 0
            seen_pages = set()
            while True:
                response = await client.get(
                    f"/catalog/v2/stores/{quote(store_code, safe='')}/categories/{quote(category_id, safe='')}/products",
                    params={
                        "mode": STORE_MODE,
                        "limit": PAGE_SIZE,
                        "offset": offset,
                        "include_restrict": "true",
                    },
                )
                response.raise_for_status()
                payload = response.json()
                products = _items(payload, "products")
                total = _total(payload)
                signature = tuple(str(item.get("plu", item.get("id", ""))) for item in products)
                if not products:
                    if total == 0 and offset == 0:
                        break
                    if offset == 0:
                        raise ValueError(f"Пятёрочка вернула пустой список товаров категории {category_id}")
                    if total is not None and offset < total:
                        raise ValueError(f"Пятёрочка вернула неполную категорию {category_id}")
                    break
                if signature in seen_pages:
                    raise ValueError(f"Пятёрочка повторила страницу категории {category_id}")
                seen_pages.add(signature)
                if len(products) > PAGE_SIZE:
                    raise ValueError(f"Пятёрочка нарушила размер страницы категории {category_id}")
                page = [parse_product(raw, store_code=store_code, category=category) for raw in products]
                pages += 1
                category_pages += 1
                yield page
                if max_pages is not None and pages >= max_pages:
                    return
                if max_pages_per_category is not None and category_pages >= max_pages_per_category:
                    break
                next_offset = offset + len(products)
                if total is not None:
                    if next_offset >= total:
                        break
                elif len(products) < PAGE_SIZE:
                    break
                if next_offset <= offset:
                    raise ValueError(f"Пятёрочка вернула повторяющийся offset в категории {category_id}")
                offset = next_offset
            if max_pages is None and max_pages_per_category is None:
                _remember_page_count(store_code, category_id, category_pages)


async def fetch_product(
    store_code: str,
    external_id: str,
    *,
    store_type: str = "1",
    proxy: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ProductData | None:
    """Читает карточку PLU для магазина; 404 означает отсутствие товара."""
    del store_type
    async with httpx.AsyncClient(base_url=BASE_URL, headers=_HEADERS, timeout=20, proxy=proxy, transport=transport) as client:
        response = await client.get(
            f"/catalog/v2/stores/{quote(store_code, safe='')}/products/{quote(external_id, safe='')}",
            params={"mode": STORE_MODE, "include_restrict": "true"},
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Пятёрочка вернула некорректную карточку товара")
        product = parse_product(payload, store_code=store_code)
        if product.external_id != external_id:
            raise ValueError("Пятёрочка вернула карточку другого товара")
        return product
