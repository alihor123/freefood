import pytest
from pydantic import ValidationError

from app.config import Settings


def _settings(**values) -> Settings:
    """Создаёт настройки с расписанием каталога."""
    return Settings(_env_file=None, JWT_SECRET_KEY="test", **values)


def test_catalog_schedule_falls_back_to_legacy_daily_hour():
    """Проверяет использование старого часа ежедневного запуска."""
    assert _settings().catalog_update_schedule_hours == 7
    assert _settings(CATALOG_UPDATE_HOUR_MSK=9).catalog_update_schedule_hours == 9


def test_catalog_schedule_accepts_multiple_hours():
    """Проверяет разбор нескольких часов запуска."""
    settings = _settings(CATALOG_UPDATE_HOURS_MSK="7, 19")

    assert settings.CATALOG_UPDATE_HOURS_MSK == "7,19"
    assert settings.catalog_update_schedule_hours == "7,19"


@pytest.mark.parametrize("hours", ["-1", "24", "7,", "noon"])
def test_catalog_schedule_rejects_invalid_hours(hours):
    """Проверяет отклонение некорректных часов расписания."""
    with pytest.raises(ValidationError):
        _settings(CATALOG_UPDATE_HOURS_MSK=hours)
