"""Каталог Ленты и Монетки через Integration API."""

from collections import OrderedDict
from collections.abc import AsyncIterator
from decimal import Decimal
from urllib.parse import quote

import httpx

from app.catalog.adapters.schemas import ProductData

BASE_URL = "https://integration.api.lenta.com"
PAGE_SIZE = 150
MAX_TOTAL = 1_000
PRODUCT_URL = "https://lenta.com/product/{slug}/"
PROMOTION_ROOT_NAMES = {
    "праздничный стол",
    "новый год",
    "мурррчание и польза",
    "сейчас сезон",
    "особенно выгодно",
    "новинки",
    "только в ленте",
    "мир азии",
}


class CatalogAdapter:
    """Общий API двух витрин с различными retailBrand и каналами."""

    def __init__(self, retail_brand: str, default_channel: str):
        self.retail_brand = retail_brand
        self.default_channel = default_channel
        self._page_counts: OrderedDict[tuple[str, str, str], int] = OrderedDict()

    def category_page_count(self, store_code: str, category_id: str) -> int | None:
        """Возвращает число страниц последнего полного обхода категории."""
        key = (store_code, self.default_channel, str(category_id))
        value = self._page_counts.get(key)
        if value is not None:
            self._page_counts.move_to_end(key)
        return value

    def _remember_page_count(self, store_code: str, category_id: str, count: int) -> None:
        key = (store_code, self.default_channel, str(category_id))
        self._page_counts[key] = count
        self._page_counts.move_to_end(key)
        while len(self._page_counts) > 2_000:
            self._page_counts.popitem(last=False)

    def _params(self, store_code: str, channel: str, **extra) -> dict:
        return {
            "stores": store_code,
            "channel": channel,
            "retailBrand": self.retail_brand,
            **extra,
        }

    async def _get(self, client: httpx.AsyncClient, path: str, params: dict) -> dict:
        response = await client.get(path, params=params)
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("API вернул ответ неожиданного формата")
        return result

    async def _categories(self, client: httpx.AsyncClient, store_code: str, channel: str) -> list[dict]:
        result = await self._get(client, "/catalog/v1/categories", self._params(store_code, channel))
        categories = result.get("categories")
        if not isinstance(categories, list) or not categories:
            raise ValueError("API вернул пустое или неполное дерево категорий")
        return categories

    async def _category_pages(
        self,
        client: httpx.AsyncClient,
        store_code: str,
        channel: str,
        category: dict,
        children_by_parent: dict[str, list[dict]],
        max_pages: int | None,
        max_pages_per_category: int | None,
        page_counter: list[int],
        ancestors: frozenset[str] = frozenset(),
    ) -> AsyncIterator[list[ProductData]]:
        category_id = str(category["id"])
        if category_id in ancestors:
            raise ValueError(f"В дереве API обнаружен цикл у категории {category_id}")
        result = await self._get(
            client,
            "/catalog/v1/items",
            self._params(store_code, channel, categoryId=category_id, limit=PAGE_SIZE, offset=0),
        )
        total = result.get("total")
        raw_items = result.get("items")
        if not isinstance(total, int) or total < 0 or not isinstance(raw_items, list):
            raise ValueError(f"API вернул неполную выдачу категории {category_id}")
        if total == 0:
            return

        children = children_by_parent.get(category_id, [])
        if total >= MAX_TOTAL:
            if not children:
                raise ValueError(f"Категория {category_id} достигла лимита API и не имеет подкатегорий")
            next_ancestors = ancestors | {category_id}
            for child in children:
                async for page in self._category_pages(
                    client,
                    store_code,
                    channel,
                    child,
                    children_by_parent,
                    max_pages,
                    max_pages_per_category,
                    page_counter,
                    next_ancestors,
                ):
                    yield page
                    if max_pages is not None and page_counter[0] >= max_pages:
                        return
            return

        expected_total = total
        offset = 0
        page_count = 0
        category_seen: set[str] = set()
        while True:
            if not raw_items or len(raw_items) != min(PAGE_SIZE, expected_total - offset):
                raise ValueError(f"API вернул неполную страницу категории {category_id}")
            products = [
                parse_product(item, category_id, category.get("name"), store_code=store_code)
                for item in raw_items
            ]
            identifiers = [item.external_id for item in products]
            if len(set(identifiers)) != len(identifiers) or category_seen.intersection(identifiers):
                raise ValueError(f"API повторил товары в категории {category_id}")
            category_seen.update(identifiers)
            offset += len(raw_items)
            page_count += 1
            page_counter[0] += 1
            yield products
            if offset >= expected_total:
                self._remember_page_count(store_code, category_id, page_count)
                return
            if max_pages is not None and page_counter[0] >= max_pages:
                return
            if max_pages_per_category is not None and page_count >= max_pages_per_category:
                return

            result = await self._get(
                client,
                "/catalog/v1/items",
                self._params(
                    store_code,
                    channel,
                    categoryId=category_id,
                    limit=PAGE_SIZE,
                    offset=offset,
                ),
            )
            raw_items = result.get("items")
            total = result.get("total")
            if total != expected_total or not isinstance(raw_items, list):
                raise ValueError(f"Счётчик категории {category_id} изменился во время обхода")

    async def request(
        self,
        store_code: str,
        *,
        categories: list[str] | None = None,
        store_type: str = "1",
        max_pages: int | None = None,
        max_pages_per_category: int | None = None,
        proxy: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AsyncIterator[list[ProductData]]:
        """Отдаёт полный каталог страницами; лимитированные категории делит."""
        del store_type  # Integration API выбирает магазин по stores.
        channel = self.default_channel
        seen: set[str] = set()
        yielded = False
        page_counter = [0]
        async with httpx.AsyncClient(
            base_url=BASE_URL, timeout=30, proxy=proxy, transport=transport
        ) as client:
            tree = await self._categories(client, store_code, channel)
            by_id = {str(item["id"]): item for item in tree if item.get("id") is not None}
            children_by_parent: dict[str, list[dict]] = {}
            for item in tree:
                if item.get("id") is not None:
                    children_by_parent.setdefault(str(item.get("parentId")), []).append(item)
            if categories is None:
                selected = [
                    item for item in tree
                    if str(item.get("parentId")) == "0"
                    and str(item.get("name", "")).casefold() not in PROMOTION_ROOT_NAMES
                ]
            else:
                selected = [by_id[str(value)] for value in categories if str(value) in by_id]
                # В одной точке может не быть части категорий сети.
                # Если выбрана вся группа, её дочерние разделы уже войдут в обход.
                requested = {str(item["id"]) for item in selected}
                selected = [item for item in selected if str(item.get("parentId")) not in requested]
            if not selected:
                raise ValueError("API не вернул подходящих корневых категорий")

            root_names = {}
            for key, node in by_id.items():
                visited = set()
                while str(node.get("parentId")) in by_id:
                    if node["id"] in visited:
                        raise ValueError("В дереве API обнаружен цикл")
                    visited.add(node["id"])
                    node = by_id[str(node["parentId"])]
                root_names[key] = node.get("name")

            # При делении больших разделов сохраняем родительскую группу даже
            # при повторном запросе отдельной подкатегории из отслеживаний.
            for category in selected:
                async for page in self._category_pages(
                    client,
                    store_code,
                    channel,
                    category,
                    children_by_parent,
                    max_pages,
                    max_pages_per_category,
                    page_counter,
                ):
                    unique = [item for item in page if item.external_id not in seen]
                    seen.update(item.external_id for item in unique)
                    for item in unique:
                        if self.retail_brand == "mntk":
                            item.source_url = None
                        item.root_category_name = root_names.get(item.external_category_id)
                    if unique:
                        yielded = True
                        yield unique
                    if max_pages is not None and page_counter[0] >= max_pages:
                        return
            if not yielded:
                raise ValueError("Каталог вернул подозрительно пустую выдачу")

    async def fetch_product(
        self,
        store_code: str,
        external_id: str,
        *,
        store_type: str = "1",
        proxy: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ProductData | None:
        """Получает карточку товара для одной точки."""
        del store_type
        async with httpx.AsyncClient(
            base_url=BASE_URL, timeout=30, proxy=proxy, transport=transport
        ) as client:
            response = await client.get(
                f"/catalog/v1/items/{quote(external_id, safe='')}",
                params=self._params(store_code, self.default_channel),
            )
            # У Монетки даже весь каталог точки может возвращать 404.
            # Пропускаем такую проверку, чтобы не стереть последнюю цену.
            if response.status_code == 404 and self.retail_brand != "mntk":
                return None
            response.raise_for_status()
            raw = response.json()
            if not isinstance(raw, dict):
                raise ValueError("API вернул неполную карточку товара")
            if str(raw.get("id")) != external_id or str(raw.get("storeId")) != store_code:
                raise ValueError("API вернул товар для другой точки или другой ID")
            item = parse_product(
                raw,
                str(raw.get("categoryId")) if raw.get("categoryId") is not None else None,
                None,
                store_code=store_code,
            )
            if self.retail_brand == "mntk":
                item.source_url = None
            return item


def parse_product(
    raw: dict,
    category_id: str | None = None,
    category_name: str | None = None,
    *,
    store_code: str | None = None,
) -> ProductData:
    """Переводит карточку витрины в схему приложения."""
    product_id = raw.get("id")
    name = raw.get("name")
    prices = raw.get("prices")
    if product_id is None or not isinstance(name, str) or not name.strip() or not isinstance(prices, dict):
        raise ValueError("В карточке товара отсутствуют ID, название или цена")
    if store_code is not None and str(raw.get("storeId")) != store_code:
        raise ValueError("API вернул товар для другой точки")
    price = prices.get("cost", prices.get("price"))
    if not isinstance(price, int) or price < 0:
        raise ValueError(f"У товара {product_id} некорректная цена")
    regular = prices.get("costRegular", prices.get("priceRegular"))
    previous_price = regular if isinstance(regular, int) and regular > price else None
    discount = prices.get("discountPercentage")
    # В ответе отдельной карточки процента часто нет, хотя обе цены указаны.
    if discount is None and previous_price and prices.get("isPromoactionPrice"):
        discount = round(100 * (previous_price - price) / previous_price)
    # Карточка может не содержать isWeight. Тогда сверяем цену порции с ценой килограмма.
    grams = (raw.get("weight") or {}).get("net")
    portion = prices.get("price")
    weighted = raw.get("isWeight") is True or (
        isinstance(grams, (int, float)) and grams > 0
        and isinstance(portion, int) and price != portion
        and abs(price * grams / 1000 - portion) <= 1
    )
    count = raw.get("count")
    quantity = Decimal(str(count)) if count is not None else None
    images = raw.get("images") or []
    image_url = next(
        (
            image.get("pathMedium") or image.get("pathOriginal")
            for image in images
            if isinstance(image, dict) and (image.get("pathMedium") or image.get("pathOriginal"))
        ),
        None,
    )
    slug = raw.get("slug")
    return ProductData(
        external_id=str(product_id),
        external_category_id=category_id or (str(raw["categoryId"]) if raw.get("categoryId") is not None else None),
        category_name=category_name,
        name=name.strip(),
        image_url=image_url,
        source_url=PRODUCT_URL.format(slug=quote(str(slug), safe="")) if slug else None,
        current_price_kopecks=price,
        previous_price_kopecks=previous_price,
        discount_percent=Decimal(str(discount)) if discount is not None else None,
        in_stock=quantity > 0 if quantity is not None else None,
        quantity=None if weighted else quantity,
        loyalty_card=bool(prices.get("isLoyaltyCardPrice")),
        price_unit="кг" if weighted else None,
    )


lenta = CatalogAdapter("lo", "locc")
monetka = CatalogAdapter("mntk", "lo")
