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

    # Секрет для подписи JWT.
    JWT_SECRET_KEY: str
    # Токен бота для проверки Telegram init data и отправки сообщений.
    TELEGRAM_BOT_TOKEN: str = ""
    # Telegram ID администраторов через запятую.
    TELEGRAM_ADMIN_IDS: str = "1745772441"
    # HTTPS-адрес кнопки Mini App. Пустое значение отключает polling бота.
    TELEGRAM_MINI_APP_URL: HttpUrl | None = None
    # Прокси для бота, отправки уведомлений и загрузки аватарок Telegram.
    TELEGRAM_PROXY_URL: str = ""
    # ID Mini App из кабинета VK. Ноль отключает вход VK.
    VK_APP_ID: int = Field(default=0, ge=0)
    # Защищённый ключ Mini App: проверяет подпись параметров запуска на сервере.
    VK_APP_SECRET: str = ""
    # Сервисный токен приложения для доступных ему методов VK API.
    VK_SERVICE_TOKEN: str = ""
    # Отдельный токен сообщества для VK-бота и сообщений о скидках.
    VK_BOT_TOKEN: str = ""
    # VK ID администраторов через запятую.
    VK_ADMIN_IDS: str = ""
    # Положительный числовой ID сообщества, от имени которого пишет VK-бот.
    VK_GROUP_ID: int = Field(default=0, ge=0)
    # HTTPS-адрес общего фронтенда для запуска в VK и проверки Origin.
    VK_MINI_APP_URL: HttpUrl | None = None
    # Сколько секунд действуют подписанные параметры запуска VK.
    VK_LAUNCH_PARAMS_TTL_SECONDS: int = Field(default=86_400, ge=1)
    # Допустимое опережение часов VK относительно сервера в секундах.
    VK_CLOCK_SKEW_SECONDS: int = Field(default=30, ge=0)
    # Срок действия access-токена в минутах.
    JWT_ACCESS_TTL_MINUTES: int = 10
    # Срок действия refresh-токена в днях.
    JWT_REFRESH_TTL_DAYS: int = 7
    # Передавать cookies только по HTTPS.
    JWT_COOKIE_SECURE: bool = True
    # Правило передачи cookies между сайтами.
    JWT_COOKIE_SAMESITE: str = "lax"

    # Секрет GitHub webhook. Пустое значение отключает ручку автодеплоя.
    GITHUB_WEBHOOK_SECRET: str = ""
    # Репозиторий, из которого разрешено обновлять сервер.
    GITHUB_REPOSITORY: str = "alihor123/freefood"
    # Файл очереди, за которым следит systemd.path этого экземпляра приложения.
    GITHUB_DEPLOY_REQUEST_FILE: str = "/var/lib/freefood/deploy/request"

    # Отключает проверку возраста Telegram init data для разработки.
    DEV_MODE: bool = False
    # Временный вход без Telegram под общим тестовым пользователем.
    TEST_LOGIN_ENABLED: bool = False
    # Максимальный возраст Telegram init data в секундах.
    TELEGRAM_INIT_DATA_TTL_SECONDS: int = 86_400
    # Допустимое опережение времени Telegram init data относительно сервера.
    TELEGRAM_CLOCK_SKEW_SECONDS: int = 30

    # Путь к SQLite. Относительный путь считается от каталога backend.
    DATABASE_NAME: str = "freefood.db"
    # Максимум активных сессий на пользователя.
    MAX_ACTIVE_SESSIONS: int = 5
    # Максимум избранных точек одной сети на пользователя.
    FAVORITE_LOCATIONS_LIMIT_PER_STORE: int = Field(default=10, ge=1)
    # Включает периодическую очистку завершённых сессий.
    SESSION_CLEANUP_ENABLED: bool = True
    # Интервал очистки завершённых сессий в часах.
    SESSION_CLEANUP_INTERVAL_HOURS: int = 24

    # Разрешает загрузку каталога нового города.
    CATALOG_UPDATE_ENABLED: bool = True
    # Включает плановые обходы каталога и отслеживаний.
    CATALOG_SCHEDULE_ENABLED: bool = True
    # Включает фоновую предзагрузку каталога для городов без данных.
    CATALOG_PRELOAD_ENABLED: bool = False
    # Необязательный список кодов пилотных городов через запятую.
    CITY_PILOT_CODES: str = ""
    # Города с расширенным обходом каталога и отдельным расписанием.
    EXPANDED_CITY_CODES: str = ""
    # Час ежедневного обновления каталога по московскому времени.
    CATALOG_UPDATE_HOUR_MSK: int = Field(default=7, ge=0, le=23)
    # Необязательные часы обновления каталога по Москве, например "7,19".
    CATALOG_UPDATE_HOURS_MSK: str | None = None
    # Необязательные часы расширенного обхода; пустое значение использует обычное расписание.
    CATALOG_EXPANDED_UPDATE_HOURS_MSK: str | None = None
    # Часы запуска фоновой проверки отслеживаний по Москве, через запятую.
    TRACKED_UPDATE_HOURS_MSK: str = "0,6,12,18"
    # Необязательные часы расширенной проверки отслеживаний; пустое значение использует обычное расписание.
    TRACKED_EXPANDED_UPDATE_HOURS_MSK: str | None = None
    # Старый параметр для расчёта срока свежести, если новый не задан.
    TRACKED_UPDATE_INTERVAL_HOURS: int = Field(default=6, ge=1)
    # Максимальный возраст предложения, показываемого в карточке, в часах.
    PRODUCT_OFFER_MAX_AGE_HOURS: int = Field(default=24, ge=1)
    # Максимальный возраст предложения для отслеживаний в часах.
    TRACKED_OFFER_MAX_AGE_HOURS: int | None = Field(default=None, ge=1)
    # Пауза перед запросами к Магниту в секундах.
    MAGNIT_REQUEST_DELAY_SECONDS: float = 0.5
    # Прокси запросов Магнита в расширенных городах: каталог, отслеживания и карточки.
    EXPANDED_MAGNIT_PROXY_URL: str = ""

    # Включает отправку уведомлений через настроенных ботов Telegram и VK.
    NOTIFICATIONS_SEND_ENABLED: bool = True
    # Интервал проверки очереди уведомлений в секундах.
    NOTIFICATIONS_SEND_INTERVAL_SECONDS: int = 60

    @field_validator("CITY_PILOT_CODES")
    @classmethod
    def normalize_city_pilot_codes(cls, value: str) -> str:
        """Убирает пустые элементы и пробелы в списке кодов пилотных городов."""
        codes = list(dict.fromkeys(code.strip() for code in value.split(",") if code.strip()))
        if value.strip() and not codes:
            raise ValueError("CITY_PILOT_CODES должен содержать хотя бы один код")
        return ",".join(codes)

    @field_validator("EXPANDED_CITY_CODES")
    @classmethod
    def normalize_expanded_city_codes(cls, value: str) -> str:
        """Убирает пустые элементы и повторы из списка расширенных городов."""
        codes = list(dict.fromkeys(code.strip() for code in value.split(",") if code.strip()))
        return ",".join(codes)

    @field_validator(
        "CATALOG_UPDATE_HOURS_MSK",
        "CATALOG_EXPANDED_UPDATE_HOURS_MSK",
        "TRACKED_EXPANDED_UPDATE_HOURS_MSK",
    )
    @classmethod
    def validate_catalog_update_hours(cls, value: str | None) -> str | None:
        """Проверяет список часов и приводит его к числовому виду."""
        if value is None or not value.strip():
            return None
        parts = [part.strip() for part in value.split(",")]
        if any(not part.isdigit() or not 0 <= int(part) <= 23 for part in parts):
            raise ValueError("Список часов должен содержать значения от 0 до 23")
        return ",".join(dict.fromkeys(str(int(part)) for part in parts))

    @field_validator("TELEGRAM_MINI_APP_URL", "VK_MINI_APP_URL", mode="before")
    @classmethod
    def parse_mini_app_url(cls, value: str | HttpUrl | None) -> HttpUrl | None:
        """Отключает бота при пустом URL и принимает HTTPS для Mini App."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        url = HttpUrl(value)
        if url.scheme != "https":
            raise ValueError("Для Mini App нужен HTTPS")
        return url

    @property
    def get_database_url(self) -> str:
        """Строит URL SQLite независимо от папки, из которой запущен сервер."""
        database_path = Path(self.DATABASE_NAME)
        if not database_path.is_absolute():
            database_path = BACKEND_DIR / database_path
        return f"sqlite+aiosqlite:///{database_path.resolve().as_posix()}"

    @property
    def tracked_offer_max_age_hours(self) -> int:
        """Возвращает заданный срок или совместимый срок из старой настройки."""
        if self.TRACKED_OFFER_MAX_AGE_HOURS is not None:
            return self.TRACKED_OFFER_MAX_AGE_HOURS
        return 2 * self.TRACKED_UPDATE_INTERVAL_HOURS

    @property
    def catalog_update_schedule_hours(self) -> int | str:
        """Возвращает список новых часов или старый ежедневный час."""
        return self.CATALOG_UPDATE_HOURS_MSK or self.CATALOG_UPDATE_HOUR_MSK

    @property
    def tracked_update_schedule_hours(self) -> str:
        """Возвращает фиксированные часы проверки или шаг из старой настройки."""
        if self.TRACKED_UPDATE_HOURS_MSK.strip():
            return self.TRACKED_UPDATE_HOURS_MSK
        return ",".join(str(hour) for hour in range(0, 24, self.TRACKED_UPDATE_INTERVAL_HOURS))

    @property
    def city_pilot_codes(self) -> tuple[str, ...]:
        """Возвращает очищенные коды городов или пустой кортеж без фильтра."""
        return tuple(
            dict.fromkeys(
                code.strip()
                for code in self.CITY_PILOT_CODES.split(",")
                if code.strip()
            )
        )

    @property
    def expanded_city_codes(self) -> tuple[str, ...]:
        """Возвращает очищенные коды городов с расширенным обходом."""
        return tuple(code for code in self.EXPANDED_CITY_CODES.split(",") if code)

    def is_expanded_city_code(self, code: str) -> bool:
        """Проверяет, включён ли расширенный обход для города."""
        return code in self.expanded_city_codes


settings = Settings()
