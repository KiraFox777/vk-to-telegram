import json
from uuid import UUID

import pytest

import listing_drafts


class FakeCursor:
    def __init__(self, row=None):
        self.row = row
        self.query = ""
        self.queries = []
        self.params = None

    def execute(self, query, params=None):
        self.query = query
        self.queries.append(query)
        self.params = params

    def fetchone(self):
        return self.row


class FakeDatabase:
    def __init__(self, cursor):
        self._cursor = cursor
        self.closed = False

    def transaction(self):
        from contextlib import nullcontext
        return nullcontext()

    def cursor(self):
        from contextlib import nullcontext
        return nullcontext(self._cursor)

    def close(self):
        self.closed = True


def test_create_draft_is_job_idempotent_and_does_not_store_photo_bytes():
    draft_id = UUID("12345678-1234-5678-1234-123456789abc")
    cursor = FakeCursor(row=(draft_id,))
    db = FakeDatabase(cursor)
    result = listing_drafts.create_or_update_listing_draft(
        user_id=7,
        platform="telegram",
        job_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        payload={
            "title": "Дом",
            "photos": ["base64-photo-1", "base64-photo-2"],
            "photo_bytes": ["secret"],
        },
        connection=db,
    )
    assert result == str(draft_id)
    assert "ON CONFLICT (job_id)" in cursor.query
    assert "listing_drafts.user_id = EXCLUDED.user_id" in cursor.query
    persisted = json.loads(cursor.params[4])
    assert persisted == {"title": "Дом", "photos_count": 2}
    assert "base64-photo-1" not in cursor.params[4]
    assert "secret" not in cursor.params[4]


def test_create_draft_validates_owner_platform_and_job_uuid():
    with pytest.raises(ValueError, match="user_id"):
        listing_drafts.create_or_update_listing_draft(
            user_id=0, platform="telegram", payload={}
        )
    with pytest.raises(ValueError, match="platform"):
        listing_drafts.create_or_update_listing_draft(
            user_id=1, platform="vk_dm", payload={}
        )
    with pytest.raises(ValueError, match="job_id"):
        listing_drafts.create_or_update_listing_draft(
            user_id=1, platform="telegram", job_id="bad", payload={}
        )


def test_get_draft_is_owner_bound():
    draft_id = UUID("12345678-1234-5678-1234-123456789abc")
    cursor = FakeCursor(row=(
        draft_id, 7, None, "telegram", {"title": "Дом"}, "draft", None, None,
    ))
    result = listing_drafts.get_listing_draft(
        str(draft_id), user_id=7, connection=FakeDatabase(cursor)
    )
    assert result["id"] == str(draft_id)
    assert "WHERE id = %s AND user_id = %s" in cursor.query
    assert cursor.params == (str(draft_id), 7)


def test_update_draft_only_changes_owned_draft_in_draft_status():
    draft_id = UUID("12345678-1234-5678-1234-123456789abc")
    cursor = FakeCursor(row=(draft_id,))
    changed = listing_drafts.update_listing_draft(
        str(draft_id), user_id=7, changes={"price": "100"},
        connection=FakeDatabase(cursor),
    )
    assert changed is True
    assert "user_id = %s AND status = 'draft'" in cursor.query
    assert json.loads(cursor.params[0]) == {"price": "100"}


