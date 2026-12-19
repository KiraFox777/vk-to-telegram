import atexit

from flask import Flask, request, jsonify

from avito_queue import enqueue, claim, complete, fail, get_job, begin_send, release_send

import requests
import logging
import time
import threading
import os
import json
import re
import html
import hmac
from urllib.parse import urljoin, urlparse

from youla_parser import parse_youla, format_youla_text, set_learned_district_rules
from district_learning import get_learned_district_rules
from address_utils import normalize_street_name
from vk_workflow import send_prepare_message, is_vk_callback, handle_vk_callback, handle_vk_message
from vk_database import send_database_prepare_message, is_vkdb_callback, handle_vkdb_callback, handle_vkdb_message
from team_access import NotAuthorized
from database import (
    connect,
    check_connection as check_database_connection,
    warm_database_drivers,
)
from team_commands import is_team_command, execute_team_command
from team_events import (
    claim_incoming_event, begin_incoming_event_sending,
    finish_incoming_event, ensure_incoming_event_claim,
)
from listing_history import get_previous_success, record_successful_processing, format_previous_notice
from team_ingress import (
    team_auth_enabled, authorize_telegram_update, authorize_vk_update,
    telegram_webhook_secret_configured, verify_telegram_webhook_secret,
    telegram_actor,
)
from team_worker_api import team_worker_api, queue_enabled, enqueue_for_user, send_listing_control_card
from telegram_listing_callbacks import (
    handle_listing_callback, handle_pending_listing_message,
    listing_callback_feedback, schedule_listing_callback_ack,
)
from team_vk_adapter import (
    send_message as send_vk_message, callback_button as vk_callback_button,
    build_keyboard as build_vk_keyboard, answer_message_event as answer_vk_message_event,
    upload_message_photos as upload_vk_message_photos,
)


app = Flask(__name__)
# Ensure diagnostic and operational INFO records reach Render logs.
app.logger.setLevel(logging.INFO)
app.register_blueprint(team_worker_api)

# Warm PostgreSQL drivers on the single-threaded import path before Gunicorn
# dispatches requests. This imports libraries only; it does not open a DB connection.
warm_database_drivers()


def _warm_staging_http_imports():
    """Warm the requests netrc import before staging starts its probes."""
    from worker_config import resolve_database_environment

    try:
        environment = resolve_database_environment()
    except ValueError:
        return
    if environment == "staging":
        # requests.utils.get_netrc_auth imports this lazily. Import the stdlib
        # module only; preserve normal netrc, proxies and TLS behavior.
        import netrc  # noqa: F401


_warm_staging_http_imports()

def _telegram_queue_event_key(update: dict, message: dict) -> str:
    """Return a stable Telegram event key, scoped safely when update_id is absent."""
    update_id = update.get("update_id")
    if update_id is not None and str(update_id).strip():
        return str(update_id).strip()

    message_id = message.get("message_id")
    chat = message.get("chat") or {}
    chat_id = chat.get("id") if isinstance(chat, dict) else None
    if message_id is None or chat_id is None:
        raise ValueError("Telegram update does not contain a stable update/message ID")
    return f"message:{chat_id}:{message_id}"


def _team_vk_keyboard(user):
    rows = [
        [vk_callback_button("Мой профиль", {"action": "profile"}, color="primary")],
        [vk_callback_button("Помощь", {"action": "help"}, color="secondary")],
    ]
    if user.get("role") in {"admin", "moderator"}:
        rows.append([vk_callback_button("Управление командой", {"action": "users"}, color="positive")])
    return build_vk_keyboard(rows, one_time=False, inline=False)


def _send_team_vk_menu(peer_id, user, *, intro="Внутренний бот команды."):
    role_labels = {"admin": "Администратор", "moderator": "Модератор", "user": "Пользователь"}
    role = role_labels.get(user.get("role"), "Пользователь")
    send_vk_message(
        peer_id,
        f"{intro}\nОтправьте ссылку Avito, Циан или Youla отдельным сообщением.\nВаша роль: {role}",
        keyboard=_team_vk_keyboard(user),
    )


WORKER_SECRET = os.getenv("LOCAL_SERVER_SECRET", "").strip()


def _worker_vk_actions_enabled(team_queue_is_enabled, configured_value):
    if configured_value is None:
        configured_value = "false" if team_queue_is_enabled else "true"
    return str(configured_value).strip().lower() in {"1", "true", "yes", "on"}


WORKER_VK_ACTIONS_ENABLED = _worker_vk_actions_enabled(
    queue_enabled(), os.getenv("WORKER_VK_ACTIONS_ENABLED")
)

TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN")
TG_CHANNEL_ID = os.getenv("TG_CHANNEL_ID")
PINNED_MESSAGE_ID = os.getenv("PINNED_MESSAGE_ID")

