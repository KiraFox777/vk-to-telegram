"""Rollback-safe staging integration tests for incoming-event claim fencing.

These tests execute the same PostgreSQL predicates used by team_events.py
against the real staging schema. All writes remain in the fixture transaction
and are rolled back; no webhook, parser, Telegram, or VK calls are made.
"""
from uuid import uuid4

import pytest

import database


@pytest.fixture
def staging_connection():
    connection = database.connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _insert_processing_claim(connection, platform, event_key, sender_id, token, age_sql="INTERVAL '0 seconds'"):
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            INSERT INTO incoming_events (
                platform, event_key, sender_platform_user_id,
                received_at, processed_at, outcome, claim_token
            )
            VALUES (%s, %s, %s, NOW() - {age_sql}, NULL, 'processing', %s::uuid)
            """,
            (platform, event_key, sender_id, token),
        )


def test_stale_claim_is_replaced_and_old_token_is_fenced(staging_connection):
    connection = staging_connection
    event_key = f"integration-fence-{uuid4()}"
    old_token = str(uuid4())
    new_token = str(uuid4())
    _insert_processing_claim(
        connection, "telegram", event_key, "900000001", old_token,
        "INTERVAL '6 minutes'",
    )

    # Match claim_incoming_event's stale-processing takeover predicate.
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO incoming_events (
                platform, event_key, sender_platform_user_id,
                received_at, processed_at, outcome, claim_token
            )
            VALUES ('telegram', %s, '900000001', NOW(), NULL, 'processing', %s::uuid)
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
            (event_key, new_token),
        )
        assert str(cursor.fetchone()[0]) == new_token

    # An old worker cannot renew or begin sending after the claim was taken over.
    with connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE incoming_events SET received_at = NOW()
            WHERE platform = 'telegram' AND event_key = %s
              AND claim_token = %s::uuid
              AND outcome IN ('processing', 'sending')
              AND received_at > NOW() - INTERVAL '300 seconds'
            """,
            (event_key, old_token),
        )
        assert cursor.rowcount == 0

        cursor.execute(
            """
            UPDATE incoming_events
            SET outcome = 'sending', received_at = NOW()
            WHERE platform = 'telegram' AND event_key = %s
              AND claim_token = %s::uuid AND outcome = 'processing'
              AND received_at > NOW() - INTERVAL '300 seconds'
            """,
            (event_key, old_token),
        )
        assert cursor.rowcount == 0

        cursor.execute(
            "SELECT claim_token, outcome FROM incoming_events WHERE platform = 'telegram' AND event_key = %s",
            (event_key,),
        )
        stored_token, outcome = cursor.fetchone()
        assert str(stored_token) == new_token
        assert outcome == "processing"


