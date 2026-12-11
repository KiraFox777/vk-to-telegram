from contextlib import nullcontext
import hashlib
from uuid import UUID

import pytest

import media_repository as media


ASSET_ID = "11111111-1111-4111-8111-111111111111"
JOB_ID = "22222222-2222-4222-8222-222222222222"
PROPERTY_ID = "33333333-3333-4333-8333-333333333333"
LISTING_ID = "44444444-4444-4444-8444-444444444444"


class Cursor:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.queries = []
        self.params = []

    def execute(self, query, params=None):
        self.queries.append(query)
        self.params.append(params)

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        rows, self.rows = self.rows, []
        return rows


class Database:
    def __init__(self, cursor):
        self._cursor = cursor
        self.closed = False

    def transaction(self):
        return nullcontext()

    def cursor(self):
        return nullcontext(self._cursor)

    def close(self):
        self.closed = True


def test_enqueue_media_asset_is_atomic_and_uses_opaque_source_reference_key():
    cursor = Cursor([(UUID(ASSET_ID), "source_pending", None, None)])
    result = media.enqueue_media_asset(
        source_platform="youla",
        source_ref_key="a" * 64,
        source_reference={"kind": "https_image", "url": "https://cdn.youla.ru/photo.jpg"},
        sort_order=7,
        connection=Database(cursor),
    )
    assert result == {
        "asset_id": ASSET_ID,
        "status": "source_pending",
        "storage_provider": None,
        "storage_key": None,
        "queued": True,
    }
    assert "ON CONFLICT (source_platform, source_ref_key, media_version)" in cursor.queries[0]
    assert "sort_order = EXCLUDED.sort_order" in cursor.queries[0]
    assert cursor.params[0][11] == 7
    assert "INSERT INTO media_sync_jobs" in cursor.queries[1]


def test_enqueue_ready_asset_does_not_create_another_job():
    cursor = Cursor([(UUID(ASSET_ID), "ready", "cloudru", "media/key.jpg")])
    result = media.enqueue_media_asset(
        source_platform="telegram", source_ref_key="b" * 64,
        source_reference={"kind": "telegram_file_id", "file_id": "opaque"},
        connection=Database(cursor),
    )
    assert result["queued"] is False
    assert result["status"] == "ready"
    assert len(cursor.queries) == 1


def test_enqueue_rejects_reused_source_key_with_conflicting_immutable_metadata():
    cursor = Cursor([None])
    with pytest.raises(media.MediaRepositoryError, match="idempotency key"):
        media.enqueue_media_asset(
            source_platform="avito",
            source_ref_key="e" * 64,
            source_reference={"kind": "local_worker_upload"},
            operation="upload_object",
            mime_type="image/jpeg",
            size_bytes=1234,
            checksum_sha256="a" * 64,
            connection=Database(cursor),
        )
    assert len(cursor.queries) == 1
    query = cursor.queries[0]
    assert "media_assets.checksum_sha256 = EXCLUDED.checksum_sha256" in query
    assert "COALESCE(media_assets.size_bytes, EXCLUDED.size_bytes)" in query


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"source_platform": "unknown"}, "source_platform"),
        ({"source_ref_key": "https://bad.example/x"}, "source_ref_key"),
        ({"source_reference": []}, "source_reference"),
        ({"operation": "delete"}, "operation"),
        ({"media_version": 0}, "media_version"),
        ({"checksum_sha256": "bad"}, "checksum"),
        ({"sort_order": -1}, "sort_order"),
    ],
)
def test_enqueue_rejects_invalid_media_contract(kwargs, message):
    args = {
        "source_platform": "telegram",
        "source_ref_key": "c" * 64,
        "source_reference": {"kind": "telegram_file_id", "file_id": "test"},
    }
    args.update(kwargs)
    with pytest.raises(ValueError, match=message):
        media.enqueue_media_asset(**args, connection=Database(Cursor()))


def test_claim_next_job_uses_skip_locked_and_returns_source_metadata():
    cursor = Cursor([(
        UUID(JOB_ID), UUID(ASSET_ID), "ingest_source", 1, 8, None,
        "telegram", "d" * 64, {"kind": "telegram_file_id"}, None,
        None, "draft-1", 1, "image/jpeg", None, None, None, None,
    )])
    result = media.claim_next_media_sync_job(
        worker_id="server-media-1", connection=Database(cursor),
    )
    assert result["id"] == JOB_ID
    assert result["media_asset_id"] == ASSET_ID
    assert result["operation"] == "ingest_source"
    assert "FOR UPDATE SKIP LOCKED" in cursor.queries[1]
    assert "UPDATE media_assets AS asset" in cursor.queries[0]
    assert "lease_until <= clock_timestamp()" in cursor.queries[0]
    assert "next_attempt_at <= clock_timestamp()" in cursor.queries[1]
    assert "lease_until = clock_timestamp()" in cursor.queries[1]
    assert "failed_permanent" in cursor.queries[0]


