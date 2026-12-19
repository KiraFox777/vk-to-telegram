import pytest

import team_events


class FakeCursor:
    def __init__(self, returned=True, rowcount=1, expired_token=None, expired_row=False, existing_outcome="done"):
        self.returned = returned and rowcount != 0
        self.rowcount = rowcount
        self.expired_token = expired_token
        self.expired_row = expired_row
        self.existing_outcome = existing_outcome
        self.query = ""
        self.params = None
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params):
        self.query = query
        self.params = params
        self.queries.append((query, params))
        if "SET outcome = 'unknown'" in query:
            self.rowcount = 1 if self.expired_row or self.expired_token is not None else 0
        elif "received_at <= clock_timestamp()" in query:
            self.rowcount = 0
        elif (
            "SET received_at = clock_timestamp()" in query
            or "SET outcome = 'sending'" in query
            or "SET processed_at = NOW(), outcome = %s" in query
        ):
            self.rowcount = 1 if self.returned else 0

    def fetchone(self):
        if "SELECT outcome FROM incoming_events" in self.query:
            return (self.existing_outcome,)
        if "SELECT claim_token" in self.query:
            return (self.expired_token,) if self.expired_row or self.expired_token is not None else None
        if "RETURNING event_key, claim_token" in self.query:
            return (self.params[1], self.params[3]) if self.returned else None
        if "RETURNING event_key" in self.query:
            return (self.params[1],) if self.rowcount == 1 else None
        return None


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
    insert_query = next(query for query, _ in cursor.queries if "INSERT INTO incoming_events" in query)
    insert_params = next(params for query, params in cursor.queries if "INSERT INTO incoming_events" in query)
    assert "ON CONFLICT (platform, event_key) DO UPDATE" in insert_query
    assert "INTERVAL '1 second'" in insert_query
    assert insert_params[-1] == team_events.EVENT_LEASE_SECONDS
    assert "claim_token = EXCLUDED.claim_token" in insert_query
    assert "RETURNING event_key, claim_token" in insert_query
    assert insert_params[:3] == ("vk", "event-1", "12345")
    assert insert_params[3]
    token = team_events._claim_tokens[("vk", "event-1")]
    assert team_events.claim_incoming_event("vk", "event-1", 12345) is None
    team_events._stop_heartbeat("vk", "event-1", token)


def test_claim_incoming_event_returns_false_for_duplicate(monkeypatch):
    cursor = FakeCursor(returned=False)
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    _disable_heartbeat(monkeypatch)

    assert team_events.claim_incoming_event("telegram", "42", "12345") is False
    insert_query = next(query for query, _ in cursor.queries if "INSERT INTO incoming_events" in query)
    assert "incoming_events.outcome = 'error'" in insert_query
    assert "incoming_events.outcome = 'processing'" in insert_query
    assert "outcome = 'sending'" not in insert_query
    assert "outcome = 'unknown'" not in insert_query
    assert any("SELECT outcome FROM incoming_events" in query for query, _ in cursor.queries)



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
    assert "SET received_at = clock_timestamp()" in cursor.query
    assert "claim_token = %s::uuid" in cursor.query
    assert "outcome IN ('processing', 'sending')" in cursor.query
    assert "claim_token = %s::uuid" in cursor.query
    assert cursor.params == ("telegram", "42", "claim-uuid", team_events.EVENT_LEASE_SECONDS)


def test_expired_sending_is_quarantined_with_its_exact_token_before_duplicate_claim(monkeypatch):
    cursor = FakeCursor(returned=False, expired_token="expired-token")
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    _disable_heartbeat(monkeypatch)

    assert team_events.claim_incoming_event("vk", "expired-send", 12345) is False
    quarantine = next(query for query, _ in cursor.queries if "SET outcome = 'unknown'" in query)
    params = next(params for query, params in cursor.queries if "SET outcome = 'unknown'" in query)
    assert "claim_token IS NOT DISTINCT FROM %s::uuid" in quarantine
    assert "outcome = 'sending'" in quarantine
    assert params == ("vk", "expired-send", "expired-token", team_events.EVENT_LEASE_SECONDS)


