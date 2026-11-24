from collections.abc import AsyncIterator
from datetime import datetime, timezone

from sqlalchemy import DateTime, event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator

from app.config import settings


def utc_now() -> datetime:
    """Возвращает текущее время в часовом поясе UTC."""
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Возвращает даты SQLite с явно указанным часовым поясом UTC."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, _dialect) -> datetime | None:
        """Нормализует дату перед сохранением в базе данных."""
        return _normalize_utc_datetime(value)

    def process_result_value(self, value: datetime | None, _dialect) -> datetime | None:
        """Нормализует дату, полученную из базы данных."""
        return _normalize_utc_datetime(value)


def _normalize_utc_datetime(value: datetime | None) -> datetime | None:
    """Возвращает дату с часовым поясом UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class Base(DeclarativeBase):
    pass


engine = create_async_engine(settings.get_database_url)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


@event.listens_for(engine.sync_engine, "connect")
def configure_sqlite_connection(dbapi_connection, _connection_record) -> None:
    """Настраивает каждое новое соединение SQLite.

    Внешние ключи SQLite включает отдельно для каждого соединения. WAL позволяет
    читать каталог, пока фоновое обновление пишет в БД, а busy_timeout ждёт
    освобождения блокировки вместо мгновенной ошибки database is locked.
    """
    dbapi_connection.execute("PRAGMA foreign_keys=ON")
    dbapi_connection.execute("PRAGMA journal_mode=WAL")
    dbapi_connection.execute("PRAGMA busy_timeout=5000")


async def get_db() -> AsyncIterator[AsyncSession]:
    """Открывает сессию БД на время запроса и закрывает после него."""
    async with AsyncSessionLocal() as db:
        yield db
