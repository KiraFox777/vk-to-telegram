import hashlib
import io

import pytest
import requests
from botocore.exceptions import ClientError
from PIL import Image

import media_sync_executor as executor


def _image_bytes(image_format="JPEG"):
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), (20, 40, 60)).save(buffer, format=image_format)
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, body=None, data=None, headers=None, status_code=200):
        self._body = body or {}
        self._data = data or b""
        self.headers = headers or {}
        self.status_code = status_code

    def raise_for_status(self):
        return None

    def json(self):
        return self._body

    def iter_content(self, chunk_size):
        yield self._data

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, data=None):
        self.data = data or _image_bytes()
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url.endswith("/getFile"):
            return FakeResponse({"ok": True, "result": {"file_path": "photos/photo_1.jpg"}})
        return FakeResponse(data=self.data, headers={"Content-Length": str(len(self.data))})


@pytest.mark.parametrize("status_code", [401, 403])
def test_authentication_http_errors_are_deferred_without_consuming_attempts(status_code):
    response = requests.Response()
    response.status_code = status_code
    error = requests.HTTPError("auth error", response=response)
    assert executor._is_deferred_media_error(error) is True


@pytest.mark.parametrize(
    ("status_code", "permanent"),
    [(400, True), (404, True), (429, False), (503, False)],
)
def test_http_media_errors_are_classified_for_retry(status_code, permanent):
    response = requests.Response()
    response.status_code = status_code
    error = requests.HTTPError("http error", response=response)
    assert executor._is_permanent_media_error(error) is permanent


def test_cloudru_authentication_errors_are_deferred():
    error = ClientError(
        {"Error": {"Code": "AccessDenied"}, "ResponseMetadata": {"HTTPStatusCode": 403}},
        "PutObject",
    )
    assert executor._is_deferred_media_error(error) is True


