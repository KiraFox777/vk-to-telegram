"""Read-only migration preflight for the approved staging PostgreSQL target.

This script never creates schema_migrations, applies SQL, or writes rows.
It reports the database fingerprint, recorded checksums, and pending migration
files so an operator can review data-changing migrations before any apply step.

Modes:
- strict (default): requires full ledger match, blocks any pending/unknown/checksum drift
- apply-readiness: allows ONLY 010/011 as pending with strict prerequisite checks
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import database
from scripts.check_staging_schema_readonly import EXPECTED_COLUMNS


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

# Migrations allowed as pending in apply-readiness mode
ALLOWED_PENDING_APPLY_READINESS = frozenset({
    "010_catalog_vk_notification_outbox.sql",
    "011_media_ingestion.sql",
})

# Prerequisites for 010/011
PREREQUISITE_TABLES_010 = frozenset({"catalog_vk_outbox"})
PREREQUISITE_TABLES_011 = frozenset({"source_listings", "properties"})

# Columns required for FK validation
REQUIRED_COLUMNS_010 = {
    "catalog_vk_outbox": {"id"},
}
REQUIRED_COLUMNS_011 = {
    "source_listings": {"id", "property_id"},
    "properties": {"id"},
}

# Tables that must NOT exist when 010/011 are pending (CREATE TABLE IF NOT EXISTS would silently skip)
CONFLICTING_TABLES_010 = frozenset({"catalog_vk_notification_outbox"})
CONFLICTING_TABLES_011 = frozenset({"media_assets", "media_sync_jobs"})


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
    "011_media_ingestion.sql": {
        "source_listings": {"id", "property_id"},
        "properties": {"id"},
    },
}


def check_fk_target_single_column(
    cursor, table: str, column: str
) -> bool:
    """Verify the FK target table has a single-column primary/unique constraint on the referenced column."""
    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              USING (constraint_catalog, constraint_schema,
                     constraint_name, table_schema, table_name)
            WHERE tc.table_schema = 'public'
              AND tc.table_name = %s
              AND tc.constraint_type IN ('PRIMARY KEY', 'UNIQUE')
            GROUP BY tc.constraint_name
            HAVING count(*) = 1
               AND bool_or(kcu.column_name = %s)
        )
        """,
        (table, column),
    )
    return cursor.fetchone()[0]


def check_conflicting_tables_exist(cursor, tables: frozenset[str]) -> list[str]:
    """Return list of tables from the set that already exist in the database."""
    if not tables:
        return []
    placeholders = ", ".join(["%s"] * len(tables))
    cursor.execute(
        f"""
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public'
          AND table_name IN ({placeholders})
        """,
        tuple(sorted(tables)),
    )
    return [row[0] for row in cursor.fetchall()]


def recorded_target_problems(cursor, recorded: dict[str, str], present: dict[str, bool]) -> list[str]:
    """Check the existing 010/011 tables before allowing any further migration."""
    problems = []
    targets = set()
    for migration, tables in (
        ("010_catalog_vk_notification_outbox.sql", CONFLICTING_TABLES_010),
        ("011_media_ingestion.sql", CONFLICTING_TABLES_011),
    ):
        if migration not in recorded:
            continue
        for table in sorted(tables):
            if not present[table]:
                problems.append(f"migration {migration[:3]} recorded but public.{table} is absent")
            else:
                targets.add(table)

    if not targets:
        return problems

    # A name alone can also resolve to a view. Require visible base tables
    # and reuse the strict audit's types and nullability for their columns.
    cursor.execute(
        """
        SELECT c.table_name, c.column_name, c.data_type, c.is_nullable
        FROM information_schema.columns AS c
        JOIN information_schema.tables AS t
          ON t.table_schema = c.table_schema AND t.table_name = c.table_name
        WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE'
          AND c.table_name = ANY(%s)
        """,
        (sorted(targets),),
    )
    actual = {name: {} for name in targets}
    for table, column, kind, nullable in cursor.fetchall():
        actual[table][column] = (kind, nullable)
    for table in sorted(targets):
        if not actual[table]:
            problems.append(f"no visible base table public.{table} for recorded migration")
            continue
        contract = EXPECTED_COLUMNS[table]
        for column, expected in contract.items():
            if actual[table].get(column) != expected:
                problems.append(f"recorded migration column missing or incompatible: {table}.{column}")
        if set(actual[table]) - set(contract):
            problems.append(f"unexpected columns in recorded migration table {table}")
    return problems


