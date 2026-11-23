import asyncio
import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
from authx import RequestToken
from sqlalchemy import delete, func, select, update

from app.config import settings
from app.catalog.models import StoreLocation
from app.auth.models import AuthSession, User
from app.auth.tokens import security
from app.auth.authentication import _fetch_telegram_avatar, _safe_telegram_photo_url
from app.database import AsyncSessionLocal
from app.tasks.cleanup import cleanup_old_sessions
from app.tracking.models import TrackingRule


def _login(client, init_data: str, device_id: str | None = None) -> dict:
    """Выполняет вход через Telegram и завершает регистрацию при необходимости."""
    device_id = device_id or str(uuid4())

    async def default_favorites() -> list[int]:
        """Возвращает активные магазины Москвы для регистрации по умолчанию."""
        async with AsyncSessionLocal() as db:
            return list(
                (
                    await db.scalars(
                        select(StoreLocation.id)
                        .where(StoreLocation.city_id == 1, StoreLocation.is_active)
                        .order_by(StoreLocation.id)
                        .limit(10)
                    )
                ).all()
            )

    response = client.post(
        "/api/auth/telegram",
        json={"init_data": init_data},
        headers={"X-Device-Id": device_id},
    )
    if response.status_code == 202:
        response = client.post(
            "/api/auth/register",
            json={
                "init_data": init_data,
                "city_id": 1,
                "selected_location_ids": client.portal.call(default_favorites),
            },
            headers={"X-Device-Id": device_id},
        )
    assert response.status_code == 200
    # Здесь передаём токены явно, поведение cookies проверяется отдельно.
    client.cookies.clear()
    return response.json()


def _claims(token: str, token_type: str) -> tuple[int, str]:
    """Извлекает идентификаторы пользователя и сессии из токена."""
    location = "headers" if token_type == "access" else "json"
    payload = security.verify_token(
        RequestToken(token=token, type=token_type, location=location)
    )
    return int(payload.sub), str(payload.session_id)


def _expiry(token: str, token_type: str) -> datetime:
    """Возвращает срок действия токена заданного типа."""
    location = "headers" if token_type == "access" else "json"
    payload = security.verify_token(
        RequestToken(token=token, type=token_type, location=location)
    )
    return payload.expiry_datetime


def _tamper_signature(token: str) -> str:
    """Изменяет подпись токена для проверки её валидации."""
    header, payload, signature = token.split(".")
    first = "A" if signature[0] != "A" else "B"
    return f"{header}.{payload}.{first}{signature[1:]}"


def test_new_telegram_user_registers_before_a_session_is_created(
    client, init_data_factory
):
    """Проверяет, что новый пользователь регистрируется до создания сессии."""
    init_data = init_data_factory(telegram_id=7654321)
    headers = {"X-Device-Id": str(uuid4())}

    pending = client.post(
        "/api/auth/telegram", json={"init_data": init_data}, headers=headers
    )

    assert pending.status_code == 202
    assert pending.json()["needs_registration"] is True
    assert pending.json()["limit"] == settings.FAVORITE_LOCATIONS_LIMIT_PER_STORE
    assert "access_token" not in pending.json()
    assert client.portal.call(_count_users) == 0

    registered = client.post(
        "/api/auth/register",
        json={"init_data": init_data, "city_id": 1, "skip": True},
        headers=headers,
    )
    assert registered.status_code == 200
    user_id = registered.json()["user"]["id"]
    assert registered.json()["user"]["onboarding_completed"] is True

    repeated = client.post(
        "/api/auth/register",
        json={"init_data": init_data, "city_id": 1, "skip": True},
        headers=headers,
    )
    assert repeated.status_code == 200
    assert repeated.json()["user"]["id"] == user_id
    assert client.portal.call(_count_users) == 1


