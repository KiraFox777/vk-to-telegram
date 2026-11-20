"""Staging integration test for the real Python incoming-event heartbeat.

This test uses the real team_events module and PostgreSQL connections. It creates
one uniquely named staging row and deletes it in a finally block; no parser,
webhook, Telegram, VK, or Render service is invoked.
"""
import time
from uuid import uuid4

import pytest

import database
import team_events


def _read_claim(platform, event_key):
    with database.connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT received_at, outcome
                FROM incoming_events
                WHERE platform = %s AND event_key = %s
                """,
                (platform, event_key),
            )
            return cursor.fetchone()


def test_real_python_heartbeat_renews_staging_postgres_claim(monkeypatch):
    platform = "telegram"
    event_key = f"staging-python-heartbeat-{uuid4()}"
    sender_id = "900000009"
    monkeypatch.setattr(team_events, "HEARTBEAT_INTERVAL_SECONDS", 0.1)
    claim_token = None
    active_thread = None

    try:
        assert team_events.claim_incoming_event(platform, event_key, sender_id) is True
        claim_token = team_events._claim_tokens[(platform, event_key)]
        active_thread = team_events._heartbeat_threads[(platform, event_key)][1]

        initial = _read_claim(platform, event_key)
        assert initial is not None
        initial_received_at, initial_outcome = initial
        assert initial_outcome == "processing"

        # Wait for the real daemon thread to open its own DB connection and
        # advance received_at through renew_incoming_event().
        deadline = time.monotonic() + 5
        renewed = None
        while time.monotonic() < deadline:
            current = _read_claim(platform, event_key)
            if current and current[0] > initial_received_at:
                renewed = current
                break
            time.sleep(0.05)

        assert renewed is not None, "Python heartbeat did not renew the staging row"
        assert renewed[1] == "processing"

        # A stale-claim takeover predicate must not replace a live heartbeat.
        replacement_token = str(uuid4())
        with database.connect() as connection:
            with connection.cursor() as cursor:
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
                            AND incoming_events.received_at <= NOW() - INTERVAL '300 seconds'
                       )
                    RETURNING claim_token
                    """,
                    (platform, event_key, sender_id, replacement_token),
                )
                assert cursor.fetchone() is None

        assert team_events.begin_incoming_event_sending(platform, event_key) is True
        sending_started = _read_claim(platform, event_key)
        assert sending_started is not None
        assert sending_started[1] == "sending"

        # The same real heartbeat thread also renews the sending lease.
        sending_received_at = sending_started[0]
        deadline = time.monotonic() + 5
        sending_renewed = None
        while time.monotonic() < deadline:
            current = _read_claim(platform, event_key)
            if current and current[0] > sending_received_at:
                sending_renewed = current
                break
            time.sleep(0.05)
        assert sending_renewed is not None, "heartbeat did not renew the sending row"
        assert sending_renewed[1] == "sending"

        assert team_events.finish_incoming_event(platform, event_key, "done") is True
        finished = _read_claim(platform, event_key)
        assert finished is not None
        assert finished[1] == "done"
    finally:
        if claim_token:
            team_events._stop_heartbeat(platform, event_key, claim_token)
        if active_thread is not None:
            active_thread.join(timeout=10)
        # This test uses separate committed connections inside team_events,
        # so explicitly remove its uniquely keyed row instead of relying on a
        # fixture transaction that those connections would not share.
        cleanup = database.connect()
        try:
            with cleanup.transaction():
                with cleanup.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM incoming_events WHERE platform = %s AND event_key = %s",
                        (platform, event_key),
                    )
        finally:
            cleanup.close()
