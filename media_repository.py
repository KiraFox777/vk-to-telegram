"""PostgreSQL repository for durable media assets and synchronization jobs.

All enqueue/claim/lease transitions are transactional. This module does not read
local files, create cloud clients, or perform network calls.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from uuid import UUID, uuid4

from database import connect
from media_contracts import retry_delay_seconds


SOURCES = frozenset({"avito", "cian", "youla", "telegram", "vk", "manual"})
OPERATIONS = frozenset({"ingest_source", "upload_object", "verify_object", "restore_object"})
_WORKER_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_REF_KEY_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class MediaRepositoryError(RuntimeError):
    """Media metadata could not be safely persisted."""


def _with_connection(connection, operation):
    own = connection is None
    db = connection or connect()
    try:
        return operation(db)
    finally:
        if own:
            db.close()


def _uuid(value, field):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"{field} must be a valid UUID") from exc


def _worker(value):
    normalized = str(value or "").strip()
    if not _WORKER_RE.fullmatch(normalized):
        raise ValueError("worker_id must be 1-128 safe characters")
    return normalized


def media_idempotency_key(asset_id: str, operation: str, version: int = 1) -> str:
    normalized_id = _uuid(asset_id, "asset_id")
    if operation not in OPERATIONS or version < 1:
        raise ValueError("operation and positive version are required")
    raw = f"{normalized_id}\0{operation}\0{version}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def enqueue_media_asset(
    *,
    source_platform: str,
    source_ref_key: str,
    source_reference: dict,
    operation: str = "ingest_source",
    source_listing_id: str | None = None,
    property_id: str | None = None,
    draft_id: str | None = None,
    media_version: int = 1,
    mime_type: str | None = None,
    size_bytes: int | None = None,
    checksum_sha256: str | None = None,
    sort_order: int = 0,
    connection=None,
) -> dict:
    """Atomically register a source asset and its first durable sync job.

    source_ref_key must be an opaque stable identifier, not a URL or Telegram
    file_id. Recoverable source details belong in source_reference JSONB.
    """
    if source_platform not in SOURCES:
        raise ValueError("unsupported source_platform")
    if not _REF_KEY_RE.fullmatch(str(source_ref_key or "")):
        raise ValueError("source_ref_key must be a stable opaque key")
    if not isinstance(source_reference, dict):
        raise ValueError("source_reference must be an object")
    if operation not in OPERATIONS:
        raise ValueError("unsupported media operation")
    if media_version < 1:
        raise ValueError("media_version must be positive")
    if size_bytes is not None and size_bytes <= 0:
        raise ValueError("size_bytes must be positive")
    if type(sort_order) is not int or not 0 <= sort_order <= 10000:
        raise ValueError("sort_order must be between 0 and 10000")
    if checksum_sha256 is not None and not _SHA256_RE.fullmatch(checksum_sha256):
        raise ValueError("checksum_sha256 must be lowercase SHA-256")
    if mime_type is not None and ("/" not in mime_type or len(mime_type) > 128):
        raise ValueError("mime_type is invalid")
    listing_id = _uuid(source_listing_id, "source_listing_id") if source_listing_id else None
    property_ref = _uuid(property_id, "property_id") if property_id else None
    encoded_source = json.dumps(source_reference, ensure_ascii=False)
    if len(encoded_source.encode("utf-8")) > 16_384:
        raise ValueError("source_reference is too large")
    asset_id = str(uuid4())
    job_id = str(uuid4())

    def run(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO media_assets (
                        id, source_platform, source_ref_key, source_reference,
                        source_listing_id, property_id, draft_id, media_version,
                        mime_type, size_bytes, checksum_sha256, sort_order, status
                    )
                    VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (source_platform, source_ref_key, media_version)
                    DO UPDATE SET
                        mime_type = COALESCE(media_assets.mime_type, EXCLUDED.mime_type),
                        size_bytes = COALESCE(media_assets.size_bytes, EXCLUDED.size_bytes),
                        checksum_sha256 = COALESCE(media_assets.checksum_sha256, EXCLUDED.checksum_sha256),
                        sort_order = EXCLUDED.sort_order,
                        updated_at = media_assets.updated_at
                    WHERE (
                        media_assets.mime_type IS NULL OR EXCLUDED.mime_type IS NULL
                        OR media_assets.mime_type = EXCLUDED.mime_type
                    ) AND (
                        media_assets.size_bytes IS NULL OR EXCLUDED.size_bytes IS NULL
                        OR media_assets.size_bytes = EXCLUDED.size_bytes
                    ) AND (
                        media_assets.checksum_sha256 IS NULL OR EXCLUDED.checksum_sha256 IS NULL
                        OR media_assets.checksum_sha256 = EXCLUDED.checksum_sha256
                    )
                    RETURNING id, status, storage_provider, storage_key
                    """,
                    (
                        asset_id, source_platform, source_ref_key, encoded_source,
                        listing_id, property_ref, str(draft_id or "")[:128] or None,
                        media_version, mime_type, size_bytes, checksum_sha256, sort_order,
                        "upload_pending" if operation == "upload_object" else "source_pending",
                    ),
                )
                asset_row = cursor.fetchone()
                if asset_row is None:
                    raise MediaRepositoryError(
                        "media idempotency key conflicts with existing immutable metadata"
                    )
                actual_asset_id, asset_status, provider, storage_key = asset_row
                actual_asset_id = str(actual_asset_id)
                if asset_status != "ready":
                    cursor.execute(
                        """
                        INSERT INTO media_sync_jobs (
                            id, media_asset_id, operation, idempotency_key
                        )
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (idempotency_key) DO NOTHING
                        """,
                        (
                            job_id, actual_asset_id, operation,
                            media_idempotency_key(actual_asset_id, operation, media_version),
                        ),
                    )
                return {
                    "asset_id": actual_asset_id,
                    "status": asset_status,
                    "storage_provider": provider,
                    "storage_key": storage_key,
                    "queued": asset_status != "ready",
                }

    return _with_connection(connection, run)