def test_existing_incomplete_user_keeps_tracking_when_registration_finishes(
    client, init_data_factory, catalog
):
    """Проверяет, что правило отслеживания сохраняется после завершения регистрации."""
    telegram_id = 7654322

    async def add_legacy_user_and_rule():
        """Создаёт незавершённого пользователя и его правило отслеживания."""
        async with AsyncSessionLocal() as db:
            user = User(
                telegram_id=telegram_id,
                first_name="Legacy",
                city_id=1,
                onboarding_completed=False,
            )
            db.add(user)
            await db.flush()
            rule = TrackingRule(
                user_id=user.id,
                product_id=catalog["chocolate"],
                min_discount_percent=30,
            )
            db.add(rule)
            await db.commit()
            return user.id, rule.id

    user_id, rule_id = client.portal.call(add_legacy_user_and_rule)
    init_data = init_data_factory(telegram_id=telegram_id)
    pending = client.post("/api/auth/telegram", json={"init_data": init_data})
    assert pending.status_code == 202
    assert pending.json()["needs_registration"] is True

    completed = client.post(
        "/api/auth/register",
        json={"init_data": init_data, "city_id": 1, "skip": True},
    )
    assert completed.status_code == 200
    assert completed.json()["user"]["id"] == user_id
    assert completed.json()["user"]["onboarding_completed"] is True

    async def tracking_state():
        """Возвращает идентификаторы правила и его владельца."""
        async with AsyncSessionLocal() as db:
            rule = await db.get(TrackingRule, rule_id)
            return rule.id, rule.user_id

    assert client.portal.call(tracking_state) == (rule_id, user_id)


async def _session_state(session_id: str):
    """Читает токен, время завершения и статус сессии."""
    async with AsyncSessionLocal() as db:
        session = await db.get(AuthSession, session_id)
        if session is None:
            return None
        return (
            session.refresh_token_hash,
            session.expires_at,
            session.revoked_at,
        )


