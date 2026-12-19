import socket

import pytest
import requests
from unittest.mock import Mock, patch

import avito_worker as worker


CIAN_URL = "https://www.cian.ru/rent/flat/123456/"
AVITO_URL = "https://www.avito.ru/moskva/kvartiry/123456"


@pytest.fixture(autouse=True)
def isolate_worker_io(monkeypatch):
    def blocked_network(*_args, **_kwargs):
        raise AssertionError("Network access is disabled in Avito Worker tests")

    monkeypatch.setattr(
        requests.sessions.Session, "request", blocked_network
    )
    monkeypatch.setattr(socket.socket, "connect", blocked_network)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked_network)
    monkeypatch.setattr(
        worker, "get", lambda _path: {"status": "ok", "rules": []}
    )
    monkeypatch.setattr(worker, "post", blocked_network)


def test_cian_placeholder_with_non_generic_title_is_diagnostic():
    page = (
        '<title>Почти готово</title><meta property="og:image" content="https://www.cian.ru/logo.jpg">',
        "Почти готово", CIAN_URL, 200, "text/html",
    )
    with patch.object(worker, "fetch_cian_page", return_value=page):
        result = worker.parse_cian_listing(CIAN_URL)
    assert result["access"] == "invalid_page"
    assert result["diagnostic_only"] is True
    assert not result.get("photos")


def test_cian_listing_success():
    listing = {
        "access": "ok",
        "title": "Квартира в аренду",
        "price": "75000",
        "description": "После ремонта",
        "final_url": CIAN_URL,
        "image_urls": [],
        "rooms": "2",
        "area": "54.5",
        "floor": "5",
        "floors": "9",
        "deposit": "30000",
        "prepayment": "15000",
    }
    with (
        patch.object(worker, "fetch_cian_page", return_value=(
            "<html></html>", "Циан", CIAN_URL, 200, "text/html"
        )),
        patch.object(worker, "parse_cian_html", return_value=listing),
    ):
        result = worker.parse_cian_listing(CIAN_URL)

    assert result["source"] == "cian"
    assert result["title"] == "Квартира в аренду"
    assert result["diagnostic_only"] is False
    assert result["total_floors"] == "9"
    assert result["deposit"] == "30000"
    assert result["prepayment"] == "15000"


def test_captcha_returns_diagnostic_only_without_photo_download():
    listing = {
        "access": "challenge",
        "title": "",
        "reason": "CAPTCHA detected",
        "image_urls": ["https://example.com/photo.jpg"],
    }
    with (
        patch.object(worker, "fetch_cian_page", return_value=(
            "<html></html>", "CAPTCHA", CIAN_URL, 200, "text/html"
        )),
        patch.object(worker, "parse_cian_html", return_value=listing),
        patch.object(worker.requests, "get") as photo_request,
    ):
        result = worker.parse_cian_listing(CIAN_URL)

    assert result["diagnostic_only"] is True
    assert result["access"] == "challenge"
    assert result["photos"] == []
    photo_request.assert_not_called()


def test_cian_job_is_sent_to_completion_endpoint():
    parsed = {
        "source": "cian",
        "title": "Квартира",
        "photos": [],
        "diagnostic_only": False,
    }
    job = {"id": "local-test", "url": CIAN_URL}
    with (
        patch.object(worker, "parse_cian_listing", return_value=parsed),
        patch.object(worker, "post") as post_mock,
    ):
        worker.process_job(job)

    post_mock.assert_called_once_with(
        "/worker/complete/local-test",
        {"result": parsed},
        log_response=True,
    )


def test_avito_job_keeps_its_own_parser():
    parsed = {"source": "avito", "title": "Avito listing", "photos": []}
    job = {"id": "avito-test", "url": AVITO_URL}
    with (
        patch.object(worker, "parse_avito_listing", return_value=parsed) as parser,
        patch.object(worker, "post") as post_mock,
    ):
        worker.process_job(job)

    parser.assert_called_once_with(AVITO_URL)
    post_mock.assert_called_once_with(
        "/worker/complete/avito-test",
        {"result": parsed},
        log_response=True,
    )

