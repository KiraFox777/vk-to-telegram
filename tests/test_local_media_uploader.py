import base64
import hashlib
import multiprocessing
import os
import threading
import io

import pytest
import portalocker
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
    start_uploader_thread,
)



_SPOOL_LOCK = ".media-uploader.lock"


def _hold_spool_lock(root, acquired, release):
    with portalocker.Lock(str(root / _SPOOL_LOCK), mode="a", timeout=5):
        acquired.set()
        if not release.wait(10):
            raise RuntimeError("test lock holder timed out")


def _crash_with_spool_lock(root, acquired):
    lock = portalocker.Lock(str(root / _SPOOL_LOCK), mode="a", timeout=5)
    lock.acquire()
    acquired.set()
    os._exit(0)


ASSET_ID = "11111111-1111-4111-8111-111111111111"
PUT_URL = f"https://s3.cloud.ru/private-bucket/media/{ASSET_ID}/v1/original.png?X-Amz-Signature=opaque"


def _png():
    stream = io.BytesIO()
    Image.new("RGB", (4, 3), (10, 20, 30)).save(stream, format="PNG")
    return stream.getvalue()


class Response:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self._body = body or {}
        self.closed = False

    def json(self):
        return self._body

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, post_responses=None, get_response=None, put_status=200):
        self.post_responses = list(post_responses or [])
        self.get_response = get_response if get_response is not None else Response(404, {"status": "error"})
        self.put_status = put_status
        self.posts = []
        self.gets = []
        self.puts = []
        self.put_response = None

    def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        return self.post_responses.pop(0)

    def get(self, url, **kwargs):
        self.gets.append((url, kwargs))
        return self.get_response

    def put(self, url, **kwargs):
        self.puts.append((url, kwargs))
        self.put_response = Response(self.put_status)
        return self.put_response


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
    assert session.put_response is not None
    assert session.put_response.closed is True
    put_kwargs = session.puts[0][1]
    assert put_kwargs["allow_redirects"] is False
    assert "X-Local-Secret" not in put_kwargs["headers"]
    assert put_kwargs["headers"]["x-amz-meta-sha256"] == hashlib.sha256(raw).hexdigest()
    assert len(session.posts) == 3


def test_internal_api_redirect_is_not_followed_and_response_is_closed(tmp_path):
    _spool(tmp_path, "redirect-job")
    set_job_draft_id("redirect-job", "draft-123", root=tmp_path)
    redirect = Response(302, {"status": "error"})
    session = FakeSession(post_responses=[redirect])

    assert sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path,
        session=session,
    ) is True

    request_kwargs = session.posts[0][1]
    assert request_kwargs["allow_redirects"] is False
    assert request_kwargs["headers"]["X-Local-Secret"] == "test-secret"
    assert redirect.closed is True
    photo = load_job_manifest("redirect-job", root=tmp_path)["photos"][0]
    assert photo["upload_state"] == "retry_wait"
    assert photo["last_error_category"] == "api_http_302"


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
        }, {
            # Same Worker job and photo index, but a different immutable version.
            # Recovery for this manifest must ignore it.
            "asset_id": "22222222-2222-4222-8222-222222222222",
            "photo_index": 0,
            "media_version": 2,
            "mime_type": "image/jpeg",
            "size_bytes": 99,
            "checksum_sha256": "f" * 64,
            "sort_order": 0,
            "asset_status": "upload_pending",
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


def test_retry_reuses_verified_cloud_object_without_second_put(tmp_path):
    _spool(tmp_path, "reuse-job")
    set_job_draft_id("reuse-job", "draft-123", root=tmp_path)
    from local_media_spool import update_photo_upload_state
    update_photo_upload_state(
        "reuse-job", 0, "uploading", root=tmp_path, asset_id=ASSET_ID,
    )
    session = FakeSession(post_responses=[
        Response(200, {
            "status": "ok", "asset_id": ASSET_ID,
            "asset_status": "upload_pending", "queued": True,
        }),
        Response(200, {
            "status": "ok", "asset_id": ASSET_ID,
            "asset_status": "ready", "already_uploaded": True,
        }),
    ])

    assert sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path,
        session=session,
    ) is True
    assert len(session.posts) == 2
    assert session.posts[1][1]["json"] == {"reuse_existing": True}
    assert session.puts == []
    assert load_job_manifest("reuse-job", root=tmp_path)["photos"][0]["upload_state"] == "ready"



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



class FakeDownloadResponse:
    def __init__(self, data, status_code=200):
        self.data = data
        self.status_code = status_code
        self.headers = {"Content-Length": str(len(data))}
        self.closed = False

    def iter_content(self, chunk_size):
        for offset in range(0, len(self.data), chunk_size):
            yield self.data[offset:offset + chunk_size]

    def close(self):
        self.closed = True


