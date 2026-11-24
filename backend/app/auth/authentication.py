import asyncio
import hashlib
import ipaddress
import logging
import re
from datetime import datetime
from urllib.parse import urljoin, urlsplit
from uuid import uuid4
from xml.etree import ElementTree

import httpx
from authx import RequestToken, TokenPayload
from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import AuthSession, User
from app.auth.schemas import (
    AccessRefreshDTO,
    NeedsRegistrationDTO,
    RegistrationRequest,
    UserDTO,
)
from app.cities.models import City
from app.cities.availability import city_has_locations, default_city
from app.auth.telegram import verify_telegram_init_data
from app.auth.vk import verify_vk_init_data
from app.auth.tokens import create_session_token_pair, security
from app.config import settings
from app.database import utc_now
from app.favorites.locations import replace_favorites
from app.notifications.models import Notification

logger = logging.getLogger(__name__)


MAX_AVATAR_BYTES = 4 * 1024 * 1024
VK_API_VERSION = "5.199"
AVATAR_SIGNATURES = {
    "image/jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
    "image/png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/webp": lambda data: data.startswith(b"RIFF") and data[8:12] == b"WEBP",
    "image/gif": lambda data: data.startswith((b"GIF87a", b"GIF89a")),
}


def _safe_telegram_photo_url(photo_url: str | None) -> bool:
    """Проверяет, разрешён ли адрес фотографии Telegram."""
    if not photo_url:
        return False
    try:
        parsed = urlsplit(photo_url)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError:
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    return (
        parsed.scheme == "https"
        and port in (None, 443)
        and parsed.username is None
        and parsed.password is None
        and (
            host == "t.me"
            or host.endswith(".telegram.org")
            or host.endswith(".telegram-cdn.org")
            or re.fullmatch(r"cdn\d+\.telesco\.pe", host)
            or re.fullmatch(r"cdn\d+\.cdn-telegram\.org", host)
        )
    )


def _safe_vk_photo_url(photo_url: str | None) -> bool:
    """Проверяет, разрешён ли адрес фотографии VK."""
    if not photo_url:
        return False
    try:
        parsed = urlsplit(photo_url)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and port in (None, 443)
        and parsed.username is None
        and parsed.password is None
        and (host == "userapi.com" or host.endswith(".userapi.com") or host == "vk.com" or host.endswith(".vk.com"))
    )


async def _fetch_vk_avatar(
    photo_url: str | None, transport: httpx.AsyncBaseTransport | None = None
) -> tuple[bytes, str] | None:
    """Загружает аватар VK только с CDN и без Telegram-прокси."""
    if not photo_url:
        return None
    try:
        async with asyncio.timeout(6), httpx.AsyncClient(timeout=5, transport=transport) as client:
            for _ in range(3):
                if not _safe_vk_photo_url(photo_url):
                    return None
                async with client.stream("GET", photo_url) as response:
                    if response.is_redirect and (location := response.headers.get("location")):
                        photo_url = urljoin(photo_url, location)
                        continue
                    if response.status_code != 200:
                        return None
                    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    validator = AVATAR_SIGNATURES.get(content_type)
                    if validator is None:
                        return None
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > MAX_AVATAR_BYTES:
                            return None
                    image = bytes(content)
                    return (image, content_type) if validator(image) else None
    except (httpx.HTTPError, OSError, TimeoutError):
        logger.info("Не удалось получить аватар VK")
    return None


def _is_svg_avatar(content: bytes) -> bool:
    """Проверяет, что содержимое — SVG без DTD и пользовательских сущностей."""
    try:
        document = content.decode("utf-8-sig")
        if "<!doctype" in document.lower() or "<!entity" in document.lower():
            return False
        root = ElementTree.fromstring(document)
    except (UnicodeDecodeError, ElementTree.ParseError):
        return False
    return root.tag == "{http://www.w3.org/2000/svg}svg"


