from datetime import datetime
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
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
    def catalog_scan_all_locations(self) -> bool:
        """Сообщает клиенту, включён ли обход каталога всех точек города."""
        return bool(self.city.code and settings.is_expanded_city_code(self.city.code))

    @computed_field
    @property
    def telegram_id(self) -> int | None:
        """Возвращает внешний идентификатор аккаунта Telegram."""
        return self.external_id if self.platform == "telegram" else None

    @computed_field
    @property
    def telegram_notifications_enabled(self) -> bool | None:
        """Возвращает настройку уведомлений аккаунта Telegram."""
        return self.notifications_enabled if self.platform == "telegram" else None


class UserSettingsUpdate(BaseModel):
    notifications_enabled: bool

    @model_validator(mode="before")
    @classmethod
    def accept_legacy_name(cls, value):
        """Переносит старое имя настройки в актуальное поле."""
        if isinstance(value, dict) and "notifications_enabled" not in value:
            value = {**value, "notifications_enabled": value.get("telegram_notifications_enabled")}
        return value


class AccessRefreshDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserDTO
