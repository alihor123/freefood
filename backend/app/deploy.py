"""Принимает подписанный GitHub push и запускает отдельный systemd deploy."""

import hashlib
import hmac
import json
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from app.config import settings


deploy_router = APIRouter(tags=["Deploy"])
DEPLOY_REQUEST = Path(settings.GITHUB_DEPLOY_REQUEST_FILE)


def valid_signature(body: bytes, signature: str | None) -> bool:
    """Сверяет SHA-256 подпись исходного тела с секретом из .env."""
    if not settings.GITHUB_WEBHOOK_SECRET or not signature:
        return False
    expected = "sha256=" + hmac.new(
        settings.GITHUB_WEBHOOK_SECRET.encode(), body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


@deploy_router.post("/deploy/github", status_code=202)
async def github_push(request: Request) -> dict[str, str]:
    """Запускает деплой только для подписанного push в main нашего репозитория."""
    if not settings.GITHUB_WEBHOOK_SECRET:
        raise HTTPException(404, "Автодеплой выключен")

    body = await request.body()
    if len(body) > 1_000_000:
        raise HTTPException(413, "Слишком большой запрос")
    if not valid_signature(body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(403, "Неверная подпись GitHub")
    if request.headers.get("X-GitHub-Event") != "push":
        return {"status": "ignored"}

    try:
        event = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(400, "Некорректный JSON") from None
    if not isinstance(event, dict):
        raise HTTPException(400, "Некорректный JSON")
    if event.get("ref") != "refs/heads/main":
        return {"status": "ignored"}
    repository = event.get("repository")
    if not isinstance(repository, dict) or repository.get("full_name") != settings.GITHUB_REPOSITORY:
        raise HTTPException(403, "Другой репозиторий")

    # systemd.path следит за файлом. Бэкенду не нужны права запуска сервисов.
    try:
        descriptor = os.open(DEPLOY_REQUEST, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return {"status": "queued"}
    except OSError:
        raise HTTPException(503, "Не удалось поставить деплой в очередь") from None
    else:
        os.close(descriptor)
    return {"status": "queued"}