async def _fetch_telegram_avatar(
    photo_url: str | None, transport: httpx.AsyncBaseTransport | None = None
) -> tuple[bytes, str] | None:
    """Загружает аватар по подписанному URL и проверяет каждый редирект."""
    if not photo_url:
        logger.info("Telegram не передал ссылку на аватар")
        return None

    proxy = settings.TELEGRAM_PROXY_URL.strip() or None
    try:
        async with (
            asyncio.timeout(6),
            httpx.AsyncClient(
                timeout=5, transport=transport, proxy=proxy if transport is None else None
            ) as client,
        ):
            for _ in range(3):
                if not _safe_telegram_photo_url(photo_url):
                    logger.info("Ссылка на аватар вне разрешённых адресов Telegram")
                    return None
                async with client.stream("GET", photo_url) as response:
                    if response.is_redirect and (
                        location := response.headers.get("location")
                    ):
                        photo_url = urljoin(photo_url, location)
                        continue
                    if response.status_code != 200:
                        logger.info(
                            "Telegram вернул HTTP %s при загрузке аватара",
                            response.status_code,
                        )
                        return None
                    content_type = (
                        response.headers.get("content-type", "")
                        .split(";", 1)[0]
                        .strip()
                        .lower()
                    )
                    validator = (
                        _is_svg_avatar
                        if content_type == "image/svg+xml"
                        else AVATAR_SIGNATURES.get(content_type)
                    )
                    if validator is None:
                        logger.info("Telegram вернул неподдерживаемый формат аватара")
                        return None

                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > MAX_AVATAR_BYTES:
                            return None
                    image = bytes(content)
                    return (image, content_type) if validator(image) else None
    except (httpx.HTTPError, OSError, TimeoutError):
        logger.info("Не удалось получить аватар Telegram")
    return None


async def _fetch_vk_profile(
    external_id: int, transport: httpx.AsyncBaseTransport | None = None
) -> dict[str, str | None] | None:
    """Получает публичные поля профиля VK с серверным токеном."""
    token = settings.VK_SERVICE_TOKEN or settings.VK_BOT_TOKEN
    if not token:
        return None
    try:
        async with httpx.AsyncClient(timeout=5, transport=transport) as client:
            response = await client.get(
                "https://api.vk.com/method/users.get",
                params={
                    "user_ids": external_id,
                    "fields": "photo_200,domain",
                    "access_token": token,
                    "v": VK_API_VERSION,
                },
            )
            response.raise_for_status()
            body = response.json()
        rows = body.get("response")
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            return None
        profile = rows[0]
        first_name = profile.get("first_name")
        if not isinstance(first_name, str) or not first_name.strip():
            return None
        last_name = profile.get("last_name")
        photo = profile.get("photo_200")
        return {
            "first_name": first_name,
            "last_name": last_name if isinstance(last_name, str) else None,
            "username": profile.get("domain") if isinstance(profile.get("domain"), str) else None,
            "photo_url": photo if isinstance(photo, str) else None,
        }
    except (httpx.HTTPError, ValueError, TypeError):
        logger.info("Не удалось получить профиль VK для %s", external_id)
        return None


async def get_active_session(
    payload: TokenPayload,
    db: AsyncSession,
) -> tuple[AuthSession, User]:
    """Проверяет сессию из JWT и возвращает её вместе с пользователем."""
    session_id = getattr(payload, "session_id", None)
    if not isinstance(session_id, str):
        raise HTTPException(status_code=401, detail="Некорректные данные токена")

    result = await db.execute(
        select(AuthSession, User)
        .join(User, User.id == AuthSession.user_id)
        .where(
            AuthSession.id == session_id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > utc_now(),
        )
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=401, detail="Сессия завершена или не найдена")

    session, user = row
    if str(user.id) != payload.sub:
        raise HTTPException(status_code=401, detail="Некорректные данные токена")
    return session, user


def _store_avatar(
    user: User, avatar: tuple[bytes, str] | None, source_hash: str | None
) -> None:
    """Сохраняет аватар пользователя или очищает его поля."""
    if avatar is None:
        user.avatar_bytes = None
        user.avatar_content_type = None
        user.avatar_source_hash = None
    else:
        user.avatar_bytes, user.avatar_content_type = avatar
        user.avatar_source_hash = source_hash


