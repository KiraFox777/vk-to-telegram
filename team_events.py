"""Persistent idempotency for authenticated Telegram/VK webhook events.

A processing/sending claim is protected by a per-claim UUID. A heartbeat
refreshes the lease while the synchronous parser/delivery path is running.
Expired sending claims become unknown and are never automatically retried.
The UUID prevents an old worker from refreshing or finishing a newer claim.
"""
from __future__ import annotations

import logging
import re
import threading
from uuid import uuid4

from database import connect


PLATFORMS = {"telegram", "vk"}
OUTCOMES = {"done", "error", "unknown"}
HEARTBEAT_INTERVAL_SECONDS = 60
EVENT_LEASE_SECONDS = 300

logger = logging.getLogger(__name__)
_claim_lock = threading.Lock()
_claim_tokens: dict[tuple[str, str], str] = {}
_heartbeat_threads: dict[tuple[str, str], tuple[threading.Event, threading.Thread, str, threading.Event]] = {}


def _normalize_event(platform, event_key, sender_platform_user_id):
    platform = str(platform or "").strip().lower()
    event_key = str(event_key or "").strip()
    sender_id = str(sender_platform_user_id or "").strip()
    if platform not in PLATFORMS:
        raise ValueError("unsupported event platform")
    if not event_key or len(event_key) > 255:
        raise ValueError("event_key must contain 1 to 255 characters")
    if not re.fullmatch(r"[1-9][0-9]*", sender_id):
        raise ValueError("sender_platform_user_id must be a positive numeric ID")
    return platform, event_key, sender_id


def _quarantine_expired_sending(cursor, platform: str, event_key: str) -> bool:
    """Mark one expired send unknown using its exact persisted claim token."""
    cursor.execute(
        """
        SELECT claim_token
        FROM incoming_events
        WHERE platform = %s AND event_key = %s AND outcome = 'sending'
          AND received_at <= clock_timestamp() - (%s * INTERVAL '1 second')
        FOR UPDATE
        """,
        (platform, event_key, EVENT_LEASE_SECONDS),
    )
    row = cursor.fetchone()
    if row is None:
        return False
    # claim_token was introduced by migration 002 and is nullable. Legacy
    # sending rows created before that migration must still be quarantined;
    # IS NOT DISTINCT FROM matches NULL only when the selected row had NULL.
    cursor.execute(
        """
        UPDATE incoming_events
        SET outcome = 'unknown', processed_at = NOW()
        WHERE platform = %s AND event_key = %s
          AND claim_token IS NOT DISTINCT FROM %s::uuid
          AND outcome = 'sending'
          AND received_at <= clock_timestamp() - (%s * INTERVAL '1 second')
        """,
        (platform, event_key, row[0], EVENT_LEASE_SECONDS),
    )
    return cursor.rowcount == 1


