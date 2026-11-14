from datetime import datetime
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    computed_field,
    model_validator,
)

from app.cities.schemas import CityDTO
from app.config import settings

class TelegramAuthRequest(BaseModel):
    init_data: str = Field(
        min_length=1,
        max_length=16384,
    )


class VKAuthRequest(BaseModel):
    init_data: str = Field(min_length=1, max_length=16384)


class NeedsRegistrationDTO(BaseModel):
    needs_registration: Literal[True] = True
    city: CityDTO | None
    limit: int


class RegistrationRequest(BaseModel):
    platform: Literal["telegram", "vk"] = "telegram"
    init_data: str = Field(min_length=1, max_length=16384)
    city_id: int = Field(gt=0)
    selected_location_ids: list[int] = Field(default_factory=list)
    skip: bool = False


class UserDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: int
    platform: Literal["telegram", "vk"] = "telegram"
    external_id: int = 0
    notifications_enabled: bool = True
    username: str | None
    first_name: str
    last_name: str | None
    onboarding_completed: bool
    favorite_locations_limit: int = settings.FAVORITE_LOCATIONS_LIMIT_PER_STORE
    has_avatar: bool
    city: CityDTO
    created_at: datetime

    @computed_field
    @property
    def vk_group_id(self) -> int | None:
        """Передаёт публичный ID сообщества для запроса разрешения на сообщения."""
        return settings.VK_GROUP_ID if self.platform == "vk" else None

    @computed_field
    @property
    def telegram_id(self) -> int | None:
        return self.external_id if self.platform == "telegram" else None

    @computed_field
    @property
    def telegram_notifications_enabled(self) -> bool | None:
        return self.notifications_enabled if self.platform == "telegram" else None


class UserSettingsUpdate(BaseModel):
    notifications_enabled: bool

    @model_validator(mode="before")
    @classmethod
    def accept_legacy_name(cls, value):
        if isinstance(value, dict) and "notifications_enabled" not in value:
            value = {**value, "notifications_enabled": value.get("telegram_notifications_enabled")}
        return value


class VKLayoutDiagnostics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inner_height: FiniteFloat = Field(ge=0, le=10000)
    client_height: FiniteFloat = Field(ge=0, le=10000)
    visual_height: FiniteFloat = Field(ge=0, le=10000)
    screen_height: FiniteFloat = Field(ge=0, le=10000)
    dpr: FiniteFloat = Field(gt=0, le=10)
    app_height: FiniteFloat = Field(ge=0, le=10000)
    footer_top: FiniteFloat = Field(ge=0, le=10000)
    footer_bottom: FiniteFloat = Field(ge=0, le=10000)
    footer_padding_bottom: FiniteFloat = Field(ge=0, le=1000)
    vk_bottom: FiniteFloat = Field(ge=0, le=1000)
    safe_bottom: FiniteFloat = Field(ge=0, le=1000)


class AccessRefreshDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserDTO
