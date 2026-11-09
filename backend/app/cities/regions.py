"""Полные названия регионов из справочника."""

REGION_NAMES = {
    "Кемеровская область - Кузбасс обл": "Кемеровская область — Кузбасс",
    "Ханты-Мансийский Автономный округ - Югра АО": "Ханты-Мансийский автономный округ — Югра",
    "Чувашская Республика Чувашия": "Чувашская Республика — Чувашия",
    "Саха /Якутия/ Респ": "Республика Саха (Якутия)",
    "Северная Осетия - Алания Респ": "Республика Северная Осетия — Алания",
}

REGION_SUFFIXES = {
    "обл": "область",
    "аобл": "автономная область",
    "ао": "автономный округ",
}


def full_region_name(region: str) -> str:
    """Раскрывает тип региона в подписи из справочника или снимка."""
    region = region.strip()
    if region in REGION_NAMES:
        return REGION_NAMES[region]
    name, _, suffix = region.rpartition(" ")
    if not name:
        return region
    suffix = suffix.rstrip(".").casefold()
    if suffix == "респ":
        return (
            f"{name} Республика"
            if name.endswith(("ская", "цкая"))
            else f"Республика {name}"
        )
    if suffix == "г":
        return name
    if suffix in REGION_SUFFIXES:
        return f"{name} {REGION_SUFFIXES[suffix]}"
    return region
