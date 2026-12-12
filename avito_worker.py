import base64
import logging
import os
import sys
import threading
import time
import signal
from uuid import uuid4
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

from avito_parser import parse_avito
from youla_parser import set_learned_district_rules
from avito_parser_playwright import (
    CianPageNotReadyError,
    fetch_cian_page,
    setup_logging as setup_playwright_logging,
)
from cian_parser import crop_cian_photo, parse_cian_html
from worker_config import (
    resolve_render_url,
    resolve_worker_env_file,
    validate_worker_environment,
)
from local_media_spool import (
    inspect_spool_capacity, persist_job_photos,
    set_job_draft_id, update_photo_upload_state,
)
from local_media_uploader import start_uploader_thread

RENDER_URL = None
WORKER_SECRET = ""
POLL_SECONDS = 2
MAX_PHOTOS = 10
TEAM_QUEUE_MODE = False
WORKER_INSTANCE_ID = None
_WORKER_INITIALIZED = False
LOCAL_MEDIA_SPOOL_ENABLED = False
LOCAL_MEDIA_UPLOAD_ENABLED = False
LOCAL_MEDIA_UPLOAD_POLL_SECONDS = 15
LOCAL_MEDIA_SPOOL_DIR = None
LOCAL_MEDIA_SPOOL_MAX_BYTES = 10 * 1024 ** 3
LOCAL_MEDIA_SPOOL_MIN_FREE_BYTES = 2 * 1024 ** 3


def local_media_upload_mode_enabled(*, spool_enabled=None, upload_enabled=None, team_queue_enabled=None):
    """Only enable the local-cloud contract when all required modes are active."""
    return all((
        LOCAL_MEDIA_SPOOL_ENABLED if spool_enabled is None else spool_enabled,
        LOCAL_MEDIA_UPLOAD_ENABLED if upload_enabled is None else upload_enabled,
        TEAM_QUEUE_MODE if team_queue_enabled is None else team_queue_enabled,
    ))

LOG_DIR = Path(__file__).resolve().parent / "logs"
transfer_logger = logging.getLogger("render_transfer")


def setup_worker_logging():
    transfer_logger.setLevel(logging.INFO)
    transfer_logger.propagate = False
    if not transfer_logger.handlers:
        transfer_logger.addHandler(logging.NullHandler())

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    expected_log_path = os.path.normcase(
        os.path.abspath(os.fspath(LOG_DIR / "render_transfer.log"))
    )
    file_handlers_for_path = tuple(
        handler
        for handler in transfer_logger.handlers
        if isinstance(handler, logging.FileHandler)
        and os.path.normcase(os.path.abspath(handler.baseFilename))
        == expected_log_path
    )
    has_worker_file_handler = any(
        getattr(handler, "_avito_worker_file_handler", False)
        for handler in file_handlers_for_path
    )
    has_file_handler_for_path = bool(file_handlers_for_path)
    if not has_worker_file_handler and not has_file_handler_for_path:
        handler = None
        try:
            handler = logging.FileHandler(
                LOG_DIR / "render_transfer.log", encoding="utf-8"
            )
            handler.setFormatter(
                logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
            )
            handler._avito_worker_file_handler = True
            transfer_logger.addHandler(handler)
        except BaseException:
            if handler is not None:
                _discard_pending_file_handler(transfer_logger, handler)
            raise


def _discard_pending_file_handler(logger, handler):
    try:
        logger.removeHandler(handler)
    except BaseException:
        pass
    if handler not in logger.handlers:
        try:
            handler.close()
        except BaseException:
            pass


def _rollback_logger_setup(logger_states):
    protected_handler_ids = {
        id(handler)
        for _, handlers, _, _ in logger_states
        for handler in handlers
    }
    closed_handler_ids = set()

    for logger, handlers, level, propagate in logger_states:
        original_handler_ids = {id(handler) for handler in handlers}
        for handler in tuple(logger.handlers):
            if id(handler) in original_handler_ids:
                continue
            try:
                logger.removeHandler(handler)
            except BaseException:
                pass
            handler_id = id(handler)
            if (
                handler_id not in protected_handler_ids
                and handler_id not in closed_handler_ids
            ):
                closed_handler_ids.add(handler_id)
                try:
                    handler.close()
                except BaseException:
                    pass

        lock_acquired = False
        try:
            logging._acquireLock()
            lock_acquired = True
            logger.handlers[:] = handlers
            logger.setLevel(level)
            logger.propagate = propagate
        except BaseException:
            pass
        finally:
            if lock_acquired:
                try:
                    logging._releaseLock()
                except BaseException:
                    pass


