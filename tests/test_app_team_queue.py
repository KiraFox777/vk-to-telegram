import pytest

import app as app_module
from team_access import NotAuthorized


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


def test_telegram_listing_uses_persistent_queue_when_enabled(monkeypatch):
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    user = {"id": 8, "role": "user", "is_active": True}
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: user)
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(app_module, "finish_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app_module, "handle_vk_message", lambda *args: None)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://www.avito.ru/item/42")
    monkeypatch.setattr(app_module, "_is_avito_host", lambda url: True)
    queued = {}
    monkeypatch.setattr(
        app_module, "enqueue_for_user",
        lambda **kwargs: queued.update(kwargs) or "job-telegram-1",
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
    monkeypatch.setattr(app_module, "finish_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app_module, "handle_vk_message", lambda *args: None)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/42")

    parsed = []
    monkeypatch.setattr(
        app_module, "parse_youla",
        lambda url: parsed.append(url) or {"photos": [], "state": {}},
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
    monkeypatch.setattr(
        app_module, "send_database_prepare_message",
        lambda *args: Response(),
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
    monkeypatch.setattr(app_module, "claim_incoming_event", lambda *args: True)
    monkeypatch.setattr(app_module, "ensure_incoming_event_claim", lambda *args: True)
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
        lambda peer, photos: uploaded.append((peer, photos)) or ["photo-1"],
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
    assert uploaded == [(7654321, [b"jpeg-bytes"])]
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

