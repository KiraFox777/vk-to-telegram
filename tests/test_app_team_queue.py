import pytest

import app as app_module
from team_access import NotAuthorized

@pytest.fixture(autouse=True)
def _trust_telegram_webhook_in_queue_route_tests(monkeypatch):
    # These tests exercise queue routing, not the Telegram secret-header guard.
    monkeypatch.setattr(app_module, "telegram_webhook_secret_configured", lambda: True)
    monkeypatch.setattr(app_module, "verify_telegram_webhook_secret", lambda supplied: True)
    # Receipt acknowledgement is covered by dedicated tests; isolate queue
    # state-machine tests from the external Telegram send.
    monkeypatch.setattr(app_module, "_send_youla_acceptance_ack", lambda chat_id: True)




@pytest.mark.parametrize(
    ("source", "url", "is_cian", "is_avito"),
    [
        ("cian", "https://www.cian.ru/rent/flat/123/", True, False),
        ("avito", "https://www.avito.ru/item/123", False, True),
    ],
)
def test_listing_queue_ack_unknown_does_not_claim_enqueue_failed(
    monkeypatch, source, url, is_cian, is_avito,
):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    user = {"id": 8, "role": "user", "is_active": True}
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: user)
    monkeypatch.setattr(app_module, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app_module, "handle_vk_message", lambda *args: None)
    monkeypatch.setattr(app_module, "resolve_url", lambda value: url)
    monkeypatch.setattr(app_module, "_is_cian_host", lambda value: is_cian)
    monkeypatch.setattr(app_module, "_is_avito_host", lambda value: is_avito)
    monkeypatch.setattr(app_module, "get_previous_success", lambda value: None)
    monkeypatch.setattr(app_module, "format_previous_notice", lambda value: "")
    queued = []
    monkeypatch.setattr(
        app_module, "enqueue_for_user",
        lambda **kwargs: queued.append(kwargs) or (f"job-{source}-123", True),
    )
    monkeypatch.setattr(app_module, "_telegram_post_state", lambda *a, **k: (None, None))
    monkeypatch.setattr(
        app_module.requests, "post",
        lambda *a, **k: pytest.fail("unknown acknowledgement must not send a false enqueue-failure message"),
    )

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 7001 if source == "cian" else 7002,
        "message": {
            "message_id": 88,
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
            "text": url,
        },
    })

    assert response.status_code == 200
    assert len(queued) == 1
    assert queued[0]["source_url"] == url

def test_vk_private_message_is_authorized_and_queued(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    user = {"id": 4, "role": "user", "is_active": True}
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: user)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://www.avito.ru/item/42")
    monkeypatch.setattr(app_module, "_is_avito_host", lambda url: True)
    monkeypatch.setattr(app_module, "_is_cian_host", lambda url: False)
    queued = {}
    def enqueue(**kwargs):
        queued.update(kwargs)
        return "job-12345678"
    monkeypatch.setattr(app_module, "enqueue_for_user", enqueue)
    sent = []
    monkeypatch.setattr(app_module, "send_vk_message", lambda peer, text: sent.append((peer, text)))

    response = app_module.app.test_client().post("/", json={
        "type": "message_new",
        "secret": "secret",
        "event_id": "vk-event-1",
        "object": {"message": {
            "from_id": 7654321, "peer_id": 7654321, "id": 99,
            "text": "Посмотри https://www.avito.ru/item/42",
        }},
    })

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "ok"
    assert queued["user"] == user
    assert queued["platform"] == "vk"
    assert queued["peer_id"] == 7654321
    assert queued["event_key"] == "vk-event-1"
    assert sent and sent[0][0] == 7654321


def test_vk_private_message_is_not_queued_without_authorization(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    def deny(_update):
        raise NotAuthorized("not allowed")
    monkeypatch.setattr(app_module, "authorize_vk_update", deny)
    monkeypatch.setattr(
        app_module, "enqueue_for_user",
        lambda **kwargs: pytest.fail("unauthorized VK user must not enqueue"),
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_new",
        "secret": "secret",
        "object": {"message": {
            "from_id": 7654321, "peer_id": 7654321,
            "text": "https://www.avito.ru/item/42",
        }},
    })
    assert response.status_code == 200
    assert response.get_data(as_text=True) == "ok"


def test_vk_private_message_retries_when_authorization_is_unavailable(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)

    def unavailable(_update):
        raise RuntimeError("database temporarily unavailable")

    monkeypatch.setattr(app_module, "authorize_vk_update", unavailable)
    monkeypatch.setattr(
        app_module, "enqueue_for_user",
        lambda **kwargs: pytest.fail("must not enqueue before authorization succeeds"),
    )
    response = app_module.app.test_client().post("/", json={
        "type": "message_new",
        "secret": "secret",
        "event_id": "vk-auth-retry-1",
        "object": {"message": {
            "from_id": 7654321, "peer_id": 7654321,
            "text": "https://www.avito.ru/item/42",
        }},
    })

    assert response.status_code == 503
    assert response.get_data(as_text=True) == "retry"