def test_avito_listing_maps_deposit_and_prepayment_separately():
    listing = {
        "title": "Квартира",
        "photos": [],
        "characteristics": [],
        "rooms": "2",
        "area": "50",
        "deposit": "30000",
        "prepayment": "15000",
        "floor": "3",
        "total_floors": "9",
    }
    with patch.object(worker, "parse_avito", return_value=listing):
        result = worker.parse_avito_listing(AVITO_URL)

    assert result["deposit"] == "30000"
    assert result["prepayment"] == "15000"



def test_team_queue_job_uses_shared_worker_completion_endpoint():
    parsed = {"source": "avito", "title": "Team listing", "photos": []}
    job = {
        "id": "team-job-1",
        "source_url": AVITO_URL,
        "destination_platform": "vk",
        "destination_peer_id": "123456",
    }
    with (
        patch.object(worker, "TEAM_QUEUE_MODE", True),
        patch.object(worker, "parse_avito_listing", return_value=parsed),
        patch.object(worker, "post") as post_mock,
    ):
        worker.process_job(job)

    post_mock.assert_called_once_with(
        "/team-worker/complete/team-job-1",
        {"result": parsed},
        log_response=True,
    )



def test_team_queue_checks_lease_before_sending_result():
    parsed = {"source": "avito", "title": "Lease guarded", "photos": []}
    job = {
        "id": "team-job-lease",
        "source_url": AVITO_URL,
        "destination_platform": "telegram",
        "destination_peer_id": "123",
    }
    calls = []
    class Guard:
        def ensure_owned(self):
            calls.append("ensure")
        def stop(self):
            calls.append("stop")
    with (
        patch.object(worker, "TEAM_QUEUE_MODE", True),
        patch.object(worker, "parse_avito_listing", return_value=parsed),
        patch.object(worker, "post", side_effect=lambda *a, **k: calls.append("post")),
    ):
        worker.process_job(job, lease_guard=Guard())

    assert calls == ["ensure", "post"]


def test_team_queue_does_not_send_if_lease_was_lost():
    parsed = {"source": "avito", "title": "Lease lost", "photos": []}
    job = {"id": "team-job-lost", "source_url": AVITO_URL}
    class LostGuard:
        def ensure_owned(self):
            raise RuntimeError("lease lost")
        def stop(self):
            pass
    with (
        patch.object(worker, "TEAM_QUEUE_MODE", True),
        patch.object(worker, "parse_avito_listing", return_value=parsed),
        patch.object(worker, "post") as post_mock,
    ):
        with pytest.raises(RuntimeError, match="lease lost"):
            worker.process_job(job, lease_guard=LostGuard())
    post_mock.assert_not_called()



def test_cian_manual_challenge_timeout_becomes_terminal_diagnostic_result():
    error = worker.CianPageNotReadyError(
        access="challenge",
        reason="Cian challenge was not resolved within 300 seconds.",
        url=CIAN_URL,
        title="Проверка безопасности",
    )
    with (
        patch.object(worker, "fetch_cian_page", side_effect=error),
        patch.object(worker, "parse_cian_html") as parse_html,
        patch.object(worker.requests, "get") as photo_request,
    ):
        result = worker.parse_cian_listing(CIAN_URL)

    assert result["source"] == "cian"
    assert result["diagnostic_only"] is True
    assert result["access"] == "challenge"
    assert result["reason"] == str(error)
    assert result["url"] == CIAN_URL
    assert result["photos"] == []
    parse_html.assert_not_called()
    photo_request.assert_not_called()


def test_cian_missing_content_timeout_is_diagnostic_not_a_challenge():
    error = worker.CianPageNotReadyError(
        access="unavailable",
        reason="Cian listing page did not become ready within 300 seconds.",
        url=CIAN_URL,
    )
    with patch.object(worker, "fetch_cian_page", side_effect=error):
        result = worker.parse_cian_listing(CIAN_URL)

    assert result["diagnostic_only"] is True
    assert result["access"] == "unavailable"
    assert result["reason"] == str(error)


def test_catalog_vk_outbox_poll_uses_existing_worker_queue(monkeypatch):
    calls = []
    monkeypatch.setattr(worker, "TEAM_QUEUE_MODE", True)
    monkeypatch.setattr(
        worker, "post",
        lambda path, timeout=None: calls.append((path, timeout)) or {"scheduled": True},
    )

    assert worker.poll_catalog_vk_delivery() is True
    assert calls == [("/catalog-vk/process-next", 210)]