def _configure_frankfurt_staging_telegram_webhook():
    """One-shot, explicitly enabled setup for the dedicated Frankfurt staging bot."""
    enabled = os.getenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", "").strip().lower() in {
        "1", "true", "yes", "on",
    }
    if not enabled:
        return False

    diagnostics_only = os.getenv(
        "STAGING_TELEGRAM_WEBHOOK_DIAGNOSTICS_ONLY", ""
    ).strip().lower() in {"1", "true", "yes", "on"}
    if diagnostics_only:
        print("STAGING_TELEGRAM_WEBHOOK_SETUP skipped reason=diagnostics_only", flush=True)
        return False

    # Hard guard: this operation must never run outside the observed acceptance owner.
    if os.getenv("RENDER_SERVICE_ID", "").strip() != "srv-dcc5cr6q1p3s738efk3g":
        print("STAGING_TELEGRAM_WEBHOOK_SETUP skipped reason=wrong_render_service", flush=True)
        return False

    queue_flag = os.getenv("TEAM_BOT_QUEUE_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}
    auth_flag = os.getenv("TEAM_BOT_AUTH_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}
    webhook_secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    if not (queue_flag and auth_flag and TG_BOT_TOKEN and re.fullmatch(r"[A-Za-z0-9_-]{1,256}", webhook_secret)):
        print("STAGING_TELEGRAM_WEBHOOK_SETUP skipped reason=configuration_incomplete", flush=True)
        return False

    target_url = "https://kiraf-add-object-acceptance-fra.onrender.com/telegram"
    api_base = f"https://api.telegram.org/bot{TG_BOT_TOKEN}"

    try:
        identity_response = requests.get(
            f"{api_base}/getMe", timeout=(5, 10), allow_redirects=False,
        )
        identity_body = (
            identity_response.json()
            if 200 <= identity_response.status_code < 300 else {}
        )
        identity = identity_body.get("result") if isinstance(identity_body, dict) else None
        if not (
            isinstance(identity_body, dict)
            and identity_body.get("ok") is True
            and isinstance(identity, dict)
            and identity.get("is_bot") is True
            and identity.get("username") == "KiraF_StagingBot"
        ):
            print("STAGING_TELEGRAM_WEBHOOK_SETUP skipped reason=bot_identity_mismatch", flush=True)
            return False

        set_response = requests.post(
            f"{api_base}/setWebhook",
            data={
                "url": target_url,
                "secret_token": webhook_secret,
                "drop_pending_updates": "false",
            },
            timeout=(5, 10),
            allow_redirects=False,
        )
        set_body = (
            set_response.json()
            if 200 <= set_response.status_code < 300 else {}
        )
        if not (isinstance(set_body, dict) and set_body.get("ok") is True):
            print(
                f"STAGING_TELEGRAM_WEBHOOK_SETUP failed stage=set_webhook http_status={set_response.status_code}",
                flush=True,
            )
            return False

        verify_response = requests.get(
            f"{api_base}/getWebhookInfo", timeout=(5, 10), allow_redirects=False,
        )
        verify_body = (
            verify_response.json()
            if 200 <= verify_response.status_code < 300 else {}
        )
        info = verify_body.get("result") if isinstance(verify_body, dict) else None
        if not (
            isinstance(verify_body, dict)
            and verify_body.get("ok") is True
            and isinstance(info, dict)
            and info.get("url") == target_url
        ):
            print(
                f"STAGING_TELEGRAM_WEBHOOK_SETUP failed stage=verify http_status={verify_response.status_code}",
                flush=True,
            )
            return False

        print(
            "STAGING_TELEGRAM_WEBHOOK_SETUP success "
            "bot=@KiraF_StagingBot host=kiraf-add-object-acceptance-fra.onrender.com path=/telegram",
            flush=True,
        )
        return True
    except Exception as exc:
        print(
            f"STAGING_TELEGRAM_WEBHOOK_SETUP failed error={type(exc).__name__}",
            flush=True,
        )
        return False




def _sanitize_telegram_webhook_error(value) -> str:
    """Redact Bot API URLs/tokens and normalize untrusted Telegram error text."""
    safe = re.sub(r"https?://\S+", "[url]", str(value or ""))
    safe = re.sub(r"\bbot\d+:[A-Za-z0-9_-]+", "[bot-token]", safe, flags=re.IGNORECASE)
    return re.sub(r"[\r\n\t]+", " ", safe).strip()[:240] or "[none]"


_MEDIA_SYNC_EXECUTOR_HANDLE = None
_MEDIA_SYNC_EXECUTOR_LOCK = threading.Lock()


def _start_staging_media_executor():
    """Start an opt-in Telegram media consumer inside the existing acceptance Web Service."""
    global _MEDIA_SYNC_EXECUTOR_HANDLE
    if os.getenv("MEDIA_SYNC_EXECUTOR_ENABLED", "").strip().lower() not in {
        "1", "true", "yes", "on",
    }:
        return None

    # The observed second-bot webhook owner is the only permitted embedded
    # consumer. This does not create a Render service or start the local Worker.
    if os.getenv("RENDER_SERVICE_ID", "").strip() != "srv-dcc5cr6q1p3s738efk3g":
        print("MEDIA_SYNC_EXECUTOR skipped reason=wrong_render_service", flush=True)
        return None
    if not (
        queue_enabled()
        and team_auth_enabled()
        and telegram_webhook_secret_configured()
        and TG_BOT_TOKEN
    ):
        print("MEDIA_SYNC_EXECUTOR skipped reason=configuration_incomplete", flush=True)
        return None

    try:
        from worker_config import resolve_database_environment, validate_staging_database_url
        if resolve_database_environment() != "staging":
            raise ValueError("service is not staging")
        validate_staging_database_url(os.getenv("DATABASE_URL"))

        # Validate Cloud.ru settings locally without making a network request.
        from media_storage import create_cloudru_s3_client, cloudru_bucket_name
        create_cloudru_s3_client()
        cloudru_bucket_name()

        from media_sync_executor import start_background_thread
        with _MEDIA_SYNC_EXECUTOR_LOCK:
            if _MEDIA_SYNC_EXECUTOR_HANDLE is not None and _MEDIA_SYNC_EXECUTOR_HANDLE.is_alive():
                print("MEDIA_SYNC_EXECUTOR already_running", flush=True)
                return _MEDIA_SYNC_EXECUTOR_HANDLE
            _MEDIA_SYNC_EXECUTOR_HANDLE = start_background_thread(
                worker_id_prefix="frankfurt-media-sync",
                limit=10,
                poll_interval=2.0,
            )
        print("MEDIA_SYNC_EXECUTOR started service=acceptance-fra", flush=True)
        return _MEDIA_SYNC_EXECUTOR_HANDLE
    except Exception as exc:
        # Configuration errors must never expose DSNs, credentials or signed URLs.
        print(
            f"MEDIA_SYNC_EXECUTOR skipped error_type={type(exc).__name__}",
            flush=True,
        )
        return None


def _stop_staging_media_executor(timeout: float = 10.0) -> bool:
    """Ask the optional embedded media consumer to stop before process exit."""
    global _MEDIA_SYNC_EXECUTOR_HANDLE
    with _MEDIA_SYNC_EXECUTOR_LOCK:
        handle = _MEDIA_SYNC_EXECUTOR_HANDLE
    if handle is None:
        return True

    try:
        handle.stop()
        stopped = handle.join(timeout=timeout)
    except Exception as exc:
        print(
            f"MEDIA_SYNC_EXECUTOR shutdown_error={type(exc).__name__}",
            flush=True,
        )
        return False

    if stopped:
        with _MEDIA_SYNC_EXECUTOR_LOCK:
            if _MEDIA_SYNC_EXECUTOR_HANDLE is handle:
                _MEDIA_SYNC_EXECUTOR_HANDLE = None
        print("MEDIA_SYNC_EXECUTOR stopped", flush=True)
        return True

    print("MEDIA_SYNC_EXECUTOR shutdown_timeout", flush=True)
    return False


# Gunicorn worker shutdown normally exits the Python process; register a bounded
# stop/join so the executor can release its lease heartbeat before process exit.
atexit.register(_stop_staging_media_executor)


def _start_staging_telegram_webhook_probe():
    # One-shot, read-only diagnostic. Never log the Bot API URL/token or webhook secret.
    queue_flag = os.getenv("TEAM_BOT_QUEUE_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}
    auth_flag = os.getenv("TEAM_BOT_AUTH_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}
    token_present = bool(TG_BOT_TOKEN)
    print(
        f"STAGING_TELEGRAM_WEBHOOK_PROBE startup queue_enabled={queue_flag} "
        f"auth_enabled={auth_flag} token_present={token_present}",
        flush=True,
    )
    if not (queue_flag and auth_flag and token_present):
        return

    def probe():
        try:
            service_id = os.getenv("RENDER_SERVICE_ID", "").strip()
            staging_identity_verified = False
            # The Frankfurt service has a dedicated second bot. Never apply
            # that identity expectation to production or the legacy Oregon service.
            if service_id in {
                "srv-dc7loojm8hqs738499bg",  # vk-to-telegram-test-fra
                "srv-dcc5cr6q1p3s738efk3g",  # kiraf-add-object-acceptance-fra
            }:
                identity_response = requests.get(
                    f"https://api.telegram.org/bot{TG_BOT_TOKEN}/getMe",
                    timeout=(5, 10), allow_redirects=False,
                )
                identity_body = (
                    identity_response.json()
                    if 200 <= identity_response.status_code < 300 else {}
                )
                identity = identity_body.get("result") if isinstance(identity_body, dict) else None
                if not (
                    isinstance(identity_body, dict)
                    and identity_body.get("ok") is True
                    and isinstance(identity, dict)
                    and identity.get("is_bot") is True
                    and identity.get("username") == "KiraF_StagingBot"
                ):
                    print(
                        "STAGING_TELEGRAM_WEBHOOK_PROBE bot_identity=mismatch expected=@KiraF_StagingBot",
                        flush=True,
                    )
                    return
                staging_identity_verified = True
                print("STAGING_TELEGRAM_WEBHOOK_PROBE bot_identity=verified username=@KiraF_StagingBot", flush=True)
            _configure_frankfurt_staging_telegram_webhook()
            response = requests.get(
                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/getWebhookInfo",
                timeout=(5, 10), allow_redirects=False,
            )
            body = (
                response.json()
                if 200 <= response.status_code < 300 else {}
            )
            info = body.get("result") if isinstance(body, dict) else None
            if not (
                isinstance(body, dict)
                and body.get("ok") is True
                and isinstance(info, dict)
            ):
                print(
                    f"STAGING_TELEGRAM_WEBHOOK_PROBE invalid_response http_status={response.status_code}",
                    flush=True,
                )
                return
            webhook_url = str(info.get("url") or "")
            if staging_identity_verified and service_id == "srv-dcc5cr6q1p3s738efk3g":
                expected_owner_url = "https://kiraf-add-object-acceptance-fra.onrender.com/telegram"
                if webhook_url == expected_owner_url:
                    _start_staging_media_executor()
                else:
                    print("MEDIA_SYNC_EXECUTOR skipped reason=webhook_owner_mismatch", flush=True)
            parsed = urlparse(webhook_url)
            safe_path = parsed.path if parsed.path == "/telegram" else ("[other-path]" if parsed.path else "")
            safe_last_error = _sanitize_telegram_webhook_error(
                info.get("last_error_message")
            )
            print(
                "STAGING_TELEGRAM_WEBHOOK_INFO "
                f"configured={bool(webhook_url)} host={parsed.hostname or ''} path={safe_path} "
                f"pending={info.get('pending_update_count', 0)} ip={info.get('ip_address') or ''} "
                f"max_connections={info.get('max_connections') or '[not-reported]'} "
                f"has_custom_certificate={bool(info.get('has_custom_certificate', False))} "
                f"allowed_updates={info.get('allowed_updates') if isinstance(info.get('allowed_updates'), list) else '[not-reported]'} "
                f"last_error_date={info.get('last_error_date') or ''} "
                f"last_error_message={safe_last_error}",
                flush=True,
            )
        except Exception as exc:
            print(
                f"STAGING_TELEGRAM_WEBHOOK_PROBE failed error={type(exc).__name__}",
                flush=True,
            )

    thread = threading.Thread(
        target=probe,
        name="staging-telegram-webhook-probe",
        daemon=False,
    )
    thread.start()


_start_staging_telegram_webhook_probe()

def _start_staging_dependency_probe():
    # One-shot, read-only dependency check. Never logs connection strings or credentials.
    try:
        from worker_config import resolve_database_environment
        if resolve_database_environment() != "staging":
            return
    except Exception:
        return

    def probe():
        started = time.perf_counter()
        try:
            ok = check_database_connection()
            elapsed = (time.perf_counter() - started) * 1000
            print(
                f"STAGING_DEPENDENCY_PROBE postgres={'ok' if ok else 'failed'} "
                f"duration_ms={elapsed:.1f}",
                flush=True,
            )
        except Exception as exc:
            elapsed = (time.perf_counter() - started) * 1000
            print(
                f"STAGING_DEPENDENCY_PROBE postgres=error "
                f"error_type={type(exc).__name__} duration_ms={elapsed:.1f}",
                flush=True,
            )

        started = time.perf_counter()
        try:
            from listing_ui_state import enabled as redis_enabled, _redis_client
            if not redis_enabled():
                print("STAGING_DEPENDENCY_PROBE redis=disabled", flush=True)
                return
            client = _redis_client()
            ok = bool(client and client.ping())
            elapsed = (time.perf_counter() - started) * 1000
            print(
                f"STAGING_DEPENDENCY_PROBE redis={'ok' if ok else 'failed'} "
                f"duration_ms={elapsed:.1f}",
                flush=True,
            )
        except Exception as exc:
            elapsed = (time.perf_counter() - started) * 1000
            print(
                f"STAGING_DEPENDENCY_PROBE redis=error "
                f"error_type={type(exc).__name__} duration_ms={elapsed:.1f}",
                flush=True,
            )

    thread = threading.Thread(target=probe, name="staging-dependency-probe", daemon=True)
    thread.start()


_start_staging_dependency_probe()

VK_CONFIRMATION_TOKEN = os.getenv("VK_CONFIRMATION_TOKEN")
VK_SECRET = os.getenv("VK_SECRET")


# ============================================================
# Контакты
# ============================================================

FOOTER = """
📞 <b>Контакты:</b>

VK: https://vk.com/id89740500

Телефон: 89631004508
"""


# ============================================================
# НОРМАЛИЗАЦИЯ НАЗВАНИЙ УЛИЦ
# ============================================================

def normalize_street_data(obj):
    """
    Рекурсивно проходит структуру Youla
    и нормализует строки адреса.
    """

    if isinstance(obj, dict):
        result = {}

        for key, value in obj.items():

            if isinstance(value, str):

                key_lower = str(key).lower()

                address_keys = (
                    "address",
                    "street",
                    "улица",
                    "адрес",
                    "location",
                    "location_name",
                    "street_name",
                    "formatted_address",
                )

                if any(
                    item in key_lower
                    for item in address_keys
                ):
                    result[key] = normalize_street_name(value)
                else:
                    result[key] = value

            else:
                result[key] = normalize_street_data(value)

        return result

    if isinstance(obj, list):
        return [
            normalize_street_data(item)
            for item in obj
        ]

    return obj


# ============================================================
# Очистка текста VK
# ============================================================

def clean_text(text):

    if not text:
        return ""

    # Удаляем конструкции вида [id123|Имя]
    text = re.sub(
        r"\[id\d+\|.*?\]",
        "",
        text
    )

    # Удаляем @id123
    text = re.sub(
        r"@id\d+",
        "",
        text
    )

    # Удаляем ссылки VK
    text = re.sub(
        r"https?://vk\.com/\S+",
        "",
        text
    )

    # Убираем лишние пробелы
    text = re.sub(
        r"\s+",
        " ",
        text
    ).strip()

    return text


# ============================================================
# Раскрытие редиректной ссылки
# ============================================================

def _is_cian_host(url):
    try:
        parsed = urlparse(str(url or ""))
        host = (parsed.hostname or "").lower().rstrip(".")
        return (
            parsed.scheme.lower() in ("http", "https")
            and not parsed.username
            and not parsed.password
            and (host == "cian.ru" or host.endswith(".cian.ru"))
        )
    except Exception:
        return False


def _is_avito_host(url):
    try:
        parsed = urlparse(str(url or ""))
        host = (parsed.hostname or "").lower().rstrip(".")
        return (
            parsed.scheme.lower() in ("http", "https")
            and not parsed.username
            and not parsed.password
            and (host == "avito.ru" or host.endswith(".avito.ru"))
        )
    except Exception:
        return False


def _is_youla_host(url):
    try:
        parsed = urlparse(str(url or ""))
        host = (parsed.hostname or "").lower().rstrip(".")
        return (
            parsed.scheme.lower() in ("http", "https")
            and not parsed.username
            and not parsed.password
            and (host == "youla.ru" or host.endswith(".youla.ru"))
        )
    except Exception:
        return False


def _is_supported_worker_url(url):
    parsed = urlparse(str(url or "").strip())
    return (
        parsed.scheme.lower() == "https"
        and not parsed.username
        and not parsed.password
        and (_is_cian_host(url) or _is_avito_host(url))
    )


def _normalize_cian_url(url):
    parsed = urlparse(str(url or "").strip())
    if _is_cian_host(url):
        return parsed._replace(scheme="https").geturl()
    return str(url or "").strip()


def _normalize_avito_url(url):
    parsed = urlparse(str(url or "").strip())
    if _is_avito_host(url):
        return parsed._replace(scheme="https").geturl()
    return str(url or "").strip()


def _normalize_youla_url(url):
    parsed = urlparse(str(url or "").strip())
    if _is_youla_host(url):
        return parsed._replace(scheme="https").geturl()
    return str(url or "").strip()


def extract_listing_url(message):
    """Return the first visible URL, or the target of a Telegram text link."""
    if not isinstance(message, dict):
        return None

    for text in (message.get("text"), message.get("caption")):
        if not isinstance(text, str):
            continue
        match = re.search(r"https?://[^\s]+", text, re.IGNORECASE)
        if match:
            return match.group(0).rstrip(".,!?)]}>")

    for entities_key in ("entities", "caption_entities"):
        entities = message.get(entities_key) or []
        for entity in entities:
            if not isinstance(entity, dict) or entity.get("type") != "text_link":
                continue
            url = str(entity.get("url") or "").strip()
            if url.lower().startswith(("http://", "https://")):
                return url.rstrip(".,!?)]}>")

    return None


def _telegram_send_succeeded(response):
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    return (
        response.ok
        and isinstance(payload, dict)
        and payload.get("ok") is True
    )


def _telegram_delivery_state(response):
    """Classify a Telegram API response as True, False, or None (uncertain)."""
    status_code = getattr(response, "status_code", None)
    if isinstance(status_code, int) and 300 <= status_code < 400:
        return None
    try:
        payload = response.json()
    except (ValueError, AttributeError):
        return None

    if not isinstance(payload, dict):
        return None
    telegram_ok = payload.get("ok")
    if telegram_ok is False:
        return False
    if telegram_ok is True and response.ok:
        return True
    # Contradictory HTTP and JSON results do not establish whether delivery
    # happened, so do not risk sending a second copy.
    return None


def _telegram_post_state(endpoint, **kwargs):
    """Send once and classify confirmed rejection vs uncertain transport outcome."""
    kwargs.setdefault("allow_redirects", False)
    try:
        response = requests.post(endpoint, **kwargs)
    except requests.exceptions.ConnectTimeout:
        app.logger.warning("Telegram request was not sent: connection was not established")
        return False, None
    except Exception as error:
        app.logger.error(
            "Telegram delivery outcome is unknown: %s",
            type(error).__name__,
        )
        return None, None

    try:
        return _telegram_delivery_state(response), response
    except Exception as error:
        app.logger.error(
            "Telegram response could not be classified: %s",
            type(error).__name__,
        )
        return None, response


def _send_youla_acceptance_ack(chat_id):
    """Tell the user Youla was accepted before starting its server-side parse."""
    state, response = _telegram_post_state(
        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
        json={
            "chat_id": chat_id,
            "text": "Ссылку Youla принял. Готовлю объявление…",
        },
        timeout=20,
    )
    if state is True:
        app.logger.info("YOULA_ACCEPTANCE_ACK_SENT")
    elif state is False:
        app.logger.warning("YOULA_ACCEPTANCE_ACK_REJECTED")
    else:
        app.logger.warning("YOULA_ACCEPTANCE_ACK_OUTCOME_UNKNOWN")
    return state


def resolve_url(url):
    """Resolve redirect links, but never request an Avito or Cian listing on Render."""
    current = str(url or "").strip()
    if not current:
        return current

    # Direct listing links go straight to the local worker.
    if _is_cian_host(current):
        return _normalize_cian_url(current)
    if _is_avito_host(current):
        return _normalize_avito_url(current)
    if _is_youla_host(current):
        return _normalize_youla_url(current)

    redirect_codes = {301, 302, 303, 307, 308}
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        )
    }

    for hop in range(6):
        try:
            print("========== URL RESOLVE ==========", "HOP:", hop + 1)
            print("URL:", current)
            response = requests.get(
                current,
                allow_redirects=False,
                stream=True,
                timeout=20,
                headers=headers,
            )
            status_code = response.status_code
            location = response.headers.get("Location")
            response.close()

            if status_code in redirect_codes and location:
                next_url = urljoin(current, location)
                print("REDIRECT:", status_code, "->", next_url)
                if _is_cian_host(next_url):
                    resolved = _normalize_cian_url(next_url)
                    print("CIAN TARGET: handing off without requesting listing")
                    return resolved
                if _is_avito_host(next_url):
                    resolved = _normalize_avito_url(next_url)
                    print("AVITO TARGET: handing off without requesting listing")
                    return resolved
                if _is_youla_host(next_url):
                    resolved = _normalize_youla_url(next_url)
                    print("YOULA TARGET: handing off without requesting listing")
                    return resolved
                current = next_url
                continue

            print("RESOLVED URL:", current)
            return current

        except Exception as exc:
            print("URL RESOLVE ERROR:", repr(exc))
            return current

    print("URL RESOLVE: redirect limit reached; using:", current)
    return current


# ============================================================
# Рекурсивно собираем все строки из JSON
# ============================================================

def find_all_strings(obj):

    result = []

    if isinstance(obj, dict):

        for value in obj.values():
            result.extend(
                find_all_strings(value)
            )

    elif isinstance(obj, list):

        for value in obj:
            result.extend(
                find_all_strings(value)
            )

    elif isinstance(obj, str):

        result.append(obj)

    return result


# ============================================================
# Поиск телефона внутри данных Youla
# ============================================================

def _prepare_youla_listing(url):
    """Shared Render-side Youla parser and normalization for Telegram and VK."""
    set_learned_district_rules(get_learned_district_rules())
    youla_data = parse_youla(url)
    youla_data = normalize_street_data(youla_data)
    owner_phone = find_phone_number(youla_data.get("state", {}))
    answer = format_youla_text(youla_data)
    if owner_phone:
        answer += "\n\n📞 Телефон собственника: " + owner_phone
    return youla_data, answer, owner_phone


def _format_youla_for_vk(answer):
    """Convert the parser's HTML-formatted result to readable VK plain text."""
    value = str(answer or "")
    value = re.sub(r"(?i)<br\s*/?>", "\n", value)
    value = re.sub(r"(?i)</(?:p|div|li|h[1-6])\s*>", "\n", value)
    value = re.sub(r"<[^>]+>", "", value)
    value = html.unescape(value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()[:4096]


def _download_youla_photos(photo_urls):
    """Download only original Youla CDN JPGs, with strict size and host limits."""
    downloaded = []
    allowed_host = re.compile(r"^cdn\d+\.youla\.io$", re.IGNORECASE)
    max_bytes = 8 * 1024 * 1024
    for photo_url in list(photo_urls or [])[:10]:
        try:
            parsed = urlparse(str(photo_url or "").strip())
            if (
                parsed.scheme.lower() != "https"
                or not allowed_host.fullmatch(parsed.hostname or "")
                or parsed.username
                or parsed.password
                or parsed.port not in (None, 443)
                or not re.search(r"/files/images/orig/.+\.jpg$", parsed.path, re.IGNORECASE)
            ):
                continue
            response = requests.get(
                photo_url, timeout=(5, 20), stream=True, allow_redirects=False
            )
            try:
                if response.status_code != 200:
                    continue
                content_type = str(response.headers.get("Content-Type", "")).lower()
                if content_type and not content_type.startswith("image/"):
                    continue
                chunks = []
                total = 0
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        chunks = []
                        break
                    chunks.append(chunk)
                if chunks and total <= max_bytes:
                    downloaded.append(b"".join(chunks))
            finally:
                response.close()
        except Exception as exc:
            print("YOULA PHOTO DOWNLOAD FAILED:", repr(exc))
    return downloaded


class _IncomingEventClaimLost(RuntimeError):
    """Stop delivery when this process no longer owns its incoming-event claim."""


def _send_youla_to_vk(peer_id, youla_data, answer, actor, claim_check=None):
    """Deliver a Youla result and its photos directly to the originating VK DM."""
    attachments = []
    if claim_check:
        claim_check()
    photo_bytes = _download_youla_photos(youla_data.get("photos", []))
    if photo_bytes:
        try:
            if claim_check:
                claim_check()
            attachments = upload_vk_message_photos(peer_id, photo_bytes, claim_check=claim_check)
        except _IncomingEventClaimLost:
            raise
        except Exception as exc:
            # Upload/save may have partially succeeded; never proceed as if it
            # were a definite no-op when the resulting delivery is uncertain.
            print("YOULA VK PHOTO UPLOAD FAILED:", repr(exc))
            raise
    message_text = _format_youla_for_vk(answer)
    if youla_data.get("photos") and not attachments:
        message_text += "\n\nФотографии не удалось прикрепить."
    if claim_check:
        claim_check()
    return send_vk_message(
        peer_id,
        message_text,
        attachments=attachments or None,
        keyboard=_team_vk_keyboard(actor),
    )


def find_phone_number(obj):

    strings = find_all_strings(obj)

    phone_pattern = re.compile(
        r"(?<!\d)"
        r"(?:"
        r"\+?7[\s\-\(\)]*\d{3}[\s\-\(\)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}"
        r"|"
        r"8[\s\-\(\)]*\d{3}[\s\-\(\)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}"
        r")"
        r"(?!\d)"
    )

    for value in strings:

        matches = phone_pattern.findall(value)

        if not matches:
            continue

        phone = matches[0]

        digits = re.sub(
            r"\D",
            "",
            phone
        )

        if (
            digits.startswith("8")
            and len(digits) == 11
        ):
            normalized = (
                "+7"
                + digits[1:]
            )

        elif (
            digits.startswith("7")
            and len(digits) == 11
        ):
            normalized = "+" + digits

        else:
            normalized = phone

        print(
            "========== PHONE FOUND =========="
        )

        print(
            "ORIGINAL PHONE:",
            phone
        )

        print(
            "NORMALIZED PHONE:",
            normalized
        )

        print(
            "================================="
        )

        return normalized

    print(
        "========== PHONE NOT FOUND =========="
    )

    return None


# ============================================================
# Отправка поста VK в Telegram
# ============================================================

def send_to_tg(post, claim_check=None):
    raw_text = post.get("text", "")
    text = html.escape(clean_text(raw_text)) + FOOTER
    photos = []

    for attachment in post.get("attachments", []):
        if not isinstance(attachment, dict) or attachment.get("type") != "photo":
            continue
        sizes = (attachment.get("photo") or {}).get("sizes") or []
        valid_sizes = [
            size for size in sizes
            if isinstance(size, dict)
            and isinstance(size.get("url"), str)
            and size["url"].strip()
        ]
        best = max(
            valid_sizes,
            key=lambda size: (
                (size.get("width") if type(size.get("width")) is int else 0)
                * (size.get("height") if type(size.get("height")) is int else 0)
            ),
            default=None,
        )
        if best is not None:
            photos.append(best["url"].strip())

    print("VK PHOTOS:", len(photos))

    def send_text():
        try:
            if claim_check:
                claim_check()
            response = requests.post(
                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                data={
                    "chat_id": TG_CHANNEL_ID,
                    "text": text[:4096],
                    "parse_mode": "HTML",
                    "reply_to_message_id": PINNED_MESSAGE_ID,
                    "allow_sending_without_reply": True,
                },
                timeout=60,
            allow_redirects=False,
            )
            return _telegram_delivery_state(response)
        except _IncomingEventClaimLost:
            raise
        except requests.exceptions.ConnectTimeout:
            print("VK TEXT DELIVERY NOT SENT: connection was not established")
            return False
        except Exception as error:
            print("VK TEXT DELIVERY UNCERTAIN:", type(error).__name__)
            return None

    try:
        media = []
        files = []
        selected_photos = photos[:10]

        for index, photo_url in enumerate(selected_photos, start=1):
            photo_response = None
            for attempt in range(1, 4):
                try:
                    response = requests.get(
                        photo_url,
                        timeout=(5, 10),
                        headers={"User-Agent": "Mozilla/5.0"},
                    )
                    response.raise_for_status()
                    content_type = response.headers.get("Content-Type", "").lower()
                    if not content_type.startswith("image/"):
                        raise ValueError(
                            f"URL returned non-image content: {content_type}"
                        )
                    photo_response = response
                    break
                except Exception as photo_error:
                    print(
                        f"Фото {index}, попытка {attempt}/3: {repr(photo_error)}"
                    )
                    if attempt < 3:
                        time.sleep(attempt)

            if photo_response is None:
                print(f"Фото {index}: пропускаем после 3 попыток")
                continue

            photo_index = len(files)
            file_name = f"photo{photo_index}.jpg"
            file_data = (file_name, photo_response.content, "image/jpeg")
            files.append((f"photo{photo_index}", file_data))
            item = {
                "type": "photo",
                "media": f"attach://photo{photo_index}",
            }
            if not media:
                item["caption"] = text[:1024]
                item["parse_mode"] = "HTML"
            media.append(item)

        if not media:
            delivery = send_text()
        else:
            try:
                if claim_check:
                    claim_check()
                if len(media) == 1:
                    response = requests.post(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendPhoto",
                        data={
                            "chat_id": TG_CHANNEL_ID,
                            "caption": media[0]["caption"],
                            "parse_mode": "HTML",
                            "reply_to_message_id": PINNED_MESSAGE_ID,
                            "allow_sending_without_reply": True,
                        },
                        files={"photo": files[0][1]},
                        timeout=120,
                    allow_redirects=False,
                    )
                else:
                    response = requests.post(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMediaGroup",
                        data={
                            "chat_id": TG_CHANNEL_ID,
                            "media": json.dumps(media),
                            "reply_to_message_id": PINNED_MESSAGE_ID,
                            "allow_sending_without_reply": True,
                        },
                        files=files,
                        timeout=120,
                    allow_redirects=False,
                    )
                delivery = _telegram_delivery_state(response)
            except _IncomingEventClaimLost:
                raise
            except requests.exceptions.ConnectTimeout:
                # No connection was established, so Telegram could not have
                # accepted the media request. A text fallback is safe.
                print("VK MEDIA DELIVERY NOT SENT: connection was not established")
                delivery = False
            except Exception as media_error:
                # Telegram may have accepted the upload before the response
                # was lost. Never send a text copy in this state.
                print("VK MEDIA DELIVERY UNCERTAIN:", type(media_error).__name__)
                return None

            if delivery is False:
                print("VK MEDIA DELIVERY REJECTED; trying one text fallback")
                delivery = send_text()
            elif delivery is None:
                print("VK MEDIA DELIVERY UNCERTAIN; suppressing text fallback")

        if delivery is False:
            print("VK TELEGRAM DELIVERY REJECTED")
        return delivery
    except _IncomingEventClaimLost:
        raise
    except Exception as error:
        print("VK TELEGRAM DELIVERY ERROR:", type(error).__name__)
        return False


# ============================================================
# VK Callback
# ============================================================

@app.route(
    "/",
    methods=["POST"]
)
def vk_callback():

    data = request.get_json(
        silent=True
    )

    print(
        "\n===================="
    )

    print(
        "НОВОЕ СОБЫТИЕ ОТ VK"
    )

    print(
        "===================="
    )

    callback_object = data.get("object") if isinstance(data, dict) else None
    if not isinstance(callback_object, dict):
        callback_object = {}

    callback_diagnostics = {
        "type": str(data.get("type") or "")[:40] if isinstance(data, dict) else "",
        "group_id": str(data.get("group_id") or "")[:40] if isinstance(data, dict) else "",
        "event_id": str(data.get("event_id") or "")[:80] if isinstance(data, dict) else "",
        "object_id": str(callback_object.get("id") or "")[:40],
        "post_type": str(callback_object.get("post_type") or "")[:40],
    }
    print(
        "VK CALLBACK:",
        json.dumps(callback_diagnostics, ensure_ascii=False)
    )

    print(
        "====================\n"
    )

    if not data:
        return "ok"

    # --------------------------------------------------------
    # Подтверждение Callback API
    # --------------------------------------------------------

    if data.get("type") == "confirmation":
        return VK_CONFIRMATION_TOKEN

    # --------------------------------------------------------
    # Проверка секретного ключа
    # --------------------------------------------------------

    if not VK_SECRET or data.get("secret") != VK_SECRET:
        return "invalid"

    # --------------------------------------------------------
    # Private VK messages enter the optional shared team queue.
    # Public wall_post_new remains on its existing path below.
    # --------------------------------------------------------
    if data.get("type") == "message_event" and (queue_enabled() or team_auth_enabled()):
        if not team_auth_enabled():
            app.logger.error("TEAM_QUEUE_BLOCKED: VK callbacks require TEAM_BOT_AUTH_ENABLED")
            return "ok"
        try:
            actor = authorize_vk_update(data)
        except NotAuthorized:
            app.logger.warning("TEAM_AUTH_DENIED: VK callback ignored")
            return "ok"
        except Exception:
            app.logger.exception("VK team callback authorization unavailable")
            return "retry", 503

        obj = data.get("object") or {}
        payload = obj.get("payload") or {}
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                payload = {}
        action = payload.get("action") if isinstance(payload, dict) else None
        peer_id = obj.get("peer_id")
        user_id = obj.get("user_id")
        event_id = obj.get("event_id") or data.get("event_id")
        if (
            not event_id
            or user_id is None
            or not str(user_id).isdigit()
            or int(user_id) <= 0
            or peer_id is None
            or str(peer_id) != str(user_id)
        ):
            app.logger.warning("VK team callback missing stable private event identity")
            return "retry", 503

        event_key = str(event_id).strip()
        try:
            claimed = claim_incoming_event("vk", event_key, user_id)
        except Exception:
            app.logger.exception("VK team callback durable claim unavailable")
            return "retry", 503
        if claimed is None:
            return "retry", 503
        if not claimed:
            return "ok"

        # Prepare all local/read-only content before entering the irreversible
        # sending state. Once either VK API call begins, failures are ambiguous
        # and the event must never be automatically replayed.
        try:
            keyboard = _team_vk_keyboard(actor)
            if action == "users":
                snackbar = "Команда"
                response_text = execute_team_command(actor, "users")
            elif action == "profile":
                snackbar = "Профиль"
                role_labels = {"admin": "Администратор", "moderator": "Модератор", "user": "Пользователь"}
                response_text = (
                    f"Ваш профиль\nID VK: {user_id}\nВнутренний ID: {actor['id']}\n"
                    f"Роль: {role_labels.get(actor['role'], actor['role'])}"
                )
            elif action == "help":
                snackbar = "Помощь"
                response_text = "Чтобы разобрать объявление, отправьте ссылку Avito, Циан или Youla."
            else:
                snackbar = "Действие не поддерживается"
                response_text = "Внутренний бот команды.\nОтправьте ссылку Avito, Циан или Youla отдельным сообщением."
        except Exception:
            try:
                finish_incoming_event("vk", event_key, "error")
            except Exception:
                app.logger.exception("Could not release VK callback after preparation failure")
            app.logger.exception("VK team callback preparation failed")
            return "retry", 503

        try:
            if not ensure_incoming_event_claim("vk", event_key):
                return "retry", 503
            if not begin_incoming_event_sending("vk", event_key):
                return "retry", 503
        except Exception:
            try:
                finish_incoming_event("vk", event_key, "error")
            except Exception:
                app.logger.exception("Could not release VK callback after sending-transition failure")
            app.logger.exception("VK team callback sending transition failed")
            return "retry", 503

        try:
            answer_vk_message_event(event_id, user_id, peer_id, snackbar)
            send_vk_message(peer_id, response_text, keyboard=keyboard)
        except Exception:
            try:
                finish_incoming_event("vk", event_key, "unknown")
            except Exception:
                app.logger.exception("Could not quarantine uncertain VK callback delivery")
            app.logger.exception("VK team callback delivery outcome is unknown")
            return "ok"

        try:
            if not finish_incoming_event("vk", event_key, "done"):
                app.logger.error("VK team callback delivery confirmed but durable completion was not recorded")
        except Exception:
            app.logger.exception("VK team callback completion acknowledgement failed")
        return "ok"

    if data.get("type") == "message_new" and (queue_enabled() or team_auth_enabled()):
        if not team_auth_enabled():
            app.logger.error("TEAM_QUEUE_BLOCKED: VK queue requires TEAM_BOT_AUTH_ENABLED")
            return "ok"
        try:
            try:
                actor = authorize_vk_update(data)
            except NotAuthorized:
                app.logger.warning("TEAM_AUTH_DENIED: VK private message ignored")
                return "ok"
            except Exception as exc:
                # A temporary access-control/database failure must not acknowledge
                # and lose a VK message before its durable job has been enqueued.
                app.logger.error(
                    "VK private message authorization unavailable error_type=%s",
                    type(exc).__name__,
                )
                return "retry", 503
            obj = data.get("object") or {}
            message = obj.get("message") or obj
            text_value = str(message.get("text") or "").strip()
            if is_team_command(text_value):
                send_vk_message(
                    message.get("peer_id"),
                    execute_team_command(actor, text_value),
                    keyboard=_team_vk_keyboard(actor),
                )
                return "ok"
            match = re.search(r"https?://[^\s]+", text_value, re.IGNORECASE)
            if not match:
                if text_value.lower() in {"/start", "start", "меню", "menu", "/help", "помощь"}:
                    _send_team_vk_menu(message.get("peer_id"), actor)
                return "ok"
            original_url = match.group(0).rstrip(".,!?)]}>")
            resolved_url = resolve_url(original_url)
            peer_id = message.get("peer_id")
            if _is_youla_host(resolved_url):
                vk_event_id = data.get("event_id")
                vk_message_id = message.get("id") or message.get("conversation_message_id")
                if not vk_event_id and not vk_message_id:
                    raise ValueError("VK Youla event does not contain a stable event/message ID")
                event_key = (
                    str(vk_event_id) if vk_event_id
                    else f"message:{message.get('from_id')}:{vk_message_id}"
                )
                try:
                    event_claimed = claim_incoming_event(
                        "vk", event_key, message.get("from_id")
                    )
                except Exception as exc:
                    app.logger.error(
                        "VK Youla event claim failed error_type=%s", type(exc).__name__
                    )
                    return "retry", 503
                if event_claimed is None:
                    app.logger.info("VK Youla event is still processing; requesting retry: %s", event_key)
                    return "retry", 503
                if not event_claimed:
                    app.logger.info("Duplicate VK Youla event ignored: %s", event_key)
                    return "ok"
                try:
                    youla_data, youla_answer, _owner_phone = _prepare_youla_listing(resolved_url)
                except Exception as exc:
                    try:
                        finish_incoming_event("vk", event_key, "error")
                    except Exception:
                        app.logger.exception("Could not persist pre-delivery VK Youla parse failure")
                    app.logger.error(
                        "VK Youla parse failed before delivery error_type=%s", type(exc).__name__
                    )
                    return "retry", 503
                try:
                    if not ensure_incoming_event_claim("vk", event_key):
                        app.logger.warning("VK Youla event claim lost before delivery: %s", event_key)
                        return "ok"
                    if not begin_incoming_event_sending("vk", event_key):
                        app.logger.warning("VK Youla event could not enter sending: %s", event_key)
                        return "ok"
                except Exception as exc:
                    try:
                        # No VK delivery has started yet, so even an uncertain
                        # sending-state commit can be safely returned to retryable error.
                        finish_incoming_event("vk", event_key, "error")
                    except Exception:
                        app.logger.exception("Could not persist pre-delivery VK Youla claim failure")
                    app.logger.error(
                        "VK Youla pre-delivery claim check failed error_type=%s",
                        type(exc).__name__,
                    )
                    return "retry", 503
                def require_vk_claim():
                    # This narrows the race; VK does not accept our DB claim token,
                    # so ownership can still change after this check and before HTTP.
                    if not ensure_incoming_event_claim("vk", event_key):
                        raise _IncomingEventClaimLost(event_key)

                try:
                    previous = None
                    try:
                        previous = get_previous_success(resolved_url)
                    except Exception:
                        app.logger.exception("Could not read previous Youla processing history")
                    notice = format_previous_notice(previous)
                    if notice:
                        require_vk_claim()
                        send_vk_message(peer_id, notice)
                    _send_youla_to_vk(
                        peer_id, youla_data, youla_answer, actor,
                        claim_check=require_vk_claim,
                    )
                    if not finish_incoming_event("vk", event_key, "done"):
                        return "ok"
                except _IncomingEventClaimLost:
                    app.logger.warning("VK Youla delivery stopped after claim loss: %s", event_key)
                    return "ok"
                except Exception:
                    try:
                        finish_incoming_event("vk", event_key, "unknown")
                    except Exception:
                        app.logger.exception("Could not persist unknown VK Youla outcome")
                    # The durable event is already in the irreversible sending
                    # phase. A retry could duplicate a partially accepted VK send.
                    return "ok"
                try:
                    record_successful_processing(resolved_url)
                except Exception:
                    app.logger.exception("Could not record successful VK Youla processing")
                app.logger.info("VK Youla parsed and delivered server-side")
                return "ok"
            if not (_is_avito_host(resolved_url) or _is_cian_host(resolved_url)):
                send_vk_message(peer_id, "Поддерживаются ссылки Avito, Циан и Youla.")
                return "ok"
            if not queue_enabled():
                send_vk_message(
                    peer_id,
                    "Серверная обработка Youla доступна. Очередь Avito/Циан сейчас выключена.",
                    keyboard=_team_vk_keyboard(actor),
                )
                return "ok"
            vk_event_id = data.get("event_id")
            vk_message_id = message.get("id") or message.get("conversation_message_id")
            if vk_event_id:
                event_key = str(vk_event_id)
            elif vk_message_id:
                event_key = f"message:{message.get('from_id')}:{vk_message_id}"
            else:
                raise ValueError("VK event does not contain a stable event/message ID")
            try:
                previous = get_previous_success(resolved_url)
            except Exception:
                previous = None
                app.logger.exception("Could not read previous VK listing history")
            notice = format_previous_notice(previous)
            if notice:
                try:
                    send_vk_message(peer_id, notice)
                except Exception:
                    app.logger.exception("Could not send previous listing notice to VK")
            try:
                job_id = enqueue_for_user(
                    user=actor,
                    platform="vk",
                    sender_id=message.get("from_id"),
                    peer_id=message.get("peer_id"),
                    source_url=resolved_url,
                    event_key=event_key,
                    message_id=message.get("id"),
                )
            except Exception as exc:
                # The DB commit may have succeeded even if its response was lost.
                # VK can retry this callback; the unique event index returns the
                # same job ID instead of creating another job.
                app.logger.error(
                    "VK team job enqueue failed error_type=%s", type(exc).__name__
                )
                return "retry", 503
            send_vk_message(message.get("peer_id"), f"Объявление принято в обработку. Номер задачи: {job_id[:8]}")
            app.logger.info("VK team job queued: %s", job_id)
        except NotAuthorized:
            app.logger.warning("TEAM_AUTH_DENIED: VK private message ignored")
        except Exception as exc:
            # Until enqueue commits, acknowledging this callback can lose the
            # listing. Once it has committed, the event-key unique constraint
            # makes a VK retry idempotent and returns the same job.
            app.logger.error(
                "VK team queue failed error_type=%s", type(exc).__name__
            )
            return "retry", 503
        return "ok"

    # --------------------------------------------------------
    # Обработка новых записей
    # --------------------------------------------------------

    if data.get("type") == "wall_post_new":

        post = data.get(
            "object",
            {}
        )

        print(
            "post_type =",
            post.get("post_type")
        )

        # Пропускаем предложенные записи
        if post.get("post_type") != "post":

            print(
                f"⛔ Пропускаем запись. "
                f"post_type={post.get('post_type')}"
            )

            return "ok"

        post_id = post.get("id")
        group_id = data.get("group_id")
        if post_id is None or not str(post_id).strip() or group_id is None or not str(group_id).strip():
            app.logger.error("VK wall post lacks a stable group/post identity; requesting retry")
            return "retry", 503

        event_key = f"wall_post_new:{group_id}:{post_id}"
        try:
            claimed = claim_incoming_event("vk", event_key, group_id)
        except Exception as exc:
            app.logger.error(
                "VK wall post durable claim failed error_type=%s", type(exc).__name__
            )
            return "retry", 503

        if claimed is None:
            app.logger.info("VK wall post is still processing; requesting retry: %s", event_key)
            return "retry", 503
        if not claimed:
            app.logger.info("VK wall post duplicate suppressed by PostgreSQL: %s", event_key)
            return "ok"

        try:
            if not ensure_incoming_event_claim("vk", event_key):
                app.logger.warning("VK wall post claim lost before delivery: %s", event_key)
                return "ok"
            if not begin_incoming_event_sending("vk", event_key):
                app.logger.warning("VK wall post could not enter sending: %s", event_key)
                return "ok"
        except Exception as exc:
            try:
                finish_incoming_event("vk", event_key, "error")
            except Exception:
                app.logger.exception("Could not persist pre-delivery VK wall post failure")
            app.logger.error(
                "VK wall post pre-delivery claim failed error_type=%s", type(exc).__name__
            )
            return "retry", 503

        def require_wall_post_claim():
            if not ensure_incoming_event_claim("vk", event_key):
                raise _IncomingEventClaimLost(event_key)

        print(f"Передаём опубликованную запись {post_id} в Telegram")
        try:
            delivery = send_to_tg(post, claim_check=require_wall_post_claim)
        except _IncomingEventClaimLost:
            app.logger.warning("VK wall post delivery stopped after claim loss: %s", event_key)
            return "ok"
        except Exception as exc:
            try:
                finish_incoming_event("vk", event_key, "unknown")
            except Exception:
                app.logger.exception("Could not persist unknown VK wall post outcome")
            app.logger.error(
                "VK wall post delivery raised error_type=%s; outcome treated as unknown",
                type(exc).__name__,
            )
            return "ok"

        if delivery is True:
            try:
                if not finish_incoming_event("vk", event_key, "done"):
                    app.logger.warning("VK wall post claim was lost after confirmed delivery: %s", event_key)
            except Exception:
                # Telegram already accepted the post. Never ask VK to retry a
                # potentially successful external send; lease recovery marks it unknown.
                app.logger.exception("Could not persist confirmed VK wall post delivery")
            return "ok"

        if delivery is False:
            try:
                finish_incoming_event("vk", event_key, "error")
            except Exception:
                app.logger.exception("Could not persist rejected VK wall post delivery")
            app.logger.error("VK wall post %s was explicitly rejected by Telegram", post_id)
            return "retry", 503

        try:
            finish_incoming_event("vk", event_key, "unknown")
        except Exception:
            app.logger.exception("Could not persist unknown VK wall post delivery")
        app.logger.error(
            "VK wall post %s has an uncertain Telegram delivery result; suppressing automatic resend",
            post_id,
        )
        return "ok"

    return "ok"


# ============================================================
# Telegram Webhook
# ============================================================

def _telegram_update_type(data: dict) -> str:
    """Return the Telegram Update variant without logging message contents."""
    if not isinstance(data, dict):
        return "invalid"
    update_types = (
        "message", "edited_message", "channel_post", "edited_channel_post",
        "business_connection", "business_message", "edited_business_message",
        "deleted_business_messages", "message_reaction", "message_reaction_count",
        "inline_query", "chosen_inline_result", "callback_query",
        "shipping_query", "pre_checkout_query", "purchased_paid_media",
        "poll", "poll_answer", "my_chat_member", "chat_member",
        "chat_join_request", "chat_boost", "removed_chat_boost",
    )
    for update_type in update_types:
        if isinstance(data.get(update_type), dict):
            return update_type
    supplied_type = data.get("type")
    return supplied_type[:40] if isinstance(supplied_type, str) and supplied_type else "unknown"


@app.route(
    "/telegram",
    methods=["POST"]
)
def telegram_webhook():

    data = request.get_json(
        silent=True
    )

    update_type = _telegram_update_type(data)
    message_present = isinstance(data, dict) and isinstance(data.get("message"), dict)
    callback_present = isinstance(data, dict) and isinstance(data.get("callback_query"), dict)
    app.logger.info(
        "TELEGRAM_UPDATE_RECEIVED type=%s message_present=%s callback_present=%s",
        update_type[:40],
        message_present,
        callback_present,
    )

    if not data:
        return jsonify({
            "ok": True
        })

    # A Telegram update's JSON sender ID is not proof of origin. When the
    # secret is configured, enforce it for every webhook request; team auth or
    # queue mode must never start without a valid configured secret.
    webhook_secret_ready = telegram_webhook_secret_configured()
    if webhook_secret_ready:
        supplied_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
        if not verify_telegram_webhook_secret(supplied_secret):
            app.logger.warning("TELEGRAM_WEBHOOK_AUTH_DENIED: secret header missing or invalid")
            return jsonify({"ok": False, "error": "webhook_authentication_failed"}), 401
    elif team_auth_enabled() or queue_enabled():
        app.logger.error("TEAM_AUTH_BLOCKED: valid TELEGRAM_WEBHOOK_SECRET is required")
        return jsonify({"ok": False, "error": "telegram_webhook_secret_not_configured"}), 503

    team_user = None
    if queue_enabled() and not team_auth_enabled():
        app.logger.error("TEAM_QUEUE_BLOCKED: queue requires TEAM_BOT_AUTH_ENABLED")
        return jsonify({"ok": False, "error": "team_queue_requires_authorization"}), 503

    callback_query = data.get("callback_query")
    if (
        callback_query
        and isinstance(callback_query.get("data"), str)
        and callback_query["data"].startswith("listing|")
    ):
        if not team_auth_enabled():
            return jsonify({"ok": True})
        callback_started = time.perf_counter()
        # Telegram's webhook secret authenticates the update origin. The
        # sender ID is then resolved and authorized atomically with the
        # owner-bound draft claim inside PostgreSQL.
        actor = telegram_actor(data)
        if actor is None:
            app.logger.warning("TEAM_AUTH_DENIED: invalid Telegram callback actor")
            return jsonify({"ok": True})
        ack_future = schedule_listing_callback_ack(
            TG_BOT_TOKEN or "", str(callback_query.get("id") or ""),
            listing_callback_feedback(callback_query.get("data") or ""),
        )
        callback_timing = getattr(ack_future, "callback_timing", None)
        try:
            handle_listing_callback(
                callback_query, {"telegram_user_id": actor[0]}, TG_BOT_TOKEN or "",
                callback_acknowledged=True,
                callback_timing=callback_timing,
            )
            app.logger.info(
                "LISTING_CALLBACK_TOTAL duration_ms=%d",
                round((time.perf_counter() - callback_started) * 1000),
            )
        except NotAuthorized:
            app.logger.warning("TEAM_AUTH_DENIED: Telegram listing callback ignored")
        except Exception as exc:
            # Do not log request tracebacks here: they can contain Telegram URLs.
            safe_detail = str(exc)[:360] if isinstance(exc, RuntimeError) else type(exc).__name__
            app.logger.error(
                "Telegram unified listing callback failed: %s",
                safe_detail.replace(TG_BOT_TOKEN or "", "[REDACTED]"),
            )
        return jsonify({"ok": True})

    # When explicitly enabled, authorize every Telegram message and callback
    # before any existing command, workflow handler, URL resolver or parser runs.
    if team_auth_enabled():
        auth_started = time.perf_counter()
        app.logger.info("TELEGRAM_AUTH_START")
        try:
            team_user = authorize_telegram_update(data)
            app.logger.info(
                "TELEGRAM_AUTH_DONE duration_ms=%d",
                round((time.perf_counter() - auth_started) * 1000),
            )
        except NotAuthorized:
            app.logger.warning("TEAM_AUTH_DENIED: Telegram update ignored")
            return jsonify({"ok": True})
        except Exception as exc:
            app.logger.exception(
                "TEAM_AUTH_UNAVAILABLE: Telegram update blocked error_type=%s",
                type(exc).__name__,
            )
            return jsonify({"ok": False, "error": "authorization_unavailable"}), 503

    if callback_query and (is_vkdb_callback(callback_query) or is_vk_callback(callback_query)):
        callback_id = callback_query.get("id")
        callback_actor = callback_query.get("from") or {}
        callback_user_id = callback_actor.get("id")
        if (
            not isinstance(callback_id, str) or not callback_id.strip()
            or callback_user_id is None
            or not str(callback_user_id).isdigit()
            or int(callback_user_id) <= 0
        ):
            app.logger.warning("TELEGRAM_LEGACY_CALLBACK_IDENTITY_MISSING")
            return jsonify({"ok": False, "error": "callback_identity_missing"}), 503

        callback_event_key = f"callback:{callback_id.strip()}"
        try:
            claimed = claim_incoming_event("telegram", callback_event_key, int(callback_user_id))
        except Exception:
            app.logger.exception("TELEGRAM_LEGACY_CALLBACK_CLAIM_UNAVAILABLE")
            return jsonify({"ok": False, "error": "callback_claim_unavailable"}), 503
        if claimed is None:
            return jsonify({"ok": False, "error": "callback_processing"}), 503
        if not claimed:
            return jsonify({"ok": True})

        try:
            if not ensure_incoming_event_claim("telegram", callback_event_key):
                return jsonify({"ok": False, "error": "callback_claim_lost"}), 503
            if not begin_incoming_event_sending("telegram", callback_event_key):
                return jsonify({"ok": False, "error": "callback_send_transition_failed"}), 503
        except Exception:
            try:
                finish_incoming_event("telegram", callback_event_key, "error")
            except Exception:
                app.logger.exception("TELEGRAM_LEGACY_CALLBACK_CLAIM_RELEASE_FAILED")
            app.logger.exception("TELEGRAM_LEGACY_CALLBACK_SEND_TRANSITION_FAILED")
            return jsonify({"ok": False, "error": "callback_send_transition_failed"}), 503

        try:
            if is_vkdb_callback(callback_query):
                handle_vkdb_callback(callback_query, TG_BOT_TOKEN)
            else:
                handle_vk_callback(callback_query, TG_BOT_TOKEN)
        except Exception:
            try:
                finish_incoming_event("telegram", callback_event_key, "unknown")
            except Exception:
                app.logger.exception("TELEGRAM_LEGACY_CALLBACK_QUARANTINE_FAILED")
            app.logger.exception("TELEGRAM_LEGACY_CALLBACK_OUTCOME_UNKNOWN")
            return jsonify({"ok": True})

        try:
            if not finish_incoming_event("telegram", callback_event_key, "done"):
                app.logger.error("TELEGRAM_LEGACY_CALLBACK_COMPLETION_NOT_RECORDED")
        except Exception:
            app.logger.exception("TELEGRAM_LEGACY_CALLBACK_COMPLETION_ACK_FAILED")
        return jsonify({"ok": True})

    if callback_query:
        return jsonify({"ok": True})

    message = data.get(
        "message"
    )

    if message:

        chat_id = message["chat"]["id"]

        text = message.get(
            "text",
            ""
        ).strip()

        if team_auth_enabled() and team_user and not is_team_command(text) and not extract_listing_url(message):
            try:
                if handle_pending_listing_message(message, team_user, TG_BOT_TOKEN or ""):
                    return jsonify({"ok": True})
            except Exception:
                app.logger.exception("Telegram persistent listing edit failed")
                return jsonify({"ok": True})

        if team_auth_enabled() and is_team_command(text):
            command_result = execute_team_command(team_user, text)
            requests.post(
                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                json={"chat_id": chat_id, "text": command_result},
                timeout=30,
            allow_redirects=False,
            )
            return jsonify({"ok": True})


        vkdb_response = handle_vkdb_message(chat_id, text, TG_BOT_TOKEN)
        if vkdb_response is not None:
            return jsonify({"ok": True})

        vk_response = handle_vk_message(chat_id, text, TG_BOT_TOKEN)
        if vk_response is not None:
            return jsonify({"ok": True})

        # ==================================================
        # /start
        # ==================================================

        if text == "/start":

            answer = (
                "Привет! Бот работает ✅"
            )

            r = requests.post(
                f"https://api.telegram.org/"
                f"bot{TG_BOT_TOKEN}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": answer
                },
                timeout=60,
            allow_redirects=False,
            )

        else:

            # ==================================================
            # ИЩЕМ URL В СООБЩЕНИИ
            # ==================================================

            original_url = extract_listing_url(message)
            resolved_url = resolve_url(original_url) if original_url else None

            # ==================================================
            # YOULA
            # ==================================================

            if resolved_url and _is_youla_host(resolved_url):

                print(
                    "========== YOULA =========="
                )

                print(
                    "ORIGINAL URL:",
                    original_url
                )

                print(
                    "YOULA URL:",
                    resolved_url
                )

                print(
                    "============================"
                )

                event_key = None
                event_claimed = False
                youla_stage = "parse"
                if team_auth_enabled():
                    event_key = _telegram_queue_event_key(data, message)
                    sender_id = (message.get("from") or {}).get("id")
                    event_claimed = claim_incoming_event(
                        "telegram", event_key, sender_id
                    )
                    if event_claimed is None:
                        app.logger.info(
                            "Telegram Youla event is still processing; requesting retry: %s",
                            event_key,
                        )
                        return jsonify({"ok": False, "error": "event_processing"}), 503
                    if not event_claimed:
                        app.logger.info("Duplicate Telegram Youla event ignored: %s", event_key)
                        return jsonify({"ok": True})

                delivery_attempted = False
                try:
                    # Validate ownership before the receipt message is sent.
                    if event_claimed and not ensure_incoming_event_claim("telegram", event_key):
                        app.logger.warning(
                            "Telegram Youla event claim lost before acknowledgement: %s", event_key
                        )
                        finish_incoming_event("telegram", event_key, "unknown")
                        return jsonify({"ok": True})

                    # Unlike Avito/Cian, Youla is parsed synchronously on Render.
                    # Confirm receipt before parsing without claiming delivery is complete.
                    _send_youla_acceptance_ack(chat_id)

                    previous = None
                    if team_auth_enabled():
                        try:
                            previous = get_previous_success(resolved_url)
                        except Exception:
                            app.logger.exception("Could not read previous Telegram Youla history")

                    # -------------------------------------------------
                    # Парсим Youla
                    # -------------------------------------------------

                    youla_data, answer, owner_phone = _prepare_youla_listing(
                        resolved_url
                    )

                    print(
                        "YOULA PHOTOS:",
                        len(
                            youla_data.get(
                                "photos",
                                []
                            )
                        )
                    )

                    # Shared parser helper has already normalized the address and found the phone.

                    if owner_phone:

                        print(
                            "📞 ТЕЛЕФОН НАЙДЕН:",
                            owner_phone
                        )

                    else:

                        print(
                            "📞 ТЕЛЕФОН НЕ НАЙДЕН"
                        )

                    # -------------------------------------------------
                    # Формируем текст объявления
                    # -------------------------------------------------

                    # Shared parser helper already prepared the formatted answer and phone.

                    photos = youla_data.get(
                        "photos",
                        []
                    )

                    try:
                        if event_claimed and not ensure_incoming_event_claim("telegram", event_key):
                            app.logger.warning(
                                "Telegram Youla event claim lost before delivery: %s", event_key
                            )
                            finish_incoming_event("telegram", event_key, "unknown")
                            return jsonify({"ok": True})
                        if event_claimed and not begin_incoming_event_sending(
                            "telegram", event_key
                        ):
                            app.logger.warning(
                                "Telegram Youla event could not enter sending: %s", event_key
                            )
                            return jsonify({"ok": True})
                    except Exception:
                        # This is still pre-delivery. The event can safely return
                        # to error and Telegram must retry rather than acknowledge loss.
                        raise
                    if event_claimed:
                        youla_stage = "delivery"

                    def require_telegram_claim():
                        # Telegram's API has no claim-token fencing; this check
                        # reduces, but cannot eliminate, the check-to-request race.
                        if event_claimed and not ensure_incoming_event_claim("telegram", event_key):
                            raise _IncomingEventClaimLost(event_key)

                    notice = format_previous_notice(previous)
                    if notice:
                        try:
                            require_telegram_claim()
                            requests.post(
                                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                                json={"chat_id": chat_id, "text": notice},
                                timeout=30,
                            allow_redirects=False,
                            )
                        except _IncomingEventClaimLost:
                            raise
                        except Exception:
                            # The outcome of a timed-out/failed notice is uncertain.
                            # Stop here; the event will be quarantined as unknown.
                            raise

                    # =================================================
                    # =================================================
                    # ДОСТАВКА В TELEGRAM С ЗАЩИТОЙ ОТ ДУБЛЕЙ
                    # =================================================

                    delivery_attempted = True
                    delivery_state = None
                    response = None

                    if photos:
                        if len(photos) == 1:
                            endpoint = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendPhoto"
                            send_kwargs = {
                                "json": {
                                    "chat_id": chat_id,
                                    "photo": photos[0],
                                    "caption": answer[:1024],
                                    "parse_mode": "HTML",
                                },
                                "timeout": 60,
                            }
                        else:
                            media = []
                            for i, photo_url in enumerate(photos[:10]):
                                item = {"type": "photo", "media": photo_url}
                                if i == 0:
                                    item["caption"] = answer[:1024]
                                    item["parse_mode"] = "HTML"
                                media.append(item)
                            endpoint = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMediaGroup"
                            send_kwargs = {
                                "data": {
                                    "chat_id": chat_id,
                                    "media": json.dumps(media),
                                },
                                "timeout": 60,
                            }

                        require_telegram_claim()
                        delivery_state, response = _telegram_post_state(
                            endpoint, **send_kwargs
                        )
                        if delivery_state is False:
                            app.logger.warning(
                                "YOULA media delivery was definitively rejected; trying one text fallback"
                            )
                            require_telegram_claim()
                            delivery_state, response = _telegram_post_state(
                                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                                json={
                                    "chat_id": chat_id,
                                    "text": answer[:4096],
                                    "parse_mode": "HTML",
                                },
                                timeout=60,
                            )
                    else:
                        require_telegram_claim()
                        delivery_state, response = _telegram_post_state(
                            f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                            json={
                                "chat_id": chat_id,
                                "text": answer[:4096],
                                "parse_mode": "HTML",
                            },
                            timeout=60,
                        )

                    if delivery_state is True:
                        try:
                            require_telegram_claim()
                            if team_auth_enabled() and team_user:
                                send_listing_control_card(
                                    {
                                        "id": None,
                                        "user_id": team_user["id"],
                                        "source_url": resolved_url,
                                        "destination_platform": "telegram",
                                        "destination_peer_id": chat_id,
                                    },
                                    {**youla_data, "source_url": resolved_url},
                                    response,
                                )
                            else:
                                # Compatibility path for deployments not yet
                                # using team auth; the queue-enabled staging
                                # path always uses the persistent unified card.
                                send_prepare_message(TG_BOT_TOKEN, chat_id, youla_data)
                                send_database_prepare_message(TG_BOT_TOKEN, chat_id, youla_data)
                        except _IncomingEventClaimLost:
                            raise
                        except Exception:
                            # The source listing has already been delivered.
                            # The outer handler quarantines this event as
                            # unknown; it must never resend the album blindly.
                            app.logger.exception("YOULA unified control-card delivery failed")
                            raise

                        if event_claimed and not finish_incoming_event("telegram", event_key, "done"):
                            return jsonify({"ok": True})
                        if team_auth_enabled():
                            try:
                                record_successful_processing(resolved_url)
                            except Exception:
                                app.logger.exception("Could not record successful Telegram Youla processing")
                    elif delivery_state is None:
                        if event_claimed:
                            finish_incoming_event("telegram", event_key, "unknown")
                        app.logger.error(
                            "YOULA Telegram delivery outcome is unknown; suppressing every secondary notification"
                        )
                    else:
                        if event_claimed:
                            finish_incoming_event("telegram", event_key, "error")
                        app.logger.error(
                            "YOULA Telegram delivery was rejected; no VK preparation actions were sent"
                        )
                        # Telegram explicitly rejected the send, so the event is
                        # retryable; finish(error) releases the sending claim.
                        return jsonify({"ok": False, "error": "delivery_rejected"}), 503

                except Exception as e:
                    if event_claimed:
                        try:
                            finish_incoming_event(
                                "telegram",
                                event_key,
                                "error" if youla_stage == "parse" else "unknown",
                            )
                        except Exception:
                            app.logger.exception("Could not persist Telegram Youla event outcome")

                    print(
                        "YOULA ERROR:",
                        repr(e)
                    )

                    # A parser failure remains retryable only if no external
                    # reply is sent. In claimed mode, sending an error notice
                    # would require entering `sending` and would consume that
                    # retry opportunity; preserve the explicit pre-send error.
                    if not event_claimed and not delivery_attempted:
                        r = requests.post(
                            f"https://api.telegram.org/"
                            f"bot{TG_BOT_TOKEN}/sendMessage",
                            json={
                                "chat_id": chat_id,
                                "text": (
                                    "Не удалось обработать "
                                    "объявление Youla."
                                )
                            },
                            timeout=60,
                        allow_redirects=False,
                        )

                # Youla manages its own delivery response; do not fall through
                # to the generic Telegram `r.status_code` logger, because no
                # response object exists after a handled delivery exception.
                if event_claimed and youla_stage == "parse":
                    # The parser/claim stage has no listing-delivery side effect.
                    # Returning 503 is essential: HTTP 200 would permanently ack
                    # the webhook even though the event is explicitly retryable.
                    return jsonify({"ok": False, "error": "youla_pre_delivery_failed"}), 503
                return jsonify({"ok": True})

            # ==================================================
            # CIAN: объявление открывает локальный Playwright worker.
            # ==================================================

            elif resolved_url and _is_cian_host(resolved_url):

                print("========== CIAN QUEUE ==========")
                print("ORIGINAL URL:", original_url)
                print("CIAN URL:", resolved_url)

                try:
                    if queue_enabled():
                        try:
                            previous = get_previous_success(resolved_url)
                        except Exception:
                            previous = None
                            app.logger.exception("Could not read previous Telegram Cian history")
                        sender_id = (message.get("from") or {}).get("id")
                        event_key = _telegram_queue_event_key(data, message)
                        try:
                            job_id, created = enqueue_for_user(
                                user=team_user, platform="telegram", sender_id=sender_id,
                                peer_id=chat_id, source_url=resolved_url,
                                event_key=event_key, message_id=message.get("message_id"),
                                return_created=True,
                            )
                        except Exception as exc:
                            # Ask Telegram to retry. If the commit actually landed,
                            # enqueue_job's unique event key returns the existing job.
                            app.logger.error(
                                "Telegram Cian job enqueue failed error_type=%s",
                                type(exc).__name__,
                            )
                            return jsonify({"ok": False, "error": "queue_unavailable"}), 503
                        if not created:
                            return jsonify({"ok": True})
                        notice = format_previous_notice(previous)
                        if notice:
                            try:
                                requests.post(
                                    f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                                    json={"chat_id": chat_id, "text": notice},
                                    timeout=30,
                                allow_redirects=False,
                                )
                            except Exception as exc:
                                app.logger.warning(
                                    "Could not send previous Cian notice error_type=%s",
                                    type(exc).__name__,
                                )
                    else:
                        job_id = enqueue(resolved_url, chat_id)
                    ack_state, ack_response = _telegram_post_state(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": chat_id,
                            "text": "Объявление Циан принято в обработку."
                        },
                        timeout=30,
                    )
                    if ack_state is True:
                        print("CIAN QUEUED:", job_id, "TELEGRAM_ACK: confirmed")
                    elif ack_state is False:
                        app.logger.warning(
                            "CIAN_ACCEPTANCE_ACK_REJECTED http_status=%s",
                            getattr(ack_response, "status_code", None),
                        )
                    else:
                        app.logger.warning(
                            "CIAN_ACCEPTANCE_ACK_OUTCOME_UNKNOWN http_status=%s",
                            getattr(ack_response, "status_code", None),
                        )
                    print("CIAN QUEUED:", job_id)

                except Exception as exc:
                    # Do not acknowledge a callback whose enqueue/URL preparation
                    # failed. A retry is idempotent when the durable insert committed.
                    app.logger.error(
                        "CIAN QUEUE ERROR error_type=%s", type(exc).__name__
                    )
                    return jsonify({"ok": False, "error": "queue_unavailable"}), 503

                return jsonify({"ok": True})

            # AVITO
            # ==================================================

            elif resolved_url and _is_avito_host(resolved_url):

                print(
                    "========== AVITO =========="
                )

                print(
                    "ORIGINAL URL:",
                    original_url
                )

                print(
                    "AVITO URL:",
                    resolved_url
                )

                print(
                    "============================"
                )

                try:
                    if queue_enabled():
                        try:
                            previous = get_previous_success(resolved_url)
                        except Exception:
                            previous = None
                            app.logger.exception("Could not read previous Telegram Avito history")
                        sender_id = (message.get("from") or {}).get("id")
                        event_key = _telegram_queue_event_key(data, message)
                        try:
                            job_id, created = enqueue_for_user(
                                user=team_user, platform="telegram", sender_id=sender_id,
                                peer_id=chat_id, source_url=resolved_url,
                                event_key=event_key, message_id=message.get("message_id"),
                                return_created=True,
                            )
                        except Exception as exc:
                            # Ask Telegram to retry. If the commit actually landed,
                            # enqueue_job's unique event key returns the existing job.
                            app.logger.error(
                                "Telegram Avito job enqueue failed error_type=%s",
                                type(exc).__name__,
                            )
                            return jsonify({"ok": False, "error": "queue_unavailable"}), 503
                        if not created:
                            return jsonify({"ok": True})
                        notice = format_previous_notice(previous)
                        if notice:
                            try:
                                requests.post(
                                    f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                                    json={"chat_id": chat_id, "text": notice},
                                    timeout=30,
                                allow_redirects=False,
                                )
                            except Exception as exc:
                                app.logger.warning(
                                    "Could not send previous Avito notice error_type=%s",
                                    type(exc).__name__,
                                )
                    else:
                        job_id = enqueue(resolved_url, chat_id)
                    ack_state, ack_response = _telegram_post_state(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": chat_id,
                            "text": "Объявление Avito принято в обработку."
                        },
                        timeout=30,
                    )
                    if ack_state is True:
                        print("AVITO QUEUED:", job_id, "TELEGRAM_ACK: confirmed")
                    elif ack_state is False:
                        payload = {}
                        try:
                            payload = ack_response.json() if ack_response is not None else {}
                        except (ValueError, AttributeError):
                            pass
                        description = str(payload.get("description") or "")[:240]
                        description = description.replace(TG_BOT_TOKEN or "", "[REDACTED]")
                        app.logger.warning(
                            "AVITO_ACCEPTANCE_ACK_REJECTED http_status=%s telegram_error_code=%s description=%s",
                            getattr(ack_response, "status_code", None),
                            payload.get("error_code"),
                            description,
                        )
                        print("AVITO QUEUED:", job_id, "TELEGRAM_ACK: rejected")
                    else:
                        app.logger.warning(
                            "AVITO_ACCEPTANCE_ACK_OUTCOME_UNKNOWN http_status=%s",
                            getattr(ack_response, "status_code", None),
                        )
                        print("AVITO QUEUED:", job_id, "TELEGRAM_ACK: unknown")

                except Exception as exc:
                    # Never expose request exception text (it may contain a
                    # token-bearing Bot API URL); ask Telegram to retry safely.
                    app.logger.error(
                        "AVITO QUEUE ERROR error_type=%s", type(exc).__name__
                    )
                    return jsonify({"ok": False, "error": "queue_unavailable"}), 503


            # ==================================================

            else:

                answer = (
                    "Получил сообщение:\n\n"
                    f"{text}"
                )

                r = requests.post(
                    f"https://api.telegram.org/"
                    f"bot{TG_BOT_TOKEN}/sendMessage",
                    json={
                        "chat_id": chat_id,
                        "text": answer
                    },
                    timeout=60,
                allow_redirects=False,
                )

    return jsonify({
        "ok": True
    })