def test_claim_binds_source_and_operation_filters_as_sql_arrays():
    cursor = Cursor([(
        UUID(JOB_ID), UUID(ASSET_ID), "ingest_source", 1, 8, None,
        "telegram", "d" * 64, {"kind": "telegram_file_id"}, None,
        None, "draft-1", 1, "image/jpeg", None, None, None, None,
    )])
    media.claim_next_media_sync_job(
        worker_id="server-media-1",
        source_platforms=("telegram",),
        operations=("ingest_source",),
        connection=Database(cursor),
    )
    params = cursor.params[1]
    assert params[0] == ["telegram"]
    assert params[1] == ["telegram"]
    assert params[2] == ["ingest_source"]
    assert params[3] == ["ingest_source"]


def test_claim_rejects_unsafe_worker_identity():
    with pytest.raises(ValueError, match="worker_id"):
        media.claim_next_media_sync_job(
            worker_id="worker id with spaces", connection=Database(Cursor()),
        )


def test_renew_media_lease_is_bound_to_owner_and_unexpired_lease():
    cursor = Cursor([(UUID(JOB_ID),)])
    assert media.renew_media_sync_lease(
        JOB_ID, worker_id="worker-1", connection=Database(cursor),
    )
    assert "lease_owner = %s AND lease_until > clock_timestamp()" in cursor.queries[0]
    assert "lease_until = clock_timestamp()" in cursor.queries[0]


def test_complete_media_job_requires_upload_or_verify_lease_and_persists_verified_asset():
    cursor = Cursor([
        (UUID(ASSET_ID), "upload_object"),
        (UUID(JOB_ID),),
    ])
    result = media.complete_media_sync_job(
        JOB_ID, worker_id="worker-1", storage_provider="cloudru",
        storage_key="media/asset/original.jpg", size_bytes=123,
        checksum_sha256="a" * 64, connection=Database(cursor),
    )
    assert result is True
    assert "SELECT media_asset_id, operation" in cursor.queries[0]
    assert "lease_until > clock_timestamp()" in cursor.queries[0]
    assert "status = 'succeeded'" in cursor.queries[1]
    assert "lease_until > clock_timestamp()" in cursor.queries[1]
    assert "status = 'ready'" in cursor.queries[2]
    assert "INSERT INTO property_media" in cursor.queries[3]


def test_complete_media_job_does_not_mark_asset_ready_if_lease_expires_before_transition():
    cursor = Cursor([
        (UUID(ASSET_ID), "ingest_source"),
        None,
    ])
    result = media.complete_media_sync_job(
        JOB_ID, worker_id="worker-1", storage_provider="cloudru",
        storage_key="media/asset/original.jpg", size_bytes=123,
        checksum_sha256="a" * 64, connection=Database(cursor),
    )
    assert result is False
    assert "lease_until > clock_timestamp()" in cursor.queries[1]
    # The asset READY update must not run when the final fenced job transition fails.
    assert len(cursor.queries) == 2


def test_complete_media_job_rejects_expired_or_foreign_lease():
    cursor = Cursor([None])
    assert not media.complete_media_sync_job(
        JOB_ID, worker_id="worker-1", storage_provider="cloudru",
        storage_key="media/asset/original.jpg", size_bytes=123,
        checksum_sha256="a" * 64, connection=Database(cursor),
    )


def test_direct_upload_completion_is_transactional_and_version_key_scoped():
    cursor = Cursor([
        ("avito", 1, "uploading", "image/jpeg", 123, "a" * 64,
         None, None, None, None, 2),
        (UUID(JOB_ID), "pending"),
        (UUID(JOB_ID),),
    ])
    result = media.complete_direct_media_upload(
        ASSET_ID, storage_provider="cloudru",
        storage_key=f"media/{ASSET_ID}/v1/original.jpg",
        size_bytes=123, checksum_sha256="a" * 64,
        mime_type="image/jpeg", connection=Database(cursor),
    )
    assert result is True
    assert "FOR UPDATE" in cursor.queries[0]
    assert "operation = 'upload_object'" in cursor.queries[1]
    assert "status = 'succeeded'" in cursor.queries[2]
    assert "status = 'ready'" in cursor.queries[3]


