"""Configuration guards for isolated local listing workers."""
from __future__ import annotations

import ntpath
import os
from pathlib import Path
from urllib.parse import parse_qsl, urlparse

PRODUCTION_RENDER_URL = "https://vk-to-telegram-1.onrender.com"
STAGING_RENDER_URL = "https://vk-to-telegram-test-fra.onrender.com"
STAGING_OREGON_RENDER_URL = "https://vk-to-telegram-test.onrender.com"
STAGING_ACCEPTANCE_RENDER_URL = "https://kiraf-add-object-acceptance-fra.onrender.com"
STAGING_RENDER_URLS = frozenset({
    STAGING_RENDER_URL, STAGING_OREGON_RENDER_URL, STAGING_ACCEPTANCE_RENDER_URL,
})
STAGING_RENDER_URL_BY_SERVICE_ID = {
    "srv-dbv15mgm7kps739u5lh0": STAGING_OREGON_RENDER_URL,
    "srv-dc7loojm8hqs738499bg": STAGING_RENDER_URL,
    "srv-dcc5cr6q1p3s738efk3g": STAGING_ACCEPTANCE_RENDER_URL,
}
# The current PR's static second-bot webhook owner is acceptance-FRA only.
FRANKFURT_STAGING_RENDER_URL_BY_SERVICE_ID = {
    "srv-dcc5cr6q1p3s738efk3g": STAGING_ACCEPTANCE_RENDER_URL,
}
PRODUCTION_RENDER_SERVICE_ID = "srv-d90ja4btqb8s73ft58a0"
STAGING_RENDER_SERVICE_IDS = {
    "srv-dbv15mgm7kps739u5lh0",
    "srv-dc7loojm8hqs738499bg",
    "srv-dcc5cr6q1p3s738efk3g",
}
PRODUCTION_AVITO_PROFILE = r"D:\БОТ\AvitoParserProfile"
PRODUCTION_CIAN_PROFILE = r"D:\БОТ\CianParserProfile"
STAGING_AVITO_PROFILE = r"D:\KiraF-Staging\AvitoChromeProfile"
STAGING_CIAN_PROFILE = r"D:\KiraF-Staging\CianChromeProfile"
STAGING_CIAN_CDP_URL = "http://127.0.0.1:9224"
STAGING_DATABASE_HOST = "proba-postgres-test-proba-project.g.aivencloud.com"
STAGING_DATABASE_PORT = 27922
STAGING_DATABASE_NAME = "defaultdb"


def _enabled(env, key: str) -> bool:
    return str(env.get(key, "false")).strip().lower() in {"1", "true", "yes", "on"}


def validate_staging_database_url(database_url: str | None) -> None:
    """Reject staging database URLs that do not exactly identify the staging target."""
    raw_url = str(database_url or "")
    if not raw_url:
        raise ValueError("DATABASE_URL is not configured for staging")
    if raw_url != raw_url.strip() or any(
        char.isspace() or ord(char) < 0x20 or ord(char) == 0x7F
        for char in raw_url
    ):
        raise ValueError("Invalid staging DATABASE_URL")

    try:
        parsed = urlparse(raw_url)
        port = parsed.port
        query = parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise ValueError("Invalid staging DATABASE_URL") from None

    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or parsed.hostname != STAGING_DATABASE_HOST
        or port != STAGING_DATABASE_PORT
        or parsed.path != f"/{STAGING_DATABASE_NAME}"
        or parsed.params
        or query != [("sslmode", "require")]
        or parsed.fragment
    ):
        raise ValueError(
            "DATABASE_URL does not match the approved staging PostgreSQL target"
        )


def connect_staging_database(database_url, *, autocommit=False, connect_fn=None):
    """Connect only to the approved staging target and redact driver errors.

    connect_fn is injectable for tests. The original driver exception is
    intentionally suppressed because PostgreSQL drivers may include DSN
    details in their exception text.
    """
    validate_staging_database_url(database_url)
    if connect_fn is None:
        import psycopg
        connect_fn = psycopg.connect
    try:
        return connect_fn(str(database_url), autocommit=autocommit)
    except Exception as exc:
        error_type = type(exc).__name__
        raise RuntimeError(
            f"Staging PostgreSQL connection failed ({error_type})"
        ) from None


