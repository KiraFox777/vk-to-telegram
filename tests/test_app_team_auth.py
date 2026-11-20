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
        "/telegram", json=_private_message_update()
    )

    assert response.status_code == 200
    assert response.get_json() == {"ok": True}


def test_telegram_webhook_fails_closed_when_authorization_backend_is_unavailable(monkeypatch):
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)

    def unavailable(_update):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(app_module, "authorize_telegram_update", unavailable)
    monkeypatch.setattr(
        app_module, "handle_vkdb_message",
        lambda *args: pytest.fail("workflow handler must not run"),
    )

    response = app_module.app.test_client().post(
        "/telegram", json=_private_message_update()
    )

    assert response.status_code == 503
    assert response.get_json()["error"] == "authorization_unavailable"
