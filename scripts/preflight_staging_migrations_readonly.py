"""Read-only migration preflight for the approved staging PostgreSQL target.

This script never creates schema_migrations, applies SQL, or writes rows.
It reports the database fingerprint, recorded checksums, and pending migration
files so an operator can review data-changing migrations before any apply step.
"""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import database


DATA_CHANGING_MIGRATIONS = {
    "008_property_duplicate_matching.sql": (
        "DATA UPDATE: rewrites properties.normalized_address for existing rows; "
        "review row count, lock duration, and backup first."
    ),
    "009_catalog_vk_repeat_publications.sql": (
        "CONSTRAINT CHANGE: drops the old source_listing uniqueness constraint "
        "and creates a partial unique index; inspect duplicates/conflicts first."
    ),
}


def load_approved_staging_environment() -> None:
    from worker_config import validate_staging_database_url

    os.environ["WORKER_ENVIRONMENT"] = "staging"
    if os.environ.get("GITHUB_ACTIONS", "").lower() == "true":
        validate_staging_database_url(os.environ.get("DATABASE_URL"))
        return

    from dotenv import load_dotenv
    from worker_config import resolve_worker_env_file

    os.environ["WORKER_ENV_FILE"] = str(ROOT / ".env.staging")
    env_file = resolve_worker_env_file(project_dir=ROOT)
    if env_file is None:
        raise RuntimeError("Dedicated staging environment file is required")
    load_dotenv(dotenv_path=env_file, override=True)
    os.environ["WORKER_ENVIRONMENT"] = "staging"
    os.environ["WORKER_ENV_FILE"] = str(env_file)
    validate_staging_database_url(os.environ.get("DATABASE_URL"))


def compare_migration_ledger(expected: dict[str, str], recorded: dict[str, str]) -> tuple[list[str], list[str], list[str]]:
    """Return unknown, pending, and checksum-mismatched migration names."""
    unknown = sorted(set(recorded) - set(expected))
    pending = sorted(set(expected) - set(recorded))
    mismatched = sorted(name for name in set(recorded) & set(expected) if recorded[name] != expected[name])
    return unknown, pending, mismatched

def parse_migration_ledger(rows: list[tuple[object, object]]) -> dict[str, str]:
    """Validate raw ledger rows before mapping versions to checksums."""
    if not isinstance(rows, (list, tuple)):
        raise ValueError("Malformed migration ledger rows")

    recorded: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise ValueError("Malformed migration ledger row")
        version, checksum = row
        if not isinstance(version, str) or not version or version != version.strip():
            raise ValueError("Malformed migration ledger version")
        if version in recorded:
            raise ValueError("Duplicate migration ledger version")
        if (
            not isinstance(checksum, str)
            or len(checksum) != 64
            or any(char not in "0123456789abcdef" for char in checksum)
        ):
            raise ValueError("Malformed migration ledger checksum")
        recorded[version] = checksum
    return recorded

REQUIRED_COLUMNS_BY_MIGRATION = {
    "008_property_duplicate_matching.sql": {
        "properties": {"address", "normalized_address", "status", "updated_at"},
    },
    "009_catalog_vk_repeat_publications.sql": {
        "catalog_vk_outbox": {"source_listing_id", "status", "created_at"},
    },
    "010_catalog_vk_notification_outbox.sql": {
        "catalog_vk_outbox": {"id"},
    },
}


def missing_required_columns(
    available: set[tuple[str, str]], required: dict[str, set[str]]
) -> dict[str, list[str]]:
    """Return absent prerequisite columns grouped by table."""
    return {
        table: sorted(columns - {column for found_table, column in available if found_table == table})
        for table, columns in required.items()
        if columns - {column for found_table, column in available if found_table == table}
    }


