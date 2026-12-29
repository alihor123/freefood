"""Общий вход в адаптеры. Внешние ID имеют смысл только внутри своей сети."""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from math import ceil

import httpx

from app.catalog.adapters import magnit, perekrestok, pyaterochka
from app.catalog.adapters.lenta import lenta, monetka
from app.catalog.adapters.schemas import ProductData
from app.catalog.models import StoreLocation
from app.database import utc_now


logger = logging.getLogger(__name__)
ADAPTERS = {
    "magnit": magnit,
    "lenta": lenta,
    "monetka": monetka,
    "pyaterochka": pyaterochka,
    "perekrestok": perekrestok,
}


@dataclass
class SourceState:
    # Плановый обход не должен одновременно перепроверять одну и ту же сеть.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    paused_until: datetime | None = None
    next_location_id: int | None = None

    def retry_after(self) -> int:
        if self.paused_until is None:
            return 0
        return max(0, ceil((self.paused_until - utc_now()).total_seconds()))


SOURCES = {code: SourceState() for code in ADAPTERS}


def pause_if_limited(code: str, error: Exception) -> bool:
    """Сетевой лимит одной сети не блокирует запросы к остальным."""
    if isinstance(error, magnit.MagnitRateLimitError):
        retry_after = error.retry_after
    elif isinstance(error, httpx.HTTPStatusError) and error.response.status_code in (403, 429):
        retry_after = error.response.headers.get("Retry-After")
    else:
        return False

    now = utc_now()
    try:
        resume = now + timedelta(seconds=int(retry_after or ""))
    except (ValueError, OverflowError):
        try:
            resume = parsedate_to_datetime(retry_after or "")
            if resume.tzinfo is None:
                resume = resume.replace(tzinfo=now.tzinfo)
        except (TypeError, ValueError, OverflowError):
            resume = now + timedelta(minutes=15)
    state = SOURCES[code]
    state.paused_until = max(now + timedelta(seconds=1), resume, state.paused_until or now)
    logger.warning("Сеть %s: пауза до %s, причина: %s", code, state.paused_until, error)
    return True


async def fetch_point(
    code: str, location: StoreLocation, external_id: str, proxy: str | None
) -> ProductData | None:
    """И ручной запрос, и подписки используют один способ проверки карточки."""
    item = await ADAPTERS[code].fetch_product(
        location.external_id, external_id, store_type=location.store_type, proxy=proxy
    )
    if code == "magnit":
        item = magnit.parse_point_offer(
            item, store_code=location.external_id, product_id=external_id
        )
    if item is not None and item.external_id != external_id:
        raise ValueError("Карточка другого товара")
    return item