def test_missing_cloudru_bucket_is_deferred_as_runtime_configuration():
    error = ClientError(
        {"Error": {"Code": "NoSuchBucket"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
        "PutObject",
    )
    assert executor._is_deferred_media_error(error) is True


def test_cloudru_client_errors_distinguish_bad_digest_from_access_denied():
    bad_digest = ClientError(
        {"Error": {"Code": "BadDigest"}, "ResponseMetadata": {"HTTPStatusCode": 400}},
        "PutObject",
    )
    access_denied = ClientError(
        {"Error": {"Code": "AccessDenied"}, "ResponseMetadata": {"HTTPStatusCode": 403}},
        "PutObject",
    )
    assert executor._is_permanent_media_error(bad_digest) is False
    assert executor._is_permanent_media_error(access_denied) is True


def test_invalid_image_and_input_errors_are_permanent():
    assert executor._is_permanent_media_error(ValueError("invalid image"))
    assert executor._is_permanent_media_error(OSError("malformed image"))


def test_worker_instance_identity_fences_overlapping_processes():
    first = executor._worker_instance_id("render-media-sync", "a" * 12)
    second = executor._worker_instance_id("render-media-sync", "b" * 12)
    assert first == "render-media-sync-" + "a" * 12
    assert second == "render-media-sync-" + "b" * 12
    assert first != second


def test_validate_image_bytes_rejects_excessive_pixel_dimensions(monkeypatch):
    class OversizedImage:
        size = (10_000, 10_000)
        format = "JPEG"

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def verify(self):
            raise AssertionError("verify must not run for oversized dimensions")

    monkeypatch.setattr(executor.Image, "open", lambda *_args, **_kwargs: OversizedImage())
    with pytest.raises(ValueError, match="pixel limit"):
        executor.validate_image_bytes(b"fake-image-header")


def test_lease_heartbeat_marks_job_lost_when_database_rejects_renewal(monkeypatch):
    calls = []
    monkeypatch.setattr(
        executor,
        "renew_media_sync_lease",
        lambda job_id, **kwargs: calls.append((job_id, kwargs)) or False,
    )
    heartbeat = executor._LeaseHeartbeat(
        "job-1", "worker-1", interval=1, enabled=True,
    )
    assert heartbeat.lost.wait(timeout=2)
    heartbeat.stop()
    assert calls
    assert calls[0][0] == "job-1"
    assert calls[0][1]["worker_id"] == "worker-1"


def test_validate_image_bytes_accepts_supported_raster_formats():
    assert executor.validate_image_bytes(_image_bytes("JPEG")) == ("image/jpeg", "jpg")
    assert executor.validate_image_bytes(_image_bytes("PNG")) == ("image/png", "png")
    assert executor.validate_image_bytes(_image_bytes("WEBP")) == ("image/webp", "webp")


def test_validate_image_bytes_rejects_empty_payload():
    with pytest.raises(ValueError, match="empty"):
        executor.validate_image_bytes(b"")


def test_validate_image_bytes_rejects_non_image_payload():
    with pytest.raises(OSError):
        executor.validate_image_bytes(b"not-an-image")


def test_validate_image_bytes_rejects_oversized_payload():
    with pytest.raises(ValueError, match="20 MB"):
        executor.validate_image_bytes(b"x" * (executor.TELEGRAM_MAX_FILE_BYTES + 1))


def test_download_telegram_photo_resolves_file_id_and_downloads_bytes():
    session = FakeSession()
    data, mime, extension = executor.download_telegram_photo(
        "file-id-secretish", token="bot-token-test", session=session,
    )
    assert data == session.data
    assert (mime, extension) == ("image/jpeg", "jpg")
    assert session.calls[0][1]["params"] == {"file_id": "file-id-secretish"}
    assert "bot-token-test" in session.calls[1][0]
    assert all(call[1]["allow_redirects"] is False for call in session.calls)


@pytest.mark.parametrize(
    "declared_size_delta",
    [-1, 1],
    ids=["content-length-smaller-than-body", "content-length-larger-than-body"],
)
def test_file_download_rejects_content_length_mismatch_and_closes_response(
    declared_size_delta,
):
    class MismatchedLengthSession(FakeSession):
        def __init__(self):
            super().__init__()
            self.download_response = None

        def get(self, url, **kwargs):
            self.calls.append((url, kwargs))
            if url.endswith("/getFile"):
                return FakeResponse({"ok": True, "result": {"file_path": "photos/photo_1.jpg"}})
            self.download_response = FakeResponse(
                data=self.data,
                headers={"Content-Length": str(len(self.data) + declared_size_delta)},
            )
            return self.download_response

    session = MismatchedLengthSession()
    with pytest.raises(ValueError, match="does not match Content-Length"):
        executor.download_telegram_photo("file-id", token="token", session=session)

    assert session.download_response.closed is True


def test_get_file_redirect_is_rejected_and_response_closed():
    class RedirectSession(FakeSession):
        def get(self, url, **kwargs):
            self.calls.append((url, kwargs))
            return FakeResponse(
                {"ok": True, "result": {"file_path": "photos/photo_1.jpg"}},
                status_code=302,
            )

    session = RedirectSession()
    with pytest.raises(requests.HTTPError, match="getFile returned a redirect"):
        executor.download_telegram_photo("file-id", token="token", session=session)
    assert len(session.calls) == 1
    assert session.calls[0][1]["allow_redirects"] is False


def test_file_download_redirect_is_rejected_and_response_closed():
    class RedirectSession(FakeSession):
        def __init__(self):
            super().__init__()
            self.redirect_response = None

        def get(self, url, **kwargs):
            self.calls.append((url, kwargs))
            if url.endswith("/getFile"):
                return FakeResponse({"ok": True, "result": {"file_path": "photos/photo_1.jpg"}})
            self.redirect_response = FakeResponse(data=self.data, status_code=307)
            return self.redirect_response

    session = RedirectSession()
    with pytest.raises(requests.HTTPError, match="file download returned a redirect"):
        executor.download_telegram_photo("file-id", token="token", session=session)
    assert len(session.calls) == 2
    assert all(call[1]["allow_redirects"] is False for call in session.calls)
    assert session.redirect_response.closed is True


def test_download_rejects_unsafe_telegram_file_path():
    class UnsafeSession(FakeSession):
        def get(self, url, **kwargs):
            if url.endswith("/getFile"):
                return FakeResponse({"ok": True, "result": {"file_path": "../secrets"}})
            pytest.fail("unsafe file path must stop before download")
    with pytest.raises(ValueError, match="safe file path"):
        executor.download_telegram_photo("file-id", token="token", session=UnsafeSession())


@pytest.mark.parametrize(("attempts", "reuse_existing"), [(1, False), (2, True)])
def test_process_one_telegram_job_uploads_verifies_and_marks_ready(monkeypatch, attempts, reuse_existing):
    job = {
        "attempts": attempts,
        "id": "job-id",
        "media_asset_id": "asset-id",
        "operation": "ingest_source",
        "source_platform": "telegram",
        "source_reference": {"kind": "telegram_file_id", "file_id": "file-id"},
        "media_version": 1,
    }
    monkeypatch.setattr(executor, "claim_next_media_sync_job", lambda **kwargs: dict(job))
    uploaded = []
    monkeypatch.setattr(
        executor, "upload_verified_bytes",
        lambda *args, **kwargs: uploaded.append(kwargs) or {
            "storage_provider": "cloudru",
            "storage_key": kwargs["key"],
            "size_bytes": len(kwargs["body"]),
            "checksum_sha256": "a" * 64,
            "verified": True,
        },
    )
    completed = []
    monkeypatch.setattr(
        executor, "complete_media_sync_job",
        lambda *args, **kwargs: completed.append((args, kwargs)) or True,
    )
    monkeypatch.setattr(
        executor, "retry_media_sync_job",
        lambda *args, **kwargs: pytest.fail("successful media sync must not retry"),
    )
    result = executor.process_one_telegram_media_job(
        worker_id="server-1", session=FakeSession(), s3_client=object(),
        bucket="private-bucket", token="test-token",
    )
    assert result["status"] == "succeeded"
    assert uploaded[0]["bucket"] == "private-bucket"
    expected_digest = hashlib.sha256(_image_bytes()).hexdigest()
    assert uploaded[0]["key"] == (
        f"media/asset-id/v1/{expected_digest}/original.jpg"
    )
    assert uploaded[0]["reuse_existing"] is reuse_existing
    assert completed[0][1]["storage_provider"] == "cloudru"
    assert completed[0][1]["size_bytes"] == len(_image_bytes())


def test_lost_lease_during_cloud_upload_cannot_commit_or_mutate_job(monkeypatch):
    job = {
        "attempts": 1,
        "id": "job-id",
        "media_asset_id": "asset-id",
        "operation": "ingest_source",
        "source_platform": "telegram",
        "source_reference": {"kind": "telegram_file_id", "file_id": "file-id"},
        "media_version": 1,
    }
    monkeypatch.setattr(executor, "claim_next_media_sync_job", lambda **kwargs: dict(job))

    class Flag:
        value = False
        def set(self):
            self.value = True
        def is_set(self):
            return self.value

    class LostHeartbeat:
        def __init__(self, *args, **kwargs):
            self.lost = Flag()
        def stop(self):
            pass

    heartbeat = LostHeartbeat()
    monkeypatch.setattr(executor, "_LeaseHeartbeat", lambda *args, **kwargs: heartbeat)
    uploads = []

    def upload(*args, **kwargs):
        uploads.append(kwargs)
        # Model A's lease expiring while its already-started PUT is in flight.
        heartbeat.lost.set()
        return {
            "storage_provider": "cloudru",
            "storage_key": kwargs["key"],
            "size_bytes": len(kwargs["body"]),
            "checksum_sha256": "a" * 64,
            "verified": True,
        }

    monkeypatch.setattr(executor, "upload_verified_bytes", upload)
    monkeypatch.setattr(
        executor, "complete_media_sync_job",
        lambda *args, **kwargs: pytest.fail("stale worker must not commit READY"),
    )
    retry_calls = []
    monkeypatch.setattr(
        executor, "retry_media_sync_job",
        lambda *args, **kwargs: retry_calls.append((args, kwargs)) or None,
    )

    result = executor.process_one_telegram_media_job(
        worker_id="worker-A", session=FakeSession(), s3_client=object(),
        bucket="private-bucket", token="test-token",
    )

    # The in-flight external PUT cannot be cancelled, but the stale owner is fenced
    # from both READY completion and retry/status mutation in PostgreSQL.
    assert uploads[0]["key"] == (
        f"media/asset-id/v1/{hashlib.sha256(_image_bytes()).hexdigest()}/original.jpg"
    )
    assert result["status"] == "lease_lost"
    assert retry_calls[0][1]["worker_id"] == "worker-A"


def test_process_one_skips_cloud_put_when_heartbeat_already_lost_lease(monkeypatch):
    job = {
        "attempts": 1,
        "id": "job-id",
        "media_asset_id": "asset-id",
        "source_reference": {"kind": "telegram_file_id", "file_id": "file-id"},
        "media_version": 1,
    }
    monkeypatch.setattr(executor, "claim_next_media_sync_job", lambda **kwargs: dict(job))

    class LostHeartbeat:
        class Flag:
            def is_set(self):
                return True
        lost = Flag()
        def stop(self):
            pass

    monkeypatch.setattr(executor, "_LeaseHeartbeat", lambda *args, **kwargs: LostHeartbeat())
    monkeypatch.setattr(
        executor, "upload_verified_bytes",
        lambda *args, **kwargs: pytest.fail("stale worker must not start a Cloud.ru PUT"),
    )
    monkeypatch.setattr(
        executor, "retry_media_sync_job",
        lambda *args, **kwargs: None,
    )

    result = executor.process_one_telegram_media_job(
        worker_id="worker-A", session=FakeSession(), s3_client=object(),
        bucket="private-bucket", token="test-token",
    )
    assert result["status"] == "lease_lost"


def test_content_addressed_cloud_keys_are_stable_for_same_bytes_and_distinct_for_new_bytes(monkeypatch):
    job = {
        "attempts": 2,
        "id": "job-id",
        "media_asset_id": "asset-id",
        "source_reference": {"kind": "telegram_file_id", "file_id": "file-id"},
        "media_version": 1,
    }
    monkeypatch.setattr(executor, "claim_next_media_sync_job", lambda **kwargs: dict(job))

    class Heartbeat:
        class Flag:
            def is_set(self):
                return False
        lost = Flag()
        def stop(self):
            pass

    monkeypatch.setattr(executor, "_LeaseHeartbeat", lambda *args, **kwargs: Heartbeat())
    keys = []

    def upload(*args, **kwargs):
        keys.append(kwargs["key"])
        digest = hashlib.sha256(kwargs["body"]).hexdigest()
        return {
            "storage_provider": "cloudru",
            "storage_key": kwargs["key"],
            "size_bytes": len(kwargs["body"]),
            "checksum_sha256": digest,
            "verified": True,
        }

    monkeypatch.setattr(executor, "upload_verified_bytes", upload)
    monkeypatch.setattr(executor, "complete_media_sync_job", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        executor, "retry_media_sync_job",
        lambda *args, **kwargs: pytest.fail("valid content-addressed upload must complete"),
    )

    first = _image_bytes()
    changed_buffer = io.BytesIO()
    Image.new("RGB", (4, 4), (210, 30, 70)).save(changed_buffer, format="JPEG")
    changed = changed_buffer.getvalue()

    for payload in (first, first, changed):
        result = executor.process_one_telegram_media_job(
            worker_id="worker-B", session=FakeSession(data=payload),
            s3_client=object(), bucket="private-bucket", token="test-token",
        )
        assert result["status"] == "succeeded"

    assert keys[0] == keys[1]
    assert keys[0] != keys[2]


def test_process_one_dead_letters_invalid_image_without_repeated_retries(monkeypatch):
    job = {
        "id": "job-id",
        "media_asset_id": "asset-id",
        "source_reference": {"kind": "telegram_file_id", "file_id": "file-id"},
    }
    monkeypatch.setattr(executor, "claim_next_media_sync_job", lambda **kwargs: dict(job))
    retry_calls = []
    monkeypatch.setattr(
        executor,
        "retry_media_sync_job",
        lambda *args, **kwargs: retry_calls.append(kwargs) or "dead_letter",
    )
    result = executor.process_one_telegram_media_job(
        worker_id="server-1",
        session=FakeSession(data=b"not-an-image"),
        s3_client=object(),
        bucket="private-bucket",
        token="test-token",
    )
    assert result["status"] == "dead_letter"
    assert retry_calls[0]["max_attempts"] == 1


def test_process_one_suppresses_token_bearing_request_errors(monkeypatch):
    job = {
        "id": "job-id",
        "media_asset_id": "asset-id",
        "source_reference": {"kind": "telegram_file_id", "file_id": "file-id"},
    }
    monkeypatch.setattr(executor, "claim_next_media_sync_job", lambda **kwargs: dict(job))
    seen = []

    class BrokenSession:
        def get(self, url, **kwargs):
            raise RuntimeError("request failed at https://api.telegram.org/botTOPSECRET/getFile")

    monkeypatch.setattr(
        executor, "retry_media_sync_job",
        lambda job_id, error, **kwargs: seen.append(error) or "retry_wait",
    )
    result = executor.process_one_telegram_media_job(
        worker_id="server-1", session=BrokenSession(),
        s3_client=object(), bucket="private", token="TOPSECRET",
    )
    assert result["status"] == "retry_wait"
    assert "TOPSECRET" not in seen[0]
    assert "api.telegram.org" not in seen[0]


def test_run_forever_waits_when_queue_is_idle(monkeypatch):
    calls = []

    class StopAfterWait:
        def __init__(self):
            self.stopped = False
        def is_set(self):
            return self.stopped
        def wait(self, interval):
            calls.append(interval)
            self.stopped = True

    monkeypatch.setattr(executor, "run_batch", lambda **kwargs: [])
    stop = StopAfterWait()
    executor.run_forever(
        worker_id="server-loop", limit=10, poll_interval=1.5, stop_event=stop,
    )
    assert calls == [1.5]


def test_run_forever_backs_off_when_queue_is_idle_and_resets_after_work(monkeypatch):
    waits = []
    batches = iter([[], [], [], [{"status": "succeeded"}], []])

    class StopAfterFiveWaits:
        def is_set(self):
            return len(waits) >= 5

        def wait(self, interval):
            waits.append(interval)

    monkeypatch.setattr(executor, "run_batch", lambda **kwargs: next(batches))
    executor.run_forever(
        worker_id="server-loop",
        stop_event=StopAfterFiveWaits(),
        poll_interval=1,
    )
    assert waits == [1, 2, 4, 1, 1]


def test_run_forever_reconciles_at_start_then_throttles_the_scan(monkeypatch):
    reconcile_flags = []

    class StopAfterTwoWaits:
        def __init__(self):
            self.waits = 0

        def is_set(self):
            return self.waits >= 2

        def wait(self, _interval):
            self.waits += 1

    monkeypatch.setattr(
        executor, "run_batch",
        lambda **kwargs: reconcile_flags.append(kwargs["reconcile"]) or [],
    )
    executor.run_forever(
        worker_id="server-loop",
        stop_event=StopAfterTwoWaits(),
        poll_interval=0.5,
    )
    assert reconcile_flags == [True, False]


def test_run_forever_suppresses_exception_details(monkeypatch, capsys):
    calls = {"count": 0}

    class StopAfterWait:
        def is_set(self):
            return calls["count"] > 0
        def wait(self, interval):
            calls["count"] += 1

    monkeypatch.setattr(
        executor, "run_batch",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("secret-token-url")),
    )
    executor.run_forever(
        worker_id="server-loop", stop_event=StopAfterWait(), poll_interval=0.5,
    )
    output = capsys.readouterr().out
    assert "MEDIA_SYNC_LOOP_ERROR" in output
    assert "secret-token-url" not in output


def test_missing_telegram_configuration_does_not_consume_a_queue_attempt(monkeypatch):
    monkeypatch.delenv("TG_BOT_TOKEN", raising=False)
    monkeypatch.setattr(
        executor, "claim_next_media_sync_job",
        lambda **kwargs: pytest.fail("configuration must be validated before claim"),
    )
    with pytest.raises(RuntimeError, match="configuration"):
        executor.process_one_telegram_media_job(
            worker_id="server-1", s3_client=object(), bucket="private-bucket",
        )

def test_start_background_thread_uses_unique_owner_and_can_stop(monkeypatch):
    started = []

    class FakeThread:
        def __init__(self, *, target, kwargs, name, daemon):
            self.target = target
            self.kwargs = kwargs
            self.name = name
            self.daemon = daemon
            self.alive = False

        def start(self):
            self.alive = True
            started.append(self)

        def join(self, timeout=None):
            self.alive = False

        def is_alive(self):
            return self.alive

    monkeypatch.setattr(executor.threading, "Thread", FakeThread)
    handle = executor.start_background_thread(
        worker_id_prefix="frankfurt-media-sync",
        limit=10,
        poll_interval=2.0,
    )

    assert len(started) == 1
    thread = started[0]
    assert thread.name == "telegram-media-sync-executor"
    assert thread.daemon is True
    assert thread.kwargs["worker_id"].startswith("frankfurt-media-sync-")
    assert thread.kwargs["limit"] == 10
    assert thread.kwargs["poll_interval"] == 2.0
    handle.stop()
    assert thread.kwargs["stop_event"].is_set()
    assert handle.join(timeout=1) is True

