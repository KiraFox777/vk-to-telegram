"""PostgreSQL-backed idempotent job repository for the internal team bot.

This module is optional and never connects to the database on import.
"""
from __future__ import annotations

import json
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from database import connect
from team_access import PLATFORMS, require_privileged


class JobRepositoryError(RuntimeError):
    """A job could not be safely created or transitioned."""


def _positive_numeric_id(value, field: str) -> str:
    normalized = str(value or "").strip()
    if not normalized.isdigit() or int(normalized) <= 0:
        raise ValueError(f"{field} must be a positive numeric ID")
    return normalized


def _validate_source_url(value: str) -> str:
    url = str(value or "").strip()
    parsed = urlsplit(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("source_url must be an absolute HTTPS URL")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("source_url contains an invalid port") from exc
    if port not in (None, 443):
        raise ValueError("source_url must not use a non-standard port")
    if parsed.username or parsed.password:
        raise ValueError("source_url must not contain credentials")
    host = (parsed.hostname or "").lower().rstrip(".")
    allowed_domains = ("avito.ru", "cian.ru")
    if not any(host == domain or host.endswith("." + domain) for domain in allowed_domains):
        raise ValueError("source_url host is not a supported listing platform")
    return url


def _worker_id(value: str) -> str:
    worker = str(value or "").strip()
    if not worker or len(worker) > 128:
        raise ValueError("worker_id must be a non-empty string up to 128 characters")
    return worker


def _with_connection(connection, operation):
    own_connection = connection is None
    db = connection or connect()
    try:
        return operation(db)
    finally:
        if own_connection:
            db.close()


def enqueue_job(
    *,
    user_id: int,
    source_platform: str,
    sender_platform_user_id: str | int,
    destination_platform: str,
    destination_peer_id: str | int,
    source_url: str,
    source: str | None = None,
    original_message_id: str | int | None = None,
    external_event_key: str | None = None,
    connection=None,
    return_created: bool = False,
) -> str | tuple[str, bool]:
    """Return the stable job ID, optionally paired with whether this insert won."""
    source_platform = str(source_platform or "").strip().lower()
    destination_platform = str(destination_platform or "").strip().lower()
    if source_platform not in PLATFORMS or destination_platform not in PLATFORMS:
        raise ValueError("source and destination platforms must be telegram or vk")
    sender_id = _positive_numeric_id(sender_platform_user_id, "sender_platform_user_id")
    peer_id = _positive_numeric_id(destination_peer_id, "destination_peer_id")
    url = _validate_source_url(source_url)
    if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
        raise ValueError("user_id must be a positive internal user ID")
    event_key = str(external_event_key).strip() if external_event_key is not None else None
    if event_key == "":
        raise ValueError("external_event_key must not be empty")
    message_id = str(original_message_id).strip() if original_message_id is not None else None
    source_value = str(source).strip().lower() if source is not None else None
    job_id = uuid4()

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO jobs (
                        id, user_id, source_platform, sender_platform_user_id,
                        destination_platform, destination_peer_id, original_message_id,
                        external_event_key, source_url, source, status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending')
                    ON CONFLICT (source_platform, external_event_key)
                        WHERE external_event_key IS NOT NULL
                    DO NOTHING
                    RETURNING id
                    """,
                    (
                        job_id, user_id, source_platform, sender_id,
                        destination_platform, peer_id, message_id,
                        event_key, url, source_value,
                    ),
                )
                inserted = cursor.fetchone()
                if inserted:
                    return str(inserted[0]), True
                if event_key is None:
                    raise JobRepositoryError("Job insert did not return an ID")
                cursor.execute(
                    """
                    SELECT id FROM jobs
                    WHERE source_platform = %s AND external_event_key = %s
                    """,
                    (source_platform, event_key),
                )
                existing = cursor.fetchone()
                if not existing:
                    raise JobRepositoryError("Duplicate event was detected but its job is missing")
                return str(existing[0]), False

    result = _with_connection(connection, operation)
    return result if return_created else result[0]


def claim_next_job(
    *,
    worker_id: str,
    lease_seconds: int = 180,
    max_attempts: int = 3,
    connection=None,
):
    """Atomically claim eligible work and terminate exhausted lease recoveries."""
    worker = _worker_id(worker_id)
    lease = max(30, min(int(lease_seconds), 3600))
    attempts_limit = max(1, min(int(max_attempts), 10))

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                # A claim request can commit in PostgreSQL while its HTTP response
                # is lost. Serialize claims per worker, then return its active job
                # before selecting another one so the client retry is idempotent.
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(193710, hashtext(%s))",
                    (worker,),
                )
                cursor.execute(
                    """
                    SELECT
                        id, user_id, source_platform, sender_platform_user_id,
                        destination_platform, destination_peer_id, original_message_id,
                        external_event_key, source_url, source, status, attempts,
                        result, lease_owner
                    FROM jobs
                    WHERE status = 'processing'
                      AND lease_owner = %s
                      AND lease_until > clock_timestamp()
                    ORDER BY updated_at DESC, id
                    LIMIT 1
                    FOR UPDATE
                    """,
                    (worker,),
                )
                row = cursor.fetchone()
                if row is not None:
                    keys = (
                        "id", "user_id", "source_platform", "sender_platform_user_id",
                        "destination_platform", "destination_peer_id", "original_message_id",
                        "external_event_key", "source_url", "source", "status", "attempts",
                        "result", "lease_owner",
                    )
                    result = dict(zip(keys, row))
                    result["id"] = str(result["id"])
                    return result

                cursor.execute(
                    """
                    UPDATE jobs
                    SET status = 'unknown',
                        error = COALESCE(error, 'Delivery result unknown after worker lease expired'),
                        lease_until = NULL, lease_owner = NULL,
                        completed_at = NOW(), updated_at = NOW()
                    WHERE status = 'sending' AND (lease_until IS NULL OR lease_until <= clock_timestamp())
                    """
                )
                cursor.execute(
                    """
                    UPDATE jobs
                    SET status = 'error',
                        error = LEFT(
                            CONCAT_WS(
                                '; ',
                                NULLIF(error, ''),
                                'Maximum attempts reached (' || %s::text
                                    || '); moved to terminal error'
                            ),
                            1000
                        ),
                        lease_until = NULL, lease_owner = NULL,
                        completed_at = NOW(), updated_at = NOW()
                    WHERE attempts >= %s
                      AND (
                          status = 'pending'
                          OR (status = 'processing' AND (lease_until IS NULL OR lease_until <= clock_timestamp()))
                      )
                    """,
                    (attempts_limit, attempts_limit),
                )
                cursor.execute(
                    """
                    WITH candidate AS (
                        SELECT id
                        FROM jobs
                        WHERE attempts < %s
                          AND (
                              status = 'pending'
                              OR (status = 'processing' AND (lease_until IS NULL OR lease_until <= clock_timestamp()))
                          )
                        ORDER BY created_at, id
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    )
                    UPDATE jobs AS job
                    SET status = 'processing',
                        attempts = job.attempts + 1,
                        lease_until = clock_timestamp() + (%s * INTERVAL '1 second'),
                        lease_owner = %s,
                        updated_at = NOW()
                    FROM candidate
                    WHERE job.id = candidate.id
                    RETURNING
                        job.id, job.user_id, job.source_platform,
                        job.sender_platform_user_id, job.destination_platform,
                        job.destination_peer_id, job.original_message_id,
                        job.external_event_key, job.source_url, job.source,
                        job.status, job.attempts, job.result, job.lease_owner
                    """,
                    (attempts_limit, lease, worker),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                keys = (
                    "id", "user_id", "source_platform", "sender_platform_user_id",
                    "destination_platform", "destination_peer_id", "original_message_id",
                    "external_event_key", "source_url", "source", "status", "attempts",
                    "result", "lease_owner",
                )
                result = dict(zip(keys, row))
                result["id"] = str(result["id"])
                return result

    return _with_connection(connection, operation)


def renew_job_lease(
    job_id: str, *, worker_id: str, lease_seconds: int = 180, connection=None
) -> bool:
    worker = _worker_id(worker_id)
    lease = max(30, min(int(lease_seconds), 3600))

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE jobs
                    SET lease_until = clock_timestamp() + (%s * INTERVAL '1 second'),
                        updated_at = NOW()
                    WHERE id = %s AND status IN ('processing', 'sending') AND lease_owner = %s
                      AND lease_until > clock_timestamp()
                    RETURNING id
                    """,
                    (lease, job_id, worker),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


def mark_job_sending(
    job_id: str, result: dict, *, worker_id: str,
    lease_seconds: int = 120, connection=None,
) -> bool:
    worker = _worker_id(worker_id)
    lease = max(30, min(int(lease_seconds), 900))
    safe_result = dict(result or {})
    photos = safe_result.pop("photos", None)
    if isinstance(photos, list):
        safe_result["photos_count"] = len(photos)
    encoded = json.dumps(safe_result, ensure_ascii=False)

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE jobs
                    SET status = 'sending', result = %s::jsonb,
                        lease_until = clock_timestamp() + (%s * INTERVAL '1 second'),
                        updated_at = NOW()
                    WHERE id = %s AND status = 'processing'
                      AND lease_owner = %s AND lease_until > clock_timestamp()
                    RETURNING id
                    """,
                    (encoded, lease, job_id, worker),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


def complete_job(job_id: str, *, worker_id: str, connection=None) -> bool:
    worker = _worker_id(worker_id)

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE jobs
                    SET status = 'done', lease_until = NULL, lease_owner = NULL,
                        completed_at = NOW(), updated_at = NOW(), error = NULL
                    WHERE id = %s AND status = 'sending' AND lease_owner = %s
                      AND lease_until > clock_timestamp()
                    RETURNING id
                    """,
                    (job_id, worker),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


def fail_job(
    job_id: str,
    error: str,
    *,
    worker_id: str,
    delivery_rejected: bool = False,
    connection=None,
) -> bool:
    """Mark a definitive failure; sending jobs require confirmed external rejection."""
    worker = _worker_id(worker_id)
    allowed_statuses = "('processing', 'sending')" if delivery_rejected else "('processing')"

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    f"""
                    UPDATE jobs
                    SET status = 'error', error = %s,
                        lease_until = NULL, lease_owner = NULL,
                        updated_at = NOW(), completed_at = NOW()
                    WHERE id = %s AND status IN {allowed_statuses} AND lease_owner = %s
                      AND lease_until > clock_timestamp()
                    RETURNING id
                    """,
                    (str(error or "Unknown error")[:1000], job_id, worker),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


def retry_job(
    job_id: str, error: str, *, worker_id: str,
    max_attempts: int = 3, delivery_rejected: bool = False, connection=None,
) -> str | None:
    """Retry parser/worker failures only before delivery starts; never retry sending."""
    worker = _worker_id(worker_id)
    attempts_limit = max(1, min(int(max_attempts), 10))

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE jobs
                    SET status = CASE WHEN attempts >= %s THEN 'error' ELSE 'pending' END,
                        error = %s, lease_until = NULL, lease_owner = NULL,
                        updated_at = NOW(),
                        completed_at = CASE WHEN attempts >= %s THEN NOW() ELSE NULL END
                    WHERE id = %s
                      AND status = %s AND lease_owner = %s
                      AND lease_until > clock_timestamp()
                    RETURNING status
                    """,
                    (
                        attempts_limit, str(error or "Worker error")[:1000],
                        attempts_limit, job_id,
                        "sending" if delivery_rejected else "processing",
                        worker,
                    ),
                )
                row = cursor.fetchone()
                return row[0] if row else None

    return _with_connection(connection, operation)


def mark_job_unknown(job_id: str, error: str, *, worker_id: str, connection=None) -> bool:
    """Record ambiguous external delivery; unknown jobs are never auto-claimed."""
    worker = _worker_id(worker_id)

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE jobs
                    SET status = 'unknown', error = %s,
                        lease_until = NULL, lease_owner = NULL,
                        completed_at = NOW(), updated_at = NOW()
                    WHERE id = %s AND status = 'sending' AND lease_owner = %s
                    RETURNING id
                    """,
                    (str(error or "Delivery result unknown")[:1000], job_id, worker),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


def mark_expired_sending_unknown(*, connection=None) -> int:
    """Mark ambiguous sends unknown after their lease expires; never auto-resend them."""
    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE jobs
                    SET status = 'unknown',
                        error = COALESCE(error, 'Delivery result unknown after worker lease expired'),
                        lease_until = NULL, lease_owner = NULL,
                        completed_at = NOW(), updated_at = NOW()
                    WHERE status = 'sending' AND (lease_until IS NULL OR lease_until <= clock_timestamp())
                    """
                )
                return cursor.rowcount

    return _with_connection(connection, operation)



def get_job(job_id: str, *, connection=None):
    """Return a job snapshot for internal worker/status APIs."""
    def operation(db):
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, user_id, source_platform, sender_platform_user_id,
                       destination_platform, destination_peer_id, original_message_id,
                       external_event_key, source_url, source, status, attempts,
                       lease_until, lease_owner, result, error, created_at,
                       updated_at, completed_at
                FROM jobs WHERE id = %s
                """,
                (job_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            keys = (
                "id", "user_id", "source_platform", "sender_platform_user_id",
                "destination_platform", "destination_peer_id", "original_message_id",
                "external_event_key", "source_url", "source", "status", "attempts",
                "lease_until", "lease_owner", "result", "error", "created_at",
                "updated_at", "completed_at",
            )
            result = dict(zip(keys, row))
            result["id"] = str(result["id"])
            return result

    return _with_connection(connection, operation)



def list_unknown_jobs(*, limit: int = 10, connection=None) -> list[dict]:
    """List ambiguous deliveries for privileged manual reconciliation."""
    safe_limit = max(1, min(int(limit), 10))

    def operation(db):
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, user_id, source_platform, sender_platform_user_id,
                       destination_platform, destination_peer_id, source_url,
                       error, created_at, updated_at
                FROM jobs
                WHERE status = 'unknown'
                ORDER BY updated_at DESC, id
                LIMIT %s
                """,
                (safe_limit,),
            )
            keys = (
                "id", "user_id", "source_platform", "sender_platform_user_id",
                "destination_platform", "destination_peer_id", "source_url",
                "error", "created_at", "updated_at",
            )
            rows = cursor.fetchall()
            return [
                {**dict(zip(keys, row)), "id": str(row[0])}
                for row in rows
            ]

    return _with_connection(connection, operation)


def resolve_unknown_job(
    job_id: str, *, decision: str, actor_user_id: int, connection=None
) -> bool:
    """Manually reconcile an unknown delivery; never puts it back into the queue.

    decision='delivered' marks done. decision='not_delivered' marks terminal error;
    a new user message is required for any subsequent processing attempt.
    """
    normalized = str(decision or "").strip().lower()
    if normalized not in {"delivered", "not_delivered"}:
        raise ValueError("decision must be delivered or not_delivered")
    try:
        normalized_job_id = str(UUID(str(job_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("job_id must be a valid UUID") from exc

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                require_privileged(actor_user_id, cursor=cursor)
                cursor.execute(
                    """
                    UPDATE jobs
                    SET status = %s,
                        error = %s,
                        lease_until = NULL, lease_owner = NULL,
                        updated_at = NOW(), completed_at = NOW()
                    WHERE id = %s AND status = 'unknown'
                    RETURNING user_id, source_platform, destination_platform
                    """,
                    (
                        "done" if normalized == "delivered" else "error",
                        None if normalized == "delivered" else
                            "Manually confirmed not delivered; submit the link again for a new attempt",
                        normalized_job_id,
                    ),
                )
                row = cursor.fetchone()
                if row is None:
                    return False
                cursor.execute(
                    """
                    INSERT INTO audit_log (actor_user_id, action, target_user_id, details)
                    VALUES (%s, 'reconcile_unknown_job', %s,
                            jsonb_build_object(
                                'job_id', %s,
                                'decision', %s,
                                'source_platform', %s,
                                'destination_platform', %s
                            ))
                    """,
                    (
                        actor_user_id, row[0], normalized_job_id,
                        normalized, row[1], row[2],
                    ),
                )
                return True

    return _with_connection(connection, operation)