def test_current_claim_can_heartbeat_and_finish_but_cannot_be_reclaimed(staging_connection):
    connection = staging_connection
    event_key = f"integration-heartbeat-{uuid4()}"
    token = str(uuid4())
    _insert_processing_claim(connection, "vk", event_key, "900000003", token)

    # A fresh processing claim cannot be stolen by the five-minute takeover.
    replacement_token = str(uuid4())
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO incoming_events (
                platform, event_key, sender_platform_user_id,
                received_at, processed_at, outcome, claim_token
            )
            VALUES ('vk', %s, '900000003', NOW(), NULL, 'processing', %s::uuid)
            ON CONFLICT (platform, event_key) DO UPDATE
            SET received_at = NOW(), outcome = 'processing',
                processed_at = NULL, claim_token = EXCLUDED.claim_token
            WHERE incoming_events.outcome = 'error'
               OR (
                    incoming_events.outcome = 'processing'
                    AND incoming_events.received_at <= NOW() - INTERVAL '300 seconds'
               )
            RETURNING claim_token
            """,
            (event_key, replacement_token),
        )
        assert cursor.fetchone() is None

        # The rightful claim can refresh a processing lease and enter sending.
        cursor.execute(
            """
            UPDATE incoming_events SET received_at = NOW()
            WHERE platform = 'vk' AND event_key = %s
              AND claim_token = %s::uuid
              AND outcome IN ('processing', 'sending')
              AND received_at > NOW() - INTERVAL '300 seconds'
            """,
            (event_key, token),
        )
        assert cursor.rowcount == 1

        cursor.execute(
            """
            UPDATE incoming_events
            SET outcome = 'sending', received_at = NOW()
            WHERE platform = 'vk' AND event_key = %s
              AND claim_token = %s::uuid AND outcome = 'processing'
              AND received_at > NOW() - INTERVAL '300 seconds'
            """,
            (event_key, token),
        )
        assert cursor.rowcount == 1

        # Fresh sending is not eligible for a duplicate event claim.
        cursor.execute(
            """
            INSERT INTO incoming_events (
                platform, event_key, sender_platform_user_id,
                received_at, processed_at, outcome, claim_token
            )
            VALUES ('vk', %s, '900000003', NOW(), NULL, 'processing', %s::uuid)
            ON CONFLICT (platform, event_key) DO UPDATE
            SET received_at = NOW(), outcome = 'processing',
                processed_at = NULL, claim_token = EXCLUDED.claim_token
            WHERE incoming_events.outcome = 'error'
               OR (
                    incoming_events.outcome = 'processing'
                    AND incoming_events.received_at <= NOW() - INTERVAL '300 seconds'
               )
            RETURNING claim_token
            """,
            (event_key, replacement_token),
        )
        assert cursor.fetchone() is None

        # And only that same token can finish it.
        cursor.execute(
            """
            UPDATE incoming_events
            SET processed_at = NOW(), outcome = 'done'
            WHERE platform = 'vk' AND event_key = %s
              AND claim_token = %s::uuid AND outcome = 'sending'
              AND received_at > NOW() - INTERVAL '300 seconds'
            """,
            (event_key, token),
        )
        assert cursor.rowcount == 1

        cursor.execute(
            "SELECT outcome FROM incoming_events WHERE platform = 'vk' AND event_key = %s",
            (event_key,),
        )
        assert cursor.fetchone()[0] == "done"


def test_expired_sending_is_quarantined_and_never_reclaimed(staging_connection):
    connection = staging_connection
    event_key = f"integration-expired-sending-{uuid4()}"
    token = str(uuid4())
    replacement_token = str(uuid4())
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO incoming_events (
                platform, event_key, sender_platform_user_id,
                received_at, processed_at, outcome, claim_token
            )
            VALUES ('telegram', %s, '900000004', NOW() - INTERVAL '6 minutes', NULL, 'sending', %s::uuid)
            """,
            (event_key, token),
        )
        cursor.execute(
            """
            SELECT claim_token
            FROM incoming_events
            WHERE platform = 'telegram' AND event_key = %s AND outcome = 'sending'
              AND received_at <= NOW() - INTERVAL '300 seconds'
            FOR UPDATE
            """,
            (event_key,),
        )
        expired_token = cursor.fetchone()[0]
        cursor.execute(
            """
            UPDATE incoming_events
            SET outcome = 'unknown', processed_at = NOW()
            WHERE platform = 'telegram' AND event_key = %s
              AND claim_token = %s::uuid AND outcome = 'sending'
              AND received_at <= NOW() - INTERVAL '300 seconds'
            """,
            (event_key, expired_token),
        )
        assert cursor.rowcount == 1
        cursor.execute(
            """
            INSERT INTO incoming_events (
                platform, event_key, sender_platform_user_id,
                received_at, processed_at, outcome, claim_token
            )
            VALUES ('telegram', %s, '900000004', NOW(), NULL, 'processing', %s::uuid)
            ON CONFLICT (platform, event_key) DO UPDATE
            SET received_at = NOW(), outcome = 'processing',
                processed_at = NULL, claim_token = EXCLUDED.claim_token
            WHERE incoming_events.outcome = 'error'
               OR (
                    incoming_events.outcome = 'processing'
                    AND incoming_events.received_at <= NOW() - INTERVAL '300 seconds'
               )
            RETURNING claim_token
            """,
            (event_key, replacement_token),
        )
        assert cursor.fetchone() is None
        cursor.execute(
            "SELECT claim_token, outcome FROM incoming_events WHERE platform = 'telegram' AND event_key = %s",
            (event_key,),
        )
        stored_token, outcome = cursor.fetchone()
        assert str(stored_token) == token
        assert outcome == "unknown"