def renew_incoming_event(platform, event_key, claim_token) -> bool:
    """Refresh only an unexpired processing/sending claim with the exact UUID."""
    platform = str(platform or "").strip().lower()
    event_key = str(event_key or "").strip()
    claim_token = str(claim_token or "").strip()
    if platform not in PLATFORMS or not event_key or len(event_key) > 255 or not claim_token:
        raise ValueError("invalid incoming event claim")
    with connect() as db:
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE incoming_events
                    SET outcome = 'unknown', processed_at = NOW()
                    WHERE platform = %s AND event_key = %s
                      AND claim_token = %s::uuid AND outcome = 'sending'
                      AND received_at <= clock_timestamp() - (%s * INTERVAL '1 second')
                    """,
                    (platform, event_key, claim_token, EVENT_LEASE_SECONDS),
                )
                if cursor.rowcount == 1:
                    return False
                cursor.execute(
                    """
                    UPDATE incoming_events
                    SET received_at = clock_timestamp()
                    WHERE platform = %s AND event_key = %s
                      AND claim_token = %s::uuid
                      AND outcome IN ('processing', 'sending')
                      AND received_at > clock_timestamp() - (%s * INTERVAL '1 second')
                    """,
                    (platform, event_key, claim_token, EVENT_LEASE_SECONDS),
                )
                return cursor.rowcount == 1



def ensure_incoming_event_claim(platform, event_key) -> bool:
    """Refresh and verify the current process still owns an event before delivery."""
    platform = str(platform or "").strip().lower()
    event_key = str(event_key or "").strip()
    if platform not in PLATFORMS or not event_key or len(event_key) > 255:
        raise ValueError("invalid incoming event identity")
    with _claim_lock:
        claim_token = _claim_tokens.get((platform, event_key))
    if not claim_token:
        return False
    with _claim_lock:
        active = _heartbeat_threads.get((platform, event_key))
    if active and len(active) > 3 and active[3].is_set():
        return False
    owned = renew_incoming_event(platform, event_key, claim_token)
    if not owned:
        # Do not keep a stale local claim blocking a later delivery in this process.
        _drop_local_claim(platform, event_key, claim_token, lost=True)
    return owned

def _heartbeat_loop(
    platform: str, event_key: str, claim_token: str,
    stop: threading.Event, lost: threading.Event | None = None,
):
    lost = lost or threading.Event()
    while not stop.wait(HEARTBEAT_INTERVAL_SECONDS):
        try:
            if not renew_incoming_event(platform, event_key, claim_token):
                # Signal both the handler and the local heartbeat immediately.
                # The lost Event is the same instance registered for this claim.
                lost.set()
                stop.set()
                _drop_local_claim(platform, event_key, claim_token)
                return
        except Exception:
            # A transient DB error must not immediately abandon a live claim.
            # Retry on the next interval; the UUID still prevents cross-claim writes.
            logger.exception(
                "Could not renew incoming event claim platform=%s event=%s",
                platform,
                event_key,
            )


def _start_heartbeat(platform: str, event_key: str, claim_token: str) -> None:
    key = (platform, event_key)
    stop = threading.Event()
    lost = threading.Event()
    thread = threading.Thread(
        target=_heartbeat_loop,
        args=(platform, event_key, claim_token, stop, lost),
        name=f"incoming-event-heartbeat-{platform}",
        daemon=True,
    )
    with _claim_lock:
        previous = _heartbeat_threads.get(key)
        if previous:
            previous[0].set()
        _heartbeat_threads[key] = (stop, thread, claim_token, lost)
    try:
        thread.start()
    except Exception:
        # The DB claim was committed, but no heartbeat is running to keep it alive.
        # Release local ownership so a later delivery can recover after the DB lease expires.
        _drop_local_claim(platform, event_key, claim_token)
        raise


def _drop_local_claim(
    platform: str, event_key: str, claim_token: str, *, lost: bool = False
) -> None:
    """Forget local heartbeat state only when it still belongs to this token."""
    key = (platform, event_key)
    with _claim_lock:
        if _claim_tokens.get(key) != claim_token:
            return
        _claim_tokens.pop(key, None)
        active = _heartbeat_threads.get(key)
        if active and active[2] == claim_token:
            active[0].set()
            if lost and len(active) > 3:
                active[3].set()
            _heartbeat_threads.pop(key, None)


def _stop_heartbeat(platform: str, event_key: str, claim_token: str) -> None:
    key = (platform, event_key)
    with _claim_lock:
        active = _heartbeat_threads.get(key)
        if active and active[2] == claim_token:
            active[0].set()
            _heartbeat_threads.pop(key, None)
        else:
            active = None
        if _claim_tokens.get(key) == claim_token:
            _claim_tokens.pop(key, None)
    if active and active[1].is_alive():
        active[1].join(timeout=2)


def claim_incoming_event(platform, event_key, sender_platform_user_id) -> bool | None:
    """Claim once; return None while another handler owns active processing.

    A webhook retry must remain unacknowledged while the original handler is
    still parsing, so it can retry again if that handler crashes before sending.
    Expired sending claims are first quarantined as unknown. The claim UUID
    fences off stale workers, while heartbeat protects active processing/sends.
    """
    platform, event_key, sender_id = _normalize_event(
        platform, event_key, sender_platform_user_id
    )
    key = (platform, event_key)
    # A second delivery in this same process must not steal a claim from a
    # still-running handler, even if its DB heartbeat is temporarily delayed.
    with _claim_lock:
        if key in _claim_tokens:
            return None
    claim_token = str(uuid4())
    with connect() as db:
        with db.transaction():
            with db.cursor() as cursor:
                # An expired send has an unknown outcome and must never be
                # converted back into a retryable processing claim.
                _quarantine_expired_sending(cursor, platform, event_key)
                cursor.execute(
                    """
                    INSERT INTO incoming_events (
                        platform, event_key, sender_platform_user_id,
                        received_at, processed_at, outcome, claim_token
                    )
                    VALUES (%s, %s, %s, NOW(), NULL, 'processing', %s::uuid)
                    ON CONFLICT (platform, event_key) DO UPDATE
                    SET sender_platform_user_id = EXCLUDED.sender_platform_user_id,
                        received_at = clock_timestamp(),
                        processed_at = NULL,
                        outcome = 'processing',
                        claim_token = EXCLUDED.claim_token
                    WHERE incoming_events.outcome = 'error'
                       OR (
                            incoming_events.outcome = 'processing'
                            AND incoming_events.received_at <= clock_timestamp() - (%s * INTERVAL '1 second')
                       )
                    RETURNING event_key, claim_token
                    """,
                    (platform, event_key, sender_id, claim_token, EVENT_LEASE_SECONDS),
                )
                claimed = cursor.fetchone() is not None
                if not claimed:
                    # Distinguish an active parse/processing lease from a
                    # terminal or already-sending duplicate. Active processing
                    # must receive a retryable webhook response; otherwise a
                    # failed first handler can be acknowledged and lost.
                    cursor.execute(
                        """
                        SELECT outcome FROM incoming_events
                        WHERE platform = %s AND event_key = %s
                        """,
                        (platform, event_key),
                    )
                    existing = cursor.fetchone()
                    if existing and existing[0] == "processing":
                        claimed = None
    if claimed:
        with _claim_lock:
            _claim_tokens[key] = claim_token
        _start_heartbeat(platform, event_key, claim_token)
    return claimed


def begin_incoming_event_sending(platform, event_key) -> bool:
    """Atomically fence the start of external delivery for the current claim."""
    platform = str(platform or "").strip().lower()
    event_key = str(event_key or "").strip()
    if platform not in PLATFORMS or not event_key or len(event_key) > 255:
        raise ValueError("invalid incoming event identity")
    key = (platform, event_key)
    with _claim_lock:
        claim_token = _claim_tokens.get(key)
    if not claim_token:
        return False
    try:
        with connect() as db:
            with db.transaction():
                with db.cursor() as cursor:
                    cursor.execute(
                        """
                        UPDATE incoming_events
                        SET outcome = 'sending', received_at = clock_timestamp()
                        WHERE platform = %s AND event_key = %s
                          AND claim_token = %s::uuid AND outcome = 'processing'
                          AND received_at > clock_timestamp() - (%s * INTERVAL '1 second')
                        RETURNING event_key
                        """,
                        (platform, event_key, claim_token, EVENT_LEASE_SECONDS),
                    )
                    started = cursor.fetchone() is not None
    except Exception:
        # If commit status is uncertain, stop extending the lease. A committed
        # sending row will expire to unknown; an uncommitted processing row can
        # be safely reclaimed after its lease.
        _drop_local_claim(platform, event_key, claim_token)
        raise
    if not started:
        _drop_local_claim(platform, event_key, claim_token)
    return started


def finish_incoming_event(platform, event_key, outcome: str) -> bool:
    """Finish only the claim UUID held by this process; never finish a newer claim."""
    platform = str(platform or "").strip().lower()
    event_key = str(event_key or "").strip()
    outcome = str(outcome or "").strip().lower()
    if platform not in PLATFORMS or not event_key or len(event_key) > 255:
        raise ValueError("invalid incoming event identity")
    if outcome not in OUTCOMES:
        raise ValueError("invalid incoming event outcome")
    # A definite rejection after entering sending is retryable too. The caller
    # may use outcome="error" from sending only when the external API explicitly
    # rejected the operation, never when its result is ambiguous.
    required_state = "processing" if outcome == "error" else "sending"
    allowed_states_sql = (
        "outcome IN ('processing', 'sending')"
        if outcome == "error"
        else "outcome = 'sending'"
    )
    key = (platform, event_key)
    with _claim_lock:
        claim_token = _claim_tokens.get(key)
    if not claim_token:
        return False
    try:
        with connect() as db:
            with db.transaction():
                with db.cursor() as cursor:
                    if required_state == "sending" or outcome == "error":
                        cursor.execute(
                            """
                            UPDATE incoming_events
                            SET outcome = 'unknown', processed_at = NOW()
                            WHERE platform = %s AND event_key = %s
                              AND claim_token = %s::uuid AND outcome = 'sending'
                              AND received_at <= clock_timestamp() - (%s * INTERVAL '1 second')
                            """,
                            (platform, event_key, claim_token, EVENT_LEASE_SECONDS),
                        )
                        if cursor.rowcount == 1:
                            finished = False
                        else:
                            finished = None
                    else:
                        finished = None
                    if finished is not False:
                        cursor.execute(
                            f"""
                            UPDATE incoming_events
                            SET processed_at = NOW(), outcome = %s
                            WHERE platform = %s AND event_key = %s
                              AND claim_token = %s::uuid AND {allowed_states_sql}
                              AND received_at > clock_timestamp() - (%s * INTERVAL '1 second')
                            RETURNING event_key
                            """,
                            (
                                outcome, platform, event_key, claim_token,
                                EVENT_LEASE_SECONDS,
                            ),
                        )
                        finished = cursor.fetchone() is not None
    except Exception:
        # Do not keep an uncertain external send's lease alive indefinitely if
        # the terminal status write failed or its commit result is unknown.
        _drop_local_claim(platform, event_key, claim_token)
        raise
    if finished:
        _stop_heartbeat(platform, event_key, claim_token)
    else:
        # The DB row no longer represents this claim (or is already terminal).
        # Stop the obsolete local heartbeat immediately rather than waiting an interval.
        _drop_local_claim(platform, event_key, claim_token)
    return finished
