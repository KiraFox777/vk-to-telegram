import base64
import logging
import os
import sys
import threading
import time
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

RENDER_URL = None
WORKER_SECRET = ""
POLL_SECONDS = 2
MAX_PHOTOS = 10
TEAM_QUEUE_MODE = False
WORKER_INSTANCE_ID = None
_WORKER_INITIALIZED = False

# Reuse HTTPS connections independently in each worker thread.
_HTTP_SESSION_LOCAL = threading.local()
HTTP_CONNECT_TIMEOUT_SECONDS = 5
HTTP_DEFAULT_READ_TIMEOUT_SECONDS = 30
HTTP_CATALOG_READ_TIMEOUT_SECONDS = 15
HTTP_CLAIM_READ_TIMEOUT_SECONDS = 20
HTTP_COMPLETE_READ_TIMEOUT_SECONDS = 150
CATALOG_VK_POLL_SECONDS = 10
POLL_SUCCESS_LOG_INTERVAL_SECONDS = 60
_POLL_SUCCESS_LOG_LOCK = threading.Lock()
_LAST_POLL_SUCCESS_LOG = {}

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


def initialize_worker():
    """Load and validate runtime configuration before enabling worker side effects."""
    global RENDER_URL, WORKER_SECRET, POLL_SECONDS
    global TEAM_QUEUE_MODE, WORKER_INSTANCE_ID, _WORKER_INITIALIZED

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


def _worker_http_session():
    """Return a persistent requests.Session scoped to the calling thread."""
    session = getattr(_HTTP_SESSION_LOCAL, "session", None)
    if session is None:
        session = requests.Session()
        _HTTP_SESSION_LOCAL.session = session
    return session


def _request_timeout(path):
    """Keep connection establishment short and allow longer reads only where needed."""
    if path == "/catalog-vk/process-next":
        read_timeout = HTTP_CATALOG_READ_TIMEOUT_SECONDS
    elif path == "/team-worker/claim":
        read_timeout = HTTP_CLAIM_READ_TIMEOUT_SECONDS
    elif path.startswith("/team-worker/complete/"):
        read_timeout = HTTP_COMPLETE_READ_TIMEOUT_SECONDS
    else:
        read_timeout = HTTP_DEFAULT_READ_TIMEOUT_SECONDS
    return (HTTP_CONNECT_TIMEOUT_SECONDS, read_timeout)


def _log_poll_success(poll_name, started_at, **fields):
    """Log successful queue polling at a bounded interval without flooding logs."""
    now = time.monotonic()
    with _POLL_SUCCESS_LOG_LOCK:
        last_logged = _LAST_POLL_SUCCESS_LOG.get(poll_name, 0.0)
        if now - last_logged < POLL_SUCCESS_LOG_INTERVAL_SECONDS:
            return
        _LAST_POLL_SUCCESS_LOG[poll_name] = now

    duration_ms = int((now - started_at) * 1000)
    details = " ".join(f"{key}={value}" for key, value in fields.items())
    transfer_logger.info(
        "%s_OK duration_ms=%s%s",
        poll_name,
        duration_ms,
        f" {details}" if details else "",
    )


def get(path):
    _require_worker_initialized()
    response = _worker_http_session().get(
        f"{RENDER_URL}{path}",
        headers={
            "X-Local-Secret": WORKER_SECRET,
            **({"X-Worker-ID": WORKER_INSTANCE_ID} if TEAM_QUEUE_MODE else {}),
        },
        timeout=(HTTP_CONNECT_TIMEOUT_SECONDS, 20),
    )
    response.raise_for_status()
    try:
        data = response.json()
    except ValueError as exc:
        raise RuntimeError(f"Render вернул не JSON для {path}") from exc
    if not isinstance(data, dict) or data.get("status") != "ok":
        raise RuntimeError("Render не подтвердил получение справочника районов")
    return data


def post(path, payload=None, log_response=False, timeout=None):
    _require_worker_initialized()
    response = _worker_http_session().post(
        f"{RENDER_URL}{path}",
        headers={
            "X-Local-Secret": WORKER_SECRET,
            **({"X-Worker-ID": WORKER_INSTANCE_ID} if TEAM_QUEUE_MODE else {}),
        },
        json=payload or {},
        timeout=timeout if timeout is not None else _request_timeout(path),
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
        request_started = time.monotonic()
        response = post("/catalog-vk/process-next")
        scheduled = bool(response.get("scheduled"))
        _log_poll_success(
            "CATALOG_VK_POLL",
            request_started,
            scheduled=scheduled,
        )
        return scheduled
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


def _catalog_vk_poll_loop(stop_event):
    """Poll the catalog outbox independently so it cannot delay primary job claims."""
    while not stop_event.is_set():
        poll_catalog_vk_delivery()
        stop_event.wait(CATALOG_VK_POLL_SECONDS)


class _LeaseHeartbeat:
    """Keep a PostgreSQL queue lease alive while a listing is being parsed."""

    def __init__(self, job_id):
        self.job_id = str(job_id)
        interval = int(os.getenv("AVITO_WORKER_LEASE_RENEW_SECONDS", "60"))
        self.interval = max(10, min(interval, 300))
        self._stop = threading.Event()
        self._lost = threading.Event()
        self._thread = threading.Thread(
            target=self._run,
            name=f"job-lease-{self.job_id}",
            daemon=True,
        )

    def start(self):
        self._thread.start()

    def _run(self):
        while not self._stop.wait(self.interval):
            try:
                post(f"/team-worker/renew/{self.job_id}")
            except Exception:
                self._lost.set()
                transfer_logger.exception(
                    "JOB_LEASE_RENEW_FAILED id=%s; result delivery will be stopped",
                    self.job_id,
                )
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


def main():
    initialize_worker()
    if not WORKER_SECRET:
        raise SystemExit("Не задан LOCAL_SERVER_SECRET")

    print(f"Local listing worker started. Render: {RENDER_URL}")
    print(f"Polling interval: {POLL_SECONDS}s")
    print(f"Queue mode: {'PostgreSQL team queue' if TEAM_QUEUE_MODE else 'legacy in-memory queue'}")

    if TEAM_QUEUE_MODE:
        catalog_stop = threading.Event()
        catalog_thread = threading.Thread(
            target=_catalog_vk_poll_loop,
            args=(catalog_stop,),
            name="catalog-vk-outbox-poller",
            daemon=True,
        )
        catalog_thread.start()
        transfer_logger.info(
            "CATALOG_VK_POLLER_STARTED interval_seconds=%s",
            CATALOG_VK_POLL_SECONDS,
        )

    while True:
        try:
            claim_path = "/team-worker/claim" if TEAM_QUEUE_MODE else "/worker/claim"
            claim_started = time.monotonic()
            data = post(claim_path)
            job = data.get("job")
            if TEAM_QUEUE_MODE:
                _log_poll_success(
                    "TEAM_WORKER_CLAIM",
                    claim_started,
                    job_available=bool(job),
                )
            if not job:
                time.sleep(POLL_SECONDS)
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
            transfer_logger.exception("RENDER_CONNECTION_ERROR")
            print("Ошибка соединения с Render; повтор через", POLL_SECONDS, "сек.")
            time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
