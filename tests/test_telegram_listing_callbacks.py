import pytest
import requests

import telegram_listing_callbacks as callbacks


def test_telegram_post_never_follows_redirects(monkeypatch):
    calls = {}

    class Session:
        def post(self, url, *args, **kwargs):
            calls.update({"url": url, "args": args, "kwargs": kwargs})
            return "response"

    monkeypatch.setattr(callbacks, "_telegram_session", lambda: Session())
    result = callbacks._telegram_post(
        "https://api.telegram.org/bot123:token/sendMessage",
        json={"chat_id": 123, "text": "test"},
        timeout=10,
    )

    assert result == "response"
    assert calls["kwargs"]["allow_redirects"] is False


def test_telegram_post_rejects_redirect_response(monkeypatch):
    calls = []

    class Response:
        status_code = 307

    class Session:
        def post(self, url, *args, **kwargs):
            calls.append(kwargs)
            return Response()

    monkeypatch.setattr(callbacks, "_telegram_session", lambda: Session())
    with pytest.raises(requests.RequestException, match="redirect response was not followed"):
        callbacks._telegram_post("https://api.telegram.org/bot123:token/sendMessage")

    assert calls == [{"allow_redirects": False}]


def _callback(action="publish", chat_id=123, message_id=456):
    return {
        "id": "callback-1",
        "data": f"listing|{action}|12345678-1234-5678-1234-567812345678",
        "message": {
            "message_id": message_id,
            "chat": {"id": chat_id, "type": "private"},
        },
    }


def test_listing_callback_reuses_supplied_database_connection(monkeypatch):
    payload = {
        "title": "Дом",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    connection = object()
    calls = []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: (
        calls.append(k) or {"duplicate": False, "payload": payload, "status": "draft",
            "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True}}
    ))
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: None)

    assert callbacks.handle_listing_callback(
        _callback(action="edit"), {"id": 7, "telegram_user_id": 123}, "bot-token",
        connection=connection, callback_acknowledged=True,
    ) is True
    assert calls[0]["connection"] is connection


def test_listing_callback_validates_control_message_inside_atomic_claim(monkeypatch):
    claimed = []
    monkeypatch.setattr(
        callbacks, "claim_listing_callback_for_telegram",
        lambda *a, **k: claimed.append((a, k)),
    )
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)

    callbacks.handle_listing_callback(_callback(), {"id": 7, "telegram_user_id": 123}, "token")

    assert len(claimed) == 1
    assert claimed[0][1]["expected_chat_id"] == "123"
    assert claimed[0][1]["expected_message_id"] == "456"


