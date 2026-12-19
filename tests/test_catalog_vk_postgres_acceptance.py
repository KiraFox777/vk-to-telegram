"""Opt-in real-PostgreSQL acceptance tests for the catalog VK outbox.

These tests create a random, isolated schema inside the approved staging database,
apply repository migrations to that schema, and drop it afterward. They never use
the public schema or send requests to Telegram/VK. Run only with both KIRAF_RUN_STAGING_PG_ACCEPTANCE=1 and
KIRAF_STAGING_ACCEPTANCE_DATABASE_URL explicitly set.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

import property_catalog
from worker_config import connect_staging_database


pytestmark = pytest.mark.skipif(
    os.getenv("KIRAF_RUN_STAGING_PG_ACCEPTANCE") != "1"
    or not os.getenv("KIRAF_STAGING_ACCEPTANCE_DATABASE_URL"),
    reason=(
        "set KIRAF_RUN_STAGING_PG_ACCEPTANCE=1 and "
        "KIRAF_STAGING_ACCEPTANCE_DATABASE_URL to run isolated staging PostgreSQL acceptance"
    ),
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = REPOSITORY_ROOT / "migrations"


@pytest.fixture(scope="function")
def staging_acceptance_db():
    database_url = os.getenv("KIRAF_STAGING_ACCEPTANCE_DATABASE_URL", "")
    # Validate the target and suppress driver errors that could contain DSN details.

    import psycopg
    from psycopg import sql

    schema = "kiraf_accept_" + uuid4().hex

    with connect_staging_database(database_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))

    def open_connection():
        connection = connect_staging_database(database_url)
        connection.execute(
            sql.SQL("SET search_path TO {}").format(sql.Identifier(schema))
        )
        connection.commit()
        return connection

    try:
        with open_connection() as connection:
            with connection.cursor() as cursor:
                for migration in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")):
                    cursor.execute(migration.read_text(encoding="utf-8"))
                cursor.execute(
                    "INSERT INTO users (role, display_name) VALUES ('admin', 'acceptance-test') RETURNING id"
                )
                user_id = cursor.fetchone()[0]
            connection.commit()

        yield {
            "schema": schema,
            "user_id": user_id,
            "connect": open_connection,
        }
    finally:
        with connect_staging_database(database_url, autocommit=True) as admin:
            admin.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
            )


def _seed_delivery(db):
    import psycopg

    property_id = uuid4()
    listing_id = uuid4()
    delivery_id = uuid4()
    draft_id = "acceptance-" + uuid4().hex

    with db["connect"]() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO properties (id, created_by, address, normalized_address)
                VALUES (%s, %s, 'Acceptance test address', 'acceptancetestaddress')
                """,
                (property_id, db["user_id"]),
            )
            cursor.execute(
                """
                INSERT INTO source_listings (
                    id, property_id, platform, source_url, normalized_url, vk_status
                )
                VALUES (%s, %s, 'avito', %s, %s, 'pending')
                """,
                (
                    listing_id,
                    property_id,
                    f"https://www.avito.ru/item/acceptance-{listing_id}",
                    f"https://www.avito.ru/item/acceptance-{listing_id}",
                ),
            )
            cursor.execute(
                """
                INSERT INTO catalog_vk_outbox (
                    id, source_listing_id, property_id, user_id,
                    telegram_chat_id, draft_id, payload, status, result
                )
                VALUES (%s, %s, %s, %s, '123456789', %s, %s::jsonb, 'pending', %s::jsonb)
                """,
                (
                    delivery_id, listing_id, property_id, db["user_id"], draft_id,
                    json.dumps({
                        "listing": {"title": "Acceptance test listing"},
                        "telegram_photo_file_ids": [],
                    }),
                    json.dumps({
                        "photo_count": 0,
                        "next_photo_index": 0,
                        "vk_attachments": [],
                        "photo_stats": {"expected": 0, "uploaded": 0, "failed": 0},
                    }),
                ),
            )
        connection.commit()

    return {
        "property_id": property_id,
        "listing_id": listing_id,
        "delivery_id": delivery_id,
        "draft_id": draft_id,
    }


def _read_statuses(db, delivery_id, listing_id):
    with db["connect"]() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT status FROM catalog_vk_outbox WHERE id = %s",
                (delivery_id,),
            )
            outbox_status = cursor.fetchone()[0]
            cursor.execute(
                "SELECT vk_status FROM source_listings WHERE id = %s",
                (listing_id,),
            )
            source_status = cursor.fetchone()[0]
            cursor.execute(
                "SELECT attempts FROM catalog_vk_outbox WHERE id = %s",
                (delivery_id,),
            )
            attempts = cursor.fetchone()[0]
        connection.commit()
    return outbox_status, source_status, attempts