def test_catalog_vk_outbox_poll_failure_does_not_stop_parser_worker(monkeypatch):
    monkeypatch.setattr(worker, "TEAM_QUEUE_MODE", True)
    monkeypatch.setattr(
        worker, "post",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("outbox unavailable")),
    )

    assert worker.poll_catalog_vk_delivery() is False




def test_catalog_vk_outbox_poll_logs_http_status_without_stopping_parser_worker(monkeypatch, caplog):
    response = requests.Response()
    response.status_code = 401
    error = requests.HTTPError("Unauthorized", response=response)
    monkeypatch.setattr(worker, "TEAM_QUEUE_MODE", True)
    monkeypatch.setattr(worker, "post", lambda *a, **k: (_ for _ in ()).throw(error))

    with caplog.at_level("WARNING", logger=worker.transfer_logger.name):
        assert worker.poll_catalog_vk_delivery() is False

    assert "CATALOG_VK_QUEUE_POLL_FAILED" in caplog.text
    assert "http_status=401" in caplog.text


def test_catalog_vk_outbox_poll_is_disabled_outside_team_queue_mode(monkeypatch):
    monkeypatch.setattr(worker, "TEAM_QUEUE_MODE", False)
    monkeypatch.setattr(
        worker, "post",
        lambda *a, **k: pytest.fail("legacy worker must not poll PostgreSQL catalog outbox"),
    )

    assert worker.poll_catalog_vk_delivery() is False



def test_opt_in_spool_persists_photos_before_existing_render_delivery():
    parsed = {"source": "avito", "title": "Spool order", "photos": ["base64-photo"]}
    job = {"id": "spool-job-1", "url": AVITO_URL}
    events = []

    def persist(**kwargs):
        events.append("spool")
        assert kwargs["worker_job_id"] == "spool-job-1"
        assert kwargs["source_platform"] == "avito"
        assert kwargs["photo_payloads"] == ["base64-photo"]
        return {"photos": [{"photo_index": 0}]}

    def send(path, payload=None, log_response=False, timeout=180):
        events.append("render")
        assert payload == {"result": parsed}
        return {"status": "ok"}

    with (
        patch.object(worker, "LOCAL_MEDIA_SPOOL_ENABLED", True),
        patch.object(worker, "parse_avito_listing", return_value=parsed),
        patch.object(worker, "persist_job_photos", side_effect=persist),
        patch.object(worker, "get", return_value={"rules": []}),
        patch.object(worker, "post", side_effect=send),
    ):
        worker.process_job(job)

    assert events == ["spool", "render"]


def test_opt_in_spool_failure_does_not_block_existing_delivery():
    parsed = {"source": "cian", "title": "Spool failure", "photos": ["base64-photo"]}
    job = {"id": "spool-job-2", "url": CIAN_URL}

    with (
        patch.object(worker, "LOCAL_MEDIA_SPOOL_ENABLED", True),
        patch.object(worker, "parse_cian_listing", return_value=parsed),
        patch.object(worker, "persist_job_photos", side_effect=RuntimeError("disk unavailable")),
        patch.object(worker, "get", return_value={"rules": []}),
        patch.object(worker, "post", return_value={"status": "ok"}) as post_mock,
    ):
        worker.process_job(job)

    post_mock.assert_called_once_with(
        "/worker/complete/spool-job-2",
        {"result": parsed},
        log_response=True,
    )


