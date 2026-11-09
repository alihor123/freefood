"""Импортирует продуктовые точки Магнита и сопоставляет их с городами по ФИАС."""

import argparse
import asyncio
import csv
import json
import re
from pathlib import Path

from sqlalchemy import select

from app.catalog.adapters import magnit
from app.catalog.models import Store, StoreLocation
from app.cities.models import City
from app.database import AsyncSessionLocal, engine


GROCERY_TYPES = ("MM", "MM_MINI", "GM", "ME", "MO", "ZARYAD")
PILOT_CITIES = {
    "d680d1a9-ff89-42c0-b39f-143d2ffb520a": {
        "name": "Ханты-Мансийск",
        "region": "Ханты-Мансийский автономный округ — Югра",
        "code": "khanty-mansiysk",
    },
    "0c5b2444-70a0-4932-980c-b4dc0d3f02b5": {
        "name": "Москва",
        "region": "Москва",
        "code": "moscow",
    },
}
PILOT_BOXES = [(61.21, 68.75, 60.86, 69.48), (56.02, 36.75, 55.12, 37.99)]
RUSSIA_BOXES = [(82, 19, 41, 179.999), (74, -179.999, 50, -168)]


def _read_city_directory(path: Path | None) -> dict:
    """Читает названия городов и регионов из справочника ДаДата."""
    cities = {}
    if path is not None:
        with path.open(encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                fias_id = row["fias_id"]
                if fias_id and (row["city"] or row["region"]):
                    cities[fias_id] = {
                        "name": row["city"] or row["region"],
                        "region": row["region_with_type"]
                        if "region_with_type" in row
                        else f"{row['region']} {row['region_type']}".strip(),
                    }
    cities.update(PILOT_CITIES)
    return cities


def _region_key(region: str) -> str:
    """Приводит полные и сокращённые подписи одного региона к общему виду."""
    region = region.casefold().replace("ё", "е").split(" - ")[0]
    return " ".join(
        re.findall(
            r"[^\W\d_]+(?:-[^\W\d_]+)*",
            re.sub(r"\b(область|обл|республика|респ|край|город|г)\b", "", region),
        )
    )


def _address_city(name: str) -> str:
    """Убирает обозначение города из его названия в адресе."""
    name = re.sub(r"^(город|г\.?)(?:\s+)", "", name.casefold().replace("ё", "е"))
    return re.sub(r"\s+(город|г\.?)$", "", name).strip()


def _display_address(address: str, city_name: str, region: str) -> str:
    """Оставляет населённый пункт и адрес точки для показа пользователю."""
    parts = [part.strip() for part in address.split(",") if part.strip()]
    if parts and parts[0].isdigit():
        parts = parts[1:]
    city_key = _address_city(city_name)
    for index, part in enumerate(parts):
        if _address_city(part) == city_key:
            return ", ".join([city_name, *parts[index + 1 :]])
    if parts and _region_key(parts[0]) == _region_key(region):
        parts = parts[1:]
    return ", ".join(parts) or city_name


def _match_cities(points: list[dict], directory: dict) -> list[tuple[dict, str]]:
    """При неизвестном ФИАС сверяет название города и регион из адреса."""
    addresses = {
        (_region_key(city["region"]), _address_city(city["name"])): fias
        for fias, city in directory.items()
    }
    matched = []
    for item in points:
        fias = item["cityFiasId"]
        if fias in directory:
            matched.append((item, fias))
            continue
        parts = [part.strip() for part in item["address"].split(",")]
        region = _region_key(parts[0])
        for part in parts[:3]:
            candidate = addresses.get((region, _address_city(part)))
            if candidate is not None:
                matched.append((item, candidate))
                break
    return matched


async def _map_points(boxes: list[tuple[float, float, float, float]]) -> list[dict]:
    """Делит насыщенные участки карты и убирает дубли на их границах."""
    points = {}
    pending = list(reversed(boxes))
    while pending:
        north, west, south, east = pending.pop()
        try:
            batch = await magnit.fetch_locations(
                north=north,
                west=west,
                south=south,
                east=east,
                store_types=GROCERY_TYPES,
            )
        except magnit.LocationBoxTooLarge:
            if max(east - west, north - south) < 0.001:
                raise
            if east - west > north - south:
                middle = (west + east) / 2
                pending.extend(
                    [(north, middle, south, east), (north, west, south, middle)]
                )
            else:
                middle = (north + south) / 2
                pending.extend(
                    [(middle, west, south, east), (north, west, middle, east)]
                )
            continue
        for item in batch:
            external = item["externalId"]
            if (
                external.get("owner") == "OWNER_MAGNIT"
                and item.get("storeTypeV2") in GROCERY_TYPES
                and item.get("isActive") is True
                and item.get("cityFiasId")
                and item.get("address")
                and item.get("coordinates")
            ):
                points[external["storeCode"]] = item
    return list(points.values())


async def import_locations(
    points: list[dict], city_directory: dict
) -> tuple[int, int, int]:
    """Сохраняет подтверждённые адреса и сохраняет ID уже заведённых точек."""
    matched = _match_cities(points, city_directory)
    if not matched:
        raise ValueError("Карта Магнита не вернула точек с известным ФИАС города")

    async with AsyncSessionLocal() as db:
        store_id = await db.scalar(select(Store.id).where(Store.code == "magnit"))
        if store_id is None:
            raise ValueError("Сеть Магнит отсутствует в базе")
        cities = {city.fias_id: city for city in await db.scalars(select(City))}
        locations = {
            location.external_id: location
            for location in await db.scalars(
                select(StoreLocation).where(StoreLocation.store_id == store_id)
            )
        }
        city_ids = {fias_id for _, fias_id in matched}
        for fias_id, city_fields in city_directory.items():
            city = cities.get(fias_id)
            if city is None:
                city = City(fias_id=fias_id, **city_fields)
                cities[fias_id] = city
                db.add(city)
        await db.flush()

        added = 0
        for item, fias_id in matched:
            code = item["externalId"]["storeCode"]
            location = locations.get(code)
            if location is None:
                location = StoreLocation(store_id=store_id, external_id=code)
                db.add(location)
                locations[code] = location
                added += 1
            city = cities[fias_id]
            address = item["address"]
            location.city_id = city.id
            location.address = _display_address(address, city.name, city.region)
            location.latitude = item["coordinates"]["latitude"]
            location.longitude = item["coordinates"]["longitude"]
        await db.commit()
    return len(matched), added, len(city_ids)


async def main() -> None:
    """По умолчанию сверяет два тестовых города, либо читает готовый снимок."""
    parser = argparse.ArgumentParser(description="Импорт адресов Магнита.")
    parser.add_argument(
        "--directory", type=Path, help="CSV справочника городов для всей страны"
    )
    parser.add_argument(
        "--snapshot", type=Path, help="Читает готовый снимок без запросов к Магниту"
    )
    parser.add_argument("--export", type=Path, help="Только сохраняет снимок карты")
    args = parser.parse_args()
    try:
        if args.snapshot:
            data = json.loads(args.snapshot.read_text(encoding="utf-8"))
        else:
            city_directory = _read_city_directory(args.directory)
            points = await _map_points(RUSSIA_BOXES if args.directory else PILOT_BOXES)
            data = {"points": points, "cities": city_directory}
        if args.export:
            args.export.write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8"
            )
            print(f"Сохранено точек карты: {len(data['points'])}")
            return
        total, added, cities = await import_locations(data["points"], data["cities"])
        print(f"Городов: {cities}, сверено точек: {total}, добавлено: {added}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
