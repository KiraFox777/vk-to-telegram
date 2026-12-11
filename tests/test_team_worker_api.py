import os

import pytest
from flask import Flask

import team_worker_api as api


@pytest.fixture()
def client(monkeypatch):
    app = Flask(__name__)
    app.register_blueprint(api.team_worker_api)
    monkeypatch.setattr(api, "queue_enabled", lambda: True)
    monkeypatch.setattr(api, "_authorized", lambda: True)
    monkeypatch.setattr(api, "_worker_identity", lambda: "worker-test")
    return app.test_client()


class _TelegramNoticeResponse:
    def __init__(self, *, ok=True, body=None, status_code=200):
        self.ok = ok
        self.status_code = status_code
        self._body = {"ok": True} if body is None else body

    def json(self):
        return self._body


@pytest.mark.parametrize(
    ("response", "accepted"),
    [
        (_TelegramNoticeResponse(), True),
        (_TelegramNoticeResponse(ok=False, status_code=503), False),
        (_TelegramNoticeResponse(status_code=302), False),
        (_TelegramNoticeResponse(body={"ok": False}), False),
        (_TelegramNoticeResponse(body={"ok": "true"}), False),
        (_TelegramNoticeResponse(body=[]), False),
        (None, False),
    ],
)
def test_telegram_notice_requires_confirmed_bot_api_success(response, accepted):
    assert api._telegram_notice_accepted(response) is accepted


def test_telegram_post_state_disables_redirects_and_treats_redirect_as_unknown(monkeypatch):
    calls = []

    class RedirectResponse:
        status_code = 302
        ok = True

        def json(self):
            return {"ok": True}

    def fake_post(endpoint, **kwargs):
        calls.append((endpoint, kwargs))
        return RedirectResponse()

    monkeypatch.setattr(api.requests, "post", fake_post)
    state, response = api._telegram_post_state(
        "https://api.telegram.org/botTEST/sendMessage",
        json={"chat_id": 1, "text": "test"},
        timeout=10,
    )

    assert state is None
    assert response.status_code == 302
    assert calls[0][1]["allow_redirects"] is False


def test_claim_returns_job_in_worker_compatible_shape(client, monkeypatch):
    expected = {
        "id": "job-1",
        "source_url": "https://www.avito.ru/item/1",
        "destination_platform": "telegram",
    }
    monkeypatch.setattr(api, "claim_next_job", lambda **kwargs: dict(expected))
    response = client.post("/team-worker/claim")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["job"]["url"] == expected["source_url"]
    assert payload["job"]["destination_platform"] == "telegram"


def test_claim_is_disabled_by_default(client, monkeypatch):
    monkeypatch.setattr(api, "queue_enabled", lambda: False)
    response = client.post("/team-worker/claim")
    assert response.status_code == 404


def test_claim_requires_worker_secret(client, monkeypatch):
    monkeypatch.setattr(api, "_authorized", lambda: False)
    response = client.post("/team-worker/claim")
    assert response.status_code == 401


@pytest.mark.parametrize(
    ("configured", "supplied", "authorized"),
    [
        (None, "unit-test-secret", False),
        ("", "unit-test-secret", False),
        ("unit-test-secret", "", False),
        ("unit-test-secret", "different-test-secret", False),
        ("unit-test-secret", "unit-test-secret", True),
    ],
)
def test_worker_authorization_handles_empty_and_mismatched_secrets(
    monkeypatch, configured, supplied, authorized
):
    if configured is None:
        monkeypatch.delenv("LOCAL_SERVER_SECRET", raising=False)
    else:
        monkeypatch.setenv("LOCAL_SERVER_SECRET", configured)

    app = Flask(__name__)
    with app.test_request_context(headers={"X-Local-Secret": supplied}):
        assert api._authorized() is authorized


def test_complete_marks_ambiguous_delivery_unknown_and_does_not_retry(client, monkeypatch):
    job = {
        "id": "job-1",
        "destination_platform": "telegram",
        "destination_peer_id": "123",
    }
    transitions = []
    monkeypatch.setattr(api, "get_job", lambda job_id: job)
    monkeypatch.setattr(api, "mark_job_sending", lambda *a, **k: True)
    monkeypatch.setattr(api, "_deliver", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("timeout")))
    monkeypatch.setattr(
        api, "mark_job_unknown",
        lambda *a, **k: transitions.append(("unknown", a[0], k["worker_id"])) or True,
    )
    monkeypatch.setattr(
        api, "complete_job",
        lambda *a, **k: pytest.fail("ambiguous delivery must not be marked done"),
    )

    response = client.post("/team-worker/complete/job-1", json={"result": {"title": "Test"}})
    assert response.status_code == 200
    assert response.get_json()["delivery_state"] == "unknown"
    assert transitions == [("unknown", "job-1", "worker-test")]


def test_complete_terminally_fails_vk_delivery_blocked_by_runtime_policy(
    client, monkeypatch
):
    job = {
        "id": "job-vk",
        "destination_platform": "vk",
        "destination_peer_id": "7654321",
    }
    failed = []
    monkeypatch.setattr(api, "get_job", lambda job_id: job)
    monkeypatch.setattr(api, "mark_job_sending", lambda *a, **k: True)
    monkeypatch.setattr(
        api, "_deliver",
        lambda *a, **k: (_ for _ in ()).throw(
            api._DeliveryBlocked("VK delivery is disabled outside production")
        ),
    )
    monkeypatch.setattr(
        api, "fail_job",
        lambda *a, **k: failed.append((a, k)) or True,
    )
    monkeypatch.setattr(
        api, "mark_job_unknown",
        lambda *a, **k: pytest.fail("A policy block is a definitive failure"),
    )
    monkeypatch.setattr(
        api, "retry_job",
        lambda *a, **k: pytest.fail("A policy block must not be retried"),
    )

    response = client.post(
        "/team-worker/complete/job-vk",
        json={"result": {"title": "Flat"}},
    )

    assert response.status_code == 200
    assert response.get_json() == {
        "status": "ok",
        "job_status": "error",
        "delivery_state": "blocked",
    }
    assert failed == [
        (
            ("job-vk", "VK delivery is disabled outside production"),
            {"worker_id": "worker-test", "delivery_rejected": True},
        )
    ]


def test_complete_is_idempotent_after_job_was_already_delivered(client, monkeypatch):
    job = {"id": "job-1", "status": "done"}
    monkeypatch.setattr(api, "get_job", lambda job_id: job)
    monkeypatch.setattr(api, "mark_job_sending", lambda *a, **k: False)
    response = client.post("/team-worker/complete/job-1", json={"result": {"title": "Test"}})
    assert response.status_code == 200
    assert response.get_json()["duplicate"] is True


def test_fail_retries_only_the_current_workers_processing_job(client, monkeypatch):
    calls = {}
    def fake_retry(job_id, error, **kwargs):
        calls.update(job_id=job_id, error=error, **kwargs)
        return "pending"
    monkeypatch.setattr(api, "retry_job", fake_retry)
    response = client.post("/team-worker/fail/job-1", json={"error": "browser crashed"})
    assert response.status_code == 200
    assert calls["worker_id"] == "worker-test"
    assert calls["max_attempts"] == 3

def test_renew_extends_only_current_worker_lease(client, monkeypatch):
    calls = {}
    def fake_renew(job_id, **kwargs):
        calls.update(job_id=job_id, **kwargs)
        return True
    monkeypatch.setattr(api, "renew_job_lease", fake_renew)
    response = client.post("/team-worker/renew/job-42")
    assert response.status_code == 200
    assert response.get_json()["renewed"] is True
    assert calls == {
        "job_id": "job-42",
        "worker_id": "worker-test",
        "lease_seconds": 900,
    }


