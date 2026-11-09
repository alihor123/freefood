from typing import Literal

from pydantic import BaseModel, ConfigDict


class CityDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    region: str


class CitySelection(BaseModel):
    city_id: int


class CityStatus(BaseModel):
    city: CityDTO
    status: Literal["loading", "ready", "failed"]