def main() -> int:
    load_approved_staging_environment()
    migration_files = sorted(
        database.DEFAULT_MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")
    )
    expected = {
        path.name: hashlib.sha256(
            path.read_text(encoding="utf-8").encode("utf-8")
        ).hexdigest()
        for path in migration_files
    }
    if not expected:
        raise RuntimeError("No migration files found")

    problems: list[str] = []
    print("Connecting to approved staging target; credentials are suppressed")
    with database.connect() as connection:
        with connection.transaction():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute(
                    """
                    SELECT current_database(), current_schema(),
                           current_setting('transaction_read_only'),
                           current_setting('server_version_num'),
                           inet_server_addr()::text, inet_server_port()
                    """
                )
                db, schema, read_only, version, address, port = cursor.fetchone()
                if db != "defaultdb" or schema != "public" or read_only != "on":
                    raise RuntimeError("Database identity or READ ONLY guard mismatch")
                print(
                    "TARGET database=defaultdb schema=public READ_ONLY=on "
                    f"server_version_num={version} server_port={port} "
                    f"server_address_present={bool(address)}"
                )

                cursor.execute(
                    "SELECT to_regclass('public.schema_migrations') IS NOT NULL"
                )
                ledger_exists = cursor.fetchone()[0]
                if not ledger_exists:
                    print("LEDGER: schema_migrations table is absent")
                    print("STOP: do not run the generic migration runner; it would "
                          "create the ledger and apply every migration from 001.")
                    return 2

                cursor.execute(
                    "SELECT version, checksum FROM public.schema_migrations ORDER BY version"
                )
                recorded = parse_migration_ledger(cursor.fetchall())

                unknown, pending, mismatched = compare_migration_ledger(expected, recorded)
                print(f"LEDGER recorded={len(recorded)} pending={len(pending)} "
                      f"unknown={len(unknown)} checksum_mismatches={len(mismatched)}")
                for name in pending:
                    risk = DATA_CHANGING_MIGRATIONS.get(name, "DDL migration; inspect SQL.")
                    print(f"PENDING {name}: {risk}")
                for name in mismatched:
                    print(f"CHECKSUM_MISMATCH {name}")
                for name in unknown:
                    print(f"UNKNOWN_RECORDED_VERSION {name}")

                if pending or unknown or mismatched:
                    problems.append("migration ledger does not match this checkout")

                cursor.execute(
                    """
                    SELECT to_regclass('public.catalog_vk_outbox') IS NOT NULL,
                           to_regclass('public.source_listings') IS NOT NULL,
                           to_regclass('public.properties') IS NOT NULL,
                           to_regclass('public.catalog_vk_notification_outbox') IS NOT NULL
                    """
                )
                outbox, listings, properties, notification_outbox = cursor.fetchone()
                print(
                    "PREREQUISITES "
                    f"catalog_vk_outbox={outbox} source_listings={listings} "
                    f"properties={properties} "
                    f"catalog_vk_notification_outbox={notification_outbox}"
                )
                if (
                    "010_catalog_vk_notification_outbox.sql" in pending
                    and notification_outbox
                ):
                    problems.append(
                        "migration 010 target catalog_vk_notification_outbox already exists "
                        "while its ledger entry is pending; inspect schema manually"
                    )
                if "010_catalog_vk_notification_outbox.sql" in pending and not outbox:
                    problems.append("migration 010 prerequisite catalog_vk_outbox is absent")
                if "008_property_duplicate_matching.sql" in pending and not properties:
                    problems.append("migration 008 prerequisite properties is absent")
                if "009_catalog_vk_repeat_publications.sql" in pending and not listings:
                    problems.append("migration 009 prerequisite source_listings is absent")

                # Check required columns before issuing impact queries. A table-only
                # check is insufficient: older/incomplete schemas may lack columns.
                required_tables = {
                    table
                    for migration in pending
                    for table in REQUIRED_COLUMNS_BY_MIGRATION.get(migration, {})
                }
                available_columns: set[tuple[str, str]] = set()
                if required_tables:
                    cursor.execute(
                        """
                        SELECT table_name, column_name
                        FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = ANY(%s)
                        """,
                        (sorted(required_tables),),
                    )
                    available_columns = set(cursor.fetchall())

                columns_ready: dict[str, bool] = {}
                for migration in pending:
                    required = REQUIRED_COLUMNS_BY_MIGRATION.get(migration, {})
                    missing = missing_required_columns(available_columns, required)
                    columns_ready[migration] = not missing
                    for table, columns in missing.items():
                        problems.append(
                            f"migration {migration[:3]} prerequisite columns "
                            f"missing on {table}: {', '.join(columns)}"
                        )

                if (
                    "010_catalog_vk_notification_outbox.sql" in pending
                    and outbox
                    and columns_ready.get("010_catalog_vk_notification_outbox.sql", False)
                ):
                    cursor.execute(
                        """
                        SELECT EXISTS (
                            SELECT 1
                            FROM information_schema.table_constraints tc
                            JOIN information_schema.key_column_usage kcu
                              USING (constraint_catalog, constraint_schema,
                                     constraint_name, table_schema, table_name)
                            WHERE tc.table_schema = 'public'
                              AND tc.table_name = 'catalog_vk_outbox'
                              AND tc.constraint_type IN ('PRIMARY KEY', 'UNIQUE')
                            GROUP BY tc.constraint_name
                            HAVING count(*) = 1
                               AND bool_or(kcu.column_name = 'id')
                        )
                        """
                    )
                    if not cursor.fetchone()[0]:
                        problems.append(
                            "migration 010 prerequisite catalog_vk_outbox.id "
                            "is not backed by a single-column primary/unique constraint"
                        )

                # Read-only impact checks for migrations that can touch populated data.
                if (
                    "008_property_duplicate_matching.sql" in pending
                    and properties
                    and columns_ready.get("008_property_duplicate_matching.sql", False)
                ):
                    cursor.execute(
                        "SELECT count(*) FROM public.properties "
                        "WHERE normalized_address IS NOT NULL OR "
                        "(address IS NOT NULL AND btrim(address) <> '')"
                    )
                    affected = cursor.fetchone()[0]
                    print(f"IMPACT migration_008_candidate_rows={affected}")

                if (
                    "009_catalog_vk_repeat_publications.sql" in pending
                    and columns_ready.get("009_catalog_vk_repeat_publications.sql", False)
                ):
                    if not outbox:
                        problems.append("migration 009 prerequisite catalog_vk_outbox is absent")
                    else:
                        cursor.execute(
                            """
                            SELECT count(*) FROM (
                                SELECT source_listing_id
                                FROM public.catalog_vk_outbox
                                WHERE source_listing_id IS NOT NULL
                                  AND status IN ('pending', 'processing', 'sending', 'unknown')
                                GROUP BY source_listing_id
                                HAVING count(*) > 1
                            ) AS duplicate_active_sources
                            """
                        )
                        conflicts = cursor.fetchone()[0]
                        print(f"IMPACT migration_009_active_source_conflicts={conflicts}")
                        if conflicts:
                            problems.append(
                                "migration 009 partial unique index would conflict "
                                f"with {conflicts} source_listing_id group(s)"
                            )

    if problems:
        for problem in problems:
            print(f"PREFLIGHT_BLOCKED: {problem}")
        return 2
    print("PREFLIGHT_PASS: ledger matches repository; this does not authorize migration.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        # Never print exception details; they may contain connection material.
        print(f"PREFLIGHT_FAILED: {type(exc).__name__}")
        raise SystemExit(1)
