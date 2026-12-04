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



def test_send_message_includes_uploaded_photo_attachments(monkeypatch):
    monkeypatch.setenv("VK_TOKEN", "test-token")
    captured = {}
    class Response:
        def raise_for_status(self):
            return None
        def json(self):
            return {"response": 99}
    monkeypatch.setattr(
        vk.requests, "post",
        lambda url, *, data, timeout: captured.update(url=url, data=data) or Response(),
    )
    vk.send_message(123456, "Объявление", attachments=["photo-1_2", "photo-3_4"], random_id=10)
    assert captured["data"]["attachment"] == "photo-1_2,photo-3_4"


def test_upload_message_photos_uses_vk_upload_and_save_flow(monkeypatch):
    monkeypatch.setenv("VK_ACCESS_TOKEN", "test-token")
    calls = []
    class Response:
        def __init__(self, body):
            self.body = body
        def raise_for_status(self):
            return None
        def json(self):
            return self.body

    def fake_get(url, *, params, timeout):
        calls.append(("get", url, params))
        return Response({"response": {"upload_url": "https://upload.vk.test/photo"}})

    def fake_post(url, **kwargs):
        calls.append(("post", url, kwargs))
        if url == "https://upload.vk.test/photo":
            return Response({"server": 1, "photo": "{}", "hash": "hash"})
        return Response({"response": [{"owner_id": -10, "id": 55}]})

    monkeypatch.setattr(vk.requests, "get", fake_get)
    monkeypatch.setattr(vk.requests, "post", fake_post)
    result = vk.upload_message_photos(123456, [b"jpeg"])

    assert result == ["photo-10_55"]
    assert calls[0][0] == "get"
    assert calls[1][0] == "post"
    assert calls[2][1].endswith("/photos.saveMessagesPhoto")


def test_answer_message_event_uses_vk_callback_api(monkeypatch):
    monkeypatch.setenv("VK_ACCESS_TOKEN", "test-token")
    captured = {}

    class Response:
        def raise_for_status(self):
            return None
        def json(self):
            return {"response": 1}

    def fake_post(url, *, data, timeout):
        captured.update(url=url, data=data, timeout=timeout)
        return Response()

    monkeypatch.setattr(vk.requests, "post", fake_post)
    assert vk.answer_message_event("event-1", 123, 123, "Профиль") == 1
    assert captured["url"].endswith("/messages.sendMessageEventAnswer")
    assert captured["data"]["event_id"] == "event-1"
    assert captured["data"]["user_id"] == 123
    assert captured["data"]["peer_id"] == 123
    assert json.loads(captured["data"]["event_data"]) == {
        "type": "show_snackbar",
        "text": "Профиль",
    }
