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
    catalog_calls = []
    draft_updates = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(
        callbacks, "create_or_update_property_from_draft",
        lambda **kwargs: catalog_calls.append(kwargs) or {
            "property_id": "property-1", "source_listing_id": "source-1",
        },
    )
    monkeypatch.setattr(
        callbacks, "update_listing_draft",
        lambda *a, **k: draft_updates.append((a, k)) or True,
    )
    monkeypatch.setattr(
        callbacks, "send_database_prepare_message",
        lambda token, chat_id, result: calls.append((token, chat_id, result)) or "database",
    )

    assert callbacks.handle_listing_callback(
        _callback(action="add"), {"id": 7}, "bot-token"
    ) == "database"
    assert catalog_calls[0]["user_id"] == 7
    assert catalog_calls[0]["draft"]["title"] == "Дом"
    assert draft_updates[0][1]["changes"]["property_id"] == "property-1"
    assert calls[0][2]["property_source_listing_id"] == "source-1"
    assert calls[0][2]["catalog_user_id"] == 7


def test_listing_callback_duplicate_does_not_repeat_external_action(monkeypatch):
    payload = {"telegram_control": {"chat_id": "123", "message_id": "456"}}
    sent = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback", lambda *a, **k: {"duplicate": True})
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "send_prepare_message", lambda *a, **k: sent.append(a))

    callbacks.handle_listing_callback(_callback(), {"id": 7}, "bot-token")

    assert sent == []



def test_listing_edit_opens_persistent_field_editor_in_same_control_message(monkeypatch):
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
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: calls.append(a))

    assert callbacks.handle_listing_callback(
        _callback(action="edit"), {"id": 7}, "bot-token"
    ) is True
    assert calls[0][1] == {"chat_id": "123", "message_id": "456"}
    assert "Редактирование объявления" in calls[0][2]
    assert calls[0][3][-1][0]["callback_data"].startswith("listing|back|")


def test_listing_field_callback_sets_persistent_pending_edit(monkeypatch):
    payload = {"telegram_control": {"chat_id": "123", "message_id": "456"}}
    pending = []
    calls = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
    })
    monkeypatch.setattr(callbacks, "set_pending_listing_edit", lambda *a, **k: pending.append((a, k)) or True)
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: calls.append(a))

    callback = _callback(action="field")
    callback["data"] += "|phone"
    callbacks.handle_listing_callback(callback, {"id": 7}, "bot-token")

    assert pending[0][1] == {"user_id": 7, "field": "phone", "chat_id": "123"}
    assert "Введите новое значение" in calls[0][2]


def test_pending_listing_message_updates_owned_field_and_restores_card(monkeypatch):
    import telegram_listing_callbacks as module

    pending = {"id": "12345678-1234-5678-1234-567812345678"}
    updated = {
        "id": pending["id"],
        "payload": {
            "phone": "+79990000000",
            "telegram_control": {"chat_id": "123", "message_id": "456"},
        },
    }
    calls = []
    monkeypatch.setattr(module, "get_pending_listing_edit", lambda **kwargs: pending)
    monkeypatch.setattr(module, "complete_pending_listing_edit", lambda *a, **k: updated)
    monkeypatch.setattr(module, "_edit_control_message", lambda *a: calls.append(a))

    handled = module.handle_pending_listing_message(
        {"chat": {"id": 123}, "text": "+79990000000"},
        {"id": 7},
        "bot-token",
    )

    assert handled is True
    assert calls[0][1] == {"chat_id": "123", "message_id": "456"}
    assert calls[0][3] == module._editor_keyboard(pending["id"])



def test_photo_edit_accepts_native_telegram_photo_messages(monkeypatch):
    import telegram_listing_callbacks as module

    pending = {
        "id": "12345678-1234-5678-1234-567812345678",
        "payload": {
            "pending_edit": "photos_add",
            "telegram_control": {"chat_id": "123", "message_id": "456"},
        },
    }
    added = []
    calls = []
    monkeypatch.setattr(module, "get_pending_listing_edit", lambda **kwargs: pending)
    monkeypatch.setattr(
        module, "add_listing_photo_file_id",
        lambda *a, **k: added.append((a, k)) or {"duplicate": False, "count": 3},
    )
    monkeypatch.setattr(module, "_edit_control_message", lambda *a: calls.append(a))

    handled = module.handle_pending_listing_message(
        {"chat": {"id": 123}, "photo": [
            {"file_id": "small"},
            {"file_id": "largest"},
        ]},
        {"id": 7},
        "bot-token",
    )

    assert handled is True
    assert added[0][1]["file_id"] == "largest"
    assert calls[0][1] == {"chat_id": "123", "message_id": "456"}
    assert "3 из 10" in calls[0][2]


def test_photo_remove_callback_updates_editor_without_creating_legacy_draft(monkeypatch):
    payload = {
        "telegram_control": {"chat_id": "123", "message_id": "456"},
        "telegram_photo_file_ids": ["one", "two"],
    }
    removed = []
    calls = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
    })
    monkeypatch.setattr(
        callbacks, "remove_listing_photo_file_id",
        lambda *a, **k: removed.append((a, k)) or {"payload": {"photos_count": 1}},
    )
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: calls.append(a))

    callback = _callback(action="photo_remove")
    callback["data"] += "|1"
    callbacks.handle_listing_callback(callback, {"id": 7}, "bot-token")

    assert removed[0][1]["index"] == 1
    assert "Фотографии: 1" in calls[0][2]


def test_clear_photos_requires_separate_confirmation_callback(monkeypatch):
    payload = {"telegram_control": {"chat_id": "123", "message_id": "456"}}
    calls = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: calls.append(a))
    monkeypatch.setattr(
        callbacks, "clear_listing_photo_file_ids",
        lambda *a, **k: pytest.fail("photos must not clear before confirmation"),
    )

    callbacks.handle_listing_callback(
        _callback(action="photos_clear_confirm"), {"id": 7}, "bot-token"
    )

    assert "Удалить все фотографии" in calls[0][2]
    assert calls[0][3][0][0]["callback_data"].startswith("listing|photos_clear|")