def enqueue_local_media_assets(
    *,
    worker_job_id: str,
    source_platform: str,
    media_version: int,
    draft_id: str,
    photos: list[dict],
    connection=None,
) -> list[dict]:
    """Batch-register local originals in two SQL statements before Telegram shows them."""
    job_ref = str(worker_job_id or "").strip()
    draft_ref = str(draft_id or "").strip()
    if not _REF_KEY_RE.fullmatch(job_ref) or not _REF_KEY_RE.fullmatch(draft_ref):
        raise ValueError("worker_job_id and draft_id must be safe references")
    if source_platform not in {"avito", "cian"}:
        raise ValueError("local media source must be avito or cian")
    if type(media_version) is not int or media_version < 1:
        raise ValueError("media_version must be positive")
    if not isinstance(photos, list) or len(photos) > 10:
        raise ValueError("photos must contain at most ten entries")

    normalized = []
    for index, photo in enumerate(photos):
        if not isinstance(photo, dict) or photo.get("photo_index") != index:
            raise ValueError("local media photo indexes must be contiguous and ordered")
        sort_order = photo.get("sort_order", index)
        mime_type = photo.get("mime_type")
        size_bytes = photo.get("size_bytes")
        checksum = photo.get("checksum_sha256")
        if type(sort_order) is not int or sort_order != index:
            raise ValueError("local media sort order must match the photo index")
        if mime_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise ValueError("local media MIME type is unsupported")
        if type(size_bytes) is not int or not 1 <= size_bytes <= 20 * 1024 * 1024:
            raise ValueError("local media size is invalid")
        if not isinstance(checksum, str) or not _SHA256_RE.fullmatch(checksum):
            raise ValueError("local media checksum is invalid")
        source_ref_key = hashlib.sha256(
            f"kira-local-media-v1\\0{source_platform}\\0{job_ref}\\0{index}\\0{media_version}".encode("utf-8")
        ).hexdigest()
        normalized.append({
            "id": str(uuid4()),
            "source_ref_key": source_ref_key,
            "source_reference": json.dumps({
                "kind": "local_worker_upload",
                "worker_job_id": job_ref,
                "photo_index": index,
            }, ensure_ascii=False),
            "draft_id": draft_ref,
            "media_version": media_version,
            "mime_type": mime_type,
            "size_bytes": size_bytes,
            "checksum_sha256": checksum,
            "sort_order": sort_order,
        })
    if not normalized:
        return []

    def run(db):
        with db.transaction():
            with db.cursor() as cursor:
                asset_values = []
                asset_params = []
                for item in normalized:
                    asset_values.append(
                        "(%s, %s, %s, %s::jsonb, NULL, NULL, %s, %s, %s, %s, %s, %s, 'upload_pending')"
                    )
                    asset_params.extend([
                        item["id"], source_platform, item["source_ref_key"],
                        item["source_reference"], item["draft_id"],
                        item["media_version"], item["mime_type"], item["size_bytes"],
                        item["checksum_sha256"], item["sort_order"],
                    ])
                cursor.execute(
                    f"""
                    INSERT INTO media_assets (
                        id, source_platform, source_ref_key, source_reference,
                        source_listing_id, property_id, draft_id, media_version,
                        mime_type, size_bytes, checksum_sha256, sort_order, status
                    )
                    VALUES {", ".join(asset_values)}
                    ON CONFLICT (source_platform, source_ref_key, media_version)
                    DO UPDATE SET
                        mime_type = COALESCE(media_assets.mime_type, EXCLUDED.mime_type),
                        size_bytes = COALESCE(media_assets.size_bytes, EXCLUDED.size_bytes),
                        checksum_sha256 = COALESCE(media_assets.checksum_sha256, EXCLUDED.checksum_sha256),
                        draft_id = COALESCE(media_assets.draft_id, EXCLUDED.draft_id),
                        sort_order = EXCLUDED.sort_order,
                        updated_at = media_assets.updated_at
                    WHERE (
                        media_assets.mime_type IS NULL OR EXCLUDED.mime_type IS NULL
                        OR media_assets.mime_type = EXCLUDED.mime_type
                    ) AND (
                        media_assets.size_bytes IS NULL OR EXCLUDED.size_bytes IS NULL
                        OR media_assets.size_bytes = EXCLUDED.size_bytes
                    ) AND (
                        media_assets.checksum_sha256 IS NULL OR EXCLUDED.checksum_sha256 IS NULL
                        OR media_assets.checksum_sha256 = EXCLUDED.checksum_sha256
                    ) AND (
                        media_assets.draft_id IS NULL OR EXCLUDED.draft_id IS NULL
                        OR media_assets.draft_id = EXCLUDED.draft_id
                    )
                    RETURNING id, source_ref_key, status
                    """,
                    tuple(asset_params),
                )
                returned = cursor.fetchall()
                by_key = {
                    str(source_key): {"asset_id": str(asset_id), "status": status}
                    for asset_id, source_key, status in returned
                }
                if len(by_key) != len(normalized):
                    raise MediaRepositoryError(
                        "local media registration conflicts with an existing immutable intent"
                    )

                job_values = []
                job_params = []
                results = []
                for item in normalized:
                    row = by_key[item["source_ref_key"]]
                    status = row["status"]
                    results.append({
                        "asset_id": row["asset_id"],
                        "status": status,
                        "queued": status != "ready",
                    })
                    if status != "ready":
                        job_values.append("(%s, %s, 'upload_object', %s)")
                        job_params.extend([
                            str(uuid4()), row["asset_id"],
                            media_idempotency_key(
                                row["asset_id"], "upload_object", media_version,
                            ),
                        ])
                if job_values:
                    cursor.execute(
                        f"""
                        INSERT INTO media_sync_jobs (
                            id, media_asset_id, operation, idempotency_key
                        )
                        VALUES {", ".join(job_values)}
                        ON CONFLICT (idempotency_key) DO NOTHING
                        """,
                        tuple(job_params),
                    )
                return results

    return _with_connection(connection, run)


