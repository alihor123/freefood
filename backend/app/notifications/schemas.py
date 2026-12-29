from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class NotificationCreate(BaseModel):
    """Данные события перед сохранением уведомления."""

    user_id: int = Field(gt=0)
    rule_id: int | None = Field(default=None, gt=0)
    product_id: int | None = Field(default=None, gt=0)
    product_name: str = Field(min_length=1, max_length=255)
    store_name: str = Field(min_length=1, max_length=128)
    price_kopecks: int | None = Field(default=None, ge=0)
    previous_price_kopecks: int | None = Field(default=None, ge=0)
    discount_percent: Decimal = Field(ge=0, le=100)
    status: Literal["pending", "sent"] = "pending"


class NotificationRead(BaseModel):
    """Отправленное уведомление для истории пользователя."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int | None
    image_url: str | None
    category_name: str | None
    is_category: bool
    product_name: str
    store_name: str
    price_kopecks: int | None
    previous_price_kopecks: int | None
    discount_percent: Decimal
    loyalty_card: bool
    price_unit: str | None
    created_at: datetime
    read_at: datetime | None


class NotificationReadAt(BaseModel):
    """Момент первого прочтения уведомления."""

    read_at: datetime
