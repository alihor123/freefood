import hashlib
import hmac
import importlib
import json
import os
import secrets
import sys
import tempfile
import time
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
from unittest.mock import patch
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete, select


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

UNIVERSAL_CATEGORIES = importlib.import_module(
    "app.catalog.category_mapping"
).UNIVERSAL_CATEGORIES

TEST_BOT_TOKEN = f"test-bot-{secrets.token_urlsafe(48)}"
TEST_DATABASE_PATH = Path(tempfile.gettempdir()) / f"freefood-auth-{uuid4().hex}.db"

# Тесты подставляют собственные секреты и БД до импорта приложения.
os.environ.update(
    {
        "JWT_SECRET_KEY": f"test-jwt-{secrets.token_urlsafe(48)}",
        "TELEGRAM_BOT_TOKEN": TEST_BOT_TOKEN,
        "TELEGRAM_MINI_APP_URL": "",
        "TELEGRAM_PROXY_URL": "",
        "DATABASE_NAME": str(TEST_DATABASE_PATH),
        "JWT_ACCESS_TTL_MINUTES": "10",
        "JWT_REFRESH_TTL_DAYS": "7",
        "JWT_COOKIE_SECURE": "false",
        "JWT_COOKIE_SAMESITE": "lax",
        "DEV_MODE": "false",
        "TELEGRAM_INIT_DATA_TTL_SECONDS": "86400",
        "TELEGRAM_CLOCK_SKEW_SECONDS": "30",
        "SESSION_CLEANUP_ENABLED": "false",
        "CATALOG_UPDATE_ENABLED": "false",
        "NOTIFICATIONS_SEND_ENABLED": "false",
        "MAX_ACTIVE_SESSIONS": "5",
    }
)

database_module = importlib.import_module("app.database")
models_module = importlib.import_module("app.auth.models")
catalog_models_module = importlib.import_module("app.catalog.models")
tracking_models_module = importlib.import_module("app.tracking.models")
notification_models_module = importlib.import_module("app.notifications.models")
city_models_module = importlib.import_module("app.cities.models")
main_module = importlib.import_module("app.main")

AsyncSessionLocal = database_module.AsyncSessionLocal
AuthSession = models_module.AuthSession
User = models_module.User
Category = catalog_models_module.Category
AppCategory = catalog_models_module.AppCategory
Product = catalog_models_module.Product
TrackingRule = tracking_models_module.TrackingRule
Notification = notification_models_module.Notification
app = main_module.app
REQUEST_COOKIE_HEADERS: list[tuple[str, str | None]] = []


@app.middleware("http")
async def capture_auth_cookie_headers(request, call_next):
    """Записывает cookies запросов к выбранным маршрутам."""
    if request.url.path in {
        "/api/auth/me",
        "/api/auth/refresh",
        "/api/products",
    }:
        REQUEST_COOKIE_HEADERS.append((request.url.path, request.headers.get("cookie")))
    return await call_next(request)


def build_init_data(
    *,
    telegram_id: int = 123456789,
    auth_date: int | str | None = None,
    user: dict | None = None,
    extra: dict[str, str] | None = None,
) -> str:
    """Подписывает тестовые initData фиктивным ключом бота."""
    if auth_date is None:
        auth_date = int(time.time())
    if user is None:
        user = {
            "id": telegram_id,
            "first_name": "Тестовый пользователь",
            "last_name": "Проверка",
            "username": "freefood_test",
            "language_code": "ru",
        }

    data = {
        "auth_date": str(auth_date),
        "user": json.dumps(user, ensure_ascii=False, separators=(",", ":")),
    }
    if extra:
        data.update(extra)

    check_string = "\n".join(f"{key}={value}" for key, value in sorted(data.items()))
    secret_key = hmac.new(
        b"WebAppData",
        TEST_BOT_TOKEN.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    signature = hmac.new(
        secret_key,
        check_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return urlencode([*data.items(), ("hash", signature)])


async def _clear_database() -> None:
    """Очищает таблицы тестовой базы данных."""
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Notification))
        await db.execute(delete(TrackingRule))
        await db.execute(delete(Product))
        await db.execute(delete(Category))
        await db.execute(delete(AppCategory))
        await db.execute(delete(AuthSession))
        await db.execute(delete(User))
        await db.execute(delete(city_models_module.CityCatalogState))
        for category_id, (code, name) in enumerate(
            UNIVERSAL_CATEGORIES, start=1
        ):
            db.add(AppCategory(id=category_id, code=code, name=name))
        await db.commit()


@pytest.fixture(scope="session")
def client():
    """Применяет реальные миграции и поднимает приложение на тестовой БД."""
    alembic_config = Config(str(BACKEND_DIR / "alembic.ini"))
    try:
        with patch("logging.config.fileConfig"):
            command.upgrade(alembic_config, "head")
        # Логами тестов управляет pytest, а не настройки серверного процесса.
        with (
            patch.object(main_module, "setup_logging"),
            TestClient(app, raise_server_exceptions=False) as test_client,
        ):
            yield test_client
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(f"{TEST_DATABASE_PATH}{suffix}").unlink(missing_ok=True)


