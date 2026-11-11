from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.cities.schemas import CityDTO
from app.config import settings

class TelegramAuthRequest(BaseModel):
    init_data: str = Field(
        min_length=1,
        max_length=16384,
    )


class NeedsRegistrationDTO(BaseModel):
    needs_registration: Literal[True] = True
    city: CityDTO | None
    limit: int


class RegistrationRequest(BaseModel):
    init_data: str = Field(min_length=1, max_length=16384)
    city_id: int = Field(gt=0)
    selected_location_ids: list[int] = Field(default_factory=list)
    skip: bool = False


class UserDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: int
    telegram_id: int
    username: str | None
    first_name: str
    last_name: str | None
    telegram_notifications_enabled: bool = True
    onboarding_completed: bool
    favorite_locations_limit: int = settings.FAVORITE_LOCATIONS_LIMIT_PER_STORE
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
