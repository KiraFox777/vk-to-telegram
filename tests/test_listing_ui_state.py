import json
import time

import listing_ui_state as state


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.expiries = {}

    def set(self, key, value, ex=None):
        self.values[key] = value
        self.expiries[key] = ex
        return True

    def get(self, key):
        return self.values.get(key)

    def delete(self, key):
        existed = key in self.values
        self.values.pop(key, None)
        self.expiries.pop(key, None)
        return int(existed)

    def eval(self, script, numkeys, key, *args):
        session = json.loads(self.values[key])
        now, user_id, telegram_id, chat_id, message_id, callback_id, action, ttl = args
        if int(session.get("auth_until", 0)) < int(now):
            return ["expired"]
        if (
            (user_id and str(session.get("user_id")) != str(user_id))
            or str(session.get("telegram_user_id")) != str(telegram_id)
            or str(session.get("chat_id")) != str(chat_id)
            or str(session.get("control_message_id")) != str(message_id)
        ):
            return ["invalid"]
        if action == "back" and session.get("payload", {}).get("pending_edit") is not None:
            return ["requires_db"]
        if action == "photos_done" and session.get("payload", {}).get("pending_edit") is not None:
            return ["requires_db"]
        ids = session.get("processed_callback_ids", [])
        if callback_id in ids:
            return ["duplicate"]
        ids.append(callback_id)
        session["processed_callback_ids"] = ids[-100:]
        self.set(key, json.dumps(session), ex=ttl)
        return ["claimed", json.dumps(session)]


def setup_function():
    state.reset_client_for_tests()
    state._client = FakeRedis()


def teardown_function():
    state.reset_client_for_tests()


def enable(monkeypatch):
    monkeypatch.setenv("LISTING_UI_REDIS_ENABLED", "true")
    monkeypatch.setenv("REDIS_URL", "redis://test")


def warm(monkeypatch, payload=None):
    enable(monkeypatch)
    client = state._client
    assert state.warm_listing_ui_session(
        "draft-1", user_id=7, telegram_user_id=700,
        chat_id=700, control_message_id=99,
        payload=payload or {"title": "Test"},
        role="member", display_name="Test User",
    )
    return client


def test_warm_and_claim_navigation_without_database(monkeypatch):
    client = warm(monkeypatch)
    result = state.claim_cached_navigation(
        "draft-1", user_id=None, telegram_user_id=700,
        callback_id="cb-1", action="back", chat_id=700, message_id=99,
    )
    assert result["status"] == "claimed"
    assert result["actor"]["id"] == 7
    assert result["payload"]["title"] == "Test"
    assert client.expiries["kiraf:listing-ui:session:draft-1"] == 1800


def test_duplicate_callback_is_rejected_atomically(monkeypatch):
    warm(monkeypatch)
    kwargs = dict(
        draft_id="draft-1", user_id=None, telegram_user_id=700,
        callback_id="same", action="back", chat_id=700, message_id=99,
    )
    assert state.claim_cached_navigation(**kwargs)["status"] == "claimed"
    assert state.claim_cached_navigation(**kwargs)["status"] == "duplicate"


def test_wrong_telegram_user_or_control_message_is_rejected(monkeypatch):
    warm(monkeypatch)
    result = state.claim_cached_navigation(
        "draft-1", user_id=None, telegram_user_id=701,
        callback_id="cb-2", action="back", chat_id=700, message_id=99,
    )
    assert result["status"] == "invalid"


def test_back_with_pending_field_uses_database_fallback(monkeypatch):
    warm(monkeypatch, {"pending_edit": "price"})
    result = state.claim_cached_navigation(
        "draft-1", user_id=None, telegram_user_id=700,
        callback_id="cb-3", action="back", chat_id=700, message_id=99,
    )
    assert result["status"] == "requires_db"


def test_expired_authorization_lease_uses_database_fallback(monkeypatch):
    client = warm(monkeypatch)
    key = "kiraf:listing-ui:session:draft-1"
    session = json.loads(client.get(key))
    session["auth_until"] = int(time.time()) - 1
    client.set(key, json.dumps(session), ex=1800)
    result = state.claim_cached_navigation(
        "draft-1", user_id=None, telegram_user_id=700,
        callback_id="cb-4", action="back", chat_id=700, message_id=99,
    )
    assert result["status"] == "expired"


def test_group_chat_session_is_not_warmed(monkeypatch):
    enable(monkeypatch)
    assert not state.warm_listing_ui_session(
        "draft-2", user_id=7, telegram_user_id=700,
        chat_id=-100700, control_message_id=99, payload={},
    )
