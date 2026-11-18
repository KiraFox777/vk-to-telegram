"""Persistent idempotency for authenticated Telegram/VK webhook events.

A processing claim is protected by a per-claim UUID. A heartbeat refreshes the
claim timestamp while the synchronous parser/delivery path is still running.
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

logger = logging.getLogger(__name__)
_claim_lock = threading.Lock()
_claim_tokens: dict[tuple[str, str], str] = {}
_heartbeat_threads: dict[tuple[str, str], tuple[threading.Event, threading.Thread, str]] = {}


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


def renew_incoming_event(platform, event_key, claim_token) -> bool:
    """Refresh only the exact claim UUID still owning this processing event."""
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
                    SET received_at = NOW()
                    WHERE platform = %s AND event_key = %s
                      AND claim_token = %s::uuid AND outcome = 'processing'
                    """,
                    (platform, event_key, claim_token),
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
    owned = renew_incoming_event(platform, event_key, claim_token)
    if not owned:
        # Do not keep a stale local claim blocking a later delivery in this process.
        _drop_local_claim(platform, event_key, claim_token)
    return owned

def _heartbeat_loop(platform: str, event_key: str, claim_token: str, stop: threading.Event):
    while not stop.wait(HEARTBEAT_INTERVAL_SECONDS):
        try:
            if not renew_incoming_event(platform, event_key, claim_token):
                # The claim was completed or reclaimed with a different UUID.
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
    thread = threading.Thread(
        target=_heartbeat_loop,
        args=(platform, event_key, claim_token, stop),
        name=f"incoming-event-heartbeat-{platform}",
        daemon=True,
    )
    with _claim_lock:
        previous = _heartbeat_threads.get(key)
        if previous:
            previous[0].set()
        _heartbeat_threads[key] = (stop, thread, claim_token)
    try:
        thread.start()
    except Exception:
        # The DB claim was committed, but no heartbeat is running to keep it alive.
        # Release local ownership so a later delivery can recover after the DB lease expires.
        _drop_local_claim(platform, event_key, claim_token)
        raise


def _drop_local_claim(platform: str, event_key: str, claim_token: str) -> None:
    """Forget local heartbeat state only when it still belongs to this token."""
    key = (platform, event_key)
    with _claim_lock:
        if _claim_tokens.get(key) != claim_token:
            return
        _claim_tokens.pop(key, None)
        active = _heartbeat_threads.get(key)
        if active and active[2] == claim_token:
            active[0].set()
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


def claim_incoming_event(platform, event_key, sender_platform_user_id) -> bool:
    """Claim once; retry explicit errors or claims stale for five minutes.

    The claim UUID fences off stale workers. A background heartbeat keeps a
    legitimate long-running parser/delivery from being mistaken for abandoned.
    """
    platform, event_key, sender_id = _normalize_event(
        platform, event_key, sender_platform_user_id
    )
    key = (platform, event_key)
    # A second delivery in this same process must not steal a claim from a
    # still-running handler, even if its DB heartbeat is temporarily delayed.
    with _claim_lock:
        if key in _claim_tokens:
            return False
    claim_token = str(uuid4())
    with connect() as db:
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO incoming_events (
                        platform, event_key, sender_platform_user_id,
                        received_at, processed_at, outcome, claim_token
                    )
                    VALUES (%s, %s, %s, NOW(), NULL, 'processing', %s::uuid)
                    ON CONFLICT (platform, event_key) DO UPDATE
                    SET sender_platform_user_id = EXCLUDED.sender_platform_user_id,
                        received_at = NOW(),
                        processed_at = NULL,
                        outcome = 'processing',
                        claim_token = EXCLUDED.claim_token
                    WHERE incoming_events.outcome = 'error'
                       OR (
                            incoming_events.outcome = 'processing'
                            AND incoming_events.received_at < NOW() - INTERVAL '5 minutes'
                       )
                    RETURNING event_key, claim_token
                    """,
                    (platform, event_key, sender_id, claim_token),
                )
                claimed = cursor.fetchone() is not None
    if claimed:
        with _claim_lock:
            _claim_tokens[key] = claim_token
        _start_heartbeat(platform, event_key, claim_token)
    return claimed


def finish_incoming_event(platform, event_key, outcome: str) -> bool:
    """Finish only the claim UUID held by this process; never finish a newer claim."""
    platform = str(platform or "").strip().lower()
    event_key = str(event_key or "").strip()
    outcome = str(outcome or "").strip().lower()
    if platform not in PLATFORMS or not event_key or len(event_key) > 255:
        raise ValueError("invalid incoming event identity")
    if outcome not in OUTCOMES:
        raise ValueError("invalid incoming event outcome")
    key = (platform, event_key)
    with _claim_lock:
        claim_token = _claim_tokens.get(key)
    if not claim_token:
        return False
    with connect() as db:
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE incoming_events
                    SET processed_at = NOW(), outcome = %s
                    WHERE platform = %s AND event_key = %s
                      AND claim_token = %s::uuid AND outcome = 'processing'
                    """,
                    (outcome, platform, event_key, claim_token),
                )
                finished = cursor.rowcount == 1
    if finished:
        _stop_heartbeat(platform, event_key, claim_token)
    else:
        # The DB row no longer represents this claim (or is already terminal).
        # Stop the obsolete local heartbeat immediately rather than waiting an interval.
        _drop_local_claim(platform, event_key, claim_token)
    return finished
