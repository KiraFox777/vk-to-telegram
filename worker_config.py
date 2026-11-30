"""Configuration guards for isolated local listing workers."""
from __future__ import annotations

import ntpath
import os
from pathlib import Path
from urllib.parse import urlparse

PRODUCTION_RENDER_URL = "https://vk-to-telegram-1.onrender.com"
STAGING_RENDER_URL = "https://vk-to-telegram-test.onrender.com"
PRODUCTION_AVITO_PROFILE = r"D:\БОТ\AvitoParserProfile"
PRODUCTION_CIAN_PROFILE = r"D:\БОТ\CianParserProfile"
STAGING_AVITO_PROFILE = r"D:\KiraF-Staging\AvitoChromeProfile"
STAGING_CIAN_PROFILE = r"D:\KiraF-Staging\CianChromeProfile"
STAGING_CIAN_CDP_URL = "http://127.0.0.1:9224"


def _enabled(env, key: str) -> bool:
    return str(env.get(key, "false")).strip().lower() in {"1", "true", "yes", "on"}


def resolve_worker_env_file(environ=None, project_dir=None) -> Path | None:
    """Resolve an explicitly selected dotenv file; staging never falls back to .env."""
    env = os.environ if environ is None else environ
    environment = str(env.get("WORKER_ENVIRONMENT", "")).strip().lower()
    raw_path = str(env.get("WORKER_ENV_FILE", "")).strip()
    if environment == "staging" and not raw_path:
        raise ValueError("WORKER_ENV_FILE is required for the staging worker")
    if not raw_path:
        return None
    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        root = Path(project_dir) if project_dir is not None else Path(__file__).resolve().parent
        path = root / path
    path = path.resolve()
    if environment == "staging" and path.name.casefold() != ".env.staging":
        raise ValueError("Staging worker must load the dedicated .env.staging file")
    if environment != "staging" and path.name.casefold() == ".env.staging":
        raise ValueError("The staging dotenv file may only be selected in staging mode")
    if not path.is_file():
        raise ValueError("WORKER_ENV_FILE does not exist; refusing dotenv fallback")
    return path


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
    is_loopback_http = parsed.scheme == "http" and host in {"127.0.0.1", "localhost", "::1"}
    if parsed.scheme != "https" and not is_loopback_http:
        raise ValueError("Для удалённого сервера требуется HTTPS.")
    environment = str(env.get("WORKER_ENVIRONMENT", "production")).strip().lower()
    allow_production = _enabled(env, "ALLOW_PRODUCTION_WORKER")
    if environment == "staging":
        if raw_url != STAGING_RENDER_URL:
            raise ValueError("Staging worker may connect only to vk-to-telegram-test")
        if allow_production:
            raise ValueError("ALLOW_PRODUCTION_WORKER must be disabled in staging")
    production_host = urlparse(PRODUCTION_RENDER_URL).hostname
    if host == production_host and not allow_production:
        raise ValueError(
            "Подключение worker к production заблокировано. "
            "Для осознанного запуска требуется ALLOW_PRODUCTION_WORKER=true."
        )
    return raw_url


def _normalized_windows_path(value: str) -> str:
    return ntpath.normcase(ntpath.normpath(str(value or "").strip().replace("/", "\\")))


def validate_worker_environment(environ=None) -> str:
    """Validate cross-component invariants before the Worker can poll any queue."""
    env = os.environ if environ is None else environ
    environment = str(env.get("WORKER_ENVIRONMENT", "production")).strip().lower()
    if environment not in {"production", "staging"}:
        raise ValueError("WORKER_ENVIRONMENT must be production or staging")
    resolve_render_url(env)
    if environment != "staging":
        return environment
    if not _enabled(env, "TEAM_BOT_QUEUE_ENABLED"):
        raise ValueError("Staging worker requires TEAM_BOT_QUEUE_ENABLED=true")
    local_secret = str(env.get("LOCAL_SERVER_SECRET", "")).strip()
    if not local_secret or local_secret.casefold().startswith("replace_with_"):
        raise ValueError("Staging worker requires its separate, non-placeholder LOCAL_SERVER_SECRET")
    worker_id = str(env.get("TEAM_BOT_WORKER_ID", "")).strip()
    if not worker_id or len(worker_id) > 128 or not all(
        char.isalnum() or char in "-_." for char in worker_id
    ):
        raise ValueError("Staging worker requires a valid TEAM_BOT_WORKER_ID")
    avito_profile = _normalized_windows_path(env.get("AVITO_CHROME_USER_DATA_DIR", ""))
    cian_profile = _normalized_windows_path(env.get("CIAN_CHROME_USER_DATA_DIR", ""))
    if not avito_profile or not cian_profile:
        raise ValueError("Staging worker requires separate Avito and Cian Chrome profiles")
    if avito_profile == _normalized_windows_path(PRODUCTION_AVITO_PROFILE):
        raise ValueError("Staging Avito profile must not reuse the production Chrome profile")
    if cian_profile == _normalized_windows_path(PRODUCTION_CIAN_PROFILE):
        raise ValueError("Staging Cian profile must not reuse the production Chrome profile")
    if avito_profile == cian_profile:
        raise ValueError("Staging Avito and Cian must use different Chrome profiles")
    if avito_profile != _normalized_windows_path(STAGING_AVITO_PROFILE):
        raise ValueError("Staging Avito profile must use the documented isolated profile path")
    if cian_profile != _normalized_windows_path(STAGING_CIAN_PROFILE):
        raise ValueError("Staging Cian profile must use the documented isolated profile path")
    cdp_url = str(env.get("CIAN_CDP_URL", "")).strip()
    parsed_cdp = urlparse(cdp_url)
    try:
        cdp_port = parsed_cdp.port
    except ValueError as exc:
        raise ValueError("Invalid staging CIAN_CDP_URL") from exc
    if (
        parsed_cdp.scheme != "http"
        or parsed_cdp.hostname not in {"127.0.0.1", "localhost", "::1"}
        or cdp_port != 9224
        or parsed_cdp.username
        or parsed_cdp.password
        or parsed_cdp.query
        or parsed_cdp.fragment
        or parsed_cdp.path not in {"", "/"}
        or cdp_url.rstrip("/") != STAGING_CIAN_CDP_URL
    ):
        raise ValueError("Staging CIAN_CDP_URL must be the loopback endpoint on port 9224")
    return environment