def test_vk_private_message_retries_when_url_resolution_fails(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(
        app_module, "authorize_vk_update",
        lambda update: {"id": 4, "role": "user", "is_active": True},
    )

    def fail_resolution(_url):
        raise RuntimeError("temporary resolver outage")

    monkeypatch.setattr(app_module, "resolve_url", fail_resolution)
    monkeypatch.setattr(
        app_module, "enqueue_for_user",
        lambda **kwargs: pytest.fail("must not enqueue an unresolved URL"),
    )
    response = app_module.app.test_client().post("/", json={
        "type": "message_new",
        "secret": "secret",
        "event_id": "vk-resolve-retry-1",
        "object": {"message": {
            "from_id": 7654321, "peer_id": 7654321,
            "text": "https://www.avito.ru/item/42",
        }},
    })

    assert response.status_code == 503
    assert response.get_data(as_text=True) == "retry"


def test_telegram_listing_uses_persistent_queue_when_enabled(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    user = {"id": 8, "role": "user", "is_active": True}
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: user)
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(app_module, "finish_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app_module, "handle_vk_message", lambda *args: None)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://www.avito.ru/item/42")
    monkeypatch.setattr(app_module, "_is_avito_host", lambda url: True)
    queued = {}
    monkeypatch.setattr(
        app_module, "enqueue_for_user",
        lambda **kwargs: queued.update(kwargs) or ("job-telegram-1", True),
    )

    class Response:
        ok = True
        status_code = 200
        text = "ok"
        def json(self):
            return {"ok": True}
    monkeypatch.setattr(app_module.requests, "post", lambda *args, **kwargs: Response())

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 555,
        "message": {
            "message_id": 88,
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
            "text": "https://www.avito.ru/item/42",
        },
    })

    assert response.status_code == 200
    assert queued["user"] == user
    assert queued["platform"] == "telegram"
    assert queued["peer_id"] == 123456
    assert queued["event_key"] == "555"



@pytest.mark.parametrize(
    ("update", "message", "expected"),
    [
        ({"update_id": 0}, {"message_id": 91, "chat": {"id": 7001}}, "0"),
        ({}, {"message_id": 91, "chat": {"id": 7001}}, "message:7001:91"),
        ({}, {"message_id": 91, "chat": {"id": 7002}}, "message:7002:91"),
    ],
)
def test_telegram_queue_event_key_is_stable_and_chat_scoped(update, message, expected):
    assert app_module._telegram_queue_event_key(update, message) == expected


def test_telegram_queue_event_key_rejects_missing_stable_ids():
    with pytest.raises(ValueError, match="stable update/message ID"):
        app_module._telegram_queue_event_key({}, {"chat": {"id": 7001}})


def test_vk_callback_is_rejected_when_callback_secret_is_not_configured(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(
        app_module, "authorize_vk_update",
        lambda update: pytest.fail("unverified callback must not reach access control"),
    )
    response = app_module.app.test_client().post("/", json={
        "type": "message_new",
        "object": {"message": {"from_id": 123, "peer_id": 123, "text": "https://www.avito.ru/item/1"}},
    })
    assert response.status_code == 200
    assert response.get_data(as_text=True) == "invalid"


def test_vk_message_event_reauthenticates_and_shows_profile(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    actor = {"id": 12, "role": "moderator", "is_active": True}
    authorized = []
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: authorized.append(update) or actor)
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(app_module, "finish_incoming_event", lambda *args: True)
    answered = []
    sent = []
    monkeypatch.setattr(
        app_module, "answer_vk_message_event",
        lambda event_id, user_id, peer_id, text: answered.append((event_id, user_id, peer_id, text)),
    )
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda peer_id, text, **kwargs: sent.append((peer_id, text, kwargs)),
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_event",
        "secret": "secret",
        "object": {
            "user_id": 7654321,
            "peer_id": 7654321,
            "event_id": "callback-1",
            "payload": {"action": "profile"},
        },
    })

    assert response.status_code == 200
    assert len(authorized) == 1
    assert answered == [("callback-1", 7654321, 7654321, "Профиль")]
    assert "Модератор" in sent[0][1]
    assert sent[0][2]["keyboard"]["buttons"]


def test_vk_message_event_denied_user_never_runs_callback_action(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    def deny(_update):
        raise NotAuthorized("not allowed")
    monkeypatch.setattr(app_module, "authorize_vk_update", deny)
    monkeypatch.setattr(
        app_module, "answer_vk_message_event",
        lambda *args: pytest.fail("unauthorized callback must not be acknowledged as an action"),
    )
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda *args, **kwargs: pytest.fail("unauthorized callback must not send a menu"),
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_event",
        "secret": "secret",
        "object": {"user_id": 7654321, "peer_id": 7654321, "event_id": "callback-2", "payload": {"action": "profile"}},
    })
    assert response.status_code == 200
    assert response.get_data(as_text=True) == "ok"


def test_vk_start_command_sends_native_menu(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    actor = {"id": 3, "role": "user", "is_active": True}
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: actor)
    sent = []
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda peer_id, text, **kwargs: sent.append((peer_id, text, kwargs)),
    )
    response = app_module.app.test_client().post("/", json={
        "type": "message_new",
        "secret": "secret",
        "object": {"message": {
            "from_id": 7654321, "peer_id": 7654321, "text": "/start",
        }},
    })
    assert response.status_code == 200
    assert sent[0][0] == 7654321
    assert "Отправьте ссылку" in sent[0][1]
    assert sent[0][2]["keyboard"]["inline"] is False

