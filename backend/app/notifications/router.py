"""История уведомлений текущего пользователя."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.catalog.models import AppCategory as Category, Product
from app.database import get_db, utc_now
from app.notifications.models import Notification
from app.notifications.schemas import NotificationRead, NotificationReadAt
from app.tracking.models import TrackingRule


notifications_router = APIRouter(prefix="/notifications", tags=["Уведомления"])


def _older_than(created_at: datetime, notification_id: int) -> ColumnElement[bool]:
    """Сравнивает уведомления в порядке курсора истории."""
    return or_(
        Notification.created_at < created_at,
        and_(Notification.created_at == created_at, Notification.id < notification_id),
    )


@notifications_router.get("", response_model=list[NotificationRead])
async def list_notifications(
    response: Response,
    limit: int = Query(default=30, ge=1, le=100),
    before_id: int | None = Query(default=None, gt=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[NotificationRead]:
    """Возвращает страницу отправленных уведомлений текущего пользователя."""
    filters = [Notification.user_id == user.id, Notification.status == "sent"]
    if before_id is not None:
        cursor_created_at = await db.scalar(
            select(Notification.created_at).where(
                Notification.id == before_id,
                *filters,
            )
        )
        if cursor_created_at is None:
            raise HTTPException(status_code=404, detail="Уведомление не найдено")
        filters.append(_older_than(cursor_created_at, before_id))
    rows = await db.execute(
        select(Notification, Product.image_url, Category.name, TrackingRule.category_id)
        .outerjoin(Product, Product.id == Notification.product_id)
        .outerjoin(Category, Category.id == Product.app_category_id)
        .outerjoin(TrackingRule, TrackingRule.id == Notification.rule_id)
        .where(*filters)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
    )
    notifications = [
        NotificationRead(
            id=notification.id,
            product_id=notification.product_id,
            product_name=notification.product_name,
            store_name=notification.store_name,
            price_kopecks=notification.price_kopecks,
            previous_price_kopecks=notification.previous_price_kopecks,
            discount_percent=notification.discount_percent,
            loyalty_card=any(
                offer.get("loyalty_card", False)
                for offer in notification.offers or []
            ),
            price_unit=next(
                (
                    offer.get("price_unit")
                    for offer in notification.offers or []
                    if offer.get("price_unit")
                ),
                None,
            ),
            created_at=notification.created_at,
            read_at=notification.read_at,
            image_url=image_url,
            category_name=category_name,
            is_category=category_id is not None,
        )
        for notification, image_url, category_name, category_id in rows
    ]
    has_older_unread = False
    if len(notifications) == limit:
        oldest = notifications[-1]
        has_older_unread = bool(
            await db.scalar(
                select(Notification.id)
                .where(
                    *filters,
                    _older_than(oldest.created_at, oldest.id),
                    Notification.read_at.is_(None),
                )
                .limit(1)
            )
        )
    response.headers["X-Has-Older-Unread"] = "1" if has_older_unread else "0"
    return notifications


@notifications_router.patch("/read-all", response_model=NotificationReadAt)
async def mark_all_notifications_read(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> NotificationReadAt:
    """Отмечает прочитанной всю отправленную историю текущего пользователя."""
    read_at = utc_now()
    await db.execute(
        update(Notification)
        .where(
            Notification.user_id == user.id,
            Notification.status == "sent",
            Notification.read_at.is_(None),
        )
        .values(read_at=read_at)
    )
    await db.commit()
    return NotificationReadAt(read_at=read_at)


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
