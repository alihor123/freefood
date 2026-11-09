"""Адрес точки внутри города."""

import re


def address_city(name: str) -> str:
    """Убирает обозначение города при сопоставлении с адресом."""
    name = re.sub(r"^(город|г\.?)\s+", "", name.casefold().replace("ё", "е"))
    return re.sub(r"\s+(город|г\.?)$", "", name).strip()


def region_key(region: str) -> str:
    """Сравнивает названия региона без сокращений и различий в тире."""
    region = region.casefold().replace("ё", "е").strip()
    region = re.split(r"\s+[-–—]\s+", region, maxsplit=1)[0]
    region = re.sub(
        r"\b(автономная область|автономный округ|область|обл|аобл|ао|республика|респ|край|город|г)\b",
        "",
        region,
    )
    return " ".join(re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", region))


def street_address(address: str, city: str, region: str) -> str:
    """Отделяет город и регион от улицы, сохраняя номер и местные уточнения."""
    parts = [part.strip() for part in address.split(",") if part.strip()]
    if parts and re.fullmatch(r"\d{6}", parts[0]):
        parts.pop(0)

    city_key = address_city(city)
    region_name = region_key(region)
    for index, part in enumerate(parts[:-1]):
        if address_city(part) == city_key:
            return ", ".join(parts[index + 1 :])
        if index == 0 and region_key(part) == region_name:
            continue
        # Город может идти после обрезанного названия региона или района.
        if not re.search(
            r"\b(ул|улица|пер|переулок|проспект|пр-кт|шоссе|д|дом|зд|здание|корп)\b",
            part,
            re.IGNORECASE,
        ):
            continue
        break

    # Старые записи иногда начинались с одного обрезанного обозначения.
    while len(parts) > 1 and (
        region_key(parts[0]) == region_name
        or parts[0].casefold().rstrip(".") in {"обл", "респ", "ао", "г"}
    ):
        parts.pop(0)
    return ", ".join(parts) or address.strip()
