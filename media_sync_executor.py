"""Server-side Telegram media ingestion and Cloud.ru persistence.

This executor is intentionally independent of the Windows Worker/local spool.
It claims only Telegram-originated ingest_source jobs. No work starts on import.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import os
import re
import signal
import threading
import time
from uuid import uuid4
from typing import Any

import requests
from PIL import Image

from media_contracts import retryable_http_status
from media_repository import (
    claim_next_media_sync_job, complete_media_sync_job, defer_media_sync_job,
    reconcile_telegram_draft_media, renew_media_sync_lease, retry_media_sync_job,
)
from media_storage import (
    cloudru_bucket_name, create_cloudru_s3_client, upload_verified_bytes,
)


logger = logging.getLogger(__name__)

TELEGRAM_MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
LEASE_RENEW_INTERVAL_SECONDS = 60
MEDIA_JOB_LEASE_SECONDS = 300
DRAFT_RECONCILE_INTERVAL_SECONDS = 60
_IMAGE_TYPES = {
    "JPEG": ("image/jpeg", "jpg"),
    "PNG": ("image/png", "png"),
    "WEBP": ("image/webp", "webp"),
}


def validate_image_bytes(data: bytes) -> tuple[str, str]:
    """Reject empty, oversized, malformed, or non-raster media payloads."""
    if not isinstance(data, bytes) or not data:
        raise ValueError("Telegram returned an empty media file")
    if len(data) > TELEGRAM_MAX_FILE_BYTES:
        raise ValueError("Telegram media exceeds the supported 20 MB limit")
    with Image.open(io.BytesIO(data)) as image:
        width, height = image.size
        if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
            raise ValueError("Telegram image dimensions exceed the supported pixel limit")
        image.verify()
        image_format = str(image.format or "").upper()
    if image_format not in _IMAGE_TYPES:
        raise ValueError("Telegram media is not a supported JPEG, PNG, or WebP image")
    return _IMAGE_TYPES[image_format]


def download_telegram_photo(
    file_id: str, *, token: str, session: Any = requests,
    timeout: tuple[int, int] = (5, 30),
) -> tuple[bytes, str, str]:
    """Resolve a Telegram file_id and download it without exposing token URLs."""
    normalized_id = str(file_id or "").strip()
    normalized_token = str(token or "").strip()
    if not normalized_id or len(normalized_id) > 1024 or not normalized_token:
        raise ValueError("Telegram file reference or server token is missing")
    api = f"https://api.telegram.org/bot{normalized_token}"
    response = session.get(
        f"{api}/getFile", params={"file_id": normalized_id}, timeout=timeout,
        allow_redirects=False,
    )
    try:
        if 300 <= getattr(response, "status_code", 0) < 400:
            raise requests.HTTPError("Telegram getFile returned a redirect", response=response)
        response.raise_for_status()
        body = response.json()
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()
    result = body.get("result") if isinstance(body, dict) and body.get("ok") else None
    file_path = result.get("file_path") if isinstance(result, dict) else None
    if (
        not isinstance(file_path, str) or not file_path
        or file_path.startswith("/") or ".." in file_path.split("/")
        or not re.fullmatch(r"[A-Za-z0-9_./-]{1,1024}", file_path)
    ):
        raise ValueError("Telegram did not return a safe file path")

    download = session.get(
        f"https://api.telegram.org/file/bot{normalized_token}/{file_path}",
        stream=True, timeout=timeout, allow_redirects=False,
    )
    chunks = []
    total = 0
    try:
        if 300 <= getattr(download, "status_code", 0) < 400:
            raise requests.HTTPError("Telegram file download returned a redirect", response=download)
        download.raise_for_status()
        declared_size = download.headers.get("Content-Length")
        expected_size = None
        if declared_size is not None:
            try:
                parsed_size = int(str(declared_size).strip())
            except (TypeError, ValueError):
                raise ValueError("Telegram returned an invalid content length") from None
            if parsed_size < 0:
                raise ValueError("Telegram returned an invalid content length")
            if parsed_size > TELEGRAM_MAX_FILE_BYTES:
                raise ValueError("Telegram media exceeds the supported 20 MB limit")
            # Content-Length describes the encoded representation. requests may
            # transparently decompress Content-Encoding responses, so compare it
            # with streamed bytes only for identity/no content encoding.
            content_encoding = str(
                getattr(download, "headers", {}).get("Content-Encoding", "")
            ).strip().lower()
            if content_encoding in {"", "identity"}:
                expected_size = parsed_size
        for chunk in download.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            total += len(chunk)
            if total > TELEGRAM_MAX_FILE_BYTES:
                raise ValueError("Telegram media exceeds the supported 20 MB limit")
            chunks.append(chunk)
        if expected_size is not None and total != expected_size:
            raise ValueError("Telegram media size does not match Content-Length")
    finally:
        close = getattr(download, "close", None)
        if callable(close):
            close()
    data = b"".join(chunks)
    mime_type, extension = validate_image_bytes(data)
    return data, mime_type, extension


def _is_deferred_media_error(exc: Exception) -> bool:
    """Treat rejected credentials/permissions as runtime configuration, not bad media."""
    if isinstance(exc, requests.exceptions.RequestException):
        response = getattr(exc, "response", None)
        return getattr(response, "status_code", None) in {401, 403}
    try:
        from botocore.exceptions import ClientError
    except ImportError:
        return False  # pragma: no cover - boto3 is a worker dependency
    if isinstance(exc, ClientError):
        response = getattr(exc, "response", {}) or {}
        metadata = response.get("ResponseMetadata") or {}
        code = str((response.get("Error") or {}).get("Code") or "")
        return metadata.get("HTTPStatusCode") in {401, 403} or code in {
            "AccessDenied", "InvalidAccessKeyId", "SignatureDoesNotMatch",
            "ExpiredToken", "InvalidToken", "NoSuchBucket", "PermanentRedirect",
        }
    return False


def _is_permanent_media_error(exc: Exception) -> bool:
    """Avoid spending all retry attempts on invalid sources or malformed images."""
    if isinstance(exc, requests.exceptions.RequestException):
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
        return status is not None and not retryable_http_status(status)

    try:
        from botocore.exceptions import BotoCoreError, ClientError
    except ImportError:
        BotoCoreError = ClientError = ()  # pragma: no cover - boto3 is a worker dependency

    if ClientError and isinstance(exc, ClientError):
        response = getattr(exc, "response", {}) or {}
        metadata = response.get("ResponseMetadata") or {}
        status = metadata.get("HTTPStatusCode")
        code = str((response.get("Error") or {}).get("Code") or "")
        if code in {"RequestTimeout", "RequestTimeoutException", "SlowDown", "Throttling", "ServiceUnavailable", "InternalError", "BadDigest"}:
            return False
        return status is not None and not retryable_http_status(int(status))
    if BotoCoreError and isinstance(exc, BotoCoreError):
        return False

    return isinstance(
        exc,
        (ValueError, OSError, Image.DecompressionBombError),
    )


class _LeaseHeartbeat:
    """Renew a claimed job lease while synchronous network I/O is in progress."""

    def __init__(
        self, job_id: str, worker_id: str, *,
        interval: float = LEASE_RENEW_INTERVAL_SECONDS,
        enabled: bool = True,
    ):
        self._job_id = job_id
        self._worker_id = worker_id
        self._interval = max(1.0, float(interval))
        self._stop = threading.Event()
        self.lost = threading.Event()
        self._thread = None
        if enabled:
            self._thread = threading.Thread(
                target=self._run,
                name="media-lease-heartbeat",
                daemon=True,
            )
            self._thread.start()

    def _run(self):
        while not self._stop.wait(self._interval):
            try:
                renewed = renew_media_sync_lease(
                    self._job_id,
                    worker_id=self._worker_id,
                    lease_seconds=MEDIA_JOB_LEASE_SECONDS,
                )
            except Exception as exc:
                # A transient heartbeat DB error is not proof that the lease
                # was lost. Retry on the next interval; completion remains fenced.
                logger.warning(
                    "MEDIA_SYNC_HEARTBEAT_ERROR error_type=%s",
                    type(exc).__name__,
                )
                continue
            if not renewed:
                self.lost.set()
                logger.warning("MEDIA_SYNC_HEARTBEAT_LOST")
                return

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)


def process_one_telegram_media_job(
    *, worker_id: str, session: Any = requests,
    s3_client: Any | None = None, bucket: str | None = None,
    token: str | None = None, connection=None,
) -> dict | None:
    """Download Telegram media, persist to Cloud.ru, verify, then commit READY."""
    # Validate credentials/configuration before claiming anything. A missing
    # bucket must not consume attempts or dead-letter otherwise healthy media.
    configured_token = token or os.getenv("TG_BOT_TOKEN", "").strip()
    if not configured_token:
        raise RuntimeError("Telegram media source configuration is unavailable")
    client = s3_client or create_cloudru_s3_client()
    target_bucket = bucket or cloudru_bucket_name()

    job = claim_next_media_sync_job(
        worker_id=worker_id, lease_seconds=MEDIA_JOB_LEASE_SECONDS,
        source_platforms=("telegram",), operations=("ingest_source",),
        connection=connection,
    )
    if job is None:
        return None

    heartbeat = _LeaseHeartbeat(
        job["id"], worker_id, enabled=connection is None,
    )
    job_started = time.perf_counter()
    try:
        reference = job.get("source_reference") or {}
        if isinstance(reference, str):
            reference = json.loads(reference)
        if not isinstance(reference, dict) or reference.get("kind") != "telegram_file_id":
            raise ValueError("Unsupported Telegram media source reference")
        file_id = reference.get("file_id")
        download_started = time.perf_counter()
        data, mime_type, extension = download_telegram_photo(
            file_id, token=configured_token, session=session,
        )
        logger.info(
            "MEDIA_SYNC_STAGE stage=telegram_download source=telegram duration_ms=%.1f bytes=%s",
            (time.perf_counter() - download_started) * 1000, len(data),
        )
        # Do not begin a new external side effect if the heartbeat has
        # already confirmed that this worker no longer owns the job.
        if heartbeat.lost.is_set():
            raise RuntimeError("Media job lease was lost before Cloud.ru upload")
        version = int(job.get("media_version") or 1)
        # Content-address the object within its asset/version namespace. A stale
        # in-flight PUT can then never overwrite a newer owner's different bytes.
        content_sha256 = hashlib.sha256(data).hexdigest()
        key = (
            f"media/{job['media_asset_id']}/v{version}/"
            f"{content_sha256}/original.{extension}"
        )
        cloud_started = time.perf_counter()
        stored = upload_verified_bytes(
            client, bucket=target_bucket, key=key,
            body=data, content_type=mime_type,
            reuse_existing=int(job.get("attempts") or 1) > 1,
        )
        logger.info(
            "MEDIA_SYNC_STAGE stage=cloud_put_head source=telegram duration_ms=%.1f bytes=%s reused_existing=%s",
            (time.perf_counter() - cloud_started) * 1000, stored["size_bytes"], stored.get("reused_existing", False),
        )
        # Stop the heartbeat before the final fenced commit. This avoids a
        # renewal racing with the transition to succeeded.
        heartbeat.stop()
        if heartbeat.lost.is_set():
            raise RuntimeError("Media job lease was lost during processing")
        commit_started = time.perf_counter()
        completed = complete_media_sync_job(
            job["id"], worker_id=worker_id,
            storage_provider=stored["storage_provider"],
            storage_key=stored["storage_key"],
            size_bytes=stored["size_bytes"],
            checksum_sha256=stored["checksum_sha256"],
            mime_type=mime_type,
            result={"mime_type": mime_type, "verified": True},
            connection=connection,
        )
        if not completed:
            raise RuntimeError("Media job lease was lost before durable completion")
        logger.info(
            "MEDIA_SYNC_STAGE stage=postgres_ready_commit source=telegram duration_ms=%.1f",
            (time.perf_counter() - commit_started) * 1000,
        )
        logger.info(
            "MEDIA_SYNC_JOB outcome=succeeded source=telegram attempt=%s bytes=%s total_ms=%.1f",
            job.get("attempts"), stored["size_bytes"],
            (time.perf_counter() - job_started) * 1000,
        )
        return {
            "status": "succeeded",
            "asset_id": job["media_asset_id"],
            "size_bytes": stored["size_bytes"],
            "checksum_sha256": stored["checksum_sha256"],
        }
    except Exception as exc:
        heartbeat.stop()
        safe_reason = f"{type(exc).__name__}: media sync operation failed"
        if _is_deferred_media_error(exc):
            status = defer_media_sync_job(
                job["id"], safe_reason, worker_id=worker_id,
                delay_seconds=300, connection=connection,
            )
        else:
            permanent = _is_permanent_media_error(exc)
            status = retry_media_sync_job(
                job["id"], safe_reason,
                worker_id=worker_id,
                max_attempts=1 if permanent else 8,
                connection=connection,
            )
        logger.warning(
            "MEDIA_SYNC_JOB outcome=%s source=telegram attempt=%s error_type=%s total_ms=%.1f",
            status or "lease_lost", job.get("attempts"), type(exc).__name__,
            (time.perf_counter() - job_started) * 1000,
        )
        return {
            "status": status or "lease_lost",
            "asset_id": job["media_asset_id"],
            "error_type": type(exc).__name__,
        }


def run_batch(*, worker_id: str, limit: int = 10, reconcile: bool = True) -> list[dict]:
    safe_limit = max(1, min(int(limit), 100))
    # Recover a missed enqueue from listing_drafts when requested. A long-running
    # worker throttles this scan separately from the fast queue poll interval.
    if reconcile:
        reconcile_telegram_draft_media(limit=500)
    results = []
    for _ in range(safe_limit):
        result = process_one_telegram_media_job(worker_id=worker_id)
        if result is None:
            break
        results.append(result)
    return results


def run_forever(
    *, worker_id: str, limit: int = 10, poll_interval: float = 2.0,
    stop_event: threading.Event | None = None,
) -> None:
    """Poll quickly after activity and back off while the durable queue is idle."""
    stop = stop_event or threading.Event()
    base_interval = max(0.5, min(float(poll_interval), 30.0))
    idle_interval = base_interval
    last_reconcile = None
    while not stop.is_set():
        try:
            now = time.monotonic()
            should_reconcile = (
                last_reconcile is None
                or now - last_reconcile >= DRAFT_RECONCILE_INTERVAL_SECONDS
            )
            processed = run_batch(
                worker_id=worker_id, limit=limit, reconcile=should_reconcile,
            )
            if should_reconcile:
                last_reconcile = time.monotonic()
            if processed:
                idle_interval = base_interval
                if len(processed) >= max(1, min(int(limit), 100)):
                    continue
                wait_interval = base_interval
            else:
                wait_interval = idle_interval
                idle_interval = min(idle_interval * 2, 30.0)
        except Exception as exc:
            # Never log exception strings: HTTP errors can contain credential URLs.
            print(f"MEDIA_SYNC_LOOP_ERROR error_type={type(exc).__name__}")
            wait_interval = idle_interval
            idle_interval = min(idle_interval * 2, 30.0)
        stop.wait(wait_interval)


def _worker_instance_id(prefix: str, suffix: str | None = None) -> str:
    """Return a unique process owner ID derived from a bounded logical prefix."""
    normalized = str(prefix or "render-media-sync").strip()[:100] or "render-media-sync"
    instance = suffix or uuid4().hex[:12]
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,24}", instance):
        raise ValueError("worker instance suffix is invalid")
    return f"{normalized}-{instance}"




class MediaSyncExecutorHandle:
    """Controls the optional executor thread embedded in an existing Web Service."""

    def __init__(self, thread: threading.Thread, stop_event: threading.Event):
        self._thread = thread
        self._stop_event = stop_event

    def stop(self) -> None:
        self._stop_event.set()

    def join(self, timeout: float | None = None) -> bool:
        self._thread.join(timeout=timeout)
        return not self._thread.is_alive()

    def is_alive(self) -> bool:
        return self._thread.is_alive()


def start_background_thread(
    *,
    worker_id_prefix: str = "render-media-sync",
    limit: int = 10,
    poll_interval: float = 2.0,
) -> MediaSyncExecutorHandle:
    """Start a daemon poller with a unique per-process lease owner ID."""
    process_worker_id = _worker_instance_id(worker_id_prefix)
    stop_event = threading.Event()
    thread = threading.Thread(
        target=run_forever,
        kwargs={
            "worker_id": process_worker_id,
            "limit": limit,
            "poll_interval": poll_interval,
            "stop_event": stop_event,
        },
        name="telegram-media-sync-executor",
        daemon=True,
    )
    thread.start()
    return MediaSyncExecutorHandle(thread, stop_event)

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Process Telegram media sync jobs")
    parser.add_argument("--worker-id", default=os.getenv("MEDIA_SYNC_WORKER_ID", "render-media-sync"))
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--loop", action="store_true", help="run continuously as a background worker")
    parser.add_argument("--poll-interval", type=float, default=2.0)
    args = parser.parse_args(argv)
    # The environment value is a logical worker prefix. A per-process suffix
    # fences stale instances during overlapping Render restarts/deploys.
    process_worker_id = _worker_instance_id(args.worker_id)
    if args.loop:
        stop = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        run_forever(
            worker_id=process_worker_id, limit=args.limit,
            poll_interval=args.poll_interval, stop_event=stop,
        )
        return 0
    results = run_batch(worker_id=process_worker_id, limit=args.limit)
    print(json.dumps({"processed": len(results), "results": results}, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
