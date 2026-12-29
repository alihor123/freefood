"""Создание уведомлений о скидках по правилам отслеживания."""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.catalog.models import Product, ProductOffer, StoreLocation
from app.database import utc_now
from app.favorites.models import FavoriteLocation
from app.notifications.models import Notification, NotificationOfferState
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
        discount_percent=best_offer.discount_percent,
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
                "loyalty_card": offer.loyalty_card,
                "price_unit": offer.price_unit,
            }
            for offer, location in offers
        ],
    )


async def _load_notification_state(db: AsyncSession, products: dict, city_id: int):
    """Загружает правила, цены предложений и избранные адреса."""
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
    states = {}
    if rules:
        state_rows = await db.scalars(
            select(NotificationOfferState).where(
                NotificationOfferState.user_id.in_({rule.user_id for rule in rules}),
                NotificationOfferState.product_id.in_(products),
            )
        )
        states = {
            (state.user_id, state.product_id, state.location_id): state
            for state in state_rows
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
    return rules, states, favorite_locations


async def _build_product_notifications(
    product: Product,
    store_name: str,
    matching_rules: list[TrackingRule],
    product_offers: list[tuple[ProductOffer, StoreLocation, datetime | None]],
    favorite_locations: dict[int, set[int]],
    states: dict[tuple[int, int, int], NotificationOfferState],
    db: AsyncSession,
) -> list[Notification]:
    """Создаёт не более одного события на пользователя для товара."""
    notifications = []
    rules_by_user = defaultdict(list)
    for rule in matching_rules:
        rules_by_user[rule.user_id].append(rule)

    for user_id, user_rules in rules_by_user.items():
        favorite_ids = favorite_locations.get(user_id, set())
        matches = []
        selected_rule = None
        has_event = False
        for offer, location, _ in product_offers:
            # Пропуск магазина или отсутствие товара не доказывают конец акции.
            if location.id not in favorite_ids or offer.in_stock is not True:
                continue
            if not offer.current_price_kopecks:
                continue
            key = (user_id, product.id, location.id)
            state = states.get(key)
            rule = next((r for r in user_rules if rule_matches(r, offer.discount_percent)), None)
            if rule is None:
                if state is not None:
                    await db.delete(state)
                    states.pop(key)
                continue
            matches.append((offer, location))
            if selected_rule is None or rule.product_id is not None:
                selected_rule = rule
            if state is None:
                has_event = True
                state = NotificationOfferState(
                    user_id=user_id,
                    product_id=product.id,
                    location_id=location.id,
                    price_kopecks=offer.current_price_kopecks,
                    discount_percent=offer.discount_percent,
                )
                db.add(state)
                states[key] = state
                continue
            if offer.discount_percent > state.discount_percent or (
                offer.discount_percent == state.discount_percent
                and offer.current_price_kopecks < state.price_kopecks
            ):
                has_event = True
            state.price_kopecks = offer.current_price_kopecks
            state.discount_percent = offer.discount_percent
        if has_event and selected_rule is not None:
            notifications.append(
                build_offer_notification(
                    product,
                    store_name,
                    user_id,
                    selected_rule.id,
                    matches,
                )
            )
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
        and offer.current_price_kopecks > 0
    }
    if not products:
        return 0

    rules, states, favorite_locations = await _load_notification_state(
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
            and offer.current_price_kopecks > 0
        ):
            by_product[product.id].append((offer, location, updated))

    count = 0
    for product_id, product in products.items():
        matching_rules = (
            by_target["product", product_id]
            + by_target["category", product.app_category_id]
        )
        notifications = await _build_product_notifications(
            product,
            store_name,
            matching_rules,
            by_product[product_id],
            favorite_locations,
            states,
            db,
        )
        db.add_all(notifications)
        count += len(notifications)
    return count
