import pytest\nimport base64

import team_worker_api as api


def test_telegram_delivery_sends_single_photo(monkeypatch):
    calls = []
    class Response:
        ok = True
        status_code = 200
        def json(self):
            return {"ok": True}

    monkeypatch.setenv("TG_BOT_TOKEN", "token")
    monkeypatch.setattr(api.requests, "post", lambda *a, **kw: calls.append((a, kw)) or Response())
    job = {"destination_platform": "telegram", "destination_peer_id": "123"}
    result = {"title": "Flat", "photos": [base64.b64encode(b"jpeg").decode("ascii")]}

    api._deliver(job, result)

    assert calls[0][0][0].endswith("/sendPhoto")
    assert calls[0][1]["data"]["chat_id"] == "123"
    assert calls[0][1]["files"]["photo"][1] == b"jpeg"


def test_telegram_delivery_sends_media_group(monkeypatch):
    calls = []
    class Response:
        ok = True
        status_code = 200
        def json(self):
            return {"ok": True}

    monkeypatch.setenv("TG_BOT_TOKEN", "token")
    monkeypatch.setattr(api.requests, "post", lambda *a, **kw: calls.append((a, kw)) or Response())
    job = {"destination_platform": "telegram", "destination_peer_id": "123"}
    photos = [base64.b64encode(b"one").decode(), base64.b64encode(b"two").decode()]
    api._deliver(job, {"title": "Flat", "photos": photos})

    assert calls[0][0][0].endswith("/sendMediaGroup")
    assert len(calls[0][1]["files"]) == 2


def test_vk_delivery_uploads_photos_then_sends_attachments(monkeypatch):
    calls = []
    monkeypatch.setattr(api, "upload_vk_message_photos", lambda peer, photos: calls.append(("upload", peer, photos)) or ["photo1_2"])
    monkeypatch.setattr(api, "send_vk_message", lambda peer, text, **kwargs: calls.append(("send", peer, kwargs)))
    job = {"destination_platform": "vk", "destination_peer_id": "7654321"}
    photo = base64.b64encode(b"jpeg").decode()

    api._deliver(job, {"title": "Flat", "photos": [photo]})

    assert calls[0] == ("upload", "7654321", [b"jpeg"])
    assert calls[1][0:2] == ("send", "7654321")
    assert calls[1][2]["attachments"] == ["photo1_2"]


def test_telegram_media_connect_timeout_falls_back_to_text_once(monkeypatch):
    calls = []
    class Accepted:
        ok = True
        status_code = 200
        def json(self):
            return {"ok": True}

    monkeypatch.setenv("TG_BOT_TOKEN", "token")
    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith("/sendPhoto"):
            raise api.requests.exceptions.ConnectTimeout("not connected")
        return Accepted()
    monkeypatch.setattr(api.requests, "post", fake_post)
    job = {"destination_platform": "telegram", "destination_peer_id": "123"}
    photo = base64.b64encode(b"jpeg").decode("ascii")

    api._deliver(job, {"title": "Flat", "photos": [photo]})

    assert len(calls) == 2
    assert calls[0][0].endswith("/sendPhoto")
    assert calls[1][0].endswith("/sendMessage")


def test_telegram_media_read_timeout_is_unknown_and_never_falls_back(monkeypatch):
    calls = []
    monkeypatch.setenv("TG_BOT_TOKEN", "token")
    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        raise api.requests.exceptions.ReadTimeout("response lost")
    monkeypatch.setattr(api.requests, "post", fake_post)
    job = {"destination_platform": "telegram", "destination_peer_id": "123"}
    photo = base64.b64encode(b"jpeg").decode("ascii")

    with pytest.raises(api._DeliveryOutcomeUnknown):
        api._deliver(job, {"title": "Flat", "photos": [photo]})

    assert len(calls) == 1
    assert calls[0][0].endswith("/sendPhoto")


def test_telegram_confirmed_media_rejection_falls_back_once(monkeypatch):
    calls = []
    class Rejected:
        ok = False
        status_code = 400
        def json(self):
            return {"ok": False}
    class Accepted:
        ok = True
        status_code = 200
        def json(self):
            return {"ok": True}

    monkeypatch.setenv("TG_BOT_TOKEN", "token")
    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return Rejected() if url.endswith("/sendPhoto") else Accepted()
    monkeypatch.setattr(api.requests, "post", fake_post)
    job = {"destination_platform": "telegram", "destination_peer_id": "123"}
    photo = base64.b64encode(b"jpeg").decode("ascii")

    api._deliver(job, {"title": "Flat", "photos": [photo]})

    assert len(calls) == 2
    assert calls[0][0].endswith("/sendPhoto")
    assert calls[1][0].endswith("/sendMessage")
