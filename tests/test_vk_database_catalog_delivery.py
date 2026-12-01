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


def test_catalog_vk_status_failure_prevents_vk_send(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "true")
    monkeypatch.setattr(vk_database, "_token", lambda: "vk-token")
    monkeypatch.setattr(vk_database, "VK_DB_GROUP_ID", "123")
    monkeypatch.setattr(vk_database, "_refresh_catalog_from_database_draft", lambda draft: True)
    monkeypatch.setattr(vk_database, "get_source_listing_vk_status", lambda source_id: {"status": "pending", "error": None, "message_ids": []})
    monkeypatch.setattr(vk_database, "_persist_catalog_vk_status", lambda *a, **k: False)
    monkeypatch.setattr(
        vk_database.requests, "post",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("VK API must not be called")),
    )
    messages = []
    monkeypatch.setattr(
        vk_database, "_telegram_send",
        lambda token, chat, text, keyboard=None: messages.append(text) or "sent",
    )

    draft = {
        "status": "editing",
        "property_source_listing_id": "22222222-2222-4222-8222-222222222222",
    }
    result = vk_database._send_database_draft("telegram-token", "123", "draft-1", draft)

    assert result == "sent"
    assert draft["status"] == "editing"
    assert "В VK ничего не отправлял" in messages[0]



def test_catalog_sent_status_blocks_repeated_vk_send_after_restart(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "true")
    monkeypatch.setattr(vk_database, "_refresh_catalog_from_database_draft", lambda draft: True)
    monkeypatch.setattr(vk_database, "get_source_listing_vk_status", lambda source_id: {
        "status": "sent", "error": None, "message_ids": ["123"],
    })
    messages = []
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
