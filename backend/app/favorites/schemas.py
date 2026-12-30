from typing import Literal

from pydantic import BaseModel, Field, PositiveInt


class StoreDirectoryItem(BaseModel):
    id: int
    name: str
    logo_url: str | None = None
    selected_location_ids: list[int] = Field(default_factory=list)
    total_locations: int
    active_locations: int
    selection_limit: int


class StoreDirectoryResponse(BaseModel):
    items: list[StoreDirectoryItem]
    limit: int


class LocationItem(BaseModel):
    id: int
    address: str
    is_active: bool = True
    is_selected: bool


class LocationListResponse(BaseModel):
    items: list[LocationItem]
    total: int
    page: int
    page_size: int
    pages: int
    limit: int
    selection_limit: int
    selected_count: int


class FavoriteSelection(BaseModel):
    selected: bool


class RegistrationRequest(BaseModel):
    platform: Literal["telegram", "vk"] = "telegram"
    init_data: str = Field(min_length=1, max_length=16_384)


class RegistrationCityRequest(RegistrationRequest):
    search: str | None = Field(default=None, min_length=1, max_length=100)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class RegistrationStoresRequest(RegistrationRequest):
    city_id: int = Field(gt=0)


class RegistrationLocationsRequest(RegistrationRequest):
    city_id: int = Field(gt=0)
    store_id: int = Field(gt=0)
    selected_location_ids: list[PositiveInt] = Field(default_factory=list)
    search: str | None = Field(default=None, min_length=1, max_length=100)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