async def _invalidate_session(session_id: str, state: str) -> None:
    """Удаляет или отзывает указанную сессию."""
    async with AsyncSessionLocal() as db:
        if state == "deleted":
            statement = delete(AuthSession).where(AuthSession.id == session_id)
        else:
            values = (
                {"revoked_at": datetime.now(timezone.utc)}
                if state == "revoked"
                else {"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}
            )
            statement = (
                update(AuthSession).where(AuthSession.id == session_id).values(**values)
            )
        await db.execute(statement)
        await db.commit()


async def _session_ids(user_id: int) -> list[str]:
    """Возвращает отсортированные идентификаторы сессий пользователя."""
    async with AsyncSessionLocal() as db:
        result = await db.scalars(
            select(AuthSession.id).where(AuthSession.user_id == user_id)
        )
        return sorted(result.all())


async def _count_users() -> int:
    """Подсчитывает записи пользователей в базе данных."""
    async with AsyncSessionLocal() as db:
        return await db.scalar(select(func.count()).select_from(User))


def test_telegram_profile_keeps_names_without_language_code(client, init_data_factory):
    """Проверяет, что имя и фамилия Telegram-профиля сохраняются без кода языка."""
    tokens = _login(client, init_data_factory())
    response = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert response.status_code == 200
    profile = response.json()
    assert profile["first_name"] == "Тестовый пользователь"
    assert profile["last_name"] == "Проверка"
    assert profile["username"] == "freefood_test"
    assert profile["telegram_notifications_enabled"] is True
    assert profile["created_at"]
    assert "language_code" not in profile
    assert profile["has_avatar"] is False


def test_avatar_endpoint_and_login_refresh(client, init_data_factory, monkeypatch):
    """Проверяет эндпоинт аватара и обновление изображения при входе."""
    import app.auth.authentication as auth_service

    fetch_calls = []

    async def fetch_avatar(photo_url):
        """Возвращает тестовое изображение и записывает адрес загрузки."""
        fetch_calls.append(photo_url)
        return b"\x89PNG\r\n\x1a\nimage", "image/png"

    monkeypatch.setattr(
        auth_service,
        "_fetch_telegram_avatar",
        fetch_avatar,
    )
    user = {"id": 123456789, "first_name": "Тест", "photo_url": "https://t.me/avatar.png"}
    first = _login(client, init_data_factory(user=user))
    repeated = _login(client, init_data_factory(user=user))
    assert repeated["user"]["has_avatar"] is True
    assert fetch_calls == [user["photo_url"]]
    headers = {"Authorization": f"Bearer {first['access_token']}"}
    assert first["user"]["has_avatar"] is True
    avatar = client.get("/api/auth/avatar", headers=headers)
    assert avatar.status_code == 200
    assert avatar.content == b"\x89PNG\r\n\x1a\nimage"
    assert avatar.headers["cache-control"] == "private, no-store"
    assert "sandbox" in avatar.headers["content-security-policy"]
    assert avatar.headers["x-content-type-options"] == "nosniff"

    async def fetch_missing(photo_url):
        """Имитирует отсутствие изображения по адресу аватара."""
        return None

    monkeypatch.setattr(auth_service, "_fetch_telegram_avatar", fetch_missing)
    refreshed = _login(client, init_data_factory(user={"id": 123456789, "first_name": "Тест"}))
    refreshed_headers = {"Authorization": f"Bearer {refreshed['access_token']}"}
    assert refreshed["user"]["has_avatar"] is False
    assert client.get("/api/auth/avatar", headers=refreshed_headers).status_code == 404


def test_telegram_avatar_retries_when_same_source_has_no_stored_image(
    client, init_data_factory, monkeypatch
):
    """Проверяет повторную загрузку аватара, если изображение ещё не сохранено."""
    import app.auth.authentication as auth_service

    fetch_results = [None, (b"\x89PNG\r\n\x1a\nimage", "image/png")]
    fetch_calls = []

    async def fetch_avatar(photo_url):
        """Возвращает тестовое изображение и записывает адрес загрузки."""
        fetch_calls.append(photo_url)
        return fetch_results.pop(0)

    monkeypatch.setattr(auth_service, "_fetch_telegram_avatar", fetch_avatar)
    user = {"id": 123456789, "first_name": "Тест", "photo_url": "https://t.me/avatar.png"}
    first = _login(client, init_data_factory(user=user))
    assert first["user"]["has_avatar"] is False

    second = _login(client, init_data_factory(user=user))
    assert second["user"]["has_avatar"] is True
    assert fetch_calls == [user["photo_url"], user["photo_url"]]


def test_telegram_avatar_accepts_svg_after_trusted_redirect():
    """Проверяет загрузку SVG после перенаправления на доверенный домен."""
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><circle r="5"/></svg>'

    def serve_avatar(request):
        """Отдаёт изображение после разрешённого перенаправления Telegram."""
        if request.url.host == "t.me":
            return httpx.Response(
                302, headers={"location": "https://cdn.telegram.org/avatar.svg"}
            )
        assert request.url.host == "cdn.telegram.org"
        return httpx.Response(
            200, headers={"content-type": "image/svg+xml"}, content=svg
        )

    result = asyncio.run(
        _fetch_telegram_avatar("https://t.me/avatar", httpx.MockTransport(serve_avatar))
    )
    assert result == (svg, "image/svg+xml")


@pytest.mark.parametrize("cdn_host", ["cdn4.telesco.pe", "cdn4.cdn-telegram.org"])
def test_telegram_avatar_accepts_redirect_to_telegram_photo_cdns(cdn_host):
    """Проверяет перенаправление на CDN фотографий Telegram."""
    image = b"\x89PNG\r\n\x1a\nimage"

    def serve_avatar(request):
        """Отдаёт изображение после разрешённого перенаправления Telegram."""
        if request.url.host == "t.me":
            return httpx.Response(
                302, headers={"location": f"https://{cdn_host}/file/avatar.png"}
            )
        assert request.url.host == cdn_host
        return httpx.Response(
            200, headers={"content-type": "image/png"}, content=image
        )

    result = asyncio.run(
        _fetch_telegram_avatar("https://t.me/avatar", httpx.MockTransport(serve_avatar))
    )
    assert result == (image, "image/png")


def test_telegram_avatar_rejects_redirect_to_another_origin():
    """Проверяет отказ от перенаправления аватара на другой домен."""
    def redirect_avatar(request):
        """Имитирует перенаправление аватара на внешний домен."""
        assert request.url.host == "t.me"
        return httpx.Response(
            302, headers={"location": "https://external.example/image.svg"}
        )

    result = asyncio.run(
        _fetch_telegram_avatar("https://t.me/avatar", httpx.MockTransport(redirect_avatar))
    )
    assert result is None


def test_telegram_avatar_url_is_restricted():
    """Проверяет разрешённые схемы и домены URL аватара."""
    assert _safe_telegram_photo_url("https://t.me/i/userpic/1.jpg")
    assert _safe_telegram_photo_url("https://cdn.telegram.org/avatar.jpg")
    assert _safe_telegram_photo_url("https://cdn4.telesco.pe/file/avatar.jpg")
    assert _safe_telegram_photo_url("https://cdn4.cdn-telegram.org/file/avatar.jpg")
    assert not _safe_telegram_photo_url("http://t.me/avatar.jpg")
    assert not _safe_telegram_photo_url("https://telegram.org.attacker.example/avatar.jpg")
    assert not _safe_telegram_photo_url("https://cdn4.telesco.pe.attacker.example/avatar.jpg")
    assert not _safe_telegram_photo_url("https://127.0.0.1/avatar.jpg")


def test_user_can_update_telegram_notification_setting(client, init_data_factory):
    """Проверяет изменение настройки уведомлений Telegram."""
    tokens = _login(client, init_data_factory())
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    response = client.patch(
        "/api/auth/me",
        json={"telegram_notifications_enabled": False},
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["telegram_notifications_enabled"] is False
    assert client.get("/api/auth/me", headers=headers).json()[
        "telegram_notifications_enabled"
    ] is False


async def _count_sessions() -> int:
    """Подсчитывает записи сессий в базе данных."""
    async with AsyncSessionLocal() as db:
        return await db.scalar(select(func.count()).select_from(AuthSession))


def test_login_rotation_rejects_old_refresh_and_keeps_one_session(
    client,
    init_data_factory,
):
    """Проверяет замену refresh-токена без создания второй сессии."""
    init_data = init_data_factory(extra={"signature": "signed-extra-field"})
    first = _login(client, init_data)
    user_id = first["user"]["id"]
    session_id = _claims(first["access_token"], "access")[1]

    assert first["token_type"] == "bearer"
    assert first["expires_in"] > 0
    assert first["user"]["telegram_id"] == 123456789
    initial_state = client.portal.call(_session_state, session_id)
    assert initial_state is not None
    assert initial_state[1].replace(tzinfo=timezone.utc) == _expiry(
        first["refresh_token"], "refresh"
    )
    assert (
        initial_state[0] == hashlib.sha256(first["refresh_token"].encode()).hexdigest()
    )

    rotated_response = client.post(
        "/api/auth/refresh",
        json={"refresh_token": first["refresh_token"]},
    )
    assert rotated_response.status_code == 200
    rotated = rotated_response.json()
    assert rotated["user"]["id"] == user_id
    assert _claims(rotated["access_token"], "access")[1] == session_id
    assert _claims(rotated["refresh_token"], "refresh")[1] == session_id

    rotated_state = client.portal.call(_session_state, session_id)
    assert rotated_state is not None
    assert rotated_state[1].replace(tzinfo=timezone.utc) == _expiry(
        rotated["refresh_token"], "refresh"
    )
    assert (
        rotated_state[0]
        == hashlib.sha256(rotated["refresh_token"].encode()).hexdigest()
    )
    assert rotated_state[0] != initial_state[0]

    client.cookies.clear()
    replay = client.post(
        "/api/auth/refresh",
        json={"refresh_token": first["refresh_token"]},
    )
    assert replay.status_code == 401
    assert (
        client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {first['access_token']}"},
        ).status_code
        == 200
    )


@pytest.mark.parametrize("state", ["revoked", "expired", "deleted"])
def test_inactive_session_rejects_access_and_refresh(client, init_data_factory, state):
    """Проверяет отказ для access- и refresh-токенов неактивной сессии."""
    tokens = _login(client, init_data_factory())
    session_id = _claims(tokens["access_token"], "access")[1]
    client.portal.call(_invalidate_session, session_id, state)

    access_response = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    refresh_response = client.post(
        "/api/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )

    assert access_response.status_code == 401
    assert refresh_response.status_code == 401


def test_different_devices_create_independent_sessions(client, init_data_factory):
    """Проверяет создание независимых сессий на разных устройствах."""
    init_data = init_data_factory()
    first = _login(client, init_data)
    second = _login(client, init_data)

    first_session_id = _claims(first["access_token"], "access")[1]
    second_session_id = _claims(second["access_token"], "access")[1]
    assert first["user"]["id"] == second["user"]["id"]
    assert first_session_id != second_session_id
    assert client.portal.call(_session_ids, first["user"]["id"]) == sorted(
        [first_session_id, second_session_id]
    )


def test_same_device_login_reuses_session_and_replaces_refresh(client, init_data_factory):
    """Проверяет повторное использование сессии и замену refresh-токена на том же устройстве."""
    init_data = init_data_factory()
    device_id = str(uuid4())
    first = _login(client, init_data, device_id)
    second = _login(client, init_data, device_id)
    session_id = _claims(first["access_token"], "access")[1]

    assert _claims(second["access_token"], "access")[1] == session_id
    assert client.portal.call(_session_ids, first["user"]["id"]) == [session_id]
    assert client.post(
        "/api/auth/refresh", json={"refresh_token": first["refresh_token"]}
    ).status_code == 401
    assert client.post(
        "/api/auth/refresh", json={"refresh_token": second["refresh_token"]}
    ).status_code == 200


@pytest.mark.parametrize("state", ["revoked", "expired", "deleted"])
def test_login_creates_new_session_after_previous_one_ended(
    client, init_data_factory, state
):
    """Проверяет создание сессии после завершения прежней."""
    init_data = init_data_factory()
    device_id = str(uuid4())
    first = _login(client, init_data, device_id)
    old_id = _claims(first["access_token"], "access")[1]
    client.portal.call(_invalidate_session, old_id, state)
    second = _login(client, init_data, device_id)
    new_id = _claims(second["access_token"], "access")[1]

    assert new_id != old_id
    assert client.portal.call(_session_ids, first["user"]["id"]) == [new_id]
    assert client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {first['access_token']}"},
    ).status_code == 401
    assert client.post(
        "/api/auth/refresh", json={"refresh_token": first["refresh_token"]}
    ).status_code == 401
    assert client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {second['access_token']}"},
    ).status_code == 200