def test_renew_rejects_lost_or_expired_lease(client, monkeypatch):
    monkeypatch.setattr(api, "renew_job_lease", lambda *a, **k: False)
    response = client.post("/team-worker/renew/job-42")
    assert response.status_code == 409
    assert response.get_json()["status"] == "error"


def test_renew_requires_authorization(client, monkeypatch):
    monkeypatch.setattr(api, "_authorized", lambda: False)
    response = client.post("/team-worker/renew/job-42")
    assert response.status_code == 401



def test_worker_identity_uses_valid_per_process_header(client, monkeypatch):
    monkeypatch.undo()
    with client.application.test_request_context(
        headers={"X-Worker-ID": "worker-instance-123"}
    ):
        assert api._worker_identity() == "worker-instance-123"


def test_worker_identity_uses_unique_fallback_when_header_is_invalid(client, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setenv("TEAM_BOT_WORKER_ID", "configured-worker")
    with client.application.test_request_context(
        headers={"X-Worker-ID": "bad worker id"}
    ):
        first = api._worker_identity()
        second = api._worker_identity()
    assert first.startswith("configured-worker-")
    assert second.startswith("configured-worker-")
    assert first != second
    assert len(first) <= 128


def test_complete_retries_only_after_confirmed_telegram_rejection(client, monkeypatch):
    job = {
        "id": "job-1",
        "destination_platform": "telegram",
        "destination_peer_id": "123",
    }
    transitions = []
    monkeypatch.setattr(api, "get_job", lambda job_id: job)
    monkeypatch.setattr(api, "mark_job_sending", lambda *a, **k: True)
    monkeypatch.setattr(api, "_deliver", lambda *a, **k: (_ for _ in ()).throw(api._DeliveryRejected("Telegram rejected")))
    monkeypatch.setattr(
        api, "retry_job",
        lambda *a, **k: transitions.append((a, k)) or "pending",
    )
    response = client.post(
        "/team-worker/complete/job-1",
        json={"result": {"title": "Flat"}},
    )
    assert response.status_code == 200
    assert response.get_json()["job_status"] == "pending"
    assert transitions[0][1]["delivery_rejected"] is True



def test_diagnostic_result_formats_as_warning_not_empty_listing():
    message = api._format_listing({
        "diagnostic_only": True,
        "reason": "Cian challenge did not clear",
        "access": "challenge",
        "url": "https://www.cian.ru/rent/flat/123456/",
    })
    assert "Не удалось получить данные объявления" in message
    assert "Cian challenge did not clear" in message
    assert "Доступ: challenge" in message
    assert "https://www.cian.ru/rent/flat/123456/" in message
    assert "Объявление обработано" not in message


def test_diagnostic_completion_delivers_warning_without_recording_listing_history(
    client, monkeypatch
):
    job = {
        "id": "job-cian-diagnostic",
        "source_url": "https://www.cian.ru/rent/flat/123456/",
        "destination_platform": "telegram",
        "destination_peer_id": "123",
    }
    result = {
        "source": "cian",
        "diagnostic_only": True,
        "reason": "Cian challenge did not clear",
        "access": "challenge",
        "url": job["source_url"],
        "photos": [],
    }
    delivered = []
    completed = []

    monkeypatch.setattr(api, "get_job", lambda job_id: job)
    monkeypatch.setattr(api, "mark_job_sending", lambda *a, **k: True)
    monkeypatch.setattr(
        api, "_deliver",
        lambda actual_job, actual_result: delivered.append((actual_job, actual_result)),
    )
    monkeypatch.setattr(
        api, "record_successful_processing",
        lambda *a, **k: pytest.fail("diagnostic result must not enter listing history"),
    )
    monkeypatch.setattr(
        api, "complete_job",
        lambda *a, **k: completed.append((a, k)) or True,
    )

    response = client.post(
        "/team-worker/complete/job-cian-diagnostic",
        json={"result": result},
    )

    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}
    assert delivered == [(job, result)]
    assert completed == [(("job-cian-diagnostic",), {"worker_id": "worker-test"})]



def test_deliver_sends_one_media_album_then_one_control_card(monkeypatch):
    import base64
    import json

    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    draft_calls = []
    media_refs = []
    control_refs = []
    requests_seen = []

    monkeypatch.setattr(
        api, "create_or_update_listing_draft",
        lambda **kwargs: draft_calls.append(kwargs) or "12345678-1234-5678-1234-567812345678",
    )
    monkeypatch.setattr(
        api, "set_listing_draft_media_metadata",
        lambda *args, **kwargs: media_refs.append((args, kwargs)) or True,
    )
    monkeypatch.setattr(
        api, "set_listing_draft_control_message",
        lambda *args, **kwargs: control_refs.append((args, kwargs)) or True,
    )

    class FakeResponse:
        ok = True

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    album_body = {
        "ok": True,
        "result": [
            {"message_id": 101, "photo": [{"file_id": "file-a"}]},
            {"message_id": 102, "photo": [{"file_id": "file-b"}]},
        ],
    }
    control_body = {
        "ok": True,
        "result": {"message_id": 103},
    }

    def fake_post_state(endpoint, **kwargs):
        requests_seen.append((endpoint, kwargs))
        return True, FakeResponse(album_body if len(requests_seen) == 1 else control_body)

    monkeypatch.setattr(api, "_telegram_post_state", fake_post_state)

    job = {
        "id": "job-album",
        "user_id": 7,
        "source_url": "https://www.avito.ru/item/123",
        "destination_platform": "telegram",
        "destination_peer_id": "555",
    }
    result = {
        "title": "Дом",
        "address": "Москва",
        "photos": [
            base64.b64encode(b"photo-a").decode("ascii"),
            base64.b64encode(b"photo-b").decode("ascii"),
        ],
    }

    delivered = api._deliver(job, result)

    assert len(requests_seen) == 2
    album_endpoint, album_kwargs = requests_seen[0]
    assert album_endpoint.endswith("/sendMediaGroup")
    media = json.loads(album_kwargs["data"]["media"])
    assert len(media) == 2
    assert media[0]["caption"]
    assert "caption" not in media[1]
    assert "reply_markup" not in album_kwargs["data"]

    control_endpoint, control_kwargs = requests_seen[1]
    assert control_endpoint.endswith("/sendMessage")
    assert control_kwargs["json"]["text"] == "Объявление обработано. Выберите действие:"
    keyboard = control_kwargs["json"]["reply_markup"]["inline_keyboard"]
    assert [button["text"] for row in keyboard for button in row] == [
        "📤 Опубликовать", "✏️ Редактировать", "➕ Добавить объект",
    ]

    assert draft_calls[0]["payload"]["photos_count"] == 2
    assert "photos" not in draft_calls[0]["payload"]
    assert len(media_refs) == 1
    assert media_refs[0][1]["message_ids"] == [101, 102]
    assert media_refs[0][1]["file_ids"] == ["file-a", "file-b"]
    assert control_refs[0][1]["chat_id"] == "555"
    assert control_refs[0][1]["message_id"] == 103
    assert delivered["media_message_ids"] == [101, 102]
    assert delivered["control_message_id"] == 103



