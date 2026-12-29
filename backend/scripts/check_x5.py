# /// script
# requires-python = ">=3.13,<3.14"
# dependencies = [
#     "pyaterochka-api==0.2.2", "perekrestok-api==0.2.2",
#     "human-requests[autotest]==0.2.2", "camoufox==0.5.11", "selectolax==0.4.13",
#     "httpx>=0.28,<1", "pydantic>=2,<3",
# ]
# ///
"""Разовая проверка публичного каталога через клиенты X5 без БД и запуска ботов."""

import argparse
import asyncio
import json
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from unittest.mock import AsyncMock, patch

from camoufox.async_api import AsyncCamoufox
from human_requests import HumanContext, HumanPage
from perekrestok_api import PerekrestokAPI
from perekrestok_api.abstraction import CatalogFeedFilter
from playwright.async_api import Locator, Page
from pyaterochka_api import PyaterochkaAPI

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.catalog.adapters import perekrestok, pyaterochka  # noqa: E402


original_goto = Page.goto


async def open_guest_page(page, url, **kwargs):
    # В этих версиях библиотек браузер иногда возвращает обычную Page
    # без методов cookies и fetch. Применяем штатные обёртки клиента.
    if not isinstance(page, HumanPage):
        HumanContext.replace(page.context)
        HumanPage.replace(page)
    response = await original_goto(page, url, **kwargs)
    if response is None or not response.ok:
        raise RuntimeError(f"Гостевая страница недоступна: {response.status if response else 'нет ответа'}")
    return response


def decode(response):
    if response.status_code != 200:
        raise RuntimeError(f"Каталог вернул HTTP {response.status_code}")
    return json.loads(response.raw)


async def check_pyaterochka(api, location, category):
    tree = decode(await api.Catalog.tree(location))
    section = next((c for c in tree if str(c["id"]) == category), None)
    if not section:
        raise ValueError("Раздел не найден в этой точке")
    data = decode(await api.Catalog.products_list(category, location, limit=499))
    products = [
        pyaterochka.parse_product(row, store_code=location, category=section)
        for row in data["products"]
    ]
    product = choose_product(products)
    raw = decode(await api.Catalog.Product.info(location, int(product.external_id)))
    return products, product, pyaterochka.parse_product(raw, store_code=location)


async def check_perekrestok(api, location, category):
    result = decode(await api.Geolocation.Selection.shop_point(int(location)))
    shop = result["content"]["shop"]
    if str(shop["id"]) != location or not shop.get("sapId"):
        raise ValueError("Выбран другой магазин")
    print(shop["address"], shop["sapId"])
    filters = CatalogFeedFilter()
    filters.CATEGORY_ID = int(category)
    content = decode(await api.Catalog.feed(filters, limit=100))["content"]
    if content.get("sapId") != shop["sapId"]:
        raise ValueError("Каталог другой точки")
    products = [perekrestok.parse_product(x) for x in content["items"]]
    product = choose_product(products)
    raw = decode(await api.Catalog.Product.info(product.external_id))["content"]
    return products, product, perekrestok.parse_product(raw)


def choose_product(products):
    available = [p for p in products if p.in_stock and p.current_price_kopecks]
    if not available:
        raise ValueError("Нет подтверждённых цен")
    return next((p for p in available if p.discount_percent), available[0])


async def run(store, location, category):
    if store == "pyaterochka":
        client, check = PyaterochkaAPI, check_pyaterochka
    else:
        client, check = PerekrestokAPI, check_perekrestok

    # Изменения действуют только внутри отдельной диагностической команды.
    # Отключаем автоматические клики клиента. При запросе проверки останавливаемся.
    async with AsyncExitStack() as stack:
        # В 0.2.2 close() закрывает браузер, но оставляет драйвер Playwright.
        # Регистрируем его закрытие даже при таймауте на первой странице.
        async def start(manager):
            return await stack.enter_async_context(manager)

        stack.enter_context(patch.object(AsyncCamoufox, "start", start))
        stack.enter_context(patch.object(Page, "goto", open_guest_page))
        stack.enter_context(patch.object(Locator, "click", AsyncMock()))
        async with asyncio.timeout(90):
            async with client(proxy=None, headless=True, timeout_ms=25000) as api:
                products, product, detail = await check(api, location, category)

    fields = (
        "external_id", "in_stock", "current_price_kopecks", "previous_price_kopecks",
        "price_unit", "loyalty_card",
    )
    for field in fields:
        if getattr(product, field) != getattr(detail, field):
            raise ValueError(f"Расхождение списка и карточки {product.external_id}: {field}")
    print(f"{store}, точка {location}, товаров на первой странице: {len(products)}")
    print(f"{product.name} — {detail.current_price_kopecks / 100:.2f} ₽")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, choices=["pyaterochka", "perekrestok"])
    parser.add_argument("--location", required=True)
    parser.add_argument("--category", required=True)
    args = parser.parse_args()
    asyncio.run(run(args.store, args.location, args.category))