def test_telegram_youla_stays_server_side_when_shared_queue_is_enabled(monkeypatch):
    """Youla must keep running on Render and never depend on the local worker."""
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    user = {"id": 8, "role": "user", "is_active": True}
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: user)
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(app_module, "finish_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app_module, "handle_vk_message", lambda *args: None)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: None)
    monkeypatch.setattr(app_module, "record_successful_processing", lambda url: None)

    parsed = []
    order = []
    monkeypatch.setattr(
        app_module, "_send_youla_acceptance_ack",
        lambda chat_id: order.append("ack") or True,
    )
    monkeypatch.setattr(
        app_module, "parse_youla",
        lambda url: (parsed.append(url), order.append("parse"), {"photos": [], "state": {}})[2],
    )
    monkeypatch.setattr(app_module, "normalize_street_data", lambda data: data)
    monkeypatch.setattr(app_module, "find_phone_number", lambda state: None)
    monkeypatch.setattr(app_module, "format_youla_text", lambda data: "YOULA-SERVER-RESULT")
    monkeypatch.setattr(
        app_module, "enqueue_for_user",
        lambda **kwargs: pytest.fail("Youla must not enter the local-worker queue"),
    )

    class Response:
        ok = True
        status_code = 200
        text = "ok"
        def json(self):
            return {"ok": True}

    sent = []
    monkeypatch.setattr(
        app_module.requests, "post",
        lambda url, **kwargs: sent.append((url, kwargs)) or Response(),
    )
    monkeypatch.setattr(
        app_module, "send_prepare_message",
        lambda *args: Response(),
    )
    card_calls = []
    monkeypatch.setattr(
        app_module, "send_listing_control_card",
        lambda *args: card_calls.append(args) or {"draft_id": "draft"},
    )

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 556,
        "message": {
            "message_id": 89,
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
            "text": "https://youla.ru/item/42",
        },
    })

    assert response.status_code == 200
    assert parsed == ["https://youla.ru/item/42"]
    assert order == ["ack", "parse"]
    assert len(card_calls) == 1
    assert card_calls[0][0]["user_id"] == 8
    assert card_calls[0][1]["source_url"] == "https://youla.ru/item/42"
    assert any("sendMessage" in url for url, _ in sent)
    assert any(
        kwargs.get("json", {}).get("text") == "YOULA-SERVER-RESULT"
        for _, kwargs in sent
    )

def test_vk_youla_is_parsed_on_render_without_local_queue(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    actor = {"id": 14, "role": "user", "is_active": True}
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: actor)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: None)
    monkeypatch.setattr(app_module, "record_successful_processing", lambda url: None)
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(app_module, "finish_incoming_event", lambda *args: True)
    prepared = {
        "photos": ["https://cdn1.youla.io/files/images/orig/listing/photo.jpg"],
        "title": "Квартира",
    }
    parsed = []
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: parsed.append(url) or (prepared, "<b>Квартира</b>\n\nЦена: 5 млн", None),
    )
    monkeypatch.setattr(app_module, "_download_youla_photos", lambda urls: [b"jpeg-bytes"])
    uploaded = []
    monkeypatch.setattr(
        app_module, "upload_vk_message_photos",
        lambda peer, photos, *, claim_check: (
            claim_check(), uploaded.append((peer, photos, callable(claim_check)))
        ) and ["photo-1"],
    )
    sent = []
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda peer, text, **kwargs: sent.append((peer, text, kwargs)),
    )
    monkeypatch.setattr(
        app_module, "enqueue_for_user",
        lambda **kwargs: pytest.fail("Youla must not enter the local-worker queue"),
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_new",
        "secret": "secret",
        "event_id": "vk-youla-event-1",
        "object": {"message": {
            "from_id": 7654321,
            "peer_id": 7654321,
            "id": 101,
            "text": "Посмотри https://youla.ru/item/42",
        }},
    })

    assert response.status_code == 200
    assert parsed == ["https://youla.ru/item/42"]
    assert uploaded == [(7654321, [b"jpeg-bytes"], True)]
    assert sent[0][0] == 7654321
    assert "Квартира" in sent[0][1]
    assert "<b>" not in sent[0][1]
    assert sent[0][2]["attachments"] == ["photo-1"]


def test_vk_youla_requires_authorization_before_parsing(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)

    def deny(_update):
        raise NotAuthorized("not allowed")

    monkeypatch.setattr(app_module, "authorize_vk_update", deny)
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: pytest.fail("unauthorized VK user must not start Youla parsing"),
    )
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda *args, **kwargs: pytest.fail("unauthorized VK user must not receive output"),
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_new",
        "secret": "secret",
        "object": {"message": {
            "from_id": 7654321,
            "peer_id": 7654321,
            "text": "https://youla.ru/item/42",
        }},
    })

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "ok"


def test_youla_host_check_does_not_accept_lookalike_domains():
    assert app_module._is_youla_host("https://youla.ru/item/42")
    assert app_module._is_youla_host("https://m.youla.ru/item/42")
    assert not app_module._is_youla_host("https://youla.ru.example.com/item/42")
    assert not app_module._is_youla_host("https://example-youla.ru/item/42")

def test_vk_youla_duplicate_event_is_ignored(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    actor = {"id": 14, "role": "user", "is_active": True}
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: actor)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: False)
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: pytest.fail("duplicate VK event must not parse again"),
    )
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda *args, **kwargs: pytest.fail("duplicate VK event must not send again"),
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_new",
        "secret": "secret",
        "event_id": "vk-youla-event-duplicate",
        "object": {"message": {
            "from_id": 7654321, "peer_id": 7654321,
            "text": "https://youla.ru/item/42",
        }},
    })

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "ok"

def test_telegram_youla_duplicate_event_is_ignored(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    user = {"id": 8, "role": "user", "is_active": True}
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: user)
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: False)
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: pytest.fail("duplicate Telegram event must not parse again"),
    )
    monkeypatch.setattr(
        app_module, "enqueue_for_user",
        lambda **kwargs: pytest.fail("Youla must not enter the worker queue"),
    )

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 557,
        "message": {
            "message_id": 90,
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
            "text": "https://youla.ru/item/42",
        },
    })

    assert response.status_code == 200
    assert response.json == {"ok": True}


def test_telegram_youla_parse_failure_is_retryable_without_external_reply(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: {"id": 8})
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: None)
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "")
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: (_ for _ in ()).throw(RuntimeError("parser failed")),
    )
    outcomes = []
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda platform, event_key, outcome: outcomes.append(outcome) or True,
    )
    monkeypatch.setattr(
        app_module.requests, "post",
        lambda *args, **kwargs: pytest.fail("claimed pre-send parse failure must not send a message"),
    )

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 558,
        "message": {
            "message_id": 91,
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
            "text": "https://youla.ru/item/42",
        },
    })

    assert response.status_code == 503
    assert response.json == {"ok": False, "error": "youla_pre_delivery_failed"}
    assert outcomes == ["error"]


