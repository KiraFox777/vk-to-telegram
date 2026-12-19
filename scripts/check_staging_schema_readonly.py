"""Strict read-only schema contract audit for staging PostgreSQL.

The checker never applies migrations or writes rows. It compares public-schema
columns, key constraints/indexes, and the migration ledger with repository SQL.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

# Running this file directly sets sys.path[0] to scripts/, not the repository
# root. Add the root explicitly so the shared database module is importable.
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT))

import database


# (column_name, information_schema.data_type, is_nullable)
EXPECTED_COLUMNS = {
    "users": {
        "id": ("bigint", "NO"), "role": ("text", "NO"),
        "is_active": ("boolean", "NO"), "display_name": ("text", "YES"),
        "created_at": ("timestamp with time zone", "NO"),
        "updated_at": ("timestamp with time zone", "NO"),
    },
    "user_identities": {
        "id": ("bigint", "NO"), "user_id": ("bigint", "NO"),
        "platform": ("text", "NO"), "platform_user_id": ("text", "NO"),
        "created_at": ("timestamp with time zone", "NO"),
    },
    "jobs": {
        "id": ("uuid", "NO"), "user_id": ("bigint", "YES"),
        "source_platform": ("text", "NO"), "sender_platform_user_id": ("text", "NO"),
        "destination_platform": ("text", "NO"), "destination_peer_id": ("text", "NO"),
        "original_message_id": ("text", "YES"), "external_event_key": ("text", "YES"),
        "source_url": ("text", "NO"), "source": ("text", "YES"),
        "status": ("text", "NO"), "attempts": ("integer", "NO"),
        "lease_until": ("timestamp with time zone", "YES"), "lease_owner": ("text", "YES"),
        "result": ("jsonb", "YES"), "error": ("text", "YES"),
        "created_at": ("timestamp with time zone", "NO"),
        "updated_at": ("timestamp with time zone", "NO"),
        "completed_at": ("timestamp with time zone", "YES"),
    },
    "incoming_events": {
        "platform": ("text", "NO"), "event_key": ("text", "NO"),
        "sender_platform_user_id": ("text", "YES"),
        "received_at": ("timestamp with time zone", "NO"),
        "processed_at": ("timestamp with time zone", "YES"),
        "outcome": ("text", "YES"), "claim_token": ("uuid", "YES"),
    },
    "listing_drafts": {
        "id": ("uuid", "NO"), "user_id": ("bigint", "NO"),
        "job_id": ("uuid", "YES"), "platform": ("text", "NO"),
        "payload": ("jsonb", "NO"), "status": ("text", "NO"),
        "created_at": ("timestamp with time zone", "NO"),
        "updated_at": ("timestamp with time zone", "NO"),
    },
    "processed_listings": {
        "id": ("bigint", "NO"), "source": ("text", "NO"),
        "listing_key": ("text", "NO"), "first_job_id": ("uuid", "YES"),
        "first_seen_at": ("timestamp with time zone", "NO"),
        "last_seen_at": ("timestamp with time zone", "NO"),
    },
    "audit_log": {
        "id": ("bigint", "NO"), "actor_user_id": ("bigint", "YES"),
        "action": ("text", "NO"), "target_user_id": ("bigint", "YES"),
        "details": ("jsonb", "NO"), "created_at": ("timestamp with time zone", "NO"),
    },
    "schema_migrations": {
        "version": ("text", "NO"), "checksum": ("text", "NO"),
        "applied_at": ("timestamp with time zone", "NO"),
    },
    "properties": {
        "id": ("uuid", "NO"), "property_type": ("text", "YES"),
        "deal_type": ("text", "YES"), "country": ("text", "YES"),
        "region": ("text", "YES"), "city": ("text", "YES"),
        "district": ("text", "YES"), "address": ("text", "YES"),
        "normalized_address": ("text", "YES"), "rooms": ("text", "YES"),
        "area": ("text", "YES"), "floor": ("text", "YES"),
        "total_floors": ("text", "YES"), "foreigners_allowed": ("boolean", "YES"),
        "attributes": ("jsonb", "NO"),
        "status": ("text", "NO"), "created_by": ("bigint", "YES"),
        "created_at": ("timestamp with time zone", "NO"),
        "updated_at": ("timestamp with time zone", "NO"),
    },
    "source_listings": {
        "id": ("uuid", "NO"), "property_id": ("uuid", "NO"),
        "platform": ("text", "NO"), "source_url": ("text", "NO"),
        "normalized_url": ("text", "NO"), "external_id": ("text", "YES"),
        "title": ("text", "YES"), "description": ("text", "YES"),
        "price": ("text", "YES"), "currency": ("text", "YES"),
        "contact_phone": ("text", "YES"), "status": ("text", "NO"),
        "payload": ("jsonb", "NO"), "media_status": ("text", "NO"),
        "vk_status": ("text", "NO"), "vk_error": ("text", "YES"),
        "vk_message_ids": ("jsonb", "NO"),
        "vk_sent_at": ("timestamp with time zone", "YES"),
        "first_seen_at": ("timestamp with time zone", "NO"),
        "last_seen_at": ("timestamp with time zone", "NO"),
        "created_at": ("timestamp with time zone", "NO"),
        "updated_at": ("timestamp with time zone", "NO"),
    },
    "property_media": {
        "id": ("uuid", "NO"), "property_id": ("uuid", "NO"),
        "source_listing_id": ("uuid", "YES"), "storage_provider": ("text", "NO"),
        "storage_key": ("text", "NO"), "mime_type": ("text", "NO"),
        "size_bytes": ("bigint", "NO"), "checksum_sha256": ("text", "NO"),
        "sort_order": ("integer", "NO"), "status": ("text", "NO"),
        "created_at": ("timestamp with time zone", "NO"),
    },
    "property_events": {
        "id": ("bigint", "NO"), "property_id": ("uuid", "NO"),
        "actor_user_id": ("bigint", "YES"), "action": ("text", "NO"),
        "changes": ("jsonb", "NO"),
        "created_at": ("timestamp with time zone", "NO"),
    },
    "catalog_vk_outbox": {
        "id": ("uuid", "NO"), "source_listing_id": ("uuid", "NO"),
        "property_id": ("uuid", "NO"), "user_id": ("bigint", "YES"),
        "telegram_chat_id": ("text", "NO"), "draft_id": ("text", "NO"),
        "payload": ("jsonb", "NO"), "status": ("text", "NO"),
        "attempts": ("integer", "NO"), "lease_owner": ("text", "YES"),
        "lease_until": ("timestamp with time zone", "YES"),
        "result": ("jsonb", "NO"), "error": ("text", "YES"),
        "created_at": ("timestamp with time zone", "NO"),
        "updated_at": ("timestamp with time zone", "NO"),
        "completed_at": ("timestamp with time zone", "YES"),
    },
    "catalog_vk_notification_outbox": {
        "id": ("uuid", "NO"), "delivery_id": ("uuid", "NO"),
        "telegram_chat_id": ("text", "NO"), "message_text": ("text", "NO"),
        "status": ("text", "NO"), "attempts": ("integer", "NO"),
        "available_at": ("timestamp with time zone", "NO"),
        "lease_owner": ("text", "YES"), "lease_until": ("timestamp with time zone", "YES"),
        "last_error": ("text", "YES"),
        "created_at": ("timestamp with time zone", "NO"),
        "updated_at": ("timestamp with time zone", "NO"),
        "sent_at": ("timestamp with time zone", "YES"),
    },
    "district_learning_rules": {
        "id": ("bigint", "NO"), "rule_type": ("text", "NO"),
        "normalized_key": ("text", "NO"), "district": ("text", "NO"),
        "created_by": ("bigint", "YES"),
        "created_at": ("timestamp with time zone", "NO"),
    },
    "media_assets": {
        "id": ("uuid", "NO"), "source_platform": ("text", "NO"),
        "source_ref_key": ("text", "NO"), "source_reference": ("jsonb", "NO"),
        "source_listing_id": ("uuid", "YES"), "property_id": ("uuid", "YES"),
        "draft_id": ("text", "YES"), "local_spool_ref": ("text", "YES"),
        "sort_order": ("integer", "NO"), "media_version": ("integer", "NO"),
        "original_filename": ("text", "YES"), "mime_type": ("text", "YES"),
        "size_bytes": ("bigint", "YES"), "checksum_sha256": ("text", "YES"),
        "storage_provider": ("text", "YES"), "storage_key": ("text", "YES"),
        "status": ("text", "NO"), "last_error": ("text", "YES"),
        "created_at": ("timestamp with time zone", "NO"),
        "updated_at": ("timestamp with time zone", "NO"),
        "ready_at": ("timestamp with time zone", "YES"),
    },
    "media_sync_jobs": {
        "id": ("uuid", "NO"), "media_asset_id": ("uuid", "NO"),
        "operation": ("text", "NO"), "idempotency_key": ("text", "NO"),
        "status": ("text", "NO"), "attempts": ("integer", "NO"),
        "max_attempts": ("integer", "NO"),
        "next_attempt_at": ("timestamp with time zone", "NO"),
        "lease_owner": ("text", "YES"), "lease_until": ("timestamp with time zone", "YES"),
        "last_error": ("text", "YES"), "result": ("jsonb", "NO"),
        "created_at": ("timestamp with time zone", "NO"),
        "updated_at": ("timestamp with time zone", "NO"),
        "completed_at": ("timestamp with time zone", "YES"),
    },
}

EXPECTED_CONSTRAINTS = {
    "users_pkey", "user_identities_pkey", "jobs_pkey", "incoming_events_pkey",
    "listing_drafts_pkey", "processed_listings_pkey", "audit_log_pkey",
    "schema_migrations_pkey",
    "user_identities_user_id_fkey", "jobs_user_id_fkey",
    "listing_drafts_user_id_fkey", "listing_drafts_job_id_fkey",
    "processed_listings_first_job_id_fkey", "audit_log_actor_user_id_fkey",
    "audit_log_target_user_id_fkey",
    "user_identities_platform_platform_user_id_key",
    "user_identities_user_id_platform_key", "processed_listings_source_listing_key_key",
    "users_role_check", "user_identities_platform_check",
    "jobs_source_platform_check", "jobs_destination_platform_check",
    "jobs_status_check", "jobs_attempts_check", "incoming_events_platform_check",
    "listing_drafts_platform_check",
    "properties_pkey", "source_listings_pkey", "property_media_pkey",
    "property_events_pkey", "properties_created_by_fkey",
    "district_learning_rules_pkey", "district_learning_rules_created_by_fkey",
    "catalog_vk_outbox_pkey",
    "catalog_vk_outbox_source_listing_id_fkey", "catalog_vk_outbox_property_id_fkey",
    "catalog_vk_outbox_user_id_fkey", "catalog_vk_outbox_status_check",
    "catalog_vk_outbox_attempts_check",
    "catalog_vk_notification_outbox_pkey",
    "catalog_vk_notification_outbox_delivery_id_key",
    "catalog_vk_notification_outbox_delivery_id_fkey",
    "catalog_vk_notification_outbox_status_check",
    "catalog_vk_notification_outbox_attempts_check",
    "district_learning_rules_rule_type_check",
    "district_learning_rules_rule_type_normalized_key_key",
    "source_listings_property_id_fkey", "property_media_property_id_fkey",
    "property_media_source_listing_id_fkey", "property_events_property_id_fkey",
    "property_events_actor_user_id_fkey",
    "source_listings_platform_normalized_url_key",
    "property_media_storage_provider_storage_key_key",
    "property_media_property_id_checksum_sha256_key",
    "properties_status_check", "source_listings_platform_check",
    "source_listings_status_check", "source_listings_media_status_check",
    "source_listings_vk_status_check", "property_media_size_bytes_check",
    "property_media_status_check",
    "media_assets_pkey", "media_sync_jobs_pkey",
    "media_assets_source_listing_id_fkey", "media_assets_property_id_fkey",
    "media_sync_jobs_media_asset_id_fkey",
    "media_assets_source_platform_check", "media_assets_media_version_check",
    "media_assets_sort_order_check", "media_assets_size_bytes_check",
    "media_assets_status_check", "media_assets_check", "media_assets_check1",
    "media_sync_jobs_operation_check", "media_sync_jobs_status_check",
    "media_sync_jobs_attempts_check", "media_sync_jobs_max_attempts_check",
    "media_sync_jobs_check",
    "media_assets_source_platform_source_ref_key_media_version_key",
    "media_sync_jobs_idempotency_key_key",
}

EXPECTED_INDEXES = {
    "idx_user_identities_user_id", "idx_jobs_claim", "idx_jobs_user_created",
    "idx_jobs_lease", "idx_jobs_sending_lease", "uq_jobs_external_event",
    "idx_listing_drafts_user", "idx_audit_log_created",
    "idx_incoming_events_processing_lease",
    "uq_listing_drafts_job", "idx_listing_drafts_status_updated",
    "idx_properties_status_updated", "idx_properties_normalized_address",
    "idx_properties_normalized_address_active",
    "idx_properties_foreigners_allowed",
    "idx_source_listings_property", "idx_source_listings_vk_status",
    "idx_property_media_order", "idx_property_events_property",
    "idx_district_learning_rules_district",
    "idx_catalog_vk_outbox_claim", "idx_catalog_vk_outbox_retry",
    "idx_catalog_vk_outbox_expired_lease", "idx_catalog_vk_outbox_source_created",
    "uq_catalog_vk_outbox_source_active",
    "idx_catalog_vk_notification_claim", "idx_catalog_vk_notification_expired",
    "idx_media_assets_property", "idx_media_assets_source_draft", "idx_media_assets_listing",
    "idx_media_assets_status", "idx_media_sync_jobs_claim",
    "idx_media_sync_jobs_expired_lease", "idx_media_sync_jobs_asset",
}

# Required semantic fragments from the migration contract. PostgreSQL may add
# harmless parentheses/casts, so compare normalized definitions by fragments.
EXPECTED_CONSTRAINT_FRAGMENTS = {
    "users_role_check": ("role", "'admin'", "'moderator'", "'user'"),
    "user_identities_platform_check": ("platform", "'telegram'", "'vk'"),
    "jobs_source_platform_check": ("source_platform", "'telegram'", "'vk'"),
    "jobs_destination_platform_check": ("destination_platform", "'telegram'", "'vk'"),
    "jobs_status_check": ("status", "'pending'", "'processing'", "'sending'", "'done'", "'error'", "'unknown'"),
    "jobs_attempts_check": ("attempts", "0"),
    "incoming_events_platform_check": ("platform", "'telegram'", "'vk'"),
    "listing_drafts_platform_check": ("platform", "'telegram'", "'vk'"),
    "user_identities_user_id_fkey": ("user_id", "users", "id", "cascade"),
    "jobs_user_id_fkey": ("user_id", "users", "id", "set null"),
    "listing_drafts_user_id_fkey": ("user_id", "users", "id", "cascade"),
    "listing_drafts_job_id_fkey": ("job_id", "jobs", "id", "set null"),
    "processed_listings_first_job_id_fkey": ("first_job_id", "jobs", "id", "set null"),
    "audit_log_actor_user_id_fkey": ("actor_user_id", "users", "id", "set null"),
    "audit_log_target_user_id_fkey": ("target_user_id", "users", "id", "set null"),
    "properties_status_check": ("status", "'active'", "'archived'", "'removed'"),
    "source_listings_platform_check": ("platform", "'avito'", "'cian'", "'youla'", "'vk'", "'other'"),
    "source_listings_status_check": ("status", "'active'", "'expired'", "'removed'", "'unknown'"),
    "source_listings_media_status_check": ("media_status", "'none'", "'pending_upload'", "'ready'", "'error'"),
    "source_listings_vk_status_check": ("vk_status", "'pending'", "'sending'", "'sent'", "'error'", "'unknown'", "'blocked'"),
    "property_media_size_bytes_check": ("size_bytes", "0"),
    "property_media_status_check": ("status", "'pending'", "'ready'", "'error'"),
    "district_learning_rules_created_by_fkey": ("created_by", "users", "id", "set null"),
    "district_learning_rules_rule_type_check": ("rule_type", "'address'", "'street'"),
    "catalog_vk_outbox_status_check": ("status", "'pending'", "'processing'", "'sending'", "'sent'", "'partial'", "'error'", "'unknown'", "'blocked'"),
    "catalog_vk_outbox_attempts_check": ("attempts", "0"),
    "catalog_vk_outbox_source_listing_id_fkey": ("source_listing_id", "source_listings", "id", "cascade"),
    "catalog_vk_outbox_property_id_fkey": ("property_id", "properties", "id", "cascade"),
    "catalog_vk_outbox_user_id_fkey": ("user_id", "users", "id", "set null"),
    "catalog_vk_notification_outbox_status_check": ("status", "'pending'", "'sending'", "'sent'", "'error'", "'unknown'", "'failed'"),
    "catalog_vk_notification_outbox_attempts_check": ("attempts", "0"),
    "catalog_vk_notification_outbox_delivery_id_fkey": ("delivery_id", "catalog_vk_outbox", "id", "restrict"),
    "properties_created_by_fkey": ("created_by", "users", "id", "set null"),
    "source_listings_property_id_fkey": ("property_id", "properties", "id", "cascade"),
    "property_media_property_id_fkey": ("property_id", "properties", "id", "cascade"),
    "property_media_source_listing_id_fkey": ("source_listing_id", "source_listings", "id", "set null"),
    "property_events_property_id_fkey": ("property_id", "properties", "id", "cascade"),
    "property_events_actor_user_id_fkey": ("actor_user_id", "users", "id", "set null"),
    "media_assets_source_platform_check": ("source_platform", "'avito'", "'telegram'", "'manual'"),
    "media_assets_sort_order_check": ("sort_order", "0"),
    "media_assets_media_version_check": ("media_version", "0"),
    "media_assets_size_bytes_check": ("size_bytes", "0"),
    "media_assets_status_check": ("status", "'source_pending'", "'ready'", "'source_unavailable'"),
    "media_assets_check": ("checksum_sha256", "^[0-9a-f]{64}$"),
    "media_assets_check1": ("status", "storage_provider", "storage_key", "checksum_sha256"),
    "media_sync_jobs_operation_check": ("operation", "'ingest_source'", "'upload_object'", "'restore_object'"),
    "media_sync_jobs_status_check": ("status", "'pending'", "'leased'", "'succeeded'", "'dead_letter'"),
    "media_sync_jobs_attempts_check": ("attempts", "0"),
    "media_sync_jobs_max_attempts_check": ("max_attempts", "1", "20"),
    "media_sync_jobs_check": ("status", "lease_owner", "lease_until"),
}
EXPECTED_INDEX_FRAGMENTS = {
    "idx_user_identities_user_id": ("user_identities", "user_id"),
    "idx_jobs_claim": ("jobs", "status", "created_at", "where", "pending"),
    "idx_jobs_user_created": ("jobs", "user_id", "created_at"),
    "idx_jobs_lease": ("jobs", "lease_until", "where", "processing"),
    "idx_jobs_sending_lease": ("jobs", "lease_until", "where", "sending"),
    "uq_jobs_external_event": ("unique", "jobs", "source_platform", "external_event_key", "where", "is not null"),
    "idx_listing_drafts_user": ("listing_drafts", "user_id", "updated_at"),
    "idx_audit_log_created": ("audit_log", "created_at"),
    "idx_incoming_events_processing_lease": ("incoming_events", "received_at", "where", "processing"),
    "uq_listing_drafts_job": ("unique", "listing_drafts", "job_id", "where", "job_id is not null"),
    "idx_listing_drafts_status_updated": ("listing_drafts", "status", "updated_at"),
    "idx_properties_status_updated": ("properties", "status", "updated_at"),
    "idx_properties_normalized_address": ("properties", "normalized_address", "where", "active", "is not null"),
    "idx_properties_normalized_address_active": ("properties", "normalized_address", "updated_at", "where", "active", "is not null"),
    "idx_source_listings_property": ("source_listings", "property_id", "last_seen_at"),
    "idx_source_listings_vk_status": ("source_listings", "vk_status", "updated_at", "where", "pending", "error", "unknown", "blocked"),
    "idx_property_media_order": ("property_media", "property_id", "sort_order"),
    "idx_property_events_property": ("property_events", "property_id", "created_at"),
    "idx_district_learning_rules_district": ("district_learning_rules", "district"),
    "idx_catalog_vk_outbox_claim": ("catalog_vk_outbox", "created_at", "id", "where", "pending"),
    "idx_catalog_vk_outbox_retry": ("catalog_vk_outbox", "updated_at", "created_at", "id", "where", "error"),
    "idx_catalog_vk_outbox_expired_lease": ("catalog_vk_outbox", "lease_until", "where", "processing", "sending"),
    "idx_media_assets_property": ("media_assets", "property_id", "created_at", "where", "property_id is not null"),
    "idx_media_assets_source_draft": ("media_assets", "source_platform", "draft_id", "where", "draft_id is not null"),
    "idx_media_assets_listing": ("media_assets", "source_listing_id", "created_at", "where", "source_listing_id is not null"),
    "idx_media_assets_status": ("media_assets", "status", "updated_at", "where", "source_pending"),
    "idx_media_sync_jobs_claim": ("media_sync_jobs", "next_attempt_at", "created_at", "where", "pending", "retry_wait"),
    "idx_media_sync_jobs_expired_lease": ("media_sync_jobs", "lease_until", "created_at", "where", "leased"),
    "idx_media_sync_jobs_asset": ("media_sync_jobs", "media_asset_id", "created_at"),

    "idx_catalog_vk_notification_claim": ("catalog_vk_notification_outbox", "available_at", "created_at", "id", "where", "pending", "error"),
    "idx_catalog_vk_notification_expired": ("catalog_vk_notification_outbox", "lease_until", "where", "sending"),
}

def normalized_definition(value: str) -> str:
    return " ".join(value.lower().replace('"', '').split())


def canonical_constraint_rows(rows):
    """Map PostgreSQL 18's generated media CHECK names to the earlier names."""
    modern_media_names = any(
        row[0] == "media_assets_checksum_sha256_check"
        and row[1] == "c" and row[8] == "media_assets"
        for row in rows
    )
    if not modern_media_names:
        return [row[:8] for row in rows]
    result = []
    aliases = {
        "media_assets_checksum_sha256_check": "media_assets_check",
        "media_assets_check": "media_assets_check1",
    }
    for row in rows:
        if row[1] == "c" and row[8] == "media_assets" and row[0] in aliases:
            row = (aliases[row[0]], *row[1:])
        result.append(row[:8])
    return result

