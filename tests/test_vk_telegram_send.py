import pytest

import vk_database


class TelegramResponse:
    def __init__(self, body=None, error=None):
        self.body = body
        self.error = error
        self.raise_for_status_called = False
        self.json_called = False

    def raise_for_status(self):
        self.raise_for_status_called = True
        if self.error:
            raise self.error

    def json(self):
        self.json_called = True
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


def test_telegram_send_can_require_successful_api_acknowledgement(monkeypatch):
    response = TelegramResponse({"ok": True, "result": {"message_id": 42}})
    calls = []

    monkeypatch.setattr(
        vk_database.requests,
        "post",
        lambda *args, **kwargs: calls.append((args, kwargs)) or response,
    )

    actual = vk_database._telegram_send(
        "test-token", "123", "notice", require_success=True,
    )

    assert actual is response
    assert response.raise_for_status_called is True
    assert response.json_called is True
    assert calls[0][1]["timeout"] == 30
    assert calls[0][1]["json"] == {"chat_id": "123", "text": "notice"}


def test_telegram_send_rejects_api_ok_false_when_success_is_required(monkeypatch):
    response = TelegramResponse({"ok": False, "description": "chat not found"})
    monkeypatch.setattr(vk_database.requests, "post", lambda *a, **k: response)

    with pytest.raises(RuntimeError, match="not acknowledged"):
        vk_database._telegram_send(
            "test-token", "123", "notice", require_success=True,
        )


def test_telegram_send_rejects_non_success_http_status(monkeypatch):
    from requests import HTTPError

    response = TelegramResponse(
        {"ok": False},
        error=HTTPError("server error"),
    )
    monkeypatch.setattr(vk_database.requests, "post", lambda *a, **k: response)

    with pytest.raises(HTTPError):
        vk_database._telegram_send(
            "test-token", "123", "notice", require_success=True,
        )

    assert response.json_called is False


def test_telegram_send_preserves_legacy_response_mode(monkeypatch):
    response = TelegramResponse({"ok": False})
    monkeypatch.setattr(vk_database.requests, "post", lambda *a, **k: response)

    actual = vk_database._telegram_send("test-token", "123", "notice")

    assert actual is response
    assert response.raise_for_status_called is False
    assert response.json_called is False


def test_telegram_send_propagates_ambiguous_network_failure(monkeypatch):
    def fail(*_args, **_kwargs):
        raise TimeoutError("network timeout")

    monkeypatch.setattr(vk_database.requests, "post", fail)

    with pytest.raises(TimeoutError):
        vk_database._telegram_send(
            "test-token", "123", "notice", require_success=True,
        )