@pytest.fixture(autouse=True)
def isolate_database(client: TestClient):
    """Очищает пользовательские данные до и после каждого теста."""
    client.cookies.clear()
    client.headers["X-Device-Id"] = str(uuid4())
    client.portal.call(_clear_database)
    yield
    client.cookies.clear()
    client.portal.call(_clear_database)


@pytest.fixture
def init_data_factory():
    """Возвращает фабрику тестовых данных авторизации."""
    return build_init_data


@pytest.fixture
def login(client: TestClient):
    """Входит пользователем Telegram и возвращает заголовок с его access."""

    def _login(telegram_id: int = 123456789) -> dict[str, str]:
        """Выполняет вход тестового пользователя и возвращает cookies."""
        async def default_favorites() -> list[int]:
            """Возвращает идентификаторы избранных точек по умолчанию."""
            async with AsyncSessionLocal() as db:
                return list(
                    (
                        await db.scalars(
                            select(catalog_models_module.StoreLocation.id)
                            .where(
                                catalog_models_module.StoreLocation.city_id == 1,
                                catalog_models_module.StoreLocation.is_active,
                            )
                            .order_by(catalog_models_module.StoreLocation.id)
                            .limit(10)
                        )
                    ).all()
                )

        response = client.post(
            "/api/auth/telegram",
            json={"init_data": build_init_data(telegram_id=telegram_id)},
        )
        if response.status_code == 202:
            response = client.post(
                "/api/auth/register",
                json={
                    "init_data": build_init_data(telegram_id=telegram_id),
                    "city_id": 1,
                    "selected_location_ids": client.portal.call(default_favorites),
                },
            )
        assert response.status_code == 200
        # Cookies проверяются раньше заголовка, поэтому разные пользователи
        # в одном клиенте различаются только по Bearer.
        client.cookies.clear()
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return _login


async def _create_catalog() -> dict[str, int]:
    """Создаёт и возвращает тестовые данные каталога."""
    async with AsyncSessionLocal() as db:
        store_id = await db.scalar(
            select(catalog_models_module.Store.id).where(
                catalog_models_module.Store.code == "magnit"
            )
        )
        location_id = await db.scalar(
            select(catalog_models_module.StoreLocation.id).where(
                catalog_models_module.StoreLocation.external_id == "860497"
            )
        )
        now = database_module.utc_now()
        app_sweets = await db.scalar(
            select(AppCategory).where(AppCategory.code == "sweets")
        )
        app_dairy = await db.scalar(
            select(AppCategory).where(AppCategory.code == "dairy")
        )
        sweets = Category(
            store_id=store_id,
            external_id="cat-sweets",
            name="Сладости",
            app_category_id=app_sweets.id,
        )
        dairy = Category(
            store_id=store_id,
            external_id="cat-dairy",
            name="Молочное",
            app_category_id=app_dairy.id,
        )
        db.add_all([sweets, dairy])
        await db.flush()
        products = {
            "chocolate": Product(
                store_id=store_id,
                category_id=sweets.id,
                app_category_id=app_sweets.id,
                external_id="p-1",
                name="Тёмный ШОКОЛАД 70%",
                current_price_kopecks=12999,
                previous_price_kopecks=19999,
                discount_percent=Decimal("35"),
                in_stock=True,
                last_checked=now - timedelta(hours=2),
                catalog_location_id=location_id,
            ),
            "candy": Product(
                store_id=store_id,
                category_id=sweets.id,
                app_category_id=app_sweets.id,
                external_id="p-2",
                name="Конфеты_ассорти",
                current_price_kopecks=35000,
                discount_percent=Decimal("0"),
                in_stock=False,
                last_checked=now - timedelta(hours=1),
                catalog_location_id=location_id,
            ),
            "milk": Product(
                store_id=store_id,
                category_id=dairy.id,
                app_category_id=app_dairy.id,
                external_id="p-3",
                name="Молоко 3,2%",
                current_price_kopecks=8950,
                previous_price_kopecks=9950,
                discount_percent=Decimal("10"),
                in_stock=True,
                last_checked=now - timedelta(hours=3),
                catalog_location_id=location_id,
            ),
            "unknown": Product(
                store_id=store_id,
                category_id=dairy.id,
                app_category_id=app_dairy.id,
                external_id="p-4",
                name="Кефир",
            ),
        }
        db.add_all(products.values())
        await db.flush()
        db.add_all(
            catalog_models_module.ProductOffer(
                product_id=product.id,
                location_id=location_id,
                current_price_kopecks=product.current_price_kopecks,
                previous_price_kopecks=product.previous_price_kopecks,
                discount_percent=product.discount_percent,
                in_stock=product.in_stock,
                last_checked=product.last_checked,
            )
            for product in products.values()
        )
        await db.commit()
        return {
            "store": store_id,
            "sweets": app_sweets.id,
            "dairy": app_dairy.id,
            "source_sweets": sweets.id,
            "source_dairy": dairy.id,
            **{name: product.id for name, product in products.items()},
        }


@pytest.fixture
def catalog(client: TestClient) -> dict[str, int]:
    """Небольшой каталог Магнита, ID записей доступны по коротким именам."""
    return client.portal.call(_create_catalog)


@pytest.fixture
def request_cookie_headers():
    """Очищает и возвращает список заголовков cookies."""
    REQUEST_COOKIE_HEADERS.clear()
    return REQUEST_COOKIE_HEADERS
