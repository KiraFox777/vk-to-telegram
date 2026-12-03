"""Disposable PostgreSQL integration test for the full additive migration chain."""
from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest


ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "migrations"


def test_full_migration_chain_and_media_constraints_on_clean_postgres(monkeypatch):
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

            # Exercise the actual repository SQL against PostgreSQL, not only
            # migration shape: duplicate enqueue, claim, verified completion,
            # property_media linking, and terminal retry state.
            import media_repository as media

            # Direct local Worker upload is completed without inventing a queue lease.
            local_checksum = "d" * 64
            local_intent = media.enqueue_media_asset(
                source_platform="avito",
                source_ref_key="repository-local-upload-test",
                source_reference={
                    "kind": "local_worker_upload",
                    "worker_job_id": "integration-worker-job",
                    "photo_index": 0,
                },
                operation="upload_object",
                source_listing_id=str(listing_id),
                property_id=str(property_id),
                draft_id="repository-local-upload-draft",
                mime_type="image/jpeg",
                size_bytes=321,
                checksum_sha256=local_checksum,
                sort_order=2,
                connection=connection,
            )
            local_key = f"media/{local_intent['asset_id']}/v1/original.jpg"
            assert local_intent["status"] == "upload_pending"
            assert media.complete_direct_media_upload(
                local_intent["asset_id"], storage_provider="cloudru",
                storage_key=local_key, size_bytes=321,
                checksum_sha256=local_checksum, mime_type="image/jpeg",
                connection=connection,
            ) is True
            assert media.get_media_asset(
                local_intent["asset_id"], connection=connection,
            )["status"] == "ready"
            cursor.execute(
                "SELECT status, attempts FROM media_sync_jobs WHERE media_asset_id = %s",
                (local_intent["asset_id"],),
            )
            assert cursor.fetchone() == ("succeeded", 0)
            cursor.execute(
                "SELECT count(*), min(sort_order) FROM property_media WHERE property_id = %s AND checksum_sha256 = %s",
                (property_id, local_checksum),
            )
            assert cursor.fetchone() == (1, 2)
            assert media.complete_direct_media_upload(
                local_intent["asset_id"], storage_provider="cloudru",
                storage_key=local_key, size_bytes=321,
                checksum_sha256=local_checksum, mime_type="image/jpeg",
                connection=connection,
            ) is True

            source_ref = "repository-test-opaque-ref"
            enqueue_args = {
                "source_platform": "telegram",
                "source_ref_key": source_ref,
                "source_reference": {
                    "kind": "telegram_file_id",
                    "file_id": "integration-test-file-id",
                },
                "source_listing_id": str(listing_id),
                "property_id": str(property_id),
                "draft_id": "repository-integration-draft",
                "connection": connection,
            }
            first = media.enqueue_media_asset(**enqueue_args)
            second = media.enqueue_media_asset(**enqueue_args)
            assert first["asset_id"] == second["asset_id"]
            assert first["queued"] is True and second["queued"] is True
            cursor.execute(
                "SELECT count(*) FROM media_sync_jobs WHERE media_asset_id = %s",
                (first["asset_id"],),
            )
            assert cursor.fetchone()[0] == 1

            # A matching retry may enrich previously unknown immutable metadata,
            # but a reused idempotency key with a different payload must conflict.
            enriched_args = dict(enqueue_args)
            enriched_args.update(
                mime_type="image/jpeg", size_bytes=123,
                checksum_sha256="a" * 64,
            )
            enriched = media.enqueue_media_asset(**enriched_args)
            assert enriched["asset_id"] == first["asset_id"]
            enriched_asset = media.get_media_asset(first["asset_id"], connection=connection)
            assert enriched_asset["mime_type"] == "image/jpeg"
            assert enriched_asset["size_bytes"] == 123
            assert enriched_asset["checksum_sha256"] == "a" * 64

            conflicting_args = dict(enriched_args)
            conflicting_args["checksum_sha256"] = "f" * 64
            with pytest.raises(media.MediaRepositoryError, match="idempotency key"):
                media.enqueue_media_asset(**conflicting_args)
            cursor.execute(
                "SELECT count(*) FROM media_sync_jobs WHERE media_asset_id = %s",
                (first["asset_id"],),
            )
            assert cursor.fetchone()[0] == 1

            claimed = media.claim_next_media_sync_job(
                worker_id="pg-integration-worker",
                source_platforms=("telegram",),
                operations=("ingest_source",),
                connection=connection,
            )
            assert claimed is not None
            assert claimed["media_asset_id"] == first["asset_id"]
            assert media.get_media_asset(first["asset_id"], connection=connection)["status"] == "uploading"
            checksum_from_worker = "b" * 64
            assert media.complete_media_sync_job(
                claimed["id"],
                worker_id="pg-integration-worker",
                storage_provider="cloudru",
                storage_key="media/pg-integration-test/v1/original.jpg",
                size_bytes=456,
                checksum_sha256=checksum_from_worker,
                mime_type="image/jpeg",
                result={"verified": True},
                connection=connection,
            ) is True
            ready_asset = media.get_media_asset(first["asset_id"], connection=connection)
            assert ready_asset["status"] == "ready"
            cursor.execute(
                "SELECT count(*) FROM property_media WHERE property_id = %s AND checksum_sha256 = %s",
                (property_id, checksum_from_worker),
            )
            assert cursor.fetchone()[0] == 1

            terminal = media.enqueue_media_asset(
                source_platform="telegram",
                source_ref_key="repository-deadletter-test",
                source_reference={"kind": "telegram_file_id", "file_id": "deadletter-file"},
                connection=connection,
            )
            deadletter_claim = media.claim_next_media_sync_job(
                worker_id="pg-integration-worker",
                source_platforms=("telegram",),
                operations=("ingest_source",),
                connection=connection,
            )
            assert deadletter_claim is not None
            assert deadletter_claim["media_asset_id"] == terminal["asset_id"]
            assert media.retry_media_sync_job(
                deadletter_claim["id"],
                "integration test retry failure",
                worker_id="pg-integration-worker",
                max_attempts=1,
                connection=connection,
            ) == "dead_letter"
            failed_asset = media.get_media_asset(terminal["asset_id"], connection=connection)
            assert failed_asset["status"] == "failed_permanent"

            # A worker crash must release an expired lease and make the job
            # claimable again without creating a duplicate job.
            avito_lease_asset = media.enqueue_media_asset(
                source_platform="avito",
                source_ref_key="repository-avito-expired-lease-test",
                source_reference={"kind": "source_url", "url": "https://example.test/avito/1"},
                connection=connection,
            )
            avito_first_lease = media.claim_next_media_sync_job(
                worker_id="pg-avito-worker",
                source_platforms=("avito",),
                operations=("ingest_source",),
                connection=connection,
            )
            assert avito_first_lease["media_asset_id"] == avito_lease_asset["asset_id"]
            cursor.execute(
                "UPDATE media_sync_jobs SET lease_until = NOW() - INTERVAL '1 second' WHERE id = %s",
                (avito_first_lease["id"],),
            )

            lease_asset = media.enqueue_media_asset(
                source_platform="telegram",
                source_ref_key="repository-expired-lease-test",
                source_reference={"kind": "telegram_file_id", "file_id": "expired-lease-file"},
                connection=connection,
            )
            first_lease = media.claim_next_media_sync_job(
                worker_id="pg-integration-worker",
                source_platforms=("telegram",),
                operations=("ingest_source",),
                connection=connection,
            )
            assert first_lease is not None
            assert first_lease["media_asset_id"] == lease_asset["asset_id"]
            cursor.execute(
                "SELECT status FROM media_sync_jobs WHERE id = %s",
                (avito_first_lease["id"],),
            )
            assert cursor.fetchone()[0] == "leased"
            cursor.execute(
                "UPDATE media_sync_jobs SET lease_until = NOW() - INTERVAL '1 second' WHERE id = %s",
                (first_lease["id"],),
            )
            recovered_lease = media.claim_next_media_sync_job(
                worker_id="pg-integration-worker-recovered",
                source_platforms=("telegram",),
                operations=("ingest_source",),
                connection=connection,
            )
            assert recovered_lease is not None
            assert recovered_lease["id"] == first_lease["id"]
            assert recovered_lease["attempts"] == 2
            assert media.complete_media_sync_job(
                recovered_lease["id"],
                worker_id="pg-integration-worker-recovered",
                storage_provider="cloudru",
                storage_key="media/pg-expired-lease/v1/original.jpg",
                size_bytes=77,
                checksum_sha256="c" * 64,
                mime_type="image/jpeg",
                result={"verified": True},
                connection=connection,
            ) is True
            recovered_avito_lease = media.claim_next_media_sync_job(
                worker_id="pg-avito-worker-recovered",
                source_platforms=("avito",),
                operations=("ingest_source",),
                connection=connection,
            )
            assert recovered_avito_lease["id"] == avito_first_lease["id"]
            assert recovered_avito_lease["attempts"] == 2

            # A credential/permission failure must release the job without
            # consuming its bounded media attempts or dead-lettering it.
            deferred_asset = media.enqueue_media_asset(
                source_platform="telegram",
                source_ref_key="repository-deferred-config-test",
                source_reference={"kind": "telegram_file_id", "file_id": "deferred-config-file"},
                connection=connection,
            )
            deferred_claim = media.claim_next_media_sync_job(
                worker_id="pg-config-worker",
                source_platforms=("telegram",),
                operations=("ingest_source",),
                connection=connection,
            )
            assert deferred_claim["media_asset_id"] == deferred_asset["asset_id"]
            assert media.defer_media_sync_job(
                deferred_claim["id"],
                "ClientError: runtime credentials rejected",
                worker_id="pg-config-worker",
                delay_seconds=300,
                connection=connection,
            ) == "retry_wait"
            cursor.execute(
                "SELECT status, attempts, lease_owner FROM media_sync_jobs WHERE id = %s",
                (deferred_claim["id"],),
            )
            assert cursor.fetchone() == ("retry_wait", 0, None)
            assert media.get_media_asset(deferred_asset["asset_id"], connection=connection)["status"] == "retry_wait"

            # Reconciliation owns a DB connection in production. Verify its
            # SELECT + nested enqueue/link operations commit before that
            # connection is closed (otherwise psycopg rolls the implicit
            # outer transaction back and the recovery pass silently does nothing).
            cursor.execute("INSERT INTO users (role) VALUES ('admin') RETURNING id")
            reconcile_user_id = cursor.fetchone()[0]
            reconcile_draft_id = uuid4()
            cursor.execute(
                """
                INSERT INTO listing_drafts (id, user_id, platform, payload)
                VALUES (%s, %s, 'telegram', %s::jsonb)
                """,
                (
                    reconcile_draft_id, reconcile_user_id,
                    json.dumps({
                        "telegram_photo_file_ids": ["reconcile-file-id"],
                        "property_id": str(property_id),
                        "source_listing_id": str(listing_id),
                    }),
                ),
            )
            connection.commit()
            monkeypatch.setattr(media, "connect", lambda: psycopg.connect(dsn))
            assert media.reconcile_telegram_draft_media(limit=10) == 1
            cursor.execute(
                """
                SELECT asset.status, asset.property_id, count(job.id)
                FROM media_assets AS asset
                JOIN media_sync_jobs AS job ON job.media_asset_id = asset.id
                WHERE asset.draft_id = %s
                GROUP BY asset.id
                """,
                (str(reconcile_draft_id),),
            )
            reconciled = cursor.fetchone()
            assert reconciled == ("source_pending", property_id, 1)

            # Local originals are registered against the durable draft before
            # Telegram photo IDs are reconciled. The same slot must not enqueue a
            # second Telegram-compressed copy; missing slots still use Telegram.
            local_draft_id = uuid4()
            cursor.execute(
                """
                INSERT INTO listing_drafts (id, user_id, platform, payload)
                VALUES (%s, %s, 'telegram', %s::jsonb)
                """,
                (
                    local_draft_id, reconcile_user_id,
                    json.dumps({
                        "telegram_photo_file_ids": ["local-slot-file", "fallback-slot-file"],
                        "property_id": str(property_id),
                        "source_listing_id": str(listing_id),
                    }),
                ),
            )
            connection.commit()
            local_registered = media.enqueue_local_media_assets(
                worker_job_id="pg-local-worker-job",
                source_platform="avito",
                media_version=1,
                draft_id=str(local_draft_id),
                photos=[{
                    "photo_index": 0,
                    "sort_order": 0,
                    "mime_type": "image/jpeg",
                    "size_bytes": 77,
                    "checksum_sha256": "d" * 64,
                }],
                connection=connection,
            )
            assert len(local_registered) == 1
            assert local_registered[0]["status"] == "upload_pending"
            fallback_queued = media.enqueue_media_assets(
                [
                    {"file_id": "local-slot-file", "sort_order": 0},
                    {"file_id": "fallback-slot-file", "sort_order": 1},
                ],
                draft_id=str(local_draft_id),
                connection=connection,
            )
            assert len(fallback_queued) == 1
            assert fallback_queued[0]["queued"] is True
            recovered_local = media.get_local_media_assets_for_worker_job(
                "pg-local-worker-job", connection=connection,
            )
            assert len(recovered_local) == 1
            local_asset_id = recovered_local[0]["id"]
            assert recovered_local[0]["draft_id"] == str(local_draft_id)
            assert recovered_local[0]["photo_index"] == 0
            assert media.link_draft_media_to_property(
                str(local_draft_id), str(property_id),
                source_listing_id=str(listing_id), connection=connection,
            ) == 2
            assert media.complete_direct_media_upload(
                local_asset_id,
                storage_provider="cloudru",
                storage_key=f"media/{local_asset_id}/v1/original.jpg",
                size_bytes=77,
                checksum_sha256="d" * 64,
                mime_type="image/jpeg",
                connection=connection,
            ) is True
            assert media.get_media_asset(
                local_asset_id, connection=connection,
            )["status"] == "ready"

            # A permanent direct-upload failure becomes terminal in PostgreSQL;
            # the existing Telegram file_id is then eligible as a safe fallback.
            failed_local_draft_id = uuid4()
            cursor.execute(
                """
                INSERT INTO listing_drafts (id, user_id, platform, payload)
                VALUES (%s, %s, 'telegram', %s::jsonb)
                """,
                (
                    failed_local_draft_id, reconcile_user_id,
                    json.dumps({
                        "telegram_photo_file_ids": ["failed-local-file"],
                        "property_id": str(property_id),
                        "source_listing_id": str(listing_id),
                    }),
                ),
            )
            connection.commit()
            failed_local = media.enqueue_local_media_assets(
                worker_job_id="pg-local-failed-job",
                source_platform="cian",
                media_version=1,
                draft_id=str(failed_local_draft_id),
                photos=[{
                    "photo_index": 0, "sort_order": 0, "mime_type": "image/png",
                    "size_bytes": 77, "checksum_sha256": "e" * 64,
                }],
                connection=connection,
            )[0]
            assert media.fail_direct_media_upload(
                failed_local["asset_id"], error_category="put_http_400",
                connection=connection,
            ) is True
            assert media.get_media_asset(
                failed_local["asset_id"], connection=connection,
            )["status"] == "failed_permanent"
            # The fail transition already queued Telegram fallback atomically;
            # the periodic reconciler therefore has nothing left to enqueue.
            assert media.reconcile_telegram_draft_media(
                limit=10, connection=connection,
            ) == 0
            cursor.execute(
                """
                SELECT count(*)
                FROM media_assets
                WHERE draft_id = %s AND source_platform = 'telegram'
                """,
                (str(failed_local_draft_id),),
            )
            assert cursor.fetchone()[0] == 1
            cursor.execute(
                """
                SELECT property_id
                FROM media_assets
                WHERE draft_id = %s AND source_platform = 'telegram'
                """,
                (str(failed_local_draft_id),),
            )
            assert cursor.fetchone()[0] == property_id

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