def test_direct_upload_completion_rejects_wrong_checksum_before_job_transition():
    cursor = Cursor([
        ("cian", 1, "upload_pending", "image/jpeg", 123, "a" * 64,
         None, None, None, None, 0),
    ])
    result = media.complete_direct_media_upload(
        ASSET_ID, storage_provider="cloudru",
        storage_key=f"media/{ASSET_ID}/v1/original.jpg",
        size_bytes=123, checksum_sha256="b" * 64,
        mime_type="image/jpeg", connection=Database(cursor),
    )
    assert result is False
    assert len(cursor.queries) == 1


def test_direct_upload_completion_is_idempotent_for_same_ready_object():
    key = f"media/{ASSET_ID}/v1/original.jpg"
    cursor = Cursor([
        ("avito", 1, "ready", "image/jpeg", 123, "a" * 64,
         "cloudru", key, None, None, 0),
    ])
    assert media.complete_direct_media_upload(
        ASSET_ID, storage_provider="cloudru", storage_key=key,
        size_bytes=123, checksum_sha256="a" * 64,
        mime_type="image/jpeg", connection=Database(cursor),
    )
    assert len(cursor.queries) == 1


def test_retry_media_job_moves_to_retry_wait_or_dead_letter():
    cursor = Cursor([(UUID(ASSET_ID), 2, 8, "upload_object")])
    result = media.retry_media_sync_job(
        JOB_ID, "temporary timeout", worker_id="worker-1",
        connection=Database(cursor),
    )
    assert result == "retry_wait"
    assert "SELECT media_asset_id, attempts" in cursor.queries[0]
    assert "lease_until > clock_timestamp()" in cursor.queries[0]
    assert "next_attempt_at = clock_timestamp()" in cursor.queries[1]
    assert "status = %s" in cursor.queries[1]
    assert "retry_wait" in cursor.params[1]


def test_link_draft_media_to_property_updates_assets_and_attaches_ready_media():
    cursor = Cursor([(UUID(ASSET_ID),)])
    linked = media.link_draft_media_to_property(
        "draft-1", PROPERTY_ID, source_listing_id=LISTING_ID,
        connection=Database(cursor),
    )
    assert linked == 1
    assert "UPDATE media_assets" in cursor.queries[0]
    assert "INSERT INTO property_media" in cursor.queries[1]


def test_link_draft_media_rejects_invalid_property_id():
    with pytest.raises(ValueError, match="property_id"):
        media.link_draft_media_to_property(
            "draft-1", "not-a-uuid", connection=Database(Cursor()),
        )


def test_media_idempotency_key_is_operation_scoped():
    upload = media.media_idempotency_key(ASSET_ID, "upload_object")
    verify = media.media_idempotency_key(ASSET_ID, "verify_object")
    assert upload != verify
    assert len(upload) == 64


def test_batch_enqueue_telegram_media_is_draft_scoped_and_ordered():
    first_ref = hashlib.sha256(b"draft-123\0same-file").hexdigest()
    second_ref = hashlib.sha256(b"draft-123\0second-file").hexdigest()
    cursor = Cursor()
    fetch_results = iter([
        [(0,)],
        [
            (UUID(ASSET_ID), second_ref, "source_pending"),
        ],
    ])
    cursor.fetchall = lambda: next(fetch_results)
    result = media.enqueue_media_assets(
        [{"file_id": "same-file", "sort_order": 0},
         {"file_id": "second-file", "sort_order": 1}],
        draft_id="draft-123",
        connection=Database(cursor),
    )
    assert len(result) == 1
    assert len(cursor.queries) == 3
    assert "source_platform IN ('avito', 'cian')" in cursor.queries[0]
    asset_params = cursor.params[1]
    assert asset_params[1] == second_ref
    assert asset_params[3] == "draft-123"
    assert asset_params[6] == 1
    assert "ingest_source" in cursor.queries[2]



def test_batch_enqueue_skips_telegram_copy_when_local_original_covers_slot():
    cursor = Cursor()
    fetch_results = iter([
        [(0,)],
        [],
    ])
    cursor.fetchall = lambda: next(fetch_results)
    result = media.enqueue_media_assets(
        [
            {"file_id": "local-original-slot", "sort_order": 0},
        ],
        draft_id="draft-local",
        connection=Database(cursor),
    )
    assert result == []
    assert len(cursor.queries) == 1
    assert "source_platform IN ('avito', 'cian')" in cursor.queries[0]



