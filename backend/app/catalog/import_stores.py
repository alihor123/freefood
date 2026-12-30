"""Безопасный ручной импорт точек четырёх торговых сетей."""

import argparse
import asyncio
import csv
import json
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Store, StoreLocation
from app.cities.models import City
from app.database import AsyncSessionLocal, engine


STORE_CODES = {"lenta", "monetka", "pyaterochka", "perekrestok"}
LENTA_BRANDS = {"lenta": "lo", "monetka": "mntk"}
LENTA_GROCERY_TYPES = {"hypermarket", "supermarket", "AL", "EC"}


def normalize_retail_id(value: object) -> str:
    """Нормализует числовой ID из API Ленты."""
    result = str(value).strip()
    if not result:
        raise ValueError("У точки пустой внешний ID")
    return result.lstrip("0") or "0" if result.isdigit() else result


def _validate_point(raw: dict[str, Any], city_code: str) -> dict[str, Any]:
    """Проверяет обязательные поля и явно подтверждённый продуктовый тип."""
    external_id = str(raw.get("external_id") or "").strip()
    address = str(raw.get("address") or "").strip()
    if not external_id or not address:
        raise ValueError("У каждой точки должны быть external_id и address")
    if raw.get("city_code") != city_code:
        raise ValueError(f"Точка {external_id}: city_code не совпадает с выбранным городом")
    if raw.get("is_grocery") is not True:
        raise ValueError(f"Точка {external_id}: is_grocery должен быть true после проверки")

    latitude = raw.get("latitude")
    longitude = raw.get("longitude")
    if (latitude is None) != (longitude is None):
        raise ValueError(f"Точка {external_id}: координаты должны быть заданы парой")
    if latitude is not None:
        if isinstance(latitude, bool) or isinstance(longitude, bool):
            raise ValueError(f"Точка {external_id}: координаты должны быть числами")
        try:
            latitude, longitude = float(latitude), float(longitude)
        except (TypeError, ValueError) as error:
            raise ValueError(f"Точка {external_id}: некорректные координаты") from error
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError(f"Точка {external_id}: координаты вне допустимого диапазона")

    return {
        "external_id": external_id,
        "address": address,
        "city_code": city_code,
        "is_grocery": True,
        "latitude": latitude,
        "longitude": longitude,
        "store_type": str(raw.get("store_type") or "1"),
    }


def parse_file(path: Path, city_code: str) -> list[dict[str, Any]]:
    """Читает подготовленный JSON или CSV UTF-8 файл адресов."""
    if path.suffix.casefold() == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        raw_points = data.get("points") if isinstance(data, dict) else data
    elif path.suffix.casefold() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as file:
            raw_points = list(csv.DictReader(file))
            for point in raw_points:
                point["is_grocery"] = point.get("is_grocery", "").strip().casefold() == "true"
    else:
        raise ValueError("Файл должен иметь расширение .json или .csv")
    if not isinstance(raw_points, list):
        raise ValueError("В файле ожидается список points")

    points = [_validate_point(point, city_code) for point in raw_points]
    seen: dict[str, dict[str, Any]] = {}
    for point in points:
        previous = seen.get(point["external_id"])
        if previous is not None and previous != point:
            raise ValueError(f"Неоднозначные данные для ID {point['external_id']}")
        seen[point["external_id"]] = point
    return list(seen.values())


async def fetch_lenta_points(store_code: str, city_name: str) -> list[dict[str, Any]]:
    """Получает продуктовые точки Ленты/Монетки и сверяет название города."""
    brand = LENTA_BRANDS[store_code]
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(
            "https://integration.api.lenta.com/v1/stores",
            params={"retailBrand": brand},
        )
        response.raise_for_status()
        data = response.json()
    stores = data.get("stores") if isinstance(data, dict) else None
    if not isinstance(stores, list):
        raise ValueError("API Ленты вернул ответ без списка stores")

    points = []
    allowed_types = {"MM"} if store_code == "monetka" else LENTA_GROCERY_TYPES
    for item in stores:
        if not isinstance(item, dict) or item.get("type") not in allowed_types:
            continue
        if item.get("cityName") != city_name:
            continue
        if not item.get("id") or not item.get("address"):
            continue
        points.append({
            "external_id": normalize_retail_id(item["id"]),
            "address": str(item["address"]).strip(),
            "latitude": item.get("lat"),
            "longitude": item.get("long"),
            "store_type": str(item.get("type", "1")),
        })
    return points