def test_expired_legacy_sending_without_claim_token_is_quarantined(monkeypatch):
    cursor = FakeCursor(returned=False, expired_row=True)
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    _disable_heartbeat(monkeypatch)

    assert team_events.claim_incoming_event("vk", "legacy-expired-send", 12345) is False
    quarantine = next(query for query, _ in cursor.queries if "SET outcome = 'unknown'" in query)
    params = next(params for query, params in cursor.queries if "SET outcome = 'unknown'" in query)
    assert "claim_token IS NOT DISTINCT FROM %s::uuid" in quarantine
    assert "outcome = 'sending'" in quarantine
    assert params == ("vk", "legacy-expired-send", None, team_events.EVENT_LEASE_SECONDS)


def test_fresh_sending_is_not_claimed_by_a_duplicate_webhook(monkeypatch):
    cursor = FakeCursor(returned=True)
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    _disable_heartbeat(monkeypatch)

    assert team_events.claim_incoming_event("vk", "fresh-send", 12345) is True
    assert team_events.begin_incoming_event_sending("vk", "fresh-send") is True
    team_events._drop_local_claim("vk", "fresh-send", team_events._claim_tokens[("vk", "fresh-send")])
    cursor.returned = False  # represents a second process with no local token

    assert team_events.claim_incoming_event("vk", "fresh-send", 12345) is False
    insert_query = next(query for query, _ in cursor.queries if "INSERT INTO incoming_events" in query)
    assert "incoming_events.outcome = 'error'" in insert_query
    assert "incoming_events.outcome = 'processing'" in insert_query
    assert "incoming_events.outcome = 'sending'" not in insert_query
    assert "incoming_events.outcome = 'unknown'" not in insert_query
    assert any("SELECT outcome FROM incoming_events" in query for query, _ in cursor.queries)


def test_finish_incoming_event_persists_only_current_claim(monkeypatch):
    cursor = FakeCursor()
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    _disable_heartbeat(monkeypatch)

    assert team_events.claim_incoming_event("telegram", "finish-42", "12345") is True
    assert team_events.begin_incoming_event_sending("telegram", "finish-42") is True
    assert team_events.finish_incoming_event("telegram", "finish-42", "done") is True
    assert "processed_at = NOW(), outcome = %s" in cursor.query
    assert "claim_token = %s::uuid" in cursor.query
    assert "outcome = %s" in cursor.query
    assert cursor.params[0:3] == ("done", "telegram", "finish-42")
    assert cursor.params[3]


@pytest.mark.parametrize("stage", ["processing", "sending"])
def test_definitive_pre_delivery_or_rejection_error_finishes_active_claim(monkeypatch, stage):
    cursor = FakeCursor()
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    _disable_heartbeat(monkeypatch)

    assert team_events.claim_incoming_event("telegram", f"parse-error-{stage}", "12345") is True
    if stage == "sending":
        assert team_events.begin_incoming_event_sending("telegram", f"parse-error-{stage}") is True
    assert team_events.finish_incoming_event("telegram", f"parse-error-{stage}", "error") is True
    assert "outcome IN ('processing', 'sending')" in cursor.query
    assert cursor.params[0] == "error"
    assert cursor.params[4] == team_events.EVENT_LEASE_SECONDS


def test_unknown_finishes_only_sending_claim(monkeypatch):
    cursor = FakeCursor()
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    _disable_heartbeat(monkeypatch)

    assert team_events.claim_incoming_event("vk", "unknown-send", "12345") is True
    assert team_events.begin_incoming_event_sending("vk", "unknown-send") is True
    assert team_events.finish_incoming_event("vk", "unknown-send", "unknown") is True
    assert cursor.params[0] == "unknown"
    assert "outcome = 'sending'" in cursor.query
    assert cursor.params[-1] == team_events.EVENT_LEASE_SECONDS


def test_begin_sending_requires_current_claim_token_and_processing_state(monkeypatch):
    cursor = FakeCursor(returned=True)
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    monkeypatch.setattr(team_events, "_claim_tokens", {("vk", "send-1"): "token-current"})

    assert team_events.begin_incoming_event_sending("vk", "send-1") is True
    assert "claim_token = %s::uuid" in cursor.query
    assert "outcome = 'processing'" in cursor.query
    assert cursor.params == ("vk", "send-1", "token-current", team_events.EVENT_LEASE_SECONDS)


def test_begin_sending_fails_closed_for_stale_local_token(monkeypatch):
    cursor = FakeCursor(returned=False)
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    key = ("vk", "send-stale")
    monkeypatch.setattr(team_events, "_claim_tokens", {key: "old-token"})
    monkeypatch.setattr(team_events, "_heartbeat_threads", {})

    assert team_events.begin_incoming_event_sending(*key) is False
    assert "claim_token = %s::uuid" in cursor.query
    assert "outcome = 'processing'" in cursor.query
    assert key not in team_events._claim_tokens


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