def test_telegram_youla_sets_sending_before_early_notice_and_delivery(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: {"id": 8})
    claims = []
    monkeypatch.setattr(
        app_module, "claim_incoming_event",
        lambda *args: claims.append(args) is None and len(claims) == 1,
    )
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    events = []
    monkeypatch.setattr(
        app_module, "begin_incoming_event_sending",
        lambda *args: events.append("sending") or True,
    )
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: {"previous": True})
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "previous notice")
    monkeypatch.setattr(app_module, "record_successful_processing", lambda url: None)
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: ({"photos": [], "state": {}}, "listing result", None),
    )

    class Response:
        ok = True
        status_code = 200
        text = "ok"
        def json(self):
            return {"ok": True}

    def post(url, **kwargs):
        text = kwargs.get("json", {}).get("text")
        events.append("notice" if text == "previous notice" else "delivery")
        return Response()

    monkeypatch.setattr(app_module.requests, "post", post)
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda platform, event_key, outcome: events.append(outcome) or True,
    )
    monkeypatch.setattr(app_module, "send_prepare_message", lambda *args: Response())
    monkeypatch.setattr(app_module, "send_database_prepare_message", lambda *args: Response())
    monkeypatch.setattr(
        app_module, "send_listing_control_card",
        lambda *args: events.append("control_card") or {"draft_id": "draft"},
    )

    client = app_module.app.test_client()
    update = {
        "update_id": 559,
        "message": {
            "message_id": 92,
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
            "text": "https://youla.ru/item/42",
        },
    }
    response = client.post("/telegram", json=update)

    assert response.status_code == 200
    assert events == ["sending", "notice", "delivery", "control_card", "done"]
    duplicate = client.post("/telegram", json=update)
    assert duplicate.status_code == 200
    assert events == ["sending", "notice", "delivery", "control_card", "done"]


def test_telegram_youla_crash_after_external_acceptance_leaves_event_sending(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: {"id": 8})
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: None)
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "")
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: ({"photos": [], "state": {}}, "listing result", None),
    )
    finished = []
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda platform, event_key, outcome: finished.append(outcome) or True,
    )

    class AcceptedThenProcessCrash:
        ok = True
        status_code = 200
        text = "accepted"
        def json(self):
            raise SystemExit("simulated process death before done write")

    sent = []
    monkeypatch.setattr(
        app_module.requests, "post",
        lambda *args, **kwargs: sent.append("accepted") or AcceptedThenProcessCrash(),
    )

    with pytest.raises(SystemExit, match="simulated process death"):
        app_module.app.test_client().post("/telegram", json={
            "update_id": 560,
            "message": {
                "message_id": 93,
                "from": {"id": 123456},
                "chat": {"id": 123456, "type": "private"},
                "text": "https://youla.ru/item/42",
            },
        })

    assert sent == ["accepted"]
    assert finished == []


def test_vk_youla_enters_sending_before_previous_notice(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: {"id": 14})
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    events = []
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: events.append("parse") or ({"photos": []}, "result", None),
    )
    monkeypatch.setattr(
        app_module, "begin_incoming_event_sending",
        lambda *args: events.append("sending") or True,
    )
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: {"previous": True})
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "previous notice")
    monkeypatch.setattr(app_module, "record_successful_processing", lambda url: None)
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda peer, text, **kwargs: events.append("notice" if text == "previous notice" else "message"),
    )
    monkeypatch.setattr(
        app_module, "_send_youla_to_vk",
        lambda *args, **kwargs: events.append("delivery"),
    )
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda platform, event_key, outcome: events.append(outcome) or True,
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_new",
        "secret": "secret",
        "event_id": "vk-yoola-ordering",
        "object": {"message": {
            "from_id": 7654321,
            "peer_id": 7654321,
            "id": 102,
            "text": "https://youla.ru/item/42",
        }},
    })

    assert response.status_code == 200
    assert events == ["parse", "sending", "notice", "delivery", "done"]



@pytest.mark.parametrize("platform", ["telegram", "vk"])
@pytest.mark.parametrize("refusal", ["ensure", "begin"])
def test_youla_claim_refusal_never_calls_external_api(monkeypatch, platform, refusal):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "_prepare_youla_listing", lambda url: ({"photos": []}, "result", None))
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: refusal != "ensure")
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: refusal != "begin")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: {"previous": True})
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "notice")
    monkeypatch.setattr(app_module.requests, "post", lambda *a, **k: pytest.fail("Telegram API called"))
    monkeypatch.setattr(app_module, "send_vk_message", lambda *a, **k: pytest.fail("VK API called"))
    monkeypatch.setattr(app_module, "_send_youla_to_vk", lambda *a, **k: pytest.fail("VK delivery called"))

    if platform == "telegram":
        monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: {"id": 8})
        response = app_module.app.test_client().post("/telegram", json={
            "update_id": 900, "message": {"message_id": 900, "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"}, "text": "https://youla.ru/item/42"},
        })
    else:
        monkeypatch.setattr(app_module, "VK_SECRET", "secret")
        monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: {"id": 14})
        response = app_module.app.test_client().post("/", json={
            "type": "message_new", "secret": "secret", "event_id": "vk-900",
            "object": {"message": {"from_id": 7654321, "peer_id": 7654321,
            "id": 900, "text": "https://youla.ru/item/42"}},
        })
    assert response.status_code == 200


