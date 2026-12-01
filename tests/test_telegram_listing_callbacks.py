import telegram_listing_callbacks as callbacks


def _callback(action="publish", chat_id=123, message_id=456):
    return {
        "id": "callback-1",
        "data": f"listing|{action}|12345678-1234-5678-1234-567812345678",
        "message": {
            "message_id": message_id,
            "chat": {"id": chat_id, "type": "private"},
        },
    }


def test_listing_callback_rejects_wrong_control_message_before_claim(monkeypatch):
    claimed = []
    monkeypatch.setattr(
        callbacks, "get_listing_draft",
        lambda *a, **k: {"payload": {"telegram_control": {"chat_id": "123", "message_id": "999"}}},
    )
    monkeypatch.setattr(
        callbacks, "claim_listing_callback",
        lambda *a, **k: claimed.append((a, k)),
    )
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)

    callbacks.handle_listing_callback(_callback(), {"id": 7}, "token")

    assert claimed == []


def test_listing_publish_callback_is_owner_bound_and_keeps_legacy_confirm_step(monkeypatch):
    calls = []
    payload = {
        "title": "Дом",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
        "telegram_photo_file_ids": [],
    }
    monkeypatch.setattr(
        callbacks, "get_listing_draft",
        lambda draft_id, **kwargs: {"payload": payload, "user_id": kwargs["user_id"]},
    )
    monkeypatch.setattr(
        callbacks, "claim_listing_callback",
        lambda draft_id, **kwargs: {"duplicate": False, "payload": payload, "status": "draft"},
    )
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(
        callbacks, "send_prepare_message",
        lambda token, chat_id, result: calls.append((token, chat_id, result)) or "sent",
    )

    result = callbacks.handle_listing_callback(_callback(), {"id": 7}, "bot-token")

    assert result == "sent"
    assert calls == [("bot-token", "123", {"title": "Дом"})]


def test_listing_add_callback_routes_to_database_confirmation_workflow(monkeypatch):
    payload = {
        "title": "Дом",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    calls = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(
        callbacks, "send_database_prepare_message",
        lambda token, chat_id, result: calls.append((token, chat_id, result)) or "database",
    )

    assert callbacks.handle_listing_callback(
        _callback(action="add"), {"id": 7}, "bot-token"
    ) == "database"
    assert calls == [("bot-token", "123", {"title": "Дом"})]


def test_listing_callback_duplicate_does_not_repeat_external_action(monkeypatch):
    payload = {"telegram_control": {"chat_id": "123", "message_id": "456"}}
    sent = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback", lambda *a, **k: {"duplicate": True})
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "send_prepare_message", lambda *a, **k: sent.append(a))

    callbacks.handle_listing_callback(_callback(), {"id": 7}, "bot-token")

    assert sent == []
