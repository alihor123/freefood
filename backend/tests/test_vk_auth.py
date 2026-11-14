import hashlib
import hmac
import time
from urllib.parse import urlencode

import base64
import pytest

from app.auth.vk import _is_valid_vk_sign, verify_vk_init_data
from app.auth.models import User
from app.config import settings
from app.database import AsyncSessionLocal
from sqlalchemy import select


@pytest.fixture(autouse=True)
def vk_test_settings(monkeypatch):
    monkeypatch.setattr(settings, "VK_APP_ID", 123456)
    monkeypatch.setattr(settings, "VK_APP_SECRET", "test-vk-app-secret")


def _signed_vk_data(user_id: int = 87654321) -> str:
    params = {
        "vk_app_id": str(settings.VK_APP_ID),
        "vk_ts": str(int(time.time())),
        "vk_user_id": str(user_id),
    }
    check_string = urlencode(sorted(params.items()))
    digest = hmac.new(settings.VK_APP_SECRET.encode(), check_string.encode(), hashlib.sha256).digest()
    params["sign"] = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return urlencode(params)


def test_vk_launch_signature_returns_verified_identity():
    assert verify_vk_init_data(_signed_vk_data()) == {
        "external_id": 87654321,
        "username": None,
        "first_name": "VK87654321",
        "last_name": None,
    }


def test_vk_launch_rejects_duplicate_parameters():
    data = _signed_vk_data()
    assert verify_vk_init_data(f"{data}&vk_ts=1") is None


def test_vk_launch_rejects_tampering():
    data = _signed_vk_data().replace("87654321", "87654322")
    assert verify_vk_init_data(data) is None


def test_signature_matches_official_vk_example_vector():
    check_string = (
        "vk_access_token_settings=&vk_app_id=6736218&vk_are_notifications_enabled=1"
        "&vk_is_app_user=1&vk_language=ru&vk_platform=android&vk_user_id=494075"
    )
    assert _is_valid_vk_sign(
        check_string,
        "htQFduJpLxz7ribXRZpDFUH-XEUhC9rBPTJkjUFEkRA",
        "wvl68m4dR1UpLrVRli",
    )