def test_same_device_can_have_sessions_of_different_users(client, init_data_factory):
    """Проверяет раздельные сессии пользователей на одном устройстве."""
    device_id = str(uuid4())
    first = _login(client, init_data_factory(), device_id)
    other = _login(client, init_data_factory(telegram_id=987654321), device_id)
    repeated = _login(client, init_data_factory(), device_id)
    assert _claims(repeated["access_token"], "access")[1] == _claims(
        first["access_token"], "access"
    )[1]
    assert other["user"]["id"] != repeated["user"]["id"]
    assert client.portal.call(_count_sessions) == 2


@pytest.mark.parametrize("existing", [False, True])
def test_concurrent_logins_on_same_device_keep_one_session(
    client, init_data_factory, existing
):
    """Проверяет сохранение одной сессии при параллельном входе с устройства."""
    init_data = init_data_factory()
    device_id = str(uuid4())
    if existing:
        _login(client, init_data, device_id)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(
                client.post,
                "/api/auth/telegram",
                json={"init_data": init_data},
                headers={"X-Device-Id": device_id},
            )
            for _ in range(2)
        ]
        responses = [future.result(timeout=15) for future in futures]

    assert [response.status_code for response in responses] == (
        [200, 200] if existing else [202, 202]
    )
    if not existing:
        assert all(response.json()["needs_registration"] for response in responses)
        assert client.portal.call(_count_users) == 0
        assert client.portal.call(_count_sessions) == 0
        return
    tokens = [response.json() for response in responses]
    ids = {_claims(token["access_token"], "access")[1] for token in tokens}
    assert len(ids) == 1
    assert client.portal.call(_count_users) == 1
    assert client.portal.call(_count_sessions) == 1
    session_id = next(iter(ids))
    current_hash = client.portal.call(_session_state, session_id)[0]
    assert sum(
        hashlib.sha256(token["refresh_token"].encode()).hexdigest() == current_hash
        for token in tokens
    ) == 1