def test_ready_cloud_media_restores_missing_local_original_atomically(tmp_path):
    raw = _spool(tmp_path, "restore-job")
    set_job_draft_id("restore-job", "draft-restore", root=tmp_path)
    from local_media_spool import update_photo_upload_state
    update_photo_upload_state(
        "restore-job", 0, "ready", root=tmp_path, asset_id=ASSET_ID,
    )
    manifest = load_job_manifest("restore-job", root=tmp_path)
    photo_path = tmp_path.joinpath(*manifest["photos"][0]["relative_path"].split("/"))
    photo_path.unlink()
    get_url = (
        f"https://s3.cloud.ru/private-bucket/media/{ASSET_ID}/v1/original.png"
        "?X-Amz-Signature=opaque"
    )
    download = FakeDownloadResponse(raw)
    session = FakeSession(
        post_responses=[Response(200, {
            "status": "ok", "get_url": get_url,
            "size_bytes": len(raw), "checksum_sha256": hashlib.sha256(raw).hexdigest(),
            "expires_in": 300,
        })],
        get_response=download,
    )

    assert sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path,
        session=session,
    ) is True
    assert photo_path.read_bytes() == raw
    assert download.closed is True
    assert "X-Local-Secret" not in session.gets[0][1].get("headers", {})


def test_restore_checksum_mismatch_preserves_existing_local_file(tmp_path):
    raw = _spool(tmp_path, "restore-corrupt")
    set_job_draft_id("restore-corrupt", "draft-restore", root=tmp_path)
    from local_media_spool import update_photo_upload_state
    update_photo_upload_state(
        "restore-corrupt", 0, "ready", root=tmp_path, asset_id=ASSET_ID,
    )
    manifest = load_job_manifest("restore-corrupt", root=tmp_path)
    photo_path = tmp_path.joinpath(*manifest["photos"][0]["relative_path"].split("/"))
    photo_path.write_bytes(b"corrupt")
    before = photo_path.read_bytes()
    get_url = (
        f"https://s3.cloud.ru/private-bucket/media/{ASSET_ID}/v1/original.png"
        "?X-Amz-Signature=opaque"
    )
    session = FakeSession(
        post_responses=[Response(200, {
            "status": "ok", "get_url": get_url,
            "size_bytes": len(raw), "checksum_sha256": hashlib.sha256(raw).hexdigest(),
            "expires_in": 300,
        })],
        get_response=FakeDownloadResponse(b"x" * len(raw)),
    )

    assert sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path,
        session=session,
    ) is False
    assert photo_path.read_bytes() == before




def test_uploader_recovers_server_terminal_failure_without_repeated_presign(tmp_path):
    _spool(tmp_path, "already-failed")
    set_job_draft_id("already-failed", "draft-123", root=tmp_path)
    from local_media_spool import update_photo_upload_state
    update_photo_upload_state(
        "already-failed", 0, "registered", root=tmp_path, asset_id=ASSET_ID,
    )
    session = FakeSession(post_responses=[Response(200, {
        "status": "ok",
        "asset_id": ASSET_ID,
        "asset_status": "failed_permanent",
        "queued": False,
    })])

    assert sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path,
        session=session,
    ) is True
    photo = load_job_manifest("already-failed", root=tmp_path)["photos"][0]
    assert photo["upload_state"] == "failed_permanent"
    assert photo["last_error_category"] == "server_asset_failed_permanent"
    assert len(session.posts) == 1
    assert session.puts == []

def test_untrusted_presigned_url_is_rejected():
    with pytest.raises(LocalMediaUploadError):
        _safe_presigned_url("https://attacker.example/upload?signature=secret")



def test_uploader_rejects_symlinked_spool_root(tmp_path):
    target = tmp_path / "real-spool"
    target.mkdir()
    link = tmp_path / "spool-link"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        sync_spool_once(
            api_base="https://frankfurt.example.test",
            secret="test-secret",
            worker_id="worker-test",
            root=link,
            session=FakeSession(),
        )

def test_empty_spool_is_a_quiet_noop(tmp_path):
    assert sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path / "not-created",
        session=FakeSession(),
    ) is False



def test_uploader_handle_stops_and_joins_without_waiting_for_poll_interval(monkeypatch):
    import local_media_uploader

    monkeypatch.setattr(
        local_media_uploader, "sync_spool_once", lambda **kwargs: False,
    )
    handle = start_uploader_thread(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        poll_seconds=120,
    )
    try:
        handle.stop()
        assert handle.join(timeout=1) is True
    finally:
        handle.stop()
        handle.join(timeout=1)