def test_local_upload_metadata_is_registered_before_delivery_and_draft_link_saved():
    parsed = {"source": "avito", "title": "Local upload", "photos": ["base64-photo"]}
    job = {"id": "spool-job-upload", "url": AVITO_URL}
    persisted = {
        "source_platform": "avito",
        "media_version": 1,
        "photos": [{
            "photo_index": 0, "sort_order": 0, "mime_type": "image/jpeg",
            "size_bytes": 1234, "checksum_sha256": "a" * 64,
        }],
    }
    calls = []
    def send(path, payload=None, log_response=False, timeout=180):
        calls.append(payload["result"].get("_local_media_manifest"))
        return {
            "status": "ok",
            "draft_id": "draft-upload-1",
            "local_media_registered": True,
        }

    with (
        patch.object(worker, "LOCAL_MEDIA_SPOOL_ENABLED", True),
        patch.object(worker, "LOCAL_MEDIA_UPLOAD_ENABLED", True),
        patch.object(worker, "TEAM_QUEUE_MODE", True),
        patch.object(worker, "parse_avito_listing", return_value=parsed),
        patch.object(worker, "persist_job_photos", return_value=persisted),
        patch.object(worker, "set_job_draft_id") as link_draft,
        patch.object(worker, "get", return_value={"rules": []}),
        patch.object(worker, "post", side_effect=send),
    ):
        worker.process_job(job)

    assert calls == [{
        "worker_job_id": "spool-job-upload",
        "source_platform": "avito",
        "media_version": 1,
        "photos": [{
            "photo_index": 0, "sort_order": 0, "mime_type": "image/jpeg",
            "size_bytes": 1234, "checksum_sha256": "a" * 64,
        }],
    }]
    link_draft.assert_called_once_with(
        "spool-job-upload", "draft-upload-1", root=worker.LOCAL_MEDIA_SPOOL_DIR,
    )



def test_local_media_spool_is_disabled_by_default_for_legacy_delivery():
    parsed = {"source": "avito", "title": "Legacy", "photos": ["base64-photo"]}
    job = {"id": "spool-job-3", "url": AVITO_URL}

    with (
        patch.object(worker, "LOCAL_MEDIA_SPOOL_ENABLED", False),
        patch.object(worker, "parse_avito_listing", return_value=parsed),
        patch.object(worker, "persist_job_photos") as persist,
        patch.object(worker, "get", return_value={"rules": []}),
        patch.object(worker, "post", return_value={"status": "ok"}),
    ):
        worker.process_job(job)

    persist.assert_not_called()


@pytest.mark.parametrize(
    "spool_enabled,upload_enabled,team_queue_enabled,expected",
    [
        (False, False, False, False),
        (False, False, True, False),
        (False, True, False, False),
        (False, True, True, False),
        (True, False, False, False),
        (True, False, True, False),
        (True, True, False, False),
        (True, True, True, True),
    ],
)
def test_local_media_upload_mode_requires_all_three_flags(
    spool_enabled, upload_enabled, team_queue_enabled, expected,
):
    assert worker.local_media_upload_mode_enabled(
        spool_enabled=spool_enabled,
        upload_enabled=upload_enabled,
        team_queue_enabled=team_queue_enabled,
    ) is expected



@pytest.mark.parametrize(
    "spool_enabled,upload_enabled,team_queue_enabled,expected_endpoint,expected_manifest",
    [
        (False, False, False, "/worker/complete/flag-matrix-job", False),
        (False, False, True, "/team-worker/complete/flag-matrix-job", False),
        (False, True, False, "/worker/complete/flag-matrix-job", False),
        (False, True, True, "/team-worker/complete/flag-matrix-job", False),
        (True, False, False, "/worker/complete/flag-matrix-job", False),
        (True, False, True, "/team-worker/complete/flag-matrix-job", False),
        (True, True, False, "/worker/complete/flag-matrix-job", False),
        (True, True, True, "/team-worker/complete/flag-matrix-job", True),
    ],
)
def test_process_job_flag_matrix_routes_endpoint_and_manifest(
    spool_enabled, upload_enabled, team_queue_enabled,
    expected_endpoint, expected_manifest,
):
    parsed = {
        "source": "avito",
        "title": "Flag matrix",
        "photos": ["base64-photo"],
    }
    persisted = {
        "source_platform": "avito",
        "media_version": 1,
        "photos": [{
            "photo_index": 0,
            "sort_order": 0,
            "mime_type": "image/jpeg",
            "size_bytes": 1234,
            "checksum_sha256": "a" * 64,
        }],
    }
    with (
        patch.object(worker, "LOCAL_MEDIA_SPOOL_ENABLED", spool_enabled),
        patch.object(worker, "LOCAL_MEDIA_UPLOAD_ENABLED", upload_enabled),
        patch.object(worker, "TEAM_QUEUE_MODE", team_queue_enabled),
        patch.object(worker, "parse_avito_listing", return_value=dict(parsed)),
        patch.object(worker, "parse_cian_listing") as parse_cian,
        patch.object(worker, "persist_job_photos", return_value=persisted) as persist,
        patch.object(worker, "inspect_spool_capacity", return_value={"allowed": True, "reason": None, "total_bytes": 0, "pending_bytes": 0, "manifest_count": 0, "oldest_pending_age_seconds": None, "free_bytes": 10**12}) as capacity,
        patch.object(worker, "get", return_value={"rules": []}),
        patch.object(worker, "post", return_value={"status": "ok"}) as post_mock,
    ):
        worker.process_job({
            "id": "flag-matrix-job",
            "url": AVITO_URL,
        })

    assert post_mock.call_count == 1
    args, kwargs = post_mock.call_args
    assert args[0] == expected_endpoint
    sent_result = args[1]["result"]
    assert ("_local_media_manifest" in sent_result) is expected_manifest
    if spool_enabled:
        persist.assert_called_once()
    else:
        persist.assert_not_called()
    parse_cian.assert_not_called()