def test_concurrent_first_logins_request_registration_without_creating_users(
    client,
    init_data_factory,
):
    """Проверяет запрос регистрации при параллельном первом входе без создания пользователя."""
    init_data = init_data_factory()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(
                client.post,
                "/api/auth/telegram",
                json={"init_data": init_data},
                headers={"X-Device-Id": str(uuid4())},
            )
            for _ in range(2)
        ]
        responses = [future.result(timeout=15) for future in futures]

    assert [response.status_code for response in responses] == [202, 202]
    assert all(response.json()["needs_registration"] for response in responses)
    assert client.portal.call(_count_users) == 0
    assert client.portal.call(_count_sessions) == 0


def test_new_login_removes_oldest_active_session_only_for_current_user(
    client,
    init_data_factory,
):
    """Проверяет удаление старейшей сессии только у вошедшего пользователя."""
    init_data = init_data_factory()
    tokens = [_login(client, init_data) for _ in range(5)]
    other = _login(client, init_data_factory(telegram_id=987654321))
    tokens.append(_login(client, init_data))
    user_id = tokens[-1]["user"]["id"]
    expected_ids = sorted(
        _claims(token["access_token"], "access")[1] for token in tokens[1:]
    )
    assert client.portal.call(_session_ids, user_id) == expected_ids
    assert client.portal.call(_count_sessions) == 6

    oldest = tokens[0]
    assert client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {oldest['access_token']}"},
    ).status_code == 401
    assert client.post(
        "/api/auth/refresh", json={"refresh_token": oldest["refresh_token"]}
    ).status_code == 401
    for valid in (tokens[-1], other):
        assert client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {valid['access_token']}"},
        ).status_code == 200


