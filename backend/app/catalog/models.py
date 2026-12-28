from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.database import Base, UTCDateTime


def normalize_search_text(text: str) -> str:
    """Приводит текст к виду для поиска без учёта регистра и буквы ё.

    LIKE и lower() в SQLite не меняют регистр кириллицы, поэтому название
    товара заранее сохраняется в нормализованном виде.
    """
    return text.casefold().replace("ё", "е")


class Store(Base):
    """Сеть магазинов, доступная в каталоге."""

    __tablename__ = "stores"
    __table_args__ = (UniqueConstraint("code", name="uq_stores_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    website_url: Mapped[str | None] = mapped_column(Text)
    logo_url: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true(), nullable=False
    )


class StoreLocation(Base):
    """Точка сети, для которой загружаются цены и наличие."""

    __tablename__ = "store_locations"
    __table_args__ = (
        UniqueConstraint("store_id", "external_id", name="uq_store_locations_external"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", name="fk_store_locations_city"), index=True)
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    store_type: Mapped[str] = mapped_column(
        String(16), default="1", server_default=text("'1'"), nullable=False
    )
    # Только полный каталог позволяет считать отсутствующий в нём товар проверенным.
    catalog_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true(), nullable=False
    )


class ProductOffer(Base):
    """Состояние товара в отдельной точке сети."""

    __tablename__ = "product_offers"
    __table_args__ = (
        UniqueConstraint(
            "product_id", "location_id", name="uq_product_offers_product_location"
        ),
        Index("ix_product_offers_location", "location_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    location_id: Mapped[int] = mapped_column(
        ForeignKey("store_locations.id", ondelete="CASCADE"), nullable=False
    )
    current_price_kopecks: Mapped[int | None] = mapped_column(Integer)
    previous_price_kopecks: Mapped[int | None] = mapped_column(Integer)
    discount_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    loyalty_card: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    price_unit: Mapped[str | None] = mapped_column(String(16))
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    in_stock: Mapped[bool | None] = mapped_column(Boolean)
    last_checked: Mapped[datetime | None] = mapped_column(UTCDateTime())
    needs_tracking_check: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )


class AppCategory(Base):
    """Общая категория приложения, не привязанная к торговой сети."""

    __tablename__ = "app_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)


class Category(Base):
    """Категория товаров конкретного магазина."""

    __tablename__ = "store_categories"
    __table_args__ = (
        UniqueConstraint(
            "store_id", "external_id", name="uq_categories_store_external"
        ),
        UniqueConstraint("id", "store_id", name="uq_categories_id_store"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    app_category_id: Mapped[int | None] = mapped_column(
        ForeignKey("app_categories.id", ondelete="RESTRICT", name="fk_store_categories_app_category"), index=True
    )


class Product(Base):
    """Товар магазина с последним известным состоянием цены и наличия."""

    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("store_id", "external_id", name="uq_products_store_external"),
        ForeignKeyConstraint(
            ["category_id", "store_id"],
            ["store_categories.id", "store_categories.store_id"],
            ondelete="RESTRICT",
            name="fk_products_category_store",
        ),
        Index("ix_products_store_category", "store_id", "category_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    category_id: Mapped[int | None] = mapped_column(Integer)
    # Подборки магазина могут смешивать разные типы товаров.
    app_category_id: Mapped[int | None] = mapped_column(
        ForeignKey("app_categories.id", ondelete="RESTRICT", name="fk_products_app_category"), index=True
    )
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    search_name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    current_price_kopecks: Mapped[int | None] = mapped_column(Integer)
    previous_price_kopecks: Mapped[int | None] = mapped_column(Integer)
    discount_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    in_stock: Mapped[bool | None] = mapped_column(Boolean)
    last_checked: Mapped[datetime | None] = mapped_column(UTCDateTime())
    catalog_location_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "store_locations.id",
            ondelete="SET NULL",
            name="fk_products_catalog_location",
        )
    )

    @validates("name")
    def _update_search_name(self, _key: str, name: str) -> str:
        """Обновляет поисковое название вместе с основным."""
        self.search_name = normalize_search_text(name)
        return name