class _SequencedStop:
    def __init__(self, results):
        self.results = iter(results)
        self.set_called = False

    def set(self):
        self.set_called = True

    def wait(self, _timeout):
        if self.set_called:
            return True
        return next(self.results)


def test_heartbeat_loop_renews_claim_until_stop(monkeypatch):
    calls = []
    monkeypatch.setattr(
        team_events, "renew_incoming_event",
        lambda platform, event_key, token: calls.append((platform, event_key, token)) or True,
    )
    stop = _SequencedStop([False, True])

    team_events._heartbeat_loop("vk", "event-live", "token-1", stop)

    assert calls == [("vk", "event-live", "token-1")]


def test_heartbeat_loop_drops_local_claim_when_ownership_is_lost(monkeypatch):
    dropped = []
    monkeypatch.setattr(team_events, "renew_incoming_event", lambda *args: False)
    monkeypatch.setattr(
        team_events, "_drop_local_claim",
        lambda platform, event_key, token: dropped.append((platform, event_key, token)),
    )
    stop = _SequencedStop([False])

    team_events._heartbeat_loop("telegram", "event-stale", "token-old", stop)

    assert dropped == [("telegram", "event-stale", "token-old")]
    assert stop.set_called is True


def test_heartbeat_loop_retries_after_transient_database_error(monkeypatch):
    calls = []
    dropped = []
    def renew(*args):
        calls.append(args)
        if len(calls) == 1:
            raise RuntimeError("temporary database error")
        return False

    monkeypatch.setattr(team_events, "renew_incoming_event", renew)
    monkeypatch.setattr(
        team_events, "_drop_local_claim",
        lambda *args: dropped.append(args),
    )
    stop = _SequencedStop([False, False])

    team_events._heartbeat_loop("vk", "event-retry", "token-2", stop)

    assert calls == [
        ("vk", "event-retry", "token-2"),
        ("vk", "event-retry", "token-2"),
    ]
    assert dropped == [("vk", "event-retry", "token-2")]
    assert stop.set_called is True


def test_start_heartbeat_starts_daemon_thread_and_registers_claim(monkeypatch):
    started = []
    class FakeThread:
        def __init__(self, *, target, args, name, daemon):
            self.target = target
            self.args = args
            self.name = name
            self.daemon = daemon
            self.started = False

        def start(self):
            self.started = True
            started.append(self)

        def is_alive(self):
            return self.started

        def join(self, timeout=None):
            return None

    monkeypatch.setattr(team_events.threading, "Thread", FakeThread)
    monkeypatch.setattr(team_events, "_heartbeat_threads", {})
    monkeypatch.setattr(team_events, "_claim_tokens", {})

    team_events._start_heartbeat("telegram", "event-thread", "token-3")

    assert len(started) == 1
    thread = started[0]
    assert thread.started is True
    assert thread.daemon is True
    assert thread.name == "incoming-event-heartbeat-telegram"
    assert thread.target is team_events._heartbeat_loop
    assert thread.args[:3] == ("telegram", "event-thread", "token-3")
    assert ("telegram", "event-thread") in team_events._heartbeat_threads
    team_events._stop_heartbeat("telegram", "event-thread", "token-3")

def test_ensure_claim_loss_clears_local_token_and_stops_heartbeat(monkeypatch):
    stop = team_events.threading.Event()
    thread = type("FakeThread", (), {"is_alive": lambda self: False})()
    key = ("vk", "lost-claim")
    token = "claim-token"
    monkeypatch.setattr(team_events, "_claim_tokens", {key: token})
    monkeypatch.setattr(team_events, "_heartbeat_threads", {key: (stop, thread, token)})
    monkeypatch.setattr(team_events, "renew_incoming_event", lambda *args: False)

    assert team_events.ensure_incoming_event_claim(*key) is False

    assert key not in team_events._claim_tokens
    assert key not in team_events._heartbeat_threads
    assert stop.is_set()


def test_finish_claim_loss_clears_local_heartbeat(monkeypatch):
    cursor = FakeCursor(rowcount=0)
    key = ("telegram", "already-reclaimed")
    token = "old-claim"
    stop = team_events.threading.Event()
    thread = type("FakeThread", (), {"is_alive": lambda self: False})()
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    monkeypatch.setattr(team_events, "_claim_tokens", {key: token})
    monkeypatch.setattr(team_events, "_heartbeat_threads", {key: (stop, thread, token)})

    assert team_events.finish_incoming_event(*key, "done") is False

    assert key not in team_events._claim_tokens
    assert key not in team_events._heartbeat_threads
    assert stop.is_set()


