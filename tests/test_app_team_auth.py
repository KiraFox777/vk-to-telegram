import pytest

import app as app_module
from team_access import NotAuthorized


def _private_message_update():
    return {
        "message": {
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
            "text": "https://www.avito.ru/item/123",
        }
    }


def test_telegram_webhook_stops_unauthorized_update_before_workflows(monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test_webhook_secret_2026")
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)

    def deny(_update):
        raise NotAuthorized("not allowlisted")

    monkeypatch.setattr(app_module, "authorize_telegram_update", deny)
    monkeypatch.setattr(
        app_module, "handle_vkdb_message",
        lambda *args: pytest.fail("workflow handler must not run"),
    )
    monkeypatch.setattr(
        app_module, "handle_vk_message",
        lambda *args: pytest.fail("workflow handler must not run"),
    )
    monkeypatch.setattr(
        app_module, "resolve_url",
        lambda *args: pytest.fail("URL resolver must not run"),
    )

    response = app_module.app.test_client().post(
        "/telegram", json=_private_message_update(),
        headers={"X-Telegram-Bot-Api-Secret-Token": "test_webhook_secret_2026"},
    )

    assert response.status_code == 200
    assert response.get_json() == {"ok": True}


def test_telegram_webhook_fails_closed_when_authorization_backend_is_unavailable(monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test_webhook_secret_2026")
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)

    def unavailable(_update):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(app_module, "authorize_telegram_update", unavailable)
    monkeypatch.setattr(
        app_module, "handle_vkdb_message",
        lambda *args: pytest.fail("workflow handler must not run"),
    )

    response = app_module.app.test_client().post(
        "/telegram", json=_private_message_update(),
        headers={"X-Telegram-Bot-Api-Secret-Token": "test_webhook_secret_2026"},
    )

    assert response.status_code == 503
    assert response.get_json()["error"] == "authorization_unavailable"

def test_telegram_webhook_does_not_log_private_message_payload(monkeypatch, caplog):
    import logging

    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET", raising=False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: False)
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app_module, "handle_vk_message", lambda *args: None)
    monkeypatch.setattr(app_module.requests, "post", lambda *args, **kwargs: None)

    private_marker = "PRIVATE_TELEGRAM_MESSAGE_MUST_NOT_APPEAR_IN_LOGS"
    update = {
        "update_id": 987654321,
        "message": {
            "message_id": 12345,
            "from": {"id": 456789},
            "chat": {"id": 456789, "type": "private"},
            "text": private_marker,
        },
    }

    with caplog.at_level(logging.INFO):
        response = app_module.app.test_client().post("/telegram", json=update)

    assert response.status_code == 200
    assert "TELEGRAM_UPDATE_RECEIVED" in caplog.text
    assert private_marker not in caplog.text
    assert "987654321" not in caplog.text
    assert "456789" not in caplog.text


def test_telegram_webhook_rejects_spoofed_update_without_secret_header(monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test_webhook_secret_2026")
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(
        app_module, "authorize_telegram_update",
        lambda *_: pytest.fail("spoofed webhook must be rejected before identity lookup"),
    )
    response = app_module.app.test_client().post(
        "/telegram", json=_private_message_update()
    )
    assert response.status_code == 401
    assert response.get_json()["error"] == "webhook_authentication_failed"


def test_telegram_webhook_team_mode_fails_closed_without_secret_configuration(monkeypatch):
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET", raising=False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(
        app_module, "authorize_telegram_update",
        lambda *_: pytest.fail("identity lookup must not run without webhook secret config"),
    )
    response = app_module.app.test_client().post(
        "/telegram", json=_private_message_update()
    )
    assert response.status_code == 503
    assert response.get_json()["error"] == "telegram_webhook_secret_not_configured"




def test_youla_acceptance_ack_is_sent_before_server_side_processing(monkeypatch):
    calls = []

    def post(endpoint, **kwargs):
        calls.append((endpoint, kwargs))
        return True, object()

    monkeypatch.setattr(app_module, "_telegram_post_state", post)
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "test-token")

    state = app_module._send_youla_acceptance_ack(123456)

    assert state is True
    assert len(calls) == 1
    endpoint, kwargs = calls[0]
    assert endpoint.endswith("/sendMessage")
    assert kwargs["json"] == {
        "chat_id": 123456,
        "text": "Ссылку Youla принял. Начинаю обработку объявления.",
    }
    assert kwargs["timeout"] == 20


def test_youla_acceptance_ack_does_not_retry_uncertain_telegram_send(monkeypatch):
    calls = []

    def post(endpoint, **kwargs):
        calls.append((endpoint, kwargs))
        return None, None

    monkeypatch.setattr(app_module, "_telegram_post_state", post)
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "test-token")

    state = app_module._send_youla_acceptance_ack(123456)

    assert state is None
    assert len(calls) == 1
