import json
import os

import requests

from youla_photo_delivery import send_youla_photos


class FakeDownloadResponse:
    def __init__(self, content=b"image-bytes", content_type="image/jpeg"):
        self.content = content
        self.headers = {"Content-Type": content_type, "Content-Length": str(len(content))}
        self.status_code = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        assert chunk_size == 64 * 1024
        yield self.content


class FakeTelegramResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code
        self.ok = status_code < 400
        self.text = json.dumps(payload)

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, telegram_payload=None):
        self.telegram_payload = telegram_payload or {"ok": True, "result": []}
        self.downloads = []
        self.posts = []

    def get(self, url, **kwargs):
        self.downloads.append((url, kwargs))
        return FakeDownloadResponse()

    def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        return FakeTelegramResponse(self.telegram_payload)


def test_youla_photos_are_uploaded_as_files_and_temp_files_are_removed():
    session = FakeSession()
    response = send_youla_photos(
        chat_id=123,
        photos=["https://cdn.example/one.jpg", "https://cdn.example/two.jpg"],
        caption="<b>Listing</b>",
        bot_token="test-token",
        session=session,
    )

    assert response.json()["ok"] is True
    assert len(session.downloads) == 2
    assert len(session.posts) == 1
    url, kwargs = session.posts[0]
    assert url.endswith("/sendMediaGroup")
    media = json.loads(kwargs["data"]["media"])
    assert len(media) == 2
    assert media[0]["media"] == "attach://photo0"
    assert media[0]["caption"] == "<b>Listing</b>"
    assert set(kwargs["files"]) == {"photo0", "photo1"}
    for _, handle, _ in kwargs["files"].values():
        assert handle.closed
        assert not os.path.exists(handle.name)


def test_youla_skips_bad_photo_and_uploads_remaining_photo():
    session = FakeSession()
    original_get = session.get

    def get(url, **kwargs):
        if url.endswith("bad.jpg"):
            raise requests.RequestException("CDN unavailable")
        return original_get(url, **kwargs)

    session.get = get
    response = send_youla_photos(
        chat_id=123,
        photos=["https://cdn.example/bad.jpg", "https://cdn.example/good.jpg"],
        caption="Listing",
        bot_token="test-token",
        session=session,
    )

    assert response.json()["ok"] is True
    assert len(session.posts) == 1
    assert session.posts[0][0].endswith("/sendPhoto")


def test_youla_explicit_telegram_rejection_falls_back_to_text_once():
    session = FakeSession({"ok": False, "description": "rejected"})
    response = send_youla_photos(
        chat_id=123,
        photos=["https://cdn.example/one.jpg"],
        caption="Listing",
        bot_token="test-token",
        session=session,
    )

    assert response.json()["ok"] is False
    assert len(session.posts) == 2
    assert session.posts[0][0].endswith("/sendPhoto")
    assert session.posts[1][0].endswith("/sendMessage")
    assert session.posts[1][1]["json"]["text"] == "Listing"


def test_youla_ambiguous_telegram_result_does_not_send_text_fallback():
    class AmbiguousSession(FakeSession):
        def post(self, url, **kwargs):
            self.posts.append((url, kwargs))
            raise requests.ReadTimeout("response lost")

    session = AmbiguousSession()
    try:
        send_youla_photos(
            chat_id=123,
            photos=["https://cdn.example/one.jpg"],
            caption="Listing",
            bot_token="test-token",
            session=session,
        )
    except requests.ReadTimeout:
        pass
    else:
        raise AssertionError("ambiguous upload must propagate")

    assert len(session.posts) == 1
    assert session.posts[0][0].endswith("/sendPhoto")


def test_telegram_listing_link_removes_only_share_tracking():
    from youla_parser import format_youla_text
    original = "https://youla.ru/penza/flat/abc?utm_source=youla&keep=a%2Bb&mt_click_id=xyz&ref=owner"
    data = {"url": original, "title": "Квартира"}
    result = format_youla_text(data)
    assert "https://youla.ru/penza/flat/abc?keep=a%2Bb&amp;ref=owner" in result
    assert "utm_source" not in result
    assert "mt_click_id" not in result
    assert data["url"] == original
