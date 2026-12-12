import pytest

import vk_database


def test_telegram_draft_sender_disables_redirects_by_default(monkeypatch):
    calls = []

    class Response:
        status_code = 200

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr(vk_database.requests, "post", fake_post)
    vk_database._telegram_send("test-token", 123, "test")

    assert len(calls) == 1
    assert calls[0][1]["allow_redirects"] is False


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



def test_outbox_managed_sender_does_not_reread_stale_source_status(monkeypatch):
    captured = {}

    def fake_send(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return {"status": "sent", "vk_message_ids": ["123"]}

    monkeypatch.setattr(vk_database, "_send_database_draft", fake_send)
    monkeypatch.setattr(
        vk_database, "get_source_listing_vk_status",
        lambda *a, **k: pytest.fail(
            "outbox-managed sender must not reread source status after remote send"
        ),
    )

    result = vk_database.send_catalog_listing_to_vk({
        "property_source_listing_id": "22222222-2222-4222-8222-222222222222",
        "_catalog_vk_outbox_managed": True,
    })

    assert result["status"] == "sent"
    assert result["vk_message_ids"] == ["123"]
    assert captured["kwargs"]["notify"] is False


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




def _prepare_outbox_repeat_send(monkeypatch, previous_vk):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "true")
    monkeypatch.setattr(vk_database, "_refresh_catalog_from_database_draft", lambda draft: True)
    monkeypatch.setattr(vk_database, "_token", lambda: "vk-token")
    monkeypatch.setattr(vk_database, "VK_DB_GROUP_ID", "123")
    monkeypatch.setattr(vk_database, "get_property_vk_publications", lambda *a, **k: [])
    monkeypatch.setattr(
        vk_database, "claim_source_listing_vk_delivery",
        lambda *a, **k: pytest.fail("outbox-managed sender must reuse the existing outbox claim"),
    )
    monkeypatch.setattr(vk_database, "get_source_listing_vk_status", lambda *_: previous_vk)
    monkeypatch.setattr(vk_database, "_persist_catalog_vk_status", lambda *a, **k: True)
    return {
        "status": "editing",
        "title": "Дом после правки",
        "property_id": "11111111-1111-4111-8111-111111111111",
        "property_source_listing_id": "22222222-2222-4222-8222-222222222222",
        "catalog_user_id": 7,
        "photos": [],
        "_vk_preuploaded_attachments": [],
        "_vk_photo_stats": {"expected": 0, "uploaded": 0, "failed": 0},
        "_catalog_vk_delivery_id": "33333333-3333-4333-8333-333333333333",
        "_catalog_vk_worker_id": "acceptance-worker",
        "_catalog_vk_outbox_managed": True,
    }


