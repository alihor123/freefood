"""Проверки cookie-защиты и подписанного запроса на деплой."""

import hashlib
import hmac
import json

from pydantic import HttpUrl

from app.config import settings


def test_cookie_mutation_requires_own_origin(client, init_data_factory, monkeypatch):
    """Cookie из Telegram Web не должна работать с чужой страницы."""
    init_data = init_data_factory()
    login = client.post("/api/auth/telegram", json={"init_data": init_data})
    assert login.status_code in {200, 202}
    if login.status_code == 202:
        registration = client.post(
            "/api/auth/register",
            json={"init_data": init_data, "city_id": 1, "skip": True},
        )
        assert registration.status_code == 200
        login = registration

    monkeypatch.setattr(settings, "JWT_COOKIE_SAMESITE", "none")
    monkeypatch.setattr(settings, "TELEGRAM_MINI_APP_URL", HttpUrl("https://freefood.a4dev.ru"))
    body = {"telegram_notifications_enabled": False}

    assert client.patch("/api/auth/me", json=body).status_code == 403
    assert client.patch(
        "/api/auth/me", json=body, headers={"Origin": "https://evil.example"}
    ).status_code == 403
    assert client.patch(
        "/api/auth/me", json=body, headers={"Origin": "https://freefood.a4dev.ru"}
    ).status_code == 200
    assert client.post("/api/auth/refresh", headers={"Origin": "https://evil.example"}).status_code == 403
    refreshed = client.post(
        "/api/auth/refresh", headers={"Origin": "https://freefood.a4dev.ru"}
    )
    assert refreshed.status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    access_token = refreshed.json()["access_token"]
    client.cookies.clear()
    assert client.patch(
        "/api/auth/me", json=body,
        headers={"Authorization": f"Bearer {access_token}"},
    ).status_code == 200


def test_webhook_checks_signature_branch_and_repository(client, monkeypatch, tmp_path):
    """Файл деплоя появляется лишь после настоящего push в main."""
    import app.deploy as deploy

    marker = tmp_path / "request"
    monkeypatch.setattr(deploy, "DEPLOY_REQUEST", marker)
    monkeypatch.setattr(settings, "GITHUB_WEBHOOK_SECRET", "test-secret")
    payload = {"ref": "refs/heads/main", "repository": {"full_name": "alihor123/freefood"}}

    def send_push():
        """Формирует подписанный push-запрос для проверки вебхука."""
        body = json.dumps(payload).encode()
        signature = "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()
        return client.post(
            "/api/deploy/github", content=body,
            headers={"X-GitHub-Event": "push", "X-Hub-Signature-256": signature},
        )

    assert client.post("/api/deploy/github", content=b"{}", headers={"X-GitHub-Event": "push"}).status_code == 403
    assert not marker.exists()
    payload["ref"] = "refs/heads/other"
    assert send_push().json() == {"status": "ignored"}
    assert not marker.exists()
    payload["ref"] = "refs/heads/main"
    payload["repository"]["full_name"] = "someone/other"
    assert send_push().status_code == 403
    payload["repository"]["full_name"] = "alihor123/freefood"
    assert send_push().json() == {"status": "queued"}
    assert marker.exists()
