"""Back up approved staging public schema, restore it locally, then encrypt it."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg
from psycopg import sql
from worker_config import validate_staging_database_url


def command(args):
    result = subprocess.run(args, capture_output=True, timeout=180, check=False)
    if result.returncode:
        # pg_dump/restore errors may contain private connection or row data.
        raise RuntimeError(f"Backup command failed: {args[0]}")


def inventory(connection):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
        )
        tables = [row[0] for row in cursor.fetchall()]
        counts = {}
        for table in tables:
            cursor.execute(sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table)))
            counts[table] = cursor.fetchone()[0]
        cursor.execute("SELECT version, checksum FROM public.schema_migrations ORDER BY version")
        return {"counts": counts, "migrations": [list(row) for row in cursor.fetchall()]}


def main():
    url = os.environ.get("DATABASE_URL", "")
    validate_staging_database_url(url)
    destination = Path(os.environ["STAGING_BACKUP_DIR"]).resolve()
    destination.mkdir(parents=True, exist_ok=False)
    archive = destination / "staging.dump"
    encrypted = destination / "staging.dump.cms"
    container = "kiraf-staging-restore-" + str(os.environ["GITHUB_RUN_ID"])
    image = "postgres:18"
    command(["docker", "pull", image])
    with psycopg.connect(url, connect_timeout=10) as connection:
        with connection.transaction():
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            connection.execute("SET LOCAL statement_timeout = '60s'")
            snapshot = connection.execute("SELECT pg_export_snapshot()").fetchone()[0]
            expected = inventory(connection)
            dump_snapshot(destination, image, snapshot)

    try:
        command([
            "docker", "run", "--detach", "--name", container,
            "-e", "POSTGRES_PASSWORD=restore-test-only",
            "-p", "127.0.0.1:55432:5432", image,
        ])
        restored = None
        for _ in range(45):
            try:
                restored = psycopg.connect(
                    host="127.0.0.1", port=55432, dbname="postgres",
                    user="postgres", password="restore-test-only", connect_timeout=2,
                )
                break
            except psycopg.OperationalError:
                time.sleep(1)
        if restored is None:
            raise RuntimeError("Restore database did not start")
        with restored:
            command(["docker", "cp", str(archive), f"{container}:/staging.dump"])
            command([
                "docker", "exec", container, "pg_restore", "-U", "postgres",
                "--dbname=postgres", "--clean", "--if-exists",
                "--no-owner", "--no-acl", "--exit-on-error",
                "/staging.dump",
            ])
            actual = inventory(restored)
        if actual != expected:
            raise RuntimeError("Restored table counts or migration ledger differ")
        command([
            "openssl", "cms", "-encrypt", "-aes-256-gcm", "-binary",
            "-outform", "DER", "-in", str(archive), "-out", str(encrypted),
            str(ROOT / "scripts/staging_backup_recipient.pem"),
        ])
        manifest = {
            "source_sha": os.environ["GITHUB_SHA"],
            "database": "approved staging defaultdb/public",
            "restored_and_verified": True,
            "inventory": expected,
            "sha256": hashlib.sha256(encrypted.read_bytes()).hexdigest(),
        }
        (destination / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        print(f"BACKUP_VERIFIED restored_tables={len(expected['counts'])} encrypted=true")
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=30)
        archive.unlink(missing_ok=True)


def dump_snapshot(destination, image, snapshot):
    environment = dict(os.environ, SNAPSHOT=snapshot)
    result = subprocess.run([
        "docker", "run", "--rm", "-e", "DATABASE_URL", "-e", "SNAPSHOT",
        "--user", f"{os.getuid()}:{os.getgid()}",
        "-v", f"{destination}:/backup", image, "bash", "-euc",
        'pg_dump "$DATABASE_URL" --snapshot="$SNAPSHOT" --schema=public '
        '--format=custom --no-owner --no-acl --file=/backup/staging.dump',
    ], env=environment, capture_output=True, timeout=180)
    if result.returncode:
        raise RuntimeError("Staging dump failed")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"BACKUP_FAILED: {type(exc).__name__}")
        raise SystemExit(1)
