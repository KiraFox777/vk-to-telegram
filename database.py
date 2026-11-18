"""Optional PostgreSQL connection and explicit schema migrations.

The application keeps using its existing in-memory queue until a later,
separately tested integration step. Importing this module never connects to a DB.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any


DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def get_database_url() -> str:
    return os.getenv("DATABASE_URL", "").strip()


def is_database_configured() -> bool:
    return bool(get_database_url())


def connect():
    """Open a PostgreSQL connection; fail clearly when not configured."""
    database_url = get_database_url()
    if not database_url:
        raise RuntimeError("DATABASE_URL is not configured")

    if not database_url.startswith(("postgres://", "postgresql://")):
        raise RuntimeError("DATABASE_URL must use postgres:// or postgresql://")

    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError(
            "PostgreSQL driver is missing; install requirements.txt"
        ) from exc

    timeout = max(1, int(os.getenv("DATABASE_CONNECT_TIMEOUT", "5")))
    return psycopg.connect(database_url, connect_timeout=timeout)


def check_connection() -> bool:
    """Return True only when the configured database accepts a simple query."""
    with connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            row = cursor.fetchone()
    return bool(row and row[0] == 1)


def apply_migrations(
    migrations_dir: str | Path | None = None,
) -> list[str]:
    """Apply pending SQL migrations once; never called automatically at startup."""
    directory = Path(migrations_dir) if migrations_dir else DEFAULT_MIGRATIONS_DIR
    migration_files = sorted(directory.glob("[0-9][0-9][0-9]_*.sql"))
    applied: list[str] = []

    with connect() as connection:
        with connection.transaction():
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version TEXT PRIMARY KEY,
                        checksum TEXT NOT NULL,
                        applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )

        for migration_file in migration_files:
            sql = migration_file.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
            version = migration_file.name

            with connection.transaction():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT checksum FROM schema_migrations WHERE version = %s",
                        (version,),
                    )
                    existing = cursor.fetchone()

                    if existing:
                        if existing[0] != checksum:
                            raise RuntimeError(
                                f"Applied migration was modified: {version}"
                            )
                        continue

                    cursor.execute(sql)
                    cursor.execute(
                        """
                        INSERT INTO schema_migrations (version, checksum)
                        VALUES (%s, %s)
                        """,
                        (version, checksum),
                    )
                    applied.append(version)

    return applied


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Team bot database maintenance")
    parser.add_argument(
        "command",
        choices=("check", "migrate"),
        help="check the connection or explicitly apply SQL migrations",
    )
    args = parser.parse_args(argv)

    if args.command == "check":
        check_connection()
        print("PostgreSQL connection: OK")
        return 0

    applied = apply_migrations()
    if applied:
        print("Applied migrations: " + ", ".join(applied))
    else:
        print("Database schema is already up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
