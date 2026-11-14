"""Проверка подписанных параметров запуска VK Mini App."""

import base64
import hashlib
import hmac
import re
import time
from urllib.parse import parse_qsl, urlencode

from app.config import settings


def verify_vk_init_data(init_data: str) -> dict[str, int | str] | None:
    """Проверяет подпись и срок действия параметров запуска VK."""
    if not settings.VK_APP_ID or not settings.VK_APP_SECRET:
        return None
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return None
    params: dict[str, str] = {}
    for key, value in pairs:
        if not key or key in params:
            return None
        params[key] = value

    sign = params.pop("sign", None)
    if sign is None or re.fullmatch(r"[A-Za-z0-9_-]+", sign) is None:
        return None
    signed = {key: value for key, value in params.items() if key.startswith("vk_")}
    if not signed or signed.get("vk_app_id") != str(settings.VK_APP_ID):
        return None
    check_string = urlencode(sorted(signed.items()))
    if not _is_valid_vk_sign(check_string, sign, settings.VK_APP_SECRET):
        return None

    timestamp = params.get("vk_ts", "")
    if not timestamp.isdecimal():
        return None
    age = int(time.time()) - int(timestamp)
    if age < -settings.VK_CLOCK_SKEW_SECONDS or age > settings.VK_LAUNCH_PARAMS_TTL_SECONDS:
        return None
    user_id_value = params.get("vk_user_id", "")
    if not user_id_value.isdecimal() or len(user_id_value) > 19:
        return None
    user_id = int(user_id_value)
    if user_id <= 0 or user_id > 9_223_372_036_854_775_807:
        return None
    return {
        "external_id": user_id,
        "username": None,
        "first_name": f"VK{user_id}",
        "last_name": None,
    }


def _is_valid_vk_sign(check_string: str, sign: str, secret: str) -> bool:
    """Сверяет подпись по параметрам vk_* в формате VK Apps."""
    digest = hmac.new(
        secret.encode("utf-8"), check_string.encode("utf-8"), hashlib.sha256
    ).digest()
    expected = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return hmac.compare_digest(sign, expected)