class _ImmediateRetryWait:
    def __init__(self):
        self.waits = []

    def wait(self, seconds):
        self.waits.append(seconds)
        return False

    def is_set(self):
        return False


def test_lease_heartbeat_interval_cannot_exceed_sending_lease(monkeypatch):
    monkeypatch.setenv("AVITO_WORKER_LEASE_RENEW_SECONDS", "300")
    heartbeat = worker._LeaseHeartbeat("lease-interval-cap")
    assert heartbeat.interval == 60


def test_lease_heartbeat_recovers_after_transient_render_503(monkeypatch):
    response = requests.Response()
    response.status_code = 503
    unavailable = requests.HTTPError("Render unavailable", response=response)
    heartbeat = worker._LeaseHeartbeat("lease-retry-503")
    wait = _ImmediateRetryWait()
    heartbeat._stop = wait
    monkeypatch.setattr(worker, "post", Mock(side_effect=[unavailable, {"status": "ok"}]))

    assert heartbeat._renew_with_retries() is True
    assert heartbeat._lost.is_set() is False
    assert len(wait.waits) == 1
    assert wait.waits[0] == heartbeat.retry_delay


def test_lease_heartbeat_recovers_after_transient_connection_error(monkeypatch):
    heartbeat = worker._LeaseHeartbeat("lease-retry-network")
    wait = _ImmediateRetryWait()
    heartbeat._stop = wait
    post_mock = Mock(
        side_effect=[requests.ConnectionError("temporary network failure"), {"status": "ok"}]
    )
    monkeypatch.setattr(worker, "post", post_mock)

    assert heartbeat._renew_with_retries() is True
    assert post_mock.call_count == 2
    assert heartbeat._lost.is_set() is False


@pytest.mark.parametrize("status_code", [401, 403, 404, 409])
def test_lease_heartbeat_fails_closed_on_permanent_http_error(monkeypatch, status_code):
    response = requests.Response()
    response.status_code = status_code
    error = requests.HTTPError(f"HTTP {status_code}", response=response)
    heartbeat = worker._LeaseHeartbeat(f"lease-permanent-{status_code}")
    wait = _ImmediateRetryWait()
    heartbeat._stop = wait
    post_mock = Mock(side_effect=error)
    monkeypatch.setattr(worker, "post", post_mock)

    assert heartbeat._renew_with_retries() is False
    assert heartbeat._lost.is_set() is True
    assert post_mock.call_count == 1
    assert wait.waits == []


def test_lease_heartbeat_guard_blocks_delivery_after_permanent_renewal_failure(monkeypatch):
    response = requests.Response()
    response.status_code = 409
    heartbeat = worker._LeaseHeartbeat("lease-lost-guard")
    heartbeat._stop = _ImmediateRetryWait()
    monkeypatch.setattr(
        worker,
        "post",
        Mock(side_effect=requests.HTTPError("lease lost", response=response)),
    )

    assert heartbeat._renew_with_retries() is False
    with pytest.raises(RuntimeError, match="lease.*lost"):
        heartbeat.ensure_owned()

