"""Публичные справочники адресов «Ленты» и «Перекрёстка»."""

import asyncio
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx

from app.catalog.addresses import STREET_PART, address_city
from app.catalog.import_stores import LENTA_GROCERY_TYPES, normalize_retail_id


LENTA_DIRECTORY = "https://integration.api.lenta.com/v1/stores"
PEREKRESTOK_SITE = "https://www.perekrestok.ru"
CITY_PATH = re.compile(r"/shops/([a-z0-9-]+)/?")
POINT_PATH = re.compile(r"/shops/shop/([1-9][0-9]*)/?")


def lenta_directory_rows(payload: object) -> list[dict]:
    """Отбирает действующие продуктовые магазины из общей выгрузки."""
    rows = payload.get("stores") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("Справочник Ленты не вернул магазины")
    points = []
    for row in rows:
        if not isinstance(row, dict) or row.get("type") not in LENTA_GROCERY_TYPES:
            continue
        if row.get("publishing-status") not in (None, "open"):
            continue
        if not all(row.get(key) for key in ("id", "address", "cityName")):
            continue
        points.append({
            "external_id": normalize_retail_id(row["id"]),
            "city": row["cityName"],
            "address": row["address"],
            "latitude": row.get("lat"),
            "longitude": row.get("long"),
            "store_type": row["type"] if row.get("isPickupAvailable") is True else "directory",
        })
    if not points:
        raise ValueError("Справочник Ленты не вернул продуктовых магазинов")
    return points


async def fetch_lenta_directory() -> list[dict]:
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(LENTA_DIRECTORY, params={"retailBrand": "lo"})
        response.raise_for_status()
        return lenta_directory_rows(response.json())


class ShopsPage(HTMLParser):
    """Читает ссылки справочника и заголовки магазина без привязки к CSS."""

    def __init__(self, html: str):
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self.headings: list[str] = []
        self.street_address: str | None = None
        self._link: str | None = None
        self._text: list[str] = []
        self._heading: list[str] | None = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href") or ""
            url = urlsplit(href)
            if url.scheme in ("", "https") and url.netloc in ("", "www.perekrestok.ru", "perekrestok.ru"):
                self._link = url.path
                self._text = []
        elif tag == "h1":
            self._heading = []
        elif tag == "meta":
            attributes = dict(attrs)
            if attributes.get("itemprop") == "streetAddress":
                self.street_address = attributes.get("content")

    def handle_data(self, data):
        if self._link is not None:
            self._text.append(data)
        if self._heading is not None:
            self._heading.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._link is not None:
            text = " ".join(" ".join(self._text).split())
            self.links.append((self._link, text))
            self._link = None
        elif tag == "h1" and self._heading is not None:
            self.headings.append(" ".join(" ".join(self._heading).split()))
            self._heading = None


def shop_address(page: ShopsPage, city: str) -> str | None:
    """Пропускает заголовки ошибок и названия ТЦ без адреса."""
    if page.street_address and re.search(r"\d", page.street_address):
        return page.street_address.strip()
    for title in page.headings:
        has_location = STREET_PART.search(title) or address_city(title).startswith(address_city(city) + " ")
        if has_location and re.search(r"\d", title):
            return title
    return None


async def fetch_perekrestok_directory(
    known: list[dict], *, delay: float = 1.0, transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[list[dict], list[str]]:
    """Собирает ID из ссылок официального справочника. Результат можно продолжить."""
    points = {str(point["external_id"]): point for point in known}
    errors = []

    async with httpx.AsyncClient(base_url=PEREKRESTOK_SITE, timeout=30, transport=transport) as client:
        async def page(path: str) -> ShopsPage:
            response = await client.get(path)
            response.raise_for_status()
            await asyncio.sleep(delay)
            return ShopsPage(response.text)

        try:
            index = await page("/shops")
            cities = {
                link.rstrip("/"): name
                for link, name in index.links if name and CITY_PATH.fullmatch(link)
            }
            if not cities:
                raise ValueError("На странице Перекрёстка не найден список городов")
            for path, city in cities.items():
                try:
                    city_page = await page(path)
                    for link, _ in city_page.links:
                        match = POINT_PATH.fullmatch(link)
                        if not match or match[1] in points:
                            continue
                        shop = await page(link)
                        address = shop_address(shop, city)
                        if not address:
                            errors.append(f"{link}: не найден заголовок с адресом")
                            continue
                        points[match[1]] = {
                            "external_id": match[1],
                            "city": city,
                            "address": address,
                            "store_type": "1",
                        }
                    if not any(POINT_PATH.fullmatch(link) for link, _ in city_page.links):
                        errors.append(f"{path}: не найдены ссылки на магазины")
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code in (403, 429):
                        raise
                    errors.append(f"{exc.request.url.path}: HTTP {exc.response.status_code}")
        except httpx.HTTPStatusError as exc:
            errors.append(f"{exc.request.url.path}: HTTP {exc.response.status_code}")
        except (httpx.RequestError, ValueError) as exc:
            errors.append(str(exc))
    return list(points.values()), errors
