import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.catalog.import_stores import import_points, normalize_retail_id, parse_file
from app.catalog.models import Store, StoreLocation
from app.cities.models import City
from app.database import Base


def _point(external_id="0100", address="ул. Тихая, 1", city_code="test-city"):
    return {
        "external_id": external_id,
        "address": address,
        "city_code": city_code,
        "is_grocery": True,
        "latitude": 61.0,
        "longitude": 69.0,
        "store_type": "supermarket",
    }


def test_normalize_retail_id_keeps_nonnumeric_ids():
    assert normalize_retail_id("0100") == "100"
    assert normalize_retail_id(" store-01 ") == "store-01"


def test_parse_file_requires_explicit_grocery_and_matching_city(tmp_path):
    path = tmp_path / "stores.json"
    path.write_text(
        '{"points": [{"external_id": "1", "address": "ул. Тихая, 1", '
        '"city_code": "test-city", "is_grocery": true}]}',
        encoding="utf-8",
    )
    assert parse_file(path, "test-city")[0]["external_id"] == "1"

    path.write_text(
        '{"points": [{"external_id": "1", "address": "зоомагазин", '
        '"city_code": "test-city", "is_grocery": false}]}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="is_grocery"):
        parse_file(path, "test-city")


def test_import_is_dry_by_default_idempotent_and_activation_is_explicit():
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            async with session_factory() as db:
                db.add_all([
                    City(id=10, name="Тест", region="Регион", code="test-city"),
                    Store(id=20, code="pyaterochka", name="Пятёрочка", is_active=False),
                    Store(id=21, code="lenta", name="Лента", is_active=False),
                ])
                await db.commit()

            async with session_factory() as db:
                total, added, activated = await import_points(
                    db,
                    store_code="pyaterochka",
                    city_code="test-city",
                    points=[_point()],
                )
                assert (total, added, activated) == (1, 1, 0)
                assert await db.scalar(select(func.count()).select_from(StoreLocation)) == 0

            async with session_factory() as db:
                await import_points(
                    db,
                    store_code="pyaterochka",
                    city_code="test-city",
                    points=[_point()],
                    apply=True,
                )
                await db.commit()
            async with session_factory() as db:
                row = await db.scalar(select(StoreLocation))
                assert row.external_id == "0100"
                assert row.is_active is False
                total, added, activated = await import_points(
                    db,
                    store_code="pyaterochka",
                    city_code="test-city",
                    points=[_point()],
                    apply=True,
                )
                assert (total, added, activated) == (1, 0, 0)
                await db.commit()

            async with session_factory() as db:
                row = await db.scalar(select(StoreLocation))
                other_city = City(
                    id=11, name="Другой город", region="Регион", code="other-city"
                )
                db.add(other_city)
                await db.flush()
                row.city_id = other_city.id
                await db.commit()
                with pytest.raises(ValueError, match="другому городу"):
                    await import_points(
                        db,
                        store_code="pyaterochka",
                        city_code="test-city",
                        points=[_point()],
                        apply=True,
                    )
                row.city_id = 10
                await db.commit()

            async with session_factory() as db:
                with pytest.raises(ValueError):
                    await import_points(
                        db,
                        store_code="pyaterochka",
                        city_code="test-city",
                        points=[_point()],
                        activate_reviewed=True,
                    )
                total, added, activated = await import_points(
                    db,
                    store_code="pyaterochka",
                    city_code="test-city",
                    points=[_point()],
                    apply=True,
                    activate_reviewed=True,
                )
                assert (total, added, activated) == (1, 0, 1)
                await db.commit()
                row = await db.scalar(select(StoreLocation))
                assert row.is_active is True
                store = await db.scalar(select(Store))
                assert store.is_active is True
                with pytest.raises(ValueError, match="изменился адрес"):
                    await import_points(
                        db, store_code="pyaterochka", city_code="test-city",
                        points=[_point(address="Другой дом")], apply=True,
                    )
                assert row.address == "ул. Тихая, 1"

            async with session_factory() as db:
                await import_points(
                    db,
                    store_code="lenta",
                    city_code="test-city",
                    points=[_point()],
                    apply=True,
                )
                await db.commit()
                row = await db.scalar(
                    select(StoreLocation).where(StoreLocation.store_id == 21)
                )
                assert row.external_id == "100"
        finally:
            await engine.dispose()

    asyncio.run(run())