def test_complete_pending_listing_edit_appends_description_with_newline():
    draft_id = UUID("12345678-1234-5678-1234-123456789abc")
    payload = {
        "description": "Светлая квартира",
        "pending_edit": "description",
        "pending_edit_mode": "append",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    cursor = FakeCursor(row=(payload,))
    result = listing_drafts.complete_pending_listing_edit(
        str(draft_id), user_id=7, chat_id=123, value="Рядом парк",
        connection=FakeDatabase(cursor),
    )
    saved = json.loads(cursor.params[0])
    assert result["payload"]["description"] == "Светлая квартира\nРядом парк"
    assert saved["description"] == "Светлая квартира\nРядом парк"
    assert "pending_edit" not in saved
    assert "pending_edit_mode" not in saved


def test_complete_pending_listing_edit_prepends_and_replaces_text():
    draft_id = UUID("12345678-1234-5678-1234-123456789abc")
    base = {
        "title": "Старая строка",
        "pending_edit": "title",
        "telegram_control": {"chat_id": "123", "message_id": "456"},
    }
    prepend_cursor = FakeCursor(row=({**base, "pending_edit_mode": "prepend"},))
    prepended = listing_drafts.complete_pending_listing_edit(
        str(draft_id), user_id=7, chat_id=123, value="Новая часть",
        connection=FakeDatabase(prepend_cursor),
    )
    assert prepended["payload"]["title"] == "Новая часть Старая строка"

    replace_cursor = FakeCursor(row=(base,))
    replaced = listing_drafts.complete_pending_listing_edit(
        str(draft_id), user_id=7, chat_id=123, value="Полностью новое",
        connection=FakeDatabase(replace_cursor),
    )
    assert replaced["payload"]["title"] == "Полностью новое"


def test_control_message_reference_is_stored_in_draft_payload():
    draft_id = UUID("12345678-1234-5678-1234-123456789abc")
    cursor = FakeCursor(row=(draft_id,))
    changed = listing_drafts.set_listing_draft_control_message(
        str(draft_id), user_id=7, chat_id=123, message_id=456,
        connection=FakeDatabase(cursor),
    )
    assert changed is True
    assert json.loads(cursor.params[0]) == {
        "telegram_control": {"chat_id": "123", "message_id": "456"}
    }



def test_claim_listing_callback_is_owner_bound_and_action_is_one_shot():
    from uuid import UUID

    draft_id = UUID("12345678-1234-5678-1234-123456789abc")
    payload = {"telegram_control": {"chat_id": "123", "message_id": "456"}}
    cursor = FakeCursor(row=(payload, "draft"))
    db = FakeDatabase(cursor)
    result = listing_drafts.claim_listing_callback(
        str(draft_id), user_id=7, callback_id="callback-1",
        action="add_confirm", connection=db,
    )
    assert result["duplicate"] is False
    saved = json.loads(cursor.params[0])
    assert saved["processed_callback_ids"] == ["callback-1"]
    assert saved["processed_actions"] == ["add_confirm"]
    assert any("created_at > NOW() - INTERVAL '7 days'" in query for query in cursor.queries)
    assert any("FOR UPDATE" in query for query in cursor.queries)


def test_atomic_telegram_callback_claim_authenticates_actor_and_updates_draft_in_one_statement():
    draft_id = UUID("12345678-1234-5678-1234-567812345678")
    payload = {
        "telegram_control": {"chat_id": "123", "message_id": "456"},
        "processed_callback_ids": [],
        "processed_actions": [],
        "pending_edit": "price",
    }
    cursor = FakeCursor(row=(payload, "draft", 7, "admin", "Алексей", True))
    claimed = listing_drafts.claim_listing_callback_for_telegram(
        str(draft_id),
        telegram_user_id="987654",
        callback_id="callback-atomic",
        action="back",
        expected_chat_id="123",
        expected_message_id="456",
        connection=FakeDatabase(cursor),
    )
    assert claimed["duplicate"] is False
    assert claimed["actor"] == {
        "id": 7, "role": "admin", "display_name": "Алексей", "is_active": True,
    }
    assert claimed["status"] == "draft"
    assert len(cursor.queries) == 1
    query = cursor.query
    assert "UPDATE listing_drafts AS d" in query
    assert "JOIN users AS u" in query
    assert "i.platform = 'telegram'" in query
    assert "i.platform_user_id = %s" in query
    assert "u.is_active = TRUE" in query
    assert "d.user_id = u.id" in query
    assert "telegram_control" in query
    assert "processed_callback_ids" in query
    assert "processed_actions" in query
    assert "created_at > NOW() - INTERVAL '7 days'" in query
    assert "FOR UPDATE" not in query
    assert cursor.params[5] == str(draft_id)
    assert cursor.params[6] == "987654"
    assert cursor.params[-2:] == ("callback-atomic", "back")


def test_atomic_telegram_field_selection_does_not_arm_pending_edit():
    draft_id = UUID("12345678-1234-5678-1234-567812345678")
    payload = {
        "telegram_control": {"chat_id": "123", "message_id": "456"},
        "pending_edit": "older_pending_value",
        "pending_edit_mode": "append",
    }
    cursor = FakeCursor(row=(payload, "draft", 7, "admin", "Алексей", True))
    claimed = listing_drafts.claim_listing_callback_for_telegram(
        str(draft_id), telegram_user_id="987654", callback_id="callback-field",
        action="field", expected_chat_id="123", expected_message_id="456",
        connection=FakeDatabase(cursor),
    )
    assert claimed["duplicate"] is False
    # FakeCursor returns the fixture row unchanged; verify the SQL update removes stale state.
    assert "d.payload - 'pending_edit' - 'pending_edit_mode'" in cursor.query
    assert "'field', 'pick', 'district_select', 'foreigners_remove', 'foreigners_keep')" in cursor.query



@pytest.mark.parametrize("action", ["foreigners_remove", "foreigners_keep"])
def test_atomic_telegram_foreigner_confirmation_actions_are_allowed(action):
    cursor = FakeCursor(row=({}, "draft", 7, "admin", "Алексей", True))
    claimed = listing_drafts.claim_listing_callback_for_telegram(
        "12345678-1234-5678-1234-567812345678", telegram_user_id="987654",
        callback_id=f"callback-{action}", action=action,
        expected_chat_id="123", expected_message_id="456",
        connection=FakeDatabase(cursor),
    )
    assert claimed["duplicate"] is False
    assert len(cursor.queries) == 1


def test_atomic_telegram_back_clears_pending_edit_mode():
    cursor = FakeCursor(row=({}, "draft", 7, "admin", "Алексей", True))
    listing_drafts.claim_listing_callback_for_telegram(
        "12345678-1234-5678-1234-567812345678", telegram_user_id="987654",
        callback_id="callback-back", action="back", expected_chat_id="123",
        expected_message_id="456", connection=FakeDatabase(cursor),
    )
    assert "d.payload - 'pending_edit' - 'pending_edit_mode'" in cursor.query


def test_atomic_telegram_callback_claim_fails_closed_for_unknown_actor_or_draft():
    cursor = FakeCursor(row=None)
    claimed = listing_drafts.claim_listing_callback_for_telegram(
        "12345678-1234-5678-1234-567812345678",
        telegram_user_id="987654",
        callback_id="callback-unknown",
        action="edit",
        expected_chat_id="123",
        expected_message_id="456",
        connection=FakeDatabase(cursor),
    )
    assert claimed is None
    assert len(cursor.queries) == 1


def test_atomic_telegram_callback_claim_rejects_invalid_telegram_identity():
    with pytest.raises(ValueError, match="telegram_user_id"):
        listing_drafts.claim_listing_callback_for_telegram(
            "12345678-1234-5678-1234-567812345678",
            telegram_user_id="not-numeric",
            callback_id="callback-1",
            action="edit",
            expected_chat_id="123",
            expected_message_id="456",
            connection=FakeDatabase(FakeCursor()),
        )


def test_claim_listing_callback_rejects_unknown_action():
    with pytest.raises(ValueError, match="action"):
        listing_drafts.claim_listing_callback(
            "12345678-1234-5678-1234-567812345678",
            user_id=7, callback_id="callback-1", action="delete",
            connection=FakeDatabase(FakeCursor()),
        )



def test_publish_preview_token_is_owner_bound_and_expires_with_draft():
    draft_id = UUID("12345678-1234-5678-1234-567812345678")
    cursor = FakeCursor(row=(draft_id,))
    saved = listing_drafts.set_listing_draft_preview_token(
        str(draft_id), user_id=7, token="deadbeef",
        connection=FakeDatabase(cursor),
    )
    assert saved is True
    assert "created_at > NOW() - INTERVAL '7 days'" in cursor.query
    assert "status = 'draft'" in cursor.query
    assert json.loads(cursor.params[0]) == {"publish_preview_token": "deadbeef"}


def test_publish_action_claim_consumes_token_and_atomically_changes_status():
    draft_id = UUID("12345678-1234-5678-1234-567812345678")
    payload = {"publish_preview_token": "deadbeef", "title": "Дом"}
    cursor = FakeCursor(row=(payload, "draft"))
    claimed = listing_drafts.claim_listing_draft_action(
        str(draft_id), user_id=7, action="publish", token="deadbeef",
        connection=FakeDatabase(cursor),
    )
    assert claimed["title"] == "Дом"
    assert "publish_preview_token" not in claimed
    assert claimed["publish_status"] == "publishing"
    assert "FOR UPDATE" in cursor.queries[0]
    assert "SET status = 'publishing'" in cursor.queries[1]


def test_publish_action_claim_rejects_stale_preview_token():
    draft_id = UUID("12345678-1234-5678-1234-567812345678")
    cursor = FakeCursor(row=({"publish_preview_token": "newtoken"}, "draft"))
    claimed = listing_drafts.claim_listing_draft_action(
        str(draft_id), user_id=7, action="publish", token="oldtoken",
        connection=FakeDatabase(cursor),
    )
    assert claimed is None


def test_publish_action_finish_persists_published_status():
    draft_id = UUID("12345678-1234-5678-1234-567812345678")
    cursor = FakeCursor(row=(draft_id,))
    finished = listing_drafts.finish_listing_draft_action(
        str(draft_id), user_id=7, status="published",
        changes={"published_post_id": "42"},
        connection=FakeDatabase(cursor),
    )
    assert finished is True
    assert cursor.params == ("published", '{"published_post_id": "42"}', str(draft_id), 7)
    assert "status = 'publishing'" in cursor.query



def test_replace_listing_draft_media_metadata_accepts_empty_album():
    draft_id = UUID("12345678-1234-5678-1234-123456789abc")
    cursor = FakeCursor(row=(draft_id,))
    changed = listing_drafts.replace_listing_draft_media_metadata(
        str(draft_id), user_id=7, message_ids=[], file_ids=[],
        connection=FakeDatabase(cursor),
    )
    assert changed is True
    payload = json.loads(cursor.params[0])
    assert payload == {
        "telegram_media_message_ids": [],
        "telegram_photo_file_ids": [],
        "photos_count": 0,
    }
    assert "status = 'draft'" in cursor.query


def test_replace_listing_draft_media_metadata_rejects_mismatched_references():
    draft_id = UUID("12345678-1234-5678-1234-123456789abc")
    with pytest.raises(ValueError, match="must match"):
        listing_drafts.replace_listing_draft_media_metadata(
            str(draft_id), user_id=7,
            message_ids=[101], file_ids=[],
            connection=FakeDatabase(FakeCursor(row=(draft_id,))),
        )



def test_atomic_telegram_database_only_add_callback_action_is_allowed():
    cursor = FakeCursor(row=({}, "draft", 7, "admin", "Алексей", True))
    claimed = listing_drafts.claim_listing_callback_for_telegram(
        "12345678-1234-5678-1234-567812345678",
        telegram_user_id="987654",
        callback_id="callback-add-db",
        action="add_db",
        expected_chat_id="123",
        expected_message_id="456",
        connection=FakeDatabase(cursor),
    )
    assert claimed["duplicate"] is False
    assert len(cursor.queries) == 1
