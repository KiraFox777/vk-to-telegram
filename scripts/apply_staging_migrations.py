"""Apply repository SQL migrations to the explicitly approved staging DB only.

This command loads only .env.staging and validates its DATABASE_URL against the
hard-coded staging target guard before opening a database connection. It never
prints credentials or connection strings.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    os.environ["WORKER_ENVIRONMENT"] = "staging"
    os.environ["WORKER_ENV_FILE"] = str(ROOT / ".env.staging")

    try:
        from dotenv import load_dotenv
        from worker_config import resolve_worker_env_file, validate_staging_database_url

        env_file = resolve_worker_env_file(project_dir=ROOT)
        if env_file is None:
            raise RuntimeError("The dedicated staging environment file is required")
        load_dotenv(dotenv_path=env_file, override=True)

        # The selected file cannot switch this command into another environment.
        os.environ["WORKER_ENVIRONMENT"] = "staging"
        os.environ["WORKER_ENV_FILE"] = str(env_file)
        validate_staging_database_url(os.environ.get("DATABASE_URL"))

        import database

        applied = database.apply_migrations()
    except Exception as exc:
        # Deliberately suppress exception details that could contain connection data.
        message = str(exc)
        if "DATABASE_URL" in message or "database" in message.lower() or "postgres" in message.lower():
            print(f"STAGING_MIGRATION_FAILED: {message}")
        else:
            print(f"STAGING_MIGRATION_FAILED: {type(exc).__name__}")
        return 1

    if applied:
        print("Applied staging migrations: " + ", ".join(applied))
    else:
        print("Staging database schema is already up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
