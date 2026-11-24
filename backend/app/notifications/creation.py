"""Создание уведомлений о скидках по правилам отслеживания."""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.catalog.models import Product, ProductOffer, StoreLocation
from app.database import utc_now
from app.favorites.models import FavoriteLocation
from app.notifications.models import Notification
from app.notifications.schemas import NotificationCreate
from app.tracking.models import TrackingRule


def rule_matches(rule: TrackingRule, discount: Decimal | None) -> bool:
    """Скидка подходит под порог правила. Порог всегда больше 0."""
    return discount is not None and discount >= rule.min_discount_percent


def build_offer_notification(
    product: Product,
    store_name: str,
    user_id: int,
    rule_id: int,
    offers: list[tuple[ProductOffer, StoreLocation]],
) -> Notification:
    """Сохраняет подтверждённые адреса и цены для одной отправки."""
    offers = sorted(
        offers, key=lambda item: (item[0].current_price_kopecks, item[1].id)
    )
    best_offer = offers[0][0]
    data = NotificationCreate(
        user_id=user_id,
        rule_id=rule_id,
        product_id=product.id,
        product_name=product.name,
        store_name=store_name,
        price_kopecks=best_offer.current_price_kopecks,
        previous_price_kopecks=best_offer.previous_price_kopecks,
        discount_percent=max(offer.discount_percent for offer, _ in offers),
    )
    return Notification(
        **data.model_dump(),
        city_id=offers[0][1].city_id,
        next_attempt_at=utc_now(),
        offers=[
            {
                "location_id": location.id,
                "address": location.address,
                "price_kopecks": offer.current_price_kopecks,
                "previous_price_kopecks": offer.previous_price_kopecks,
                "discount_percent": str(offer.discount_percent),
            }
            for offer, location in offers
        ],
    )


async def _load_notification_state(db: AsyncSession, products: dict, city_id: int):
    """Загружает правила, историю отправок и избранные адреса пользователей."""
    rules = (
        await db.scalars(
            select(TrackingRule)
            .join(User, User.id == TrackingRule.user_id)
            .where(
                TrackingRule.is_active,
                User.onboarding_completed.is_(True),
                User.city_id == city_id,
                or_(
                    TrackingRule.product_id.in_(products),
                    TrackingRule.category_id.in_(
                        {product.app_category_id for product in products.values()}
                    ),
                ),
            )
            .order_by(TrackingRule.product_id.is_(None), TrackingRule.id)
        )
    ).all()
    previous = {
        (user_id, product_id): created_at
        for user_id, product_id, created_at in await db.execute(
            select(
                Notification.user_id,
                Notification.product_id,
                func.max(Notification.created_at),
            )
            .where(
                Notification.city_id == city_id,
                Notification.user_id.in_({rule.user_id for rule in rules}),
                Notification.product_id.in_(products),
            )
            .group_by(Notification.user_id, Notification.product_id)
        )
    }
    favorite_locations = {}
    if rules:
        favorite_rows = await db.execute(
            select(FavoriteLocation.user_id, FavoriteLocation.location_id).where(
                FavoriteLocation.user_id.in_({rule.user_id for rule in rules})
            )
        )
        for user_id, location_id in favorite_rows:
            favorite_locations.setdefault(user_id, set()).add(location_id)
    return rules, previous, favorite_locations


def _build_product_notifications(
    product: Product,
    store_name: str,
    matching_rules: list[TrackingRule],
    product_offers: list[tuple[ProductOffer, StoreLocation, datetime | None]],
    favorite_locations: dict[int, set[int]],
    previous: dict[tuple[int, int], datetime | None],
) -> list[Notification]:
    """Создаёт не более одного события на пользователя для товара."""
    notifications = []
    notified = set()
    for rule in matching_rules:
        if rule.user_id in notified:
            continue
        matches = [
            (offer, location, updated)
            for offer, location, updated in product_offers
            if location.id in favorite_locations.get(rule.user_id, set())
            if rule_matches(rule, offer.discount_percent)
        ]
        last_notice = previous.get((rule.user_id, product.id))
        if matches and (
            last_notice is None
            or any(
                changed_at is not None and changed_at > last_notice
                for _, _, changed_at in matches
            )
        ):
            notifications.append(
                build_offer_notification(
                    product,
                    store_name,
                    rule.user_id,
                    rule.id,
                    [(offer, location) for offer, location, _ in matches],
                )
            )
            notified.add(rule.user_id)
    return notifications


async def create_offer_notifications(
    db: AsyncSession,
    store_name: str,
    observations: list[tuple[Product, ProductOffer, StoreLocation, datetime | None]],
    *,
    city_id: int,
) -> int:
    """Объединяет проверенные точки товара в одно уведомление на пользователя."""
    products = {
        product.id: product
        for product, offer, location, _ in observations
        if location.city_id == city_id
        and offer.in_stock is True
        and offer.current_price_kopecks is not None
        and offer.discount_percent is not None
    }
    if not products:
        return 0

    rules, previous, favorite_locations = await _load_notification_state(
        db, products, city_id
    )
    by_target = defaultdict(list)
    for rule in rules:
        if rule.product_id is not None:
            by_target["product", rule.product_id].append(rule)
        else:
            by_target["category", rule.category_id].append(rule)

    by_product = defaultdict(list)
    for product, offer, location, updated in observations:
        if (
            location.city_id == city_id
            and product.id in products
            and offer.in_stock is True
            and offer.current_price_kopecks is not None
        ):
            by_product[product.id].append((offer, location, updated))

    count = 0
    for product_id, product in products.items():
        matching_rules = (
            by_target["product", product_id]
            + by_target["category", product.app_category_id]
        )
        notifications = _build_product_notifications(
            product,
            store_name,
            matching_rules,
            by_product[product_id],
            favorite_locations,
            previous,
        )
        db.add_all(notifications)
        count += len(notifications)
    return count
