from pathlib import Path

from pydantic import Field, HttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Настройки приложения из переменных окружения и локального .env."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    JWT_SECRET_KEY: str
    TELEGRAM_BOT_TOKEN: str
    TELEGRAM_MINI_APP_URL: HttpUrl | None = None
    TELEGRAM_PROXY_URL: str = ""
    JWT_ACCESS_TTL_MINUTES: int = 10
    JWT_REFRESH_TTL_DAYS: int = 7
    JWT_COOKIE_SECURE: bool = True
    JWT_COOKIE_SAMESITE: str = "lax"

    DEV_MODE: bool = False
    # Временный вход без Telegram под общим тестовым пользователем.
    TEST_LOGIN_ENABLED: bool = False
    TELEGRAM_INIT_DATA_TTL_SECONDS: int = 86_400
    TELEGRAM_CLOCK_SKEW_SECONDS: int = 30

    DATABASE_NAME: str = "freefood.db"
    MAX_ACTIVE_SESSIONS: int = 5
    SESSION_CLEANUP_ENABLED: bool = True
    SESSION_CLEANUP_INTERVAL_HOURS: int = 24

    CATALOG_UPDATE_ENABLED: bool = True
    CATALOG_PRELOAD_ENABLED: bool = False
    CITY_PILOT_CODES: str = ""
    CATALOG_UPDATE_HOUR_MSK: int = Field(default=7, ge=0, le=23)
    TRACKED_UPDATE_HOURS_MSK: str = "0,6,12,18"
    # Свежесть предложений ограничена двумя такими интервалами.
    TRACKED_UPDATE_INTERVAL_HOURS: int = 6
    MAGNIT_REQUEST_DELAY_SECONDS: float = 0.5

    NOTIFICATIONS_SEND_ENABLED: bool = True
    NOTIFICATIONS_SEND_INTERVAL_SECONDS: int = 60

    @field_validator("TELEGRAM_MINI_APP_URL", mode="before")
    @classmethod
    def parse_mini_app_url(cls, value: str | HttpUrl | None) -> HttpUrl | None:
        """Отключает бота при пустом URL и принимает HTTPS для Mini App."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        url = HttpUrl(value)
        if url.scheme != "https":
            raise ValueError("Для Telegram Mini App нужен HTTPS")
        return url

    @property
    def get_database_url(self) -> str:
        """Строит URL SQLite независимо от папки, из которой запущен сервер."""
        database_path = Path(self.DATABASE_NAME)
        if not database_path.is_absolute():
            database_path = BACKEND_DIR / database_path
        return f"sqlite+aiosqlite:///{database_path.resolve().as_posix()}"


settings = Settings()