def test_deliver_uses_listing_text_itself_as_control_card_when_no_photos(monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    control_refs = []
    requests_seen = []

    monkeypatch.setattr(
        api, "create_or_update_listing_draft",
        lambda **kwargs: "12345678-1234-5678-1234-567812345678",
    )
    monkeypatch.setattr(
        api, "set_listing_draft_control_message",
        lambda *args, **kwargs: control_refs.append((args, kwargs)) or True,
    )

    class FakeResponse:
        ok = True

        def json(self):
            return {"ok": True, "result": {"message_id": 201}}

    def fake_post_state(endpoint, **kwargs):
        requests_seen.append((endpoint, kwargs))
        return True, FakeResponse()

    monkeypatch.setattr(api, "_telegram_post_state", fake_post_state)

    job = {
        "id": "job-text",
        "user_id": 7,
        "source_url": "https://www.avito.ru/item/456",
        "destination_platform": "telegram",
        "destination_peer_id": "555",
    }
    result = {"title": "Дом без фотографий", "photos": []}

    delivered = api._deliver(job, result)

    assert len(requests_seen) == 1
    endpoint, kwargs = requests_seen[0]
    assert endpoint.endswith("/sendMessage")
    assert kwargs["json"]["text"].startswith("Дом без фотографий")
    keyboard = kwargs["json"]["reply_markup"]["inline_keyboard"]
    assert [button["text"] for row in keyboard for button in row] == [
        "📤 Опубликовать", "✏️ Редактировать", "➕ Добавить объект",
    ]
    assert control_refs[0][1] == {
        "user_id": 7, "chat_id": "555", "message_id": 201,
    }
    assert delivered == {
        "draft_id": "12345678-1234-5678-1234-567812345678",
        "media_message_ids": [],
        "control_message_id": 201,
        "local_media_registered": False,
        "local_media_assets": [],
    }



def test_youla_text_listing_reuses_original_message_for_control_keyboard(monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    control_refs = []
    requests_seen = []

    monkeypatch.setattr(
        api, "create_or_update_listing_draft",
        lambda **kwargs: "12345678-1234-5678-1234-567812345678",
    )
    monkeypatch.setattr(
        api, "set_listing_draft_control_message",
        lambda *args, **kwargs: control_refs.append((args, kwargs)) or True,
    )

    class FakeResponse:
        ok = True

        def json(self):
            return {"ok": True, "result": True}

    def fake_post_state(endpoint, **kwargs):
        requests_seen.append((endpoint, kwargs))
        return True, FakeResponse()

    monkeypatch.setattr(api, "_telegram_post_state", fake_post_state)

    class DeliveryResponse:
        def json(self):
            return {"ok": True, "result": {"message_id": 301}}

    job = {
        "user_id": 7,
        "destination_peer_id": "555",
        "source_url": "https://youla.ru/item/789",
    }
    result = {"title": "Дом", "photos": []}

    delivered = api.send_listing_control_card(job, result, DeliveryResponse())

    assert len(requests_seen) == 1
    endpoint, kwargs = requests_seen[0]
    assert endpoint.endswith("/editMessageReplyMarkup")
    assert kwargs["json"]["chat_id"] == "555"
    assert kwargs["json"]["message_id"] == 301
    assert [button["text"] for row in kwargs["json"]["reply_markup"]["inline_keyboard"] for button in row] == [
        "📤 Опубликовать", "✏️ Редактировать", "➕ Добавить объект",
    ]
    assert control_refs[0][1] == {
        "user_id": 7, "chat_id": "555", "message_id": 301,
    }
    assert delivered["control_message_id"] == 301



def test_rejected_photo_album_fallback_keeps_controls_on_text_card(monkeypatch):
    import base64

    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    control_refs = []
    requests_seen = []

    monkeypatch.setattr(
        api, "create_or_update_listing_draft",
        lambda **kwargs: "12345678-1234-5678-1234-567812345678",
    )
    monkeypatch.setattr(
        api, "set_listing_draft_control_message",
        lambda *args, **kwargs: control_refs.append((args, kwargs)) or True,
    )

    class FakeResponse:
        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    def fake_post_state(endpoint, **kwargs):
        requests_seen.append((endpoint, kwargs))
        if len(requests_seen) == 1:
            return False, FakeResponse({"ok": False})
        return True, FakeResponse({
            "ok": True, "result": {"message_id": 401},
        })

    monkeypatch.setattr(api, "_telegram_post_state", fake_post_state)
    job = {
        "id": "job-photo-rejected",
        "user_id": 7,
        "source_url": "https://www.avito.ru/item/999",
        "destination_platform": "telegram",
        "destination_peer_id": "555",
    }
    result = {
        "title": "Дом",
        "photos": [base64.b64encode(b"photo-a").decode("ascii"), base64.b64encode(b"photo-b").decode("ascii")],
    }

    delivered = api._deliver(job, result)

    assert len(requests_seen) == 2
    assert requests_seen[0][0].endswith("/sendMediaGroup")
    fallback_endpoint, fallback_kwargs = requests_seen[1]
    assert fallback_endpoint.endswith("/sendMessage")
    keyboard = fallback_kwargs["json"]["reply_markup"]["inline_keyboard"]
    assert [button["text"] for row in keyboard for button in row] == [
        "📤 Опубликовать", "✏️ Редактировать", "➕ Добавить объект",
    ]
    assert control_refs[0][1] == {
        "user_id": 7, "chat_id": "555", "message_id": 401,
    }
    assert delivered["media_message_ids"] == []
    assert delivered["control_message_id"] == 401


def _catalog_delivery_fixture():
    return {
        "id": "44444444-4444-4444-8444-444444444444",
        "source_listing_id": "22222222-2222-4222-8222-222222222222",
        "property_id": "11111111-1111-4111-8111-111111111111",
        "user_id": 7,
        "telegram_chat_id": "123",
        "draft_id": "33333333-3333-4333-8333-333333333333",
        "payload": {
            "listing": {
                "title": "Дом",
                "source_url": "https://www.avito.ru/item/123",
            },
            "telegram_photo_file_ids": [],
        },
        "attempts": 1,
    }


def test_catalog_vk_process_next_returns_idle_when_outbox_is_empty(client, monkeypatch):
    monkeypatch.setattr(api, "recover_expired_catalog_vk_deliveries", lambda: [])
    monkeypatch.setattr(api, "schedule_catalog_vk_delivery", lambda worker: (api._process_catalog_vk_delivery_one_step(worker), True)[1])
    monkeypatch.setattr(api, "claim_next_catalog_vk_delivery", lambda **kwargs: None)

    response = client.post("/catalog-vk/process-next")

    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "scheduled": True, "busy": False}


def test_catalog_vk_process_next_restores_photos_and_finishes_delivery(client, monkeypatch):
    import telegram_listing_callbacks
    import vk_database

    delivery = _catalog_delivery_fixture()
    finished = []
    sent = []
    updated = []
    monkeypatch.setenv("TG_BOT_TOKEN", "test-telegram-token")
    monkeypatch.setattr(vk_database, "_token", lambda: "test-vk-token")
    monkeypatch.setattr(api, "recover_expired_catalog_vk_deliveries", lambda: [])
    monkeypatch.setattr(api, "schedule_catalog_vk_delivery", lambda worker: (api._process_catalog_vk_delivery_one_step(worker), True)[1])
    monkeypatch.setattr(api, "claim_next_catalog_vk_delivery", lambda **kwargs: delivery)
    monkeypatch.setattr(api, "vk_actions_enabled", lambda: True)
    monkeypatch.setattr(api, "_require_production_vk_delivery", lambda: None)
    monkeypatch.setattr(api, "mark_catalog_vk_delivery_sending", lambda *a, **k: True)
    monkeypatch.setattr(
        telegram_listing_callbacks, "_load_draft_photos",
        lambda payload, token: ([], None),
    )
    monkeypatch.setattr(
        vk_database, "send_catalog_listing_to_vk",
        lambda listing: sent.append(listing) or {
            "status": "sent", "vk_message_ids": ["123"], "photo_stats": {"failed": 0},
        },
    )
    monkeypatch.setattr(
        api, "finish_catalog_vk_delivery",
        lambda *a, **k: finished.append((a, k)) or True,
    )
    monkeypatch.setattr(
        api, "update_listing_draft",
        lambda *a, **k: updated.append((a, k)) or True,
    )
    monkeypatch.setattr(vk_database, "_telegram_send", lambda *a, **k: "sent")

    response = client.post("/catalog-vk/process-next")

    assert response.status_code == 200
    assert response.get_json()["scheduled"] is True
    assert len(sent) == 1
    assert sent[0]["property_source_listing_id"] == delivery["source_listing_id"]
    assert sent[0]["catalog_user_id"] == 7
    assert sent[0]["_catalog_vk_delivery_id"] == delivery["id"]
    assert sent[0]["_catalog_vk_worker_id"]
    assert sent[0]["_catalog_vk_outbox_managed"] is True
    assert finished[0][1]["status"] == "sent"
    assert finished[0][1]["result"]["vk_message_ids"] == ["123"]
    assert updated[0][1]["changes"]["vk_status"] == "sent"


def test_catalog_vk_photo_restore_failure_is_recorded_and_next_step_continues(client, monkeypatch):
    import telegram_listing_callbacks
    import vk_database

    delivery = _catalog_delivery_fixture()
    delivery["payload"]["telegram_photo_file_ids"] = ["telegram-file"]
    delivery["result"] = {
        "photo_count": 1, "next_photo_index": 0, "vk_attachments": [],
        "photo_stats": {"expected": 1, "uploaded": 0, "failed": 0},
    }
    progress = []
    monkeypatch.setenv("TG_BOT_TOKEN", "test-telegram-token")
    monkeypatch.setattr(vk_database, "_token", lambda: "test-vk-token")
    monkeypatch.setattr(api, "recover_expired_catalog_vk_deliveries", lambda: [])
    monkeypatch.setattr(api, "schedule_catalog_vk_delivery", lambda worker: (api._process_catalog_vk_delivery_one_step(worker), True)[1])
    monkeypatch.setattr(api, "claim_next_catalog_vk_delivery", lambda **kwargs: delivery)
    monkeypatch.setattr(api, "vk_actions_enabled", lambda: True)
    monkeypatch.setattr(api, "_require_production_vk_delivery", lambda: None)
    monkeypatch.setattr(
        telegram_listing_callbacks, "_load_draft_photos",
        lambda payload, token: (None, "photo restore failed"),
    )
    monkeypatch.setattr(
        api, "update_catalog_vk_delivery_progress",
        lambda *a, **k: progress.append((a, k)) or True,
    )
    monkeypatch.setattr(
        api, "mark_catalog_vk_delivery_sending",
        lambda *a, **k: pytest.fail("final VK send must wait until all photo steps finish"),
    )
    monkeypatch.setattr(
        vk_database, "send_catalog_listing_to_vk",
        lambda *a, **k: pytest.fail("final VK sender must not run during a photo step"),
    )

    response = client.post("/catalog-vk/process-next")

    assert response.status_code == 200
    assert response.get_json()["scheduled"] is True
    saved = progress[0][1]["result"]
    assert saved["next_photo_index"] == 1
    assert saved["photo_stats"] == {"expected": 1, "uploaded": 0, "failed": 1}


def test_catalog_vk_photo_upload_step_persists_attachment_without_sending_post(client, monkeypatch):
    import telegram_listing_callbacks
    import vk_database

    delivery = _catalog_delivery_fixture()
    delivery["payload"]["telegram_photo_file_ids"] = ["telegram-file"]
    delivery["result"] = {
        "photo_count": 1, "next_photo_index": 0, "vk_attachments": [],
        "photo_stats": {"expected": 1, "uploaded": 0, "failed": 0},
    }
    progress = []
    monkeypatch.setenv("TG_BOT_TOKEN", "test-telegram-token")
    monkeypatch.setattr(vk_database, "_token", lambda: "test-vk-token")
    monkeypatch.setattr(api, "recover_expired_catalog_vk_deliveries", lambda: [])
    monkeypatch.setattr(api, "schedule_catalog_vk_delivery", lambda worker: (api._process_catalog_vk_delivery_one_step(worker), True)[1])
    monkeypatch.setattr(api, "claim_next_catalog_vk_delivery", lambda **kwargs: delivery)
    monkeypatch.setattr(api, "vk_actions_enabled", lambda: True)
    monkeypatch.setattr(api, "_require_production_vk_delivery", lambda: None)
    monkeypatch.setattr(
        telegram_listing_callbacks, "_load_draft_photos",
        lambda payload, token: (["base64-photo"], None),
    )
    monkeypatch.setattr(
        vk_database, "_upload_message_photo",
        lambda token, photo, index: f"photo-attachment-{index}",
    )
    monkeypatch.setattr(
        api, "update_catalog_vk_delivery_progress",
        lambda *a, **k: progress.append((a, k)) or True,
    )
    monkeypatch.setattr(
        vk_database, "send_catalog_listing_to_vk",
        lambda *a, **k: pytest.fail("VK post must wait until the next outbox step"),
    )

    response = client.post("/catalog-vk/process-next")

    assert response.status_code == 200
    assert response.get_json()["scheduled"] is True
    saved = progress[0][1]["result"]
    assert saved["vk_attachments"] == ["photo-attachment-1"]
    assert saved["photo_stats"] == {"expected": 1, "uploaded": 1, "failed": 0}




def test_catalog_vk_lease_heartbeat_stops_when_ownership_is_lost(monkeypatch):
    calls = []

    class StopAfterTwoWaits:
        def __init__(self):
            self.waits = 0

        def wait(self, _seconds):
            self.waits += 1
            return self.waits >= 3

    heartbeat = api._CatalogVKLeaseHeartbeat(
        "44444444-4444-4444-8444-444444444444", "worker-test",
    )
    heartbeat._stop = StopAfterTwoWaits()
    monkeypatch.setattr(
        api, "renew_catalog_vk_delivery_lease",
        lambda *args, **kwargs: calls.append(kwargs) or False,
    )

    heartbeat._run()

    assert len(calls) == 1
    assert heartbeat.lease_lost is True


def test_catalog_vk_lease_heartbeat_retries_transient_database_error(monkeypatch):
    calls = []

    class StopAfterThreeWaits:
        def __init__(self):
            self.waits = 0

        def wait(self, _seconds):
            self.waits += 1
            return self.waits >= 3

    heartbeat = api._CatalogVKLeaseHeartbeat(
        "44444444-4444-4444-8444-444444444444", "worker-test",
    )
    heartbeat._stop = StopAfterThreeWaits()

    def renew(*args, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise TimeoutError("temporary database timeout")
        return True

    monkeypatch.setattr(api, "renew_catalog_vk_delivery_lease", renew)
    heartbeat._run()

    assert len(calls) == 2
    assert heartbeat.lease_lost is False

def test_catalog_vk_unexpected_sender_failure_is_marked_unknown(client, monkeypatch):
    import telegram_listing_callbacks
    import vk_database

    delivery = _catalog_delivery_fixture()
    finished = []
    statuses = []
    monkeypatch.setenv("TG_BOT_TOKEN", "test-telegram-token")
    monkeypatch.setattr(vk_database, "_token", lambda: "test-vk-token")
    monkeypatch.setattr(api, "recover_expired_catalog_vk_deliveries", lambda: [])
    monkeypatch.setattr(api, "schedule_catalog_vk_delivery", lambda worker: (api._process_catalog_vk_delivery_one_step(worker), True)[1])
    monkeypatch.setattr(api, "claim_next_catalog_vk_delivery", lambda **kwargs: delivery)
    monkeypatch.setattr(api, "vk_actions_enabled", lambda: True)
    monkeypatch.setattr(api, "_require_production_vk_delivery", lambda: None)
    monkeypatch.setattr(api, "mark_catalog_vk_delivery_sending", lambda *a, **k: True)
    monkeypatch.setattr(
        telegram_listing_callbacks, "_load_draft_photos",
        lambda payload, token: ([], None),
    )
    monkeypatch.setattr(
        vk_database, "send_catalog_listing_to_vk",
        lambda *a, **k: (_ for _ in ()).throw(TimeoutError("ambiguous send")),
    )
    monkeypatch.setattr(
        api, "set_catalog_vk_delivery_source_status",
        lambda *a, **k: statuses.append((a, k)) or True,
    )
    monkeypatch.setattr(
        api, "finish_catalog_vk_delivery",
        lambda *a, **k: finished.append((a, k)) or True,
    )
    monkeypatch.setattr(api, "update_listing_draft", lambda *a, **k: True)
    monkeypatch.setattr(vk_database, "_telegram_send", lambda *a, **k: "sent")

    response = client.post("/catalog-vk/process-next")

    assert response.status_code == 200
    assert response.get_json()["scheduled"] is True
    assert statuses[0][1]["status"] == "unknown"
    assert finished[0][1]["status"] == "unknown"



def test_catalog_vk_outbox_respects_production_only_delivery_guard(client, monkeypatch):
    import vk_database

    delivery = _catalog_delivery_fixture()
    finished = []
    statuses = []
    monkeypatch.setenv("TG_BOT_TOKEN", "test-telegram-token")
    monkeypatch.setattr(vk_database, "_token", lambda: pytest.fail("VK token must not be used"))
    monkeypatch.setattr(api, "recover_expired_catalog_vk_deliveries", lambda: [])
    monkeypatch.setattr(api, "schedule_catalog_vk_delivery", lambda worker: (api._process_catalog_vk_delivery_one_step(worker), True)[1])
    monkeypatch.setattr(api, "claim_next_catalog_vk_delivery", lambda **kwargs: delivery)
    monkeypatch.setattr(api, "vk_actions_enabled", lambda: True)
    monkeypatch.setattr(
        api, "_require_production_vk_delivery",
        lambda: (_ for _ in ()).throw(api._DeliveryBlocked("VK delivery is disabled outside production")),
    )
    monkeypatch.setattr(
        api, "set_catalog_vk_delivery_source_status",
        lambda *a, **k: statuses.append((a, k)) or True,
    )
    monkeypatch.setattr(
        api, "finish_catalog_vk_delivery",
        lambda *a, **k: finished.append((a, k)) or True,
    )
    monkeypatch.setattr(api, "update_listing_draft", lambda *a, **k: True)
    monkeypatch.setattr(vk_database, "_telegram_send", lambda *a, **k: "sent")

    response = client.post("/catalog-vk/process-next")

    assert response.status_code == 200
    assert response.get_json()["scheduled"] is True
    assert statuses[0][1]["status"] == "blocked"
    assert finished[0][1]["status"] == "blocked"



def test_catalog_vk_expired_sending_lease_updates_draft_and_queues_owner_notice(client, monkeypatch):
    recovered = [{
        "id": "44444444-4444-4444-8444-444444444444",
        "draft_id": "33333333-3333-4333-8333-333333333333",
        "user_id": 7,
        "telegram_chat_id": "123",
        "status": "unknown",
    }]
    updates = []
    sends = []
    finishes = []
    monkeypatch.setenv("TG_BOT_TOKEN", "test-telegram-token")
    monkeypatch.setattr(api, "recover_expired_catalog_vk_deliveries", lambda: recovered)
    monkeypatch.setattr(api, "schedule_catalog_vk_delivery", lambda worker: (api._process_catalog_vk_delivery_one_step(worker), True)[1])
    monkeypatch.setattr(api, "claim_next_catalog_vk_delivery", lambda **kwargs: None)
    monkeypatch.setattr(
        api, "claim_next_catalog_vk_notification",
        lambda **kwargs: {
            "id": "55555555-5555-4555-8555-555555555555",
            "delivery_id": recovered[0]["id"], "telegram_chat_id": "123",
            "message_text": "VK: результат отправки неизвестен после сбоя обработчика.",
            "attempts": 1,
        },
    )
    monkeypatch.setattr(
        api, "finish_catalog_vk_notification",
        lambda *a, **k: finishes.append(k) or True,
    )
    monkeypatch.setattr(
        api, "update_listing_draft",
        lambda *a, **k: updates.append((a, k)) or True,
    )
    import vk_database
    monkeypatch.setattr(
        vk_database, "_telegram_send",
        lambda *a, **k: sends.append((a, k)) or _TelegramNoticeResponse(),
    )

    response = client.post("/catalog-vk/process-next")

    assert response.status_code == 200
    assert response.get_json()["scheduled"] is True
    assert updates[0][1]["changes"]["vk_status"] == "unknown"
    assert "результат отправки неизвестен" in sends[0][0][2]
    assert finishes[0]["status"] == "sent"


def test_catalog_vk_exhausted_photo_preparation_queues_error_notice(client, monkeypatch):
    recovered = [{
        "id": "44444444-4444-4444-8444-444444444444",
        "draft_id": "33333333-3333-4333-8333-333333333333",
        "user_id": 7,
        "telegram_chat_id": "123",
        "status": "error",
    }]
    updates = []
    sends = []
    finishes = []
    monkeypatch.setenv("TG_BOT_TOKEN", "test-telegram-token")
    monkeypatch.setattr(api, "recover_expired_catalog_vk_deliveries", lambda: recovered)
    monkeypatch.setattr(api, "schedule_catalog_vk_delivery", lambda worker: (api._process_catalog_vk_delivery_one_step(worker), True)[1])
    monkeypatch.setattr(api, "claim_next_catalog_vk_delivery", lambda **kwargs: None)
    monkeypatch.setattr(
        api, "claim_next_catalog_vk_notification",
        lambda **kwargs: {
            "id": "55555555-5555-4555-8555-555555555555",
            "delivery_id": recovered[0]["id"], "telegram_chat_id": "123",
            "message_text": "VK: обработка объявления исчерпала лимит попыток до отправки.",
            "attempts": 1,
        },
    )
    monkeypatch.setattr(
        api, "finish_catalog_vk_notification",
        lambda *a, **k: finishes.append(k) or True,
    )
    monkeypatch.setattr(
        api, "update_listing_draft",
        lambda *a, **k: updates.append((a, k)) or True,
    )
    import vk_database
    monkeypatch.setattr(
        vk_database, "_telegram_send",
        lambda *a, **k: sends.append((a, k)) or _TelegramNoticeResponse(),
    )

    response = client.post("/catalog-vk/process-next")

    assert response.status_code == 200
    assert response.get_json()["scheduled"] is True
    assert updates[0][1]["changes"]["vk_status"] == "error"
    assert "исчерпала лимит попыток до отправки" in sends[0][0][2]
    assert finishes[0]["status"] == "sent"


def test_catalog_vk_scheduler_is_single_flight_and_does_not_run_inline(monkeypatch):
    created = []
    calls = []

    class DeferredThread:
        def __init__(self, *, target, args, name, daemon):
            self.target = target
            self.args = args
            self.name = name
            self.daemon = daemon
            created.append(self)

        def start(self):
            return None

    monkeypatch.setattr(api.threading, "Thread", DeferredThread)
    monkeypatch.setattr(
        api, "_process_catalog_vk_delivery_one_step",
        lambda worker: calls.append(worker) or False,
    )

    assert api.schedule_catalog_vk_delivery("worker-test") is True
    assert api.schedule_catalog_vk_delivery("worker-test") is False
    assert calls == []
    assert len(created) == 1
    assert created[0].daemon is True

    created[0].target(*created[0].args)

    # The second schedule request arrived while busy; the active drainer
    # consumes that pending wake-up before releasing its single-flight lock.
    assert calls == ["worker-test", "worker-test"]
    assert api._catalog_vk_pending is False
    assert api._catalog_vk_executor_lock.locked() is False



def test_telegram_draft_media_is_queued_only_after_references_are_available(monkeypatch):
    calls = []
    monkeypatch.setattr(
        api, "enqueue_media_assets",
        lambda assets, **kwargs: calls.append((assets, kwargs)) or [
            {"asset_id": "asset-1", "queued": True},
        ],
    )
    api._enqueue_telegram_draft_media("draft-1", ["file-a", "file-b"])
    assert calls == [(
        [
            {"file_id": "file-a", "sort_order": 0},
            {"file_id": "file-b", "sort_order": 1},
        ],
        {"draft_id": "draft-1"},
    )]


def test_telegram_media_enqueue_failure_does_not_break_visible_delivery(monkeypatch):
    warnings = []
    monkeypatch.setattr(
        api, "enqueue_media_assets",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("database unavailable")),
    )
    monkeypatch.setattr(api.logger, "warning", lambda *args, **kwargs: warnings.append((args, kwargs)))
    api._enqueue_telegram_draft_media("draft-1", ["file-a"])
    assert warnings
    assert "MEDIA_SYNC_ENQUEUE_FAILED" in warnings[0][0][0]



def _enable_local_media_api(monkeypatch):
    monkeypatch.setattr(api, "media_local_upload_enabled", lambda: True)


def _local_media_payload(**overrides):
    payload = {
        "source_platform": "avito",
        "worker_job_id": "job-opaque-123",
        "photo_index": 0,
        "media_version": 1,
        "mime_type": "image/jpeg",
        "size_bytes": 1234,
        "checksum_sha256": "a" * 64,
        "sort_order": 0,
    }
    payload.update(overrides)
    return payload



def test_local_media_job_status_recovers_registered_asset_metadata(client, monkeypatch):
    _enable_local_media_api(monkeypatch)
    monkeypatch.setattr(api, "get_job", lambda job_id: {"id": job_id, "status": "done"})
    monkeypatch.setattr(api, "get_local_media_assets_for_worker_job", lambda job_id: [{
        "id": "11111111-1111-4111-8111-111111111111",
        "source_platform": "avito",
        "photo_index": 0,
        "draft_id": "draft-123",
        "media_version": 1,
        "mime_type": "image/png",
        "size_bytes": 1234,
        "checksum_sha256": "a" * 64,
        "sort_order": 0,
        "status": "upload_pending",
    }])
    response = client.get("/team-worker/media/job/worker-job-1")
    assert response.status_code == 200
    body = response.get_json()
    assert body["draft_id"] == "draft-123"
    assert body["photos"][0]["asset_id"] == "11111111-1111-4111-8111-111111111111"
    assert body["photos"][0]["asset_status"] == "upload_pending"
    assert "storage_key" not in body["photos"][0]


def test_local_media_job_status_hides_assets_until_delivery_is_done(client, monkeypatch):
    _enable_local_media_api(monkeypatch)
    monkeypatch.setattr(api, "get_job", lambda job_id: {"id": job_id, "status": "sending"})
    monkeypatch.setattr(
        api, "get_local_media_assets_for_worker_job",
        lambda job_id: (_ for _ in ()).throw(AssertionError("assets must not be exposed early")),
    )
    response = client.get("/team-worker/media/job/worker-job-2")
    assert response.status_code == 200
    assert response.get_json() == {
        "status": "ok",
        "delivery_status": "sending",
        "draft_id": None,
        "photos": [],
    }



def test_telegram_delivery_registers_local_media_before_album_send(monkeypatch):
    import base64

    events = []
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    monkeypatch.setattr(api, "media_local_upload_enabled", lambda: True)
    monkeypatch.setattr(
        api, "create_or_update_listing_draft",
        lambda **kwargs: events.append("draft") or "draft-local-1",
    )
    monkeypatch.setattr(
        api, "enqueue_local_media_assets",
        lambda **kwargs: events.append(("register", kwargs)) or [
            {"asset_id": "11111111-1111-4111-8111-111111111111",
             "status": "upload_pending", "queued": True},
        ],
    )
    monkeypatch.setattr(api, "set_listing_draft_media_metadata", lambda *a, **k: True)
    monkeypatch.setattr(api, "set_listing_draft_control_message", lambda *a, **k: True)
    monkeypatch.setattr(api, "_warm_telegram_listing_ui_session", lambda *a, **k: None)

    class TelegramResponse:
        def __init__(self, body):
            self._body = body
        def json(self):
            return self._body

    album = TelegramResponse({"ok": True, "result": [{
        "message_id": 100,
        "photo": [{"file_id": "telegram-file-1"}],
    }]})
    control = TelegramResponse({"ok": True, "result": {"message_id": 101}})

    def telegram_post(url, **kwargs):
        events.append("send_album" if "sendMediaGroup" in url or "sendPhoto" in url else "send_control")
        return True, album if "sendMediaGroup" in url or "sendPhoto" in url else control

    monkeypatch.setattr(api, "_telegram_post_state", telegram_post)
    monkeypatch.setattr(api, "_log_telegram_delivery_stage", lambda *a, **k: None)

    result = {
        "source": "avito",
        "title": "Original listing",
        "photos": [base64.b64encode(b"photo-bytes").decode("ascii")],
        "_local_media_manifest": {
            "worker_job_id": "worker-job-1",
            "source_platform": "avito",
            "media_version": 1,
            "photos": [{
                "photo_index": 0,
                "sort_order": 0,
                "mime_type": "image/jpeg",
                "size_bytes": 1234,
                "checksum_sha256": "a" * 64,
            }],
        },
    }
    job = {
        "id": "worker-job-1",
        "user_id": 7,
        "destination_platform": "telegram",
        "destination_peer_id": "123",
        "source_url": "https://www.avito.ru/item/1",
    }

    delivered = api._deliver(job, result)

    assert events[0] == "draft"
    assert events[1][0] == "register"
    assert events[2] == "send_album"
    assert delivered["draft_id"] == "draft-local-1"
    assert delivered["local_media_registered"] is True

def test_local_media_register_is_disabled_by_default(client, monkeypatch):
    monkeypatch.setattr(api, "media_local_upload_enabled", lambda: False)
    response = client.post("/team-worker/media/register", json=_local_media_payload())
    assert response.status_code == 404


def test_local_media_register_uses_authenticated_idempotent_repository(client, monkeypatch):
    _enable_local_media_api(monkeypatch)
    calls = []
    monkeypatch.setattr(
        api, "enqueue_media_asset",
        lambda **kwargs: calls.append(kwargs) or {
            "asset_id": "11111111-1111-4111-8111-111111111111",
            "status": "upload_pending", "queued": True,
        },
    )
    response = client.post("/team-worker/media/register", json=_local_media_payload())
    assert response.status_code == 200
    assert response.get_json()["asset_id"] == "11111111-1111-4111-8111-111111111111"
    assert calls[0]["operation"] == "upload_object"
    assert calls[0]["source_platform"] == "avito"
    import hashlib
    expected_key = hashlib.sha256(
        b"kira-local-media-v1\\0avito\\0job-opaque-123\\00\\01"
    ).hexdigest()
    assert calls[0]["source_ref_key"] == expected_key
    assert calls[0]["source_reference"] == {
        "kind": "local_worker_upload",
        "worker_job_id": "job-opaque-123",
        "photo_index": 0,
    }


def test_local_media_register_rejects_unsupported_mime_and_invalid_hash(client, monkeypatch):
    _enable_local_media_api(monkeypatch)
    response = client.post(
        "/team-worker/media/register",
        json=_local_media_payload(mime_type="application/octet-stream"),
    )
    assert response.status_code == 400
    response = client.post(
        "/team-worker/media/register",
        json=_local_media_payload(checksum_sha256="not-a-hash"),
    )
    assert response.status_code == 400


def test_local_media_presign_returns_only_server_scoped_signed_put(client, monkeypatch):
    _enable_local_media_api(monkeypatch)
    asset_id = "11111111-1111-4111-8111-111111111111"
    asset = {
        "id": asset_id, "source_platform": "avito", "media_version": 2,
        "mime_type": "image/jpeg", "size_bytes": 1234,
        "checksum_sha256": "a" * 64, "status": "upload_pending",
    }
    monkeypatch.setattr(api, "get_media_asset", lambda value: asset)
    monkeypatch.setattr(api, "_media_storage_config", lambda: (object(), "private-test-bucket"))
    import media_storage
    signed = []
    monkeypatch.setattr(
        media_storage, "presign_put",
        lambda client, **kwargs: signed.append(kwargs) or "https://s3.cloud.ru/private-signed-url",
    )
    response = client.post(f"/team-worker/media/{asset_id}/presign")
    assert response.status_code == 200
    body = response.get_json()
    assert body["put_url"].startswith("https://s3.cloud.ru/")
    assert body["expires_in"] == 300
    assert body["required_headers"]["Content-Type"] == "image/jpeg"
    assert body["required_headers"]["x-amz-meta-sha256"] == "a" * 64
    assert signed[0]["key"] == f"media/{asset_id}/v2/original.jpg"
    assert signed[0]["expires_in"] == 300


def test_local_media_complete_requires_head_verification_before_database_commit(client, monkeypatch):
    _enable_local_media_api(monkeypatch)
    asset_id = "11111111-1111-4111-8111-111111111111"
    asset = {
        "id": asset_id, "source_platform": "cian", "media_version": 1,
        "mime_type": "image/png", "size_bytes": 1234,
        "checksum_sha256": "b" * 64, "status": "uploading",
    }
    monkeypatch.setattr(api, "get_media_asset", lambda value: asset)
    monkeypatch.setattr(api, "_media_storage_config", lambda: (object(), "private-test-bucket"))
    import media_storage
    checks = []
    monkeypatch.setattr(
        media_storage, "verify_head_object",
        lambda client, **kwargs: checks.append(kwargs) or True,
    )
    commits = []
    monkeypatch.setattr(
        api, "complete_direct_media_upload",
        lambda *args, **kwargs: commits.append((args, kwargs)) or True,
    )
    response = client.post(f"/team-worker/media/{asset_id}/complete")
    assert response.status_code == 200
    assert checks[0]["key"] == f"media/{asset_id}/v1/original.png"
    assert commits[0][0] == (asset_id,)
    assert commits[0][1]["storage_provider"] == "cloudru"


def test_local_media_presign_reuses_matching_object_on_retry(client, monkeypatch):
    _enable_local_media_api(monkeypatch)
    import media_storage
    monkeypatch.setattr(api, "get_media_asset", lambda asset_id: {
        "id": asset_id,
        "source_platform": "avito",
        "media_version": 1,
        "mime_type": "image/png",
        "size_bytes": 1234,
        "checksum_sha256": "a" * 64,
        "status": "uploading",
    })
    monkeypatch.setattr(api, "_media_storage_config", lambda: (object(), "private-test-bucket"))
    monkeypatch.setattr(media_storage, "head_object_matches_or_missing", lambda *a, **k: True)
    monkeypatch.setattr(api, "complete_direct_media_upload", lambda *a, **k: True)
    monkeypatch.setattr(
        media_storage, "presign_put",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("PUT URL must not be issued")),
    )
    response = client.post(
        "/team-worker/media/11111111-1111-4111-8111-111111111111/presign",
        json={"reuse_existing": True},
    )
    assert response.status_code == 200
    assert response.get_json()["already_uploaded"] is True
    assert response.get_json()["asset_status"] == "ready"



