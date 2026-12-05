import socket

import pytest
import requests

from flask import Flask

import avito_worker as worker
import team_worker_api as api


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


def test_cian_diagnostic_job_flows_through_team_completion_without_listing_history(
    monkeypatch,
):
    app = Flask(__name__)
    app.register_blueprint(api.team_worker_api)
    client = app.test_client()

    job = {
        "id": "cian-diagnostic-flow",
        "source_url": "https://www.cian.ru/rent/flat/123456/",
        "destination_platform": "telegram",
        "destination_peer_id": "123",
    }
    diagnostic = {
        "source": "cian",
        "diagnostic_only": True,
        "title": "",
        "reason": "Cian challenge did not clear",
        "access": "challenge",
        "url": job["source_url"],
        "photos": [],
    }
    delivered = []
    completed = []

    monkeypatch.setattr(worker, "TEAM_QUEUE_MODE", True)
    monkeypatch.setattr(worker, "parse_cian_listing", lambda url: diagnostic)
    monkeypatch.setattr(api, "queue_enabled", lambda: True)
    monkeypatch.setattr(api, "_authorized", lambda: True)
    monkeypatch.setattr(api, "_worker_identity", lambda: "worker-integration-test")
    monkeypatch.setattr(api, "get_job", lambda job_id: job)
    monkeypatch.setattr(api, "mark_job_sending", lambda *a, **k: True)
    monkeypatch.setattr(
        api, "_deliver",
        lambda actual_job, result: delivered.append(
            (actual_job, api._format_listing(result))
        ),
    )
    monkeypatch.setattr(
        api, "record_successful_processing",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("diagnostic result must not enter listing history")
        ),
    )
    monkeypatch.setattr(
        api, "complete_job",
        lambda *a, **k: completed.append((a, k)) or True,
    )

    def post_to_flask(path, payload=None, log_response=False):
        response = client.post(path, json=payload or {})
        assert response.status_code == 200
        return response.get_json()

    monkeypatch.setattr(worker, "post", post_to_flask)

    worker.process_job(job)

    assert len(delivered) == 1
    assert delivered[0][0] == job
    assert "Не удалось получить данные объявления" in delivered[0][1]
    assert "Cian challenge did not clear" in delivered[0][1]
    assert completed == [
        (("cian-diagnostic-flow",), {"worker_id": "worker-integration-test"})
    ]