def test_listing_publish_callback_shows_persistent_preview_on_same_card(monkeypatch):
    tokens = []
    edits = []
    payload = {
        "title": "Дом",
        "address": "Москва, улица Тестовая, 1",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
        "photos_count": 0,
    }
    monkeypatch.setattr(
        callbacks, "get_listing_draft",
        lambda draft_id, **kwargs: {"payload": payload, "user_id": kwargs["user_id"]},
    )
    monkeypatch.setattr(
        callbacks, "claim_listing_callback_for_telegram",
        lambda draft_id, **kwargs: {"duplicate": False, "payload": payload, "status": "draft",
            "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True}},
    )
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(
        callbacks, "set_listing_draft_preview_token",
        lambda draft_id, **kwargs: tokens.append(kwargs["token"]) or True,
    )
    monkeypatch.setattr(callbacks, "render_vk_post", lambda draft: "VK PREVIEW TEXT")
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    result = callbacks.handle_listing_callback(_callback(), {"id": 7, "telegram_user_id": 123}, "bot-token")

    assert result is True
    assert len(tokens[0]) == 16
    assert edits[0][1] == {"chat_id": "123", "message_id": "456"}
    assert "VK PREVIEW TEXT" in edits[0][2]
    assert len(edits[0][3][0][0]["callback_data"].encode("utf-8")) <= 64


def test_listing_add_callback_routes_to_database_confirmation_workflow(monkeypatch):
    payload = {
        "title": "Дом",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    calls = []
    catalog_calls = []
    draft_updates = []
    scheduled = []
    import team_worker_api
    monkeypatch.setattr(team_worker_api, "schedule_catalog_vk_delivery", lambda worker: scheduled.append(worker) or True)
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_catalog_vk_outbox_enabled", lambda: True)
    monkeypatch.setattr(
        callbacks, "create_or_update_property_from_draft",
        lambda **kwargs: catalog_calls.append(kwargs) or {
            "property_id": "property-1", "source_listing_id": "source-1",
            "vk_delivery": {
                "id": "delivery-1", "status": "pending", "attempts": 0, "created": True,
            },
        },
    )
    monkeypatch.setattr(
        callbacks, "update_listing_draft",
        lambda *a, **k: draft_updates.append((a, k)) or True,
    )
    monkeypatch.setattr(callbacks, "_catalog_vk_outbox_enabled", lambda: True)
    monkeypatch.setattr(
        callbacks, "_load_draft_photos",
        lambda *a: pytest.fail("photos must be restored by the asynchronous worker"),
    )
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: None)

    assert callbacks.handle_listing_callback(
        _callback(action="add"), {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) == {
        "status": "pending",
        "delivery_id": "delivery-1",
        "text": (
            "Отправка добавлена в очередь. Telegram уже подтвердил сохранение; "
            "фотографии и публикация в VK обрабатываются отдельно."
        ),
    }
    assert catalog_calls[0]["user_id"] == 7
    assert catalog_calls[0]["draft"]["title"] == "Дом"
    assert catalog_calls[0]["listing_draft_id"] == "12345678-1234-5678-1234-567812345678"
    # The catalog transaction already linked the draft and initial VK status.
    # A second callback write could race with a fast Worker finalization.
    assert draft_updates == []
    assert catalog_calls[0]["vk_delivery"]["telegram_chat_id"] == "123"
    assert catalog_calls[0]["vk_delivery"]["draft_id"] == "12345678-1234-5678-1234-567812345678"
    assert catalog_calls[0]["vk_delivery"]["listing"]["title"] == "Дом"
    assert len(scheduled) == 1
    assert scheduled[0].startswith("catalog-7-")
    assert len(scheduled[0]) <= 128



def test_saved_listing_add_runs_upsert_and_new_publication_intent(monkeypatch):
    payload = {
        "title": "Дом",
        "property_id": "property-1",
        "catalog_status": "saved",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    calls = []
    prepared = {"vk_delivery": {"id": "delivery-repeat", "status": "pending"}}
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "find_duplicate_candidates", lambda **kwargs: [])
    monkeypatch.setattr(
        callbacks, "_prepare_property_catalog_add",
        lambda **kwargs: calls.append(kwargs) or prepared,
    )
    monkeypatch.setattr(callbacks, "_schedule_catalog_vk_delivery_if_queued", lambda *a: None)

    assert callbacks.handle_listing_callback(
        _callback(action="add"), {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) == prepared
    assert len(calls) == 1
    assert calls[0]["payload"]["catalog_status"] == "saved"
    assert calls[0]["send_to_vk"] is True


def test_listing_callback_duplicate_does_not_repeat_external_action(monkeypatch):
    payload = {"telegram_control": {"chat_id": "123", "message_id": "456"}}
    sent = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {"duplicate": True})
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "set_listing_draft_preview_token", lambda *a, **k: sent.append(a))

    callbacks.handle_listing_callback(_callback(), {"id": 7, "telegram_user_id": 123}, "bot-token")

    assert sent == []



def test_listing_edit_opens_persistent_field_editor_in_same_control_message(monkeypatch):
    payload = {
        "title": "Дом",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    calls = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: calls.append(a))

    assert callbacks.handle_listing_callback(
        _callback(action="edit"), {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True
    assert calls[0][1] == {"chat_id": "123", "message_id": "456"}
    assert "Редактирование объявления" in calls[0][2]
    assert calls[0][3][-1][0]["callback_data"].startswith("listing|back|")


def test_listing_phone_field_offers_change_or_keep_when_number_exists(monkeypatch):
    payload = {
        "phone": "+7 900 000-00-00",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    calls = []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: calls.append(a))

    callback = _callback(action="field")
    callback["data"] += "|phone"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    assert "+7 900 000-00-00" in calls[0][2]
    buttons = [button for row in calls[0][3] for button in row]
    assert [button["text"] for button in buttons] == ["✏️ Изменить", "Оставить как есть"]
    assert buttons[0]["callback_data"] == "listing|er|12345678-1234-5678-1234-567812345678|phone"
    assert buttons[1]["callback_data"] == "listing|edit|12345678-1234-5678-1234-567812345678"


def test_listing_phone_field_immediately_prompts_when_number_missing(monkeypatch):
    payload = {"telegram_control": {"chat_id": "123", "message_id": "456"}}
    edits, pending, sessions = [], [], []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "set_pending_listing_edit", lambda *a, **k: pending.append(k) or True)
    monkeypatch.setattr(callbacks, "update_listing_ui_session", lambda *a, **k: sessions.append(k))
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="field")
    callback["data"] += "|phone"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    assert pending[0]["field"] == "phone"
    assert pending[0]["mode"] == "replace"
    assert payload["pending_edit"] == "phone"
    assert "Телефон не указан" in edits[0][2]
    assert "Введите номер" in edits[0][2]


def test_listing_edit_append_mode_arms_pending_field(monkeypatch):
    payload = {
        "description": "Светлая квартира",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    calls = []
    pending = []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: calls.append(a))
    monkeypatch.setattr(callbacks, "set_pending_listing_edit", lambda *a, **k: pending.append(k) or True)
    monkeypatch.setattr(callbacks, "update_listing_ui_session", lambda *a, **k: None)

    callback = _callback(action="edit_append")
    callback["data"] += "|description"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    assert pending[0]["field"] == "description"
    assert pending[0]["mode"] == "append"
    assert payload["pending_edit"] == "description"
    assert payload["pending_edit_mode"] == "append"
    assert "Существующий текст сохранится" in calls[0][2]


def test_pending_listing_message_updates_owned_field_and_restores_card(monkeypatch, caplog):
    import telegram_listing_callbacks as module

    caplog.set_level("INFO", logger="app")

    pending = {"id": "12345678-1234-5678-1234-567812345678"}
    updated = {
        "id": pending["id"],
        "payload": {
            "phone": "нету",
            "telegram_control": {"chat_id": "123", "message_id": "456"},
        },
    }
    calls = []
    monkeypatch.setattr(module, "get_pending_listing_edit", lambda **kwargs: pending)
    saved_values = []
    monkeypatch.setattr(module, "complete_pending_listing_edit", lambda *a, **k: saved_values.append(k.get("value")) or updated)
    monkeypatch.setattr(module, "_edit_control_message", lambda *a: calls.append(a))

    handled = module.handle_pending_listing_message(
        {"chat": {"id": 123}, "text": "нету"},
        {"id": 7, "telegram_user_id": 123},
        "bot-token",
    )

    assert handled is True
    assert saved_values == ["нету"]
    assert calls[0][1] == {"chat_id": "123", "message_id": "456"}
    assert calls[0][3] == module._editor_keyboard(pending["id"])
    assert "LISTING_FIELD_LOOKUP" in caplog.text
    assert "outcome=found" in caplog.text
    assert "LISTING_FIELD_SAVE" in caplog.text
    assert "outcome=saved" in caplog.text
    assert "LISTING_FIELD_MESSAGE" in caplog.text
    assert "outcome=handled" in caplog.text
    assert "нету" not in caplog.text


def test_editor_places_utilities_description_and_phone_in_requested_slots():
    keyboard = callbacks._editor_keyboard("12345678-1234-5678-1234-567812345678")
    assert keyboard[0][1]["callback_data"].endswith("|utilities")
    assert keyboard[8][0]["callback_data"].endswith("|description")
    assert keyboard[8][1]["callback_data"].endswith("|phone")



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
        module, "get_listing_draft",
        lambda *a, **k: {"payload": pending["payload"]},
    )
    monkeypatch.setattr(module, "update_listing_ui_session", lambda *a, **k: None)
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
        {"id": 7, "telegram_user_id": 123},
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
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(
        callbacks, "remove_listing_photo_file_id",
        lambda *a, **k: removed.append((a, k)) or {"payload": {"photos_count": 1}},
    )
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: calls.append(a))
    monkeypatch.setattr(
        callbacks, "_refresh_telegram_media_album",
        lambda token, draft_id, user_id, payload: (payload, None),
    )

    callback = _callback(action="photo_remove")
    callback["data"] += "|1"
    callbacks.handle_listing_callback(callback, {"id": 7, "telegram_user_id": 123}, "bot-token")

    assert removed[0][1]["index"] == 1
    assert "Фотографии: 1" in calls[0][2]
    back = _callback(action="back")
    callbacks.handle_listing_callback(back, {"id": 7, "telegram_user_id": 123}, "bot-token")
    assert calls[-1][3] == callbacks.listing_main_keyboard(back["data"].split("|")[2])


