"""Маршруты пользовательских отслеживаний."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.database import get_db
from app.tracking import service
from app.tracking.schemas import (
    TrackingCreate,
    TrackingFilters,
    TrackingListResponse,
    TrackingPatch,
    TrackingRead,
)


tracking_router = APIRouter(prefix="/tracking", tags=["Отслеживание"])


@tracking_router.get("", response_model=TrackingListResponse)
async def get_tracking(
    filters: Annotated[TrackingFilters, Query()],
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TrackingListResponse:
    """Список правил текущего пользователя."""
    return await service.list_rules(filters, user.id, db)


@tracking_router.post("", response_model=TrackingRead, status_code=201)
async def create_tracking(
    payload: TrackingCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TrackingRead:
    """Создать правило текущего пользователя."""
    return await service.create_rule(payload, user.id, db)


@tracking_router.get("/{tracking_id}", response_model=TrackingRead)
async def get_tracking_by_id(
    tracking_id: int = Path(gt=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TrackingRead:
    """Одно правило текущего пользователя."""
    return await service.get_rule(tracking_id, user.id, db)


@tracking_router.patch("/{tracking_id}", response_model=TrackingRead)
async def update_tracking(
    payload: TrackingPatch,
    tracking_id: int = Path(gt=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TrackingRead:
    """Обновить порог или активность правила."""
    return await service.update_rule(tracking_id, payload, user.id, db)


@tracking_router.delete(
    "/{tracking_id}",
    status_code=204,
    response_model=None,
)
async def delete_tracking(
    tracking_id: int = Path(gt=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Удалить правило текущего пользователя."""
    await service.delete_rule(tracking_id, user.id, db)