def test_local_media_fail_marks_registered_asset_permanent(client, monkeypatch):
    _enable_local_media_api(monkeypatch)
    calls = []
    monkeypatch.setattr(
        api, "fail_direct_media_upload",
        lambda asset_id, **kwargs: calls.append((asset_id, kwargs)) or True,
    )
    response = client.post(
        "/team-worker/media/11111111-1111-4111-8111-111111111111/fail",
        json={"error_category": "put_http_400"},
    )
    assert response.status_code == 200
    assert response.get_json()["asset_status"] == "failed_permanent"
    assert calls == [(
        "11111111-1111-4111-8111-111111111111",
        {"error_category": "put_http_400"},
    )]


def test_local_media_fail_rejects_unsanitized_error_category(client, monkeypatch):
    _enable_local_media_api(monkeypatch)
    response = client.post(
        "/team-worker/media/11111111-1111-4111-8111-111111111111/fail",
        json={"error_category": "secret token and url"},
    )
    assert response.status_code == 400



def test_local_media_status_does_not_expose_storage_key_or_source_reference(client, monkeypatch):
    _enable_local_media_api(monkeypatch)
    asset_id = "11111111-1111-4111-8111-111111111111"
    monkeypatch.setattr(api, "get_media_asset", lambda value: {
        "id": asset_id, "source_platform": "avito", "media_version": 1,
        "mime_type": "image/jpeg", "size_bytes": 1234,
        "checksum_sha256": "a" * 64, "sort_order": 3,
        "status": "ready", "created_at": None, "updated_at": None,
        "ready_at": None, "storage_key": "private/key",
        "source_reference": {"secret": "not-returned"},
    })
    response = client.get(f"/team-worker/media/{asset_id}")
    assert response.status_code == 200
    payload = response.get_json()["asset"]
    assert payload["sort_order"] == 3
    assert "storage_key" not in payload
    assert "source_reference" not in payload