def test_vk_formatting_exception_after_sending_becomes_unknown(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: {"id": 14})
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "_prepare_youla_listing", lambda url: ({"photos": []}, "result", None))
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: {"previous": True})
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: (_ for _ in ()).throw(RuntimeError("format failed")))
    sent = []
    monkeypatch.setattr(app_module, "send_vk_message", lambda *a, **k: sent.append("notice"))
    monkeypatch.setattr(app_module, "_send_youla_to_vk", lambda *a, **k: sent.append("delivery"))
    outcomes = []
    monkeypatch.setattr(app_module, "finish_incoming_event", lambda p, e, o: outcomes.append(o) or True)

    response = app_module.app.test_client().post("/", json={
        "type": "message_new", "secret": "secret", "event_id": "vk-format-error",
        "object": {"message": {"from_id": 7654321, "peer_id": 7654321,
        "id": 901, "text": "https://youla.ru/item/42"}},
    })
    assert response.status_code == 200
    assert sent == []
    assert outcomes == ["unknown"]


def test_telegram_claim_loss_after_begin_stops_before_notice_send(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: {"id": 8})
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    checks = iter([True, True, False])
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: next(checks))
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: {"previous": True})
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "notice")
    monkeypatch.setattr(app_module, "_prepare_youla_listing", lambda url: ({"photos": []}, "result", None))
    monkeypatch.setattr(app_module.requests, "post", lambda *a, **k: pytest.fail("send after claim loss"))
    outcomes = []
    monkeypatch.setattr(app_module, "finish_incoming_event", lambda p, e, o: outcomes.append(o) or False)

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 902, "message": {"message_id": 902, "from": {"id": 123456},
        "chat": {"id": 123456, "type": "private"}, "text": "https://youla.ru/item/42"},
    })
    assert response.status_code == 200
    assert outcomes == ["unknown"]


def test_telegram_pre_sending_exception_after_parse_is_retryable_without_send(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: {"id": 8})
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: (_ for _ in ()).throw(RuntimeError("db check failed")))
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: pytest.fail("sending must not begin"))
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: None)
    monkeypatch.setattr(app_module, "_prepare_youla_listing", lambda url: ({"photos": []}, "result", None))
    monkeypatch.setattr(app_module.requests, "post", lambda *a, **k: pytest.fail("pre-send external call"))
    outcomes = []
    monkeypatch.setattr(app_module, "finish_incoming_event", lambda p, e, o: outcomes.append(o) or True)

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 903, "message": {"message_id": 903, "from": {"id": 123456},
        "chat": {"id": 123456, "type": "private"}, "text": "https://youla.ru/item/42"},
    })
    assert response.status_code == 503
    assert response.json == {"ok": False, "error": "youla_pre_delivery_failed"}
    assert outcomes == ["error"]



def test_vk_claim_loss_after_sending_prevents_notice_and_delivery(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: {"id": 14})
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    checks = iter([True, False])
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: next(checks))
    monkeypatch.setattr(app_module, "_prepare_youla_listing", lambda url: ({"photos": []}, "result", None))
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: {"previous": True})
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "notice")
    monkeypatch.setattr(app_module, "send_vk_message", lambda *a, **k: pytest.fail("VK send after claim loss"))
    monkeypatch.setattr(app_module, "_send_youla_to_vk", lambda *a, **k: pytest.fail("VK delivery after claim loss"))
    outcomes = []
    monkeypatch.setattr(app_module, "finish_incoming_event", lambda p, e, o: outcomes.append(o) or False)

    response = app_module.app.test_client().post("/", json={
        "type": "message_new", "secret": "secret", "event_id": "vk-lost-after-sending",
        "object": {"message": {"from_id": 7654321, "peer_id": 7654321,
        "id": 904, "text": "https://youla.ru/item/42"}},
    })
    assert response.status_code == 200
    assert outcomes == []



def test_telegram_exception_during_delivery_finishes_unknown(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: {"id": 8})
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: None)
    monkeypatch.setattr(app_module, "_prepare_youla_listing", lambda url: ({"photos": []}, "result", None))
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "")
    monkeypatch.setattr(app_module.requests, "post", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("uncertain delivery")))
    outcomes = []
    monkeypatch.setattr(app_module, "finish_incoming_event", lambda p, e, o: outcomes.append(o) or True)

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 905, "message": {"message_id": 905, "from": {"id": 123456},
        "chat": {"id": 123456, "type": "private"}, "text": "https://youla.ru/item/42"},
    })
    assert response.status_code == 200
    assert outcomes == ["unknown"]


def test_telegram_youla_control_card_failure_marks_event_unknown(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(
        app_module, "authorize_telegram_update",
        lambda update: {"id": 8, "role": "user", "is_active": True},
    )
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    outcomes = []
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda platform, event_key, outcome: outcomes.append(outcome) or True,
    )
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: None)
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "")
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: ({"photos": [], "state": {}}, "YOULA-LISTING", None),
    )
    monkeypatch.setattr(
        app_module, "enqueue_for_user",
        lambda **kwargs: pytest.fail("Youla must stay on the server-side path"),
    )
    monkeypatch.setattr(app_module, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app_module, "handle_vk_message", lambda *args: None)

    sends = []
    class Response:
        ok = True
        status_code = 200
        text = "ok"
        def json(self):
            return {"ok": True}

    monkeypatch.setattr(
        app_module.requests, "post",
        lambda url, **kwargs: sends.append(url) or Response(),
    )
    monkeypatch.setattr(
        app_module, "send_listing_control_card",
        lambda *args: (_ for _ in ()).throw(RuntimeError("control card failed")),
    )

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 990,
        "message": {
            "message_id": 990,
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
            "text": "https://youla.ru/item/42",
        },
    })

    assert response.status_code == 200
    assert len(sends) == 1
    assert outcomes == ["unknown"]