def test_start_heartbeat_start_failure_cleans_local_claim(monkeypatch):
    key = ("vk", "thread-start-failure")
    token = "claim-start-failure"
    monkeypatch.setattr(team_events, "_claim_tokens", {key: token})
    monkeypatch.setattr(team_events, "_heartbeat_threads", {})

    class BrokenThread:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
        def start(self):
            raise RuntimeError("thread could not start")
        def is_alive(self):
            return False

    monkeypatch.setattr(team_events.threading, "Thread", BrokenThread)

    with pytest.raises(RuntimeError, match="thread could not start"):
        team_events._start_heartbeat(*key, token)

    assert key not in team_events._claim_tokens
    assert key not in team_events._heartbeat_threads

def test_real_heartbeat_thread_renews_and_stops(monkeypatch):
    key = ("telegram", "real-thread")
    token = "real-thread-token"
    renewed_twice = team_events.threading.Event()
    calls = []

    def renew(platform, event_key, claim_token):
        calls.append((platform, event_key, claim_token))
        if len(calls) >= 2:
            renewed_twice.set()
        return True

    monkeypatch.setattr(team_events, "HEARTBEAT_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(team_events, "renew_incoming_event", renew)
    monkeypatch.setattr(team_events, "_claim_tokens", {key: token})
    monkeypatch.setattr(team_events, "_heartbeat_threads", {})

    team_events._start_heartbeat(*key, token)
    active = team_events._heartbeat_threads[key][1]
    try:
        assert renewed_twice.wait(1.0), "heartbeat thread did not renew twice"
    finally:
        team_events._stop_heartbeat(*key, token)

    assert len(calls) >= 2
    assert all(call == (*key, token) for call in calls)
    assert not active.is_alive()
    assert key not in team_events._heartbeat_threads
    assert key not in team_events._claim_tokens




def test_heartbeat_signals_claim_loss_to_handler(monkeypatch):
    stop = team_events.threading.Event()
    lost = team_events.threading.Event()
    monkeypatch.setattr(team_events, "HEARTBEAT_INTERVAL_SECONDS", 0)
    monkeypatch.setattr(team_events, "renew_incoming_event", lambda *args: False)
    key = ("vk", "lost-signal")
    token = "lost-signal-token"
    monkeypatch.setattr(team_events, "_claim_tokens", {key: token})
    monkeypatch.setattr(team_events, "_heartbeat_threads", {})

    team_events._heartbeat_loop(*key, token, stop, lost)

    assert lost.is_set()
    assert stop.is_set()
    assert key not in team_events._claim_tokens



def test_finishing_unknown_stops_the_active_heartbeat(monkeypatch):
    cursor = FakeCursor()
    key = ("vk", "unknown-stops-heartbeat")
    token = "unknown-terminal-token"
    stop = team_events.threading.Event()
    thread = type("FakeThread", (), {"is_alive": lambda self: False})()
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    monkeypatch.setattr(team_events, "_claim_tokens", {key: token})
    monkeypatch.setattr(team_events, "_heartbeat_threads", {key: (stop, thread, token)})

    assert team_events.finish_incoming_event(*key, "unknown") is True
    assert stop.is_set()
    assert key not in team_events._claim_tokens
    assert key not in team_events._heartbeat_threads


@pytest.mark.parametrize(
    "existing_outcome,expected",
    [("processing", None), ("sending", False), ("done", False), ("unknown", False)],
)
def test_duplicate_incoming_event_distinguishes_active_processing_from_other_states(
    monkeypatch, existing_outcome, expected
):
    cursor = FakeCursor(returned=False, existing_outcome=existing_outcome)
    monkeypatch.setattr(team_events, "connect", lambda: FakeConnection(cursor))
    _disable_heartbeat(monkeypatch)

    result = team_events.claim_incoming_event("telegram", "duplicate-state", "12345")

    assert result is expected
    assert any("SELECT outcome FROM incoming_events" in query for query, _ in cursor.queries)


def test_same_process_duplicate_claim_is_reported_as_active_processing(monkeypatch):
    key = ("telegram", "local-busy")
    monkeypatch.setattr(team_events, "_claim_tokens", {key: "owned-token"})
    assert team_events.claim_incoming_event(*key, "12345") is None
