import base64
import hashlib
import io

import pytest
from PIL import Image

from local_media_spool import (
    iter_job_manifests,
    persist_job_photos,
    set_job_draft_id,
    load_job_manifest,
)
from local_media_uploader import (
    LocalMediaUploadError,
    _safe_presigned_url,
    sync_spool_once,
)


ASSET_ID = "11111111-1111-4111-8111-111111111111"
PUT_URL = "https://s3.cloud.ru/private-bucket/object?X-Amz-Signature=opaque"


def _png():
    stream = io.BytesIO()
    Image.new("RGB", (4, 3), (10, 20, 30)).save(stream, format="PNG")
    return stream.getvalue()


class Response:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self._body = body or {}

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, post_responses=None, get_response=None, put_status=200):
        self.post_responses = list(post_responses or [])
        self.get_response = get_response
        self.put_status = put_status
        self.posts = []
        self.gets = []
        self.puts = []

    def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        return self.post_responses.pop(0)

    def get(self, url, **kwargs):
        self.gets.append((url, kwargs))
        return self.get_response

    def put(self, url, **kwargs):
        self.puts.append((url, kwargs))
        return Response(self.put_status)


def _spool(tmp_path, job_id="upload-job"):
    raw = _png()
    persist_job_photos(
        worker_job_id=job_id,
        source_platform="avito",
        photo_payloads=[base64.b64encode(raw).decode("ascii")],
        root=tmp_path,
    )
    return raw


def _presign_response():
    return Response(200, {
        "status": "ok",
        "put_url": PUT_URL,
        "required_headers": {
            "Content-Type": "image/png",
            "x-amz-checksum-sha256": base64.b64encode(
                hashlib.sha256(_png()).digest()
            ).decode("ascii"),
            "x-amz-meta-sha256": hashlib.sha256(_png()).hexdigest(),
        },
        "expires_in": 300,
    })


def test_sync_spool_upload_registers_puts_and_commits_ready(tmp_path):
    raw = _spool(tmp_path)
    set_job_draft_id("upload-job", "draft-123", root=tmp_path)
    session = FakeSession(post_responses=[
        Response(200, {
            "status": "ok", "asset_id": ASSET_ID,
            "asset_status": "upload_pending", "queued": True,
        }),
        _presign_response(),
        Response(200, {"status": "ok", "asset_id": ASSET_ID, "asset_status": "ready"}),
    ])

    worked = sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path,
        session=session,
    )

    assert worked is True
    manifest = load_job_manifest("upload-job", root=tmp_path)
    photo = manifest["photos"][0]
    assert photo["upload_state"] == "ready"
    assert photo["asset_id"] == ASSET_ID
    assert photo["checksum_sha256"] == hashlib.sha256(raw).hexdigest()
    assert session.posts[0][1]["json"]["draft_id"] == "draft-123"
    assert len(session.puts) == 1
    put_kwargs = session.puts[0][1]
    assert put_kwargs["allow_redirects"] is False
    assert "X-Local-Secret" not in put_kwargs["headers"]
    assert put_kwargs["headers"]["x-amz-meta-sha256"] == hashlib.sha256(raw).hexdigest()
    assert len(session.posts) == 3


def test_sync_spool_recovers_draft_and_asset_after_lost_completion_response(tmp_path):
    _spool(tmp_path, "recover-job")
    session = FakeSession(get_response=Response(200, {
        "status": "ok",
        "draft_id": "draft-recovered",
        "photos": [{
            "asset_id": ASSET_ID,
            "photo_index": 0,
            "media_version": 1,
            "mime_type": "image/png",
            "size_bytes": len(_png()),
            "checksum_sha256": hashlib.sha256(_png()).hexdigest(),
            "sort_order": 0,
            "asset_status": "ready",
        }],
    }))

    worked = sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path,
        session=session,
    )

    assert worked is False
    manifest = load_job_manifest("recover-job", root=tmp_path)
    assert manifest["draft_id"] == "draft-recovered"
    assert manifest["photos"][0]["asset_id"] == ASSET_ID
    assert manifest["photos"][0]["upload_state"] == "ready"
    assert len(session.gets) == 1
    assert session.posts == []
    assert session.puts == []


def test_transient_api_failure_is_persisted_with_backoff(tmp_path):
    _spool(tmp_path)
    set_job_draft_id("upload-job", "draft-123", root=tmp_path)
    session = FakeSession(post_responses=[Response(503, {"status": "error"})])

    assert sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path,
        session=session,
    ) is True
    photo = load_job_manifest("upload-job", root=tmp_path)["photos"][0]
    assert photo["upload_state"] == "retry_wait"
    assert photo["last_error_category"] == "api_http_503"
    assert photo["retry_attempts"] == 1
    assert photo["next_attempt_at"] is not None

    # The persisted backoff prevents a hot retry loop.
    assert sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path,
        session=session,
    ) is False
    assert len(session.posts) == 1


def test_permanent_upload_failure_is_reported_to_server_for_telegram_fallback(tmp_path):
    _spool(tmp_path, "permanent-job")
    set_job_draft_id("permanent-job", "draft-123", root=tmp_path)
    from local_media_spool import update_photo_upload_state
    update_photo_upload_state(
        "permanent-job", 0, "registered", root=tmp_path, asset_id=ASSET_ID,
    )
    session = FakeSession(
        post_responses=[
            Response(400, {"status": "error"}),
            Response(200, {"status": "ok", "asset_status": "failed_permanent"}),
        ],
        get_response=Response(200, {
            "status": "ok",
            "draft_id": "draft-123",
            "photos": [{
                "asset_id": ASSET_ID, "photo_index": 0, "media_version": 1,
                "mime_type": "image/png", "size_bytes": len(_png()),
                "checksum_sha256": hashlib.sha256(_png()).hexdigest(),
                "sort_order": 0, "asset_status": "upload_pending",
            }],
        }),
    )
    assert sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path,
        session=session,
    ) is True
    photo = load_job_manifest("permanent-job", root=tmp_path)["photos"][0]
    assert photo["upload_state"] == "failed_permanent"
    assert session.posts[-1][0].endswith(f"/team-worker/media/{ASSET_ID}/fail")
    assert session.posts[-1][1]["json"] == {"error_category": "api_http_400"}



def test_untrusted_presigned_url_is_rejected():
    with pytest.raises(LocalMediaUploadError):
        _safe_presigned_url("https://attacker.example/upload?signature=secret")


def test_empty_spool_is_a_quiet_noop(tmp_path):
    assert sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path / "not-created",
        session=FakeSession(),
    ) is False