def fail(message: str) -> None:
    print(f"FAIL: {message}")
    raise SystemExit(1)

def load_approved_staging_environment() -> None:
    """Load the isolated local staging env, or validate the injected CI secret."""
    import os
    from worker_config import validate_staging_database_url

    os.environ["WORKER_ENVIRONMENT"] = "staging"
    if os.environ.get("GITHUB_ACTIONS", "").lower() == "true":
        # GitHub Actions injects the approved secret directly; never write it
        # to a workspace file or print it.
        validate_staging_database_url(os.environ.get("DATABASE_URL"))
        return

    from dotenv import load_dotenv
    from worker_config import resolve_worker_env_file

    os.environ["WORKER_ENV_FILE"] = str(REPOSITORY_ROOT / ".env.staging")
    env_file = resolve_worker_env_file(project_dir=REPOSITORY_ROOT)
    if env_file is None:
        raise RuntimeError("The dedicated staging environment file is required")
    load_dotenv(dotenv_path=env_file, override=True)
    os.environ["WORKER_ENVIRONMENT"] = "staging"
    os.environ["WORKER_ENV_FILE"] = str(env_file)
    validate_staging_database_url(os.environ.get("DATABASE_URL"))


def main() -> int:
    load_approved_staging_environment()
    migration_files = sorted(database.DEFAULT_MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql"))
    expected_migrations = {
        # Match database.apply_migrations(): read_text() normalizes CRLF to LF on Windows.
        path.name: hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
        for path in migration_files
    }
    if not expected_migrations:
        fail("No migration files found in checkout")

    problems: list[str] = []
    print("Connecting to approved staging target (credentials suppressed)")
    with database.connect() as connection:
        with connection.transaction():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute("SELECT current_database(), current_schema(), current_setting('transaction_read_only')")
                db_name, schema_name, read_only = cursor.fetchone()
                if db_name != "defaultdb" or schema_name != "public" or read_only != "on":
                    fail("Connected database/schema/read-only guard mismatch")
                print("Target context: defaultdb / public / READ ONLY")

                cursor.execute("""
                    SELECT table_name, column_name, data_type, is_nullable
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                    ORDER BY table_name, ordinal_position
                """)
                actual: dict[str, dict[str, tuple[str, str]]] = {}
                for table, column, data_type, nullable in cursor.fetchall():
                    actual.setdefault(table, {})[column] = (data_type, nullable)

                missing_tables = sorted(set(EXPECTED_COLUMNS) - set(actual))
                extra_tables = sorted(set(actual) - set(EXPECTED_COLUMNS))
                if missing_tables:
                    problems.append(f"missing tables: {missing_tables}")
                if extra_tables:
                    problems.append(f"unexpected public tables: {extra_tables}")

                for table, expected_cols in EXPECTED_COLUMNS.items():
                    if table not in actual:
                        continue
                    actual_cols = actual[table]
                    for column, expected in expected_cols.items():
                        got = actual_cols.get(column)
                        if got != expected:
                            problems.append(f"{table}.{column}: expected {expected}, got {got}")
                    extras = sorted(set(actual_cols) - set(expected_cols))
                    if extras:
                        problems.append(f"{table}: unexpected columns {extras}")
                    print(f"Columns {table}: {len(actual_cols)} inspected")

                cursor.execute("""
                    SELECT
                        c.conname,
                        c.contype,
                        c.convalidated,
                        pg_get_constraintdef(c.oid),
                        ARRAY(
                            SELECT a.attname
                            FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, ord)
                            JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum
                            ORDER BY k.ord
                        ) AS local_columns,
                        CASE WHEN c.confrelid = 0 THEN NULL ELSE
                            (SELECT relname FROM pg_class WHERE oid = c.confrelid) END AS foreign_table,
                        CASE WHEN c.confrelid = 0 THEN NULL ELSE ARRAY(
                            SELECT a.attname
                            FROM unnest(c.confkey) WITH ORDINALITY AS k(attnum, ord)
                            JOIN pg_attribute a ON a.attrelid = c.confrelid AND a.attnum = k.attnum
                            ORDER BY k.ord
                        ) END AS foreign_columns,
                        c.confdeltype,
                        t.relname
                    FROM pg_constraint c
                    JOIN pg_class t ON t.oid = c.conrelid
                    JOIN pg_namespace n ON n.oid = t.relnamespace
                    WHERE n.nspname = 'public'
                """)
                constraint_rows = canonical_constraint_rows(cursor.fetchall())
                actual_constraints = {row[0] for row in constraint_rows}
                invalid_constraints = sorted(row[0] for row in constraint_rows if not row[2])
                constraint_definitions = {row[0]: normalized_definition(row[3]) for row in constraint_rows}
                # Compare key columns and FK targets/actions, not just generated names.
                expected_key_contract = {
                    "users_pkey": ("p", ["id"], None, None, None),
                    "user_identities_pkey": ("p", ["id"], None, None, None),
                    "jobs_pkey": ("p", ["id"], None, None, None),
                    "incoming_events_pkey": ("p", ["platform", "event_key"], None, None, None),
                    "listing_drafts_pkey": ("p", ["id"], None, None, None),
                    "processed_listings_pkey": ("p", ["id"], None, None, None),
                    "audit_log_pkey": ("p", ["id"], None, None, None),
                    "schema_migrations_pkey": ("p", ["version"], None, None, None),
                    "user_identities_user_id_fkey": ("f", ["user_id"], "users", ["id"], "c"),
                    "jobs_user_id_fkey": ("f", ["user_id"], "users", ["id"], "n"),
                    "listing_drafts_user_id_fkey": ("f", ["user_id"], "users", ["id"], "c"),
                    "listing_drafts_job_id_fkey": ("f", ["job_id"], "jobs", ["id"], "n"),
                    "processed_listings_first_job_id_fkey": ("f", ["first_job_id"], "jobs", ["id"], "n"),
                    "audit_log_actor_user_id_fkey": ("f", ["actor_user_id"], "users", ["id"], "n"),
                    "audit_log_target_user_id_fkey": ("f", ["target_user_id"], "users", ["id"], "n"),
                    "user_identities_platform_platform_user_id_key": ("u", ["platform", "platform_user_id"], None, None, None),
                    "user_identities_user_id_platform_key": ("u", ["user_id", "platform"], None, None, None),
                    "processed_listings_source_listing_key_key": ("u", ["source", "listing_key"], None, None, None),
                    "properties_pkey": ("p", ["id"], None, None, None),
                    "source_listings_pkey": ("p", ["id"], None, None, None),
                    "property_media_pkey": ("p", ["id"], None, None, None),
                    "property_events_pkey": ("p", ["id"], None, None, None),
                    "properties_created_by_fkey": ("f", ["created_by"], "users", ["id"], "n"),
                    "source_listings_property_id_fkey": ("f", ["property_id"], "properties", ["id"], "c"),
                    "property_media_property_id_fkey": ("f", ["property_id"], "properties", ["id"], "c"),
                    "property_media_source_listing_id_fkey": ("f", ["source_listing_id"], "source_listings", ["id"], "n"),
                    "property_events_property_id_fkey": ("f", ["property_id"], "properties", ["id"], "c"),
                    "property_events_actor_user_id_fkey": ("f", ["actor_user_id"], "users", ["id"], "n"),
                    "source_listings_platform_normalized_url_key": ("u", ["platform", "normalized_url"], None, None, None),
                    "property_media_storage_provider_storage_key_key": ("u", ["storage_provider", "storage_key"], None, None, None),
                    "property_media_property_id_checksum_sha256_key": ("u", ["property_id", "checksum_sha256"], None, None, None),
                    "media_assets_pkey": ("p", ["id"], None, None, None),
                    "media_sync_jobs_pkey": ("p", ["id"], None, None, None),
                    "media_assets_source_platform_source_ref_key_media_version_key": ("u", ["source_platform", "source_ref_key", "media_version"], None, None, None),
                    "media_sync_jobs_idempotency_key_key": ("u", ["idempotency_key"], None, None, None),
                    "media_assets_source_listing_id_fkey": ("f", ["source_listing_id"], "source_listings", ["id"], "n"),
                    "media_assets_property_id_fkey": ("f", ["property_id"], "properties", ["id"], "n"),
                    "media_sync_jobs_media_asset_id_fkey": ("f", ["media_asset_id"], "media_assets", ["id"], "c"),
                }
                key_mismatches = []
                for row in constraint_rows:
                    name, kind, _, _, local, foreign_table, foreign, delete_action = row
                    expected = expected_key_contract.get(name)
                    if expected and (kind, list(local or []), foreign_table, list(foreign or []) if foreign is not None else None, delete_action if kind == "f" else None) != expected:
                        key_mismatches.append(name)
                missing_keys = sorted(set(expected_key_contract) - actual_constraints)
                if missing_keys:
                    problems.append(f"missing key constraints: {missing_keys}")
                if key_mismatches:
                    problems.append(f"key constraint signature mismatches: {sorted(key_mismatches)}")
                missing_constraints = sorted(EXPECTED_CONSTRAINTS - actual_constraints)
                definition_mismatches = sorted(
                    name for name, fragments in EXPECTED_CONSTRAINT_FRAGMENTS.items()
                    if name in constraint_definitions and not all(
                        fragment in constraint_definitions[name] for fragment in fragments
                    )
                )
                if invalid_constraints:
                    problems.append(f"unvalidated constraints: {invalid_constraints}")
                if missing_constraints:
                    problems.append(f"missing constraints: {missing_constraints}")
                if definition_mismatches:
                    problems.append(f"constraint definition mismatches: {definition_mismatches}")
                print(f"Constraints: {len(actual_constraints)} found; {len(missing_constraints)} required missing; {len(definition_mismatches)} definition mismatches")

                cursor.execute("""
                    SELECT i.relname, x.indisvalid, x.indisready, pg_get_indexdef(i.oid)
                    FROM pg_index x
                    JOIN pg_class i ON i.oid = x.indexrelid
                    JOIN pg_class t ON t.oid = x.indrelid
                    JOIN pg_namespace n ON n.oid = t.relnamespace
                    WHERE n.nspname = 'public'
                """)
                index_rows = cursor.fetchall()
                actual_indexes = {row[0] for row in index_rows}
                invalid_indexes = sorted(name for name, valid, ready, _ in index_rows if not valid or not ready)
                index_definitions = {name: normalized_definition(definition) for name, _, _, definition in index_rows}
                missing_indexes = sorted(EXPECTED_INDEXES - actual_indexes)
                index_definition_mismatches = sorted(
                    name for name, fragments in EXPECTED_INDEX_FRAGMENTS.items()
                    if name in index_definitions and not all(
                        fragment in index_definitions[name] for fragment in fragments
                    )
                )
                if invalid_indexes:
                    problems.append(f"invalid or not-ready indexes: {invalid_indexes}")
                if missing_indexes:
                    problems.append(f"missing indexes: {missing_indexes}")
                if index_definition_mismatches:
                    problems.append(f"index definition mismatches: {index_definition_mismatches}")
                print(f"Indexes: {len(actual_indexes)} found; {len(missing_indexes)} required missing; {len(index_definition_mismatches)} definition mismatches")

                cursor.execute("SELECT version, checksum FROM public.schema_migrations ORDER BY version")
                recorded = {version: checksum for version, checksum in cursor.fetchall()}
                unknown = sorted(set(recorded) - set(expected_migrations))
                pending = sorted(set(expected_migrations) - set(recorded))
                mismatched = sorted(
                    version for version in set(recorded) & set(expected_migrations)
                    if recorded[version] != expected_migrations[version]
                )
                if unknown:
                    problems.append(f"unknown migration versions: {unknown}")
                if pending:
                    problems.append(f"repository migrations not recorded in staging: {pending}")
                if mismatched:
                    problems.append(f"migration checksum mismatches: {mismatched}")
                print(f"Migration ledger: {len(recorded)} recorded; {len(pending)} pending; {len(unknown)} unknown; {len(mismatched)} checksum mismatches")

    if problems:
        for problem in problems:
            print(f"SCHEMA_CONTRACT_ERROR: {problem}")
        fail(f"Schema contract failed with {len(problems)} issue(s)")
    print("PASS: staging schema matches the repository contract")
    return 0

if __name__ == "__main__":
    sys.exit(main())
