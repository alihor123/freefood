"""Создание уведомлений о скидках по правилам отслеживания."""

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Product
from app.database import utc_now
from app.notifications.models import Notification
from app.notifications.schemas import NotificationCreate
from app.tracking.models import TrackingRule


def rule_matches(rule: TrackingRule, discount: Decimal | None) -> bool:
    """Скидка подходит под порог правила. Порог всегда больше 0."""
    return discount is not None and discount >= rule.min_discount_percent


def build_notification(
    product: Product, store_name: str, user_id: int, rule_id: int
) -> Notification:
    """Событие со снимком товара, готовое к отправке."""
    data = NotificationCreate(
        user_id=user_id,
        rule_id=rule_id,
        product_id=product.id,
        product_name=product.name,
        store_name=store_name,
        price_kopecks=product.current_price_kopecks,
        discount_percent=product.discount_percent,
    )
    return Notification(**data.model_dump(), next_attempt_at=utc_now())


async def create_discount_notifications(
    db: AsyncSession, changed: list[Product], store_name: str
) -> int:
    """Создаёт события для товаров, у которых изменился процент скидки.

    Правила всех товаров пачки читаются одним запросом. Если у пользователя
    подходят и правило товара, и правило его категории, событие одно и
    ссылается на правило товара. Товары должны уже иметь id (после flush).
    """
    if not changed:
        return 0

    product_ids = {product.id for product in changed}
    category_ids = {
        product.category_id for product in changed if product.category_id is not None
    }
    rules = (
        await db.scalars(
            select(TrackingRule).where(
                TrackingRule.is_active,
                or_(
                    TrackingRule.product_id.in_(product_ids),
                    TrackingRule.category_id.in_(category_ids),
                ),
            )
        )
    ).all()
    product_rules = defaultdict(list)
    category_rules = defaultdict(list)
    for rule in rules:
        if rule.product_id is not None:
            product_rules[rule.product_id].append(rule)
        else:
            category_rules[rule.category_id].append(rule)

    created = 0
    for product in changed:
        notified_users = set()
        for rule in product_rules[product.id] + category_rules[product.category_id]:
            if rule.user_id in notified_users:
                continue
            if not rule_matches(rule, product.discount_percent):
                continue
            notified_users.add(rule.user_id)
            db.add(build_notification(product, store_name, rule.user_id, rule.id))
            created += 1
    return created
