from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.cities.schemas import CityDTO

class TelegramAuthRequest(BaseModel):
    init_data: str = Field(
        min_length=1,
        max_length=16384,
    )


class UserDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: int
    telegram_id: int
    username: str | None
    first_name: str
    last_name: str | None
    telegram_notifications_enabled: bool = True
    has_avatar: bool
    city: CityDTO
    created_at: datetime


class UserSettingsUpdate(BaseModel):
    telegram_notifications_enabled: bool


class AccessRefreshDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserDTO
