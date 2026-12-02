import base64

import pytest
import team_worker_api as api


class TelegramResponse:
    ok = True
    status_code = 200

    def __init__(self, body):
        self._body = body
        self.text = "ok"

    def json(self):
        return self._body


def test_listing_card_shows_foreigners_flag_before_price():
    allowed = api._format_listing({
        "title": "Квартира", "foreigners_allowed": True, "price": "30000",
    })
    unspecified = api._format_listing({
        "title": "Квартира", "foreigners_allowed": None, "price": "30000",
    })
    assert allowed.splitlines()[:3] == [
        "Квартира", "🇦🇪 Можно иностранцев", "💰 Цена: 30000 ₽",
    ]
    assert unspecified.splitlines()[1] == "💰 Цена: 30000 ₽"
    assert "Иностранцам нельзя" not in unspecified


def test_deliver_sends_album_then_one_control_message_and_persists_refs(monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    draft_calls = []
    monkeypatch.setattr(api, "create_or_update_listing_draft", lambda **kwargs: draft_calls.append(kwargs) or "12345678-1234-5678-1234-567812345678")
    persisted = []
    monkeypatch.setattr(api, "set_listing_draft_media_metadata", lambda *a, **k: persisted.append(("album", a, k)) or True)
    monkeypatch.setattr(api, "set_listing_draft_control_message", lambda *a, **k: persisted.append(("control", a, k)) or True)

    calls = []
    def post(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith("/sendMediaGroup"):
            return TelegramResponse({"ok": True, "result": [
                {"message_id": 101, "photo": [{"file_id": "file-a"}]},
                {"message_id": 102, "photo": [{"file_id": "file-b"}]},
            ]})
        if url.endswith("/sendMessage"):
            return TelegramResponse({"ok": True, "result": {"message_id": 103}})
        raise AssertionError(url)
    monkeypatch.setattr(api.requests, "post", post)

    result = api._deliver(
        {
            "id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            "user_id": 7,
            "destination_platform": "telegram",
            "destination_peer_id": "123",
        },
        {"title": "Дом", "photos": [
            base64.b64encode(b"photo-1").decode(),
            base64.b64encode(b"photo-2").decode(),
        ]},
    )

    assert result["draft_id"] == "12345678-1234-5678-1234-567812345678"
    assert result["media_message_ids"] == [101, 102]
    assert result["control_message_id"] == 103
    assert draft_calls[0]["payload"]["photos_count"] == 2
    assert len(calls) == 2
    assert calls[0][0].endswith("/sendMediaGroup")
    assert calls[1][0].endswith("/sendMessage")
    assert calls[1][1]["json"]["reply_markup"]["inline_keyboard"] == [
        [{"text": "📤 Опубликовать", "callback_data": "listing|publish|12345678-1234-5678-1234-567812345678"}],
        [
            {"text": "✏️ Редактировать", "callback_data": "listing|edit|12345678-1234-5678-1234-567812345678"},
            {"text": "➕ Добавить объект", "callback_data": "listing|add|12345678-1234-5678-1234-567812345678"},
        ],
    ]
    assert [item[0] for item in persisted] == ["album", "control"]


def test_deliver_does_not_send_control_panel_when_album_outcome_unknown(monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    monkeypatch.setattr(api, "create_or_update_listing_draft", lambda **kwargs: "12345678-1234-5678-1234-567812345678")
    calls = []
    monkeypatch.setattr(api.requests, "post", lambda url, **kwargs: calls.append(url) or None)
    with pytest.raises(api._DeliveryOutcomeUnknown):
        api._deliver(
            {
                "id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                "user_id": 7,
                "destination_platform": "telegram",
                "destination_peer_id": "123",
            },
            {"title": "Дом", "photos": [base64.b64encode(b"photo").decode()]},
        )
    assert len(calls) == 1
    assert calls[0].endswith("/sendPhoto")


def test_deliver_requires_persistent_owner_before_external_telegram_send(monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    sent = []
    monkeypatch.setattr(api.requests, "post", lambda *a, **k: sent.append(a) or None)
    with pytest.raises(api._DeliveryRejected, match="authorized owner"):
        api._deliver(
            {
                "id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                "destination_platform": "telegram",
                "destination_peer_id": "123",
            },
            {"title": "Дом", "photos": []},
        )
    assert sent == []



def test_render_side_control_card_persists_you_la_album_refs(monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    draft_calls = []
    persisted = []
    monkeypatch.setattr(
        api, "create_or_update_listing_draft",
        lambda **kwargs: draft_calls.append(kwargs) or "12345678-1234-5678-1234-567812345678",
    )
    monkeypatch.setattr(api, "set_listing_draft_media_metadata", lambda *a, **k: persisted.append(("album", a, k)) or True)
    monkeypatch.setattr(api, "set_listing_draft_control_message", lambda *a, **k: persisted.append(("control", a, k)) or True)
    control_response = TelegramResponse({"ok": True, "result": {"message_id": 999}})
    calls = []
    monkeypatch.setattr(
        api, "_telegram_post_state",
        lambda url, **kwargs: calls.append((url, kwargs)) or (True, control_response),
    )
    album_response = TelegramResponse({"ok": True, "result": [
        {"message_id": 101, "photo": [{"file_id": "file-a"}]},
        {"message_id": 102, "photo": [{"file_id": "file-b"}]},
    ]})

    result = api.send_listing_control_card(
        {
            "user_id": 7,
            "source_url": "https://youla.ru/item/42",
            "destination_peer_id": "123",
        },
        {
            "title": "Дом",
            "photos": ["https://cdn.example/1.jpg", "https://cdn.example/2.jpg"],
        },
        album_response,
    )

    assert result["control_message_id"] == 999
    assert draft_calls[0]["job_id"] is None
    assert draft_calls[0]["payload"]["source_url"] == "https://youla.ru/item/42"
    assert draft_calls[0]["payload"]["photos_count"] == 2
    assert [item[0] for item in persisted] == ["album", "control"]
    assert persisted[0][2]["message_ids"] == [101, 102]
    assert persisted[0][2]["file_ids"] == ["file-a", "file-b"]
    assert calls[0][0].endswith("/sendMessage")


def test_render_side_control_card_does_not_claim_photo_refs_for_text_fallback(monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    persisted = []
    monkeypatch.setattr(api, "create_or_update_listing_draft", lambda **kwargs: "12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr(api, "set_listing_draft_media_metadata", lambda *a, **k: persisted.append("album") or True)
    monkeypatch.setattr(api, "set_listing_draft_control_message", lambda *a, **k: persisted.append("control") or True)
    monkeypatch.setattr(
        api, "_telegram_post_state",
        lambda *a, **k: (True, TelegramResponse({"ok": True, "result": {"message_id": 999}})),
    )

    result = api.send_listing_control_card(
        {"user_id": 7, "source_url": "https://youla.ru/item/42", "destination_peer_id": "123"},
        {"title": "Дом", "photos": ["https://cdn.example/1.jpg"]},
        TelegramResponse({"ok": True, "result": {"message_id": 101}}),
    )

    assert result["media_message_ids"] == []
    assert persisted == ["control"]