def resolve_database_environment(environ=None) -> str:
    """Resolve explicit local mode or a known Render service ID; fail closed otherwise."""
    env = os.environ if environ is None else environ
    render_marker_present = "RENDER" in env
    render_marker = str(env.get("RENDER", "")).strip().lower()
    service_id_present = "RENDER_SERVICE_ID" in env
    service_id = str(env.get("RENDER_SERVICE_ID", "")).strip()
    worker_environment = str(env.get("WORKER_ENVIRONMENT", "")).strip().lower()
    is_render = render_marker_present or service_id_present

    if render_marker_present and render_marker != "true":
        raise ValueError("Invalid Render runtime marker")

    if is_render:
        if not service_id:
            raise ValueError("RENDER_SERVICE_ID is missing; refusing database connection")
        if service_id in STAGING_RENDER_SERVICE_IDS:
            environment = "staging"
        elif service_id == PRODUCTION_RENDER_SERVICE_ID:
            environment = "production"
        else:
            raise ValueError("Unknown Render service identity; refusing database connection")
        if worker_environment:
            if worker_environment not in {"production", "staging"}:
                raise ValueError("WORKER_ENVIRONMENT must be production or staging")
            if worker_environment != environment:
                raise ValueError(
                    "WORKER_ENVIRONMENT conflicts with the Render service identity"
                )
        return environment

    if worker_environment:
        if worker_environment not in {"production", "staging"}:
            raise ValueError("WORKER_ENVIRONMENT must be production or staging")
        return worker_environment
    raise ValueError(
        "WORKER_ENVIRONMENT is required outside Render; refusing database connection"
    )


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
    environment = resolve_database_environment(env)
    allow_production = _enabled(env, "ALLOW_PRODUCTION_WORKER")
    if environment == "staging":
        is_render = "RENDER" in env or "RENDER_SERVICE_ID" in env
        if is_render:
            approved_url = STAGING_RENDER_URL_BY_SERVICE_ID.get(
                str(env.get("RENDER_SERVICE_ID", "")).strip()
            )
            if approved_url is None or raw_url != approved_url:
                raise ValueError(
                    "Staging worker may connect only to an approved staging Render service matching its exact service identity"
                )
        else:
            if raw_url not in STAGING_RENDER_URLS:
                raise ValueError("Staging worker may connect only to an approved staging Render service")
            if _enabled(env, "TEAM_BOT_QUEUE_ENABLED") or _enabled(env, "TEAM_BOT_AUTH_ENABLED"):
                owner_service_id = str(env.get("TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID", "")).strip()
                owner_url = FRANKFURT_STAGING_RENDER_URL_BY_SERVICE_ID.get(owner_service_id)
                if owner_url is None:
                    raise ValueError(
                        "Local staging team worker requires an explicit Frankfurt TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID"
                    )
                if raw_url != owner_url:
                    raise ValueError(
                        "RENDER_SERVICE_URL must match the configured Frankfurt Telegram webhook owner"
                    )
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


def resolve_avito_chrome_profile(environ=None) -> str:
    """Choose a profile only for a known environment; staging cannot override its path."""
    env = os.environ if environ is None else environ
    environment = resolve_database_environment(env)
    configured_profile = str(env.get("AVITO_CHROME_USER_DATA_DIR", "")).strip()

    if environment == "staging":
        if (
            configured_profile
            and _normalized_windows_path(configured_profile)
            != _normalized_windows_path(STAGING_AVITO_PROFILE)
        ):
            raise ValueError("Staging Avito profile must use the isolated staging path")
        return STAGING_AVITO_PROFILE

    return configured_profile or PRODUCTION_AVITO_PROFILE


def validate_worker_environment(environ=None) -> str:
    """Validate cross-component invariants before the Worker can poll any queue."""
    env = os.environ if environ is None else environ
    environment = resolve_database_environment(env)
    if environment not in {"production", "staging"}:
        raise ValueError("WORKER_ENVIRONMENT must be production or staging")
    resolve_render_url(env)
    spool_enabled = _enabled(env, "LOCAL_MEDIA_SPOOL_ENABLED")
    upload_enabled = _enabled(env, "LOCAL_MEDIA_UPLOAD_ENABLED")
    if upload_enabled and not spool_enabled:
        raise ValueError("LOCAL_MEDIA_UPLOAD_ENABLED requires LOCAL_MEDIA_SPOOL_ENABLED=true")
    if upload_enabled and not _enabled(env, "TEAM_BOT_QUEUE_ENABLED"):
        raise ValueError("Local media uploader requires TEAM_BOT_QUEUE_ENABLED=true")
    spool_dir = str(env.get("LOCAL_MEDIA_SPOOL_DIR", "")).strip()
    if spool_dir and not (Path(spool_dir).expanduser().is_absolute() or ntpath.isabs(spool_dir)):
        raise ValueError("LOCAL_MEDIA_SPOOL_DIR must be an absolute path")
    if environment != "staging":
        return environment
    validate_staging_database_url(env.get("DATABASE_URL"))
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