def test_outbox_repeat_edits_recent_vk_publication_in_place(monkeypatch):
    from datetime import datetime, timedelta, timezone

    previous = {
        "status": "sent", "message_ids": [987654],
        "sent_at": (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(),
    }
    draft = _prepare_outbox_repeat_send(monkeypatch, previous)
    edits = []
    monkeypatch.setattr(
        vk_database, "_edit_vk_message",
        lambda token, message_id, text, attachments=None: edits.append(
            (message_id, text, attachments),
        ) or True,
    )
    monkeypatch.setattr(
        vk_database, "_send_vk_message",
        lambda *a, **k: pytest.fail("recent publication must be edited, not resent"),
    )

    result = vk_database.send_catalog_listing_to_vk(draft)

    assert len(edits) == 1
    assert edits[0][0] == "987654"
    assert result["status"] == "sent"
    assert result["publication_mode"] == "edit"
    assert result["vk_message_ids"] == ["987654"]


def test_outbox_repeat_sends_new_vk_publication_after_24_hours(monkeypatch):
    from datetime import datetime, timedelta, timezone

    previous = {
        "status": "sent", "message_ids": [987654],
        "sent_at": (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat(),
    }
    draft = _prepare_outbox_repeat_send(monkeypatch, previous)
    sent = []
    monkeypatch.setattr(
        vk_database, "_send_vk_message",
        lambda token, text, attachments=None: sent.append(text) or 123456,
    )
    monkeypatch.setattr(
        vk_database, "_edit_vk_message",
        lambda *a, **k: pytest.fail("old publication must not be edited"),
    )

    result = vk_database.send_catalog_listing_to_vk(draft)

    assert len(sent) == 1
    assert result["status"] == "sent"
    assert result["publication_mode"] == "send"
    assert result["vk_message_ids"] == [123456]


def test_outbox_repeat_blocks_recent_publication_when_text_part_count_changes(monkeypatch):
    from datetime import datetime, timedelta, timezone

    previous = {
        "status": "sent", "message_ids": [987654],
        "sent_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
    }
    draft = _prepare_outbox_repeat_send(monkeypatch, previous)
    monkeypatch.setattr(vk_database, "_split_text", lambda text: ["part one", "part two"])
    monkeypatch.setattr(
        vk_database, "_edit_vk_message",
        lambda *a, **k: pytest.fail("mismatched message count must be blocked"),
    )
    monkeypatch.setattr(
        vk_database, "_send_vk_message",
        lambda *a, **k: pytest.fail("mismatched message count must not create a duplicate"),
    )

    result = vk_database.send_catalog_listing_to_vk(draft)

    assert result["status"] == "blocked"
    assert result["publication_mode"] == "edit"
    assert result["vk_message_ids"] == ["987654"]


def test_outbox_repeat_quarantines_uncertain_edit_without_new_send(monkeypatch):
    from datetime import datetime, timedelta, timezone

    previous = {
        "status": "sent", "message_ids": [987654],
        "sent_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
    }
    draft = _prepare_outbox_repeat_send(monkeypatch, previous)
    monkeypatch.setattr(
        vk_database, "_edit_vk_message",
        lambda *a, **k: (_ for _ in ()).throw(TimeoutError("ambiguous edit")),
    )
    monkeypatch.setattr(
        vk_database, "_send_vk_message",
        lambda *a, **k: pytest.fail("uncertain edit must never fall back to a new send"),
    )

    result = vk_database.send_catalog_listing_to_vk(draft)

    # The sender's UI-level ambiguous state is normalized to durable
    # outbox status "unknown" by team_worker_api before finalization.
    assert result["status"] == "send_unknown"
    assert result["publication_mode"] == "edit"
    assert result["vk_message_ids"] == ["987654"]


def test_edit_vk_message_uses_exact_existing_message_id_and_attachments(monkeypatch):
    calls = {}

    class Response:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"response": 1}

    monkeypatch.setattr(
        vk_database.requests, "post",
        lambda url, data, timeout, allow_redirects=True: calls.update(
            url=url, data=data, timeout=timeout, allow_redirects=allow_redirects,
        ) or Response(),
    )
    monkeypatch.setattr(vk_database, "VK_DB_GROUP_ID", "123")

    assert vk_database._edit_vk_message(
        "vk-token", "987654", "Updated listing", ["photo1", "photo2"],
    ) is True
    assert calls["url"] == "https://api.vk.com/method/messages.edit"
    assert calls["data"]["message_id"] == 987654
    assert calls["data"]["peer_id"] == vk_database.VK_DB_PEER_ID
    assert calls["data"]["attachment"] == "photo1,photo2"
    assert calls["data"]["group_id"] == 123
    assert calls["timeout"] == 30
    assert calls["allow_redirects"] is False



def test_outbox_repeat_fails_closed_when_previous_publication_lookup_fails(monkeypatch):
    draft = _prepare_outbox_repeat_send(monkeypatch, None)
    monkeypatch.setattr(
        vk_database, "get_source_listing_vk_status",
        lambda *_: (_ for _ in ()).throw(RuntimeError("database unavailable")),
    )
    monkeypatch.setattr(
        vk_database, "_send_vk_message",
        lambda *a, **k: pytest.fail("new VK send must not start when previous publication cannot be checked"),
    )
    monkeypatch.setattr(
        vk_database, "_edit_vk_message",
        lambda *a, **k: pytest.fail("edit must not start without previous publication state"),
    )

    result = vk_database.send_catalog_listing_to_vk(draft)

    assert result["status"] == "error"
    assert result["publication_mode"] == "send"
    assert "не удалось проверить предыдущую публикацию" in result["text"].lower()



def test_outbox_repeat_does_not_edit_recent_publication_with_partial_photo_restore(monkeypatch):
    from datetime import datetime, timedelta, timezone

    previous = {
        "status": "sent", "message_ids": [987654],
        "sent_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
    }
    draft = _prepare_outbox_repeat_send(monkeypatch, previous)
    draft["photos"] = ["telegram-file-id"]
    draft["_vk_preuploaded_attachments"] = []
    draft["_vk_photo_stats"] = {"expected": 1, "uploaded": 0, "failed": 1}
    monkeypatch.setattr(
        vk_database, "_edit_vk_message",
        lambda *a, **k: pytest.fail("partial photo restore must not alter existing VK attachments"),
    )
    monkeypatch.setattr(
        vk_database, "_send_vk_message",
        lambda *a, **k: pytest.fail("partial photo restore must not create another VK post"),
    )

    result = vk_database.send_catalog_listing_to_vk(draft)

    assert result["status"] == "blocked"
    assert result["publication_mode"] == "edit"
    assert result["vk_message_ids"] == ["987654"]


@pytest.mark.parametrize(
    ("sender", "args"),
    [
        (vk_database._send_vk_message, ("vk-token", "listing text")),
        (vk_database._edit_vk_message, ("vk-token", "123", "listing text")),
    ],
)
def test_vk_message_api_does_not_follow_redirects(monkeypatch, sender, args):
    calls = []

    class RedirectResponse:
        status_code = 307

        @staticmethod
        def raise_for_status():
            return None

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return RedirectResponse()

    monkeypatch.setattr(vk_database.requests, "post", fake_post)
    monkeypatch.setattr(vk_database, "VK_DB_GROUP_ID", "123")

    with pytest.raises(vk_database.VKSendUnknown, match="redirect"):
        sender(*args)

    assert len(calls) == 1
    assert calls[0][1]["allow_redirects"] is False
    assert "access_token" in calls[0][1]["data"]