def claim_next_media_sync_job(
    *, worker_id: str, lease_seconds: int = 180,
    source_platforms: tuple[str, ...] | None = None,
    operations: tuple[str, ...] | None = None,
    connection=None,
) -> dict | None:
    worker = _worker(worker_id)
    lease = max(30, min(int(lease_seconds), 3600))
    # psycopg adapts Python tuples as PostgreSQL records, not SQL arrays.
    # These filters are bound to %s::text[] below, so normalize to lists.
    allowed_sources = list(source_platforms) if source_platforms is not None else None
    allowed_operations = list(operations) if operations is not None else None
    if allowed_sources is not None and (
        not allowed_sources or any(source not in SOURCES for source in allowed_sources)
    ):
        raise ValueError("source_platforms contains an unsupported source")
    if allowed_operations is not None and (
        not allowed_operations or any(operation not in OPERATIONS for operation in allowed_operations)
    ):
        raise ValueError("operations contains an unsupported operation")

    def run(db):
        with db.transaction():
            with db.cursor() as cursor:
                # A lease expiry is safe to reclaim: object writes use deterministic keys
                # and are verified before being considered complete.
                cursor.execute(
                    """
                    WITH expired AS (
                        UPDATE media_sync_jobs
                        SET status = CASE WHEN attempts >= max_attempts
                                          THEN 'dead_letter' ELSE 'retry_wait' END,
                            lease_owner = NULL, lease_until = NULL,
                            next_attempt_at = NOW(), updated_at = NOW(),
                            completed_at = CASE WHEN attempts >= max_attempts
                                                THEN NOW() ELSE NULL END,
                            last_error = COALESCE(last_error, 'Media sync lease expired')
                        WHERE status = 'leased' AND lease_until <= clock_timestamp()
                          AND (%s::text[] IS NULL OR EXISTS (
                              SELECT 1 FROM media_assets AS expired_asset
                              WHERE expired_asset.id = media_sync_jobs.media_asset_id
                                AND expired_asset.source_platform = ANY(%s::text[])
                          ))
                          AND (%s::text[] IS NULL OR operation = ANY(%s::text[]))
                        RETURNING media_asset_id, status
                    )
                    UPDATE media_assets AS asset
                    SET status = CASE WHEN expired.status = 'dead_letter'
                                      THEN 'failed_permanent' ELSE 'retry_wait' END,
                        last_error = 'Media sync lease expired',
                        updated_at = NOW()
                    FROM expired
                    WHERE asset.id = expired.media_asset_id AND asset.status <> 'ready'
                    """,
                    (allowed_sources, allowed_sources, allowed_operations, allowed_operations),
                )
                cursor.execute(
                    """
                    WITH candidate AS (
                        SELECT id
                        FROM media_sync_jobs
                        WHERE status IN ('pending', 'retry_wait')
                          AND next_attempt_at <= clock_timestamp()
                          AND attempts < max_attempts
                          AND (%s::text[] IS NULL OR EXISTS (
                              SELECT 1 FROM media_assets AS eligible_asset
                              WHERE eligible_asset.id = media_sync_jobs.media_asset_id
                                AND eligible_asset.source_platform = ANY(%s::text[])
                          ))
                          AND (%s::text[] IS NULL OR operation = ANY(%s::text[]))
                        ORDER BY next_attempt_at, created_at, id
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    )
                    UPDATE media_sync_jobs AS job
                    SET status = 'leased',
                        attempts = job.attempts + 1,
                        lease_owner = %s,
                        lease_until = clock_timestamp() + (%s * INTERVAL '1 second'),
                        updated_at = NOW()
                    FROM candidate, media_assets AS asset
                    WHERE job.id = candidate.id
                      AND asset.id = job.media_asset_id
                    RETURNING
                        job.id, job.media_asset_id, job.operation, job.attempts,
                        job.max_attempts, job.lease_until, asset.source_platform,
                        asset.source_ref_key, asset.source_reference, asset.source_listing_id,
                        asset.property_id, asset.draft_id, asset.media_version,
                        asset.mime_type, asset.size_bytes, asset.checksum_sha256,
                        asset.storage_provider, asset.storage_key
                    """,
                    (allowed_sources, allowed_sources, allowed_operations, allowed_operations,
                     worker, lease),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                keys = (
                    "id", "media_asset_id", "operation", "attempts", "max_attempts",
                    "lease_until", "source_platform", "source_ref_key", "source_reference",
                    "source_listing_id", "property_id", "draft_id", "media_version",
                    "mime_type", "size_bytes", "checksum_sha256", "storage_provider",
                    "storage_key",
                )
                result = dict(zip(keys, row))
                result["id"] = str(result["id"])
                result["media_asset_id"] = str(result["media_asset_id"])
                for key in ("source_listing_id", "property_id"):
                    if result[key] is not None:
                        result[key] = str(result[key])
                if result["operation"] in ("ingest_source", "upload_object"):
                    cursor.execute(
                        "UPDATE media_assets SET status = 'uploading', updated_at = NOW() "
                        "WHERE id = %s AND status IN ('source_pending', 'upload_pending', 'retry_wait', 'uploading')",
                        (result["media_asset_id"],),
                    )
                elif result["operation"] == "verify_object":
                    cursor.execute(
                        "UPDATE media_assets SET status = 'verify_pending', updated_at = NOW() "
                        "WHERE id = %s AND status IN ('uploading', 'verify_pending', 'retry_wait')",
                        (result["media_asset_id"],),
                    )
                return result

    return _with_connection(connection, run)


def renew_media_sync_lease(
    job_id: str, *, worker_id: str, lease_seconds: int = 180, connection=None,
) -> bool:
    normalized_id = _uuid(job_id, "job_id")
    worker = _worker(worker_id)
    lease = max(30, min(int(lease_seconds), 3600))

    def run(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE media_sync_jobs
                    SET lease_until = clock_timestamp() + (%s * INTERVAL '1 second'),
                        updated_at = NOW()
                    WHERE id = %s AND status = 'leased'
                      AND lease_owner = %s AND lease_until > clock_timestamp()
                    RETURNING id
                    """,
                    (lease, normalized_id, worker),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, run)


def complete_media_sync_job(
    job_id: str, *, worker_id: str, storage_provider: str,
    storage_key: str, size_bytes: int, checksum_sha256: str,
    mime_type: str | None = None, result: dict | None = None, connection=None,
) -> bool:
    normalized_id = _uuid(job_id, "job_id")
    worker = _worker(worker_id)
    if not storage_provider or len(storage_provider) > 32:
        raise ValueError("storage_provider is required")
    if (
        not storage_key or len(storage_key) > 1024 or storage_key.startswith("/")
        or any(part in {"", ".", ".."} for part in storage_key.split("/"))
        or "\\" in storage_key
    ):
        raise ValueError("storage_key must be a safe relative key")
    if size_bytes <= 0 or not _SHA256_RE.fullmatch(checksum_sha256 or ""):
        raise ValueError("verified size and SHA-256 are required")
    encoded_result = json.dumps(result or {}, ensure_ascii=False)
    if len(encoded_result.encode("utf-8")) > 16_384:
        raise ValueError("result is too large")

    def run(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT media_asset_id, operation
                    FROM media_sync_jobs
                    WHERE id = %s AND status = 'leased'
                      AND lease_owner = %s AND lease_until > clock_timestamp()
                    FOR UPDATE
                    """,
                    (normalized_id, worker),
                )
                row = cursor.fetchone()
                if row is None or row[1] not in {"ingest_source", "upload_object", "verify_object"}:
                    return False
                asset_id = row[0]
                # Re-check the wall-clock lease at the durable state transition.
                # The row lock serializes reclaimers; this predicate also prevents
                # a lease that expires during the transaction from being accepted.
                cursor.execute(
                    """
                    UPDATE media_sync_jobs
                    SET status = 'succeeded', result = %s::jsonb,
                        lease_owner = NULL, lease_until = NULL,
                        completed_at = NOW(), updated_at = NOW(), last_error = NULL
                    WHERE id = %s AND status = 'leased' AND lease_owner = %s
                      AND lease_until > clock_timestamp()
                    RETURNING id
                    """,
                    (encoded_result, normalized_id, worker),
                )
                completed = cursor.fetchone() is not None
                if not completed:
                    return False
                cursor.execute(
                    """
                    UPDATE media_assets
                    SET storage_provider = %s, storage_key = %s,
                        mime_type = COALESCE(%s, mime_type),
                        size_bytes = %s, checksum_sha256 = %s,
                        status = 'ready', last_error = NULL,
                        ready_at = NOW(), updated_at = NOW()
                    WHERE id = %s
                    """,
                    (storage_provider, storage_key, mime_type, size_bytes, checksum_sha256, asset_id),
                )
                if completed:
                    cursor.execute(
                        """
                        INSERT INTO property_media (
                            id, property_id, source_listing_id, storage_provider,
                            storage_key, mime_type, size_bytes, checksum_sha256,
                            sort_order, status
                        )
                        SELECT gen_random_uuid(), property_id, source_listing_id,
                               storage_provider, storage_key, mime_type, size_bytes,
                               checksum_sha256, sort_order, 'ready'
                        FROM media_assets
                        WHERE id = %s AND property_id IS NOT NULL AND status = 'ready'
                        ON CONFLICT (property_id, checksum_sha256)
                        DO UPDATE SET sort_order = EXCLUDED.sort_order
                        """,
                        (asset_id,),
                    )
                return completed

    return _with_connection(connection, run)


def retry_media_sync_job(
    job_id: str, error: str, *, worker_id: str,
    max_attempts: int = 8, connection=None,
) -> str | None:
    normalized_id = _uuid(job_id, "job_id")
    worker = _worker(worker_id)
    attempts_limit = max(1, min(int(max_attempts), 20))
    safe_error = str(error or "Media sync failed")[:1000]

    def run(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT media_asset_id, attempts, max_attempts, operation
                    FROM media_sync_jobs
                    WHERE id = %s AND status = 'leased'
                      AND lease_owner = %s AND lease_until > clock_timestamp()
                    FOR UPDATE
                    """,
                    (normalized_id, worker),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                asset_id, attempts, stored_limit, operation = row
                limit = min(stored_limit, attempts_limit)
                terminal = attempts >= limit
                next_status = "dead_letter" if terminal else "retry_wait"
                deterministic_delay = retry_delay_seconds(max(1, attempts), base=2, cap=900)
                delay = min(900.0, deterministic_delay * random.uniform(0.8, 1.2))
                cursor.execute(
                    """
                    UPDATE media_sync_jobs
                    SET status = %s,
                        next_attempt_at = clock_timestamp() + (%s * INTERVAL '1 second'),
                        lease_owner = NULL, lease_until = NULL,
                        last_error = %s, updated_at = NOW(),
                        completed_at = CASE WHEN %s THEN NOW() ELSE NULL END
                    WHERE id = %s
                    """,
                    (next_status, delay, safe_error, terminal, normalized_id),
                )
                asset_status = "failed_permanent" if terminal else "retry_wait"
                cursor.execute(
                    """
                    UPDATE media_assets
                    SET status = %s, last_error = %s, updated_at = NOW()
                    WHERE id = %s AND status <> 'ready'
                    """,
                    (asset_status, safe_error, asset_id),
                )
                return next_status

    return _with_connection(connection, run)


def defer_media_sync_job(
    job_id: str, reason: str, *, worker_id: str,
    delay_seconds: int = 300, connection=None,
) -> str | None:
    """Release a job without consuming an attempt when runtime credentials are rejected."""
    normalized_id = _uuid(job_id, "job_id")
    worker = _worker(worker_id)
    delay = max(60, min(int(delay_seconds), 3600))
    safe_reason = str(reason or "Media runtime configuration rejected")[:1000]

    def run(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT media_asset_id
                    FROM media_sync_jobs
                    WHERE id = %s AND status = 'leased'
                      AND lease_owner = %s AND lease_until > clock_timestamp()
                    FOR UPDATE
                    """,
                    (normalized_id, worker),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                asset_id = row[0]
                cursor.execute(
                    """
                    UPDATE media_sync_jobs
                    SET status = 'retry_wait',
                        attempts = GREATEST(attempts - 1, 0),
                        next_attempt_at = clock_timestamp() + (%s * INTERVAL '1 second'),
                        lease_owner = NULL, lease_until = NULL,
                        last_error = %s, updated_at = NOW(), completed_at = NULL
                    WHERE id = %s AND status = 'leased' AND lease_owner = %s
                    RETURNING id
                    """,
                    (delay, safe_reason, normalized_id, worker),
                )
                if cursor.fetchone() is None:
                    return None
                cursor.execute(
                    """
                    UPDATE media_assets
                    SET status = 'retry_wait', last_error = %s, updated_at = NOW()
                    WHERE id = %s AND status <> 'ready'
                    """,
                    (safe_reason, asset_id),
                )
                return "retry_wait"

    return _with_connection(connection, run)



def fail_direct_media_upload(
    asset_id: str, *, error_category: str, connection=None,
) -> bool:
    """Terminally fail a local upload intent so draft reconciliation can use Telegram fallback."""
    normalized_asset = _uuid(asset_id, "asset_id")
    category = str(error_category or "").strip()
    if not re.fullmatch(r"[a-z0-9_.-]{1,64}", category):
        raise ValueError("error_category is invalid")

    def run(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT source_platform, status, draft_id
                    FROM media_assets
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (normalized_asset,),
                )
                asset = cursor.fetchone()
                if asset is None or asset[0] not in {"avito", "cian"}:
                    return False
                if asset[1] == "ready":
                    return False
                draft_id = str(asset[2]) if asset[2] else None
                cursor.execute(
                    """
                    UPDATE media_sync_jobs
                    SET status = 'dead_letter',
                        lease_owner = NULL, lease_until = NULL,
                        completed_at = NOW(), updated_at = NOW(),
                        last_error = %s
                    WHERE media_asset_id = %s
                      AND operation = 'upload_object'
                      AND status <> 'succeeded'
                    """,
                    (category, normalized_asset),
                )
                cursor.execute(
                    """
                    UPDATE media_assets
                    SET status = 'failed_permanent', updated_at = NOW()
                    WHERE id = %s AND status <> 'ready'
                    """,
                    (normalized_asset,),
                )
                # Queue the Telegram file_id fallback in the same transaction
                # as the terminal local failure. The draft already stores these
                # IDs before the Worker begins background uploads.
                if draft_id:
                    cursor.execute(
                        """
                        SELECT payload->'telegram_photo_file_ids',
                               payload->>'property_id', payload->>'source_listing_id'
                        FROM listing_drafts
                        WHERE id::text = %s
                        """,
                        (draft_id,),
                    )
                    draft_row = cursor.fetchone()
                    file_ids = draft_row[0] if draft_row else None
                    property_id = draft_row[1] if draft_row else None
                    source_listing_id = draft_row[2] if draft_row else None
                    if isinstance(file_ids, str):
                        try:
                            file_ids = json.loads(file_ids)
                        except (TypeError, ValueError):
                            file_ids = None
                    if isinstance(file_ids, list):
                        items = [
                            {"file_id": file_id, "sort_order": index}
                            for index, file_id in enumerate(file_ids[:10])
                            if isinstance(file_id, str) and file_id.strip()
                        ]
                        if items:
                            enqueue_media_assets(items, draft_id=draft_id, connection=db)
                    if property_id:
                        link_draft_media_to_property(
                            draft_id, str(property_id),
                            source_listing_id=str(source_listing_id) if source_listing_id else None,
                            connection=db,
                        )
                return True

    return _with_connection(connection, run)



def get_media_asset(asset_id: str, *, connection=None) -> dict | None:
    normalized_id = _uuid(asset_id, "asset_id")

    def run(db):
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, source_platform, source_ref_key, source_listing_id,
                       property_id, draft_id, media_version, mime_type, size_bytes,
                       checksum_sha256, storage_provider, storage_key, status,
                       last_error, created_at, updated_at, ready_at, sort_order
                FROM media_assets WHERE id = %s
                """,
                (normalized_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            keys = (
                "id", "source_platform", "source_ref_key", "source_listing_id",
                "property_id", "draft_id", "media_version", "mime_type", "size_bytes",
                "checksum_sha256", "storage_provider", "storage_key", "status",
                "last_error", "created_at", "updated_at", "ready_at", "sort_order",
            )
            result = dict(zip(keys, row))
            result["id"] = str(result["id"])
            for key in ("source_listing_id", "property_id"):
                if result[key] is not None:
                    result[key] = str(result[key])
            return result

    return _with_connection(connection, run)



def get_local_media_assets_for_worker_job(
    worker_job_id: str, *, connection=None,
) -> list[dict]:
    """Recover registered local upload intents after a Worker response was lost."""
    job_ref = str(worker_job_id or "").strip()
    if not _REF_KEY_RE.fullmatch(job_ref):
        raise ValueError("worker_job_id is invalid")

    def run(db):
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, source_platform, source_reference, draft_id,
                       media_version, mime_type, size_bytes, checksum_sha256,
                       sort_order, status
                FROM media_assets
                WHERE source_platform IN ('avito', 'cian')
                  AND source_reference->>'kind' = 'local_worker_upload'
                  AND source_reference->>'worker_job_id' = %s
                ORDER BY sort_order, id
                """,
                (job_ref,),
            )
            rows = cursor.fetchall()
            results = []
            for row in rows:
                source_reference = row[2] if isinstance(row[2], dict) else {}
                if isinstance(row[2], str):
                    try:
                        source_reference = json.loads(row[2])
                    except (TypeError, ValueError):
                        source_reference = {}
                results.append({
                    "id": str(row[0]),
                    "source_platform": row[1],
                    "photo_index": source_reference.get("photo_index"),
                    "draft_id": row[3],
                    "media_version": row[4],
                    "mime_type": row[5],
                    "size_bytes": row[6],
                    "checksum_sha256": row[7],
                    "sort_order": row[8],
                    "status": row[9],
                })
            return results

    return _with_connection(connection, run)



def complete_direct_media_upload(
    asset_id: str, *, storage_provider: str, storage_key: str,
    size_bytes: int, checksum_sha256: str, mime_type: str, connection=None,
) -> bool:
    """Atomically mark a verified direct Worker upload READY and close its queue job.

    The caller must verify the object with the configured storage provider first.
    This transaction independently fences the source/version/key/metadata and is
    idempotent for an identical already-READY asset.
    """
    normalized_asset = _uuid(asset_id, "asset_id")
    extensions = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
    if mime_type not in extensions:
        raise ValueError("mime_type is unsupported")
    if storage_provider != "cloudru":
        raise ValueError("storage_provider is unsupported")
    if size_bytes <= 0 or not _SHA256_RE.fullmatch(checksum_sha256 or ""):
        raise ValueError("verified size and SHA-256 are required")

    def run(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT source_platform, media_version, status, mime_type,
                           size_bytes, checksum_sha256, storage_provider, storage_key,
                           property_id, source_listing_id, sort_order
                    FROM media_assets
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (normalized_asset,),
                )
                asset = cursor.fetchone()
                if asset is None or asset[0] not in {"avito", "cian"}:
                    return False
                (
                    source_platform, version, status, expected_mime, expected_size,
                    expected_checksum, current_provider, current_key, property_id,
                    source_listing_id, sort_order,
                ) = asset
                extension = extensions[expected_mime] if expected_mime in extensions else None
                expected_key = (
                    f"media/{normalized_asset}/v{version}/original.{extension}"
                    if extension else None
                )
                if (
                    expected_key != storage_key
                    or expected_mime != mime_type
                    or expected_size != size_bytes
                    or expected_checksum != checksum_sha256
                ):
                    return False
                if status == "ready":
                    return (
                        current_provider == storage_provider
                        and current_key == storage_key
                    )
                if status not in {"upload_pending", "uploading", "retry_wait"}:
                    return False

                cursor.execute(
                    """
                    SELECT id, status
                    FROM media_sync_jobs
                    WHERE media_asset_id = %s AND operation = 'upload_object'
                    ORDER BY created_at DESC, id
                    LIMIT 1
                    FOR UPDATE
                    """,
                    (normalized_asset,),
                )
                job = cursor.fetchone()
                if job is None or job[1] not in {"pending", "retry_wait"}:
                    return False
                cursor.execute(
                    """
                    UPDATE media_sync_jobs
                    SET status = 'succeeded',
                        result = '{"verified":true,"direct_upload":true}'::jsonb,
                        lease_owner = NULL, lease_until = NULL,
                        completed_at = NOW(), updated_at = NOW(), last_error = NULL
                    WHERE id = %s AND status IN ('pending', 'retry_wait')
                    RETURNING id
                    """,
                    (job[0],),
                )
                if cursor.fetchone() is None:
                    return False
                cursor.execute(
                    """
                    UPDATE media_assets
                    SET storage_provider = %s, storage_key = %s,
                        status = 'ready', last_error = NULL,
                        ready_at = NOW(), updated_at = NOW()
                    WHERE id = %s
                    """,
                    (storage_provider, storage_key, normalized_asset),
                )
                if property_id is not None:
                    cursor.execute(
                        """
                        INSERT INTO property_media (
                            id, property_id, source_listing_id, storage_provider,
                            storage_key, mime_type, size_bytes, checksum_sha256,
                            sort_order, status
                        )
                        VALUES (
                            gen_random_uuid(), %s, %s, %s, %s, %s, %s, %s, %s, 'ready'
                        )
                        ON CONFLICT (property_id, checksum_sha256)
                        DO UPDATE SET sort_order = EXCLUDED.sort_order
                        """,
                        (
                            property_id, source_listing_id, storage_provider,
                            storage_key, mime_type, size_bytes, checksum_sha256,
                            sort_order,
                        ),
                    )
                return True

    return _with_connection(connection, run)


def attach_ready_media_to_property(
    asset_id: str, property_id: str, *, sort_order: int = 0, connection=None,
) -> str | None:
    normalized_asset = _uuid(asset_id, "asset_id")
    normalized_property = _uuid(property_id, "property_id")
    order = max(0, min(int(sort_order), 10000))

    def run(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO property_media (
                        id, property_id, source_listing_id, storage_provider,
                        storage_key, mime_type, size_bytes, checksum_sha256,
                        sort_order, status
                    )
                    SELECT gen_random_uuid(), %s, source_listing_id,
                           storage_provider, storage_key, mime_type, size_bytes,
                           checksum_sha256, %s, 'ready'
                    FROM media_assets
                    WHERE id = %s AND status = 'ready'
                      AND storage_provider IS NOT NULL AND storage_key IS NOT NULL
                    ON CONFLICT (property_id, checksum_sha256)
                    DO UPDATE SET sort_order = EXCLUDED.sort_order
                    RETURNING id
                    """,
                    (normalized_property, order, normalized_asset),
                )
                row = cursor.fetchone()
                return str(row[0]) if row else None

    return _with_connection(connection, run)


def enqueue_media_assets(
    assets: list[dict], *, draft_id: str | None = None, connection=None,
) -> list[dict]:
    """Batch-register Telegram media references in two SQL statements per draft."""
    if not isinstance(assets, list) or len(assets) > 10:
        raise ValueError("assets must be a list of at most 10 media references")
    draft_scope = str(draft_id or "").strip()[:128] or None
    normalized_by_key = {}
    for item in assets:
        if not isinstance(item, dict):
            raise ValueError("each media reference must be an object")
        file_id = str(item.get("file_id") or "").strip()
        if not file_id or len(file_id) > 1024:
            raise ValueError("Telegram file_id is missing or invalid")
        digest = hashlib.sha256(f"{draft_scope or ''}\0{file_id}".encode("utf-8")).hexdigest()
        normalized_by_key.setdefault(digest, {
            "source_ref_key": digest,
            "source_reference": json.dumps(
                {"kind": "telegram_file_id", "file_id": file_id},
                ensure_ascii=False,
            ),
            "mime_type": item.get("mime_type") or "image/jpeg",
            "size_bytes": item.get("size_bytes"),
            "sort_order": max(0, min(int(item.get("sort_order", 0)), 10000)),
        })
    normalized = list(normalized_by_key.values())
    if not normalized:
        return []

    def run(db):
        selected = normalized
        with db.transaction():
            with db.cursor() as cursor:
                if draft_scope:
                    cursor.execute(
                        """
                        SELECT DISTINCT sort_order
                        FROM media_assets
                        WHERE draft_id = %s
                          AND source_platform IN ('avito', 'cian')
                          AND status <> 'failed_permanent'
                        """,
                        (draft_scope,),
                    )
                    local_slots = {int(row[0]) for row in cursor.fetchall()}
                    selected = [
                        item for item in selected
                        if item["sort_order"] not in local_slots
                    ]
                if not selected:
                    return []
                asset_values = []
                asset_params = []
                for item in selected:
                    asset_values.append("(%s, 'telegram', %s, %s::jsonb, %s, 1, %s, %s, %s, 'source_pending')")
                    asset_params.extend([
                        str(uuid4()), item["source_ref_key"], item["source_reference"],
                        draft_scope, item["mime_type"], item["size_bytes"],
                        item["sort_order"],
                    ])
                cursor.execute(
                    f"""
                    INSERT INTO media_assets (
                        id, source_platform, source_ref_key, source_reference,
                        draft_id, media_version, mime_type, size_bytes, sort_order, status
                    )
                    VALUES {", ".join(asset_values)}
                    ON CONFLICT (source_platform, source_ref_key, media_version)
                    DO UPDATE SET
                        draft_id = COALESCE(media_assets.draft_id, EXCLUDED.draft_id),
                        updated_at = media_assets.updated_at
                    RETURNING id, source_ref_key, status
                    """,
                    tuple(asset_params),
                )
                returned = cursor.fetchall()
                by_key = {
                    str(source_key): {"asset_id": str(asset_id), "status": status}
                    for asset_id, source_key, status in returned
                }
                job_values = []
                job_params = []
                results = []
                for item in selected:
                    row = by_key[item["source_ref_key"]]
                    status = row["status"]
                    results.append({
                        "asset_id": row["asset_id"],
                        "status": status,
                        "queued": status != "ready",
                    })
                    if status != "ready":
                        job_values.append("(%s, %s, 'ingest_source', %s)")
                        job_params.extend([
                            str(uuid4()), row["asset_id"],
                            media_idempotency_key(row["asset_id"], "ingest_source", 1),
                        ])
                if job_values:
                    cursor.execute(
                        f"""
                        INSERT INTO media_sync_jobs (
                            id, media_asset_id, operation, idempotency_key
                        )
                        VALUES {", ".join(job_values)}
                        ON CONFLICT (idempotency_key) DO NOTHING
                        """,
                        tuple(job_params),
                    )
                return results

    return _with_connection(connection, run)


def link_draft_media_to_property(
    draft_id: str, property_id: str, *, source_listing_id: str | None = None,
    connection=None,
) -> int:
    """Link draft media to its catalog property; ready assets enter property_media."""
    draft = str(draft_id or "").strip()
    if not draft or len(draft) > 128:
        raise ValueError("draft_id is required")
    property_ref = _uuid(property_id, "property_id")
    listing_ref = _uuid(source_listing_id, "source_listing_id") if source_listing_id else None

    def run(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE media_assets
                    SET property_id = %s,
                        source_listing_id = COALESCE(%s, source_listing_id),
                        updated_at = NOW()
                    WHERE draft_id = %s AND (property_id IS NULL OR property_id = %s)
                    RETURNING id
                    """,
                    (property_ref, listing_ref, draft, property_ref),
                )
                linked = cursor.fetchall()
                if not linked:
                    return 0
                cursor.execute(
                    """
                    INSERT INTO property_media (
                        id, property_id, source_listing_id, storage_provider,
                        storage_key, mime_type, size_bytes, checksum_sha256,
                        sort_order, status
                    )
                    SELECT gen_random_uuid(), asset.property_id, asset.source_listing_id,
                           asset.storage_provider, asset.storage_key, asset.mime_type,
                           asset.size_bytes, asset.checksum_sha256, asset.sort_order, 'ready'
                    FROM media_assets AS asset
                    WHERE asset.draft_id = %s AND asset.property_id = %s
                      AND asset.status = 'ready'
                    ON CONFLICT (property_id, checksum_sha256)
                    DO UPDATE SET sort_order = EXCLUDED.sort_order
                    """,
                    (draft, property_ref),
                )
                return len(linked)

    return _with_connection(connection, run)


def reconcile_telegram_draft_media(*, limit: int = 100, connection=None) -> int:
    """Recover media queue entries from durable Telegram draft file IDs.

    This closes the crash window between Telegram metadata persistence and the
    first enqueue attempt. Reconciliation is idempotent and never downloads files.
    """
    safe_limit = max(1, min(int(limit), 500))

    def run(db):
        # The initial SELECT starts an implicit psycopg transaction. Keep the
        # scan and all nested enqueue/link savepoints inside one explicit outer
        # transaction so closing an owned connection cannot roll them back.
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, payload->'telegram_photo_file_ids',
                           payload->>'property_id', payload->>'source_listing_id'
                    FROM listing_drafts
                WHERE platform = 'telegram'
                  AND jsonb_typeof(payload->'telegram_photo_file_ids') = 'array'
                  AND jsonb_array_length(payload->'telegram_photo_file_ids') > 0
                  AND (
                      (
                          NOT EXISTS (
                              SELECT 1 FROM media_assets AS existing_asset
                              WHERE existing_asset.source_platform = 'telegram'
                                AND existing_asset.draft_id = listing_drafts.id::text
                          )
                          AND NOT EXISTS (
                              SELECT 1
                              FROM media_assets AS local_asset
                              WHERE local_asset.draft_id = listing_drafts.id::text
                                AND local_asset.source_platform IN ('avito', 'cian')
                                AND local_asset.status <> 'failed_permanent'
                              GROUP BY local_asset.draft_id
                              HAVING COUNT(DISTINCT local_asset.sort_order)
                                  >= jsonb_array_length(listing_drafts.payload->'telegram_photo_file_ids')
                          )
                      )
                      OR (
                          payload->>'property_id' IS NOT NULL
                          AND (
                              EXISTS (
                                  SELECT 1 FROM media_assets AS unlinked_asset
                                  WHERE unlinked_asset.source_platform = 'telegram'
                                    AND unlinked_asset.draft_id = listing_drafts.id::text
                                    AND unlinked_asset.property_id IS NULL
                              )
                              OR EXISTS (
                                  SELECT 1 FROM media_assets AS unlinked_local_asset
                                  WHERE unlinked_local_asset.source_platform IN ('avito', 'cian')
                                    AND unlinked_local_asset.draft_id = listing_drafts.id::text
                                    AND unlinked_local_asset.property_id IS NULL
                              )
                          )
                      )
                  )
                ORDER BY updated_at DESC, id
                LIMIT %s
                    """,
                    (safe_limit,),
                )
                drafts = cursor.fetchall()
            queued = 0
            for draft_id, file_ids, property_id, source_listing_id in drafts:
                if isinstance(file_ids, str):
                    try:
                        file_ids = json.loads(file_ids)
                    except (TypeError, ValueError):
                        continue
                if not isinstance(file_ids, list):
                    continue
                items = [
                    {"file_id": file_id, "sort_order": index}
                    for index, file_id in enumerate(file_ids[:10])
                    if isinstance(file_id, str) and file_id.strip()
                ]
                if items:
                    queued += sum(
                        1 for item in enqueue_media_assets(
                            items, draft_id=str(draft_id), connection=db,
                        ) if item.get("queued")
                    )
                    if property_id:
                        link_draft_media_to_property(
                            str(draft_id), str(property_id),
                            source_listing_id=str(source_listing_id) if source_listing_id else None,
                            connection=db,
                        )
            return queued

    return _with_connection(connection, run)
