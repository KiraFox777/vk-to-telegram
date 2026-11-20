import pytest
import app as app_module

@pytest.fixture(autouse=True)
def _trust_telegram_webhook_in_team_command_tests(monkeypatch):
    # These tests cover command routing; the secret-header behavior has its own
    # dedicated route tests in tests/test_app_team_auth.py.
    monkeypatch.setattr(app_module, "telegram_webhook_secret_configured", lambda: True)
    monkeypatch.setattr(app_module, "verify_telegram_webhook_secret", lambda supplied: True)



def test_telegram_team_command_uses_authenticated_actor(monkeypatch):
    actor = {"id": 11, "role": "admin", "is_active": True}
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: actor)
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "test-token")
    monkeypatch.setattr(app_module, "execute_team_command", lambda user, text: f"{user['id']}:{text}")
    sent = []
    monkeypatch.setattr(app_module.requests, "post", lambda url, **kwargs: sent.append((url, kwargs)))
    response = app_module.app.test_client().post("/telegram", json={
        "message": {
            "from": {"id": 12345},
            "chat": {"id": 12345, "type": "private"},
            "text": "/team users",
        },
    })
    assert response.status_code == 200
    assert sent[0][1]["json"] == {"chat_id": 12345, "text": "11:/team users"}


def test_vk_team_command_uses_authenticated_actor(monkeypatch):
    monkeypatch.setattr(app_module, "VK_SECRET", "secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    actor = {"id": 4, "role": "moderator", "is_active": True}
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: actor)
    monkeypatch.setattr(app_module, "execute_team_command", lambda user, text: f"{user['id']}:{text}")
    sent = []
    monkeypatch.setattr(
        app_module, "send_vk_message",
        lambda peer, text, **kwargs: sent.append((peer, text, kwargs)),
    )
    response = app_module.app.test_client().post("/", json={
        "type": "message_new",
        "secret": "secret",
        "object": {"message": {
            "from_id": 45678, "peer_id": 45678, "text": "/team users",
        }},
    })
    assert response.status_code == 200
    assert sent[0][0] == 45678
    assert sent[0][1] == "4:/team users"


def test_vk_admin_keyboard_includes_team_management(monkeypatch):
    monkeypatch.setattr(
        app_module, "vk_callback_button",
        lambda label, payload, color: {"label": label, "payload": payload, "color": color},
    )
    monkeypatch.setattr(
        app_module, "build_vk_keyboard",
        lambda rows, **kwargs: {"buttons": rows, **kwargs},
    )
    keyboard = app_module._team_vk_keyboard({"role": "admin"})
    assert keyboard["buttons"][-1][0]["payload"] == {"action": "users"}
    regular = app_module._team_vk_keyboard({"role": "user"})
    assert all(button[0]["payload"]["action"] != "users" for button in regular["buttons"])