def test_clear_photos_requires_separate_confirmation_callback(monkeypatch):
    payload = {"telegram_control": {"chat_id": "123", "message_id": "456"}}
    calls = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: calls.append(a))
    monkeypatch.setattr(
        callbacks, "clear_listing_photo_file_ids",
        lambda *a, **k: pytest.fail("photos must not clear before confirmation"),
    )

    callbacks.handle_listing_callback(
        _callback(action="photos_clear_confirm"), {"id": 7, "telegram_user_id": 123}, "bot-token"
    )

    assert "Удалить все фотографии" in calls[0][2]
    assert calls[0][3][0][0]["callback_data"].startswith("listing|photos_clear|")



def test_add_action_shows_duplicate_candidate_before_creating_property(monkeypatch):
    payload = {
        "address": "Москва, улица Тестовая, 1",
        "rooms": "2",
        "area": "50",
        "source_url": "https://www.cian.ru/rent/flat/42",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    candidate = {
        "property_id": "11111111-1111-4111-8111-111111111111",
        "address": "Москва, улица Тестовая, 1",
        "rooms": "2", "area": "50", "price": "120000",
        "phone": "+79990000000", "platform": "avito",
        "source_url": "https://www.avito.ru/item/123",
        "last_seen_at": "2026-11-30", "photo_count": 4,
    }
    shown = []
    updates = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "find_duplicate_candidates", lambda **kwargs: [candidate])
    monkeypatch.setattr(
        callbacks, "update_listing_draft",
        lambda *a, **k: updates.append((a, k)) or True,
    )
    monkeypatch.setattr(callbacks, "_show_duplicate_candidate", lambda *a: shown.append(a))
    monkeypatch.setattr(
        callbacks, "create_or_update_property_from_draft",
        lambda **kwargs: pytest.fail("must not create a new property before duplicate choice"),
    )

    result = callbacks.handle_listing_callback(_callback(action="add"), {"id": 7, "telegram_user_id": 123}, "bot-token")

    assert result is True
    assert updates[0][1]["changes"]["duplicate_candidate"]["property_id"] == candidate["property_id"]
    assert shown[0][3]["property_id"] == candidate["property_id"]


def test_duplicate_reject_immediately_continues_and_creates_new_when_no_candidates(monkeypatch):
    candidate_id = "11111111-1111-4111-8111-111111111111"
    payload = {
        "address": "Москва, улица Тестовая, 1",
        "rooms": "2", "area": "50",
        "source_url": "https://www.cian.ru/rent/flat/42",
        "duplicate_candidate": {"property_id": candidate_id},
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    updates = []
    catalog_calls = []
    import team_worker_api
    monkeypatch.setattr(team_worker_api, "schedule_catalog_vk_delivery", lambda worker: True)
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_catalog_vk_outbox_enabled", lambda: True)
    monkeypatch.setattr(callbacks, "find_duplicate_candidates", lambda **kwargs: [])
    monkeypatch.setattr(
        callbacks, "update_listing_draft",
        lambda *a, **k: updates.append((a, k)) or True,
    )
    monkeypatch.setattr(
        callbacks, "create_or_update_property_from_draft",
        lambda **kwargs: catalog_calls.append(kwargs) or {
            "property_id": "22222222-2222-4222-8222-222222222222",
            "source_listing_id": "33333333-3333-4333-8333-333333333333",
            "vk_delivery": {
                "id": "delivery-2", "status": "pending", "attempts": 0, "created": True,
            },
        },
    )
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: None)

    callback = _callback(action="dr")
    callback["data"] += f"|{candidate_id.replace('-', '')[:12]}"
    result = callbacks.handle_listing_callback(callback, {"id": 7, "telegram_user_id": 123}, "bot-token")

    assert result["status"] == "pending"
    assert updates[0][1]["changes"]["rejected_duplicate_property_ids"] == [candidate_id]
    assert catalog_calls[0]["target_property_id"] is None
    assert catalog_calls[0]["vk_delivery"]["telegram_chat_id"] == "123"


def test_duplicate_update_links_new_source_to_selected_existing_property(monkeypatch):
    candidate_id = "11111111-1111-4111-8111-111111111111"
    payload = {
        "address": "Москва, улица Тестовая, 1",
        "rooms": "2", "area": "50",
        "source_url": "https://www.cian.ru/rent/flat/42",
        "duplicate_candidate": {"property_id": candidate_id},
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    calls = []
    import team_worker_api
    monkeypatch.setattr(team_worker_api, "schedule_catalog_vk_delivery", lambda worker: True)
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_catalog_vk_outbox_enabled", lambda: True)
    monkeypatch.setattr(
        callbacks, "create_or_update_property_from_draft",
        lambda **kwargs: calls.append(kwargs) or {
            "property_id": candidate_id,
            "source_listing_id": "33333333-3333-4333-8333-333333333333",
            "vk_delivery": {"id": "delivery-3", "status": "pending", "attempts": 0, "created": True},
        },
    )
    monkeypatch.setattr(callbacks, "update_listing_draft", lambda *a, **k: True)
    edits = []
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="du")
    callback["data"] += f"|{candidate_id.replace('-', '')[:12]}"
    assert callbacks.handle_listing_callback(callback, {"id": 7, "telegram_user_id": 123}, "bot-token")["status"] == "pending"
    assert calls[0]["target_property_id"] == candidate_id
    assert edits[-1][3] == callbacks.listing_main_keyboard(callback["data"].split("|")[2])



def test_duplicate_resolution_callback_data_stays_within_telegram_limit(monkeypatch):
    candidate = {
        "property_id": "11111111-1111-4111-8111-111111111111",
        "address": "Москва, улица Тестовая, 1",
    }
    calls = []
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: calls.append(a))
    callbacks._show_duplicate_candidate(
        "bot-token",
        {"chat_id": "123", "message_id": "456"},
        "12345678-1234-5678-1234-567812345678",
        candidate,
    )
    buttons = [button for row in calls[0][3] for button in row]
    assert all(len(button["callback_data"].encode("utf-8")) <= 64 for button in buttons)



