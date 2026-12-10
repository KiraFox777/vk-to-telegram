import pytest

import vk_database


def test_database_vk_send_is_blocked_by_queue_runtime_policy(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "false")
    statuses = []
    messages = []
    monkeypatch.setattr(vk_database, "get_source_listing_vk_status", lambda source_id: {"status": "pending", "error": None, "message_ids": []})
    monkeypatch.setattr(
        vk_database, "_persist_catalog_vk_status",
        lambda draft, status, **kwargs: statuses.append((status, kwargs)) or True,
    )
    monkeypatch.setattr(
        vk_database, "_telegram_send",
        lambda token, chat, text, keyboard=None: messages.append(text) or "sent",
    )
    monkeypatch.setattr(
        vk_database.requests, "post",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("VK API must not be called")),
    )

    draft = {
        "status": "editing",
        "property_source_listing_id": "22222222-2222-4222-8222-222222222222",
    }
    result = vk_database._send_database_draft("telegram-token", "123", "draft-1", draft)

    assert result == "sent"
    assert draft["status"] == "blocked"
    assert statuses[0][0] == "blocked"
    assert "отключена" in messages[0]


def test_atomic_vk_claim_failure_prevents_vk_send(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "true")
    monkeypatch.setattr(vk_database, "_token", lambda: "vk-token")
    monkeypatch.setattr(vk_database, "VK_DB_GROUP_ID", "123")
    monkeypatch.setattr(vk_database, "_refresh_catalog_from_database_draft", lambda draft: True)
    monkeypatch.setattr(vk_database, "claim_source_listing_vk_delivery", lambda source_id: None)
    messages = []
    monkeypatch.setattr(
        vk_database, "_telegram_send",
        lambda token, chat, text, keyboard=None: messages.append(text) or "sent",
    )
    monkeypatch.setattr(
        vk_database, "_upload_message_photo",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("VK upload must not start")),
    )

    draft = {
        "status": "editing",
        "property_source_listing_id": "22222222-2222-4222-8222-222222222222",
    }
    result = vk_database._send_database_draft("telegram-token", "123", "draft-1", draft)

    assert result == "sent"
    assert draft["status"] == "editing"
    assert "не найдена" in messages[0]


def test_catalog_sent_status_blocks_repeated_vk_send_after_restart(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "true")
    monkeypatch.setattr(vk_database, "_refresh_catalog_from_database_draft", lambda draft: True)
    monkeypatch.setattr(vk_database, "_token", lambda: "vk-token")
    monkeypatch.setattr(vk_database, "VK_DB_GROUP_ID", "123")
    monkeypatch.setattr(vk_database, "claim_source_listing_vk_delivery", lambda source_id: {
        "claimed": False, "status": "sent", "error": None,
    })
    messages = []
    monkeypatch.setattr(
        vk_database, "_telegram_send",
        lambda token, chat, text, keyboard=None: messages.append(text) or "sent",
    )
    monkeypatch.setattr(
        vk_database, "_upload_message_photo",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("VK upload must not start")),
    )

    draft = {
        "status": "editing",
        "property_source_listing_id": "22222222-2222-4222-8222-222222222222",
    }
    result = vk_database._send_database_draft("telegram-token", "123", "draft-1", draft)

    assert result == "sent"
    assert draft["status"] == "sent"
    assert "уже отправлено" in messages[0]


def test_linked_property_with_existing_vk_post_blocks_duplicate_message(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "true")
    statuses = []
    messages = []
    monkeypatch.setattr(vk_database, "_refresh_catalog_from_database_draft", lambda draft: True)
    monkeypatch.setattr(vk_database, "get_property_vk_publications", lambda *a, **k: [
        {"status": "sent", "message_ids": ["123"]},
    ])
    monkeypatch.setattr(vk_database, "_persist_catalog_vk_status", lambda draft, status, **kwargs: statuses.append(status) or True)
    monkeypatch.setattr(vk_database, "_token", lambda: (_ for _ in ()).throw(AssertionError("must block before token/send")))
    monkeypatch.setattr(
        vk_database, "_telegram_send",
        lambda token, chat, text, keyboard=None: messages.append(text) or "sent",
    )

    draft = {
        "status": "editing",
        "property_id": "11111111-1111-4111-8111-111111111111",
        "property_source_listing_id": "22222222-2222-4222-8222-222222222222",
    }
    result = vk_database._send_database_draft("telegram-token", "123", "draft-1", draft)

    assert result == "sent"
    assert draft["status"] == "blocked"
    assert statuses == ["blocked"]
    assert "не создать дубль" in messages[0]