def test_local_media_restore_url_requires_ready_asset_and_verifies_head(client, monkeypatch):
    _enable_local_media_api(monkeypatch)
    asset_id = "11111111-1111-4111-8111-111111111111"
    asset = {
        "id": asset_id, "source_platform": "avito", "media_version": 1,
        "mime_type": "image/webp", "size_bytes": 1234,
        "checksum_sha256": "c" * 64, "status": "ready",
        "storage_provider": "cloudru",
        "storage_key": f"media/{asset_id}/v1/original.webp",
    }
    monkeypatch.setattr(api, "get_media_asset", lambda value: asset)
    monkeypatch.setattr(api, "_media_storage_config", lambda: (object(), "private-test-bucket"))
    import media_storage
    monkeypatch.setattr(media_storage, "verify_head_object", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        media_storage, "presign_get",
        lambda *args, **kwargs: "https://s3.cloud.ru/private-get-url",
    )
    response = client.post(f"/team-worker/media/{asset_id}/restore-url")
    assert response.status_code == 200
    assert response.get_json()["get_url"].startswith("https://s3.cloud.ru/")
    assert response.get_json()["expires_in"] == 300



def test_catalog_vk_finish_lease_conflict_does_not_overwrite_recovered_draft(client, monkeypatch):
    import telegram_listing_callbacks
    import vk_database

    delivery = _catalog_delivery_fixture()
    draft_updates = []
    notices = []
    monkeypatch.setenv("TG_BOT_TOKEN", "test-telegram-token")
    monkeypatch.setattr(vk_database, "_token", lambda: "test-vk-token")
    monkeypatch.setattr(api, "recover_expired_catalog_vk_deliveries", lambda: [])
    monkeypatch.setattr(api, "schedule_catalog_vk_delivery", lambda worker: (api._process_catalog_vk_delivery_one_step(worker), True)[1])
    monkeypatch.setattr(api, "claim_next_catalog_vk_delivery", lambda **kwargs: delivery)
    monkeypatch.setattr(api, "vk_actions_enabled", lambda: True)
    monkeypatch.setattr(api, "_require_production_vk_delivery", lambda: None)
    monkeypatch.setattr(api, "mark_catalog_vk_delivery_sending", lambda *a, **k: True)
    monkeypatch.setattr(
        telegram_listing_callbacks, "_load_draft_photos",
        lambda payload, token: ([], None),
    )
    monkeypatch.setattr(
        vk_database, "send_catalog_listing_to_vk",
        lambda listing: {
            "status": "sent", "vk_message_ids": ["123"], "photo_stats": {"failed": 0},
        },
    )
    # Simulate lease expiry/recovery winning the race after VK accepted the post.
    monkeypatch.setattr(api, "finish_catalog_vk_delivery", lambda *a, **k: False)
    monkeypatch.setattr(
        api, "update_listing_draft",
        lambda *a, **k: draft_updates.append((a, k)) or True,
    )
    monkeypatch.setattr(
        vk_database, "_telegram_send",
        lambda *a, **k: notices.append((a, k)) or "sent",
    )

    response = client.post("/catalog-vk/process-next")

    assert response.status_code == 200
    assert response.get_json()["scheduled"] is True
    assert draft_updates == []
    assert notices == []