def test_telegram_youla_post_delivery_claim_loss_is_not_swallowed(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: {"id": 8})
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    checks = iter([True, True, True, False])
    monkeypatch.setattr(
        app_module, "ensure_incoming_event_claim",
        lambda *args: next(checks),
    )
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: None)
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "")
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: ({"photos": [], "state": {}}, "YOULA-LISTING", None),
    )
    outcomes = []
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda platform, event_key, outcome: outcomes.append(outcome) or True,
    )

    events = []

    class Response:
        ok = True
        status_code = 200
        text = "ok"

        def json(self):
            return {"ok": True}

    monkeypatch.setattr(
        app_module.requests, "post",
        lambda *args, **kwargs: events.append("listing_delivery") or Response(),
    )
    monkeypatch.setattr(
        app_module, "send_listing_control_card",
        lambda *args: events.append("control_card") or {"draft_id": "draft"},
    )

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 991,
        "message": {
            "message_id": 991,
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
            "text": "https://youla.ru/item/42",
        },
    })

    assert response.status_code == 200
    assert events == ["listing_delivery"]
    assert outcomes == ["unknown"]


@pytest.mark.parametrize(
    ("url", "is_avito", "is_cian"),
    [
        ("https://www.avito.ru/item/42", True, False),
        ("https://www.cian.ru/sale/flat/42", False, True),
    ],
)
def test_telegram_queue_enqueue_failure_requests_webhook_retry(
    monkeypatch, url, is_avito, is_cian
):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(
        app_module, "authorize_telegram_update",
        lambda update: {"id": 8, "role": "user", "is_active": True},
    )
    monkeypatch.setattr(app_module, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app_module, "handle_vk_message", lambda *args: None)
    monkeypatch.setattr(app_module, "resolve_url", lambda value: url)
    monkeypatch.setattr(app_module, "_is_avito_host", lambda value: is_avito)
    monkeypatch.setattr(app_module, "_is_cian_host", lambda value: is_cian)
    monkeypatch.setattr(app_module, "get_previous_success", lambda value: None)
    monkeypatch.setattr(
        app_module, "enqueue_for_user",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("simulated DB uncertainty")),
    )

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 9001,
        "message": {
            "message_id": 88,
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
            "text": url,
        },
    })

    assert response.status_code == 503
    assert response.json == {"ok": False, "error": "queue_unavailable"}


def test_vk_queue_enqueue_failure_requests_callback_retry(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(
        app_module, "authorize_vk_update",
        lambda update: {"id": 4, "role": "user", "is_active": True},
    )
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://www.avito.ru/item/42")
    monkeypatch.setattr(app_module, "_is_avito_host", lambda url: True)
    monkeypatch.setattr(app_module, "_is_cian_host", lambda url: False)
    monkeypatch.setattr(app_module, "get_previous_success", lambda value: None)
    monkeypatch.setattr(
        app_module, "enqueue_for_user",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("simulated DB uncertainty")),
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_new",
        "secret": "secret",
        "event_id": "vk-enqueue-retry-1",
        "object": {"message": {
            "from_id": 7654321,
            "peer_id": 7654321,
            "id": 99,
            "text": "Посмотри https://www.avito.ru/item/42",
        }},
    })

    assert response.status_code == 503
    assert response.get_data(as_text=True) == "retry"


def test_telegram_youla_fallback_event_key_is_scoped_by_chat(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(
        app_module, "authorize_telegram_update",
        lambda update: {"id": 8, "role": "user", "is_active": True},
    )
    monkeypatch.setattr(app_module, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app_module, "handle_vk_message", lambda *args: None)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    claims = []
    monkeypatch.setattr(
        app_module, "claim_incoming_event",
        lambda platform, event_key, sender_id: (claims.append((platform, event_key, sender_id)), False)[1],
    )

    client = app_module.app.test_client()
    for chat_id in (7001, 7002):
        response = client.post("/telegram", json={
            "message": {
                "message_id": 91,
                "from": {"id": 123456},
                "chat": {"id": chat_id, "type": "private"},
                "text": "https://youla.ru/item/42",
            },
        })
        assert response.status_code == 200

    assert claims == [
        ("telegram", "message:7001:91", 123456),
        ("telegram", "message:7002:91", 123456),
    ]


def test_vk_youla_claim_database_failure_requests_callback_retry(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: {"id": 14})
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(
        app_module, "claim_incoming_event",
        lambda *args: (_ for _ in ()).throw(RuntimeError("database unavailable")),
    )
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: pytest.fail("must not parse without a durable event claim"),
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_new", "secret": "secret", "event_id": "vk-claim-db-error",
        "object": {"message": {"from_id": 7654321, "peer_id": 7654321,
        "id": 990, "text": "https://youla.ru/item/42"}},
    })

    assert response.status_code == 503
    assert response.get_data(as_text=True) == "retry"


def test_vk_youla_pre_delivery_claim_check_failure_requests_retry(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: {"id": 14})
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(
        app_module, "ensure_incoming_event_claim",
        lambda *args: (_ for _ in ()).throw(RuntimeError("database unavailable")),
    )
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: ({"photos": []}, "result", None),
    )
    finished = []
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda p, e, outcome: finished.append(outcome) or True,
    )
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda *args, **kwargs: pytest.fail("must not send before claim validation"),
    )
    monkeypatch.setattr(
        app_module, "_send_youla_to_vk",
        lambda *args, **kwargs: pytest.fail("must not deliver before claim validation"),
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_new", "secret": "secret", "event_id": "vk-pre-send-db-error",
        "object": {"message": {"from_id": 7654321, "peer_id": 7654321,
        "id": 991, "text": "https://youla.ru/item/42"}},
    })

    assert response.status_code == 503
    assert response.get_data(as_text=True) == "retry"
    assert finished == ["error"]