def test_expired_and_revoked_sessions_do_not_count_toward_limit(
    client,
    init_data_factory,
):
    """Проверяет исключение истёкших и отозванных сессий из лимита."""
    init_data = init_data_factory()
    first = _login(client, init_data)
    user_id = first["user"]["id"]
    client.portal.call(_add_cleanup_rows, user_id, datetime.now(timezone.utc))
    for _ in range(4):
        _login(client, init_data)

    assert client.portal.call(_count_sessions) == 8
    assert client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {first['access_token']}"},
    ).status_code == 200


def test_concurrent_logins_keep_active_session_limit(client, init_data_factory):
    """Проверяет соблюдение лимита активных сессий при параллельном входе."""
    init_data = init_data_factory()
    first = [_login(client, init_data) for _ in range(4)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(
                client.post,
                "/api/auth/telegram",
                json={"init_data": init_data},
                headers={"X-Device-Id": str(uuid4())},
            )
            for _ in range(2)
        ]
        responses = [future.result(timeout=15) for future in futures]

    assert [response.status_code for response in responses] == [200, 200]
    current_ids = client.portal.call(_session_ids, first[0]["user"]["id"])
    assert len(current_ids) == 5
    assert _claims(first[0]["access_token"], "access")[1] not in current_ids
    for response in responses:
        assert _claims(response.json()["access_token"], "access")[1] in current_ids


def test_reusing_device_at_session_limit_keeps_other_sessions(client, init_data_factory):
    """Проверяет повторный вход на устройстве при заполненном лимите сессий."""
    init_data = init_data_factory()
    devices = [str(uuid4()) for _ in range(5)]
    tokens = [_login(client, init_data, device) for device in devices]
    before = client.portal.call(_session_ids, tokens[0]["user"]["id"])
    repeated = _login(client, init_data, devices[0])
    assert _claims(repeated["access_token"], "access")[1] == _claims(
        tokens[0]["access_token"], "access"
    )[1]
    assert client.portal.call(_session_ids, repeated["user"]["id"]) == before


@pytest.mark.parametrize("device_id", [None, "not-a-uuid"])
def test_login_requires_valid_device_header(client, init_data_factory, device_id):
    """Проверяет обязательный корректный заголовок устройства."""
    client.headers.pop("X-Device-Id", None)
    headers = {} if device_id is None else {"X-Device-Id": device_id}
    response = client.post(
        "/api/auth/telegram",
        json={"init_data": init_data_factory()},
        headers=headers,
    )
    assert response.status_code == 422
    assert client.portal.call(_count_sessions) == 0


def test_me_and_refresh_reject_missing_tampered_and_wrong_token_types(
    client,
    init_data_factory,
):
    """Проверяет отказ для отсутствующего, изменённого или неверно типизированного токена."""
    tokens = _login(client, init_data_factory())
    client.cookies.clear()
    assert client.get("/api/auth/me").status_code == 401
    assert (
        client.get(
            "/api/auth/me",
            headers={
                "Authorization": f"Bearer {_tamper_signature(tokens['access_token'])}"
            },
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {tokens['refresh_token']}"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/refresh",
            json={"refresh_token": tokens["access_token"]},
        ).status_code
        == 401
    )