@pytest.mark.parametrize(
    ("current_delay", "base_delay", "expected"),
    [(2, 2, 4), (4, 2, 8), (16, 2, 30), (30, 2, 30), (1, 3, 3)],
)
def test_render_connection_backoff_grows_to_cap(current_delay, base_delay, expected):
    assert worker._next_render_connection_backoff(
        current_delay, base_delay
    ) == expected




def test_worker_loop_finishes_a_claimed_job_then_stops_claiming(monkeypatch):
    shutdown_event = worker.threading.Event()
    claimed_jobs = []
    monkeypatch.setattr(worker, "TEAM_QUEUE_MODE", False)
    monkeypatch.setattr(worker, "POLL_SECONDS", 1)
    monkeypatch.setattr(worker, "poll_catalog_vk_delivery", lambda: None)

    def claim_and_request_shutdown(path):
        assert path == "/worker/claim"
        shutdown_event.set()
        return {"job": {"id": "shutdown-job", "url": AVITO_URL}}

    monkeypatch.setattr(worker, "post", claim_and_request_shutdown)
    monkeypatch.setattr(
        worker, "process_job",
        lambda job, lease_guard=None: claimed_jobs.append(job["id"]),
    )

    worker._run_worker_loop(shutdown_event)

    assert claimed_jobs == ["shutdown-job"]


def test_main_stops_uploader_and_restores_signal_handlers(monkeypatch):
    events = []

    class FakeUploaderHandle:
        def stop(self):
            events.append("stop")

        def join(self, timeout=None):
            events.append(("join", timeout))
            return True

    class FakeSignal:
        SIGINT = 2
        SIGTERM = 15

        @staticmethod
        def getsignal(signum):
            return f"previous-{signum}"

        @staticmethod
        def signal(signum, handler):
            events.append(("signal", signum, handler))
            if callable(handler):
                handler(signum, None)

    handle = FakeUploaderHandle()
    monkeypatch.setattr(worker, "signal", FakeSignal)
    monkeypatch.setattr(worker, "initialize_worker", lambda: None)
    monkeypatch.setattr(worker, "WORKER_SECRET", "test-secret")
    monkeypatch.setattr(worker, "LOCAL_MEDIA_UPLOAD_ENABLED", True)
    monkeypatch.setattr(worker, "local_media_upload_mode_enabled", lambda: True)
    monkeypatch.setattr(worker, "start_uploader_thread", lambda **kwargs: handle)

    worker.main()

    assert "stop" in events
    assert ("join", 5) in events
    assert ("signal", 2, "previous-2") in events
    assert ("signal", 15, "previous-15") in events



def test_worker_skips_local_spool_when_capacity_is_exhausted_and_keeps_delivery(monkeypatch):
    parsed = {
        "source": "avito",
        "title": "Capacity guard",
        "photos": ["base64-photo-payload"],
    }
    with (
        patch.object(worker, "LOCAL_MEDIA_SPOOL_ENABLED", True),
        patch.object(worker, "LOCAL_MEDIA_UPLOAD_ENABLED", True),
        patch.object(worker, "TEAM_QUEUE_MODE", True),
        patch.object(
            worker, "inspect_spool_capacity",
            return_value={
                "allowed": False, "reason": "disk_free_low",
                "total_bytes": 1000, "pending_bytes": 800,
                "manifest_count": 4, "oldest_pending_age_seconds": 300,
                "free_bytes": 500,
            },
        ),
        patch.object(worker, "parse_avito_listing", return_value=parsed),
        patch.object(worker, "parse_cian_listing"),
        patch.object(worker, "persist_job_photos") as persist,
        patch.object(worker, "get", return_value={"rules": []}),
        patch.object(worker, "post", return_value={"status": "ok"}) as post_mock,
    ):
        worker.process_job({"id": "capacity-full-job", "url": AVITO_URL})

    persist.assert_not_called()
    post_mock.assert_called_once()
    assert post_mock.call_args.args[0] == "/team-worker/complete/capacity-full-job"
    sent_result = post_mock.call_args.args[1]["result"]
    assert sent_result["photos"] == ["base64-photo-payload"]
    assert "_local_media_manifest" not in sent_result
