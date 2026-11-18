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