def test_me_and_refresh_reject_signed_tokens_with_invalid_claims(
    client,
    init_data_factory,
):
    """Проверяет отказ для подписанного токена с некорректными claims."""
    tokens = _login(client, init_data_factory())
    user_id, session_id = _claims(tokens["access_token"], "access")
    missing_session_access = security.create_access_token(uid=str(user_id), data={})
    malformed_user_refresh = security.create_refresh_token(
        uid="not-a-user-id",
        data={"session_id": session_id},
    )
    huge_user_access = security.create_access_token(
        uid="9" * 128,
        data={"session_id": session_id},
    )
    huge_user_refresh = security.create_refresh_token(
        uid="9" * 128,
        data={"session_id": session_id},
    )

    access_response = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {missing_session_access}"},
    )
    refresh_response = client.post(
        "/api/auth/refresh",
        json={"refresh_token": malformed_user_refresh},
    )
    huge_access_response = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {huge_user_access}"},
    )
    huge_refresh_response = client.post(
        "/api/auth/refresh",
        json={"refresh_token": huge_user_refresh},
    )

    assert access_response.status_code == 401
    assert refresh_response.status_code == 401
    assert huge_access_response.status_code == 401
    assert huge_refresh_response.status_code == 401


def test_expired_access_is_rejected_but_refresh_still_works(client, init_data_factory):
    """Проверяет отказ для истёкшего access-токена при работающем refresh-токене."""
    tokens = _login(client, init_data_factory())
    user_id, session_id = _claims(tokens["access_token"], "access")
    expired_access = security.create_access_token(
        uid=str(user_id),
        data={"session_id": session_id},
        expiry=timedelta(seconds=-1),
    )

    assert (
        client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {expired_access}"},
        ).status_code
        == 401
    )
    refreshed = client.post(
        "/api/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert refreshed.status_code == 200


def test_expired_refresh_does_not_change_session(client, init_data_factory):
    """Проверяет неизменность сессии при истёкшем refresh-токене."""
    tokens = _login(client, init_data_factory())
    user_id, session_id = _claims(tokens["refresh_token"], "refresh")
    expired_refresh = security.create_refresh_token(
        uid=str(user_id),
        data={"session_id": session_id},
        expiry=timedelta(seconds=-1),
    )
    before = client.portal.call(_session_state, session_id)

    response = client.post(
        "/api/auth/refresh",
        json={"refresh_token": expired_refresh},
    )
    after = client.portal.call(_session_state, session_id)
    assert response.status_code == 401
    assert after == before


@pytest.mark.parametrize(
    "invalid_kind",
    ["bad_signature", "stale", "future", "duplicate", "malformed_user"],
)
def test_telegram_login_rejects_invalid_init_data(
    client,
    init_data_factory,
    invalid_kind: str,
):
    """Проверяет отказ при некорректных init data Telegram."""
    now = int(time.time())
    if invalid_kind == "bad_signature":
        init_data = init_data_factory()
        hash_start = init_data.index("hash=") + len("hash=")
        old_hash = init_data[hash_start : hash_start + 64]
        replacement = "0" if old_hash[0] != "0" else "1"
        init_data = f"{init_data[:hash_start]}{replacement}{old_hash[1:]}"
    elif invalid_kind == "stale":
        init_data = init_data_factory(auth_date=now - 86_401)
    elif invalid_kind == "future":
        init_data = init_data_factory(auth_date=now + 90)
    elif invalid_kind == "duplicate":
        init_data = f"{init_data_factory(auth_date=now)}&auth_date={now}"
    else:
        init_data = init_data_factory(
            user={"id": "123456789", "first_name": "Malformed"}
        )

    response = client.post("/api/auth/telegram", json={"init_data": init_data})
    assert response.status_code == 401
    assert client.portal.call(_count_users) == 0


def test_telegram_login_accepts_signed_init_data_from_23_hours_ago(
    client, init_data_factory
):
    """Проверяет приём подписанных init data возрастом 23 часа."""
    init_data = init_data_factory(auth_date=int(time.time()) - 23 * 60 * 60)

    response = client.post("/api/auth/telegram", json={"init_data": init_data})

    assert response.status_code == 202
    assert response.json()["needs_registration"] is True


def test_dev_mode_accepts_stale_data_but_keeps_other_init_data_checks(
    client,
    init_data_factory,
    monkeypatch,
):
    """Проверяет проверки init data в dev-режиме при устаревшей метке времени."""
    monkeypatch.setattr(settings, "DEV_MODE", True)

    old_but_signed = client.post(
        "/api/auth/telegram",
        json={"init_data": init_data_factory(auth_date=1)},
    )
    assert old_but_signed.status_code == 202
    assert old_but_signed.json()["needs_registration"] is True

    malformed_date = client.post(
        "/api/auth/telegram",
        json={"init_data": init_data_factory(auth_date="not-a-date")},
    )
    assert malformed_date.status_code == 401

    future_date = client.post(
        "/api/auth/telegram",
        json={"init_data": init_data_factory(auth_date=int(time.time()) + 90)},
    )
    assert future_date.status_code == 401

    bad_signature = init_data_factory(auth_date=1)
    hash_start = bad_signature.index("hash=") + len("hash=")
    old_hash = bad_signature[hash_start : hash_start + 64]
    replacement = "0" if old_hash[0] != "0" else "1"
    bad_signature = f"{bad_signature[:hash_start]}{replacement}{old_hash[1:]}"
    rejected = client.post(
        "/api/auth/telegram",
        json={"init_data": bad_signature},
    )
    assert rejected.status_code == 401


def test_concurrent_refresh_has_one_winner(client, init_data_factory):
    """Проверяет единственный успешный запрос при параллельном обновлении токена."""
    tokens = _login(client, init_data_factory())

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(
                client.post,
                "/api/auth/refresh",
                json={"refresh_token": tokens["refresh_token"]},
            )
            for _ in range(2)
        ]
        responses = [future.result(timeout=15) for future in futures]

    assert sorted(response.status_code for response in responses) == [200, 401]
    winner = next(
        response.json() for response in responses if response.status_code == 200
    )
    session_id = _claims(tokens["refresh_token"], "refresh")[1]
    state = client.portal.call(_session_state, session_id)
    assert state is not None
    assert state[0] == hashlib.sha256(winner["refresh_token"].encode()).hexdigest()
    assert client.portal.call(_count_sessions) == 1


