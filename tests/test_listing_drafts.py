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
    assert cursor.params[0] == ("published", '{"published_post_id": "42"}', str(draft_id), 7)
    assert "status = 'publishing'" in cursor.query