def test_persistent_publish_confirmation_saves_success_and_edits_same_card(monkeypatch):
    draft_id = "12345678-1234-5678-1234-567812345678"
    payload = {
        "title": "Дом", "address": "Москва, улица Тестовая, 1",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
        "photos_count": 0,
    }
    finishes = []
    edits = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "claim_listing_draft_action", lambda *a, **k: payload)
    monkeypatch.setattr(callbacks, "_catalog_vk_outbox_enabled", lambda: True)
    monkeypatch.setattr(callbacks, "_load_draft_photos", lambda *a: ([], None))
    monkeypatch.setattr(
        callbacks, "_publish_to_vk",
        lambda draft: ("https://vk.ru/wall-1_2", None, 2, 0, 0),
    )
    monkeypatch.setattr(
        callbacks, "finish_listing_draft_action",
        lambda *a, **k: finishes.append((a, k)) or True,
    )
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="pc")
    callback["data"] += "|deadbeefdeadbeef"
    result = callbacks.handle_listing_callback(callback, {"id": 7, "telegram_user_id": 123}, "bot-token")

    assert result is True
    assert finishes[0][1]["status"] == "published"
    assert finishes[0][1]["changes"]["published_post_id"] == "2"
    assert "Пост опубликован" in edits[0][2]
    assert "https://vk.ru/wall-1_2" in edits[0][2]


def test_persistent_publish_confirmation_is_blocked_by_runtime_policy(monkeypatch):
    payload = {
        "telegram_control": {"chat_id": "123", "message_id": "456"},
        "photos_count": 0,
    }
    finishes = []
    edits = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "claim_listing_draft_action", lambda *a, **k: payload)
    monkeypatch.setattr(callbacks, "vk_actions_enabled", lambda: False)
    monkeypatch.setattr(
        callbacks, "_publish_to_vk",
        lambda draft: pytest.fail("VK must not be called when policy is disabled"),
    )
    monkeypatch.setattr(
        callbacks, "finish_listing_draft_action",
        lambda *a, **k: finishes.append((a, k)) or True,
    )
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="pc")
    callback["data"] += "|deadbeefdeadbeef"
    callbacks.handle_listing_callback(callback, {"id": 7, "telegram_user_id": 123}, "bot-token")

    assert finishes[0][1]["status"] == "draft"
    assert finishes[0][1]["changes"]["publish_status"] == "blocked"
    assert "отключена" in edits[0][2]


def test_persistent_publish_unknown_result_is_not_retryable(monkeypatch):
    payload = {
        "telegram_control": {"chat_id": "123", "message_id": "456"},
        "photos_count": 0,
    }
    finishes = []
    edits = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "claim_listing_draft_action", lambda *a, **k: payload)
    monkeypatch.setattr(callbacks, "_catalog_vk_outbox_enabled", lambda: True)
    monkeypatch.setattr(callbacks, "_load_draft_photos", lambda *a: ([], None))
    monkeypatch.setattr(
        callbacks, "_publish_to_vk",
        lambda draft: (_ for _ in ()).throw(requests.RequestException("timeout")),
    )
    monkeypatch.setattr(
        callbacks, "finish_listing_draft_action",
        lambda *a, **k: finishes.append((a, k)) or True,
    )
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="pc")
    callback["data"] += "|deadbeefdeadbeef"
    callbacks.handle_listing_callback(callback, {"id": 7, "telegram_user_id": 123}, "bot-token")

    assert finishes[0][1]["status"] == "unknown"
    assert finishes[0][1]["changes"]["publish_status"] == "unknown"
    assert "Повтор заблокирован" in edits[0][2]



def test_telegram_api_error_does_not_expose_bot_token():
    class Response:
        status_code = 400

        def json(self):
            return {
                "ok": False,
                "error_code": 400,
                "description": "Bad Request: wrong file identifier",
            }

    error = callbacks._telegram_api_error(Response(), "getFile", "secret-staging-token")

    assert "wrong file identifier" in str(error)
    assert "secret-staging-token" not in str(error)
    assert "api.telegram.org" not in str(error)


def test_photo_restore_reports_safe_telegram_api_diagnostic(monkeypatch):
    class Response:
        ok = False
        status_code = 400

        def json(self):
            return {
                "ok": False,
                "error_code": 400,
                "description": "Bad Request: wrong file identifier",
            }

    monkeypatch.setattr(callbacks.requests, "get", lambda *args, **kwargs: Response())

    with pytest.raises(callbacks._TelegramAPIError, match="wrong file identifier"):
        callbacks._download_photos("secret-staging-token", ["file-id"])



def test_editor_keyboard_callback_data_stays_within_telegram_limit():
    draft_id = "12345678-1234-5678-1234-567812345678"
    buttons = [
        button
        for row in callbacks._editor_keyboard(draft_id)
        for button in row
    ]

    assert buttons
    assert all(len(button["callback_data"].encode("utf-8")) <= 64 for button in buttons)


def test_photo_restore_logs_safe_runtime_error_detail(monkeypatch, caplog):
    monkeypatch.setattr(
        callbacks,
        "_download_photos",
        lambda *args: (_ for _ in ()).throw(
            RuntimeError("Telegram photo download returned a non-image file")
        ),
    )

    photos, error = callbacks._load_draft_photos(
        {"telegram_photo_file_ids": ["file-id"], "photos_count": 1},
        "secret-staging-token",
    )

    assert photos is None
    assert error == "Не удалось восстановить фотографии из Telegram."
    assert "non-image file" in caplog.text
    assert "secret-staging-token" not in caplog.text


def test_editor_keyboard_has_database_button_and_updated_fields():
    keyboard = callbacks._editor_keyboard("12345678-1234-5678-1234-567812345678")
    buttons = [button for row in keyboard for button in row]
    labels = [button["text"] for button in buttons]
    callback_data = [button["callback_data"] for button in buttons]

    assert "💾 Добавить в БД" in labels
    assert "📞 Телефон" in labels
    assert "🗑 Очистить фото" in labels
    assert "Этажность" not in labels
    assert "Предоплата" not in labels
    assert not any(data.endswith("|total_floors") for data in callback_data)