def test_catalog_sender_stops_after_vk_acceptance_when_message_id_checkpoint_fails(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "true")
    monkeypatch.setattr(vk_database, "_refresh_catalog_from_database_draft", lambda draft: True)
    monkeypatch.setattr(vk_database, "_token", lambda: "vk-token")
    monkeypatch.setattr(vk_database, "VK_DB_GROUP_ID", "123")
    monkeypatch.setattr(vk_database, "get_property_vk_publications", lambda *a, **k: [])
    monkeypatch.setattr(
        vk_database, "claim_source_listing_vk_delivery",
        lambda source_id: {"claimed": True, "status": "sending", "error": None},
    )
    monkeypatch.setattr(vk_database, "_split_text", lambda text: ["first chunk", "second chunk"])
    sent = []
    monkeypatch.setattr(
        vk_database, "_send_vk_message",
        lambda token, text, attachments=None: sent.append(text) or "vk-message-1",
    )
    checkpoints = []
    monkeypatch.setattr(
        vk_database, "_persist_catalog_vk_status",
        lambda draft, status, **kwargs: checkpoints.append((status, kwargs)) or False,
    )

    draft = {
        "status": "editing",
        "title": "Дом",
        "property_id": "11111111-1111-4111-8111-111111111111",
        "property_source_listing_id": "22222222-2222-4222-8222-222222222222",
        "_vk_preuploaded_attachments": [],
        "_vk_photo_stats": {"expected": 0, "uploaded": 0, "failed": 0},
    }
    result = vk_database._send_database_draft("", "", "draft-1", draft, notify=False)

    assert len(sent) == 1
    assert draft["status"] == "send_unknown"
    assert draft["_vk_message_ids"] == ["vk-message-1"]
    assert checkpoints == [("sending", {"message_ids": ["vk-message-1"], "expected_statuses": ["sending"]})]
    assert result["status"] == "send_unknown"
    assert "ID сообщения" in result["text"]


def test_persistent_catalog_send_returns_status_without_extra_telegram_message(monkeypatch):
    draft = {
        "status": "editing",
        "property_source_listing_id": "22222222-2222-4222-8222-222222222222",
    }
    monkeypatch.setattr(
        vk_database, "_send_database_draft",
        lambda token, chat, draft_id, actual, notify=True: {
            "status": "blocked", "text": "VK disabled",
        },
    )
    monkeypatch.setattr(
        vk_database, "get_source_listing_vk_status",
        lambda source_id: {"status": "blocked", "error": None, "message_ids": []},
    )
    monkeypatch.setattr(
        vk_database, "_telegram_send",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("persistent path must not send extra Telegram messages")),
    )

    result = vk_database.send_catalog_listing_to_vk(draft)

    assert result["status"] == "blocked"
    assert result["text"] == "VK disabled"


def test_catalog_sender_uses_preuploaded_attachments_without_uploading_again(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "true")
    monkeypatch.setattr(vk_database, "_refresh_catalog_from_database_draft", lambda draft: True)
    monkeypatch.setattr(vk_database, "_token", lambda: "vk-token")
    monkeypatch.setattr(vk_database, "VK_DB_GROUP_ID", "123")
    monkeypatch.setattr(vk_database, "claim_source_listing_vk_delivery", lambda source_id: {
        "claimed": True, "status": "sending", "error": None,
    })
    monkeypatch.setattr(vk_database, "get_property_vk_publications", lambda *a, **k: [])
    monkeypatch.setattr(
        vk_database, "_upload_message_photo",
        lambda *a, **k: pytest.fail("preuploaded VK attachments must not be uploaded twice"),
    )
    sent = []
    monkeypatch.setattr(
        vk_database, "_send_vk_message",
        lambda token, text, attachments=None: sent.append((text, attachments)) or "123",
    )
    monkeypatch.setattr(vk_database, "_persist_catalog_vk_status", lambda *a, **k: True)
    monkeypatch.setattr(
        vk_database, "get_source_listing_vk_status",
        lambda source_id: {"status": "sent", "error": None, "message_ids": ["123"]},
    )
    monkeypatch.setattr(vk_database, "_telegram_send", lambda *a, **k: "sent")

    result = vk_database.send_catalog_listing_to_vk({
        "status": "editing",
        "title": "Дом",
        "property_id": "11111111-1111-4111-8111-111111111111",
        "property_source_listing_id": "22222222-2222-4222-8222-222222222222",
        "catalog_user_id": 7,
        "photos": [],
        "_vk_preuploaded_attachments": ["photo-attachment-1"],
        "_vk_photo_stats": {"expected": 1, "uploaded": 1, "failed": 0},
    })

    assert result["status"] == "sent"
    assert result["photo_stats"] == {"expected": 1, "uploaded": 1, "failed": 0}
    assert sent[0][1] == ["photo-attachment-1"]