def test_vk_registration_and_telegram_user_can_share_external_id(
    client, init_data_factory, monkeypatch
):
    monkeypatch.setattr(settings, "VK_APP_ID", 123456)
    monkeypatch.setattr(settings, "VK_APP_SECRET", "test-vk-app-secret")
    vk_data = _signed_vk_data(user_id=700001)
    headers = {"X-Device-Id": "77e08c12-a0ba-4f5c-9fe7-c9e2159f6839"}
    pending = client.post("/api/auth/vk", json={"init_data": vk_data}, headers=headers)
    assert pending.status_code == 202
    registered = client.post(
        "/api/auth/register",
        json={"platform": "vk", "init_data": vk_data, "city_id": 1, "skip": True},
        headers=headers,
    )
    assert registered.status_code == 200
    vk_user = registered.json()["user"]
    assert vk_user["platform"] == "vk"
    assert vk_user["external_id"] == 700001
    assert vk_user["telegram_id"] is None
    assert vk_user["notifications_enabled"] is False
    refreshed = client.post(
        "/api/auth/refresh", json={"refresh_token": registered.json()["refresh_token"]}
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["user"]["id"] == vk_user["id"]

    telegram_data = init_data_factory(telegram_id=700001)
    telegram_pending = client.post(
        "/api/auth/telegram", json={"init_data": telegram_data}, headers=headers
    )
    assert telegram_pending.status_code == 202
    telegram_registered = client.post(
        "/api/auth/register",
        json={"init_data": telegram_data, "city_id": 1, "skip": True},
        headers=headers,
    )
    assert telegram_registered.status_code == 200
    tg_user = telegram_registered.json()["user"]
    assert tg_user["platform"] == "telegram"
    assert tg_user["telegram_id"] == 700001
    assert tg_user["id"] != vk_user["id"]

    async def load_platforms():
        async with AsyncSessionLocal() as db:
            return list(
                (await db.scalars(select(User.platform).where(User.external_id == 700001))).all()
            )

    assert sorted(client.portal.call(load_platforms)) == ["telegram", "vk"]


def test_vk_onboarding_can_load_city_store_and_locations_before_signup(
    client, catalog
):
    launch_data = _signed_vk_data(user_id=700002)
    headers = {"X-Device-Id": "53c7a49f-8c60-4c47-a8e6-8e4ac238f73e"}
    pending = client.post(
        "/api/auth/vk", json={"init_data": launch_data}, headers=headers
    )
    assert pending.status_code == 202

    common_body = {"platform": "vk", "init_data": launch_data}
    cities = client.post("/api/registration/cities", json=common_body)
    assert cities.status_code == 200
    assert cities.json()["items"]

    stores = client.post(
        "/api/registration/stores",
        json={**common_body, "city_id": 1},
    )
    assert stores.status_code == 200
    assert stores.json()["items"]

    locations = client.post(
        "/api/registration/locations",
        json={**common_body, "city_id": 1, "store_id": catalog["store"]},
    )
    assert locations.status_code == 200

    registered = client.post(
        "/api/auth/register",
        json={**common_body, "city_id": 1, "skip": True},
        headers=headers,
    )
    assert registered.status_code == 200
    assert registered.json()["user"]["platform"] == "vk"


def test_vk_layout_diagnostics_is_limited_to_one_vk_profile(
    client, init_data_factory
):
    payload = {
        "inner_height": 800,
        "client_height": 800,
        "visual_height": 800,
        "screen_height": 900,
        "dpr": 2,
        "app_height": 800,
        "footer_top": 700,
        "footer_bottom": 780,
        "footer_padding_bottom": 16,
        "vk_bottom": 20,
        "safe_bottom": 10,
    }
    headers = {"X-Device-Id": "b7c66071-5a31-4bfa-a705-002a467fe8f2"}
    vk_data = _signed_vk_data(user_id=479080588)
    pending = client.post("/api/auth/vk", json={"init_data": vk_data}, headers=headers)
    assert pending.status_code == 202
    vk_tokens = client.post(
        "/api/auth/register",
        json={"platform": "vk", "init_data": vk_data, "city_id": 1, "skip": True},
        headers=headers,
    )
    assert vk_tokens.status_code == 200
    vk_response = client.post(
        "/api/auth/vk-layout-diagnostics",
        json=payload,
        headers={"Authorization": f"Bearer {vk_tokens.json()['access_token']}"},
    )
    assert vk_response.status_code == 204

    tg_data = init_data_factory(telegram_id=479080588)
    tg_tokens = client.post(
        "/api/auth/register",
        json={"init_data": tg_data, "city_id": 1, "skip": True},
        headers=headers,
    )
    assert tg_tokens.status_code == 200
    tg_response = client.post(
        "/api/auth/vk-layout-diagnostics",
        json=payload,
        headers={"Authorization": f"Bearer {tg_tokens.json()['access_token']}"},
    )
    assert tg_response.status_code == 403

    invalid = {**payload, "dpr": "NaN"}
    rejected = client.post(
        "/api/auth/vk-layout-diagnostics",
        json=invalid,
        headers={"Authorization": f"Bearer {vk_tokens.json()['access_token']}"},
    )
    assert rejected.status_code == 422


@pytest.mark.parametrize("offset", [-settings.VK_LAUNCH_PARAMS_TTL_SECONDS - 1, settings.VK_CLOCK_SKEW_SECONDS + 1])
def test_vk_launch_rejects_expired_and_future_timestamps(offset, monkeypatch):
    monkeypatch.setattr(settings, "VK_APP_ID", 123456)
    monkeypatch.setattr(settings, "VK_APP_SECRET", "test-vk-app-secret")
    params = {
        "vk_app_id": "123456",
        "vk_ts": str(int(time.time()) + offset),
        "vk_user_id": "87654321",
    }
    check_string = urlencode(sorted(params.items()))
    digest = hmac.new(settings.VK_APP_SECRET.encode(), check_string.encode(), hashlib.sha256).digest()
    params["sign"] = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    assert verify_vk_init_data(urlencode(params)) is None


def test_vk_launch_rejects_empty_app_secret(monkeypatch):
    monkeypatch.setattr(settings, "VK_APP_ID", 123456)
    monkeypatch.setattr(settings, "VK_APP_SECRET", "")
    assert verify_vk_init_data(_signed_vk_data()) is None