# AVITO WORKER API
# ============================================================
from threading import Lock

WORKER_SECRET = os.getenv("LOCAL_SERVER_SECRET", "").strip()

@app.get("/health")
def health():
    return jsonify({"status": "ok", "server": "render"})

def worker_authorized():
    supplied = request.headers.get("X-Local-Secret", "")
    return bool(WORKER_SECRET and supplied) and hmac.compare_digest(
        WORKER_SECRET.encode("utf-8"), supplied.encode("utf-8")
    )

@app.get("/worker/district-rules")
def worker_district_rules():
    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    return jsonify({"status": "ok", "rules": get_learned_district_rules()})

@app.post("/worker/claim")
def worker_claim():
    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    job = claim()
    return jsonify({"status": "ok", "job": job})

@app.post("/worker/complete/<job_id>")
def worker_complete(job_id):
    import base64
    from io import BytesIO
    from listing_format import filter_characteristics, format_rooms

    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    job = get_job(job_id)
    if not job:
        return jsonify({"status": "error", "message": "Not found"}), 404

    payload = request.get_json(silent=True) or {}
    result = payload.get("result") or {}

    # Prevent duplicate or concurrent Telegram delivery attempts.
    if not begin_send(job_id):
        return jsonify({
            "status": "error",
            "message": "Job is not available for sending",
        }), 409

    delivery_attempted = False

    if result.get("diagnostic_only"):
        diagnostic_text = (
            "⚠️ Не удалось получить данные объявления.\n"
            f"Причина: {result.get('reason') or 'Неизвестная ошибка'}\n"
            f"Доступ: {result.get('access') or 'не определён'}\n"
            f"Ссылка: {result.get('url') or job.get('url') or ''}"
        )
        delivery_attempted = True
        delivery_state, diagnostic_response = _telegram_post_state(
            f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
            json={"chat_id": job["chat_id"], "text": diagnostic_text},
            timeout=30,
        )
        if delivery_state is None:
            complete(job_id, {
                "sent": None,
                "delivery_state": "unknown",
                "diagnostic": True,
            })
            return jsonify({"status": "unknown", "delivery_state": "unknown"}), 200
        if delivery_state is False:
            release_send(job_id)
            return jsonify({"status": "error", "message": "Diagnostic send rejected"}), 502
        complete(job_id, {"sent": True, "diagnostic": True})
        return jsonify({"status": "ok", "diagnostic": True})

    parts = []
    if result.get("title"):
        parts.append("<b>" + html.escape(str(result["title"])) + "</b>")
    if result.get("price"):
        parts.append(f"💰 Цена: {html.escape(str(result['price']))} ₽")

    room_label = format_rooms(result.get("rooms") or result.get("title"))
    if room_label:
        parts.append(f"🏠 {html.escape(room_label)}")

    if result.get("address"):
        parts.append(f"📍 Адрес: {html.escape(str(result['address']))}")
    if result.get("district"):
        parts.append(f"🏘 Район: {html.escape(str(result['district']))}")

    source = str(result.get("source") or "").lower()
    financial_fields = [
        ("area", "Общая площадь"),
        ("floor", "Этаж"),
        ("total_floors", "Этажность дома"),
    ]
    if source == "cian":
        financial_fields.extend([
            ("deposit", "Залог"),
            ("prepayment", "Предоплата"),
            ("utilities", "Оплата ЖКХ"),
            ("phone", "Телефон"),
        ])
    else:
        financial_fields.extend([
            ("deposit", "Залог"),
            ("prepayment", "Предоплата"),
        ])

    for key, label in financial_fields:
        value = str(result.get(key) or "").strip()
        if value:
            parts.append(f"{label}: {html.escape(value)}")

    if result.get("latitude") and result.get("longitude"):
        parts.append(
            f"🌐 Координаты: {html.escape(str(result['latitude']))}, "
            f"{html.escape(str(result['longitude']))}"
        )

    characteristics = filter_characteristics(result.get("characteristics"))
    if characteristics:
        parts.append("Характеристики:")
        for item in characteristics:
            value = item.get("display_value")
            if value in (None, ""):
                value = item.get("value")
            if value not in (None, ""):
                label = html.escape(str(item.get("title") or ""))
                parts.append(f"• {label}: {html.escape(str(value))}")

    if result.get("description"):
        parts.append("\n" + html.escape(str(result["description"])))

    url = result.get("url") or job["url"]
    source_label = "Циан" if source == "cian" else "Авито"
    parts.append(
        f'\n🔗 <a href="{html.escape(str(url), quote=True)}">'
        f'Открыть объявление на {source_label}</a>'
    )
    answer = "\n".join(parts)
    photos = result.get("photos") or []

    try:
        if photos:
            decoded_photos = [
                base64.b64decode(encoded, validate=True)
                for encoded in photos[:10]
            ]
            caption = answer.replace("<b>", "").replace("</b>", "")
            caption = re.sub(r'<a href="([^"]*)">.*?</a>', r'\1', caption, flags=re.DOTALL)
            caption = html.unescape(caption)

            caption_lines = caption.splitlines()
            financial_lines = [
                line for line in caption_lines
                if line.startswith(("Залог:", "Предоплата:"))
            ]
            other_lines = [
                line for line in caption_lines
                if not line.startswith(("Залог:", "Предоплата:"))
            ]
            financial_block = "\n".join(financial_lines)
            other_text = "\n".join(other_lines).rstrip()
            separator = "\n\n" if financial_block and other_text else ""
            available = 1024 - len(financial_block) - len(separator)
            caption = other_text[:max(0, available)].rstrip()
            if financial_block:
                caption = (
                    f"{caption}{separator}{financial_block}"
                    if caption else financial_block
                )

            if len(decoded_photos) == 1:
                endpoint = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendPhoto"
                send_kwargs = {
                    "data": {"chat_id": job["chat_id"], "caption": caption},
                    "files": {
                        "photo": (
                            "listing_photo_0.jpg",
                            BytesIO(decoded_photos[0]),
                            "image/jpeg",
                        )
                    },
                    "timeout": 120,
                }
            else:
                media, files = [], []
                for i, photo_bytes in enumerate(decoded_photos):
                    photo_stream = BytesIO(photo_bytes)
                    photo_stream.name = f"listing_photo_{i}.jpg"
                    files.append((f"photo{i}", (photo_stream.name, photo_stream, "image/jpeg")))
                    item = {"type": "photo", "media": f"attach://photo{i}"}
                    if i == 0:
                        item["caption"] = caption
                    media.append(item)
                endpoint = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMediaGroup"
                send_kwargs = {
                    "data": {
                        "chat_id": job["chat_id"],
                        "media": json.dumps(media),
                    },
                    "files": files,
                    "timeout": 120,
                }

            delivery_attempted = True
            delivery_state, response = _telegram_post_state(endpoint, **send_kwargs)
            if delivery_state is False:
                app.logger.warning(
                    "Worker media delivery was definitively rejected; "
                    "trying one text fallback"
                )
                delivery_state, response = _telegram_post_state(
                    f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                    json={
                        "chat_id": job["chat_id"],
                        "text": answer[:4096],
                        "parse_mode": "HTML",
                    },
                    timeout=60,
                )
        else:
            delivery_attempted = True
            delivery_state, response = _telegram_post_state(
                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                json={
                    "chat_id": job["chat_id"],
                    "text": answer[:4096],
                    "parse_mode": "HTML",
                },
                timeout=60,
            )

        if delivery_state is None:
            app.logger.error(
                "Worker job %s has unknown Telegram delivery outcome; "
                "suppressing automatic retry",
                job_id,
            )
            complete(job_id, {"sent": None, "delivery_state": "unknown"})
            return jsonify({"status": "unknown", "delivery_state": "unknown"}), 200

        if delivery_state is False:
            app.logger.error(
                "Worker job %s Telegram delivery was definitively rejected",
                job_id,
            )
            release_send(job_id)
            return jsonify({"status": "error", "message": "Telegram send rejected"}), 502

        complete(job_id, {"sent": True})
        if WORKER_VK_ACTIONS_ENABLED:
            try:
                prepare_response = send_prepare_message(
                    TG_BOT_TOKEN, job["chat_id"], result
                )
                if not prepare_response.ok:
                    app.logger.error(
                        "VK preparation message failed: HTTP %s; response=%s",
                        prepare_response.status_code,
                        prepare_response.text[:500],
                    )
            except Exception:
                app.logger.exception("VK preparation message failed")

            try:
                database_response = send_database_prepare_message(
                    TG_BOT_TOKEN, job["chat_id"], result
                )
                if not database_response.ok:
                    app.logger.error(
                        "VK database preparation failed: HTTP %s; response=%s",
                        database_response.status_code,
                        database_response.text[:500],
                    )
            except Exception:
                app.logger.exception("VK database preparation failed")
        else:
            app.logger.info(
                "Worker VK actions are disabled by WORKER_VK_ACTIONS_ENABLED"
            )

        return jsonify({"status": "ok"})
    except Exception as exc:
        app.logger.exception("Worker completion failed")
        if delivery_attempted:
            # Once a Telegram request was attempted, its outcome must not be
            # retried automatically unless a confirmed rejection was received.
            complete(job_id, {"sent": None, "delivery_state": "unknown"})
            return jsonify({"status": "unknown", "delivery_state": "unknown"}), 200
        release_send(job_id)
        return jsonify({"status": "error", "message": str(exc)[:500]}), 500

@app.post("/worker/fail/<job_id>")
def worker_fail(job_id):
    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    job = get_job(job_id)
    if not job:
        return jsonify({"status": "error", "message": "Not found"}), 404

    payload = request.get_json(silent=True) or {}
    if not fail(job_id, payload.get("error", "Unknown error")):
        return jsonify({
            "status": "error",
            "message": "Job cannot be failed from its current state",
        }), 409

    return jsonify({"status": "ok"})

@app.get("/worker/status/<job_id>")
def worker_status(job_id):
    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    job = get_job(job_id)
    if not job:
        return jsonify({"status": "error", "message": "Not found"}), 404
    return jsonify({"status": "ok", "job": job})

@app.post("/worker/enqueue")
def worker_enqueue():
    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    url = str(payload.get("url", "")).strip()
    chat_id = payload.get("chat_id")
    if not _is_supported_worker_url(url) or not chat_id:
        return jsonify({"status": "error", "message": "Invalid url or chat_id"}), 400
    job_id = enqueue(url, chat_id)
    return jsonify({"status": "ok", "job_id": job_id}), 202

if __name__ == "__main__":

    port = int(
        os.environ.get(
            "PORT",
            5000
        )
    )

    app.run(
        host="0.0.0.0",
        port=port
    )
