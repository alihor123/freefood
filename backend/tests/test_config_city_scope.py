from sqlalchemy import select

from app.auth.models import User
from app.catalog.models import StoreLocation
from app.catalog.sync import _active_locations, _catalog_cities
from app.cities.models import CityCatalogState
from app.config import Settings, settings
from app.database import AsyncSessionLocal, utc_now


def test_city_pilot_codes_trim_deduplicate_and_skip_blanks():
    """Проверяет очистку, дедупликацию и пропуск пустых кодов городов."""
    configured = Settings(
        JWT_SECRET_KEY="test-jwt-secret",
        CITY_PILOT_CODES=" moscow, , khanty-mansiysk,moscow ,, ",
    )

    assert configured.city_pilot_codes == ("moscow", "khanty-mansiysk")
    assert configured.CITY_PILOT_CODES == "moscow,khanty-mansiysk"


def test_existing_user_disabled_city_is_excluded_from_catalog_scope(
    client, catalog, login, monkeypatch
):
    """Проверяет исключение отключённого города из области обхода каталога."""
    headers = login()

    async def add_existing_user_city_data():
        """Создаёт тестовые данные отключённого города для пользователя."""
        async with AsyncSessionLocal() as db:
            user = await db.scalar(select(User).where(User.external_id == 123456789))
            assert user is not None
            user.city_id = 2
            location = StoreLocation(
                store_id=catalog["store"],
                city_id=2,
                external_id="disabled-city-test-location",
                address="Москва, Пилотная, 1",
            )
            db.add(location)
            db.add(
                CityCatalogState(
                    city_id=2,
                    store_id=catalog["store"],
                    status="ready",
                    updated_at=utc_now(),
                    last_success_at=utc_now(),
                )
            )
            await db.commit()
            return location.id

    disabled_location_id = client.portal.call(add_existing_user_city_data)
    monkeypatch.setattr(settings, "CITY_PILOT_CODES", " khanty-mansiysk, , ")

    active_locations = client.portal.call(_active_locations)
    assert disabled_location_id not in {location.id for location in active_locations}
    assert 2 not in client.portal.call(_catalog_cities)

    city_status = client.get("/api/cities/current/status", headers=headers)
    assert city_status.status_code == 200
    assert city_status.json()["city"]["id"] == 2
    assert city_status.json()["status"] == "failed"