def run_apply_readiness_preflight(
    connection, expected: dict[str, str], recorded: dict[str, str]
) -> tuple[bool, list[str], list[str]]:
    """
    Run apply-readiness preflight checks.

    Returns:
        (ready, allowed_pending, problems)
        - ready: True if all checks pass
        - allowed_pending: list of pending migration names that are allowed (subset of 010/011)
        - problems: list of blocking issue descriptions
    """
    problems: list[str] = []
    allowed_pending: list[str] = []

    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")

        # Check ledger exists
        cursor.execute(
            "SELECT to_regclass('public.schema_migrations') IS NOT NULL"
        )
        ledger_exists = cursor.fetchone()[0]
        if not ledger_exists:
            problems.append("schema_migrations table is absent; ledger required for apply-readiness")
            return False, [], problems

        # Unknown versions and checksum mismatches are always blocking
        unknown = sorted(set(recorded) - set(expected))
        mismatched = sorted(name for name in set(recorded) & set(expected) if recorded[name] != expected[name])
        if unknown:
            problems.append(f"unknown migration versions recorded: {unknown}")
        if mismatched:
            problems.append(f"checksum mismatches: {mismatched}")

        # Pending migrations
        pending = sorted(set(expected) - set(recorded))

        # In apply-readiness mode, only 010 and 011 are allowed as pending
        disallowed_pending = [p for p in pending if p not in ALLOWED_PENDING_APPLY_READINESS]
        if disallowed_pending:
            problems.append(f"pending migrations not allowed in apply-readiness mode: {disallowed_pending}")

        allowed_pending = [p for p in pending if p in ALLOWED_PENDING_APPLY_READINESS]

        # Check prerequisite tables exist
        cursor.execute(
            """
            SELECT to_regclass('public.catalog_vk_outbox') IS NOT NULL,
                   to_regclass('public.source_listings') IS NOT NULL,
                   to_regclass('public.properties') IS NOT NULL,
                   to_regclass('public.catalog_vk_notification_outbox') IS NOT NULL,
                   to_regclass('public.media_assets') IS NOT NULL,
                   to_regclass('public.media_sync_jobs') IS NOT NULL
            """
        )
        outbox, listings, properties, notification_outbox, media_assets, media_sync_jobs = cursor.fetchone()

        prerequisites = {
            "catalog_vk_outbox": outbox,
            "source_listings": listings,
            "properties": properties,
            "catalog_vk_notification_outbox": notification_outbox,
            "media_assets": media_assets,
            "media_sync_jobs": media_sync_jobs,
        }
        problems.extend(recorded_target_problems(cursor, recorded, prerequisites))

        # Check required columns for pending migrations
        required_tables = set()
        for migration in allowed_pending:
            required_tables.update(REQUIRED_COLUMNS_BY_MIGRATION.get(migration, {}).keys())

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
        for migration in allowed_pending:
            required = REQUIRED_COLUMNS_BY_MIGRATION.get(migration, {})
            missing_by_table = {}
            for table, columns in required.items():
                missing = columns - {col for found_table, col in available_columns if found_table == table}
                if missing:
                    missing_by_table[table] = sorted(missing)
            columns_ready[migration] = not missing_by_table
            for table, columns in missing_by_table.items():
                problems.append(
                    f"migration {migration[:3]} prerequisite columns missing on {table}: {', '.join(columns)}"
                )

        # 010-specific checks
        if "010_catalog_vk_notification_outbox.sql" in allowed_pending:
            if not outbox:
                problems.append("migration 010 prerequisite catalog_vk_outbox is absent")
            elif columns_ready.get("010_catalog_vk_notification_outbox.sql", False):
                if not check_fk_target_single_column(cursor, "catalog_vk_outbox", "id"):
                    problems.append(
                        "migration 010 prerequisite catalog_vk_outbox.id "
                        "is not backed by a single-column primary/unique constraint"
                    )
            if notification_outbox:
                problems.append(
                    "migration 010 target catalog_vk_notification_outbox already exists "
                    "while its ledger entry is pending; inspect schema manually"
                )

        # 011-specific checks
        if "011_media_ingestion.sql" in allowed_pending:
            if not listings:
                problems.append("migration 011 prerequisite source_listings is absent")
            if not properties:
                problems.append("migration 011 prerequisite properties is absent")
            # Check FK columns exist on source_listings and properties
            if columns_ready.get("011_media_ingestion.sql", False):
                # Verify FK targets have single-column primary/unique constraints
                if not check_fk_target_single_column(cursor, "source_listings", "id"):
                    problems.append(
                        "migration 011 prerequisite source_listings.id "
                        "is not backed by a single-column primary/unique constraint"
                    )
                if not check_fk_target_single_column(cursor, "properties", "id"):
                    problems.append(
                        "migration 011 prerequisite properties.id "
                        "is not backed by a single-column primary/unique constraint"
                    )
            # Check conflicting tables don't exist
            conflicts_011 = check_conflicting_tables_exist(cursor, CONFLICTING_TABLES_011)
            if conflicts_011:
                problems.append(
                    f"migration 011 conflicting tables already exist: {conflicts_011}; "
                    "CREATE TABLE IF NOT EXISTS would silently skip them"
                )

    ready = len(problems) == 0
    return ready, allowed_pending, problems


