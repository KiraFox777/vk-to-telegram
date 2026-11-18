import json

import pytest

import team_vk_adapter as vk


def test_build_native_keyboard_with_callback_payload():
    button = vk.callback_button("Открыть", {"action": "open", "draft": "abc"}, color="positive")
    keyboard = vk.build_keyboard([[button]], one_time=False)

    assert keyboard["one_time"] is False
    assert keyboard["inline"] is False
    assert json.loads(keyboard["buttons"][0][0]["action"]["payload"]) == {
        "action": "open",
        "draft": "abc",
    }


def test_keyboard_rejects_oversized_callback_payload():
    with pytest.raises(ValueError, match="255"):
        vk.callback_button("Большая кнопка", {"data": "x" * 300})


def test_keyboard_rejects_unsupported_color():
    with pytest.raises(ValueError, match="color"):
        vk.text_button("Кнопка", {"action": "noop"}, color="blue")


def test_keyboard_rejects_invalid_row_shape():
    with pytest.raises(ValueError, match="row"):
        vk.build_keyboard([[]])


def test_send_message_uses_env_token_and_private_peer(monkeypatch):
    monkeypatch.setenv("VK_ACCESS_TOKEN", "test-token")
    captured = {}

    class Response:
        ok = True

        def raise_for_status(self):
            return None

        def json(self):
            return {"response": 12345}

    def fake_post(url, *, data, timeout):
        captured.update(url=url, data=data, timeout=timeout)
        return Response()

    monkeypatch.setattr(vk.requests, "post", fake_post)
    result = vk.send_message(
        123456,
        "Готово",
        keyboard=vk.build_keyboard([[vk.text_button("Меню", {"action": "menu"})]]),
        random_id=77,
    )

    assert result == 12345
    assert captured["url"] == vk.VK_MESSAGES_SEND_URL
    assert captured["data"]["peer_id"] == 123456
    assert captured["data"]["random_id"] == 77
    assert captured["data"]["access_token"] == "test-token"
    assert json.loads(captured["data"]["keyboard"])["buttons"]


def test_send_message_rejects_vk_api_error(monkeypatch):
    monkeypatch.setenv("VK_TOKEN", "test-token")

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"error": {"error_msg": "Access denied"}}

    monkeypatch.setattr(vk.requests, "post", lambda *args, **kwargs: Response())
    with pytest.raises(vk.VKDeliveryError, match="Access denied"):
        vk.send_message(123456, "Тест")


def test_send_message_requires_token_and_positive_numeric_peer(monkeypatch):
    monkeypatch.delenv("VK_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("VK_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="not configured"):
        vk.send_message(123456, "Тест")

    monkeypatch.setenv("VK_TOKEN", "test-token")
    with pytest.raises(ValueError, match="positive numeric"):
        vk.send_message(-123456, "Тест")