def test_telegram_youla_explicit_delivery_rejection_requests_retry(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: {"id": 8})
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: None)
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "")
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: ({"photos": []}, "result", None),
    )
    monkeypatch.setattr(app_module, "_send_youla_acceptance_ack", lambda chat_id: True)
    class Rejected:
        ok = False
        status_code = 400
        text = "rejected"
        def json(self):
            return {"ok": False, "description": "rejected"}
    monkeypatch.setattr(app_module, "_telegram_post_state", lambda *args, **kwargs: (False, Rejected()))
    outcomes = []
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda p, e, outcome: outcomes.append(outcome) or True,
    )

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 559,
        "message": {"message_id": 92, "from": {"id": 123456},
        "chat": {"id": 123456, "type": "private"}, "text": "https://youla.ru/item/42"},
    })

    assert response.status_code == 503
    assert response.json == {"ok": False, "error": "delivery_rejected"}
    assert outcomes == ["error"]


def test_vk_youla_parser_failure_requests_callback_retry(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: {"id": 14})
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: (_ for _ in ()).throw(RuntimeError("parser unavailable")),
    )
    outcomes = []
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda p, e, outcome: outcomes.append(outcome) or True,
    )
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda *args, **kwargs: pytest.fail("no external message before parsing succeeds"),
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_new", "secret": "secret", "event_id": "vk-parse-retry",
        "object": {"message": {"from_id": 7654321, "peer_id": 7654321,
        "id": 992, "text": "https://youla.ru/item/42"}},
    })

    assert response.status_code == 503
    assert response.get_data(as_text=True) == "retry"
    assert outcomes == ["error"]


def test_vk_youla_begin_sending_commit_failure_is_released_as_retryable(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: {"id": 14})
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: ({"photos": []}, "result", None),
    )
    monkeypatch.setattr(
        app_module, "begin_incoming_event_sending",
        lambda *args: (_ for _ in ()).throw(RuntimeError("commit response lost")),
    )
    outcomes = []
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda p, e, outcome: outcomes.append(outcome) or True,
    )
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda *args, **kwargs: pytest.fail("delivery must not start after failed sending transition"),
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_new", "secret": "secret", "event_id": "vk-begin-retry",
        "object": {"message": {"from_id": 7654321, "peer_id": 7654321,
        "id": 993, "text": "https://youla.ru/item/42"}},
    })

    assert response.status_code == 503
    assert response.get_data(as_text=True) == "retry"
    assert outcomes == ["error"]


def test_vk_youla_active_processing_duplicate_requests_callback_retry(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: {"id": 14})
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: None)
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: pytest.fail("active duplicate must not parse concurrently"),
    )

    response = app_module.app.test_client().post("/", json={
        "type": "message_new", "secret": "secret", "event_id": "vk-active-processing",
        "object": {"message": {"from_id": 7654321, "peer_id": 7654321,
        "id": 994, "text": "https://youla.ru/item/42"}},
    })

    assert response.status_code == 503
    assert response.get_data(as_text=True) == "retry"


def test_telegram_youla_active_processing_duplicate_requests_retry(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: {"id": 8})
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: None)
    monkeypatch.setattr(
        app_module, "_prepare_youla_listing",
        lambda url: pytest.fail("active duplicate must not parse concurrently"),
    )

    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 560,
        "message": {"message_id": 93, "from": {"id": 123456},
        "chat": {"id": 123456, "type": "private"}, "text": "https://youla.ru/item/42"},
    })

    assert response.status_code == 503
    assert response.json == {"ok": False, "error": "event_processing"}


def test_vk_message_event_durable_duplicate_is_suppressed(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    actor = {"id": 12, "role": "moderator", "is_active": True}
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: actor)
    claims = []
    outcomes = []
    claim_results = iter([True, False])
    monkeypatch.setattr(
        app_module, "claim_incoming_event",
        lambda *args: (claims.append(args), next(claim_results))[1],
    )
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda *args: outcomes.append(args) or True,
    )
    answered, sent = [], []
    monkeypatch.setattr(
        app_module, "answer_vk_message_event",
        lambda *args: answered.append(args),
    )
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda *args, **kwargs: sent.append((args, kwargs)),
    )
    client = app_module.app.test_client()
    event = {
        "type": "message_event", "secret": "secret",
        "object": {"user_id": 7654321, "peer_id": 7654321,
                   "event_id": "callback-duplicate", "payload": {"action": "profile"}},
    }
    assert client.post("/", json=event).status_code == 200
    assert client.post("/", json=event).status_code == 200
    assert claims == [("vk", "callback-duplicate", 7654321)] * 2
    assert len(answered) == 1
    assert len(sent) == 1
    assert outcomes == [("vk", "callback-duplicate", "done")]


def test_vk_message_event_requires_stable_event_id(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: {"id": 12, "role": "user"})
    monkeypatch.setattr(
        app_module, "claim_incoming_event",
        lambda *args: pytest.fail("callback without event ID must not claim or send"),
    )
    response = app_module.app.test_client().post("/", json={
        "type": "message_event", "secret": "secret",
        "object": {"user_id": 7654321, "peer_id": 7654321, "payload": {"action": "profile"}},
    })
    assert response.status_code == 503
    assert response.get_data(as_text=True) == "retry"