@pytest.mark.parametrize(
    ("response", "expected_status"),
    [
        (_TelegramNoticeResponse(), "sent"),
        (_TelegramNoticeResponse(body={"ok": False}, status_code=429), "error"),
        (_TelegramNoticeResponse(body={"ok": False}, status_code=503), "unknown"),
        (_TelegramNoticeResponse(body={"ok": False}, status_code=302), "unknown"),
        (_TelegramNoticeResponse(body={"unexpected": True}), "unknown"),
        (_TelegramNoticeResponse(body={"ok": True}, status_code=302), "unknown"),
    ],
)
def test_catalog_vk_notification_worker_classifies_telegram_responses(
    monkeypatch, response, expected_status,
):
    import vk_database

    finished = []
    send_kwargs = []
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    monkeypatch.setattr(
        api, "claim_next_catalog_vk_notification",
        lambda **kwargs: {
            "id": "55555555-5555-4555-8555-555555555555",
            "delivery_id": "44444444-4444-4444-8444-444444444444",
            "telegram_chat_id": "123", "message_text": "VK result",
            "attempts": 1,
        },
    )
    monkeypatch.setattr(
        vk_database, "_telegram_send",
        lambda *a, **k: send_kwargs.append(k) or response,
    )
    monkeypatch.setattr(
        api, "finish_catalog_vk_notification",
        lambda *a, **k: finished.append(k) or True,
    )

    assert api._process_catalog_vk_notification_one_step("worker-test") is True
    assert send_kwargs[0]["allow_redirects"] is False
    assert finished[0]["status"] == expected_status


