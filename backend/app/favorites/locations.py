import random

from fastapi import HTTPException
from sqlalchemy import case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.catalog.models import Store, StoreLocation, normalize_search_text
from app.cities.models import City
from app.cities.availability import city_is_enabled_query
from app.config import settings
from app.favorites.models import FavoriteLocation, UserCitySettings


def _limit() -> int:
    """Возвращает настроенный лимит адресов одной сети."""
    return settings.FAVORITE_LOCATIONS_LIMIT_PER_STORE


def _selection_limit(location_count: int) -> int:
    """Ограничивает выбор числом активных точек сети в городе."""
    return min(_limit(), location_count)


async def _selection_limit_for_city(city_id: int, location_count: int, db: AsyncSession) -> int:
    """В расширенном городе разрешает выбрать все доступные точки сети."""
    city_code = await db.scalar(select(City.code).where(City.id == city_id))
    if city_code and settings.is_expanded_city_code(city_code):
        return location_count
    return _selection_limit(location_count)


async def list_stores(
    city_id: int, db: AsyncSession, selected_ids: list[int] | None = None
) -> dict:
    """Возвращает сети, доступные в городе, и выбранные точки."""
    rows = (
        await db.execute(
            select(
                Store.id,
                Store.name,
                Store.logo_url,
                func.count(StoreLocation.id).label("total_locations"),
                func.count(StoreLocation.id).filter(StoreLocation.is_active).label("active_locations"),
            )
            .join(StoreLocation, StoreLocation.store_id == Store.id)
            .join(City, City.id == StoreLocation.city_id)
            .where(
                StoreLocation.city_id == city_id,
                StoreLocation.is_active | (StoreLocation.store_type == "directory"),
                Store.is_active,
                city_is_enabled_query(),
            )
            .group_by(Store.id, Store.name, Store.logo_url)
            .having(func.count(StoreLocation.id).filter(StoreLocation.is_active) > 0)
            .order_by(Store.name)
        )
    ).all()
    selected_ids = selected_ids or []
    selected_by_store: dict[int, list[int]] = {}
    if selected_ids:
        selected_rows = (
            await db.execute(
                select(StoreLocation.store_id, StoreLocation.id).where(
                    StoreLocation.id.in_(selected_ids),
                    StoreLocation.city_id == city_id,
                    StoreLocation.is_active,
                    Store.is_active,
                )
                .join(Store, Store.id == StoreLocation.store_id)
                .join(City, City.id == StoreLocation.city_id)
            )
        ).all()
        for store_id, location_id in selected_rows:
            selected_by_store.setdefault(store_id, []).append(location_id)
    return {
        "items": [
            {
                "id": row.id,
                "name": row.name,
                "logo_url": row.logo_url,
                "selected_location_ids": selected_by_store.get(row.id, []),
                "total_locations": row.total_locations,
                "active_locations": row.active_locations,
                "selection_limit": await _selection_limit_for_city(city_id, row.active_locations, db),
            }
            for row in rows
        ],
        "limit": _limit(),
    }


