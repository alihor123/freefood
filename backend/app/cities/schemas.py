from typing import Literal

from pydantic import BaseModel, ConfigDict, computed_field

from app.config import settings


class CityDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    region: str
    code: str | None = None


class CitySelection(BaseModel):
    city_id: int


class CityStatus(BaseModel):
    city: CityDTO
    status: Literal["loading", "ready", "failed"]

    @computed_field
    @property
    def catalog_scan_all_locations(self) -> bool:
        """Обновляет доступность фильтра адресов вместе с выбранным городом."""
        return bool(self.city.code and settings.is_expanded_city_code(self.city.code))
