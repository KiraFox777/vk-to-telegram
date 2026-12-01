import pytest
import base64

import team_worker_api as api


def _stub_telegram_draft_storage(monkeypatch):
    monkeypatch.setattr(api, "create_or_update_listing_draft", lambda **kwargs: "12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr(api, "set_listing_draft_media_messages", lambda *a, **k: True)
    monkeypatch.setattr(api, "set_listing_draft_telegram_file_ids", lambda *a, **k: True)
    monkeypatch.setattr(api, "set_listing_draft_media_metadata", lambda *a, **k: True)
    monkeypatch.setattr(api, "set_listing_draft_control_message", lambda *a, **k: True)


def test_telegram_delivery_sends_single_photo(monkeypatch):
    _stub_telegram_draft_storage(monkeypatch)
    calls = []
    class Response:
        ok = True
        status_code = 200
        def json(self):
            return {"ok": True, "result": {"message_id": 100, "photo": [{"file_id": "photo-file"}]}}

    monkeypatch.setenv("TG_BOT_TOKEN", "token")
    monkeypatch.setattr(api.requests, "post", lambda *a, **kw: calls.append((a, kw)) or Response())
    job = {"id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "user_id": 7, "destination_platform": "telegram", "destination_peer_id": "123"}
    result = {"title": "Flat", "photos": [base64.b64encode(b"jpeg").decode("ascii")]}

    api._deliver(job, result)

    assert calls[0][0][0].endswith("/sendPhoto")
    assert calls[0][1]["data"]["chat_id"] == "123"
    assert calls[0][1]["files"]["photo"][1] == b"jpeg"


def test_telegram_delivery_sends_media_group(monkeypatch):
    _stub_telegram_draft_storage(monkeypatch)
    calls = []
    class Response:
        ok = True
        status_code = 200
        def json(self):
            return {"ok": True, "result": {"message_id": 100, "photo": [{"file_id": "photo-file"}]}}

    monkeypatch.setenv("TG_BOT_TOKEN", "token")
    def fake_post(url, **kwargs):
        calls.append(((url,), kwargs))
        if url.endswith("/sendMediaGroup"):
            return type("GroupResponse", (), {
                "ok": True, "json": lambda self: {"ok": True, "result": [
                    {"message_id": 100, "photo": [{"file_id": "photo-one"}]},
                    {"message_id": 101, "photo": [{"file_id": "photo-two"}]},
                ]},
            })()
        return Response()
    monkeypatch.setattr(api.requests, "post", fake_post)
    job = {"id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "user_id": 7, "destination_platform": "telegram", "destination_peer_id": "123"}
    photos = [base64.b64encode(b"one").decode(), base64.b64encode(b"two").decode()]
    api._deliver(job, {"title": "Flat", "photos": photos})

    assert calls[0][0][0].endswith("/sendMediaGroup")
    assert len(calls[0][1]["files"]) == 2
    assert calls[1][0][0].endswith("/sendMessage")


def test_vk_delivery_uploads_photos_then_sends_attachments(monkeypatch):
    calls = []
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv("RENDER_SERVICE_ID", raising=False)
    monkeypatch.delenv("WORKER_ENVIRONMENT", raising=False)
    monkeypatch.delenv("WORKER_VK_ACTIONS_ENABLED", raising=False)
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-d90ja4btqb8s73ft58a0")
    monkeypatch.setattr(api, "upload_vk_message_photos", lambda peer, photos: calls.append(("upload", peer, photos)) or ["photo1_2"])
    monkeypatch.setattr(api, "send_vk_message", lambda peer, text, **kwargs: calls.append(("send", peer, kwargs)))
    job = {"destination_platform": "vk", "destination_peer_id": "7654321"}
    photo = base64.b64encode(b"jpeg").decode()

    api._deliver(job, {"title": "Flat", "photos": [photo]})

    assert calls[0] == ("upload", "7654321", [b"jpeg"])
    assert calls[1][0:2] == ("send", "7654321")
    assert calls[1][2]["attachments"] == ["photo1_2"]


@pytest.mark.parametrize(
    ("environment", "flag"),
    [
        ("staging", "true"),
        ("unknown", "true"),
        (None, "true"),
        ("production", "false"),
    ],
)
def test_vk_delivery_fails_closed_before_api_calls(monkeypatch, environment, flag):
    calls = []
    for key in ("RENDER", "RENDER_SERVICE_ID", "WORKER_ENVIRONMENT"):
        monkeypatch.delenv(key, raising=False)
    if environment is not None:
        monkeypatch.setenv("WORKER_ENVIRONMENT", environment)
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", flag)
    monkeypatch.setattr(
        api, "upload_vk_message_photos",
        lambda *args: calls.append(("upload", args)),
    )
    monkeypatch.setattr(
        api, "send_vk_message",
        lambda *args, **kwargs: calls.append(("send", args, kwargs)),
    )

    job = {"destination_platform": "vk", "destination_peer_id": "7654321"}
    photo = base64.b64encode(b"jpeg").decode("ascii")
    with pytest.raises(api._DeliveryBlocked):
        api._deliver(job, {"title": "Flat", "photos": [photo]})

    assert calls == []


def test_telegram_media_connect_timeout_falls_back_to_text_once(monkeypatch):
    _stub_telegram_draft_storage(monkeypatch)
    calls = []
    class Accepted:
        ok = True
        status_code = 200
        def json(self):
            return {"ok": True, "result": {"message_id": 100}}

    monkeypatch.setenv("TG_BOT_TOKEN", "token")
    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith("/sendPhoto"):
            raise api.requests.exceptions.ConnectTimeout("not connected")
        return Accepted()
    monkeypatch.setattr(api.requests, "post", fake_post)
    job = {"id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "user_id": 7, "destination_platform": "telegram", "destination_peer_id": "123"}
    photo = base64.b64encode(b"jpeg").decode("ascii")

    api._deliver(job, {"title": "Flat", "photos": [photo]})

    assert len(calls) == 2
    assert calls[0][0].endswith("/sendPhoto")
    assert calls[1][0].endswith("/sendMessage")
    keyboard = calls[1][1]["json"]["reply_markup"]["inline_keyboard"]
    assert [button["text"] for row in keyboard for button in row] == [
        "📤 Опубликовать", "✏️ Редактировать", "➕ Добавить объект",
    ]


def test_telegram_media_read_timeout_is_unknown_and_never_falls_back(monkeypatch):
    _stub_telegram_draft_storage(monkeypatch)
    calls = []
    monkeypatch.setenv("TG_BOT_TOKEN", "token")
    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        raise api.requests.exceptions.ReadTimeout("response lost")
    monkeypatch.setattr(api.requests, "post", fake_post)
    job = {"id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "user_id": 7, "destination_platform": "telegram", "destination_peer_id": "123"}
    photo = base64.b64encode(b"jpeg").decode("ascii")

    with pytest.raises(api._DeliveryOutcomeUnknown):
        api._deliver(job, {"title": "Flat", "photos": [photo]})

    assert len(calls) == 1
    assert calls[0][0].endswith("/sendPhoto")


def test_telegram_confirmed_media_rejection_falls_back_once(monkeypatch):
    _stub_telegram_draft_storage(monkeypatch)
    calls = []
    class Rejected:
        ok = False
        status_code = 400
        def json(self):
            return {"ok": False, "description": "rejected"}
    class Accepted:
        ok = True
        status_code = 200
        def json(self):
            return {"ok": True, "result": {"message_id": 100, "photo": [{"file_id": "photo-file"}]}}

    monkeypatch.setenv("TG_BOT_TOKEN", "token")
    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return Rejected() if url.endswith("/sendPhoto") else Accepted()
    monkeypatch.setattr(api.requests, "post", fake_post)
    job = {"id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "user_id": 7, "destination_platform": "telegram", "destination_peer_id": "123"}
    photo = base64.b64encode(b"jpeg").decode("ascii")

    api._deliver(job, {"title": "Flat", "photos": [photo]})

    assert len(calls) == 2
    assert calls[0][0].endswith("/sendPhoto")
    assert calls[1][0].endswith("/sendMessage")
    keyboard = calls[1][1]["json"]["reply_markup"]["inline_keyboard"]
    assert [button["text"] for row in keyboard for button in row] == [
        "📤 Опубликовать", "✏️ Редактировать", "➕ Добавить объект",
    ]
