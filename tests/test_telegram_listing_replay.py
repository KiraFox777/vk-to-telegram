"""Offline Telegram webhook replays through the real team enqueue path."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Barrier, Lock
from types import SimpleNamespace

import pytest

import app
import team_jobs


@pytest.fixture(params=["https://www.avito.ru/item/123", "https://www.cian.ru/rent/flat/123/"])
def listing(request, monkeypatch):
    url = request.param
    jobs, sent = {}, []
    lock = Lock()
    scenario = SimpleNamespace(jobs=jobs, sent=sent, barrier=None, fault=None)

    class Cursor:
        def execute(self, query, params):
            if "INSERT INTO jobs" in query:
                assert "ON CONFLICT" in query and "DO NOTHING" in query
                if scenario.barrier:
                    scenario.barrier.wait(timeout=5)
                if scenario.fault == "before":
                    raise RuntimeError("insert failed")
                key = (params[2], params[7])
                with lock:
                    self.row = None if key in jobs else (params[0],)
                    jobs.setdefault(key, params[0])
            else:
                assert "SELECT id FROM jobs" in query
                self.row = (jobs[params],)

        def fetchone(self):
            return self.row

    class Connection:
        def transaction(self):
            return nullcontext()

        def cursor(self):
            return nullcontext(Cursor())

        def close(self):
            if scenario.fault == "after":
                raise RuntimeError("lost database reply after commit")

    def send(endpoint, **kwargs):
        assert endpoint.endswith("/sendMessage")
        assert kwargs["allow_redirects"] is False
        sent.append(kwargs["json"]["text"])
        if scenario.fault == "timeout":
            raise app.requests.exceptions.ReadTimeout()
        return SimpleNamespace(status_code=200, ok=True, json=lambda: {"ok": True})

    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setattr(team_jobs, "connect", Connection)
    monkeypatch.setattr(app, "telegram_webhook_secret_configured", lambda: True)
    monkeypatch.setattr(app, "verify_telegram_webhook_secret", lambda value: True)
    monkeypatch.setattr(app, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app, "authorize_telegram_update", lambda update: {"id": 8, "is_active": True, "role": "user"})
    monkeypatch.setattr(app, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app, "handle_vk_message", lambda *args: None)
    monkeypatch.setattr(app, "resolve_url", lambda value: url)
    monkeypatch.setattr(app, "get_previous_success", lambda value: "seen")
    monkeypatch.setattr(app, "format_previous_notice", lambda value: "previous")
    monkeypatch.setattr(app.requests, "post", send)

    def post(update_id=555, chat_id=123456):
        event = {
            "update_id": update_id,
            "message": {
                "message_id": 88, "from": {"id": chat_id},
                "chat": {"id": chat_id, "type": "private"}, "text": url,
            },
        }
        return app.app.test_client().post("/telegram", json=event).status_code

    scenario.post = post
    source = "Avito" if "avito.ru" in url else "Циан"
    scenario.expected = ["previous", f"Объявление {source} принято в обработку."]
    return scenario


def test_replay_and_new_event_same_url(listing):
    assert [listing.post(i) for i in (555, 555, 556)] == [200, 200, 200]
    assert len(listing.jobs) == 2
    assert listing.sent == listing.expected * 2


def test_duplicate_concurrent_requests(listing):
    listing.barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(listing.post, [555, 555])) == [200, 200]
    assert len(listing.jobs) == 1
    assert listing.sent == listing.expected


@pytest.mark.parametrize("fault", ["before", "after", "timeout"])
def test_enqueue_or_send_uncertainty(listing, fault):
    listing.fault = fault
    assert listing.post() == (200 if fault == "timeout" else 503)
    assert listing.sent == (listing.expected if fault == "timeout" else [])
    listing.fault = None
    assert listing.post() == 200
    assert len(listing.jobs) == 1
    assert listing.sent == ([] if fault == "after" else listing.expected)


def test_same_message_id_in_different_chats(listing):
    assert [listing.post(None, chat) for chat in (111, 111, 222)] == [200, 200, 200]
    assert len(listing.jobs) == 2
    assert listing.sent == listing.expected * 2


@pytest.mark.parametrize("with_error", [False, True])
def test_missing_history_does_not_block_acceptance(listing, monkeypatch, with_error):
    def history(url):
        if with_error:
            raise RuntimeError("history unavailable")
        return None

    monkeypatch.setattr(app, "get_previous_success", history)
    monkeypatch.setattr(app, "format_previous_notice", lambda value: "")
    assert [listing.post(), listing.post()] == [200, 200]
    assert len(listing.jobs) == 1
    assert listing.sent == listing.expected[1:]
