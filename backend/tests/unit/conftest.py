import pytest


@pytest.fixture(autouse=True)
def isolate_database():
    """Отключает настройку тестовой базы для изолированных проверок."""