def test_two_postgres_connections_never_claim_the_same_locked_outbox_row(staging_acceptance_db):
    db = staging_acceptance_db
    seeded = _seed_delivery(db)
    locker = db["connect"]()
    worker = db["connect"]()
    try:
        with locker.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM catalog_vk_outbox WHERE id = %s FOR UPDATE",
                (seeded["delivery_id"],),
            )
            assert cursor.fetchone() is not None

        skipped = property_catalog.claim_next_catalog_vk_delivery(
            worker_id="acceptance-worker-b", connection=worker,
        )
        assert skipped is None

        locker.rollback()
        claimed = property_catalog.claim_next_catalog_vk_delivery(
            worker_id="acceptance-worker-b", connection=worker,
        )
        assert claimed is not None
        assert claimed["id"] == str(seeded["delivery_id"])

        duplicate = property_catalog.claim_next_catalog_vk_delivery(
            worker_id="acceptance-worker-a", connection=locker,
        )
        assert duplicate is None
    finally:
        locker.close()
        worker.close()


def test_expired_processing_is_reclaimed_without_double_counting_send_attempt(staging_acceptance_db):
    db = staging_acceptance_db
    seeded = _seed_delivery(db)
    first_worker = db["connect"]()
    second_worker = db["connect"]()
    try:
        first = property_catalog.claim_next_catalog_vk_delivery(
            worker_id="acceptance-worker-a", connection=first_worker,
        )
        assert first is not None

        with second_worker.cursor() as cursor:
            cursor.execute(
                """
                UPDATE catalog_vk_outbox
                SET lease_until = clock_timestamp() - INTERVAL '1 second'
                WHERE id = %s
                """,
                (seeded["delivery_id"],),
            )
        second_worker.commit()

        reclaimed = property_catalog.claim_next_catalog_vk_delivery(
            worker_id="acceptance-worker-b", connection=second_worker,
        )
        assert reclaimed is not None
        assert reclaimed["id"] == str(seeded["delivery_id"])
        assert property_catalog.update_catalog_vk_delivery_progress(
            seeded["delivery_id"], worker_id="acceptance-worker-a",
            result={"photo_count": 0, "next_photo_index": 0},
            connection=first_worker,
        ) is False
        assert property_catalog.mark_catalog_vk_delivery_sending(
            seeded["delivery_id"], worker_id="acceptance-worker-a",
            connection=first_worker,
        ) is False
        assert property_catalog.finish_catalog_vk_delivery(
            seeded["delivery_id"], worker_id="acceptance-worker-a",
            status="sent", connection=first_worker,
        ) is False
        outbox_status, source_status, attempts = _read_statuses(
            db, seeded["delivery_id"], seeded["listing_id"],
        )
        assert outbox_status == "processing"
        assert source_status == "pending"
        # One claim before expiry and one after expiry: the first attempt is not
        # counted again by recovery merely because its processing lease expired.
        assert attempts == 2
    finally:
        first_worker.close()
        second_worker.close()


def test_pre_send_error_does_not_double_count_claimed_no_photo_attempt(staging_acceptance_db):
    db = staging_acceptance_db
    seeded = _seed_delivery(db)
    worker = db["connect"]()
    try:
        claimed = property_catalog.claim_next_catalog_vk_delivery(
            worker_id="acceptance-worker-a", connection=worker,
        )
        assert claimed is not None
        assert claimed["id"] == str(seeded["delivery_id"])
        assert _read_statuses(db, seeded["delivery_id"], seeded["listing_id"])[2] == 1

        assert property_catalog.finish_catalog_vk_delivery(
            seeded["delivery_id"], worker_id="acceptance-worker-a",
            status="error", error="simulated pre-send configuration error",
            connection=worker,
        ) is True
        outbox_status, source_status, attempts = _read_statuses(
            db, seeded["delivery_id"], seeded["listing_id"],
        )
        assert (outbox_status, source_status, attempts) == ("error", "error", 1)
    finally:
        worker.close()


