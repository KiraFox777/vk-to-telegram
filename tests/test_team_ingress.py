import pytest

import team_ingress
from team_access import NotAuthorized


@pytest.fixture(autouse=True)
def clear_authorization_cache():
    team_ingress.invalidate_authorization_cache()
    yield
    team_ingress.invalidate_authorization_cache()


def test_team_auth_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("TEAM_BOT_AUTH_ENABLED", raising=False)
    assert team_ingress.team_auth_enabled() is False


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_team_auth_accepts_explicit_true_values(monkeypatch, value):
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", value)
    assert team_ingress.team_auth_enabled() is True


def test_telegram_actor_extracts_private_message_sender():
    update = {
        "message": {
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
        }
    }
    assert team_ingress.telegram_actor(update) == ("123456", "private")


def test_telegram_actor_extracts_private_callback_sender():
    update = {
        "callback_query": {
            "from": {"id": 123456},
            "message": {"chat": {"id": 123456, "type": "private"}},
        }
    }
    assert team_ingress.telegram_actor(update) == ("123456", "private")


@pytest.mark.parametrize(
    "update",
    [
        {"message": {"from": {"id": 123}, "chat": {"id": -100, "type": "group"}}},
        {"message": {"chat": {"id": 123, "type": "private"}}},
        {"callback_query": {"from": {"id": 123}, "message": {}}},
        {},
    ],
)
def test_telegram_actor_rejects_non_private_or_incomplete_updates(update):
    assert team_ingress.telegram_actor(update) is None


def test_authorization_fails_closed_when_database_is_not_configured(monkeypatch):
    monkeypatch.setattr(team_ingress, "is_database_configured", lambda: False)
    monkeypatch.setattr(
        team_ingress, "resolve_user",
        lambda *args: pytest.fail("resolver must not run without DATABASE_URL"),
    )
    with pytest.raises(RuntimeError, match="requires DATABASE_URL"):
        team_ingress.authorize_platform_user("telegram", 123456)


def test_authorization_rejects_unknown_identity(monkeypatch):
    monkeypatch.setattr(team_ingress, "is_database_configured", lambda: True)
    monkeypatch.setattr(team_ingress, "resolve_user", lambda *args: None)
    with pytest.raises(NotAuthorized):
        team_ingress.authorize_telegram_update({
            "message": {
                "from": {"id": 123456},
                "chat": {"id": 123456, "type": "private"},
            }
        })


def test_authorization_cache_reuses_recent_identity_lookup_and_can_be_invalidated(monkeypatch):
    expected = {"id": 7, "role": "user", "display_name": "Staff", "is_active": True}
    calls = []
    monkeypatch.setattr(team_ingress, "is_database_configured", lambda: True)
    monkeypatch.setattr(
        team_ingress, "resolve_user",
        lambda platform, user_id: calls.append((platform, user_id)) or expected,
    )
    team_ingress.invalidate_authorization_cache()
    first = team_ingress.authorize_platform_user("telegram", "123456")
    second = team_ingress.authorize_platform_user("telegram", "123456")
    assert first == second == expected
    assert calls == [("telegram", "123456")]

    team_ingress.invalidate_authorization_cache()
    team_ingress.authorize_platform_user("telegram", "123456")
    assert calls == [("telegram", "123456"), ("telegram", "123456")]


def test_authorization_returns_active_user(monkeypatch):
    expected = {"id": 7, "role": "user", "display_name": "Staff", "is_active": True}
    monkeypatch.setattr(team_ingress, "is_database_configured", lambda: True)
    monkeypatch.setattr(team_ingress, "resolve_user", lambda *args: expected)
    actual = team_ingress.authorize_telegram_update({
        "message": {
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
        }
    })
    assert actual == expected



@pytest.mark.parametrize(
    "update",
    [
        {
            "type": "message_new",
            "object": {"message": {"from_id": 123456, "peer_id": 123456, "text": "hi"}},
        },
        {
            "type": "message_new",
            "object": {"from_id": 123456, "peer_id": 123456, "text": "hi"},
        },
        {
            "type": "message_event",
            "object": {"user_id": 123456, "peer_id": 123456, "payload": {"action": "menu"}},
        },
    ],
)
def test_vk_private_actor_extracts_direct_message_and_callback(update):
    assert team_ingress.vk_private_actor(update) == "123456"


@pytest.mark.parametrize(
    "update",
    [
        {
            "type": "message_new",
            "object": {"message": {"from_id": 123456, "peer_id": 2000000001}},
        },
        {
            "type": "message_event",
            "object": {"user_id": 123456, "peer_id": 2000000001},
        },
        {"type": "wall_post_new", "object": {"id": 123456}},
        {"type": "message_new", "object": {"message": {"from_id": -123, "peer_id": -123}}},
    ],
)
def test_vk_private_actor_rejects_group_system_and_community_events(update):
    assert team_ingress.vk_private_actor(update) is None


def test_vk_authorization_uses_platform_specific_numeric_identity(monkeypatch):
    expected = {"id": 8, "role": "user", "display_name": "VK Staff", "is_active": True}
    monkeypatch.setattr(team_ingress, "is_database_configured", lambda: True)
    calls = []
    monkeypatch.setattr(
        team_ingress, "resolve_user",
        lambda platform, user_id: calls.append((platform, user_id)) or expected,
    )
    actual = team_ingress.authorize_vk_update({
        "type": "message_new",
        "object": {"message": {"from_id": 7654321, "peer_id": 7654321}},
    })
    assert actual == expected
    assert calls == [("vk", "7654321")]

 
@pytest.mark.parametrize("secret", ["", "bad secret", "contains.dot", "x" * 257])
def test_telegram_webhook_secret_rejects_missing_or_invalid_configuration(monkeypatch, secret):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", secret)
    assert team_ingress.telegram_webhook_secret_configured() is False
    assert team_ingress.verify_telegram_webhook_secret(secret) is False


def test_telegram_webhook_secret_accepts_valid_telegram_secret(monkeypatch):
    secret = "team_webhook-secret_2026"
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", secret)
    assert team_ingress.telegram_webhook_secret_configured() is True
    assert team_ingress.verify_telegram_webhook_secret(secret) is True
    assert team_ingress.verify_telegram_webhook_secret("wrong-secret") is False
    assert team_ingress.verify_telegram_webhook_secret("wrong-secret-é") is False
    assert team_ingress.verify_telegram_webhook_secret(None) is False