def test_add_db_from_editor_saves_postgres_without_photo_restore_or_vk(monkeypatch):
    payload = {
        "title": "Студия",
        "photos_count": 8,
        "telegram_photo_file_ids": ["photo-1"],
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    catalog_calls = []
    draft_updates = []
    edits = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "find_duplicate_candidates", lambda **kwargs: [])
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
        callbacks, "_load_draft_photos",
        lambda *a: pytest.fail("database-only save must not download Telegram photos"),
    )
    monkeypatch.setattr(
        callbacks, "send_catalog_listing_to_vk",
        lambda *a: pytest.fail("database-only save must not call VK"),
    )
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    result = callbacks.handle_listing_callback(
        _callback(action="add_db"), {"id": 7, "telegram_user_id": 123}, "bot-token"
    )

    assert result["status"] == "not_requested"
    assert catalog_calls[0]["draft"]["photos_count"] == 8
    assert edits[0][2].startswith("Объект сохранён в PostgreSQL.")
    assert edits[0][2].find("VK не запрашивалась") >= 0


def test_add_to_database_keeps_working_when_vk_is_disabled(monkeypatch):
    payload = {
        "title": "Студия",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    catalog_calls = []
    monkeypatch.setattr(callbacks, "get_listing_draft", lambda *a, **k: {"payload": payload})
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "find_duplicate_candidates", lambda **kwargs: [])
    monkeypatch.setattr(
        callbacks, "create_or_update_property_from_draft",
        lambda **kwargs: catalog_calls.append(kwargs) or {
            "property_id": "property-1", "source_listing_id": "source-1",
        },
    )
    monkeypatch.setattr(callbacks, "update_listing_draft", lambda *a, **k: True)
    monkeypatch.setattr(callbacks, "vk_actions_enabled", lambda: False)
    monkeypatch.setattr(
        callbacks, "send_catalog_listing_to_vk",
        lambda *a: pytest.fail("VK must not be called when disabled"),
    )
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: None)

    result = callbacks.handle_listing_callback(
        _callback(action="add"), {"id": 7, "telegram_user_id": 123}, "bot-token"
    )

    assert result["status"] == "blocked"
    assert catalog_calls


def test_cached_navigation_callback_skips_postgres_claim(monkeypatch):
    payload = {
        "title": "Дом",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    edits = []
    monkeypatch.setattr(
        callbacks, "claim_cached_navigation",
        lambda *a, **k: {
            "status": "claimed",
            "payload": payload,
            "actor": {
                "id": 7, "role": "member",
                "display_name": "Test", "is_active": True,
            },
        },
    )
    monkeypatch.setattr(
        callbacks, "claim_listing_callback_for_telegram",
        lambda *a, **k: pytest.fail("cached navigation must not call PostgreSQL"),
    )
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    result = callbacks.handle_listing_callback(
        _callback(action="edit"),
        {"id": 7, "telegram_user_id": 123},
        "bot-token",
    )

    assert result is True
    assert "Редактирование объявления" in edits[0][2]


def test_cached_duplicate_navigation_callback_is_ignored_without_database(monkeypatch):
    monkeypatch.setattr(
        callbacks, "claim_cached_navigation",
        lambda *a, **k: {"status": "duplicate"},
    )
    monkeypatch.setattr(
        callbacks, "claim_listing_callback_for_telegram",
        lambda *a, **k: pytest.fail("duplicate callback must not fall through to PostgreSQL"),
    )
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)

    assert callbacks.handle_listing_callback(
        _callback(action="back"),
        {"id": 7, "telegram_user_id": 123},
        "bot-token",
    ) is None




def test_edit_control_message_treats_unchanged_message_as_success(monkeypatch, caplog):
    caplog.set_level("INFO", logger="app")

    class Response:
        ok = False
        status_code = 400

        @staticmethod
        def json():
            return {
                "ok": False,
                "error_code": 400,
                "description": (
                    "Bad Request: message is not modified: specified new message content "
                    "and reply markup are exactly the same as a current content and reply markup "
                    "of the message"
                ),
            }

    class Session:
        @staticmethod
        def post(*args, **kwargs):
            return Response()

    monkeypatch.setattr(callbacks, "_telegram_session", lambda: Session())

    callbacks._edit_control_message(
        "secret-token", {"chat_id": "123", "message_id": "456"}, "same text", [],
    )

    assert "TELEGRAM_CONTROL_EDIT_NOOP" in caplog.text
    assert "noop=True" in caplog.text


def test_edit_control_message_still_raises_for_other_telegram_400(monkeypatch):
    class Response:
        ok = False
        status_code = 400

        @staticmethod
        def json():
            return {
                "ok": False,
                "error_code": 400,
                "description": "Bad Request: message to edit not found",
            }

    class Session:
        @staticmethod
        def post(*args, **kwargs):
            return Response()

    monkeypatch.setattr(callbacks, "_telegram_session", lambda: Session())

    with pytest.raises(callbacks._TelegramAPIError, match="message to edit not found"):
        callbacks._edit_control_message(
            "secret-token", {"chat_id": "123", "message_id": "456"}, "text", [],
        )


def test_disabled_redis_navigation_falls_back_to_postgres(monkeypatch, caplog):
    payload = {
        "title": "Дом",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    db_claims = []
    edits = []
    monkeypatch.setenv("LISTING_UI_REDIS_ENABLED", "false")
    monkeypatch.setenv("REDIS_URL", "redis://must-not-be-used")
    monkeypatch.setattr(
        callbacks,
        "claim_listing_callback_for_telegram",
        lambda *a, **k: db_claims.append((a, k)) or {
            "duplicate": False,
            "payload": payload,
            "status": "draft",
            "actor": {
                "id": 7, "role": "member",
                "display_name": "Test", "is_active": True,
            },
        },
    )
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))
    caplog.set_level("INFO", logger="app")

    result = callbacks.handle_listing_callback(
        _callback(action="edit"),
        {"id": 7, "telegram_user_id": 123},
        "bot-token",
    )

    assert result is True
    assert len(db_claims) == 1
    assert db_claims[0][1]["telegram_user_id"] == 123
    assert db_claims[0][1]["expected_chat_id"] == "123"
    assert db_claims[0][1]["expected_message_id"] == "456"
    assert edits and "Редактирование объявления" in edits[0][2]
    assert "LISTING_CALLBACK_DB_CLAIM action=edit cache_status=unavailable" in caplog.text


def test_editor_labels_use_intuitive_icons_for_every_field():
    expected = {
        "title": "🏠 Заголовок",
        "description": "📝 Описание",
        "price": "💰 Цена",
        "address": "📍 Адрес",
        "district": "🗺 Район",
        "rooms": "🚪 Комнаты",
        "area": "📐 Площадь",
        "floor": "🏢 Этаж",
        "deposit": "🔑 Залог",
        "utilities": "💡 Коммунальные услуги",
        "phone": "📞 Телефон",
        "foreigners_allowed": "🇦🇪 Можно иностранцев",
    }
    assert callbacks._FIELD_LABELS == expected
    keyboard = callbacks._editor_keyboard("12345678-1234-5678-1234-567812345678")
    button_texts = [button["text"] for row in keyboard for button in row]
    assert all(label in button_texts for label in expected.values())


