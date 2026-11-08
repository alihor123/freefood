"""История уведомлений текущего пользователя."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.catalog.models import Category, Product
from app.database import get_db, utc_now
from app.notifications.models import Notification
from app.notifications.schemas import NotificationRead, NotificationReadAt
from app.tracking.models import TrackingRule


notifications_router = APIRouter(prefix="/notifications", tags=["Уведомления"])


@notifications_router.get("", response_model=list[NotificationRead])
async def list_notifications(
    limit: int = Query(default=30, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[NotificationRead]:
    """Возвращает последние отправленные уведомления текущего пользователя."""
    rows = await db.execute(
        select(Notification, Product.image_url, Category.name, TrackingRule.category_id)
        .outerjoin(Product, Product.id == Notification.product_id)
        .outerjoin(Category, Category.id == Product.category_id)
        .outerjoin(TrackingRule, TrackingRule.id == Notification.rule_id)
        .where(Notification.user_id == user.id, Notification.status == "sent")
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
    )
    return [
        NotificationRead(
            id=notification.id,
            product_id=notification.product_id,
            product_name=notification.product_name,
            store_name=notification.store_name,
            price_kopecks=notification.price_kopecks,
            previous_price_kopecks=notification.previous_price_kopecks,
            discount_percent=notification.discount_percent,
            created_at=notification.created_at,
            read_at=notification.read_at,
            image_url=image_url,
            category_name=category_name,
            is_category=category_id is not None,
        )
        for notification, image_url, category_name, category_id in rows
    ]


@notifications_router.patch(
    "/{notification_id}/read", response_model=NotificationReadAt
)
async def mark_notification_read(
    notification_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> NotificationReadAt:
    """Сохраняет время первого прочтения отправленного уведомления."""
    scope = (
        Notification.id == notification_id,
        Notification.user_id == user.id,
        Notification.status == "sent",
    )
    await db.execute(
        update(Notification)
        .where(*scope, Notification.read_at.is_(None))
        .values(read_at=utc_now())
    )
    read_at = await db.scalar(select(Notification.read_at).where(*scope))
    if read_at is None:
        raise HTTPException(status_code=404, detail="Уведомление не найдено")
    await db.commit()
    return NotificationReadAt(read_at=read_at)
