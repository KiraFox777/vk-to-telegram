import pytest

import team_events


class FakeCursor:
    def __init__(self, returned=True, rowcount=1):
        self.returned = returned
        self.rowcount = rowcount
        self.query = ""
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params):
        self.query = query
        self.params = params

    def fetchone(self):
        return (self.params[1], self.params[3]) if self.returned else None


class FakeTransaction:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def transaction(self):
        return FakeTransaction()

    def cursor(self):
        return self._cursor


def _disable_heartbeat(monkeypatch):
    monkeypatch.setattr(team_events, "_start_heartbeat", lambda *args: None)


def test_claim_incoming_event_uses_atomic_insert_stale_recovery_and_claim_token(monkeypatch):
    cursor = FakeCursor(returned=True)
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    _disable_heartbeat(monkeypatch)

    assert team_events.claim_incoming_event("vk", "event-1", 12345) is True
    assert "ON CONFLICT (platform, event_key) DO UPDATE" in cursor.query
    assert "INTERVAL '5 minutes'" in cursor.query
    assert "claim_token = EXCLUDED.claim_token" in cursor.query
    assert "RETURNING event_key, claim_token" in cursor.query
    assert cursor.params[:3] == ("vk", "event-1", "12345")
    assert cursor.params[3]
    token = team_events._claim_tokens[("vk", "event-1")]
    assert team_events.claim_incoming_event("vk", "event-1", 12345) is False
    team_events._stop_heartbeat("vk", "event-1", token)


def test_claim_incoming_event_returns_false_for_duplicate(monkeypatch):
    cursor = FakeCursor(returned=False)
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    _disable_heartbeat(monkeypatch)

    assert team_events.claim_incoming_event("telegram", "42", "12345") is False



def test_ensure_incoming_event_claim_refreshes_current_local_token(monkeypatch):
    monkeypatch.setattr(
        team_events, "_claim_tokens", {("vk", "event-live"): "claim-token"}
    )
    renewed = []
    monkeypatch.setattr(
        team_events,
        "renew_incoming_event",
        lambda platform, event_key, token: renewed.append((platform, event_key, token)) or True,
    )

    assert team_events.ensure_incoming_event_claim("vk", "event-live") is True
    assert renewed == [("vk", "event-live", "claim-token")]


def test_ensure_incoming_event_claim_fails_closed_without_local_token(monkeypatch):
    monkeypatch.setattr(team_events, "_claim_tokens", {})
    monkeypatch.setattr(
        team_events,
        "renew_incoming_event",
        lambda *args: pytest.fail("must not renew without a local claim token"),
    )

    assert team_events.ensure_incoming_event_claim("telegram", "missing") is False


def test_renew_incoming_event_is_scoped_to_current_claim_token(monkeypatch):
    cursor = FakeCursor(rowcount=1)
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))

    assert team_events.renew_incoming_event("telegram", "42", "claim-uuid") is True
    assert "SET received_at = NOW()" in cursor.query
    assert "claim_token = %s::uuid" in cursor.query
    assert "outcome = 'processing'" in cursor.query
    assert cursor.params == ("telegram", "42", "claim-uuid")


def test_finish_incoming_event_persists_only_current_claim(monkeypatch):
    cursor = FakeCursor()
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    _disable_heartbeat(monkeypatch)

    assert team_events.claim_incoming_event("telegram", "finish-42", "12345") is True
    assert team_events.finish_incoming_event("telegram", "finish-42", "done") is True
    assert "processed_at = NOW(), outcome = %s" in cursor.query
    assert "claim_token = %s::uuid" in cursor.query
    assert cursor.params[0:3] == ("done", "telegram", "finish-42")
    assert cursor.params[3]


@pytest.mark.parametrize(
    "platform,event_key,sender",
    [
        ("email", "event-1", "123"),
        ("vk", "", "123"),
        ("vk", "event-1", "not-numeric"),
    ],
)
def test_claim_incoming_event_rejects_invalid_identity(platform, event_key, sender):
    with pytest.raises(ValueError):
        team_events.claim_incoming_event(platform, event_key, sender)


def test_finish_incoming_event_rejects_unknown_outcome():
    with pytest.raises(ValueError):
        team_events.finish_incoming_event("vk", "event-1", "retry")