@pytest.mark.parametrize("cached", [False, True])
def test_back_restores_initial_two_rows_and_actions(monkeypatch, cached):
    callback = _callback(action="back")
    draft_id = callback["data"].split("|")[2]
    draft = {
        "duplicate": False, "status": "draft",
        "payload": {"telegram_control": {"chat_id": "123", "message_id": "456"}},
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    }
    edits = []
    monkeypatch.setattr(callbacks, "claim_cached_navigation", lambda *a, **k: (
        dict(draft, status="claimed") if cached else {"status": "miss"}
    ))
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: draft)
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token",
    ) is True
    keyboard = edits[0][3]
    assert [[b["text"] for b in row] for row in keyboard] == [
        ["📤 Опубликовать"], ["✏️ Редактировать", "➕ Добавить объект"],
    ]
    assert [[b["callback_data"] for b in row] for row in keyboard] == [
        [f"listing|publish|{draft_id}"], [f"listing|edit|{draft_id}", f"listing|add|{draft_id}"],
    ]
    assert all(len(b["callback_data"].encode()) <= 64 for row in keyboard for b in row)


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        ("edit", "✏️ Открываю редактор…"),
        ("field", "📝 Выбираю поле…"),
        ("photos_remove", "🗑 Подготовка удаления…"),
        ("photo_remove", "🗑 Удаляю фотографию…"),
        ("photos_clear", "🧹 Удаляю фотографии…"),
        ("photos_clear_cancel", "↩️ Отменяю очистку…"),
        ("add", "🔷 Добавляю объект…"),
        ("add_db", "💾 Сохраняю в базу…"),
        ("back", "↩️ Возвращаюсь…"),
    ],
)
def test_listing_callback_feedback_is_consistent(action, expected):
    assert callbacks.listing_callback_feedback(f"listing|{action}|draft-id") == expected


@pytest.mark.parametrize(
    "field",
    ["title", "description", "address", "area", "floor"],
)
def test_listing_field_mode_keyboard_callback_data_stays_within_telegram_limit(monkeypatch, field):
    payload = {
        field: "Тестовое значение",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    edits = []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="field")
    callback["data"] += f"|{field}"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    buttons = [button for row in edits[0][3] for button in row]
    assert all(len(button["callback_data"].encode("utf-8")) <= 64 for button in buttons)
    assert [button["callback_data"].split("|")[1] for button in buttons[:3]] == ["er", "ea", "ep"]


@pytest.mark.parametrize(
    ("field", "expected_labels"),
    [
        ("utilities", {"Включены", "Не включены"}),
        ("rooms", {"Студия", "2х Комнатная", "3х Комнатная", "Дом", "Комната"}),
    ],
)
def test_special_listing_fields_open_quick_choice_menus(monkeypatch, field, expected_labels):
    payload = {"telegram_control": {"chat_id": "123", "message_id": "456"}}
    edits = []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="field")
    callback["data"] += f"|{field}"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    labels = {
        button["text"]
        for row in edits[0][3]
        for button in row
    }
    assert expected_labels <= labels
    assert all(
        len(button["callback_data"].encode("utf-8")) <= 64
        for row in edits[0][3] for button in row
    )


def test_district_picker_is_paginated_and_contains_all_parser_labels(monkeypatch):
    payload = {
        "district": "ПГУ",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    edits = []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="field")
    callback["data"] += "|district"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    assert len(callbacks._DISTRICT_OPTIONS) < 50
    assert "Центр Глобус" in callbacks._DISTRICT_OPTIONS
    assert "Арбеково западное" not in callbacks._DISTRICT_OPTIONS
    assert "Кривозерье" not in callbacks._DISTRICT_OPTIONS
    assert "Монтажный" not in callbacks._DISTRICT_OPTIONS
    assert "Терновка Гидрострой" not in callbacks._DISTRICT_OPTIONS
    assert "Центр ПГУ" not in callbacks._DISTRICT_OPTIONS
    option_buttons = [
        button for row in edits[0][3] for button in row
        if button["callback_data"].startswith("listing|ds|")
    ]
    assert len(option_buttons) == 10
    assert f"Всего вариантов: {len(callbacks._DISTRICT_OPTIONS)}" in edits[0][2]
    assert all(len(button["callback_data"].encode("utf-8")) <= 64 for button in option_buttons)


def test_district_page_callback_shows_last_three_options(monkeypatch):
    payload = {"telegram_control": {"chat_id": "123", "message_id": "456"}}
    edits = []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    last_page = callbacks._DISTRICT_PAGE_COUNT - 1
    callback = _callback(action="dp")
    callback["data"] += f"|{last_page}"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    buttons = [button for row in edits[0][3] for button in row]
    expected_last_page_size = len(callbacks._DISTRICT_OPTIONS) - last_page * callbacks._DISTRICT_PAGE_SIZE
    assert len([b for b in buttons if b["callback_data"].startswith("listing|ds|")]) == expected_last_page_size
    assert f"страница {last_page + 1} из {callbacks._DISTRICT_PAGE_COUNT}" in edits[0][2]


def test_quick_choice_saves_value_and_returns_to_editor(monkeypatch):
    payload = {"telegram_control": {"chat_id": "123", "message_id": "456"}}
    updates = []
    edits = []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "update_listing_draft", lambda *a, **k: updates.append(k) or True)
    monkeypatch.setattr(callbacks, "update_listing_ui_session", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="pk")
    callback["data"] += "|u1"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    assert updates[0]["changes"] == {"utilities": "Включены"}
    assert payload["utilities"] == "Включены"
    assert "Коммунальные услуги: Включены" in edits[0][2]
    assert edits[0][3][-1][0]["callback_data"].startswith("listing|back|")


def test_deposit_field_immediately_prompts_for_amount_without_mode_menu(monkeypatch):
    payload = {"deposit": "10000", "telegram_control": {"chat_id": "123", "message_id": "456"}}
    edits, pending, sessions = [], [], []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "set_pending_listing_edit", lambda *a, **k: pending.append(k) or True)
    monkeypatch.setattr(callbacks, "update_listing_ui_session", lambda *a, **k: sessions.append(k))
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="field")
    callback["data"] += "|deposit"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    assert pending[0]["field"] == "deposit"
    assert pending[0]["mode"] == "replace"
    assert payload["pending_edit"] == "deposit"
    assert "Введите сумму залога" in edits[0][2]
    buttons = [button for row in edits[0][3] for button in row]
    assert len(buttons) == 1
    assert buttons[0]["text"] == "⬅️ Назад"


