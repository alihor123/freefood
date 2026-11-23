from sqlalchemy import func, select

from app.catalog.models import StoreLocation
from app.config import settings
from app.database import AsyncSessionLocal
from app.auth.models import User
from app.favorites.models import FavoriteLocation


def test_selection_limit_uses_full_active_store_count(
    client, init_data_factory, catalog, monkeypatch
):
    """Проверяет лимит выбора по полному числу активных магазинов."""
    monkeypatch.setattr(settings, "FAVORITE_LOCATIONS_LIMIT_PER_STORE", 9999)
    monkeypatch.setattr(settings, "EXPANDED_CITY_CODES", "khanty-mansiysk")

    async def add_locations():
        """Добавляет магазины и избранное для проверки границы лимита."""
        async with AsyncSessionLocal() as db:
            db.add_all(
                StoreLocation(
                    store_id=catalog["store"],
                    city_id=1,
                    external_id=f"effective-limit-{index}",
                    address=f"Лимитная улица, {index}",
                )
                for index in range(3)
            )
            await db.commit()
            return await db.scalar(
                select(func.count(StoreLocation.id)).where(
                    StoreLocation.store_id == catalog["store"],
                    StoreLocation.city_id == 1,
                    StoreLocation.is_active,
                )
            )

    active_count = client.portal.call(add_locations)
    init_data = init_data_factory(telegram_id=918273680)

    stores = client.post(
        "/api/registration/stores",
        json={"init_data": init_data, "city_id": 1},
    )
    assert stores.status_code == 200
    store = next(item for item in stores.json()["items"] if item["id"] == catalog["store"])
    assert store["total_locations"] == active_count
    assert store["selection_limit"] == active_count
    assert stores.json()["limit"] == 9999

    locations = client.post(
        "/api/registration/locations",
        json={
            "init_data": init_data,
            "city_id": 1,
            "store_id": catalog["store"],
            "search": "Лимитная улица, 0",
            "selected_location_ids": [999999],
        },
    )
    assert locations.status_code == 200
    assert locations.json()["total"] == 1
    assert locations.json()["selection_limit"] == active_count
    assert locations.json()["selected_count"] == 0


def test_inactive_favorite_does_not_consume_selection_limit(
    client, init_data_factory, catalog, monkeypatch
):
    """Проверяет, что неактивный избранный магазин не занимает лимит выбора."""
    monkeypatch.setattr(settings, "FAVORITE_LOCATIONS_LIMIT_PER_STORE", 1)

    async def add_locations_and_inactive_favorite(telegram_id: int):
        """Добавляет магазины и избранное для проверки границы лимита."""
        async with AsyncSessionLocal() as db:
            active = StoreLocation(
                store_id=catalog["store"],
                city_id=1,
                external_id="active-with-stale-favorite",
                address="Актуальная улица, 1",
            )
            inactive = StoreLocation(
                store_id=catalog["store"],
                city_id=1,
                external_id="inactive-with-stale-favorite",
                address="Неактивная улица, 1",
                is_active=False,
            )
            db.add_all([active, inactive])
            await db.flush()
            user = await db.scalar(select(User).where(User.telegram_id == telegram_id))
            db.add(FavoriteLocation(user_id=user.id, location_id=inactive.id))
            await db.commit()
            return active.id

    telegram_id = 918273681
    registered = client.post(
        "/api/auth/register",
        json={
            "init_data": init_data_factory(telegram_id=telegram_id),
            "city_id": 1,
            "selected_location_ids": [],
        },
    )
    assert registered.status_code == 200
    active_id = client.portal.call(add_locations_and_inactive_favorite, telegram_id)

    response = client.put(
        f"/api/favorite-locations/{active_id}",
        headers={"Authorization": f"Bearer {registered.json()['access_token']}"},
        json={"selected": True},
    )

    assert response.status_code == 200