def test_enqueue_media_assets_only_returns_uncovered_telegram_fallback_slots():
    cursor = Cursor()
    local_slots = [(0,)]
    fallback_key = hashlib.sha256(b"draft-partial\0file-fallback").hexdigest()
    inserted_rows = [(UUID(JOB_ID), fallback_key, "source_pending")]
    fetch_results = [local_slots, inserted_rows]
    cursor.fetchall = lambda: fetch_results.pop(0)
    result = media.enqueue_media_assets(
        [
            {"file_id": "file-local-covered", "sort_order": 0},
            {"file_id": "file-fallback", "sort_order": 1},
        ],
        draft_id="draft-partial",
        connection=Database(cursor),
    )
    assert result == [{
        "asset_id": JOB_ID,
        "status": "source_pending",
        "queued": True,
    }]
    assert len(cursor.queries) == 3
    assert "INSERT INTO media_assets" in cursor.queries[1]
    assert "INSERT INTO media_sync_jobs" in cursor.queries[2]
    # The returned and queued source key belongs only to the uncovered slot.
    assert cursor.params[1][1] == fallback_key
    assert cursor.params[2][1] == JOB_ID

def test_enqueue_local_media_assets_batches_draft_scoped_originals():
    cursor = Cursor()
    first_ref = hashlib.sha256(
        b"kira-local-media-v1\\0avito\\0worker-job-1\\00\\01"
    ).hexdigest()
    second_ref = hashlib.sha256(
        b"kira-local-media-v1\\0avito\\0worker-job-1\\01\\01"
    ).hexdigest()
    # PostgreSQL RETURNING order is not a contract; repository output must
    # still follow the source photo order via source_ref_key mapping.
    cursor.fetchall = lambda: [
        (UUID(JOB_ID), second_ref, "upload_pending"),
        (UUID(ASSET_ID), first_ref, "upload_pending"),
    ]
    result = media.enqueue_local_media_assets(
        worker_job_id="worker-job-1",
        source_platform="avito",
        media_version=1,
        draft_id="draft-local",
        photos=[
            {
                "photo_index": 0, "sort_order": 0, "mime_type": "image/png",
                "size_bytes": 1234, "checksum_sha256": "a" * 64,
            },
            {
                "photo_index": 1, "sort_order": 1, "mime_type": "image/jpeg",
                "size_bytes": 2345, "checksum_sha256": "b" * 64,
            },
        ],
        connection=Database(cursor),
    )
    assert len(result) == 2
    assert [item["asset_id"] for item in result] == [ASSET_ID, JOB_ID]
    assert all(item["status"] == "upload_pending" and item["queued"] for item in result)
    assert len(cursor.queries) == 2
    assert "upload_object" in cursor.queries[1]
    assert cursor.params[0][4] == "draft-local"
    assert cursor.params[0][14] == "draft-local"

def test_fail_direct_media_upload_dead_letters_only_local_upload_intent():
    cursor = Cursor([("avito", "upload_pending", None)])
    result = media.fail_direct_media_upload(
        ASSET_ID, error_category="put_http_400",
        connection=Database(cursor),
    )
    assert result is True
    assert len(cursor.queries) == 3
    assert "FOR UPDATE" in cursor.queries[0]
    assert "status = 'dead_letter'" in cursor.queries[1]
    assert "status = 'failed_permanent'" in cursor.queries[2]



def test_batch_enqueue_rejects_more_than_ten_photos():
    with pytest.raises(ValueError, match="10"):
        media.enqueue_media_assets(
            [{"file_id": f"file-{index}"} for index in range(11)],
            draft_id="draft-1", connection=Database(Cursor()),
        )


def test_reconcile_telegram_draft_media_recovers_persisted_file_ids(monkeypatch):
    draft_id = UUID("55555555-5555-4555-8555-555555555555")
    cursor = Cursor()
    cursor.fetchall = lambda: [(draft_id, ["file-a", "file-b"], PROPERTY_ID, LISTING_ID)]
    calls = []
    monkeypatch.setattr(
        media, "enqueue_media_assets",
        lambda assets, **kwargs: calls.append((assets, kwargs)) or [
            {"queued": True}, {"queued": False},
        ],
    )
    count = media.reconcile_telegram_draft_media(connection=Database(cursor))
    assert count == 1
    assert "telegram_photo_file_ids" in cursor.queries[0]
    assert calls[0][0] == [
        {"file_id": "file-a", "sort_order": 0},
        {"file_id": "file-b", "sort_order": 1},
    ]
    assert calls[0][1]["draft_id"] == str(draft_id)
    assert isinstance(calls[0][1]["connection"], Database)


def test_defer_media_job_requires_wall_clock_unexpired_lease():
    cursor = Cursor([(UUID(ASSET_ID),), (UUID(JOB_ID),)])
    result = media.defer_media_sync_job(
        JOB_ID, "runtime credentials unavailable", worker_id="worker-1",
        connection=Database(cursor),
    )
    assert result == "retry_wait"
    assert "lease_until > clock_timestamp()" in cursor.queries[0]
    assert "next_attempt_at = clock_timestamp()" in cursor.queries[1]
