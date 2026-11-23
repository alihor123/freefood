from decimal import Decimal
from sqlalchemy import func, select

from app.auth.models import User
from app.catalog.models import Product, ProductOffer, StoreLocation
from app.config import settings
from app.database import AsyncSessionLocal, utc_now
from app.favorites.models import FavoriteLocation
from app.notifications.models import Notification
from app.notifications.creation import create_offer_notifications
from app.tracking.models import TrackingRule


async def _favorite_state(telegram_id: int):
    """Создаёт данные регистрации для проверки выбора магазинов."""
    async with AsyncSessionLocal() as db:
        user = await db.scalar(select(User).where(User.telegram_id == telegram_id))
        if user is None:
            return None, []
        rows = (
            await db.scalars(
                select(FavoriteLocation.location_id)
                .where(FavoriteLocation.user_id == user.id)
                .order_by(FavoriteLocation.location_id)
            )
        ).all()
        return user.id, list(rows)


def test_skip_registration_randomly_selects_at_most_the_limit_and_is_stable(
    client, init_data_factory, catalog
):
    """Проверяет случайный стабильный выбор магазинов в пределах лимита при пропуске регистрации."""
    telegram_id = 918273645
    init_data = init_data_factory(telegram_id=telegram_id)
    response = client.post(
        "/api/auth/register",
        json={"init_data": init_data, "city_id": 1, "skip": True},
    )

    assert response.status_code == 200
    user_id, favorite_ids = client.portal.call(_favorite_state, telegram_id)
    assert user_id == response.json()["user"]["id"]

    async def expected_random_count():
        """Создаёт данные регистрации для проверки выбора магазинов."""
        async with AsyncSessionLocal() as db:
            counts = (
                await db.execute(
                    select(StoreLocation.store_id, func.count(StoreLocation.id))
                    .where(StoreLocation.city_id == 1, StoreLocation.is_active)
                    .group_by(StoreLocation.store_id)
                )
            ).all()
            return sum(
                min(count, settings.FAVORITE_LOCATIONS_LIMIT_PER_STORE)
                for _, count in counts
            )

    assert len(favorite_ids) == client.portal.call(expected_random_count)

    repeated = client.post(
        "/api/auth/register",
        json={"init_data": init_data, "city_id": 1, "skip": True},
    )

    assert repeated.status_code == 200
    assert repeated.json()["user"]["id"] == user_id
    assert client.portal.call(_favorite_state, telegram_id) == (user_id, favorite_ids)


def test_registration_stores_returns_no_default_selection(
    client, init_data_factory, catalog
):
    """Проверяет сохранение выбранных магазинов без выбора по умолчанию."""
    response = client.post(
        "/api/registration/stores",
        json={
            "init_data": init_data_factory(telegram_id=918273651),
            "city_id": 1,
        },
    )

    assert response.status_code == 200
    assert response.json()["items"]
    assert all(item["selected_location_ids"] == [] for item in response.json()["items"])


def test_manual_registration_with_empty_selection_persists_zero_favorites(
    client, init_data_factory, catalog
):
    """Проверяет пустой список избранного после ручной регистрации."""
    telegram_id = 918273652
    response = client.post(
        "/api/auth/register",
        json={
            "init_data": init_data_factory(telegram_id=telegram_id),
            "city_id": 1,
            "selected_location_ids": [],
            "skip": False,
        },
    )

    assert response.status_code == 200
    assert client.portal.call(_favorite_state, telegram_id) == (
        response.json()["user"]["id"],
        [],
    )


def test_registration_rejects_location_from_another_city(
    client, init_data_factory, catalog
):
    """Проверяет отказ при регистрации с магазином из другого города."""
    async def add_other_city_location():
        """Создаёт данные регистрации для проверки выбора магазинов."""
        async with AsyncSessionLocal() as db:
            location = StoreLocation(
                store_id=catalog["store"],
                city_id=2,
                external_id="onboarding-other-city",
                address="Москва, Тверская",
            )
            db.add(location)
            await db.commit()
            return location.id

    location_id = client.portal.call(add_other_city_location)
    response = client.post(
        "/api/auth/register",
        json={
            "init_data": init_data_factory(telegram_id=918273646),
            "city_id": 1,
            "selected_location_ids": [location_id],
        },
    )

    assert response.status_code == 400
    assert client.portal.call(_favorite_state, 918273646) == (None, [])