def test_expired_sending_recovery_marks_both_records_unknown_and_rejects_late_finish(staging_acceptance_db):
    db = staging_acceptance_db
    seeded = _seed_delivery(db)
    worker = db["connect"]()
    recovery = db["connect"]()
    try:
        claimed = property_catalog.claim_next_catalog_vk_delivery(
            worker_id="acceptance-worker-a", connection=worker,
        )
        assert claimed is not None
        assert claimed["id"] == str(seeded["delivery_id"])
        assert property_catalog.mark_catalog_vk_delivery_sending(
            seeded["delivery_id"], worker_id="acceptance-worker-a", connection=worker,
        )
        assert _read_statuses(db, seeded["delivery_id"], seeded["listing_id"])[:2] == (
            "sending", "sending",
        )

        with recovery.cursor() as cursor:
            cursor.execute(
                """
                UPDATE catalog_vk_outbox
                SET lease_until = clock_timestamp() - INTERVAL '1 second'
                WHERE id = %s
                """,
                (seeded["delivery_id"],),
            )
        recovery.commit()

        recovered = property_catalog.recover_expired_catalog_vk_deliveries(
            connection=recovery,
        )
        assert [item["id"] for item in recovered] == [str(seeded["delivery_id"])]
        assert _read_statuses(db, seeded["delivery_id"], seeded["listing_id"])[:2] == (
            "unknown", "unknown",
        )
        assert property_catalog.finish_catalog_vk_delivery(
            seeded["delivery_id"], worker_id="acceptance-worker-a",
            status="sent", result={"vk_message_ids": ["should-not-commit"]},
            connection=worker,
        ) is False
        assert _read_statuses(db, seeded["delivery_id"], seeded["listing_id"])[:2] == (
            "unknown", "unknown",
        )
    finally:
        worker.close()
        recovery.close()


def test_source_listing_failure_rolls_back_outbox_finalization(staging_acceptance_db):
    db = staging_acceptance_db
    seeded = _seed_delivery(db)
    worker = db["connect"]()
    observer = db["connect"]()
    try:
        claimed = property_catalog.claim_next_catalog_vk_delivery(
            worker_id="acceptance-worker-a", connection=worker,
        )
        assert claimed is not None
        assert claimed["id"] == str(seeded["delivery_id"])
        assert property_catalog.mark_catalog_vk_delivery_sending(
            seeded["delivery_id"], worker_id="acceptance-worker-a", connection=worker,
        )

        with worker.cursor() as cursor:
            cursor.execute(
                """
                CREATE FUNCTION acceptance_reject_source_status_update()
                RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    RAISE EXCEPTION 'acceptance rollback sentinel';
                END;
                $$
                """
            )
            cursor.execute(
                """
                CREATE TRIGGER acceptance_reject_source_status_update
                BEFORE UPDATE OF vk_status ON source_listings
                FOR EACH ROW EXECUTE FUNCTION acceptance_reject_source_status_update()
                """
            )
        worker.commit()

        import psycopg
        with pytest.raises(psycopg.Error, match="acceptance rollback sentinel"):
            property_catalog.finish_catalog_vk_delivery(
                seeded["delivery_id"], worker_id="acceptance-worker-a",
                status="sent", result={"vk_message_ids": ["must-rollback"]},
                connection=worker,
            )

        outbox_status, source_status, _attempts = _read_statuses(
            db, seeded["delivery_id"], seeded["listing_id"],
        )
        assert (outbox_status, source_status) == ("sending", "sending")
    finally:
        worker.close()
        observer.close()



def test_outbox_sender_handoff_uses_real_postgres_claim_and_sends_once(
    staging_acceptance_db, monkeypatch,
):
    """Exercise the real outbox/source claim handoff; only the external VK API is stubbed."""
    import vk_database

    db = staging_acceptance_db
    seeded = _seed_delivery(db)
    connection = db["connect"]()
    sent = []

    try:
        claimed = property_catalog.claim_next_catalog_vk_delivery(
            worker_id="acceptance-outbox-worker", connection=connection,
        )
        assert claimed is not None
        assert claimed["id"] == str(seeded["delivery_id"])
        assert property_catalog.mark_catalog_vk_delivery_sending(
            seeded["delivery_id"], worker_id="acceptance-outbox-worker",
            connection=connection,
        )

        monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
        monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "true")
        monkeypatch.setattr(vk_database, "_refresh_catalog_from_database_draft", lambda draft: True)
        monkeypatch.setattr(vk_database, "_token", lambda: "acceptance-vk-token")
        monkeypatch.setattr(vk_database, "VK_DB_GROUP_ID", "123")
        monkeypatch.setattr(vk_database, "get_property_vk_publications", lambda *a, **k: [])
        monkeypatch.setattr(
            vk_database,
            "claim_source_listing_vk_delivery",
            lambda source_id, *, outbox_claimed=False: property_catalog.claim_source_listing_vk_delivery(
                source_id, outbox_claimed=outbox_claimed, connection=connection,
            ),
        )
        monkeypatch.setattr(
            vk_database, "_send_vk_message",
            lambda token, text, attachments=None: sent.append((token, text, attachments))
            or "vk-message-acceptance-1",
        )
        monkeypatch.setattr(
            vk_database, "_telegram_send",
            lambda *a, **k: pytest.fail("outbox sender must not send a legacy Telegram notification"),
        )

        result = vk_database.send_catalog_listing_to_vk({
            "status": "editing",
            "title": "PostgreSQL acceptance listing",
            "property_id": str(seeded["property_id"]),
            "property_source_listing_id": str(seeded["listing_id"]),
            "catalog_user_id": db["user_id"],
            "photos": [],
            "_vk_preuploaded_attachments": [],
            "_vk_photo_stats": {"expected": 0, "uploaded": 0, "failed": 0},
            "_catalog_vk_outbox_managed": True,
        })

        assert result["status"] == "sent"
        assert result["vk_message_ids"] == ["vk-message-acceptance-1"]
        assert len(sent) == 1
        assert _read_statuses(db, seeded["delivery_id"], seeded["listing_id"])[:2] == (
            "sending", "sending",
        )
    finally:
        connection.close()



