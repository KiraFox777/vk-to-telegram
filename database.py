"""Optional PostgreSQL connection and explicit schema migrations.

The application keeps using its existing in-memory queue until a later,
separately tested integration step. Importing this module never connects to a DB.
"""
from __future__ import annotations

import atexit
import hashlib
import logging
import os
import time
from pathlib import Path

from worker_config import resolve_database_environment, validate_staging_database_url


DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

# The staging web process opts into a small per-process pool. Production and
# local workers retain the legacy direct-connection path unless explicitly
# configured, so this optimization cannot change production behavior.
import threading


_logger = logging.getLogger("app")
_logger.setLevel(logging.INFO)

_pool_lock = threading.Lock()
_connection_pool = None
_connection_pool_url = None


def close_connection_pool() -> None:
    """Close the per-process PostgreSQL pool before interpreter shutdown."""
    global _connection_pool, _connection_pool_url

    with _pool_lock:
        pool = _connection_pool
        _connection_pool = None
        _connection_pool_url = None

    if pool is None:
        return

    try:
        pool.close()
        _logger.info("STAGING_DB_POOL_CLOSED")
    except Exception as exc:
        # Never emit driver/pool exception text: it may contain DSN details.
        _logger.error(
            "STAGING_DB_POOL_CLOSE_FAILED error_type=%s",
            type(exc).__name__,
        )


atexit.register(close_connection_pool)


class _PooledConnection:
    """Return a psycopg connection to its pool when callers close it."""

    def __init__(self, pool, connection):
        self._pool = pool
        self._connection = connection
        self._returned = False

    def __getattr__(self, name):
        return getattr(self._connection, name)

    def close(self):
        if not self._returned:
            self._returned = True
            self._pool.putconn(self._connection)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            if exc_type is None:
                if self._connection.info.transaction_status != 0:
                    self._connection.commit()
            else:
                self._connection.rollback()
        finally:
            self.close()
        return False


def _pooled_connection(database_url: str, timeout: int):
    global _connection_pool, _connection_pool_url
    try:
        from psycopg_pool import ConnectionPool
    except ImportError as exc:
        raise RuntimeError(
            "PostgreSQL pool driver is missing; install psycopg-pool"
        ) from exc

    try:
        with _pool_lock:
            if _connection_pool is None or _connection_pool_url != database_url:
                if _connection_pool is not None:
                    _connection_pool.close()
                _connection_pool = ConnectionPool(
                    conninfo=database_url,
                    min_size=1,
                    max_size=4,
                    timeout=timeout,
                    kwargs={"connect_timeout": timeout, "application_name": "kiraf-staging"},
                    open=False,
                )
                _connection_pool.open(wait=True)
                _connection_pool_url = database_url
            pool = _connection_pool
    except Exception:
        raise RuntimeError("Staging PostgreSQL pool initialization failed") from None

    checkout_started = time.perf_counter()
    try:
        connection = pool.getconn(timeout=timeout)
    except Exception as exc:
        _logger.error(
            "STAGING_DB_POOL_CHECKOUT outcome=error error_type=%s",
            type(exc).__name__,
        )
        raise RuntimeError("Staging PostgreSQL pool is unavailable") from None
    checkout_ms = (time.perf_counter() - checkout_started) * 1000
    _logger.info(
        "STAGING_DB_POOL_CHECKOUT outcome=ok duration_ms=%.1f",
        checkout_ms,
    )
    return _PooledConnection(pool, connection)




def warm_database_drivers() -> None:
    """Import configured PostgreSQL drivers synchronously during app startup.

    This performs no network or database operation. The staging dependency
    probe runs in a background thread, so warming imports first prevents the
    first webhook request from blocking on Python's module import lock.
    """
    import psycopg  # noqa: F401

    try:
        environment = resolve_database_environment()
    except ValueError:
        return

    pool_enabled = os.getenv("DATABASE_POOL_ENABLED", "false").strip().lower() in {
        "1", "true", "yes", "on",
    }
    if environment == "staging" and pool_enabled:
        from psycopg_pool import ConnectionPool  # noqa: F401


def get_database_url() -> str:
    return os.getenv("DATABASE_URL", "").strip()


def is_database_configured() -> bool:
    return bool(get_database_url())


def connect():
    """Open a PostgreSQL connection; fail clearly when not configured."""
    try:
        environment = resolve_database_environment()
    except ValueError as exc:
        raise RuntimeError(str(exc)) from None

    raw_database_url = os.getenv("DATABASE_URL", "")
    database_url = get_database_url()
    if not database_url:
        raise RuntimeError("DATABASE_URL is not configured")

    if environment == "staging":
        try:
            validate_staging_database_url(raw_database_url)
        except ValueError as exc:
            raise RuntimeError(str(exc)) from None

    if not database_url.startswith(("postgres://", "postgresql://")):
        raise RuntimeError("DATABASE_URL must use postgres:// or postgresql://")

    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError(
            "PostgreSQL driver is missing; install requirements.txt"
        ) from exc

    timeout = max(1, int(os.getenv("DATABASE_CONNECT_TIMEOUT", "5")))
    if (
        environment == "staging"
        and os.getenv("DATABASE_POOL_ENABLED", "false").strip().lower()
        in {"1", "true", "yes", "on"}
    ):
        return _pooled_connection(database_url, timeout)
    try:
        return psycopg.connect(database_url, connect_timeout=timeout)
    except Exception:
        if environment == "staging":
            raise RuntimeError("Staging PostgreSQL connection failed") from None
        raise RuntimeError("PostgreSQL connection failed") from None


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
