"""Проверка каталога новой сети без изменения базы и запуска ботов."""

import argparse
import asyncio
from contextlib import aclosing

import httpx

from app.catalog.adapters.registry import ADAPTERS
from app.catalog.adapters.schemas import ProductData
from app.catalog.import_stores import STORE_CODES


async def confirmed_product(code: str, location: str, category: str | None = None) -> ProductData:
    """Сравниваем цену и единицу измерения в выдаче и отдельной карточке."""
    adapter = ADAPTERS[code]
    categories = [category] if category else None
    async with aclosing(adapter.request(location, categories=categories, max_pages=1)) as pages:
        page = await anext(pages, [])
    product = next((p for p in page if p.in_stock and p.current_price_kopecks), None)
    if product is None:
        raise ValueError("На первой странице нет подтверждённых цен в наличии")
    detail = await adapter.fetch_product(location, product.external_id)
    if detail is None or detail.external_id != product.external_id or not detail.in_stock:
        raise ValueError("Отдельная карточка не подтвердила товар в этой точке")
    if (product.current_price_kopecks, product.price_unit, product.loyalty_card) != (
        detail.current_price_kopecks, detail.price_unit, detail.loyalty_card
    ):
        raise ValueError("Цена, единица измерения или условие по карте различаются")
    return detail


async def check_store(code: str, location: str, category: str | None = None) -> None:
    product = await confirmed_product(code, location, category)
    print(f"{code}, точка {location}. {product.name} — {product.current_price_kopecks / 100:.2f} ₽")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, choices=sorted(STORE_CODES))
    parser.add_argument("--location", required=True, help="Внешний ID точки")
    parser.add_argument("--category", help="Внешний ID категории")
    args = parser.parse_args()
    try:
        async with asyncio.timeout(60):
            await check_store(args.store, args.location, args.category)
    except httpx.HTTPStatusError as exc:
        raise SystemExit(f"{args.store}: HTTP {exc.response.status_code}") from exc
    except (httpx.RequestError, ValueError, TimeoutError) as exc:
        raise SystemExit(f"{args.store}: {type(exc).__name__} {exc}") from exc


if __name__ == "__main__":
    asyncio.run(main())
