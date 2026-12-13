"""Restart-safe background uploader for the local Avito/Cian media spool.

The uploader uses short-lived presigned PUT URLs. It never receives Cloud.ru
credentials and never logs signed URLs or request headers.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
import portalocker

from local_media_spool import (
    SpoolError,
    atomic_restore_file,
    default_spool_root,
    iter_job_manifests,
    load_job_manifest,
    set_job_draft_id,
    update_photo_upload_state,
)

_MAX_PHOTO_BYTES = 20 * 1024 * 1024
_SPOOL_LOCK_FILENAME = ".media-uploader.lock"
_WORKER_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


class LocalMediaUploadError(RuntimeError):
    def __init__(self, category: str, *, permanent: bool = False):
        super().__init__(category)
        self.category = category
        self.permanent = permanent


def _safe_api_base(value: str) -> str:
    try:
        parsed = urlparse(str(value or "").strip())
    except ValueError:
        raise ValueError("Render API URL is invalid") from None
    if not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Render API URL is invalid")
    local_http = parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}
    if parsed.scheme != "https" and not local_http:
        raise ValueError("Render API must use HTTPS")
    if parsed.query or parsed.fragment:
        raise ValueError("Render API URL must not contain query or fragment")
    return str(value).strip().rstrip("/")


def _safe_presigned_url(value: str, *, expected_suffix: str | None = None) -> str:
    try:
        parsed = urlparse(str(value or "").strip())
        port = parsed.port
    except ValueError:
        raise LocalMediaUploadError("invalid_presigned_url", permanent=True) from None
    if (
        parsed.scheme != "https"
        or parsed.hostname != "s3.cloud.ru"
        or port not in (None, 443)
        or parsed.username or parsed.password
        or not parsed.query
        or parsed.fragment
        or (expected_suffix and not parsed.path.endswith(expected_suffix))
    ):
        raise LocalMediaUploadError("invalid_presigned_url", permanent=True)
    return value


def _request_json(
    session, method: str, url: str, *, headers: dict, timeout,
    json_body=None, permanent_statuses=(400, 409, 413, 422),
):
    try:
        response = getattr(session, method)(
            url,
            headers=headers,
            json=json_body,
            timeout=timeout,
            # The custom X-Local-Secret header is an API credential. Never let
            # requests forward it to a redirect target, including another host.
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        raise LocalMediaUploadError(f"api_network_{type(exc).__name__.lower()}") from None
    try:
        status = int(getattr(response, "status_code", 0) or 0)
        if status < 200 or status >= 300:
            permanent = status in set(permanent_statuses)
            raise LocalMediaUploadError(f"api_http_{status}", permanent=permanent)
        try:
            body = response.json()
        except (ValueError, AttributeError):
            raise LocalMediaUploadError("api_invalid_json") from None
        if not isinstance(body, dict) or body.get("status") != "ok":
            raise LocalMediaUploadError("api_rejected_response")
        return body
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()


def _verify_local_photo(root: Path, photo: dict) -> Path:
    relative = photo.get("relative_path")
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise LocalMediaUploadError("manifest_path_invalid", permanent=True)
    path = root.joinpath(*relative.split("/"))
    if path.is_symlink():
        raise LocalMediaUploadError("photo_symlink", permanent=True)
    try:
        resolved = path.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, ValueError):
        raise LocalMediaUploadError("photo_missing_or_outside_spool", permanent=True) from None
    if not resolved.is_file():
        raise LocalMediaUploadError("photo_not_regular_file", permanent=True)
    expected_size = photo.get("size_bytes")
    expected_digest = photo.get("checksum_sha256")
    if type(expected_size) is not int or not 1 <= expected_size <= _MAX_PHOTO_BYTES:
        raise LocalMediaUploadError("photo_size_invalid", permanent=True)
    digest = hashlib.sha256()
    total = 0
    try:
        with resolved.open("rb") as stream:
            for chunk in iter(lambda: stream.read(64 * 1024), b""):
                total += len(chunk)
                if total > _MAX_PHOTO_BYTES:
                    raise LocalMediaUploadError("photo_too_large", permanent=True)
                digest.update(chunk)
    except OSError:
        raise LocalMediaUploadError("photo_read_failed") from None
    if total != expected_size or digest.hexdigest() != expected_digest:
        raise LocalMediaUploadError("photo_integrity_mismatch", permanent=True)
    return resolved


def _api_headers(secret: str, worker_id: str) -> dict:
    return {"X-Local-Secret": secret, "X-Worker-ID": worker_id}


def _upload_photo(
    manifest: dict,
    photo: dict,
    *,
    root: Path,
    api_base: str,
    secret: str,
    worker_id: str,
    session,
) -> None:
    draft_id = manifest.get("draft_id")
    if not draft_id:
        raise LocalMediaUploadError("draft_not_linked")
    photo_path = _verify_local_photo(root, photo)
    index = photo["photo_index"]
    asset_id = photo.get("asset_id")
    headers = _api_headers(secret, worker_id)
    register_body = {
        "source_platform": manifest["source_platform"],
        "worker_job_id": manifest["worker_job_id"],
        "photo_index": index,
        "media_version": manifest["media_version"],
        "mime_type": photo["mime_type"],
        "size_bytes": photo["size_bytes"],
        "checksum_sha256": photo["checksum_sha256"],
        "sort_order": photo["sort_order"],
        "draft_id": draft_id,
    }
    registered = _request_json(
        session, "post", f"{api_base}/team-worker/media/register",
        headers=headers, timeout=(5, 20), json_body=register_body,
    )
    asset_id = str(registered.get("asset_id") or asset_id or "")
    if not re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        asset_id,
    ):
        raise LocalMediaUploadError("register_missing_asset_id", permanent=True)
    if registered.get("asset_status") == "ready":
        update_photo_upload_state(
            manifest["worker_job_id"], index, "ready", root=root,
            asset_id=asset_id,
        )
        return
    if registered.get("asset_status") == "failed_permanent":
        # A previous process may have committed the terminal server state but
        # crashed before persisting it locally. Mirror that state; do not loop
        # forever trying to presign an asset the API correctly refuses.
        update_photo_upload_state(
            manifest["worker_job_id"], index, "failed_permanent", root=root,
            asset_id=asset_id,
            last_error_category="server_asset_failed_permanent",
        )
        return
    update_photo_upload_state(
        manifest["worker_job_id"], index, "registered", root=root,
        asset_id=asset_id,
    )

    retry_head_check = (
        int(photo.get("retry_attempts", 0)) > 0
        or photo.get("upload_state") in {"uploading", "uploaded", "retry_wait"}
    )
    presigned = _request_json(
        session, "post", f"{api_base}/team-worker/media/{asset_id}/presign",
        headers=headers, timeout=(5, 20),
        json_body={"reuse_existing": retry_head_check},
        permanent_statuses=(400, 413, 422),
    )
    if presigned.get("already_uploaded") is True:
        if presigned.get("asset_status") != "ready":
            raise LocalMediaUploadError("existing_object_not_committed")
        update_photo_upload_state(
            manifest["worker_job_id"], index, "ready", root=root,
            asset_id=asset_id,
        )
        return
    extension = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[photo["mime_type"]]
    put_url = _safe_presigned_url(
        presigned.get("put_url"),
        expected_suffix=f"/media/{asset_id}/v{manifest['media_version']}/original.{extension}",
    )
    if type(presigned.get("expires_in")) is not int or not 1 <= presigned["expires_in"] <= 300:
        raise LocalMediaUploadError("presign_expiry_invalid", permanent=True)
    required_headers = presigned.get("required_headers")
    expected_checksum_header = base64.b64encode(
        bytes.fromhex(photo["checksum_sha256"])
    ).decode("ascii")
    expected_headers = {
        "Content-Type": photo["mime_type"],
        "x-amz-checksum-sha256": expected_checksum_header,
        "x-amz-meta-sha256": photo["checksum_sha256"],
    }
    if required_headers != expected_headers:
        raise LocalMediaUploadError("presign_headers_invalid", permanent=True)

    update_photo_upload_state(
        manifest["worker_job_id"], index, "uploading", root=root,
        asset_id=asset_id,
    )
    try:
        with photo_path.open("rb") as stream:
            response = session.put(
                put_url,
                data=stream,
                headers=required_headers,
                timeout=(10, 120),
                allow_redirects=False,
            )
    except requests.RequestException as exc:
        raise LocalMediaUploadError(f"put_network_{type(exc).__name__.lower()}") from None
    try:
        put_status = int(getattr(response, "status_code", 0) or 0)
        if put_status not in {200, 201, 204}:
            raise LocalMediaUploadError(f"put_http_{put_status}")
    finally:
        # Release the streamed HTTP response on success and failure. A long-
        # running spool uploader must not retain one connection per PUT.
        close = getattr(response, "close", None)
        if callable(close):
            close()

    update_photo_upload_state(
        manifest["worker_job_id"], index, "uploaded", root=root,
        asset_id=asset_id,
    )
    _request_json(
        session, "post", f"{api_base}/team-worker/media/{asset_id}/complete",
        headers=headers, timeout=(5, 30), permanent_statuses=(400, 413, 422),
    )
    update_photo_upload_state(
        manifest["worker_job_id"], index, "ready", root=root,
        asset_id=asset_id,
    )



def _recover_job_link(
    manifest: dict, *, api_base: str, secret: str, worker_id: str, session,
    root: Path, logger: logging.Logger,
) -> dict | None:
    """Recover server-created draft/asset IDs if the Worker died after delivery."""
    headers = _api_headers(secret, worker_id)
    try:
        body = _request_json(
            session, "get",
            f"{api_base}/team-worker/media/job/{manifest['worker_job_id']}",
            headers=headers, timeout=(5, 20),
        )
    except LocalMediaUploadError as exc:
        # A missing server-side registration is normal when upload mode was not
        # enabled for this job. Other failures are retried on the next scan.
        if exc.category == "api_http_404":
            return None
        logger.warning(
            "LOCAL_MEDIA_RECOVERY_LOOKUP_FAILED job=%s category=%s",
            manifest.get("worker_job_id"), exc.category,
        )
        return None
    draft_id = body.get("draft_id")
    server_photos = body.get("photos")
    if not draft_id or not isinstance(server_photos, list):
        return None
    # A worker job may have multiple immutable media versions in the
    # registry after an explicitly versioned re-ingestion. Never mix their
    # photo slots when recovering this manifest.
    server_photos = [
        item for item in server_photos
        if isinstance(item, dict)
        and item.get("media_version") == manifest.get("media_version")
    ]
    by_index = {
        item.get("photo_index"): item for item in server_photos
        if type(item.get("photo_index")) is int
    }
    if len(by_index) != len(manifest.get("photos") or []):
        logger.warning("LOCAL_MEDIA_RECOVERY_INCOMPLETE job=%s", manifest.get("worker_job_id"))
        return None
    for photo in manifest.get("photos") or []:
        remote = by_index.get(photo["photo_index"])
        if not remote or any((
            remote.get("mime_type") != photo.get("mime_type"),
            remote.get("size_bytes") != photo.get("size_bytes"),
            remote.get("checksum_sha256") != photo.get("checksum_sha256"),
            remote.get("sort_order") != photo.get("sort_order"),
            remote.get("media_version") != photo.get("media_version"),
        )):
            logger.warning(
                "LOCAL_MEDIA_RECOVERY_METADATA_CONFLICT job=%s index=%s",
                manifest.get("worker_job_id"), photo.get("photo_index"),
            )
            return None
    try:
        set_job_draft_id(manifest["worker_job_id"], str(draft_id), root=root)
        for photo in manifest.get("photos") or []:
            remote = by_index[photo["photo_index"]]
            remote_asset_id = remote.get("asset_id")
            if not isinstance(remote_asset_id, str) or not re.fullmatch(
                r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                remote_asset_id,
            ):
                logger.warning(
                    "LOCAL_MEDIA_RECOVERY_ASSET_ID_INVALID job=%s index=%s",
                    manifest.get("worker_job_id"), photo.get("photo_index"),
                )
                return None
            state = (
                "ready" if remote.get("asset_status") == "ready"
                else "failed_permanent" if remote.get("asset_status") == "failed_permanent"
                else "registered"
            )
            update_photo_upload_state(
                manifest["worker_job_id"], photo["photo_index"], state,
                root=root, asset_id=remote_asset_id,
            )
        return load_job_manifest(manifest["worker_job_id"], root=root)
    except Exception as exc:
        logger.warning(
            "LOCAL_MEDIA_RECOVERY_PERSIST_FAILED job=%s error_type=%s",
            manifest.get("worker_job_id"), type(exc).__name__,
        )
        return None



def _restore_ready_photo(
    manifest: dict,
    photo: dict,
    *,
    root: Path,
    api_base: str,
    secret: str,
    worker_id: str,
    session,
) -> bool:
    """Restore a missing/corrupt local original from a verified private object."""
    try:
        _verify_local_photo(root, photo)
        return False
    except LocalMediaUploadError as exc:
        if exc.category not in {"photo_missing_or_outside_spool", "photo_integrity_mismatch"}:
            raise
    asset_id = photo.get("asset_id")
    if not isinstance(asset_id, str) or not re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        asset_id,
    ):
        raise LocalMediaUploadError("restore_asset_id_missing", permanent=True)
    headers = _api_headers(secret, worker_id)
    body = _request_json(
        session, "post",
        f"{api_base}/team-worker/media/{asset_id}/restore-url",
        headers=headers, timeout=(5, 20),
    )
    expected_size = photo["size_bytes"]
    expected_digest = photo["checksum_sha256"]
    if body.get("size_bytes") != expected_size or body.get("checksum_sha256") != expected_digest:
        raise LocalMediaUploadError("restore_metadata_mismatch", permanent=True)
    extension = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[photo["mime_type"]]
    get_url = _safe_presigned_url(
        body.get("get_url"),
        expected_suffix=f"/media/{asset_id}/v{manifest['media_version']}/original.{extension}",
    )
    if type(body.get("expires_in")) is not int or not 1 <= body["expires_in"] <= 300:
        raise LocalMediaUploadError("restore_expiry_invalid", permanent=True)
    try:
        response = session.get(
            get_url, stream=True, timeout=(10, 120), allow_redirects=False,
        )
    except requests.RequestException as exc:
        raise LocalMediaUploadError(f"restore_network_{type(exc).__name__.lower()}") from None
    try:
        status = int(getattr(response, "status_code", 0) or 0)
        if status != 200:
            raise LocalMediaUploadError(f"restore_http_{status}")
        content_length = (getattr(response, "headers", {}) or {}).get("Content-Length")
        if content_length is not None:
            try:
                if int(content_length) != expected_size:
                    raise LocalMediaUploadError("restore_content_length_mismatch")
            except ValueError:
                raise LocalMediaUploadError("restore_content_length_invalid") from None

        def chunks():
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if chunk:
                    yield chunk

        try:
            atomic_restore_file(
                relative_path=photo["relative_path"],
                chunks=chunks(),
                expected_size=expected_size,
                expected_sha256=expected_digest,
                root=root,
            )
        except (SpoolError, OSError):
            raise LocalMediaUploadError("restore_integrity_failed") from None
        return True
    except requests.RequestException as exc:
        raise LocalMediaUploadError(f"restore_stream_{type(exc).__name__.lower()}") from None
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()



def _sync_spool_once_locked(
    *,
    api_base: str,
    secret: str,
    worker_id: str,
    root: str | Path | None = None,
    session=requests,
    logger: logging.Logger | None = None,
) -> bool:
    """Upload at most one eligible photo; safe to call again after any crash."""
    log = logger or logging.getLogger(__name__)
    if not secret or not _WORKER_ID_RE.fullmatch(str(worker_id or "")):
        raise ValueError("local media uploader authentication is not configured")
    base = _safe_api_base(api_base)
    spool_root = Path(root).expanduser() if root is not None else default_spool_root()
    if not spool_root.is_absolute():
        raise ValueError("local media spool root must be absolute")
    if spool_root.is_symlink():
        raise ValueError("local media spool root must not be a symlink")
    if not spool_root.exists():
        return False
    spool_root = spool_root.resolve(strict=True)
    if not spool_root.is_dir():
        raise ValueError("local media spool root must be a directory")

    for manifest in iter_job_manifests(root=spool_root):
        # The server creates the Telegram draft and registers upload intents
        # before showing the album. If the Worker crashed before persisting the
        # completion response, recover the link from the authenticated API.
        if (
            not manifest.get("draft_id")
            or any(not photo.get("asset_id") for photo in manifest.get("photos") or [])
        ):
            recovered_manifest = _recover_job_link(
                manifest, api_base=base, secret=secret, worker_id=worker_id,
                session=session, root=spool_root, logger=log,
            )
            # A missing server-side registration (404) is the normal first-upload
            # path. Keep the durable local draft manifest and register the assets
            # below; only replace it when recovery actually returned a record.
            if recovered_manifest is not None:
                manifest = recovered_manifest
        if not manifest or not manifest.get("draft_id"):
            continue
        for photo in manifest.get("photos") or []:
            state = photo.get("upload_state")
            if state == "ready":
                try:
                    if _restore_ready_photo(
                        manifest, photo, root=spool_root, api_base=base,
                        secret=secret, worker_id=worker_id, session=session,
                    ):
                        return True
                except LocalMediaUploadError as exc:
                    log.warning(
                        "LOCAL_MEDIA_RESTORE_FAILED job=%s index=%s category=%s",
                        manifest.get("worker_job_id"), photo.get("photo_index"), exc.category,
                    )
                continue
            if state == "failed_permanent":
                continue
            retry_at = photo.get("next_attempt_at")
            if state == "retry_wait" and retry_at:
                try:
                    due = datetime.fromisoformat(retry_at)
                    if due.tzinfo is None:
                        due = due.replace(tzinfo=timezone.utc)
                    if due > datetime.now(timezone.utc):
                        continue
                except ValueError:
                    pass
            try:
                _upload_photo(
                    manifest, photo, root=spool_root, api_base=base,
                    secret=secret, worker_id=worker_id, session=session,
                )
            except LocalMediaUploadError as exc:
                next_state = "retry_wait"
                next_error_category = exc.category
                asset_id = photo.get("asset_id")
                if exc.permanent:
                    server_asset_ready = False
                    # Recover the server-issued asset ID if the response to the
                    # registration call was lost, then mark the DB intent
                    # terminal so draft reconciliation can enqueue Telegram
                    # file_id fallback for this exact photo slot.
                    recovered = _recover_job_link(
                        manifest, api_base=base, secret=secret,
                        worker_id=worker_id, session=session,
                        root=spool_root, logger=log,
                    )
                    if recovered:
                        remote_photo = next(
                            (item for item in recovered.get("photos", [])
                             if item.get("photo_index") == photo.get("photo_index")),
                            None,
                        )
                        if remote_photo:
                            asset_id = remote_photo.get("asset_id") or asset_id
                            if remote_photo.get("asset_status") == "ready":
                                server_asset_ready = True
                                try:
                                    _restore_ready_photo(
                                        recovered, remote_photo, root=spool_root,
                                        api_base=base, secret=secret,
                                        worker_id=worker_id, session=session,
                                    )
                                    next_state = "ready"
                                    next_error_category = None
                                except LocalMediaUploadError:
                                    next_state = "retry_wait"
                                    next_error_category = "ready_object_restore_pending"
                    if asset_id and not server_asset_ready:
                        try:
                            _request_json(
                                session, "post",
                                f"{base}/team-worker/media/{asset_id}/fail",
                                headers=_api_headers(secret, worker_id),
                                timeout=(5, 20),
                                json_body={"error_category": exc.category},
                                permanent_statuses=(400, 413, 422),
                            )
                            next_state = "failed_permanent"
                        except LocalMediaUploadError:
                            next_error_category = "permanent_failure_report_pending"
                try:
                    update_photo_upload_state(
                        manifest["worker_job_id"], photo["photo_index"],
                        next_state, root=spool_root,
                        asset_id=asset_id,
                        last_error_category=next_error_category,
                    )
                except Exception:
                    log.warning(
                        "LOCAL_MEDIA_STATE_WRITE_FAILED job=%s index=%s",
                        manifest.get("worker_job_id"), photo.get("photo_index"),
                    )
                log.warning(
                    "LOCAL_MEDIA_UPLOAD_FAILED job=%s index=%s category=%s",
                    manifest.get("worker_job_id"), photo.get("photo_index"), exc.category,
                )
            except (OSError, SpoolError):
                log.warning(
                    "LOCAL_MEDIA_UPLOAD_LOCAL_ERROR job=%s index=%s",
                    manifest.get("worker_job_id"), photo.get("photo_index"),
                )
                try:
                    update_photo_upload_state(
                        manifest["worker_job_id"], photo["photo_index"],
                        "retry_wait", root=spool_root,
                        asset_id=photo.get("asset_id"),
                        last_error_category="local_spool_unavailable",
                    )
                except Exception:
                    pass
            return True
    return False



def sync_spool_once(
    *,
    api_base: str,
    secret: str,
    worker_id: str,
    root: str | Path | None = None,
    session=requests,
    logger: logging.Logger | None = None,
) -> bool:
    """Run one spool cycle under an OS-backed lock scoped to the canonical root."""
    log = logger or logging.getLogger(__name__)
    if not secret or not _WORKER_ID_RE.fullmatch(str(worker_id or "")):
        raise ValueError("local media uploader authentication is not configured")
    base = _safe_api_base(api_base)
    spool_root = Path(root).expanduser() if root is not None else default_spool_root()
    if not spool_root.is_absolute():
        raise ValueError("local media spool root must be absolute")
    if spool_root.is_symlink():
        raise ValueError("local media spool root must not be a symlink")
    if not spool_root.exists():
        return False
    spool_root = spool_root.resolve(strict=True)
    if not spool_root.is_dir():
        raise ValueError("local media spool root must be a directory")

    # Keep this file permanently: deleting a lock file after release can let
    # concurrent processes lock different inodes under the same pathname.
    lock_path = spool_root / _SPOOL_LOCK_FILENAME
    try:
        with portalocker.Lock(str(lock_path), mode="a", timeout=0):
            return _sync_spool_once_locked(
                api_base=base,
                secret=secret,
                worker_id=worker_id,
                root=spool_root,
                session=session,
                logger=log,
            )
    except portalocker.AlreadyLocked:
        # Another process or thread is already handling this spool root.
        # Fail fast without scanning manifests or issuing HTTP requests.
        return False


class LocalMediaUploaderHandle:
    """Owns the uploader stop signal and provides a bounded thread join."""

    def __init__(self, thread: threading.Thread, stop_event: threading.Event):
        self._thread = thread
        self._stop_event = stop_event

    def stop(self) -> None:
        self._stop_event.set()

    def join(self, timeout: float | None = None) -> bool:
        self._thread.join(timeout=timeout)
        return not self._thread.is_alive()


def start_uploader_thread(
    *,
    api_base: str,
    secret: str,
    worker_id: str,
    root: str | Path | None = None,
    poll_seconds: int = 15,
    logger: logging.Logger | None = None,
) -> LocalMediaUploaderHandle:
    """Start a single bounded daemon uploader; never starts a parser/browser job."""
    log = logger or logging.getLogger(__name__)
    interval = max(5, min(int(poll_seconds), 120))
    stop_event = threading.Event()

    def run():
        while not stop_event.is_set():
            try:
                did_work = sync_spool_once(
                    api_base=api_base, secret=secret, worker_id=worker_id,
                    root=root, logger=log,
                )
            except Exception as exc:
                log.warning("LOCAL_MEDIA_UPLOADER_LOOP_ERROR type=%s", type(exc).__name__)
                did_work = False
            stop_event.wait(1 if did_work else interval)

    thread = threading.Thread(
        target=run, name="local-media-uploader", daemon=True,
    )
    thread.start()
    return LocalMediaUploaderHandle(thread, stop_event)