async def login_with_telegram(
    init_data: str,
    device_id: str,
    db: AsyncSession,
) -> AccessRefreshDTO | NeedsRegistrationDTO:
    """Проверяет Telegram и запрашивает регистрацию до создания сессии."""
    identity = verify_telegram_init_data(init_data)
    if identity is None:
        raise HTTPException(status_code=401, detail="Данные Telegram недействительны")

    photo_url = identity.get("photo_url")
    user_fields = {key: value for key, value in identity.items() if key != "photo_url"}

    user = await db.scalar(
        select(User).where(
            User.platform == "telegram", User.external_id == identity["telegram_id"]
        )
    )
    if user is None or not user.onboarding_completed:
        city = user.city if user else None
        return NeedsRegistrationDTO(
            city=city,
            limit=settings.FAVORITE_LOCATIONS_LIMIT_PER_STORE,
        )
    source_hash = (
        hashlib.sha256(photo_url.encode("utf-8")).hexdigest() if photo_url else None
    )
    avatar_is_unchanged = False
    if user and source_hash and source_hash == user.avatar_source_hash and user.has_avatar:
        avatar_is_unchanged = bool(
            await db.scalar(select(User.avatar_bytes.is_not(None)).where(User.id == user.id))
        )
    # Скачиваем фото до записи, чтобы не держать блокировку SQLite во время запроса.
    avatar = None if avatar_is_unchanged else await _fetch_telegram_avatar(photo_url)

    # UPDATE также упорядочивает одновременные входы одного пользователя.
    await db.execute(update(User).where(User.id == user.id).values(**user_fields))
    if not avatar_is_unchanged:
        _store_avatar(user, avatar, source_hash)
    return await create_or_update_session(user, device_id, db)


async def login_with_vk(
    init_data: str,
    device_id: str,
    db: AsyncSession,
) -> AccessRefreshDTO | NeedsRegistrationDTO:
    """Проверяет запуск VK и создаёт сессию существующего профиля."""
    identity = verify_vk_init_data(init_data)
    if identity is None:
        raise HTTPException(status_code=401, detail="Данные VK недействительны")
    user = await db.scalar(
        select(User).where(
            User.platform == "vk", User.external_id == identity["external_id"]
        )
    )
    if user is None or not user.onboarding_completed:
        return NeedsRegistrationDTO(
            city=user.city if user else None,
            limit=settings.FAVORITE_LOCATIONS_LIMIT_PER_STORE,
        )
    profile = await _fetch_vk_profile(identity["external_id"])
    if profile is None:
        return await create_or_update_session(user, device_id, db)
    user.username = profile.get("username") or user.username
    user.first_name = profile.get("first_name") or f"VK{user.external_id}"
    user.last_name = profile.get("last_name")
    photo_url = profile.get("photo_url")
    source_hash = hashlib.sha256(photo_url.encode("utf-8")).hexdigest() if photo_url else None
    has_avatar_bytes = bool(await db.scalar(
        select(User.avatar_bytes.is_not(None)).where(User.id == user.id)
    ))
    if source_hash != user.avatar_source_hash or (source_hash and not has_avatar_bytes):
        avatar = await _fetch_vk_avatar(photo_url)
        _store_avatar(user, avatar, source_hash)
    return await create_or_update_session(user, device_id, db)


# Telegram не выдаёт ID 0, поэтому тестовый пользователь не совпадёт с настоящим.
TEST_USER_TELEGRAM_ID = 0


async def login_test_user(device_id: str, db: AsyncSession) -> AccessRefreshDTO:
    """Создаёт сессию общего тестового пользователя для входа без Telegram."""
    user = await db.scalar(
        select(User).where(User.platform == "telegram", User.external_id == TEST_USER_TELEGRAM_ID)
    )
    is_new_user = user is None
    if user is None:
        user = User(
            city=await default_city(db),
            platform="telegram",
            external_id=TEST_USER_TELEGRAM_ID,
            first_name="Тестовый",
            last_name="пользователь",
            telegram_notifications_enabled=False,
            onboarding_completed=True,
        )
        db.add(user)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            # Другой первый вход мог успеть создать эту запись.
            user = await db.scalar(
                select(User).where(User.platform == "telegram", User.external_id == TEST_USER_TELEGRAM_ID)
            )
            if user is None:
                raise
            is_new_user = False
    if not user.onboarding_completed:
        user.onboarding_completed = True
    if is_new_user:
        await replace_favorites(db, user, user.city_id, [], randomize=True)
    return await create_or_update_session(user, device_id, db)


