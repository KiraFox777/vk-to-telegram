"""Configuration guards for the local listing worker.

The worker must never silently connect to the production Render service.
"""
from __future__ import annotations

import os
from urllib.parse import urlparse

PRODUCTION_RENDER_URL = "https://vk-to-telegram-1.onrender.com"


def resolve_render_url(environ=None) -> str:
    """Return an explicitly configured server URL or fail closed."""
    env = os.environ if environ is None else environ
    raw_url = str(env.get("RENDER_SERVICE_URL", "")).strip().rstrip("/")
    if not raw_url:
        raise ValueError(
            "Не задан RENDER_SERVICE_URL. Укажи адрес тестового сервера; "
            "worker не подключается к production по умолчанию."
        )

    parsed = urlparse(raw_url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Некорректный RENDER_SERVICE_URL.")

    is_loopback_http = (
        parsed.scheme == "http"
        and host in {"127.0.0.1", "localhost", "::1"}
    )
    if parsed.scheme != "https" and not is_loopback_http:
        raise ValueError("Для удалённого сервера требуется HTTPS.")

    production_host = urlparse(PRODUCTION_RENDER_URL).hostname
    is_production = host == production_host
    allow_production = str(env.get("ALLOW_PRODUCTION_WORKER", "")).strip().lower() in {
        "1", "true", "yes", "on"
    }
    if is_production and not allow_production:
        raise ValueError(
            "Подключение worker к production заблокировано. "
            "Для осознанного запуска требуется ALLOW_PRODUCTION_WORKER=true."
        )

    return raw_url
