import telegram_listing_callbacks as callbacks


class _Response:
    def __init__(self, body, ok=True):
        self._body = body
        self.ok = ok
        self.status_code = 200 if ok else 400

    def json(self):
        return self._body


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


def _patch_persistence(monkeypatch):
    media_persisted = []
    control_persisted = []
    monkeypatch.setattr(
        callbacks, "replace_listing_draft_media_metadata",
        lambda *args, **kwargs: media_persisted.append(kwargs) or True,
    )
    monkeypatch.setattr(
        callbacks, "set_listing_draft_control_message",
        lambda *args, **kwargs: control_persisted.append(kwargs) or True,
    )
    return media_persisted, control_persisted


def test_refresh_album_sends_group_then_new_editor_controls_and_retires_old(monkeypatch):
    session = _Session([
        _Response({"ok": True, "result": [
            {"message_id": 201, "photo": [{"file_id": "new-a"}]},
            {"message_id": 202, "photo": [{"file_id": "new-b"}]},
        ]}),
        _Response({"ok": True, "result": True}),
        _Response({"ok": True, "result": True}),
        _Response({"ok": True, "result": {"message_id": 401}}),
        _Response({"ok": True, "result": True}),
    ])
    monkeypatch.setattr(callbacks, "_telegram_session", lambda: session)
    monkeypatch.setattr(callbacks, "_format_listing", lambda payload: "Объявление")
    media_persisted, control_persisted = _patch_persistence(monkeypatch)
    payload = {
        "telegram_control": {"chat_id": "555", "message_id": "99"},
        "telegram_media_message_ids": ["101", "102"],
        "telegram_photo_file_ids": ["file-a", "file-b"],
        "title": "Дом",
    }

    updated, warning = callbacks._refresh_telegram_media_album(
        "bot-token", "draft-id", 7, payload,
    )

    assert warning is None
    assert updated["telegram_media_message_ids"] == ["201", "202"]
    assert updated["telegram_photo_file_ids"] == ["new-a", "new-b"]
    assert media_persisted[0]["message_ids"] == ["201", "202"]
    assert media_persisted[0]["file_ids"] == ["new-a", "new-b"]
    assert control_persisted[0]["message_id"] == "401"
    assert updated["telegram_control"] == {"chat_id": "555", "message_id": "401"}
    assert session.calls[0][0].endswith("/sendMediaGroup")
    assert session.calls[0][1]["json"]["media"][0]["caption"] == "Объявление"
    assert [call[1]["json"]["message_id"] for call in session.calls[1:3]] == ["101", "102"]
    assert session.calls[3][0].endswith("/sendMessage")
    assert session.calls[3][1]["json"]["reply_markup"]["inline_keyboard"] == callbacks._editor_keyboard("draft-id")
    assert session.calls[4][1]["json"]["message_id"] == "99"


def test_refresh_album_uses_send_photo_and_replaces_editor_controls(monkeypatch):
    session = _Session([
        _Response({"ok": True, "result": {
            "message_id": 301, "photo": [{"file_id": "new-one"}],
        }}),
        _Response({"ok": True, "result": True}),
        _Response({"ok": True, "result": True}),
        _Response({"ok": True, "result": {"message_id": 402}}),
    ])
    monkeypatch.setattr(callbacks, "_telegram_session", lambda: session)
    monkeypatch.setattr(callbacks, "_format_listing", lambda payload: "Объявление")
    media_persisted, control_persisted = _patch_persistence(monkeypatch)

    updated, warning = callbacks._refresh_telegram_media_album(
        "bot-token", "draft-id", 7, {
            "telegram_control": {"chat_id": "555"},
            "telegram_media_message_ids": ["101", "102"],
            "telegram_photo_file_ids": ["file-one"],
        },
    )

    assert warning is None
    assert updated["telegram_media_message_ids"] == ["301"]
    assert session.calls[0][0].endswith("/sendPhoto")
    assert session.calls[0][1]["json"]["photo"] == "file-one"
    assert media_persisted[0]["message_ids"] == ["301"]
    assert control_persisted[0]["message_id"] == "402"
    assert session.calls[3][0].endswith("/sendMessage")


def test_refresh_album_with_no_photos_clears_metadata_and_keeps_editor_controls(monkeypatch):
    session = _Session([
        _Response({"ok": True, "result": True}),
        _Response({"ok": True, "result": True}),
        _Response({"ok": True, "result": {"message_id": 403}}),
    ])
    monkeypatch.setattr(callbacks, "_telegram_session", lambda: session)
    media_persisted, control_persisted = _patch_persistence(monkeypatch)

    updated, warning = callbacks._refresh_telegram_media_album(
        "bot-token", "draft-id", 7, {
            "telegram_control": {"chat_id": "555"},
            "telegram_media_message_ids": ["101", "102"],
            "telegram_photo_file_ids": [],
        },
    )

    assert warning is None
    assert updated["telegram_media_message_ids"] == []
    assert updated["telegram_photo_file_ids"] == []
    assert media_persisted[0]["message_ids"] == []
    assert media_persisted[0]["file_ids"] == []
    assert control_persisted[0]["message_id"] == "403"
    assert all(call[0].endswith("/deleteMessage") for call in session.calls[:2])
    assert session.calls[2][0].endswith("/sendMessage")


def test_refresh_album_does_not_delete_old_album_when_new_send_is_unconfirmed(monkeypatch):
    session = _Session([_Response({"ok": False}, ok=False)])
    persisted = []
    monkeypatch.setattr(callbacks, "_telegram_session", lambda: session)
    monkeypatch.setattr(
        callbacks, "replace_listing_draft_media_metadata",
        lambda *args, **kwargs: persisted.append(kwargs) or True,
    )

    updated, warning = callbacks._refresh_telegram_media_album(
        "bot-token", "draft-id", 7, {
            "telegram_control": {"chat_id": "555"},
            "telegram_media_message_ids": ["101", "102"],
            "telegram_photo_file_ids": ["file-a", "file-b"],
        },
    )

    assert updated is None
    assert warning
    assert persisted == []
    assert len(session.calls) == 1
    assert session.calls[0][0].endswith("/sendMediaGroup")