def test_catalog_vk_notification_worker_never_retries_ambiguous_exception(monkeypatch):
    import requests
    import vk_database

    finished = []
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    monkeypatch.setattr(
        api, "claim_next_catalog_vk_notification",
        lambda **kwargs: {
            "id": "55555555-5555-4555-8555-555555555555",
            "delivery_id": "44444444-4444-4444-8444-444444444444",
            "telegram_chat_id": "123", "message_text": "VK result",
            "attempts": 1,
        },
    )
    def ambiguous_send(*args, **kwargs):
        raise requests.exceptions.ReadTimeout("response lost")
    monkeypatch.setattr(vk_database, "_telegram_send", ambiguous_send)
    monkeypatch.setattr(
        api, "finish_catalog_vk_notification",
        lambda *a, **k: finished.append(k) or True,
    )

    assert api._process_catalog_vk_notification_one_step("worker-test") is True
    assert finished[0]["status"] == "unknown"

def test_catalog_vk_notification_honors_telegram_retry_after(monkeypatch):
    import vk_database

    finished = []
    class RateLimitedResponse:
        status_code = 429
        def json(self):
            return {
                "ok": False,
                "description": "Too Many Requests",
                "parameters": {"retry_after": 7200},
            }

    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    monkeypatch.setattr(
        api, "claim_next_catalog_vk_notification",
        lambda **kwargs: {
            "id": "55555555-5555-4555-8555-555555555555",
            "delivery_id": "44444444-4444-4444-8444-444444444444",
            "telegram_chat_id": "123", "message_text": "VK result",
            "attempts": 1,
        },
    )
    monkeypatch.setattr(
        vk_database, "_telegram_send",
        lambda *args, **kwargs: RateLimitedResponse(),
    )
    monkeypatch.setattr(
        api, "finish_catalog_vk_notification",
        lambda *args, **kwargs: finished.append(kwargs) or True,
    )

    assert api._process_catalog_vk_notification_one_step("worker-test") is True
    assert finished[0]["status"] == "error"
    assert finished[0]["retry_after_seconds"] == 7200