def missing_required_columns(
    available: set[tuple[str, str]], required: dict[str, set[str]]
) -> dict[str, list[str]]:
    """Return absent prerequisite columns grouped by table."""
    return {
        table: sorted(columns - {column for found_table, column in available if found_table == table})
        for table, columns in required.items()
        if columns - {column for found_table, column in available if found_table == table}
    }


def run_strict_preflight(
    connection, expected: dict[str, str], recorded: dict[str, str]
) -> tuple[bool, list[str]]:
    """
    Run strict preflight checks (default mode).

    Returns:
        (passed, problems)
        - passed: True if ledger matches repository exactly (no pending/unknown/mismatched)
        - problems: list of blocking issue descriptions
    """
    problems: list[str] = []

    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")

        # Check ledger exists
        cursor.execute(
            "SELECT to_regclass('public.schema_migrations') IS NOT NULL"
        )
        ledger_exists = cursor.fetchone()[0]
        if not ledger_exists:
            problems.append("schema_migrations table is absent; strict mode requires existing ledger")
            return False, problems

        # Unknown versions and checksum mismatches are always blocking
        unknown = sorted(set(recorded) - set(expected))
        mismatched = sorted(name for name in set(recorded) & set(expected) if recorded[name] != expected[name])
        if unknown:
            problems.append(f"unknown migration versions recorded: {unknown}")
        if mismatched:
            problems.append(f"checksum mismatches: {mismatched}")

        # Pending migrations are blocking in strict mode
        pending = sorted(set(expected) - set(recorded))
        if pending:
            problems.append(f"pending migrations not applied: {pending}")

        # Print ledger status
        print(f"LEDGER recorded={len(recorded)} pending={len(pending)} "
              f"unknown={len(unknown)} checksum_mismatches={len(mismatched)}")
        for name in pending:
            risk = DATA_CHANGING_MIGRATIONS.get(name, "DDL migration; inspect SQL.")
            print(f"PENDING {name}: {risk}")
        for name in mismatched:
            print(f"CHECKSUM_MISMATCH {name}")
        for name in unknown:
            print(f"UNKNOWN_RECORDED_VERSION {name}")

    passed = len(problems) == 0
    return passed, problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only staging migration preflight")
    parser.add_argument(
        "--mode",
        choices=["strict", "apply-readiness"],
        default="strict",
        help="Preflight mode: strict (full ledger match) or apply-readiness (allow 010/011 pending with checks)",
    )
    args = parser.parse_args()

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
                    if args.mode == "strict":
                        print("STOP: do not run the generic migration runner; it would "
                              "create the ledger and apply every migration from 001.")
                        return 2
                    # In apply-readiness mode, missing ledger is also blocking
                    print("PREFLIGHT_BLOCKED: schema_migrations table is absent; ledger required for apply-readiness")
                    return 2

                cursor.execute(
                    "SELECT version, checksum FROM public.schema_migrations ORDER BY version"
                )
                recorded = parse_migration_ledger(cursor.fetchall())

                if args.mode == "strict":
                    passed, problems = run_strict_preflight(connection, expected, recorded)
                    if problems:
                        for problem in problems:
                            print(f"PREFLIGHT_BLOCKED: {problem}")
                        return 2
                    print("PREFLIGHT_PASS: ledger matches repository; this does not authorize migration.")
                    return 0
                else:
                    # apply-readiness mode
                    ready, allowed_pending, problems = run_apply_readiness_preflight(connection, expected, recorded)
                    if problems:
                        for problem in problems:
                            print(f"PREFLIGHT_BLOCKED: {problem}")
                        return 2
                    if allowed_pending:
                        print(f"PREFLIGHT_READY: allowed pending migrations for apply: {', '.join(allowed_pending)}")
                    else:
                        print("PREFLIGHT_READY: no pending migrations allowed in apply-readiness mode")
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
