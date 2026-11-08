"""Создание уведомлений о скидках по правилам отслеживания."""

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Product, ProductOffer, StoreLocation
from app.database import utc_now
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


async def create_offer_notifications(
    db: AsyncSession,
    store_name: str,
    observations: list[tuple[Product, ProductOffer, StoreLocation, bool]],
) -> int:
    """Объединяет проверенные точки товара в одно уведомление на пользователя."""
    changed = {
        product.id: product
        for product, offer, _, updated in observations
        if updated
        and offer.in_stock is True
        and offer.current_price_kopecks is not None
    }
    if not changed:
        return 0

    rules = (
        await db.scalars(
            select(TrackingRule)
            .where(
                TrackingRule.is_active,
                or_(
                    TrackingRule.product_id.in_(changed),
                    TrackingRule.category_id.in_(
                        {product.category_id for product in changed.values()}
                    ),
                ),
            )
            .order_by(TrackingRule.product_id.is_(None), TrackingRule.id)
        )
    ).all()
    by_target = defaultdict(list)
    for rule in rules:
        if rule.product_id is not None:
            by_target["product", rule.product_id].append(rule)
        else:
            by_target["category", rule.category_id].append(rule)

    by_product = defaultdict(list)
    for product, offer, location, updated in observations:
        if (
            product.id in changed
            and offer.in_stock is True
            and offer.current_price_kopecks is not None
        ):
            by_product[product.id].append((offer, location, updated))

    count = 0
    for product_id, product in changed.items():
        notified = set()
        matching_rules = (
            by_target["product", product_id]
            + by_target["category", product.category_id]
        )
        for rule in matching_rules:
            if rule.user_id in notified:
                continue
            matches = [
                (offer, location, updated)
                for offer, location, updated in by_product[product_id]
                if rule_matches(rule, offer.discount_percent)
            ]
            if any(updated for _, _, updated in matches):
                db.add(
                    build_offer_notification(
                        product,
                        store_name,
                        rule.user_id,
                        rule.id,
                        [(offer, location) for offer, location, _ in matches],
                    )
                )
                notified.add(rule.user_id)
                count += 1
    return count
