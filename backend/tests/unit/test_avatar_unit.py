"""Изолированные проверки хранения аватара и решения о его загрузке."""

import asyncio
import hashlib
from unittest.mock import AsyncMock

import pytest

from app.auth import authentication as auth_service
from app.auth.models import User


PNG = b"\x89PNG\r\n\x1a\nimage"
PHOTO_URL = "https://t.me/avatar.png"


@pytest.mark.parametrize(
    ("avatar", "source_hash", "expected"),
    [
        (
            (PNG, "image/png"),
            "source-fingerprint",
            (PNG, "image/png", "source-fingerprint"),
        ),
        ((b"GIF89aimage", "image/gif"), None, (b"GIF89aimage", "image/gif", None)),
    ],
)
def test_store_avatar_saves_bytes_type_and_fingerprint(avatar, source_hash, expected):
    user = User()

    auth_service._store_avatar(user, avatar, source_hash)

    assert (
        user.avatar_bytes,
        user.avatar_content_type,
        user.avatar_source_hash,
    ) == expected
    assert user.has_avatar is True


def test_store_avatar_clears_all_fields_when_image_is_missing():
    user = User(
        avatar_bytes=PNG,
        avatar_content_type="image/png",
        avatar_source_hash="old-fingerprint",
    )

    auth_service._store_avatar(user, None, "new-fingerprint")

    assert user.avatar_bytes is None
    assert user.avatar_content_type is None
    assert user.avatar_source_hash is None
    assert user.has_avatar is False


def test_store_avatar_replaces_old_image_and_fingerprint():
    user = User(
        avatar_bytes=b"old-image",
        avatar_content_type="image/jpeg",
        avatar_source_hash="old-fingerprint",
    )

    auth_service._store_avatar(user, (PNG, "image/png"), "new-fingerprint")

    assert user.avatar_bytes == PNG
    assert user.avatar_content_type == "image/png"
    assert user.avatar_source_hash == "new-fingerprint"


def test_store_avatar_keeps_empty_profile_empty():
    user = User()

    auth_service._store_avatar(user, None, None)

    assert user.avatar_bytes is None
    assert user.avatar_content_type is None
    assert user.avatar_source_hash is None


def test_registration_avatar_fetches_when_photo_url_changes(monkeypatch):
    fetch = AsyncMock(return_value=(PNG, "image/png"))
    monkeypatch.setattr(auth_service, "_fetch_telegram_avatar", fetch)
    db = AsyncMock()
    user = User(
        id=19,
        avatar_bytes=b"old-image",
        avatar_content_type="image/jpeg",
        avatar_source_hash=hashlib.sha256(b"https://t.me/old-avatar.png").hexdigest(),
    )

    result = asyncio.run(
        auth_service._registration_avatar(user, PHOTO_URL, "telegram", db)
    )

    assert result[0] == (PNG, "image/png")
    assert result[1] == hashlib.sha256(PHOTO_URL.encode()).hexdigest()
    assert result[2] is False
    fetch.assert_awaited_once_with(PHOTO_URL)
    assert db.scalar.await_count == 0


def test_registration_avatar_fetches_new_telegram_photo_once(monkeypatch):
    fetch = AsyncMock(return_value=(PNG, "image/png"))
    monkeypatch.setattr(auth_service, "_fetch_telegram_avatar", fetch)
    db = AsyncMock()
    db.scalar.return_value = False

    result = asyncio.run(
        auth_service._registration_avatar(None, PHOTO_URL, "telegram", db)
    )

    expected_hash = hashlib.sha256(PHOTO_URL.encode()).hexdigest()
    assert result == ((PNG, "image/png"), expected_hash, False)
    fetch.assert_awaited_once_with(PHOTO_URL)
    assert db.scalar.await_count == 0


def test_registration_avatar_skips_download_for_unchanged_source(monkeypatch):
    fetch = AsyncMock()
    monkeypatch.setattr(auth_service, "_fetch_telegram_avatar", fetch)
    db = AsyncMock()
    db.scalar.return_value = True
    user = User(
        id=17,
        avatar_bytes=PNG,
        avatar_content_type="image/png",
        avatar_source_hash=hashlib.sha256(PHOTO_URL.encode()).hexdigest(),
    )

    result = asyncio.run(
        auth_service._registration_avatar(user, PHOTO_URL, "telegram", db)
    )

    assert result == (None, user.avatar_source_hash, True)
    fetch.assert_not_awaited()
    assert db.scalar.await_count == 1


def test_registration_avatar_retries_if_matching_fingerprint_has_no_bytes(monkeypatch):
    fetch = AsyncMock(return_value=(PNG, "image/png"))
    monkeypatch.setattr(auth_service, "_fetch_telegram_avatar", fetch)
    db = AsyncMock()
    db.scalar.return_value = False
    user = User(
        id=18,
        avatar_bytes=None,
        avatar_content_type="image/png",
        avatar_source_hash=hashlib.sha256(PHOTO_URL.encode()).hexdigest(),
    )

    result = asyncio.run(
        auth_service._registration_avatar(user, PHOTO_URL, "telegram", db)
    )

    assert result[0] == (PNG, "image/png")
    assert result[2] is False
    fetch.assert_awaited_once_with(PHOTO_URL)


def test_registration_avatar_uses_vk_loader_for_vk_identity(monkeypatch):
    vk_fetch = AsyncMock(return_value=(PNG, "image/png"))
    telegram_fetch = AsyncMock()
    monkeypatch.setattr(auth_service, "_fetch_vk_avatar", vk_fetch)
    monkeypatch.setattr(auth_service, "_fetch_telegram_avatar", telegram_fetch)
    db = AsyncMock()

    result = asyncio.run(auth_service._registration_avatar(None, PHOTO_URL, "vk", db))

    assert result[0] == (PNG, "image/png")
    vk_fetch.assert_awaited_once_with(PHOTO_URL)
    telegram_fetch.assert_not_awaited()