async def location_page(
    city_id: int,
    store_id: int,
    db: AsyncSession,
    *,
    search: str | None,
    page: int,
    page_size: int,
    selected_ids: list[int] | None = None,
) -> dict:
    """Возвращает страницу активных точек сети с отмеченным избранным."""
    common = [
        StoreLocation.city_id == city_id,
        StoreLocation.store_id == store_id,
        Store.is_active,
        city_is_enabled_query(),
    ]
    # Неподключённые адреса показываем для справки, без учёта в лимите.
    base_conditions = [*common, StoreLocation.is_active]
    conditions = [*common, StoreLocation.is_active | (StoreLocation.store_type == "directory")]
    total_locations = await db.scalar(
        select(func.count(StoreLocation.id))
        .join(Store)
        .join(City, City.id == StoreLocation.city_id)
        .where(*base_conditions)
    ) or 0
    if search:
        # SQLite не меняет регистр кириллицы, поэтому сравниваем нормализованные адреса.
        candidates = await db.execute(
            select(StoreLocation.id, StoreLocation.address)
            .join(Store)
            .join(City, City.id == StoreLocation.city_id)
            .where(*conditions)
        )
        needle = normalize_search_text(search.strip())
        matching_ids = [
            location_id
            for location_id, address in candidates
            if needle in normalize_search_text(address)
        ]
        conditions.append(StoreLocation.id.in_(matching_ids))

    selected_ids = set(selected_ids or [])
    if selected_ids:
        valid_selected_ids = set(
            (await db.scalars(
                select(StoreLocation.id)
                .join(Store)
                .join(City, City.id == StoreLocation.city_id)
                .where(*base_conditions, StoreLocation.id.in_(selected_ids))
            )).all()
        )
        selected_ids = valid_selected_ids
    total = (
        await db.scalar(
            select(func.count(StoreLocation.id))
            .join(Store)
            .join(City, City.id == StoreLocation.city_id)
            .where(*conditions)
        )
        or 0
    )
    rows = (
        await db.execute(
            select(StoreLocation.id, StoreLocation.address, StoreLocation.is_active)
            .join(Store)
            .join(City, City.id == StoreLocation.city_id)
            .where(*conditions)
            .order_by(
                case((StoreLocation.id.in_(selected_ids), 0), else_=1),
                StoreLocation.is_active.desc(),
                StoreLocation.address,
                StoreLocation.id,
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return {
        "items": [
            {
                "id": row.id,
                "address": row.address,
                "is_active": row.is_active,
                "is_selected": row.id in selected_ids,
            }
            for row in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
        "limit": _limit(),
        "selection_limit": await _selection_limit_for_city(city_id, total_locations, db),
        "selected_count": len(selected_ids),
    }


async def replace_favorites(
    db: AsyncSession,
    user: User,
    city_id: int,
    selected_location_ids: list[int],
    randomize: bool = False,
) -> None:
    """Заменяет избранные точки; транзакцию фиксирует вызывающий код."""
    if randomize:
        locations = (
            await db.execute(
                select(StoreLocation.id, StoreLocation.store_id)
                .join(Store)
                .where(
                    StoreLocation.city_id == city_id,
                    StoreLocation.is_active,
                    Store.is_active,
                )
            )
        ).all()
    else:
        locations = (
            await db.execute(
                select(StoreLocation.id, StoreLocation.store_id)
                .join(Store)
                .where(
                    StoreLocation.id.in_(selected_location_ids),
                    StoreLocation.city_id == city_id,
                    StoreLocation.is_active,
                    Store.is_active,
                )
            )
        ).all()
    if not randomize and len(locations) != len(set(selected_location_ids)):
        raise HTTPException(status_code=400, detail="Выбрана недоступная точка")
    grouped: dict[int, list[int]] = {}
    for location_id, store_id in locations:
        grouped.setdefault(store_id, []).append(location_id)
    if randomize:
        grouped = {
            store_id: random.sample(ids, min(len(ids), await _selection_limit_for_city(city_id, len(ids), db)))
            for store_id, ids in grouped.items()
        }
    else:
        for store_id, ids in grouped.items():
            location_count = await db.scalar(
                select(func.count(StoreLocation.id))
                .join(Store)
                .where(
                    StoreLocation.city_id == city_id,
                    StoreLocation.store_id == store_id,
                    StoreLocation.is_active,
                    Store.is_active,
                )
            ) or 0
            if len(ids) > await _selection_limit_for_city(city_id, location_count, db):
                raise HTTPException(
                    status_code=400, detail="Превышен лимит избранных точек сети"
                )
    await db.execute(
        FavoriteLocation.__table__.delete().where(
            FavoriteLocation.user_id == user.id,
            FavoriteLocation.location_id.in_(
                select(StoreLocation.id).where(StoreLocation.city_id == city_id)
            ),
        )
    )
    if await db.get(UserCitySettings, (user.id, city_id)) is None:
        db.add(UserCitySettings(user_id=user.id, city_id=city_id))
    db.add_all(
        FavoriteLocation(user_id=user.id, location_id=location_id)
        for ids in grouped.values()
        for location_id in ids
    )


async def set_favorite(
    db: AsyncSession, user: User, location_id: int, selected: bool
) -> None:
    """Добавляет или удаляет точку, проверяя лимит сети."""
    row = (
        await db.execute(
            select(StoreLocation.id, StoreLocation.store_id, StoreLocation.city_id)
            .join(Store)
            .where(
                StoreLocation.id == location_id,
                StoreLocation.is_active,
                Store.is_active,
            )
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Точка не найдена")
    # Блокируем запись пользователя до проверки лимита, чтобы параллельные запросы его не превысили.
    await db.execute(
        update(User).where(User.id == user.id).values(city_id=User.city_id)
    )
    await db.refresh(user, ["city_id"])
    if row.city_id != user.city_id:
        raise HTTPException(status_code=404, detail="Точка не найдена")
    existing = await db.scalar(
        select(FavoriteLocation.id).where(
            FavoriteLocation.user_id == user.id,
            FavoriteLocation.location_id == location_id,
        )
    )
    if selected and existing is None:
        count = (
            await db.scalar(
                select(func.count(FavoriteLocation.location_id))
                .join(StoreLocation, StoreLocation.id == FavoriteLocation.location_id)
                .join(Store, Store.id == StoreLocation.store_id)
                .where(
                    FavoriteLocation.user_id == user.id,
                    StoreLocation.store_id == row.store_id,
                    StoreLocation.city_id == row.city_id,
                    StoreLocation.is_active,
                    Store.is_active,
                )
            )
            or 0
        )
        location_count = await db.scalar(
            select(func.count(StoreLocation.id))
            .join(Store)
            .where(
                StoreLocation.store_id == row.store_id,
                StoreLocation.city_id == row.city_id,
                StoreLocation.is_active,
                Store.is_active,
            )
        ) or 0
        if count >= await _selection_limit_for_city(row.city_id, location_count, db):
            raise HTTPException(
                status_code=409, detail="Достигнут лимит избранных точек сети"
            )
        db.add(FavoriteLocation(user_id=user.id, location_id=location_id))
    elif not selected and existing is not None:
        await db.execute(
            FavoriteLocation.__table__.delete().where(
                FavoriteLocation.user_id == user.id,
                FavoriteLocation.location_id == location_id,
            )
        )
    await db.commit()


async def registration_user(
    init_data: str, db: AsyncSession, platform: str = "telegram"
) -> User | None:
    """Проверяет данные платформы и ищет существующий профиль."""
    if platform == "vk":
        from app.auth.vk import verify_vk_init_data

        payload = verify_vk_init_data(init_data)
        external_id = payload["external_id"] if payload else None
    else:
        from app.auth.telegram import verify_telegram_init_data

        payload = verify_telegram_init_data(init_data)
        external_id = payload["telegram_id"] if payload else None
    if payload is None:
        provider = "VK" if platform == "vk" else "Telegram"
        raise HTTPException(status_code=401, detail=f"Некорректные данные {provider}")
    return await db.scalar(
        select(User).where(User.platform == platform, User.external_id == external_id)
    )


async def city_directory(
    search: str | None, page: int, page_size: int, db: AsyncSession
) -> dict:
    """Возвращает страницу городов с активными точками магазинов."""
    from app.cities.availability import city_has_locations

    query = select(City).where(city_has_locations())
    rows = list((await db.scalars(query.order_by(City.name))).all())
    if search:
        needle = normalize_search_text(search.strip())
        rows = [city for city in rows if needle in normalize_search_text(city.name)]
    total = len(rows)
    rows = rows[(page - 1) * page_size : page * page_size]
    return {
        "items": [
            {"id": city.id, "name": city.name, "region": city.region} for city in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
    }