def test_registration_location_search_matches_cyrillic_address(
    client, init_data_factory, catalog
):
    """Проверяет поиск магазина по кириллическому адресу при регистрации."""
    async def add_location():
        """Создаёт данные регистрации для проверки выбора магазинов."""
        async with AsyncSessionLocal() as db:
            location = StoreLocation(
                store_id=catalog["store"],
                city_id=1,
                external_id="onboarding-cyrillic-search",
                address="Тестовая улица, 1",
            )
            db.add(location)
            await db.commit()
            return location.id

    location_id = client.portal.call(add_location)
    response = client.post(
        "/api/registration/locations",
        json={
            "init_data": init_data_factory(telegram_id=918273647),
            "city_id": 1,
            "store_id": catalog["store"],
            "search": "Тестовая",
        },
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [location_id]


def test_manual_refresh_with_no_favorites_does_not_call_the_store(
    client, init_data_factory, catalog, monkeypatch
):
    """Проверяет отсутствие запроса к магазину при ручном обновлении без избранного."""
    from app.catalog import offer_refresh

    init_data = init_data_factory(telegram_id=918273648)
    registered = client.post(
        "/api/auth/register",
        json={
            "init_data": init_data,
            "city_id": 1,
            "selected_location_ids": [],
            "skip": False,
        },
    )
    assert registered.status_code == 200
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    calls = []

    async def fetch_product(*args, **kwargs):
        """Создаёт данные регистрации для проверки выбора магазинов."""
        calls.append((args, kwargs))
        raise AssertionError("Пустой список избранного не должен запускать запрос")

    monkeypatch.setattr(offer_refresh.magnit, "fetch_product", fetch_product)
    response = client.post(
        f"/api/products/{catalog['chocolate']}/offers/refresh",
        headers=headers,
        json={"after_location_id": 0},
    )

    assert response.status_code == 200
    assert response.json()["remaining_locations"] == 0
    assert calls == []


def test_favorite_toggle_enforces_limit_and_allows_repeated_removal(
    client, init_data_factory, catalog, monkeypatch
):
    """Проверяет лимит добавления избранного и повторное удаление."""
    from app.config import settings

    monkeypatch.setattr(settings, "FAVORITE_LOCATIONS_LIMIT_PER_STORE", 1)

    async def add_locations():
        """Создаёт данные регистрации для проверки выбора магазинов."""
        async with AsyncSessionLocal() as db:
            locations = [
                StoreLocation(
                    store_id=catalog["store"],
                    city_id=1,
                    external_id=f"favorite-cap-{index}",
                    address=f"Тестовый переулок, {index}",
                )
                for index in (1, 2)
            ]
            db.add_all(locations)
            await db.commit()
            return [location.id for location in locations]

    first_id, second_id = client.portal.call(add_locations)
    registered = client.post(
        "/api/auth/register",
        json={
            "init_data": init_data_factory(telegram_id=918273649),
            "city_id": 1,
            "selected_location_ids": [first_id],
        },
    )
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}

    capped = client.put(
        f"/api/favorite-locations/{second_id}",
        headers=headers,
        json={"selected": True},
    )
    assert capped.status_code == 409

    removed = client.put(
        f"/api/favorite-locations/{first_id}",
        headers=headers,
        json={"selected": False},
    )
    assert removed.status_code == 200
    removed_again = client.put(
        f"/api/favorite-locations/{first_id}",
        headers=headers,
        json={"selected": False},
    )
    assert removed_again.status_code == 200
    selected = client.put(
        f"/api/favorite-locations/{second_id}",
        headers=headers,
        json={"selected": True},
    )
    assert selected.status_code == 200


def test_offer_notification_uses_each_users_own_favorite_locations(
    client, catalog
):
    """Проверяет уведомление по магазинам, выбранным конкретным пользователем."""
    async def create_users_and_observation():
        """Создаёт данные регистрации для проверки выбора магазинов."""
        async with AsyncSessionLocal() as db:
            first_location = await db.scalar(
                select(StoreLocation).where(
                    StoreLocation.external_id == "860497"
                )
            )
            second_location = StoreLocation(
                store_id=catalog["store"],
                city_id=1,
                external_id="notification-other-favorite",
                address="Избранная улица, 2",
            )
            db.add(second_location)
            users = [
                User(
                    telegram_id=918273650 + index,
                    first_name=f"User {index}",
                    city_id=1,
                    onboarding_completed=True,
                )
                for index in (1, 2)
            ]
            db.add_all(users)
            await db.flush()
            rules = [
                TrackingRule(
                    user_id=user.id,
                    product_id=catalog["chocolate"],
                    min_discount_percent=30,
                )
                for user in users
            ]
            db.add_all(rules)
            db.add_all(
                [
                    FavoriteLocation(
                        user_id=users[0].id, location_id=first_location.id
                    ),
                    FavoriteLocation(
                        user_id=users[1].id, location_id=second_location.id
                    ),
                ]
            )
            await db.flush()
            offer = ProductOffer(
                product_id=catalog["chocolate"],
                location_id=first_location.id,
                current_price_kopecks=9000,
                discount_percent=Decimal("40"),
                in_stock=True,
                last_checked=utc_now(),
            )
            await db.flush()
            count = await create_offer_notifications(
                db,
                "Магнит",
                [
                    (
                        await db.get(Product, catalog["chocolate"]),
                        offer,
                        first_location,
                        utc_now(),
                    )
                ],
                city_id=1,
            )
            await db.commit()
            notification_users = list(
                (
                    await db.scalars(
                        select(Notification.user_id).order_by(Notification.user_id)
                    )
                ).all()
            )
            return count, users[0].id, notification_users

    count, first_user_id, notification_users = client.portal.call(
        create_users_and_observation
    )
    assert count == 1
    assert notification_users == [first_user_id]