def _read_nonnegative_env_int(name, default):
    raw = os.getenv(name, str(default)).strip()
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a non-negative integer") from None
    if value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def initialize_worker():
    """Load and validate runtime configuration before enabling worker side effects."""
    global RENDER_URL, WORKER_SECRET, POLL_SECONDS
    global TEAM_QUEUE_MODE, WORKER_INSTANCE_ID, _WORKER_INITIALIZED
    global LOCAL_MEDIA_SPOOL_ENABLED, LOCAL_MEDIA_UPLOAD_ENABLED
    global LOCAL_MEDIA_UPLOAD_POLL_SECONDS, LOCAL_MEDIA_SPOOL_DIR
    global LOCAL_MEDIA_SPOOL_MAX_BYTES, LOCAL_MEDIA_SPOOL_MIN_FREE_BYTES

    _WORKER_INITIALIZED = False

    try:
        selected_env_file = resolve_worker_env_file()
        if selected_env_file is None:
            load_dotenv()
        else:
            # An explicitly selected staging file is authoritative; never load .env as fallback.
            load_dotenv(dotenv_path=selected_env_file, override=True)
        validate_worker_environment()
        render_url = resolve_render_url()
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    worker_secret = os.getenv("LOCAL_SERVER_SECRET", "").strip()
    if not worker_secret:
        raise SystemExit("Не задан LOCAL_SERVER_SECRET")
    try:
        poll_seconds = max(
            1, min(3, int(os.getenv("AVITO_WORKER_POLL_SECONDS", "2")))
        )
    except ValueError as exc:
        raise SystemExit(
            "AVITO_WORKER_POLL_SECONDS must be an integer"
        ) from exc
    team_queue_mode = os.getenv(
        "TEAM_BOT_QUEUE_ENABLED", "false"
    ).strip().lower() in {"1", "true", "yes", "on"}
    worker_id = (
        os.getenv("TEAM_BOT_WORKER_ID", "local-listing-worker").strip()
        or "local-listing-worker"
    )
    worker_instance_id = f"{worker_id}-{uuid4().hex[:12]}"
    local_media_spool_enabled = os.getenv("LOCAL_MEDIA_SPOOL_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
    local_media_upload_enabled = os.getenv("LOCAL_MEDIA_UPLOAD_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
    try:
        local_media_poll_seconds = int(os.getenv("LOCAL_MEDIA_UPLOAD_POLL_SECONDS", "15"))
    except (TypeError, ValueError):
        local_media_poll_seconds = 15
    local_media_spool_dir = os.getenv("LOCAL_MEDIA_SPOOL_DIR", "").strip() or None
    try:
        local_media_spool_max_bytes = _read_nonnegative_env_int(
            "LOCAL_MEDIA_SPOOL_MAX_BYTES", 10 * 1024 ** 3
        )
        local_media_spool_min_free_bytes = _read_nonnegative_env_int(
            "LOCAL_MEDIA_SPOOL_MIN_FREE_BYTES", 2 * 1024 ** 3
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="backslashreplace")

    diagnostics_logger = logging.getLogger("avito_diagnostics")
    logger_states = (
        (
            transfer_logger,
            tuple(transfer_logger.handlers),
            transfer_logger.level,
            transfer_logger.propagate,
        ),
        (
            diagnostics_logger,
            tuple(diagnostics_logger.handlers),
            diagnostics_logger.level,
            diagnostics_logger.propagate,
        ),
    )
    try:
        setup_worker_logging()
        setup_playwright_logging()
    except BaseException:
        _rollback_logger_setup(logger_states)
        raise

    RENDER_URL = render_url
    WORKER_SECRET = worker_secret
    POLL_SECONDS = poll_seconds
    TEAM_QUEUE_MODE = team_queue_mode
    WORKER_INSTANCE_ID = worker_instance_id
    LOCAL_MEDIA_SPOOL_ENABLED = local_media_spool_enabled
    LOCAL_MEDIA_UPLOAD_ENABLED = local_media_upload_enabled
    LOCAL_MEDIA_UPLOAD_POLL_SECONDS = max(5, min(120, local_media_poll_seconds))
    LOCAL_MEDIA_SPOOL_DIR = local_media_spool_dir
    LOCAL_MEDIA_SPOOL_MAX_BYTES = local_media_spool_max_bytes
    LOCAL_MEDIA_SPOOL_MIN_FREE_BYTES = local_media_spool_min_free_bytes
    _WORKER_INITIALIZED = True


def _require_worker_initialized():
    if not _WORKER_INITIALIZED or not RENDER_URL or not WORKER_SECRET:
        raise RuntimeError("Avito Worker is not initialized; refusing network request")


def _host(url):
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme.lower() != "https" or parsed.username or parsed.password:
        raise ValueError("Нужна безопасная HTTPS-ссылка без логина и пароля")
    return (parsed.hostname or "").lower().rstrip(".")


def _is_cian_host(host):
    return host == "cian.ru" or host.endswith(".cian.ru")


def _is_avito_host(host):
    return host == "avito.ru" or host.endswith(".avito.ru")


def get(path):
    _require_worker_initialized()
    response = requests.get(
        f"{RENDER_URL}{path}",
        headers={
            "X-Local-Secret": WORKER_SECRET,
            **({"X-Worker-ID": WORKER_INSTANCE_ID} if TEAM_QUEUE_MODE else {}),
        },
        timeout=20,
    )
    response.raise_for_status()
    try:
        data = response.json()
    except ValueError as exc:
        raise RuntimeError(f"Render вернул не JSON для {path}") from exc
    if not isinstance(data, dict) or data.get("status") != "ok":
        raise RuntimeError("Render не подтвердил получение справочника районов")
    return data


def post(path, payload=None, log_response=False, timeout=180):
    _require_worker_initialized()
    response = requests.post(
        f"{RENDER_URL}{path}",
        headers={
            "X-Local-Secret": WORKER_SECRET,
            **({"X-Worker-ID": WORKER_INSTANCE_ID} if TEAM_QUEUE_MODE else {}),
        },
        json=payload or {},
        timeout=timeout,
    )
    response.raise_for_status()
    if log_response:
        print(f"[Avito Worker] Render ответил: {path} HTTP {response.status_code}", flush=True)
    try:
        data = response.json()
    except ValueError as exc:
        raise RuntimeError(f"Render вернул не JSON для {path}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"Render вернул неожиданный JSON для {path}")
    if data.get("status") == "unknown":
        # Telegram may already have accepted the listing; do not fail/retry it.
        return data
    if data.get("status") != "ok":
        raise RuntimeError(data.get("message") or f"Render вернул ошибку для {path}")
    return data



def poll_catalog_vk_delivery():
    """Drain one catalog VK outbox item without starving the parser queue on failure."""
    if not TEAM_QUEUE_MODE:
        return False
    try:
        response = post("/catalog-vk/process-next", timeout=210)
        return bool(response.get("scheduled"))
    except requests.HTTPError as exc:
        response = getattr(exc, "response", None)
        status_code = getattr(response, "status_code", None)
        transfer_logger.warning(
            "CATALOG_VK_QUEUE_POLL_FAILED error_type=%s http_status=%s; continuing normal worker queue",
            type(exc).__name__,
            status_code if status_code is not None else "unknown",
        )
        return False
    except Exception as exc:
        transfer_logger.warning(
            "CATALOG_VK_QUEUE_POLL_FAILED error_type=%s; continuing normal worker queue",
            type(exc).__name__,
        )
        return False


class _LeaseHeartbeat:
    """Keep a PostgreSQL queue lease alive, recovering from brief API outages."""

    def __init__(self, job_id):
        self.job_id = str(job_id)
        interval = int(os.getenv("AVITO_WORKER_LEASE_RENEW_SECONDS", "60"))
        # The API's sending lease is 120 seconds. Renew at most every 60 seconds
        # so a configured long poll interval cannot let a live send expire first.
        self.interval = max(10, min(interval, 60))
        retry_window = int(os.getenv("AVITO_WORKER_LEASE_RETRY_WINDOW_SECONDS", "180"))
        self.retry_window = max(30, min(retry_window, 300))
        retry_delay = int(os.getenv("AVITO_WORKER_LEASE_RETRY_DELAY_SECONDS", "5"))
        self.retry_delay = max(1, min(retry_delay, 30))
        self._stop = threading.Event()
        self._lost = threading.Event()
        self._thread = threading.Thread(
            target=self._run,
            name=f"job-lease-{self.job_id}",
            daemon=True,
        )

    @staticmethod
    def _is_retryable_renew_error(exc):
        if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
            return True
        if isinstance(exc, requests.HTTPError):
            response = getattr(exc, "response", None)
            status_code = getattr(response, "status_code", None)
            return status_code is not None and status_code >= 500
        return False

    def start(self):
        self._thread.start()

    def _renew_with_retries(self):
        deadline = time.monotonic() + self.retry_window
        delay = self.retry_delay
        attempt = 0

        while not self._stop.is_set():
            attempt += 1
            try:
                post(f"/team-worker/renew/{self.job_id}", timeout=20)
                if attempt > 1:
                    transfer_logger.info(
                        "JOB_LEASE_RENEW_RECOVERED id=%s attempts=%s",
                        self.job_id,
                        attempt,
                    )
                return True
            except Exception as exc:
                if not self._is_retryable_renew_error(exc):
                    self._lost.set()
                    transfer_logger.error(
                        "JOB_LEASE_RENEW_PERMANENT_FAILURE id=%s attempt=%s "
                        "error_type=%s; result delivery will be stopped",
                        self.job_id,
                        attempt,
                        type(exc).__name__,
                        exc_info=True,
                    )
                    return False

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._lost.set()
                    transfer_logger.error(
                        "JOB_LEASE_RENEW_RETRY_EXHAUSTED id=%s attempts=%s "
                        "window_sec=%s; result delivery will be stopped",
                        self.job_id,
                        attempt,
                        self.retry_window,
                        exc_info=True,
                    )
                    return False

                wait_seconds = min(delay, remaining)
                transfer_logger.warning(
                    "JOB_LEASE_RENEW_RETRY id=%s attempt=%s wait_sec=%.1f "
                    "error_type=%s",
                    self.job_id,
                    attempt,
                    wait_seconds,
                    type(exc).__name__,
                )
                if self._stop.wait(wait_seconds):
                    return False
                delay = min(delay * 2, 30)

        return False

    def _run(self):
        while not self._stop.wait(self.interval):
            if not self._renew_with_retries():
                return

    def ensure_owned(self):
        if self._lost.is_set():
            raise RuntimeError(
                f"Worker lease for job {self.job_id} was lost; refusing result delivery"
            )

    def stop(self):
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)


def parse_cian_listing(url):
    """Открывает Циан в локальном Chrome, разбирает HTML и переносит фото."""
    try:
        html, page_title, final_url, status_code, content_type = fetch_cian_page(url)
    except CianPageNotReadyError as exc:
        # A manual challenge timeout is a terminal diagnostic outcome, not a
        # transient parser failure. Deliver the warning instead of re-claiming
        # the same URL and opening another challenge tab automatically.
        return {
            "source": "cian",
            "title": "",
            "price": "",
            "description": "",
            "address": "",
            "district": "",
            "latitude": "",
            "longitude": "",
            "url": exc.url or url,
            "photos": [],
            "characteristics": [],
            "rooms": "",
            "area": "",
            "deposit": "",
            "prepayment": "",
            "utilities": "",
            "floor": "",
            "total_floors": "",
            "phone": "",
            "access": exc.access,
            "reason": exc.reason,
            "diagnostic_only": True,
        }

    listing = parse_cian_html(
        html=html,
        url=final_url,
        status_code=status_code,
        content_type=content_type,
    )

    parsed_title = str(listing.get("title") or "").strip()
    browser_title = str(page_title or "").strip()
    title = parsed_title or browser_title
    generic_titles = {"циан", "cian", "недвижимость на циан", "объявления о недвижимости"}
    is_real_title = bool(title and title.strip().lower() not in generic_titles)

    result = {
        "source": "cian",
        "title": title,
        "price": listing.get("price") or "",
        "description": listing.get("description") or "",
        "address": listing.get("address") or "",
        "district": listing.get("district") or "",
        "latitude": "",
        "longitude": "",
        "url": listing.get("final_url") or final_url or url,
        "photos": [],
        "characteristics": [],
        "rooms": listing.get("rooms") or "",
        "area": listing.get("area") or "",
        "deposit": listing.get("deposit") or "",
        "prepayment": listing.get("prepayment") or "",
        "utilities": listing.get("utilities") or "",
        "floor": listing.get("floor") or "",
        "total_floors": listing.get("floors") or "",
        "phone": listing.get("phone") or "",
        "access": listing.get("access") or "http_error",
        "reason": listing.get("reason") or "",
        "diagnostic_only": False,
    }

    if result["access"] != "ok" or not is_real_title:
        result["diagnostic_only"] = True
        if not result["reason"]:
            result["reason"] = "Не удалось определить заголовок объявления"
        return result

    image_urls = listing.get("image_urls") or []
    result["images_count"] = len(image_urls)
    result["photos_downloaded"] = 0

    for index, image_url in enumerate(image_urls[:MAX_PHOTOS]):
        try:
            response = requests.get(
                image_url,
                headers={
                    "User-Agent": "Mozilla/5.0",
                    "Referer": "https://www.cian.ru/",
                },
                timeout=30,
            )
            response.raise_for_status()
            image_type = response.headers.get("Content-Type", "").lower()
            if not image_type.startswith("image/"):
                raise ValueError(f"Ожидалось изображение, получен Content-Type={image_type!r}")
            if not response.content:
                raise ValueError("Получено пустое изображение")

            photo_bytes = crop_cian_photo(response.content)
            result["photos"].append(base64.b64encode(photo_bytes).decode("ascii"))
            result["photos_downloaded"] = len(result["photos"])
        except Exception:
            transfer_logger.exception(
                "CIAN_PHOTO_FAILED index=%s url=%s",
                index + 1,
                image_url,
            )

    return result


def parse_avito_listing(url):
    print("[Avito Worker] ЭТАП: запуск парсера Avito", flush=True)
    listing = parse_avito(url)
    print(
        f"[Avito Worker] ЭТАП: парсер вернул данные; фото в результате={len(listing.get('photos') or [])}",
        flush=True,
    )
    photos = []
    source_photos = (listing.get("photos") or [])[:MAX_PHOTOS]
    for index, photo in enumerate(source_photos, start=1):
        photo.seek(0)
        raw = photo.read()
        if raw:
            photos.append(base64.b64encode(raw).decode("ascii"))
        print(
            f"[Avito Worker] ЭТАП: подготовка фото для Render {index}/{len(source_photos)} "
            f"({'OK' if raw else 'пустой файл'})",
            flush=True,
        )

    print(
        f"[Avito Worker] ЭТАП: данные и фото подготовлены; фото к отправке={len(photos)}",
        flush=True,
    )
    return {
        "source": "avito",
        "title": listing.get("title") or "",
        "price": listing.get("price") or "",
        "description": listing.get("description") or "",
        "address": listing.get("address") or "",
        "district": listing.get("district") or "",
        "latitude": listing.get("latitude") or "",
        "longitude": listing.get("longitude") or "",
        "url": listing.get("url") or url,
        "photos": photos,
        "characteristics": listing.get("characteristics") or [],
        "rooms": listing.get("rooms") or "",
        "area": listing.get("area") or "",
        "deposit": listing.get("deposit") or "",
        "prepayment": listing.get("prepayment") or "",
        "floor": listing.get("floor") or "",
        "total_floors": listing.get("total_floors") or "",
    }


def process_job(job, lease_guard=None):
    job_id = job["id"]
    job_url = job.get("source_url") or job["url"]
    host = _host(job_url)

    print(f"[Avito Worker] ЗАДАЧА ПОЛУЧЕНА: id={job_id} host={host} url={job_url}", flush=True)
    transfer_logger.info("JOB_PROCESSING_START id=%s host=%s url=%s", job_id, host, job_url)

    try:
        district_payload = get("/worker/district-rules")
        learned_rules = district_payload.get("rules") or []
        set_learned_district_rules(learned_rules)
        transfer_logger.info("DISTRICT_RULE_SYNC rules=%d", len(learned_rules))
    except Exception as exc:
        # Static parser dictionaries remain available if the optional learning
        # endpoint is unavailable; parsing and delivery must continue.
        transfer_logger.warning("DISTRICT_RULE_SYNC_FAILED error_type=%s", type(exc).__name__)

    if _is_cian_host(host):
        result = parse_cian_listing(job_url)
    elif _is_avito_host(host):
        result = parse_avito_listing(job_url)
    else:
        raise ValueError(f"Неподдерживаемый сайт объявлений: {host or 'unknown'}")

    print(
        f"[Avito Worker] ПАРСИНГ ЗАВЕРШЁН: id={job_id} source={result.get('source')} "
        f"title={result.get('title')!r} photos={len(result.get('photos') or [])}",
        flush=True,
    )
    transfer_logger.info(
        "JOB_PARSED id=%s source=%s title=%r photos=%s diagnostic_only=%s",
        job_id,
        result.get("source"),
        result.get("title"),
        len(result.get("photos") or []),
        result.get("diagnostic_only", False),
    )

    local_media_manifest = None
    if LOCAL_MEDIA_SPOOL_ENABLED and result.get("photos"):
        # Local originals are optional: capacity pressure must never block the
        # existing Base64/Telegram delivery path.
        try:
            photo_payloads = result.get("photos") or []
            incoming_bytes = sum(
                len(payload) if isinstance(payload, bytes)
                else (len(payload) * 3) // 4 if isinstance(payload, str)
                else 0
                for payload in photo_payloads
            )
            capacity = inspect_spool_capacity(
                root=LOCAL_MEDIA_SPOOL_DIR,
                incoming_bytes=incoming_bytes,
                max_bytes=LOCAL_MEDIA_SPOOL_MAX_BYTES,
                min_free_bytes=LOCAL_MEDIA_SPOOL_MIN_FREE_BYTES,
            )
            transfer_logger.info(
                "LOCAL_MEDIA_SPOOL_CAPACITY total_bytes=%s pending_bytes=%s "
                "manifests=%s oldest_pending_age_sec=%s free_bytes=%s "
                "incoming_bytes=%s max_bytes=%s min_free_bytes=%s",
                capacity["total_bytes"], capacity["pending_bytes"],
                capacity["manifest_count"], capacity["oldest_pending_age_seconds"],
                capacity["free_bytes"], incoming_bytes,
                LOCAL_MEDIA_SPOOL_MAX_BYTES, LOCAL_MEDIA_SPOOL_MIN_FREE_BYTES,
            )
            if not capacity["allowed"]:
                transfer_logger.warning(
                    "LOCAL_MEDIA_SPOOL_SKIPPED reason=%s total_bytes=%s free_bytes=%s; "
                    "existing Base64 delivery continues",
                    capacity["reason"], capacity["total_bytes"], capacity["free_bytes"],
                )
            else:
                manifest = persist_job_photos(
                    worker_job_id=str(job_id),
                    source_platform=str(result.get("source") or ""),
                    photo_payloads=photo_payloads,
                    root=LOCAL_MEDIA_SPOOL_DIR,
                    media_version=1,
                )
                transfer_logger.info(
                    "LOCAL_MEDIA_SPOOL_SAVED id=%s photos=%s",
                    job_id,
                    len(manifest.get("photos") or []),
                )
                if local_media_upload_mode_enabled():
                    local_media_manifest = {
                        "worker_job_id": str(job_id),
                        "source_platform": manifest["source_platform"],
                        "media_version": manifest["media_version"],
                        "photos": [
                            {
                                "photo_index": photo["photo_index"],
                                "sort_order": photo["sort_order"],
                                "mime_type": photo["mime_type"],
                                "size_bytes": photo["size_bytes"],
                                "checksum_sha256": photo["checksum_sha256"],
                            }
                            for photo in manifest["photos"]
                        ],
                    }
                    # Only metadata crosses the Render boundary; local paths and
                    # photo bytes remain in the Worker spool / existing result.
                    result["_local_media_manifest"] = local_media_manifest
        except Exception as exc:
            transfer_logger.warning(
                "LOCAL_MEDIA_SPOOL_FAILED id=%s error_type=%s; continuing delivery",
                job_id,
                type(exc).__name__,
            )


    complete_path = f"/team-worker/complete/{job_id}" if TEAM_QUEUE_MODE else f"/worker/complete/{job_id}"
    print(
        f"[Avito Worker] ОТПРАВКА НА RENDER: POST {complete_path} "
        f"(фото={len(result.get('photos') or [])})",
        flush=True,
    )
    transfer_logger.info(
        "RENDER_COMPLETE_REQUEST_START id=%s photos=%s",
        job_id,
        len(result.get("photos") or []),
    )
    if lease_guard is not None:
        lease_guard.ensure_owned()
    # Keep the heartbeat alive while Render delivers the result. The lease
    # remains renewable in both processing and sending states.
    completion = post(complete_path, {"result": result}, log_response=True)
    if (
        local_media_manifest
        and isinstance(completion, dict)
        and completion.get("local_media_registered")
        and completion.get("draft_id")
    ):
        try:
            set_job_draft_id(
                str(job_id), str(completion["draft_id"]),
                root=LOCAL_MEDIA_SPOOL_DIR,
            )
            for asset in completion.get("local_media_assets") or []:
                if not isinstance(asset, dict) or type(asset.get("photo_index")) is not int:
                    continue
                asset_id = asset.get("asset_id")
                if not isinstance(asset_id, str):
                    continue
                asset_state = (
                    "ready" if asset.get("asset_status") == "ready"
                    else "failed_permanent" if asset.get("asset_status") == "failed_permanent"
                    else "registered"
                )
                update_photo_upload_state(
                    str(job_id), asset["photo_index"], asset_state,
                    root=LOCAL_MEDIA_SPOOL_DIR, asset_id=asset_id,
                )
            transfer_logger.info("LOCAL_MEDIA_DRAFT_LINKED id=%s", job_id)
        except Exception as exc:
            # The server-side job lookup endpoint can recover this link after
            # a crash or a lost completion response.
            transfer_logger.warning(
                "LOCAL_MEDIA_DRAFT_LINK_WRITE_FAILED id=%s error_type=%s",
                job_id, type(exc).__name__,
            )
    if isinstance(completion, dict) and completion.get("status") == "unknown":
        transfer_logger.warning(
            "RENDER_DELIVERY_OUTCOME_UNKNOWN id=%s; automatic resend suppressed",
            job_id,
        )
        print(
            f"[Avito Worker] РЕЗУЛЬТАТ ДОСТАВКИ НЕИЗВЕСТЕН: id={job_id}; "
            "повторная отправка подавлена",
            flush=True,
        )
        return
    transfer_logger.info("RENDER_COMPLETE_CONFIRMED id=%s", job_id)
    print(f"[Avito Worker] RENDER ПОДТВЕРДИЛ ПРИЁМ: id={job_id}", flush=True)


def _next_render_connection_backoff(current_delay, base_delay, max_delay=30):
    """Increase retry delay after API/claim failures without slowing healthy polling."""
    return min(max_delay, max(base_delay, current_delay * 2))


def main():
    initialize_worker()
    if not WORKER_SECRET:
        raise SystemExit("Не задан LOCAL_SERVER_SECRET")

    print(f"Local listing worker started. Render: {RENDER_URL}")
    print(f"Polling interval: {POLL_SECONDS}s")
    print(f"Queue mode: {'PostgreSQL team queue' if TEAM_QUEUE_MODE else 'legacy in-memory queue'}")

    uploader_handle = None
    shutdown_event = threading.Event()
    shutdown_signal = {"number": None}

    def request_shutdown(signum, _frame):
        shutdown_signal["number"] = signum
        shutdown_event.set()

    previous_handlers = {}
    for signum in (getattr(signal, "SIGINT", None), getattr(signal, "SIGTERM", None)):
        if signum is None:
            continue
        try:
            previous_handlers[signum] = signal.getsignal(signum)
            signal.signal(signum, request_shutdown)
        except (ValueError, OSError) as exc:
            transfer_logger.warning(
                "WORKER_SIGNAL_HANDLER_UNAVAILABLE signal=%s error_type=%s",
                signum, type(exc).__name__,
            )

    try:
        if LOCAL_MEDIA_UPLOAD_ENABLED:
            if local_media_upload_mode_enabled():
                uploader_handle = start_uploader_thread(
                    api_base=RENDER_URL,
                    secret=WORKER_SECRET,
                    worker_id=WORKER_INSTANCE_ID,
                    root=LOCAL_MEDIA_SPOOL_DIR,
                    poll_seconds=LOCAL_MEDIA_UPLOAD_POLL_SECONDS,
                    logger=transfer_logger,
                )
                transfer_logger.info(
                    "LOCAL_MEDIA_UPLOADER_STARTED poll_seconds=%s",
                    LOCAL_MEDIA_UPLOAD_POLL_SECONDS,
                )
            else:
                transfer_logger.warning(
                    "LOCAL_MEDIA_UPLOADER_NOT_STARTED requires spool + upload + PostgreSQL team queue; "
                    "local upload manifest will not be sent"
                )

        _run_worker_loop(shutdown_event)
    finally:
        shutdown_event.set()
        try:
            if uploader_handle is not None:
                uploader_handle.stop()
                if uploader_handle.join(timeout=5):
                    transfer_logger.info("LOCAL_MEDIA_UPLOADER_STOPPED")
                else:
                    transfer_logger.warning(
                        "LOCAL_MEDIA_UPLOADER_STOP_TIMEOUT grace_seconds=5; "
                        "restart reconciliation remains available"
                    )
        finally:
            for signum, previous_handler in previous_handlers.items():
                try:
                    signal.signal(signum, previous_handler)
                except (ValueError, OSError) as exc:
                    transfer_logger.warning(
                        "WORKER_SIGNAL_HANDLER_RESTORE_FAILED signal=%s error_type=%s",
                        signum, type(exc).__name__,
                    )
        if shutdown_signal["number"] is not None:
            transfer_logger.info(
                "WORKER_SHUTDOWN_COMPLETE signal=%s",
                shutdown_signal["number"],
            )


def _run_worker_loop(shutdown_event):
    connection_backoff_seconds = POLL_SECONDS

    while not shutdown_event.is_set():
        try:
            # The same already-running local worker also drains the durable
            # catalog VK outbox; failures must not starve the parser queue.
            poll_catalog_vk_delivery()
            if shutdown_event.is_set():
                break

            claim_path = "/team-worker/claim" if TEAM_QUEUE_MODE else "/worker/claim"
            data = post(claim_path)
            # A successful claim/empty poll proves the API recovered. Keep the
            # normal low-latency polling cadence after this point.
            connection_backoff_seconds = POLL_SECONDS
            job = data.get("job")
            if not job:
                shutdown_event.wait(POLL_SECONDS)
                continue

            heartbeat = _LeaseHeartbeat(job["id"]) if TEAM_QUEUE_MODE else None
            if heartbeat is not None:
                heartbeat.start()
            try:
                process_job(job, lease_guard=heartbeat)
            except Exception as exc:
                if heartbeat is not None:
                    heartbeat.stop()
                transfer_logger.exception("JOB_FAILED id=%s url=%s", job.get("id"), job.get("url"))
                try:
                    post(
                        f"/team-worker/fail/{job['id']}" if TEAM_QUEUE_MODE else f"/worker/fail/{job['id']}",
                        {"error": str(exc)},
                    )
                except Exception:
                    transfer_logger.exception("JOB_FAIL_REPORT_FAILED id=%s", job.get("id"))
            finally:
                if heartbeat is not None:
                    heartbeat.stop()

        except Exception:
            retry_delay = connection_backoff_seconds
            next_delay = _next_render_connection_backoff(
                retry_delay, POLL_SECONDS
            )
            transfer_logger.exception(
                "RENDER_CONNECTION_ERROR retry_delay_sec=%s next_delay_sec=%s",
                retry_delay,
                next_delay,
            )
            print("Ошибка соединения с Render; повтор через", retry_delay, "сек.")
            shutdown_event.wait(retry_delay)
            connection_backoff_seconds = next_delay



if __name__ == "__main__":
    main()