async def _registration_identity(body: RegistrationRequest) -> dict | None:
    """Проверяет данные платформы и дополняет профиль VK."""
    if body.platform == "vk":
        identity = verify_vk_init_data(body.init_data)
        if identity is None:
            return None
        profile = await _fetch_vk_profile(identity["external_id"])
        return {**identity, **(profile or {}), "platform": "vk"}

    identity = verify_telegram_init_data(body.init_data)
    if identity is None:
        return None
    return {**identity, "platform": "telegram", "external_id": identity["telegram_id"]}


async def _registration_avatar(
    user: User | None,
    photo_url: str | None,
    platform: str,
    db: AsyncSession,
) -> tuple[tuple[bytes, str] | None, str | None, bool]:
    """Проверяет сохранённый аватар и загружает его при необходимости."""
    source_hash = (
        hashlib.sha256(photo_url.encode("utf-8")).hexdigest() if photo_url else None
    )
    avatar_is_unchanged = bool(
        user
        and source_hash
        and source_hash == user.avatar_source_hash
        and user.has_avatar
        and await db.scalar(
            select(User.avatar_bytes.is_not(None)).where(User.id == user.id)
        )
    )
    if avatar_is_unchanged:
        return None, source_hash, True
    avatar = (
        await _fetch_vk_avatar(photo_url)
        if platform == "vk"
        else await _fetch_telegram_avatar(photo_url)
    )
    return avatar, source_hash, False


async def _get_or_create_registration_user(
    user: User | None, user_fields: dict, city: City, db: AsyncSession
) -> tuple[User, int | None, bool]:
    """Создаёт профиль либо находит его после конфликта параллельной регистрации."""
    previous_city_id = user.city_id if user else None
    if user is None:
        user = User(city=city, **user_fields)
        db.add(user)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            user = await db.scalar(
                select(User).where(
                    User.platform == user_fields["platform"],
                    User.external_id == user_fields["external_id"],
                )
            )
            if user is None:
                raise
            return user, previous_city_id, user.onboarding_completed
    return user, previous_city_id, False


async def complete_registration(
    body: RegistrationRequest,
    device_id: str,
    db: AsyncSession,
) -> AccessRefreshDTO:
    """Создаёт или завершает профиль после повторной проверки Telegram."""
    identity = await _registration_identity(body)
    if identity is None:
        provider = "VK" if body.platform == "vk" else "Telegram"
        raise HTTPException(status_code=401, detail=f"Данные {provider} недействительны")

    city = await db.scalar(
        select(City).where(City.id == body.city_id, city_has_locations())
    )
    if city is None:
        raise HTTPException(status_code=404, detail="Город недоступен")

    user = await db.scalar(
        select(User).where(
            User.platform == identity["platform"],
            User.external_id == identity["external_id"],
        )
    )
    if user is not None and user.onboarding_completed:
        # Повтор запроса после потерянного ответа не меняет выбор пользователя.
        return await create_or_update_session(user, device_id, db)

    user_fields = {
        key: value
        for key, value in identity.items()
        if key not in {"photo_url", "telegram_id"}
    }
    if body.platform == "vk":
        user_fields["notifications_enabled"] = False
    avatar, source_hash, avatar_is_unchanged = await _registration_avatar(
        user, identity.get("photo_url"), body.platform, db
    )
    user, previous_city_id, registration_already_completed = (
        await _get_or_create_registration_user(user, user_fields, city, db)
    )
    if registration_already_completed:
        return await create_or_update_session(user, device_id, db)

    # Запись блокирует параллельное завершение регистрации до применения выбора.
    await db.execute(update(User).where(User.id == user.id).values(id=User.id))
    await db.refresh(user, ["onboarding_completed"])
    if user.onboarding_completed:
        return await create_or_update_session(user, device_id, db)

    await db.execute(update(User).where(User.id == user.id).values(**user_fields))
    user.city = city
    user.onboarding_completed = True
    if not avatar_is_unchanged:
        _store_avatar(user, avatar, source_hash)

    await replace_favorites(
        db,
        user,
        city.id,
        body.selected_location_ids,
        randomize=body.skip,
    )
    if previous_city_id is not None and previous_city_id != city.id:
        await db.execute(
            delete(Notification)
            .where(
                Notification.user_id == user.id,
                Notification.city_id != city.id,
                Notification.status == "pending",
            )
        )
    return await create_or_update_session(user, device_id, db)


