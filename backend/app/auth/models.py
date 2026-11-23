from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, synonym

from app.cities.models import City, KHANTY_CITY_ID
from app.database import Base, UTCDateTime, utc_now


class User(Base):
    """Пользователь, найденный по внешнему ID платформы из подписанных данных."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    city_id: Mapped[int] = mapped_column(
        ForeignKey("cities.id", name="fk_users_city"),
        default=KHANTY_CITY_ID,
        server_default=text("1"),
        index=True,
    )
    city: Mapped[City] = relationship(lazy="selectin")
    platform: Mapped[str] = mapped_column(
        String(16), nullable=False, default="telegram", server_default=text("'telegram'")
    )
    external_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    username: Mapped[str | None] = mapped_column(String(64))
    first_name: Mapped[str] = mapped_column(String(128))
    last_name: Mapped[str | None] = mapped_column(String(128))
    notifications_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )
    onboarding_completed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("0"), nullable=False
    )
    avatar_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    avatar_content_type: Mapped[str | None] = mapped_column(String(32))
    avatar_source_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)

    __table_args__ = (
        Index("uq_users_platform_external_id", "platform", "external_id", unique=True),
    )
    telegram_id = synonym("external_id")
    telegram_notifications_enabled = synonym("notifications_enabled")

    @property
    def has_avatar(self) -> bool:
        """Проверяет, сохранён ли тип содержимого аватара."""
        return self.avatar_content_type is not None


class AuthSession(Base):
    """Одна авторизованная сессия и текущий хеш её refresh-токена."""

    __tablename__ = "auth_sessions"
    __table_args__ = (
        UniqueConstraint("user_id", "device_id", name="uq_auth_sessions_user_device"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    device_id: Mapped[str] = mapped_column(String(36))
    refresh_token_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
