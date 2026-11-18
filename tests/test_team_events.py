import pytest

import team_events


class FakeCursor:
    def __init__(self, returned=True):
        self.returned = returned
        self.rowcount = 1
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
        return (self.params[1],) if self.returned else None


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


def test_claim_incoming_event_uses_atomic_insert_and_stale_claim_recovery(monkeypatch):
    cursor = FakeCursor(returned=True)
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))

    assert team_events.claim_incoming_event("vk", "event-1", 12345) is True
    assert "ON CONFLICT (platform, event_key) DO UPDATE" in cursor.query
    assert "INTERVAL '5 minutes'" in cursor.query
    assert cursor.params == ("vk", "event-1", "12345")


def test_claim_incoming_event_returns_false_for_duplicate(monkeypatch):
    cursor = FakeCursor(returned=False)
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))

    assert team_events.claim_incoming_event("telegram", "42", "12345") is False


def test_finish_incoming_event_persists_terminal_outcome(monkeypatch):
    cursor = FakeCursor()
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))

    assert team_events.finish_incoming_event("telegram", "42", "done") is True
    assert "processed_at = NOW(), outcome = %s" in cursor.query
    assert cursor.params == ("done", "telegram", "42")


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
