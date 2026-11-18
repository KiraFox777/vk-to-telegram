"""Persistent idempotency for authenticated Telegram/VK webhook events."""
from __future__ import annotations

import re

from database import connect


PLATFORMS = {"telegram", "vk"}
OUTCOMES = {"done", "error", "unknown"}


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


def claim_incoming_event(platform, event_key, sender_platform_user_id) -> bool:
    """Claim an event once; retry explicit errors or abandoned 5-minute claims."""
    platform, event_key, sender_id = _normalize_event(
        platform, event_key, sender_platform_user_id
    )
    with connect() as db:
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO incoming_events (
                        platform, event_key, sender_platform_user_id,
                        received_at, processed_at, outcome
                    )
                    VALUES (%s, %s, %s, NOW(), NULL, 'processing')
                    ON CONFLICT (platform, event_key) DO UPDATE
                    SET sender_platform_user_id = EXCLUDED.sender_platform_user_id,
                        received_at = NOW(),
                        processed_at = NULL,
                        outcome = 'processing'
                    WHERE incoming_events.outcome = 'error'
                       OR (
                            incoming_events.outcome = 'processing'
                            AND incoming_events.received_at < NOW() - INTERVAL '5 minutes'
                       )
                    RETURNING event_key
                    """,
                    (platform, event_key, sender_id),
                )
                return cursor.fetchone() is not None


def finish_incoming_event(platform, event_key, outcome: str) -> bool:
    """Mark a claimed event done, retryable error, or ambiguous delivery."""
    platform = str(platform or "").strip().lower()
    event_key = str(event_key or "").strip()
    outcome = str(outcome or "").strip().lower()
    if platform not in PLATFORMS or not event_key or len(event_key) > 255:
        raise ValueError("invalid incoming event identity")
    if outcome not in OUTCOMES:
        raise ValueError("invalid incoming event outcome")
    with connect() as db:
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE incoming_events
                    SET processed_at = NOW(), outcome = %s
                    WHERE platform = %s AND event_key = %s
                    """,
                    (outcome, platform, event_key),
                )
                return cursor.rowcount == 1
