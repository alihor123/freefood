"""DTO каталога для будущих ответов API."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CategoryFilters(BaseModel):
    """Фильтры списка категорий."""

    store_id: int | None = Field(default=None, gt=0)
    store_ids: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list)


class ProductFilters(BaseModel):
    """Фильтры и страница каталога."""

    search: str | None = Field(default=None, min_length=1, max_length=200)
    store_id: int | None = Field(default=None, gt=0)
    store_ids: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list)
    location_ids: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list)
    category_id: int | None = Field(default=None, gt=0)
    category_ids: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list)
    min_discount_percent: Decimal | None = Field(default=None, ge=0, le=100)
    min_price: Decimal | None = Field(default=None, ge=0)
    max_price: Decimal | None = Field(default=None, ge=0)
    in_stock: bool | None = None
    sort: Literal["discount_desc", "price_asc", "price_desc", "recently_checked"] = (
        "discount_desc"
    )
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def validate_price_range(self) -> "ProductFilters":
        """Проверить порядок границ цены."""
        if (
            self.min_price is not None
            and self.max_price is not None
            and self.min_price > self.max_price
        ):
            raise ValueError("min_price не может быть больше max_price")
        return self


class StoreRead(BaseModel):
    """Магазин, доступный в каталоге."""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(gt=0)
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    logo_url: str | None = None
    is_active: bool


class StoreListResponse(BaseModel):
    """Список магазинов каталога."""

    items: list[StoreRead]
    total: int = Field(ge=0)


class LocationRead(BaseModel):
    """Точка сети, доступная в выбранном городе."""

    id: int = Field(gt=0)
    address: str = Field(min_length=1)
    is_active: bool = True
    store_id: int = Field(gt=0)


class LocationListResponse(BaseModel):
    """Точки города для фильтра каталога."""

    items: list[LocationRead]
    total: int = Field(ge=0)


class CategoryRead(BaseModel):
    """Категория товаров магазина."""

    id: int = Field(gt=0)
    store_id: int | None = None
    code: str | None = None
    name: str = Field(min_length=1)
    product_count: int | None = Field(default=None, ge=0)


class CategoryListResponse(BaseModel):
    """Список категорий каталога."""

    items: list[CategoryRead]
    total: int = Field(ge=0)


class CatalogFiltersResponse(BaseModel):
    """Справочники фильтров каталога для выбранного города."""

    stores: list[StoreRead]
    categories: list[CategoryRead]
    locations: list[LocationRead] | None = None


class ProductSummary(BaseModel):
    """Поля товара, необходимые для выдачи каталога."""

    id: int = Field(gt=0)
    store_id: int = Field(gt=0)
    category_id: int | None = Field(default=None, gt=0)
    name: str = Field(min_length=1)
    image_url: str | None = None
    loyalty_card: bool = False
    price_unit: str | None = None
    current_price: Decimal | None = Field(default=None, ge=0)
    previous_price: Decimal | None = Field(default=None, ge=0)
    discount_percent: Decimal | None = Field(default=None, ge=0, le=100)
    in_stock: bool | None = None
    last_checked: datetime | None = None


class CatalogProductSummary(ProductSummary):
    """Карточка в списке с адресом выбранного предложения."""

    price_status: Literal["available", "check_price", "out_of_stock", "choose_stores"]
    price_location_id: int | None = None
    price_location_address: str | None = None


class ProductDetail(CatalogProductSummary):
    """Подробная карточка товара."""

    description: str | None = None
    catalog_location_id: int | None = None
    catalog_location_address: str | None = None
    catalog_offer: "ProductOfferRead | None" = None
    offers: list["ProductOfferRead"] = Field(default_factory=list)
    favorite_offers: list["ProductOfferRead"] = Field(default_factory=list)
    selected_offers: list["ProductOfferRead"] | None = None
    checked_locations: int = Field(ge=0)
    total_locations: int = Field(ge=0)
    selected_checked_locations: int | None = Field(default=None, ge=0)
    selected_total_locations: int | None = Field(default=None, ge=0)


class ProductOfferRefreshRequest(BaseModel):
    """Курсор ручной проверки предложений."""

    after_location_id: int = Field(default=0, ge=0)
    scope: Literal["favorites", "selected"] = "favorites"
    location_ids: list[Annotated[int, Field(gt=0)]] | None = None

    @model_validator(mode="after")
    def require_selected_locations(self) -> "ProductOfferRefreshRequest":
        """Не запускает выбранный обход без явного адреса."""
        if self.scope == "selected" and not self.location_ids:
            raise ValueError("Для выбранного обхода укажите адреса")
        return self


class ProductOfferRefreshResponse(BaseModel):
    """Результат одной ручной проверки точки."""

    product: ProductDetail
    after_location_id: int = Field(ge=0)
    remaining_locations: int = Field(ge=0)
    failed_locations: int = Field(ge=0)


class ProductOfferRead(BaseModel):
    """Снимок цены и наличия товара в точке сети."""

    location_id: int = Field(gt=0)
    address: str = Field(min_length=1)
    loyalty_card: bool = False
    price_unit: str | None = None
    current_price: Decimal | None = Field(default=None, ge=0)
    previous_price: Decimal | None = Field(default=None, ge=0)
    discount_percent: Decimal | None = Field(default=None, ge=0, le=100)
    quantity: Decimal | None = Field(default=None, ge=0)
    in_stock: bool | None = None
    last_checked: datetime | None = None


class ProductListResponse(BaseModel):
    """Страница каталога с общим количеством найденных товаров."""

    items: list[CatalogProductSummary]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    pages: int = Field(ge=0)