def test_price_field_immediately_prompts_for_amount_without_mode_menu(monkeypatch):
    payload = {"price": "45000", "telegram_control": {"chat_id": "123", "message_id": "456"}}
    edits, pending, sessions = [], [], []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "set_pending_listing_edit", lambda *a, **k: pending.append(k) or True)
    monkeypatch.setattr(callbacks, "update_listing_ui_session", lambda *a, **k: sessions.append(k))
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="field")
    callback["data"] += "|price"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    assert pending[0]["field"] == "price"
    assert pending[0]["mode"] == "replace"
    assert payload["pending_edit"] == "price"
    assert "Введите цену" in edits[0][2]
    buttons = [button for row in edits[0][3] for button in row]
    assert len(buttons) == 1
    assert buttons[0]["text"] == "⬅️ Назад"


def test_foreigners_and_district_buttons_are_above_photo_actions():
    keyboard = callbacks._editor_keyboard("draft-id")
    texts = [[button["text"] for button in row] for row in keyboard]
    photo_row = next(i for i, row in enumerate(texts) if "📷 Добавить фото" in row)
    foreigners_row = next(i for i, row in enumerate(texts) if "🇦🇪 Можно иностранцев" in row)
    district_row = next(i for i, row in enumerate(texts) if "🗺 Район" in row)
    description_row = next(i for i, row in enumerate(texts) if "📝 Описание" in row)
    deposit_row = next(i for i, row in enumerate(texts) if "🔑 Залог" in row)
    assert photo_row < foreigners_row < district_row < description_row
    assert deposit_row < photo_row
    assert all("🗺 Район" not in row for row in texts[:5])


def test_foreigners_button_directly_sets_true_without_choice_menu(monkeypatch):
    payload = {"telegram_control": {"chat_id": "123", "message_id": "456"}}
    updates, edits = [], []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "update_listing_draft", lambda *a, **k: updates.append(k) or True)
    monkeypatch.setattr(callbacks, "update_listing_ui_session", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="field")
    callback["data"] += "|fa"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    assert updates[0]["changes"] == {"foreigners_allowed": True}
    assert payload["foreigners_allowed"] is True
    assert "Можно иностранцев" in edits[0][2]
    assert "Можно" not in {button["text"] for row in edits[0][3] for button in row}
    assert "Нельзя" not in {button["text"] for row in edits[0][3] for button in row}



def test_foreigners_second_tap_requires_explicit_remove_confirmation(monkeypatch):
    payload = {
        "foreigners_allowed": True,
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    updates, edits = [], []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "update_listing_draft", lambda *a, **k: updates.append(k) or True)
    monkeypatch.setattr(callbacks, "update_listing_ui_session", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="field")
    callback["data"] += "|fa"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    assert updates == []
    buttons = [button for row in edits[0][3] for button in row]
    assert [button["text"] for button in buttons] == [
        "🗑 Удалить отметку", "Оставить как есть",
    ]
    assert buttons[0]["callback_data"].startswith("listing|fr|")
    assert buttons[1]["callback_data"].startswith("listing|fk|")


def test_foreigners_remove_confirmation_sets_null(monkeypatch):
    payload = {
        "foreigners_allowed": True,
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    updates, edits = [], []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "update_listing_draft", lambda *a, **k: updates.append(k) or True)
    monkeypatch.setattr(callbacks, "update_listing_ui_session", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="fr")
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    assert updates[0]["changes"] == {"foreigners_allowed": None}
    assert payload["foreigners_allowed"] is None
    assert "—" in edits[0][2]
    assert "удалена" in edits[0][2]


def test_foreigners_keep_confirmation_does_not_change_value(monkeypatch):
    payload = {
        "foreigners_allowed": True,
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    updates, edits = [], []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "update_listing_draft", lambda *a, **k: updates.append(k) or True)
    monkeypatch.setattr(callbacks, "update_listing_ui_session", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="fk")
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    assert updates == []
    assert payload["foreigners_allowed"] is True
    assert "Оставил отметку" in edits[0][2]


