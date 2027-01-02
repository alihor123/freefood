"""Пакетная сверка адресов и проверка цен для новых точек по всей стране."""

import argparse
import asyncio
import json
from collections import defaultdict
from math import cos, hypot, radians
from pathlib import Path

import httpx
from sqlalchemy import select

from app.auth.models import User
from app.catalog.addresses import address_city, region_key, street_address
from app.catalog.check_store import confirmed_product
from app.catalog.import_stores import _validate_point, normalize_retail_id
from app.catalog.models import Store, StoreLocation
from app.catalog.store_directories import fetch_lenta_directory, fetch_perekrestok_directory
from app.catalog.sync import _save_offers
from app.cities.models import City
from app.database import AsyncSessionLocal, engine


NETWORKS = ("lenta", "perekrestok")


def city_key(name: str) -> str:
    return address_city(name.strip().replace("–", "-").replace("—", "-"))


def match_city(
    point: dict, by_name: dict[str, list[City]], coordinates: dict[int, list[tuple[float, float]]],
) -> City | None:
    """Сверяет название, регион и расстояние до уже известных точек города."""
    candidates = by_name.get(city_key(str(point.get("city") or "")), [])
    if point.get("region"):
        key = region_key(point["region"])
        candidates = [city for city in candidates if region_key(city.region) == key]
    latitude, longitude = point.get("latitude"), point.get("longitude")
    if latitude is None or longitude is None:
        return candidates[0] if len(candidates) == 1 else None
    try:
        lat, lon = float(latitude), float(longitude)
    except (ValueError, TypeError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None

    # Похожие названия и "город" витрины не всегда совпадают с фактическим адресом.
    longitude_scale = cos(radians(lat))
    nearby = [
        city for city in candidates if any(
            111 * hypot(lat - city_lat, (lon - city_lon) * longitude_scale) <= 25
            for city_lat, city_lon in coordinates.get(city.id, [])
        )
    ]
    if len(nearby) == 1:
        return nearby[0]
    if not nearby and point.get("region") and len(candidates) == 1 and not coordinates.get(candidates[0].id):
        return candidates[0]
    return None


async def sync_directory(code: str, points: list[dict], *, apply: bool) -> dict:
    """Добавляет найденные точки выключенными. Существующие ID сохраняются."""
    if code not in NETWORKS:
        raise ValueError(f"Справочник для сети {code} не поддерживается")
    async with AsyncSessionLocal() as db:
        store = await db.scalar(select(Store).where(Store.code == code))
        if store is None:
            raise ValueError(f"Сеть {code} отсутствует в базе. Примените миграции.")
        by_name = defaultdict(list)
        for city in await db.scalars(select(City)):
            by_name[city_key(city.name)].append(city)
        coordinates = defaultdict(list)
        reference_points = await db.execute(
            select(StoreLocation.city_id, StoreLocation.latitude, StoreLocation.longitude)
            .join(Store)
            .where(
                Store.code == "magnit", StoreLocation.is_active,
                StoreLocation.latitude.is_not(None), StoreLocation.longitude.is_not(None),
            )
        )
        for city_id, lat, lon in reference_points:
            coordinates[city_id].append((lat, lon))
        existing = {
            row.external_id: row for row in await db.scalars(
                select(StoreLocation).where(StoreLocation.store_id == store.id)
            )
        }

        matched_cities = set()
        unmatched, conflicts = [], []
        final_points = {}
        ids_with_conflicts = set()
        for source in points:
            key = str(source.get("external_id") or "").strip()
            if key and code == "lenta":
                key = normalize_retail_id(key)
            if not key.isascii() or not key.isdecimal() or len(key) > 128 or int(key) == 0:
                conflicts.append({"external_id": key, "reason": "некорректный ID"})
                continue
            if key in final_points and final_points[key] != source:
                ids_with_conflicts.add(key)
            final_points[key] = source

        added = matched = 0
        for key, source in final_points.items():
            if key in ids_with_conflicts:
                conflicts.append({"external_id": key, "reason": "два разных адреса по одному ID"})
                continue
            city = match_city(source, by_name, coordinates)
            if city is None:
                unmatched.append(source)
                continue
            try:
                # Валидатор также проверяет, что координаты заданы корректной парой.
                data = _validate_point({**source, "external_id": key, "city_code": city.code,
                                        "is_grocery": True}, city.code)
            except ValueError as exc:
                conflicts.append({"external_id": key, "reason": str(exc)})
                continue
            address = street_address(data["address"], city.name, city.region)
            row = existing.get(key)
            if row is not None and (
                row.city_id != city.id
                or street_address(row.address, city.name, city.region).casefold() != address.casefold()
            ):
                conflicts.append({"external_id": key, "reason": "ID в базе уже связан с другим адресом"})
                continue
            matched += 1
            matched_cities.add(city.id)
            if row is not None:
                if apply and not row.is_active:
                    # Возможность самовывоза может появиться в следующей выгрузке.
                    row.store_type = data["store_type"]
                continue
            added += 1
            if apply:
                db.add(StoreLocation(
                    store_id=store.id, city_id=city.id, external_id=key, address=address,
                    latitude=data["latitude"], longitude=data["longitude"],
                    store_type=data["store_type"], is_active=False,
                ))
        if apply:
            await db.commit()
        return {"source_points": len(points), "matched": matched, "cities": len(matched_cities),
                "added": added, "unmatched": unmatched, "conflicts": conflicts}


async def probe_pending(code: str, limit: int, *, delay: float = 1.0) -> dict:
    """Включает точку только после успешной проверки цены; готовый каталог не заменяет."""
    async with AsyncSessionLocal() as db:
        user_cities = set(await db.scalars(
            select(User.city_id).where(User.onboarding_completed.is_(True)).distinct()
        ))
        pending = list(await db.scalars(
            select(StoreLocation).join(Store).where(
                Store.code == code, StoreLocation.is_active.is_(False),
                StoreLocation.store_type != "directory",
            ).order_by(StoreLocation.city_id, StoreLocation.id)
        ))
    # Сначала берём города с пользователями и по одной точке в каждом городе.
    positions = defaultdict(int)
    ranked = []
    for location in pending:
        ranked.append((location.city_id not in user_cities, positions[location.city_id],
                       location.city_id, location))
        positions[location.city_id] += 1

    report = {"checked": 0, "activated": 0, "errors": []}
    for _, _, _, location in sorted(ranked, key=lambda row: row[:3])[:limit]:
        if report["checked"]:
            await asyncio.sleep(delay)
        report["checked"] += 1
        try:
            async with asyncio.timeout(60):
                sample = await confirmed_product(code, location.external_id)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            report["errors"].append({"external_id": location.external_id, "error": f"HTTP {status}"})
            if status in (403, 429):
                break
            continue
        except (httpx.RequestError, ValueError, TimeoutError) as exc:
            report["errors"].append({"external_id": location.external_id, "error": str(exc) or type(exc).__name__})
            continue

        async with AsyncSessionLocal() as db:
            row = await db.get(StoreLocation, location.id)
            if (
                row is None or row.is_active or row.store_type == "directory" or row.city_id != location.city_id
                or row.external_id != location.external_id or row.address != location.address
            ):
                continue
            store = await db.get(Store, row.store_id)
            await _save_offers(db, row, {sample.external_id: sample}, [], defer_tracking=True)
            row.is_active = True
            store.is_active = True
            await db.commit()
        report["activated"] += 1
    return report


def read_snapshot(path: Path) -> dict:
    if not path.exists():
        return {}
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(snapshot, dict) or any(
        not isinstance(rows, list) or not all(isinstance(point, dict) for point in rows)
        for rows in snapshot.values()
    ):
        raise ValueError("Ожидается JSON со списками точек по кодам сетей")
    return snapshot


def write_json(path: Path, payload: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", choices=(*NETWORKS, "all"), default="all")
    parser.add_argument("--snapshot", type=Path, required=True, help="Снимок источников и точки предыдущего обхода")
    parser.add_argument("--offline", action="store_true", help="Использовать сохранённые адреса без запроса справочников")
    parser.add_argument("--apply", action="store_true", help="Сохранить сопоставленные адреса")
    parser.add_argument("--probe", type=int, default=0, help="Сколько новых точек проверить в каждой сети")
    parser.add_argument("--report", type=Path, required=True, help="Отчёт, включая неразобранные адреса")
    args = parser.parse_args()
    if args.snapshot.resolve() == args.report.resolve():
        parser.error("--snapshot и --report должны указывать на разные файлы")
    if args.probe < 0 or (args.probe and not args.apply):
        parser.error("--probe требует --apply и числа от нуля")
    snapshot = read_snapshot(args.snapshot)
    report = {}
    try:
        for code in NETWORKS if args.store == "all" else (args.store,):
            errors = []
            points = snapshot.get(code, [])
            if not args.offline:
                try:
                    if code == "lenta":
                        points = await fetch_lenta_directory()
                    else:
                        points, errors = await fetch_perekrestok_directory(points)
                    if points:
                        snapshot[code] = points
                        write_json(args.snapshot, snapshot)
                except (httpx.HTTPError, ValueError) as exc:
                    errors.append(str(exc))
            if not points and not errors:
                errors.append("В снимке нет адресов этой сети")
            result = await sync_directory(code, points, apply=args.apply)
            if args.probe and not errors:
                result["probe"] = await probe_pending(code, args.probe)
            report[code] = {**result, "source_errors": errors}
            write_json(args.report, report)
            print(f"{code}: точек {result['source_points']}, сопоставлено {result['matched']}, "
                  f"городов {result['cities']}, новых {result['added']}")
            for error in errors:
                print(f"{code}: {error}")
            if "probe" in result:
                probe = result["probe"]
                print(f"{code}: проверено цен {probe['checked']}, включено точек {probe['activated']}")
        if any(result["source_errors"] for result in report.values()):
            raise SystemExit(1)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
