"""История уведомлений текущего пользователя."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.database import get_db
from app.notifications.models import Notification
from app.notifications.schemas import NotificationRead


notifications_router = APIRouter(prefix="/notifications", tags=["Уведомления"])


@notifications_router.get("", response_model=list[NotificationRead])
async def list_notifications(
    limit: int = Query(default=30, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[Notification]:
    """Возвращает последние отправленные уведомления текущего пользователя."""
    notifications = await db.scalars(
        select(Notification)
        .where(Notification.user_id == user.id, Notification.status == "sent")
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
    )
    return list(notifications)