def test_null_processing_lease_is_reclaimed_without_double_counting(staging_acceptance_db):
    db = staging_acceptance_db
    seeded = _seed_delivery(db)

    first = property_catalog.claim_next_catalog_vk_delivery(
        worker_id="acceptance-worker-a",
    )
    assert first is not None
    assert first["id"] == str(seeded["delivery_id"])

    with db["connect"]() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE catalog_vk_outbox SET lease_until = NULL WHERE id = %s",
                (seeded["delivery_id"],),
            )
        connection.commit()

    reclaimed = property_catalog.claim_next_catalog_vk_delivery(
        worker_id="acceptance-worker-b",
    )
    assert reclaimed is not None
    assert reclaimed["id"] == str(seeded["delivery_id"])
    assert reclaimed["attempts"] == first["attempts"] + 1


def test_null_sending_lease_is_quarantined_unknown(staging_acceptance_db):
    db = staging_acceptance_db
    seeded = _seed_delivery(db)

    claimed = property_catalog.claim_next_catalog_vk_delivery(
        worker_id="acceptance-worker",
    )
    assert claimed is not None
    assert property_catalog.mark_catalog_vk_delivery_sending(
        seeded["delivery_id"], worker_id="acceptance-worker",
    )

    with db["connect"]() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE catalog_vk_outbox SET lease_until = NULL WHERE id = %s",
                (seeded["delivery_id"],),
            )
        connection.commit()

    recovered = property_catalog.recover_expired_catalog_vk_deliveries()
    assert len(recovered) == 1
    assert recovered[0]["status"] == "unknown"
    assert _read_statuses(db, seeded["delivery_id"], seeded["listing_id"])[:2] == (
        "unknown", "unknown",
    )


def test_null_notification_sending_lease_is_quarantined_unknown(staging_acceptance_db):
    db = staging_acceptance_db
    seeded = _seed_delivery(db)
    notification_id = uuid4()

    with db["connect"]() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO catalog_vk_notification_outbox (
                    id, delivery_id, telegram_chat_id, message_text,
                    status, lease_owner, lease_until
                )
                VALUES (%s, %s, '123456789', 'Acceptance notification',
                        'sending', 'abandoned-worker', NULL)
                """,
                (notification_id, seeded["delivery_id"]),
            )
        connection.commit()

    claimed = property_catalog.claim_next_catalog_vk_notification(
        worker_id="recovery-worker",
    )
    assert claimed is None

    with db["connect"]() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT status FROM catalog_vk_notification_outbox WHERE id = %s",
                (notification_id,),
            )
            assert cursor.fetchone()[0] == "unknown"
        connection.commit()



def test_outbox_send_transition_rolls_back_when_source_status_conflicts(staging_acceptance_db):
    db = staging_acceptance_db
    seeded = _seed_delivery(db)

    claimed = property_catalog.claim_next_catalog_vk_delivery(
        worker_id="acceptance-worker",
    )
    assert claimed is not None

    with db["connect"]() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE source_listings SET vk_status = 'unknown' WHERE id = %s",
                (seeded["listing_id"],),
            )
        connection.commit()

    changed = property_catalog.mark_catalog_vk_delivery_sending(
        seeded["delivery_id"], worker_id="acceptance-worker",
    )
    assert changed is False
    assert _read_statuses(db, seeded["delivery_id"], seeded["listing_id"])[:2] == (
        "processing", "unknown",
    )
