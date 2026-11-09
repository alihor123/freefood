from datetime import datetime

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, UTCDateTime, utc_now


KHANTY_CITY_ID = 1
MOSCOW_CITY_ID = 2


class City(Base):
    """Населённый пункт, к которому привязаны точки и пользователи."""

    __tablename__ = "cities"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    region: Mapped[str] = mapped_column(String(128))
    fias_id: Mapped[str | None] = mapped_column(String(36), unique=True)
    code: Mapped[str | None] = mapped_column(String(64), unique=True)


class CityCatalogState(Base):
    """Последняя загрузка каталога одной сети в городе."""

    __tablename__ = "city_catalog_states"

    city_id: Mapped[int] = mapped_column(ForeignKey("cities.id"), primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    last_success_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
