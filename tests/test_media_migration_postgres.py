"""Disposable PostgreSQL integration test for the full additive migration chain."""
from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest


ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "migrations"


def test_full_migration_chain_and_media_constraints_on_clean_postgres():
    dsn = os.getenv("TEST_DATABASE_URL", "").strip()
    if not dsn:
        pytest.skip("TEST_DATABASE_URL is only configured by the disposable PostgreSQL workflow")

    with psycopg.connect(dsn) as connection:
        for migration in sorted(MIGRATIONS.glob("[0-9][0-9][0-9]_*.sql")):
            sql = migration.read_text(encoding="utf-8")
            connection.execute(sql, prepare=False)

        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_name IN ('properties', 'source_listings',
                                     'property_media', 'media_assets',
                                     'media_sync_jobs')
                """
            )
            assert {row[0] for row in cursor.fetchall()} == {
                "properties", "source_listings", "property_media",
                "media_assets", "media_sync_jobs",
            }

            property_id = uuid4()
            listing_id = uuid4()
            asset_id = uuid4()
            job_id = uuid4()
            checksum = "a" * 64
            cursor.execute(
                "INSERT INTO properties (id, city, address) VALUES (%s, 'Пенза', 'Тестовая 1')",
                (property_id,),
            )
            cursor.execute(
                """
                INSERT INTO source_listings (
                    id, property_id, platform, source_url, normalized_url
                ) VALUES (%s, %s, 'avito', 'https://example.test/1',
                          'https://example.test/1')
                """,
                (listing_id, property_id),
            )
            cursor.execute(
                """
                INSERT INTO media_assets (
                    id, source_platform, source_ref_key, source_reference,
                    source_listing_id, property_id, draft_id, sort_order,
                    mime_type, size_bytes, checksum_sha256,
                    storage_provider, storage_key, status, ready_at
                ) VALUES (
                    %s, 'telegram', 'test-opaque-ref',
                    '{"kind":"telegram_file_id","file_id":"test-file-id"}'::jsonb,
                    %s, %s, 'test-draft', 0, 'image/jpeg', 123, %s,
                    'cloudru', 'media/test/v1/original.jpg', 'ready', NOW()
                )
                """,
                (asset_id, listing_id, property_id, checksum),
            )
            cursor.execute(
                """
                INSERT INTO media_sync_jobs (
                    id, media_asset_id, operation, idempotency_key,
                    status, attempts, completed_at
                ) VALUES (%s, %s, 'ingest_source', %s, 'succeeded', 1, NOW())
                """,
                (job_id, asset_id, "integration-test-idempotency-key"),
            )

            insert_media = """
                INSERT INTO property_media (
                    id, property_id, source_listing_id, storage_provider,
                    storage_key, mime_type, size_bytes, checksum_sha256,
                    sort_order, status
                ) VALUES (
                    %s, %s, %s, 'cloudru', 'media/test/v1/original.jpg',
                    'image/jpeg', 123, %s, %s, 'ready'
                )
                ON CONFLICT (property_id, checksum_sha256)
                DO UPDATE SET sort_order = EXCLUDED.sort_order
            """
            cursor.execute(insert_media, (uuid4(), property_id, listing_id, checksum, 0))
            cursor.execute(insert_media, (uuid4(), property_id, listing_id, checksum, 7))
            cursor.execute(
                "SELECT count(*), min(sort_order) FROM property_media WHERE property_id = %s",
                (property_id,),
            )
            assert cursor.fetchone() == (1, 7)

            with pytest.raises(psycopg.errors.CheckViolation):
                with connection.transaction():
                    cursor.execute(
                        """
                        INSERT INTO media_assets (
                            id, source_platform, source_ref_key, source_reference,
                            status
                        ) VALUES (%s, 'telegram', 'invalid-ready-ref', '{}'::jsonb, 'ready')
                        """,
                        (uuid4(),),
                    )



def test_media_sync_worker_imports_with_the_dedicated_runtime_dependencies():
    import boto3  # noqa: F401
    import psycopg  # noqa: F401
    import requests  # noqa: F401
    from PIL import Image  # noqa: F401

    import media_repository  # noqa: F401
    import media_storage  # noqa: F401
    import media_sync_executor  # noqa: F401
