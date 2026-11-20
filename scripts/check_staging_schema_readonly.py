"""Strict read-only schema contract audit for staging PostgreSQL.

The checker never applies migrations or writes rows. It compares public-schema
columns, key constraints/indexes, and the migration ledger with repository SQL.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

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
}

EXPECTED_INDEXES = {
    "idx_user_identities_user_id", "idx_jobs_claim", "idx_jobs_user_created",
    "idx_jobs_lease", "idx_jobs_sending_lease", "uq_jobs_external_event",
    "idx_listing_drafts_user", "idx_audit_log_created",
    "idx_incoming_events_processing_lease",
}

def fail(message: str) -> None:
    print(f"FAIL: {message}")
    raise SystemExit(1)

def main() -> int:
    migration_files = sorted(database.DEFAULT_MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql"))
    expected_migrations = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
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

                for table, expected_cols in EXPECTED_COLUMNS.items():
                    if table not in actual:
                        problems.append(f"missing table: {table}")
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
                    SELECT conname, convalidated
                    FROM pg_constraint c
                    JOIN pg_class t ON t.oid = c.conrelid
                    JOIN pg_namespace n ON n.oid = t.relnamespace
                    WHERE n.nspname = 'public'
                """)
                constraint_rows = cursor.fetchall()
                actual_constraints = {row[0] for row in constraint_rows}
                invalid_constraints = sorted(name for name, valid in constraint_rows if not valid)
                missing_constraints = sorted(EXPECTED_CONSTRAINTS - actual_constraints)
                if invalid_constraints:
                    problems.append(f"unvalidated constraints: {invalid_constraints}")
                if missing_constraints:
                    problems.append(f"missing constraints: {missing_constraints}")
                print(f"Constraints: {len(actual_constraints)} found; {len(missing_constraints)} required missing")

                cursor.execute("""
                    SELECT i.relname, x.indisvalid, x.indisready
                    FROM pg_index x
                    JOIN pg_class i ON i.oid = x.indexrelid
                    JOIN pg_class t ON t.oid = x.indrelid
                    JOIN pg_namespace n ON n.oid = t.relnamespace
                    WHERE n.nspname = 'public'
                """)
                index_rows = cursor.fetchall()
                actual_indexes = {row[0] for row in index_rows}
                invalid_indexes = sorted(name for name, valid, ready in index_rows if not valid or not ready)
                missing_indexes = sorted(EXPECTED_INDEXES - actual_indexes)
                if invalid_indexes:
                    problems.append(f"invalid or not-ready indexes: {invalid_indexes}")
                if missing_indexes:
                    problems.append(f"missing indexes: {missing_indexes}")
                print(f"Indexes: {len(actual_indexes)} found; {len(missing_indexes)} required missing")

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