def test_manual_district_selection_saves_and_attempts_learning(monkeypatch):
    payload = {
        "address": "Пенза, улица Лермонтова, 3 к2",
        "district": "",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    updates = []
    learned = []
    edits = []
    monkeypatch.setattr(callbacks, "claim_listing_callback_for_telegram", lambda *a, **k: {
        "duplicate": False, "payload": payload, "status": "draft",
        "actor": {"id": 7, "role": "member", "display_name": "Test", "is_active": True},
    })
    monkeypatch.setattr(callbacks, "_answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "update_listing_draft", lambda *a, **k: updates.append(k) or True)
    monkeypatch.setattr(callbacks, "learn_district_rule", lambda *a, **k: learned.append((a, k)) or {"status": "saved"})
    monkeypatch.setattr(callbacks, "update_listing_ui_session", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "_edit_control_message", lambda *a: edits.append(a))

    callback = _callback(action="ds")
    callback["data"] += "|0"
    assert callbacks.handle_listing_callback(
        callback, {"id": 7, "telegram_user_id": 123}, "bot-token"
    ) is True

    selected = callbacks._DISTRICT_OPTIONS[0]
    assert updates[0]["changes"] == {"district": selected}
    assert learned[0][0][0] == payload["address"]
    assert learned[0][0][1] == selected
    assert payload["district"] == selected
    assert "добавлено новое правило района" in edits[0][2]


def test_catalog_add_exception_handler_preserves_original_failure(monkeypatch, caplog):
    import logging

    class FakeSession:
        def __init__(self):
            self.calls = []

        def post(self, *args, **kwargs):
            self.calls.append((args, kwargs))

    session = FakeSession()
    vk_calls = []
    draft_updates = []

    def fail_catalog_save(**kwargs):
        raise RuntimeError("database unavailable")
    monkeypatch.setattr(
        callbacks, "create_or_update_property_from_draft", fail_catalog_save,
    )
    monkeypatch.setattr(callbacks, "_telegram_session", lambda: session)
    monkeypatch.setattr(
        callbacks, "update_listing_draft",
        lambda *a, **k: draft_updates.append((a, k)),
    )
    monkeypatch.setattr(
        callbacks, "send_catalog_listing_to_vk",
        lambda result: vk_calls.append(result),
    )
    monkeypatch.setattr(
        callbacks, "invalidate_listing_ui_session", lambda *a, **k: None,
    )

    caplog.set_level(logging.ERROR)
    result = callbacks._prepare_property_catalog_add(
        token="test-token",
        chat_id="123",
        draft_id="draft-1",
        actor={"id": 7},
        payload={},
        result={"title": "Дом"},
        send_to_vk=True,
    )

    assert result is None
    assert "LISTING_CALLBACK_CATALOG_SAVE_FAILED" in caplog.text
    assert "NameError" not in caplog.text
    assert len(session.calls) == 1
    assert "Не удалось сохранить объект" in session.calls[0][1]["json"]["text"]
    assert draft_updates == []
    assert vk_calls == []


def test_catalog_add_does_not_overwrite_atomic_vk_delivery_status(monkeypatch):
    draft_updates = []
    edits = []
    monkeypatch.setattr(callbacks, "_catalog_vk_outbox_enabled", lambda: True)
    monkeypatch.setattr(callbacks, "invalidate_listing_ui_session", lambda *a, **k: None)
    monkeypatch.setattr(
        callbacks, "create_or_update_property_from_draft",
        lambda **kwargs: {
            "property_id": "11111111-1111-4111-8111-111111111111",
            "source_listing_id": "22222222-2222-4222-8222-222222222222",
            "vk_delivery": {
                "id": "44444444-4444-4444-8444-444444444444",
                "status": "pending",
            },
        },
    )
    monkeypatch.setattr(
        callbacks, "update_listing_draft",
        lambda *a, **k: draft_updates.append((a, k)),
    )
    monkeypatch.setattr(
        callbacks, "_edit_control_message",
        lambda *a, **k: edits.append((a, k)),
    )

    result = callbacks._prepare_property_catalog_add(
        token="test-token", chat_id="123", draft_id="33333333-3333-4333-8333-333333333333",
        actor={"id": 7}, payload={}, result={"title": "Дом"}, send_to_vk=True,
    )

    assert result["status"] == "pending"
    assert result["delivery_id"] == "44444444-4444-4444-8444-444444444444"
    # The catalog transaction already persisted pending + delivery_id. A worker
    # can finish before this callback returns, so a second stale write is unsafe.
    assert draft_updates == []


@pytest.mark.parametrize(("attempts", "retryable"), [(2, True), (3, False)])
def test_catalog_add_reports_vk_retry_budget_accurately(monkeypatch, attempts, retryable):
    edits = []
    monkeypatch.setattr(callbacks, "_catalog_vk_outbox_enabled", lambda: True)
    monkeypatch.setattr(callbacks, "invalidate_listing_ui_session", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "link_draft_media_to_property", lambda *a, **k: None)
    monkeypatch.setattr(
        callbacks, "create_or_update_property_from_draft",
        lambda **kwargs: {
            "property_id": "11111111-1111-4111-8111-111111111111",
            "source_listing_id": "22222222-2222-4222-8222-222222222222",
            "vk_delivery": {
                "id": "44444444-4444-4444-8444-444444444444",
                "status": "error",
                "attempts": attempts,
            },
        },
    )
    monkeypatch.setattr(callbacks, "update_listing_draft", lambda *a, **k: True)
    monkeypatch.setattr(
        callbacks, "_edit_control_message",
        lambda *a, **k: edits.append((a, k)),
    )

    result = callbacks._prepare_property_catalog_add(
        token="test-token", chat_id="123", draft_id="33333333-3333-4333-8333-333333333333",
        actor={"id": 7}, payload={}, result={"title": "Дом"}, send_to_vk=True,
    )

    assert result["retryable"] is retryable
    if retryable:
        assert "автоматически после паузы" in result["text"]
        assert "ожидает автоматического повтора" in edits[0][0][2]
    else:
        assert "автоматический повтор не выполняется" in result["text"]
        assert "требуется ручная проверка" in edits[0][0][2]


def test_catalog_add_enqueue_failure_reports_no_automatic_retry(monkeypatch):
    edits = []
    draft_updates = []
    monkeypatch.setattr(callbacks, "_catalog_vk_outbox_enabled", lambda: True)
    monkeypatch.setattr(callbacks, "invalidate_listing_ui_session", lambda *a, **k: None)
    monkeypatch.setattr(callbacks, "link_draft_media_to_property", lambda *a, **k: None)
    monkeypatch.setattr(
        callbacks, "create_or_update_property_from_draft",
        lambda **kwargs: {
            "property_id": "11111111-1111-4111-8111-111111111111",
            "source_listing_id": "22222222-2222-4222-8222-222222222222",
            "vk_delivery_error": "simulated outbox insert failure",
        },
    )
    monkeypatch.setattr(
        callbacks, "update_listing_draft",
        lambda *a, **k: draft_updates.append((a, k)) or True,
    )
    monkeypatch.setattr(
        callbacks, "_edit_control_message",
        lambda *a, **k: edits.append((a, k)),
    )

    result = callbacks._prepare_property_catalog_add(
        token="test-token", chat_id="123", draft_id="33333333-3333-4333-8333-333333333333",
        actor={"id": 7}, payload={}, result={"title": "Дом"}, send_to_vk=True,
    )

    assert result["status"] == "error"
    assert "Автоматического повтора нет" in result["text"]
    assert "ручная проверка причины" in result["text"]
    assert "задача не создана" in edits[0][0][2]
    assert draft_updates[0][1]["changes"]["vk_status"] == "error"




def test_catalog_vk_schedule_uses_unique_lease_owner_for_same_actor(monkeypatch):
    from team_worker_api import schedule_catalog_vk_delivery

    scheduled = []
    monkeypatch.setattr(
        "team_worker_api.schedule_catalog_vk_delivery",
        lambda worker: scheduled.append(worker) or True,
    )
    result = {"status": "pending", "delivery_id": "delivery-1"}
    actor = {"id": 7}

    callbacks._schedule_catalog_vk_delivery_if_queued(result, actor)
    callbacks._schedule_catalog_vk_delivery_if_queued(result, actor)

    assert len(scheduled) == 2
    assert scheduled[0].startswith("catalog-7-")
    assert scheduled[1].startswith("catalog-7-")
    assert scheduled[0] != scheduled[1]
