"""Обновление локального каталога из источника и создание уведомлений."""

import logging
from datetime import datetime
from decimal import Decimal

from pydantic import ValidationError
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.adapters import magnit
from app.catalog.adapters.schemas import ProductData
from app.catalog.models import Category, Product, Store
from app.database import AsyncSessionLocal, utc_now
from app.notifications.service import create_discount_notifications


logger = logging.getLogger(__name__)

STORE_CODE = "magnit"


async def _categories_by_external_id(
    db: AsyncSession, store_id: int, items: list[ProductData]
) -> dict[str, Category]:
    """Находит категории пачки и создаёт новые, название берётся из источника."""
    names = {
        item.external_category_id: item.category_name
        for item in items
        if item.external_category_id is not None
    }
    categories = {
        category.external_id: category
        for category in await db.scalars(
            select(Category).where(
                Category.store_id == store_id, Category.external_id.in_(names)
            )
        )
    }
    for external_id, name in names.items():
        category = categories.get(external_id)
        if category is None:
            category = Category(
                store_id=store_id, external_id=external_id, name=name or external_id
            )
            db.add(category)
            categories[external_id] = category
        elif name is not None:
            category.name = name
    await db.flush()
    return categories


async def save_batch(
    db: AsyncSession, store: Store, items: list[ProductData], checked_at: datetime
) -> tuple[int, int]:
    """Сохраняет пачку товаров и события по ним одной транзакцией.

    Возвращает число товаров с изменившимся процентом скидки и число событий.
    Новый товар считается изменением со «скидки не было» на текущую.
    """
    categories = await _categories_by_external_id(db, store.id, items)
    existing = {
        product.external_id: product
        for product in await db.scalars(
            select(Product).where(
                Product.store_id == store.id,
                Product.external_id.in_([item.external_id for item in items]),
            )
        )
    }

    changed = []
    for item in items:
        product = existing.get(item.external_id)
        if product is None:
            product = Product(store_id=store.id, external_id=item.external_id)
            db.add(product)
            old_discount = None
        else:
            old_discount = product.discount_percent

        category = categories.get(item.external_category_id)
        product.category_id = category.id if category is not None else None
        product.name = item.name
        product.description = item.description
        product.image_url = item.image_url
        product.source_url = item.source_url
        product.current_price_kopecks = item.current_price_kopecks
        product.previous_price_kopecks = item.previous_price_kopecks
        product.discount_percent = (
            item.discount_percent.quantize(Decimal("0.01"))
            if item.discount_percent is not None
            else None
        )
        product.in_stock = item.in_stock
        product.last_checked = checked_at
        if product.discount_percent != old_discount:
            changed.append(product)

    await db.flush()
    created = await create_discount_notifications(db, changed, store.name)
    await db.commit()
    return len(changed), created


async def _mark_missing_out_of_stock(store_id: int, started_at: datetime) -> int:
    """Товары, которых не было в полном обходе, больше не продаются в магазине."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            update(Product)
            .where(
                Product.store_id == store_id,
                or_(Product.last_checked < started_at, Product.last_checked.is_(None)),
                Product.in_stock.is_not(False),
            )
            .values(in_stock=False)
        )
        await db.commit()
    return result.rowcount or 0


async def update_catalog() -> None:
    """Полный обход Магнита. Запускается планировщиком.

    Каждая страница сохраняется отдельно, HTTP-запрос не держит транзакцию.
    При ошибке источника сохранённые страницы остаются, а пропавшие товары
    не помечаются: без полного обхода нельзя сказать, что товара нет.
    """
    started_at = utc_now()
    async with AsyncSessionLocal() as db:
        store = await db.scalar(select(Store).where(Store.code == STORE_CODE))
    if store is None or not store.is_active:
        logger.info("Обновление каталога пропущено: сеть %s неактивна", STORE_CODE)
        return

    products = changed = notifications = skipped = 0
    try:
        async for page in magnit.request():
            items = []
            for raw in page:
                try:
                    items.append(magnit.parse_product(raw))
                except (KeyError, TypeError, ValidationError) as exc:
                    skipped += 1
                    logger.warning(
                        "Магнит: карточка %s пропущена: %s", raw.get("productId"), exc
                    )
            if not items:
                continue
            async with AsyncSessionLocal() as db:
                batch_changed, batch_notifications = await save_batch(
                    db, store, items, utc_now()
                )
            products += len(items)
            changed += batch_changed
            notifications += batch_notifications
    except Exception:
        logger.exception(
            "Обновление каталога прервано, сохранено товаров %s, событий %s",
            products,
            notifications,
        )
        return

    missing = await _mark_missing_out_of_stock(store.id, started_at)
    logger.info(
        "Каталог обновлён: товаров %s, изменилась скидка %s, событий %s, "
        "пропущено карточек %s, закончилось %s",
        products,
        changed,
        notifications,
        skipped,
        missing,
    )
