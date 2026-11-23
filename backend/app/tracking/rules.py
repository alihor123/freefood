"""Правила отслеживания текущего пользователя."""

import math
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.catalog.models import (
    AppCategory,
    Product,
    ProductOffer,
    Store,
    StoreLocation,
)
from app.catalog.schemas import CategoryRead, StoreRead
from app.catalog.queries import product_summary
from app.config import settings
from app.database import utc_now
from app.favorites.models import FavoriteLocation
from app.notifications.creation import build_offer_notification
from app.tracking.models import TrackingRule
from app.tracking.schemas import (
    TrackingCreate,
    TrackingFilters,
    TrackingListResponse,
    TrackingPatch,
    TrackingRead,
)


def _tracking_read(
    rule: TrackingRule,
    product: Product | None,
    category: AppCategory | None,
    store: Store | None,
) -> TrackingRead:
    """Собирает правило с фактическим магазином товара."""
    return TrackingRead(
        id=rule.id,
        store_id=store.id if store is not None else None,
        store=StoreRead.model_validate(store) if store is not None else None,
        product_id=rule.product_id,
        category_id=rule.category_id,
        min_discount_percent=rule.min_discount_percent,
        is_active=rule.is_active,
        created_at=rule.created_at,
        product=product_summary(product) if product is not None else None,
        category=(
            CategoryRead(id=category.id, code=category.code, name=category.name)
            if category is not None
            else None
        ),
    )


def _rules_with_targets(user_id: int):
    """Правила пользователя вместе с целью одним запросом, без запроса на строку."""
    return (
        select(TrackingRule, Product, AppCategory, Store)
        .outerjoin(Product, Product.id == TrackingRule.product_id)
        .outerjoin(AppCategory, AppCategory.id == TrackingRule.category_id)
        .outerjoin(Store, Store.id == Product.store_id)
        .where(TrackingRule.user_id == user_id)
    )


async def _get_rule_with_target(
    tracking_id: int, user_id: int, db: AsyncSession
) -> tuple[TrackingRule, Product | None, AppCategory | None, Store | None]:
    """Чужое и несуществующее правило неотличимы для клиента, обоим нужен 404."""
    row = (
        await db.execute(
            _rules_with_targets(user_id).where(TrackingRule.id == tracking_id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Правило не найдено")
    rule, product, category, store = row
    return rule, product, category, store


async def list_rules(
    filters: TrackingFilters, user_id: int, db: AsyncSession
) -> TrackingListResponse:
    """Возвращает страницу правил с товарами и общими категориями."""
    total = await db.scalar(
        select(func.count(TrackingRule.id)).where(TrackingRule.user_id == user_id)
    )
    rows = (
        await db.execute(
            _rules_with_targets(user_id)
            .order_by(TrackingRule.created_at.desc(), TrackingRule.id.desc())
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
    ).all()
    return TrackingListResponse(
        items=[_tracking_read(*row) for row in rows],
        total=total,
        page=filters.page,
        page_size=filters.page_size,
        pages=math.ceil(total / filters.page_size),
    )


async def get_rule(tracking_id: int, user_id: int, db: AsyncSession) -> TrackingRead:
    """Возвращает одно правило текущего пользователя."""
    return _tracking_read(*await _get_rule_with_target(tracking_id, user_id, db))


async def create_rule(
    payload: TrackingCreate, user_id: int, db: AsyncSession
) -> TrackingRead:
    """Создаёт правило на существующий товар или категорию.

    Если скидка товара уже подходит под порог, сразу создаётся уведомление:
    иначе пользователь узнал бы о ней только после следующего изменения.
    Правило категории при создании молчит, чтобы не прислать сотню сообщений.
    """
    product = category = store = None
    if payload.product_id is not None:
        product = await db.get(Product, payload.product_id)
        if product is None:
            raise HTTPException(status_code=404, detail="Товар не найден")
        store = await db.get(Store, product.store_id)
    else:
        category = await db.get(AppCategory, payload.category_id)
        if category is None:
            raise HTTPException(status_code=404, detail="Категория не найдена")

    rule = TrackingRule(user_id=user_id, **payload.model_dump())
    db.add(rule)
    try:
        await db.flush()
    except IntegrityError:
        # Уникальность пары пользователь и цель проверяет БД.
        await db.rollback()
        raise HTTPException(
            status_code=409, detail="Отслеживание этой цели уже существует"
        ) from None

    if product is not None and rule.is_active:
        confirmed_offers = (
            await db.execute(
                select(ProductOffer, StoreLocation)
                .join(StoreLocation, StoreLocation.id == ProductOffer.location_id)
                .join(
                    FavoriteLocation,
                    (FavoriteLocation.location_id == StoreLocation.id)
                    & (FavoriteLocation.user_id == user_id),
                )
                .where(
                    ProductOffer.product_id == product.id,
                    ProductOffer.in_stock.is_(True),
                    ProductOffer.current_price_kopecks.is_not(None),
                    ProductOffer.discount_percent.is_not(None),
                    ProductOffer.discount_percent >= rule.min_discount_percent,
                    ProductOffer.last_checked
                    >= utc_now()
                    - timedelta(hours=settings.tracked_offer_max_age_hours),
                    StoreLocation.city_id
                    == select(User.city_id).where(User.id == user_id).scalar_subquery(),
                    StoreLocation.is_active,
                )
                .order_by(StoreLocation.id)
            )
        ).all()
        if confirmed_offers:
            store = await db.get(Store, product.store_id)
            db.add(
                build_offer_notification(
                    product, store.name, user_id, rule.id, confirmed_offers
                )
            )
    await db.commit()
    # Значения из БД, а не из запроса: порог возвращается в едином формате.
    await db.refresh(rule)
    return _tracking_read(rule, product, category, store)


async def update_rule(
    tracking_id: int, payload: TrackingPatch, user_id: int, db: AsyncSession
) -> TrackingRead:
    """Меняет порог или активность, цель правила не меняется."""
    rule, product, category, store = await _get_rule_with_target(tracking_id, user_id, db)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)
    await db.commit()
    await db.refresh(rule)
    return _tracking_read(rule, product, category, store)


async def delete_rule(tracking_id: int, user_id: int, db: AsyncSession) -> None:
    """Удаляет правило, сохраняя историю ранее созданных уведомлений."""
    rule, _, _, _ = await _get_rule_with_target(tracking_id, user_id, db)
    await db.delete(rule)
    await db.commit()
