from sqlalchemy import ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class FavoriteLocation(Base):
    """Избранная точка магазина пользователя."""

    __tablename__ = "favorite_locations"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "location_id", name="uq_favorite_locations_user_location"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[int] = mapped_column(
        ForeignKey("store_locations.id", ondelete="CASCADE"), nullable=False, index=True
    )


class UserCitySettings(Base):
    """Город, в котором пользователь уже настроил избранные адреса."""

    __tablename__ = "user_city_settings"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    city_id: Mapped[int] = mapped_column(
        ForeignKey("cities.id", ondelete="CASCADE"), primary_key=True
    )
