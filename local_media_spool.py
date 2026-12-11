"""Crash-safe local media spool primitives for the Avito/Cian Worker.

This module deliberately has no network or Cloud.ru dependency. It only persists
source bytes and a verifiable manifest; upload orchestration is a separate layer.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import threading
from functools import wraps
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Iterable, Iterator

from PIL import Image


MANIFEST_VERSION = 1
MAX_PHOTOS_PER_JOB = 10
MAX_PHOTO_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
MAX_MANIFEST_BYTES = 128 * 1024
_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_FORMATS = {
    "JPEG": ("image/jpeg", "jpg"),
    "PNG": ("image/png", "png"),
    "WEBP": ("image/webp", "webp"),
}
_UPLOAD_STATES = {
    "pending", "registered", "uploading", "uploaded",
    "ready", "retry_wait", "failed_permanent",
}
_SPOOL_LOCK = threading.RLock()


def _spool_locked(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with _SPOOL_LOCK:
            return function(*args, **kwargs)
    return wrapped


class SpoolError(ValueError):
    """Invalid or unsafe local spool operation."""


class SpoolConflictError(SpoolError):
    """An idempotent job/photo reference was reused for different content."""


def default_spool_root() -> Path:
    """Return a per-user durable location without reading any dotenv file."""
    configured = os.getenv("LOCAL_MEDIA_SPOOL_DIR", "").strip()
    if configured:
        return Path(configured).expanduser()
    local_app_data = os.getenv("LOCALAPPDATA", "").strip()
    if os.name == "nt" and local_app_data:
        return Path(local_app_data) / "KiraF" / "media-spool"
    return Path.home() / ".local" / "share" / "kiraf" / "media-spool"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_job_id(job_id: str) -> str:
    value = str(job_id or "")
    if not _JOB_ID_RE.fullmatch(value):
        raise SpoolError("worker job ID is invalid")
    return value


def _job_key(job_id: str) -> str:
    return hashlib.sha256(_validate_job_id(job_id).encode("utf-8")).hexdigest()[:32]


def _root_path(root: str | Path | None = None, *, create: bool = True) -> Path:
    candidate = Path(root).expanduser() if root is not None else default_spool_root()
    if not candidate.is_absolute():
        raise SpoolError("spool root must be an absolute path")
    if candidate.exists() and candidate.is_symlink():
        raise SpoolError("spool root must not be a symlink")
    if create:
        candidate.mkdir(parents=True, exist_ok=True)
    if not candidate.exists() or not candidate.is_dir():
        raise SpoolError("spool root is not an available directory")
    return candidate.resolve(strict=True)


def _assert_within_root(root: Path, candidate: Path) -> Path:
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise SpoolError("spool path escapes configured root") from exc
    return resolved


def _safe_relative_path(root: Path, relative_path: str) -> Path:
    if not isinstance(relative_path, str) or not relative_path or "\\" in relative_path:
        raise SpoolError("manifest path must be a non-empty POSIX relative path")
    pure = PurePosixPath(relative_path)
    if (
        pure.is_absolute()
        or pure.as_posix() != relative_path
        or "//" in relative_path
        or _WINDOWS_DRIVE_RE.match(relative_path)
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise SpoolError("manifest path must not be absolute or traverse directories")
    candidate = root.joinpath(*pure.parts)
    # Inspect the lexical path before resolving it. Returning a resolved path
    # here would erase the symlink identity and make a later is_symlink() check
    # ineffective (including for links that still point inside the spool root).
    current = root
    for part in pure.parts:
        current = current / part
        if current.is_symlink():
            raise SpoolError("manifest path must not traverse a symbolic link")
        resolved = current.resolve(strict=False)
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise SpoolError("spool path escapes configured root") from exc
    return candidate


def _job_directory(root: Path, job_id: str, *, create: bool = True) -> Path:
    jobs_root = root / "jobs"
    if create:
        jobs_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if jobs_root.is_symlink():
        raise SpoolError("jobs directory must not be a symlink")
    jobs_root = _assert_within_root(root, jobs_root)
    directory = jobs_root / _job_key(job_id)
    if create:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink():
        raise SpoolError("job directory must not be a symlink")
    return _assert_within_root(root, directory)


def _fsync_directory(directory: Path) -> None:
    if os.name == "nt":
        return
    try:
        descriptor = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink():
        raise SpoolError("refusing to replace a symlink")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _decode_photo(value: str | bytes) -> bytes:
    if isinstance(value, bytes):
        raw = value
    elif isinstance(value, str):
        max_encoded_length = ((MAX_PHOTO_BYTES + 2) // 3) * 4
        if len(value) > max_encoded_length:
            raise SpoolError("photo payload is too large")
        try:
            raw = base64.b64decode(value, validate=True)
        except (ValueError, base64.binascii.Error) as exc:
            raise SpoolError("photo payload is not valid Base64") from exc
    else:
        raise SpoolError("photo payload must be Base64 text or bytes")
    if not raw or len(raw) > MAX_PHOTO_BYTES:
        raise SpoolError("photo size is outside the allowed range")
    return raw


def _inspect_image(raw: bytes) -> tuple[str, str]:
    try:
        with Image.open(io.BytesIO(raw)) as image:
            image_format = str(image.format or "").upper()
            width, height = image.size
            image.verify()
    except Exception as exc:
        raise SpoolError("photo is not a valid supported image") from exc
    if image_format not in _FORMATS:
        raise SpoolError("photo format is not supported")
    if width < 1 or height < 1 or width * height > MAX_IMAGE_PIXELS:
        raise SpoolError("photo dimensions exceed the allowed limit")
    mime_type, extension = _FORMATS[image_format]
    return mime_type, extension


def _read_manifest_path(root: Path, job_id: str) -> Path:
    directory = _job_directory(root, job_id, create=False)
    path = directory / "manifest.json"
    if path.is_symlink():
        raise SpoolError("manifest must not be a symlink")
    return _assert_within_root(root, path)


def _validate_manifest(root: Path, manifest: dict, expected_job_id: str | None = None) -> dict:
    if not isinstance(manifest, dict) or manifest.get("manifest_version") != MANIFEST_VERSION:
        raise SpoolError("unsupported spool manifest")
    job_id = _validate_job_id(manifest.get("worker_job_id"))
    if expected_job_id is not None and job_id != expected_job_id:
        raise SpoolError("manifest job ID does not match its directory")
    if manifest.get("source_platform") not in {"avito", "cian"}:
        raise SpoolError("manifest source platform is invalid")
    media_version = manifest.get("media_version")
    if type(media_version) is not int or media_version < 1:
        raise SpoolError("manifest media version is invalid")
    draft_id = manifest.get("draft_id")
    if draft_id is not None and (
        not isinstance(draft_id, str) or not _JOB_ID_RE.fullmatch(draft_id)
    ):
        raise SpoolError("manifest draft ID is invalid")
    photos = manifest.get("photos")
    if not isinstance(photos, list) or len(photos) > MAX_PHOTOS_PER_JOB:
        raise SpoolError("manifest photo list is invalid")
    seen_indexes = set()
    for photo in photos:
        if not isinstance(photo, dict):
            raise SpoolError("manifest photo entry is invalid")
        index = photo.get("photo_index")
        if type(index) is not int or not 0 <= index < MAX_PHOTOS_PER_JOB or index in seen_indexes:
            raise SpoolError("manifest photo index is invalid")
        seen_indexes.add(index)
        relative = photo.get("relative_path")
        path = _safe_relative_path(root, relative)
        expected_prefix = f"jobs/{_job_key(job_id)}/"
        extension = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}.get(photo.get("mime_type"))
        if extension is None:
            raise SpoolError("manifest MIME type is invalid")
        if relative != f"{expected_prefix}photo-{index:02d}.{extension}":
            raise SpoolError("manifest photo path does not match its job and index")
        if type(photo.get("sort_order")) is not int or photo["sort_order"] != index:
            raise SpoolError("manifest photo order is invalid")
        if path.is_symlink():
            raise SpoolError("manifest photo must not be a symlink")
        if photo.get("mime_type") not in {"image/jpeg", "image/png", "image/webp"}:
            raise SpoolError("manifest MIME type is invalid")
        if type(photo.get("size_bytes")) is not int or not 1 <= photo["size_bytes"] <= MAX_PHOTO_BYTES:
            raise SpoolError("manifest photo size is invalid")
        if not isinstance(photo.get("checksum_sha256"), str) or not _SHA256_RE.fullmatch(photo["checksum_sha256"]):
            raise SpoolError("manifest checksum is invalid")
        if type(photo.get("media_version")) is not int or photo["media_version"] != media_version:
            raise SpoolError("manifest photo version is invalid")
        if photo.get("upload_state") not in _UPLOAD_STATES:
            raise SpoolError("manifest upload state is invalid")
        retry_attempts = photo.get("retry_attempts", 0)
        if type(retry_attempts) is not int or not 0 <= retry_attempts <= 10000:
            raise SpoolError("manifest retry counter is invalid")
        next_attempt_at = photo.get("next_attempt_at")
        if next_attempt_at is not None:
            if not isinstance(next_attempt_at, str):
                raise SpoolError("manifest retry timestamp is invalid")
            try:
                datetime.fromisoformat(next_attempt_at)
            except ValueError as exc:
                raise SpoolError("manifest retry timestamp is invalid") from exc
        asset_id = photo.get("asset_id")
        if asset_id is not None and (
            not isinstance(asset_id, str)
            or not re.fullmatch(
                r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                asset_id,
            )
        ):
            raise SpoolError("manifest asset ID is invalid")
        error_category = photo.get("last_error_category")
        if error_category is not None and (
            not isinstance(error_category, str) or len(error_category) > 64
            or not re.fullmatch(r"[a-z0-9_.-]+", error_category)
        ):
            raise SpoolError("manifest error category is invalid")
    return manifest


@_spool_locked
def persist_job_photos(
    *,
    worker_job_id: str,
    source_platform: str,
    photo_payloads: Iterable[str | bytes],
    root: str | Path | None = None,
    media_version: int = 1,
) -> dict:
    """Persist up to ten photos and an atomic manifest; repeated calls are idempotent."""
    job_id = _validate_job_id(worker_job_id)
    if source_platform not in {"avito", "cian"}:
        raise SpoolError("source platform must be avito or cian")
    if type(media_version) is not int or media_version < 1:
        raise SpoolError("media version must be positive")
    payloads = []
    for payload in photo_payloads:
        if len(payloads) >= MAX_PHOTOS_PER_JOB:
            raise SpoolError("too many photos for one listing")
        payloads.append(payload)

    spool_root = _root_path(root)
    job_dir = _job_directory(spool_root, job_id)
    manifest_path = job_dir / "manifest.json"
    existing = load_job_manifest(job_id, root=spool_root) if manifest_path.exists() else None
    if existing and (
        existing["source_platform"] != source_platform
        or existing["media_version"] != media_version
    ):
        raise SpoolConflictError("job ID is immutable across source and media versions; use a new worker job ID")
    if existing and len(existing["photos"]) != len(payloads):
        raise SpoolConflictError("photo count changed for an existing job; use a new worker job ID")

    photos = []
    for index, payload in enumerate(payloads):
        raw = _decode_photo(payload)
        mime_type, extension = _inspect_image(raw)
        digest = hashlib.sha256(raw).hexdigest()
        relative_path = f"jobs/{_job_key(job_id)}/photo-{index:02d}.{extension}"
        destination = _safe_relative_path(spool_root, relative_path)
        previous = next(
            (item for item in (existing or {}).get("photos", []) if item["photo_index"] == index),
            None,
        )
        if previous and (
            previous["checksum_sha256"] != digest
            or previous["size_bytes"] != len(raw)
            or previous["mime_type"] != mime_type
        ):
            raise SpoolConflictError("photo bytes changed for an existing job; use a new worker job ID")
        if destination.exists():
            if destination.is_symlink():
                raise SpoolError("photo destination must not be a symlink")
            if previous:
                if destination.stat().st_size != len(raw):
                    raise SpoolConflictError("spooled photo size differs from its manifest")
                current_hash = hashlib.sha256()
                with destination.open("rb") as current_file:
                    for chunk in iter(lambda: current_file.read(64 * 1024), b""):
                        current_hash.update(chunk)
                if current_hash.hexdigest() != digest:
                    raise SpoolConflictError("spooled photo differs from its manifest")
            else:
                _atomic_write(destination, raw)
        else:
            _atomic_write(destination, raw)
        photos.append({
            "photo_index": index,
            "sort_order": index,
            "relative_path": relative_path,
            "mime_type": mime_type,
            "size_bytes": len(raw),
            "checksum_sha256": digest,
            "media_version": media_version,
            "upload_state": previous.get("upload_state", "pending") if previous else "pending",
            "asset_id": previous.get("asset_id") if previous else None,
            "last_error_category": previous.get("last_error_category") if previous else None,
            "retry_attempts": previous.get("retry_attempts", 0) if previous else 0,
            "next_attempt_at": previous.get("next_attempt_at") if previous else None,
        })

    manifest = {
        "manifest_version": MANIFEST_VERSION,
        "worker_job_id": job_id,
        "source_platform": source_platform,
        "media_version": media_version,
        "created_at": existing.get("created_at") if existing else _utc_now(),
        "updated_at": _utc_now(),
        "draft_id": existing.get("draft_id") if existing else None,
        "photos": photos,
    }
    _atomic_write(
        manifest_path,
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"),
    )
    return manifest


def load_job_manifest(worker_job_id: str, *, root: str | Path | None = None) -> dict:
    job_id = _validate_job_id(worker_job_id)
    spool_root = _root_path(root, create=False)
    path = _read_manifest_path(spool_root, job_id)
    if not path.is_file():
        raise FileNotFoundError("spool manifest not found")
    try:
        if path.stat().st_size > MAX_MANIFEST_BYTES:
            raise SpoolError("spool manifest is too large")
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SpoolError("spool manifest cannot be read") from exc
    return _validate_manifest(spool_root, manifest, expected_job_id=job_id)


@_spool_locked
def spool_capacity_snapshot(
    *,
    root: str | Path | None = None,
    incoming_bytes: int = 0,
    max_bytes: int = 0,
    min_free_bytes: int = 0,
) -> dict:
    """Return read-only spool/disk metrics and whether a new copy fits.

    A zero limit disables that particular threshold. This function never
    removes or rewrites spool files, including corrupt or terminal entries.
    """
    for name, value in (
        ("incoming_bytes", incoming_bytes),
        ("max_bytes", max_bytes),
        ("min_free_bytes", min_free_bytes),
    ):
        if type(value) is not int or value < 0:
            raise SpoolError(f"{name} must be a non-negative integer")

    spool_root = _root_path(root)
    total_bytes = 0
    for current, directories, filenames in os.walk(spool_root, followlinks=False):
        current_path = Path(current)
        directories[:] = [
            name for name in directories
            if not (current_path / name).is_symlink()
        ]
        for filename in filenames:
            path = current_path / filename
            if path.is_symlink():
                continue
            try:
                if path.is_file():
                    total_bytes += path.stat().st_size
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise SpoolError("spool usage cannot be inspected") from exc

    pending_bytes = 0
    manifest_count = 0
    oldest_pending_age_seconds = None
    now = datetime.now(timezone.utc)
    for manifest in iter_job_manifests(root=spool_root):
        manifest_count += 1
        pending = [
            photo for photo in manifest.get("photos", [])
            if photo.get("upload_state") != "ready"
        ]
        if not pending:
            continue
        pending_bytes += sum(
            int(photo.get("size_bytes") or 0) for photo in pending
        )
        try:
            created = datetime.fromisoformat(
                str(manifest.get("created_at") or "").replace("Z", "+00:00")
            )
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            age = max(0.0, (now - created.astimezone(timezone.utc)).total_seconds())
            oldest_pending_age_seconds = (
                age if oldest_pending_age_seconds is None
                else max(oldest_pending_age_seconds, age)
            )
        except (TypeError, ValueError):
            pass

    try:
        free_bytes = shutil.disk_usage(spool_root).free
    except OSError as exc:
        raise SpoolError("spool disk capacity cannot be inspected") from exc

    reasons = []
    if max_bytes and total_bytes + incoming_bytes > max_bytes:
        reasons.append("spool_high_water")
    if min_free_bytes and free_bytes - incoming_bytes < min_free_bytes:
        reasons.append("disk_free_low")

    return {
        "allowed": not reasons,
        "reason": ",".join(reasons) if reasons else None,
        "total_bytes": total_bytes,
        "pending_bytes": pending_bytes,
        "manifest_count": manifest_count,
        "oldest_pending_age_seconds": oldest_pending_age_seconds,
        "free_bytes": free_bytes,
        "incoming_bytes": incoming_bytes,
        "max_bytes": max_bytes,
        "min_free_bytes": min_free_bytes,
    }


def iter_job_manifests(*, root: str | Path | None = None) -> Iterator[dict]:
    """Enumerate recoverable manifests without following symlinks or deleting files."""
    spool_root = _root_path(root, create=False)
    jobs_root = spool_root / "jobs"
    if not jobs_root.exists():
        return
    if jobs_root.is_symlink():
        raise SpoolError("jobs directory must not be a symlink")
    for directory in sorted(jobs_root.iterdir()):
        if directory.is_symlink() or not directory.is_dir():
            continue
        manifest_path = directory / "manifest.json"
        if manifest_path.is_symlink() or not manifest_path.is_file():
            continue
        try:
            if manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
                continue
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            validated = _validate_manifest(spool_root, manifest)
            if directory.name != _job_key(validated["worker_job_id"]):
                continue
            yield validated
        except (OSError, UnicodeError, json.JSONDecodeError, SpoolError):
            # A corrupt entry is left untouched for diagnosis; never auto-delete it.
            continue



@_spool_locked
def set_job_draft_id(
    worker_job_id: str, draft_id: str, *, root: str | Path | None = None,
) -> dict:
    """Attach the durable Telegram draft reference to a local spool job."""
    job_id = _validate_job_id(worker_job_id)
    draft = str(draft_id or "").strip()
    if not _JOB_ID_RE.fullmatch(draft):
        raise SpoolError("draft ID is invalid")
    manifest = load_job_manifest(job_id, root=root)
    existing = manifest.get("draft_id")
    if existing is not None and existing != draft:
        raise SpoolConflictError("worker job is already linked to a different draft")
    manifest["draft_id"] = draft
    manifest["updated_at"] = _utc_now()
    spool_root = _root_path(root, create=False)
    path = _read_manifest_path(spool_root, job_id)
    _atomic_write(
        path,
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"),
    )
    return manifest



@_spool_locked
def update_photo_upload_state(
    worker_job_id: str,
    photo_index: int,
    upload_state: str,
    *,
    root: str | Path | None = None,
    asset_id: str | None = None,
    last_error_category: str | None = None,
) -> dict:
    if type(photo_index) is not int or not 0 <= photo_index < MAX_PHOTOS_PER_JOB:
        raise SpoolError("photo index is invalid")
    if upload_state not in _UPLOAD_STATES:
        raise SpoolError("upload state is invalid")
    manifest = load_job_manifest(worker_job_id, root=root)
    target = next((p for p in manifest["photos"] if p["photo_index"] == photo_index), None)
    if target is None:
        raise SpoolError("photo index is not present in the manifest")
    if asset_id is not None and (
        not isinstance(asset_id, str)
        or not re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
            asset_id,
        )
    ):
        raise SpoolError("asset ID is invalid")
    if last_error_category is not None and (
        not isinstance(last_error_category, str) or len(last_error_category) > 64
        or not re.fullmatch(r"[a-z0-9_.-]+", last_error_category)
    ):
        raise SpoolError("error category is invalid")
    target["upload_state"] = upload_state
    if asset_id is not None:
        target["asset_id"] = asset_id
    target["last_error_category"] = last_error_category
    if upload_state == "retry_wait":
        attempts = min(10000, int(target.get("retry_attempts", 0)) + 1)
        target["retry_attempts"] = attempts
        delay = min(900, 5 * (2 ** min(attempts - 1, 8)))
        target["next_attempt_at"] = (
            datetime.now(timezone.utc) + timedelta(seconds=delay)
        ).isoformat()
    else:
        target["next_attempt_at"] = None
    manifest["updated_at"] = _utc_now()
    spool_root = _root_path(root, create=False)
    path = _read_manifest_path(spool_root, worker_job_id)
    _atomic_write(
        path,
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"),
    )
    return manifest


@_spool_locked
def atomic_restore_file(
    *,
    relative_path: str,
    chunks: Iterable[bytes],
    expected_size: int,
    expected_sha256: str,
    root: str | Path | None = None,
) -> Path:
    """Write restored bytes to a temp file, verify, then atomically replace destination."""
    if type(expected_size) is not int or not 1 <= expected_size <= MAX_PHOTO_BYTES:
        raise SpoolError("expected restore size is invalid")
    if not isinstance(expected_sha256, str) or not _SHA256_RE.fullmatch(expected_sha256):
        raise SpoolError("expected restore checksum is invalid")
    spool_root = _root_path(root)
    destination = _safe_relative_path(spool_root, relative_path)
    if PurePosixPath(relative_path).name == "manifest.json":
        raise SpoolError("restore destination cannot be a spool manifest")
    if destination.is_symlink():
        raise SpoolError("restore destination must not be a symlink")
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _assert_within_root(spool_root, destination.parent)

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".restore", dir=str(destination.parent)
    )
    temporary = Path(temporary_name)
    digest = hashlib.sha256()
    total = 0
    try:
        with os.fdopen(descriptor, "wb") as stream:
            for chunk in chunks:
                if not isinstance(chunk, (bytes, bytearray, memoryview)):
                    raise SpoolError("restore stream yielded a non-byte chunk")
                data = bytes(chunk)
                total += len(data)
                if total > expected_size or total > MAX_PHOTO_BYTES:
                    raise SpoolError("restored object exceeds its declared size")
                stream.write(data)
                digest.update(data)
            stream.flush()
            os.fsync(stream.fileno())
        if total != expected_size or digest.hexdigest() != expected_sha256:
            raise SpoolError("restored object size or checksum does not match")
        os.replace(temporary, destination)
        _fsync_directory(destination.parent)
        return destination
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