async def _add_cleanup_rows(user_id: int, now: datetime) -> None:
    """Добавляет тестовые сессии разных состояний для очистки."""
    async with AsyncSessionLocal() as db:
        db.add_all(
            [
                AuthSession(
                    id=str(uuid4()),
                    user_id=user_id,
                    device_id=str(uuid4()),
                    refresh_token_hash="a" * 64,
                    created_at=now - timedelta(days=1),
                    expires_at=now - timedelta(seconds=1),
                ),
                AuthSession(
                    id=str(uuid4()),
                    user_id=user_id,
                    device_id=str(uuid4()),
                    refresh_token_hash="b" * 64,
                    created_at=now - timedelta(days=1),
                    expires_at=now + timedelta(days=1),
                    revoked_at=now,
                ),
                AuthSession(
                    id=str(uuid4()),
                    user_id=user_id,
                    device_id=str(uuid4()),
                    refresh_token_hash="c" * 64,
                    created_at=now - timedelta(days=1),
                    expires_at=now,
                ),
            ]
        )
        await db.commit()


def test_cleanup_removes_expired_and_revoked_sessions_without_retention(
    client,
    init_data_factory,
):
    """Проверяет удаление истёкших и отозванных сессий без срока хранения."""
    tokens = _login(client, init_data_factory())
    user_id = tokens["user"]["id"]
    active_session_id = _claims(tokens["access_token"], "access")[1]
    now = datetime.now(timezone.utc)
    client.portal.call(_add_cleanup_rows, user_id, now)

    deleted = client.portal.call(cleanup_old_sessions)

    assert deleted == 3
    assert client.portal.call(_session_ids, user_id) == [active_session_id]
    assert client.portal.call(_count_users) == 1
    assert (
        client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        ).status_code
        == 200
    )


def test_test_login_is_disabled_by_default(client):
    """Проверяет отключённый по умолчанию тестовый вход."""
    assert client.post("/api/auth/test-login").status_code == 404


def test_test_login_uses_one_shared_test_user(client, monkeypatch):
    """Проверяет использование общей учётной записи для тестового входа."""
    monkeypatch.setattr(settings, "TEST_LOGIN_ENABLED", True)

    first = client.post("/api/auth/test-login")
    second = client.post("/api/auth/test-login", headers={"X-Device-Id": str(uuid4())})

    assert first.status_code == second.status_code == 200
    assert "set-cookie" in first.headers
    users = [
        client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {response.json()['access_token']}"},
        ).json()
        for response in (first, second)
    ]
    assert users[0]["id"] == users[1]["id"]
    assert users[0]["telegram_id"] == 0
    assert users[0]["first_name"] == "Тестовый"
    assert users[0]["telegram_notifications_enabled"] is False