def test_vk_message_event_uncertain_delivery_is_quarantined(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: {"id": 12, "role": "user"})
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    outcomes = []
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda platform, event_key, outcome: outcomes.append(outcome) or True,
    )
    monkeypatch.setattr(
        app_module, "answer_vk_message_event",
        lambda *args: (_ for _ in ()).throw(TimeoutError("response lost")),
    )
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda *args, **kwargs: pytest.fail("must not send after uncertain callback acknowledgement"),
    )
    response = app_module.app.test_client().post("/", json={
        "type": "message_event", "secret": "secret",
        "object": {"user_id": 7654321, "peer_id": 7654321,
                   "event_id": "callback-uncertain", "payload": {"action": "profile"}},
    })
    assert response.status_code == 200
    assert outcomes == ["unknown"]


def test_legacy_telegram_vk_callback_replay_is_suppressed(monkeypatch):
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "token")
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: False)
    claims = []
    outcomes = []
    claim_results = iter([True, False])
    monkeypatch.setattr(
        app_module, "claim_incoming_event",
        lambda *args: (claims.append(args), next(claim_results))[1],
    )
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda *args: outcomes.append(args) or True,
    )
    handled = []
    monkeypatch.setattr(app_module, "is_vkdb_callback", lambda callback: True)
    monkeypatch.setattr(app_module, "is_vk_callback", lambda callback: False)
    monkeypatch.setattr(
        app_module, "handle_vkdb_callback",
        lambda *args: handled.append(args),
    )
    client = app_module.app.test_client()
    update = {"update_id": 1001, "callback_query": {
        "id": "callback-123", "from": {"id": 7654321},
        "data": "vkdb|open|draft",
    }}
    assert client.post("/telegram", json=update).status_code == 200
    assert client.post("/telegram", json=update).status_code == 200
    assert claims == [("telegram", "callback:callback-123", 7654321)] * 2
    assert len(handled) == 1
    assert outcomes == [("telegram", "callback:callback-123", "done")]


def test_legacy_telegram_vk_callback_missing_id_fails_closed(monkeypatch):
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "token")
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: False)
    monkeypatch.setattr(app_module, "is_vkdb_callback", lambda callback: True)
    monkeypatch.setattr(app_module, "is_vk_callback", lambda callback: False)
    monkeypatch.setattr(
        app_module, "claim_incoming_event",
        lambda *args: pytest.fail("must not claim callback with missing identity"),
    )
    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 1002, "callback_query": {
            "from": {"id": 7654321}, "data": "vkdb|open|draft",
        },
    })
    assert response.status_code == 503


def test_legacy_telegram_vk_callback_uncertain_handler_is_quarantined(monkeypatch):
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "token")
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: False)
    monkeypatch.setattr(app_module, "is_vkdb_callback", lambda callback: False)
    monkeypatch.setattr(app_module, "is_vk_callback", lambda callback: True)
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "begin_incoming_event_sending", lambda *args: True)
    outcomes = []
    monkeypatch.setattr(
        app_module, "finish_incoming_event",
        lambda platform, event_key, outcome: outcomes.append(outcome) or True,
    )
    monkeypatch.setattr(
        app_module, "handle_vk_callback",
        lambda *args: (_ for _ in ()).throw(TimeoutError("delivery response lost")),
    )
    response = app_module.app.test_client().post("/telegram", json={
        "update_id": 1003, "callback_query": {
            "id": "callback-uncertain", "from": {"id": 7654321},
            "data": "vk|publish|draft|confirm",
        },
    })
    assert response.status_code == 200
    assert outcomes == ["unknown"]

@pytest.mark.parametrize("url", [
    "https://www.avito.ru/item/123",
    "https://www.cian.ru/rent/flat/123/",
])
def test_telegram_acceptance_ack_only_for_fresh_database_insert(monkeypatch, url):
    from contextlib import nullcontext
    import team_jobs
    import team_worker_api

    jobs = {}
    outage = [False]

    class Database:
        def transaction(self):
            return nullcontext()
        def cursor(self):
            return nullcontext(self)
        def execute(self, query, parameters):
            if outage[0]:
                raise RuntimeError("test database unavailable")
            if "INSERT INTO jobs" in query:
                key = (parameters[2], parameters[7])
                self.row = None
                if key not in jobs:
                    self.row = jobs[key] = (parameters[0],)
            else:
                assert "SELECT id FROM jobs" in query
                self.row = jobs.get(tuple(parameters))
        def fetchone(self):
            return self.row
        def close(self):
            pass

    monkeypatch.setattr(team_jobs, "connect", Database)
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(team_worker_api, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_telegram_update",
                        lambda update: {"id": 8, "role": "user", "is_active": True})
    monkeypatch.setattr(app_module, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app_module, "handle_vk_message", lambda *args: None)
    monkeypatch.setattr(app_module, "resolve_url", lambda value: value)
    monkeypatch.setattr(app_module, "get_previous_success", lambda value: None)
    monkeypatch.setattr(app_module, "format_previous_notice", lambda value: "previous")
    ack, notices = [], []
    monkeypatch.setattr(app_module, "_telegram_post_state",
                        lambda *a, **k: (ack.append(k["json"]) or True, None))
    monkeypatch.setattr(app_module.requests, "post",
                        lambda *a, **k: notices.append(k["json"]))

    client = app_module.app.test_client()
    def send(update_id, message_id):
        return client.post("/telegram", json={
            "update_id": update_id,
            "message": {"message_id": message_id, "text": url,
                        "from": {"id": 42}, "chat": {"id": 42, "type": "private"}},
        })

    for _ in range(4):
        assert send(7001, 88).status_code == 200
    assert len(jobs) == len(ack) == len(notices) == 1
    assert send(7002, 89).status_code == 200
    assert len(jobs) == len(ack) == len(notices) == 2

    outage[0] = True
    assert send(7003, 90).status_code == 503
    assert len(jobs) == len(ack) == len(notices) == 2
    outage[0] = False
    assert send(7003, 90).status_code == 200
    assert len(jobs) == len(ack) == len(notices) == 3