async def import_points(
    db: AsyncSession,
    *,
    store_code: str,
    city_code: str,
    points: list[dict[str, Any]],
    apply: bool = False,
    activate_reviewed: bool = False,
) -> tuple[int, int, int]:
    """Показывает план импорта либо обновляет точки, оставляя новые выключенными."""
    if store_code not in STORE_CODES:
        raise ValueError(f"Неизвестный код сети: {store_code}")
    if activate_reviewed and not apply:
        raise ValueError("Активация требует --apply")

    stores = list(await db.scalars(select(Store).where(Store.code == store_code)))
    cities = list(await db.scalars(select(City).where(City.code == city_code)))
    if len(stores) != 1:
        raise ValueError(f"Для сети {store_code} найдено записей: {len(stores)}")
    if len(cities) != 1:
        raise ValueError(f"Для города {city_code} найдено записей: {len(cities)}")
    store, city = stores[0], cities[0]
    normalized = [_validate_point(point, city_code) for point in points]
    by_id: dict[str, dict[str, Any]] = {}
    for point in normalized:
        external_id = point["external_id"]
        if store_code in LENTA_BRANDS:
            external_id = normalize_retail_id(external_id)
        if external_id in by_id and by_id[external_id] != point:
            raise ValueError(f"Неоднозначные данные для ID {external_id}")
        point["external_id"] = external_id
        by_id[external_id] = point

    existing_rows = list(await db.scalars(
        select(StoreLocation).where(
            StoreLocation.store_id == store.id,
            StoreLocation.external_id.in_(by_id or {"__none__"}),
        )
    ))
    existing = {row.external_id: row for row in existing_rows}
    added = sum(external_id not in existing for external_id in by_id)
    activated = 0
    for external_id, point in by_id.items():
        row = existing.get(external_id)
        if row is None:
            if apply:
                db.add(StoreLocation(
                    store_id=store.id,
                    city_id=city.id,
                    external_id=external_id,
                    address=point["address"],
                    latitude=point["latitude"],
                    longitude=point["longitude"],
                    store_type=point["store_type"],
                    is_active=False,
                ))
            continue
        if row.city_id != city.id:
            raise ValueError(f"ID {external_id}: точка уже привязана к другому городу")
        address_was_reviewed = row.address == point["address"]
        if row.is_active and not address_was_reviewed:
            raise ValueError(f"ID {external_id}: изменился адрес активной точки, проверьте сопоставление")
        if apply:
            row.city_id = city.id
            row.address = point["address"]
            row.latitude = point["latitude"]
            row.longitude = point["longitude"]
            row.store_type = point["store_type"]
            # У справочных адресов нет кода магазина для запросов цен.
            if row.store_type == "directory":
                row.is_active = False
            elif activate_reviewed and address_was_reviewed:
                row.is_active = True
                activated += 1
    if activate_reviewed and activated:
        store.is_active = True
    if apply:
        await db.flush()
    return len(by_id), added, activated


async def main() -> None:
    """Запускает сухую сверку или явно подтверждённую запись в БД."""
    parser = argparse.ArgumentParser(description="Безопасный импорт точек магазинов.")
    parser.add_argument("--store", required=True, choices=sorted(STORE_CODES))
    parser.add_argument("--city", required=True, help="Точный City.code из базы")
    parser.add_argument("--file", type=Path, help="Подготовленный JSON или CSV")
    parser.add_argument("--apply", action="store_true", help="Записать изменения")
    parser.add_argument(
        "--activate-reviewed", action="store_true",
        help="Активировать только существующие точки с совпавшим адресом",
    )
    args = parser.parse_args()
    try:
        async with AsyncSessionLocal() as db:
            city_name = await db.scalar(select(City.name).where(City.code == args.city))
            if city_name is None:
                raise ValueError(f"Город с кодом {args.city} не найден")
            await db.rollback()  # Не держим транзакцию во время запроса к сети.
            if args.file:
                points = parse_file(args.file, args.city)
            elif args.store in LENTA_BRANDS:
                points = await fetch_lenta_points(args.store, city_name)
                points = [
                    {**point, "city_code": args.city, "is_grocery": True}
                    for point in points
                ]
            else:
                raise ValueError("Для этой сети передайте подготовленный --file")
            if not args.apply:
                for point in points:
                    print(f"{point['external_id']}: {point['address']}")
            total, added, activated = await import_points(
                db,
                store_code=args.store,
                city_code=args.city,
                points=points,
                apply=args.apply,
                activate_reviewed=args.activate_reviewed,
            )
            if args.apply:
                await db.commit()
            print(
                f"{'Записано' if args.apply else 'Проверено'}: {total}; "
                f"новых: {added}; активировано: {activated}"
            )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