def test_sync_spool_once_serializes_two_threads_and_skips_busy_cycle(tmp_path):
    _spool(tmp_path, "thread-lock-job")
    set_job_draft_id("thread-lock-job", "draft-123", root=tmp_path)
    entered = threading.Event()
    release = threading.Event()
    result = []
    errors = []

    class BlockingSession(FakeSession):
        def post(self, url, **kwargs):
            self.posts.append((url, kwargs))
            entered.set()
            if not release.wait(5):
                raise RuntimeError("test HTTP request timed out")
            return Response(503, {"status": "error"})

    first_session = BlockingSession()

    def first_cycle():
        try:
            result.append(sync_spool_once(
                api_base="https://frankfurt.example.test",
                secret="test-secret",
                worker_id="worker-test",
                root=tmp_path,
                session=first_session,
            ))
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=first_cycle)
    thread.start()
    try:
        assert entered.wait(5)
        before = load_job_manifest("thread-lock-job", root=tmp_path)
        second_session = FakeSession()
        assert sync_spool_once(
            api_base="https://frankfurt.example.test",
            secret="test-secret",
            worker_id="worker-test",
            root=tmp_path,
            session=second_session,
        ) is False
        assert second_session.gets == []
        assert second_session.posts == []
        assert second_session.puts == []
        assert load_job_manifest("thread-lock-job", root=tmp_path) == before
    finally:
        release.set()
        thread.join(timeout=5)

    assert not thread.is_alive()
    assert errors == []
    assert result == [True]
    assert (tmp_path / _SPOOL_LOCK).is_file()


def test_sync_spool_once_fails_fast_when_another_process_holds_lock(tmp_path):
    _spool(tmp_path, "process-lock-job")
    set_job_draft_id("process-lock-job", "draft-123", root=tmp_path)
    context = multiprocessing.get_context("spawn")
    acquired = context.Event()
    release = context.Event()
    process = context.Process(
        target=_hold_spool_lock,
        args=(tmp_path, acquired, release),
    )
    process.start()
    try:
        assert acquired.wait(10)
        before = load_job_manifest("process-lock-job", root=tmp_path)
        session = FakeSession()
        assert sync_spool_once(
            api_base="https://frankfurt.example.test",
            secret="test-secret",
            worker_id="worker-test",
            root=tmp_path,
            session=session,
        ) is False
        assert session.gets == []
        assert session.posts == []
        assert session.puts == []
        assert load_job_manifest("process-lock-job", root=tmp_path) == before
    finally:
        release.set()
        process.join(timeout=10)
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)

    assert process.exitcode == 0
    assert (tmp_path / _SPOOL_LOCK).is_file()


def test_spool_lock_is_released_by_operating_system_after_process_crash(tmp_path):
    context = multiprocessing.get_context("spawn")
    acquired = context.Event()
    process = context.Process(
        target=_crash_with_spool_lock,
        args=(tmp_path, acquired),
    )
    process.start()
    assert acquired.wait(10)
    process.join(timeout=10)
    if process.is_alive():
        process.terminate()
        process.join(timeout=5)

    assert process.exitcode == 0
    lock_path = tmp_path / _SPOOL_LOCK
    assert lock_path.is_file()
    # The lock file persists, but the kernel releases the dead process's lock.
    assert sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path,
        session=FakeSession(),
    ) is False


def test_spool_lock_is_released_when_cycle_raises(tmp_path):
    _spool(tmp_path, "exception-lock-job")
    set_job_draft_id("exception-lock-job", "draft-123", root=tmp_path)

    class ExplodingSession(FakeSession):
        def post(self, url, **kwargs):
            raise RuntimeError("simulated unexpected failure")

    with pytest.raises(RuntimeError, match="simulated unexpected failure"):
        sync_spool_once(
            api_base="https://frankfurt.example.test",
            secret="test-secret",
            worker_id="worker-test",
            root=tmp_path,
            session=ExplodingSession(),
        )

    retry_session = FakeSession(post_responses=[Response(503, {"status": "error"})])
    assert sync_spool_once(
        api_base="https://frankfurt.example.test",
        secret="test-secret",
        worker_id="worker-test",
        root=tmp_path,
        session=retry_session,
    ) is True
    assert len(retry_session.posts) == 1
    assert (tmp_path / _SPOOL_LOCK).is_file()


def test_different_spool_roots_use_independent_locks(tmp_path):
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    first_root.mkdir()
    second_root.mkdir()
    _spool(second_root, "independent-lock-job")
    set_job_draft_id("independent-lock-job", "draft-123", root=second_root)

    with portalocker.Lock(str(first_root / _SPOOL_LOCK), mode="a", timeout=0):
        session = FakeSession(post_responses=[Response(503, {"status": "error"})])
        assert sync_spool_once(
            api_base="https://frankfurt.example.test",
            secret="test-secret",
            worker_id="worker-test",
            root=second_root,
            session=session,
        ) is True
        assert len(session.posts) == 1

    assert (first_root / _SPOOL_LOCK).is_file()
    assert (second_root / _SPOOL_LOCK).is_file()