async def create_or_update_session(
    user: User,
    device_id: str,
    db: AsyncSession,
) -> AccessRefreshDTO:
    """Находит сессию устройства и сохраняет новую пару токенов в пределах лимита."""
    session = await db.scalar(
        select(AuthSession).where(
            AuthSession.user_id == user.id,
            AuthSession.device_id == device_id,
        )
    )
    if session is not None and (
        session.revoked_at is not None or session.expires_at <= utc_now()
    ):
        await db.delete(session)
        await db.flush()
        session = None

    if session is None:
        session = AuthSession(
            id=str(uuid4()),
            user_id=user.id,
            device_id=device_id,
        )
        db.add(session)

    tokens, access_expires_at, refresh_expires_at = create_session_token_pair(
        user.id,
        session.id,
    )
    session.refresh_token_hash = hashlib.sha256(
        tokens.refresh_token.encode("utf-8")
    ).hexdigest()
    session.expires_at = refresh_expires_at
    await db.flush()

    # Сохраняем текущую сессию и последние активные в пределах лимита.
    old_sessions = (
        select(AuthSession.id)
        .where(
            AuthSession.user_id == user.id,
            AuthSession.id != session.id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > utc_now(),
        )
        .order_by(AuthSession.created_at.desc(), AuthSession.id.desc())
        .offset(settings.MAX_ACTIVE_SESSIONS - 1)
    )
    await db.execute(delete(AuthSession).where(AuthSession.id.in_(old_sessions)))
    await db.commit()
    return _build_response(
        user,
        tokens.access_token,
        tokens.refresh_token,
        access_expires_at,
    )


async def refresh_tokens(
    refresh_token: RequestToken,
    db: AsyncSession,
) -> AccessRefreshDTO:
    """Атомарно заменяет refresh-хеш и сохраняет ID сессии."""
    payload = security.verify_token(refresh_token, verify_csrf=False)
    session, user = await get_active_session(payload, db)

    tokens, access_expires_at, refresh_expires_at = create_session_token_pair(
        user.id,
        session.id,
    )
    old_hash = hashlib.sha256(refresh_token.token.encode("utf-8")).hexdigest()
    new_hash = hashlib.sha256(tokens.refresh_token.encode("utf-8")).hexdigest()
    # Условие UPDATE защищает от одновременного refresh и отзыва сессии.
    result = await db.execute(
        update(AuthSession)
        .where(
            AuthSession.id == session.id,
            AuthSession.user_id == user.id,
            AuthSession.refresh_token_hash == old_hash,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > utc_now(),
        )
        .values(
            refresh_token_hash=new_hash,
            expires_at=refresh_expires_at,
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        await db.rollback()
        raise HTTPException(
            status_code=401,
            detail="Refresh-токен уже использован или сессия завершена",
        )

    await db.commit()
    return _build_response(
        user,
        tokens.access_token,
        tokens.refresh_token,
        access_expires_at,
    )


def _build_response(
    user: User,
    access_token: str,
    refresh_token: str,
    access_expires_at: datetime,
) -> AccessRefreshDTO:
    """Формирует ответ с токенами и данными пользователя."""
    expires_in = max(
        0,
        int(access_expires_at.timestamp()) - int(utc_now().timestamp()),
    )
    return AccessRefreshDTO(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=expires_in,
        user=UserDTO.model_validate(user),
    )