def test_catalog_vk_source_send_transition_conflict_is_finalized_unknown(client, monkeypatch):
    import telegram_listing_callbacks
    import vk_database

    delivery = _catalog_delivery_fixture()
    finished = []
    sent = []
    monkeypatch.setenv("TG_BOT_TOKEN", "test-telegram-token")
    monkeypatch.setattr(vk_database, "_token", lambda: "test-vk-token")
    monkeypatch.setattr(api, "recover_expired_catalog_vk_deliveries", lambda: [])
    monkeypatch.setattr(api, "_process_catalog_vk_notification_one_step", lambda worker: False)
    monkeypatch.setattr(api, "schedule_catalog_vk_delivery", lambda worker: (api._process_catalog_vk_delivery_one_step(worker), True)[1])
    monkeypatch.setattr(api, "claim_next_catalog_vk_delivery", lambda **kwargs: delivery)
    monkeypatch.setattr(api, "vk_actions_enabled", lambda: True)
    monkeypatch.setattr(api, "_require_production_vk_delivery", lambda: None)
    monkeypatch.setattr(api, "mark_catalog_vk_delivery_sending", lambda *a, **k: False)
    monkeypatch.setattr(
        telegram_listing_callbacks, "_load_draft_photos",
        lambda payload, token: ([], None),
    )
    monkeypatch.setattr(
        vk_database, "send_catalog_listing_to_vk",
        lambda listing: sent.append(listing) or pytest.fail("VK send must not start after failed sending transition"),
    )
    monkeypatch.setattr(
        api, "finish_catalog_vk_delivery",
        lambda *a, **k: finished.append((a, k)) or True,
    )
    monkeypatch.setattr(api, "update_listing_draft", lambda *a, **k: True)

    response = client.post("/catalog-vk/process-next")

    assert response.status_code == 200
    assert response.get_json()["scheduled"] is True
    assert sent == []
    assert finished[0][1]["status"] == "unknown"
    assert "Could not enter sending" in finished[0][1]["error"]
    assert finished[0][1]["result"]["vk_status"] == "unknown"


def test_catalog_vk_worker_attempts_notice_created_by_property_duplicate_block(client, monkeypatch):
    notification_steps = []
    monkeypatch.setattr(api, "recover_expired_catalog_vk_deliveries", lambda: [])
    monkeypatch.setattr(
        api, "_process_catalog_vk_notification_one_step",
        lambda worker: notification_steps.append(worker) or len(notification_steps) == 2,
    )
    monkeypatch.setattr(api, "claim_next_catalog_vk_delivery", lambda **kwargs: None)
    monkeypatch.setattr(
        api, "schedule_catalog_vk_delivery",
        lambda worker: (api._process_catalog_vk_delivery_one_step(worker), True)[1],
    )

    response = client.post("/catalog-vk/process-next")

    assert response.status_code == 200
    assert response.get_json()["scheduled"] is True
    assert len(notification_steps) == 2



def test_catalog_vk_drainer_continues_past_one_twelve_step_batch(monkeypatch):
    calls = []
    monkeypatch.setattr(api, "_catalog_vk_pending", False)
    monkeypatch.setattr(
        api, "_process_catalog_vk_delivery_one_step",
        lambda worker: calls.append(worker) or len(calls) <= 13,
    )
    assert api._catalog_vk_executor_lock.acquire(blocking=False)

    api._run_catalog_vk_delivery_worker("worker-drain")

    assert len(calls) == 15
    assert api._catalog_vk_executor_lock.locked() is False
