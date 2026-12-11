import inspect
import json
from uuid import UUID

import pytest

import property_catalog


class Cursor:
    def __init__(self, rows):
        self.rows = list(rows)
        self.queries = []
        self.params = []

    def execute(self, query, params=None):
        self.queries.append(query)
        self.params.append(params)

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        rows = self.rows
        self.rows = []
        return rows


class Database:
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


@pytest.mark.parametrize(
    ("url", "source", "normalized"),
    [
        ("https://www.avito.ru/item/123?utm_source=x", "avito", "https://www.avito.ru/item/123"),
        ("https://m.cian.ru/rent/flat/123/", "cian", "https://m.cian.ru/rent/flat/123"),
        ("https://youla.ru/item/123?from=share", "youla", "https://youla.ru/item/123"),
    ],
)
def test_normalize_source_url(url, source, normalized):
    actual_source, original, actual_normalized = property_catalog.normalize_source_url(url)
    assert actual_source == source
    assert original == url
    assert actual_normalized == normalized


@pytest.mark.parametrize(
    "url",
    [
        "http://www.avito.ru/item/1",
        "https://example.com/item/1",
        "https://user:pass@www.avito.ru/item/1",
        "https://www.avito.ru:8443/item/1",
    ],
)
def test_normalize_source_url_rejects_unsafe_or_unknown_urls(url):
    with pytest.raises(ValueError):
        property_catalog.normalize_source_url(url)


def test_create_property_and_source_listing_is_transactional_and_idempotent_by_source_url():
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([
        None,
        ("pending_upload", "pending"),
    ])
    db = Database(cursor)

    result = property_catalog.create_or_update_property_from_draft(
        user_id=7,
        draft={
            "source_url": "https://www.avito.ru/item/123",
            "title": "Дом",
            "price": "120000",
            "address": "Москва, улица Тестовая, 1",
            "rooms": "2",
            "foreigners_allowed": False,
            "phone": "+79990000000",
            "photos_count": 4,
            "telegram_photo_file_ids": ["private-file-id"],
            "description": "",
        },
        connection=db,
    )

    assert UUID(result["property_id"])
    assert UUID(result["source_listing_id"])
    assert result["source"] == "avito"
    assert result["is_new_property"] is True
    assert result["is_new_listing"] is True
    assert result["media_status"] == "pending_upload"
    assert result["vk_status"] == "pending"
    assert len(cursor.queries) == 6
    assert "pg_advisory_xact_lock" in cursor.queries[0]
    assert "SELECT id, property_id" in cursor.queries[1]
    assert "INSERT INTO properties" in cursor.queries[2]
    assert "foreigners_allowed" in cursor.queries[2]
    assert False in cursor.params[2]
    assert "INSERT INTO source_listings" in cursor.queries[3]
    assert "INSERT INTO property_events" in cursor.queries[4]
    assert "SELECT media_status, vk_status" in cursor.queries[5]
    listing_payload = json.loads(cursor.params[3][10])
    assert "telegram_photo_file_ids" not in listing_payload
    assert listing_payload["photos_count"] == 4


def test_existing_source_listing_updates_only_non_empty_fields_and_keeps_vk_status():
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([
        (listing_id, property_id, "ready", "sent", None, True),
        ("ready", "sent"),
    ])
    result = property_catalog.create_or_update_property_from_draft(
        user_id=7,
        draft={
            "source_url": "https://www.avito.ru/item/123?tracking=1",
            "title": "Новое название",
            "address": "",
            "price": None,
            "photos_count": 0,
        },
        connection=Database(cursor),
    )

    assert result["property_id"] == str(property_id)
    assert result["source_listing_id"] == str(listing_id)
    assert result["is_new_property"] is False
    assert result["is_new_listing"] is False
    assert result["media_status"] == "ready"
    assert result["vk_status"] == "sent"
    assert "UPDATE properties" not in "\n".join(cursor.queries)
    assert "UPDATE source_listings" in "\n".join(cursor.queries)


def test_vk_status_update_is_bound_to_source_listing_id():
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([(listing_id,)])
    changed = property_catalog.set_source_listing_vk_status(
        str(listing_id), status="sent", message_ids=[123, 124],
        connection=Database(cursor),
    )
    assert changed is True
    assert cursor.params[0] == (
        "sent", None, '["123", "124"]', '["123", "124"]',
        "sent", "send", '["123", "124"]', str(listing_id), None, None,
    )


def test_vk_status_update_can_require_current_sending_state():
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([])
    changed = property_catalog.set_source_listing_vk_status(
        str(listing_id), status="sent", message_ids=[123],
        expected_statuses=["sending"], connection=Database(cursor),
    )
    assert changed is False
    assert "vk_status = ANY(%s::text[])" in cursor.queries[0]
    assert cursor.params[0][-2:] == (["sending"], ["sending"])


def test_vk_status_rejects_unknown_state():
    with pytest.raises(ValueError, match="status"):
        property_catalog.set_source_listing_vk_status(
            "22222222-2222-4222-8222-222222222222",
            status="done",
            connection=Database(Cursor([])),
        )



def test_foreigners_eligibility_is_kept_as_boolean_for_property_filtering():
    assert property_catalog._nonempty_fields(
        {"foreigners_allowed": False}, ("foreigners_allowed",)
    ) == {"foreigners_allowed": False}
    assert property_catalog._nonempty_fields(
        {"foreigners_allowed": True}, ("foreigners_allowed",)
    ) == {"foreigners_allowed": True}


def test_normalize_address_and_candidate_numeric_helpers():
    assert property_catalog.normalize_address("Москва, ул. Ёлочная, д. 5") == "москваелочная5"
    assert property_catalog._rooms("2-комнатная") == 2
    assert property_catalog.normalize_address("Пенза, пр-т Победы, д. 12") == property_catalog.normalize_address("Пенза, проспект Победы, дом 12")
    assert property_catalog.normalize_address("ул. Суворова, 10") == property_catalog.normalize_address("улица Суворова, 10")
    assert property_catalog._room_key("Студия") == "studio"
    assert property_catalog._room_key("Дом") == "house"
    assert property_catalog._room_key("Комната") == "room"
    assert property_catalog._room_key("2х комнатная") == "rooms:2"
    assert property_catalog._number("52,5 м²") == 52.5
    assert property_catalog._phone("+7 (999) 123-45-67") == "79991234567"


def test_duplicate_matching_requires_address_rooms_and_area_or_phone():
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([(
        property_id, "Москва, ул. Тестовая, 1", "2", "50", "3", "9",
        "Квартира", listing_id, "avito", "https://www.avito.ru/item/123",
        "Квартира", "120000", "+79990000000", "2026-11-30T12:00:00Z", 5,
    )])
    candidates = property_catalog.find_duplicate_candidates(
        draft={
            "source_url": "https://www.cian.ru/rent/flat/42",
            "address": "Москва ул Тестовая 1",
            "rooms": "2 комнаты",
            "area": "54",
            "phone": "+79990000000",
        },
        connection=Database(cursor),
    )
    assert len(candidates) == 1
    assert candidates[0]["property_id"] == str(property_id)
    assert candidates[0]["score"] == 100
    assert "NOT EXISTS" in cursor.queries[0]


@pytest.mark.parametrize(
    ("room_value", "property_type", "expected_key"),
    [
        ("Студия", "Квартира", "studio"),
        ("Дом", "Дом", "house"),
        ("Комната", "Комната", "room"),
        ("2х комнатная", "Квартира", "rooms:2"),
    ],
)
def test_duplicate_matching_supports_non_numeric_property_kinds(
    room_value, property_type, expected_key,
):
    assert property_catalog._room_key(room_value, property_type) == expected_key


@pytest.mark.parametrize(
    ("rooms", "property_type"),
    [("Студия", "Квартира"), ("Дом", "Дом"), ("Комната", "Комната")],
)
def test_duplicate_candidate_query_returns_categorical_matches(rooms, property_type):
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([(
        property_id, "Пенза, улица Тестовая, 1", rooms, "40", "1", "5",
        property_type, listing_id, "avito", "https://www.avito.ru/item/123",
        "Объект", "100000", "+79990000000", "2026-11-30T12:00:00Z", 2,
    )])
    candidates = property_catalog.find_duplicate_candidates(
        draft={
            "source_url": "https://www.cian.ru/rent/flat/42",
            "address": "Пенза, ул. Тестовая, 1",
            "rooms": rooms,
            "property_type": property_type,
            "area": "40",
        },
        connection=Database(cursor),
    )
    assert len(candidates) == 1
    assert candidates[0]["property_id"] == str(property_id)
    assert "area" in candidates[0]["match_reasons"]


def test_duplicate_matching_never_uses_address_alone():
    assert property_catalog.find_duplicate_candidates(
        draft={
            "source_url": "https://www.cian.ru/rent/flat/42",
            "address": "Москва, ул. Тестовая, 1",
        },
        connection=Database(Cursor([])),
    ) == []


def test_duplicate_matching_respects_user_rejected_candidates():
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([(
        property_id, "Москва, ул. Тестовая, 1", "2", "50", "3", "9",
        "Квартира", listing_id, "avito", "https://www.avito.ru/item/123",
        "Квартира", "120000", "+79990000000", "2026-11-30T12:00:00Z", 5,
    )])
    candidates = property_catalog.find_duplicate_candidates(
        draft={
            "source_url": "https://www.cian.ru/rent/flat/42",
            "address": "Москва, ул. Тестовая, 1",
            "rooms": "2",
            "area": "50",
            "phone": "+79990000000",
        },
        excluded_property_ids=[str(property_id)],
        connection=Database(cursor),
    )
    assert candidates == []


def test_new_source_listing_can_be_linked_to_user_selected_existing_property():
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    cursor = Cursor([
        None,
        (property_id,),
        ("pending_upload", "pending"),
    ])
    result = property_catalog.create_or_update_property_from_draft(
        user_id=7,
        target_property_id=str(property_id),
        draft={
            "source_url": "https://www.cian.ru/rent/flat/42",
            "address": "Москва, ул. Тестовая, 1",
            "rooms": 2,
            "area": 50,
            "photos_count": 2,
        },
        connection=Database(cursor),
    )
    assert result["property_id"] == str(property_id)
    assert result["is_new_property"] is False
    assert result["is_new_listing"] is True
    assert "INSERT INTO properties" not in "\n".join(cursor.queries)
    assert "INSERT INTO source_listings" in "\n".join(cursor.queries)




def test_catalog_vk_source_status_update_requires_live_owned_outbox_lease():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([(delivery_id,), (listing_id,)])
    changed = property_catalog.set_catalog_vk_delivery_source_status(
        str(delivery_id), "worker-test", str(listing_id),
        status="unknown", error="test", message_ids=["123"],
        expected_outbox_statuses=["sending"],
        connection=Database(cursor),
    )

    assert changed is True
    assert "SELECT id" in cursor.queries[0]
    assert "FROM catalog_vk_outbox" in cursor.queries[0]
    assert "source_listing_id = %s" in cursor.queries[0]
    assert "status = ANY(%s::text[])" in cursor.queries[0]
    assert "lease_owner = %s" in cursor.queries[0]
    assert "lease_until > clock_timestamp()" in cursor.queries[0]
    assert "FOR UPDATE" in cursor.queries[0]
    assert "UPDATE source_listings" in cursor.queries[1]
    assert "CASE" in cursor.queries[1]
    assert "ELSE vk_message_ids" in cursor.queries[1]
    assert cursor.params[0] == (
        str(delivery_id), str(listing_id), ["sending"], "worker-test",
    )
    assert cursor.params[1] == (
        "unknown", "test", '["123"]', '["123"]', "unknown", "send", '["123"]',
        str(listing_id),
    )


def test_catalog_vk_source_status_update_preserves_message_ids_when_omitted():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([(delivery_id,), (listing_id,)])
    changed = property_catalog.set_catalog_vk_delivery_source_status(
        str(delivery_id), "worker-test", str(listing_id),
        status="unknown", error="sender outcome uncertain",
        expected_outbox_statuses=["sending"],
        connection=Database(cursor),
    )

    assert changed is True
    assert "ELSE vk_message_ids" in cursor.queries[1]
    assert cursor.params[1] == (
        "unknown", "sender outcome uncertain", "[]", "[]", "unknown", "send",
        "[]", str(listing_id),
    )


def test_catalog_vk_source_status_update_rejects_invalid_outbox_status():
    with pytest.raises(ValueError, match="expected outbox status"):
        property_catalog.set_catalog_vk_delivery_source_status(
            "44444444-4444-4444-8444-444444444444",
            "worker-test",
            "22222222-2222-4222-8222-222222222222",
            status="unknown",
            expected_outbox_statuses=["unknown"],
            connection=Database(Cursor([])),
        )

def test_get_property_vk_publications_excludes_current_source_listing():
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    current_listing = UUID("22222222-2222-4222-8222-222222222222")
    previous_listing = UUID("33333333-3333-4333-8333-333333333333")
    cursor = Cursor([(
        previous_listing, "avito", "error", ["123"], "https://www.avito.ru/item/1",
    )])
    result = property_catalog.get_property_vk_publications(
        str(property_id), exclude_source_listing_id=str(current_listing),
        connection=Database(cursor),
    )
    assert result[0]["source_listing_id"] == str(previous_listing)
    assert "vk_status IN ('sent', 'sending', 'unknown')" in cursor.queries[0]
    assert "vk_sent_at IS NOT NULL" in cursor.queries[0]
    assert "jsonb_array_length(vk_message_ids)" in cursor.queries[0]
    assert cursor.params[0] == (str(property_id), str(current_listing), str(current_listing))


def test_atomic_vk_delivery_claim_updates_only_pending_or_error_status():
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    cursor = Cursor([(property_id,), (property_id,), None, ("sending",)])
    claim = property_catalog.claim_source_listing_vk_delivery(
        str(listing_id), connection=Database(cursor),
    )

    assert claim == {"claimed": True, "status": "sending", "error": None}
    assert "SELECT property_id FROM source_listings WHERE id = %s" in cursor.queries[0]
    assert "FOR UPDATE" not in cursor.queries[0]
    assert "pg_advisory_xact_lock" in cursor.queries[1]
    assert "FOR UPDATE" in cursor.queries[2]
    assert "vk_status IN ('sent', 'sending', 'unknown')" in cursor.queries[3]
    assert "vk_sent_at IS NOT NULL" in cursor.queries[3]
    assert "jsonb_array_length(vk_message_ids)" in cursor.queries[3]
    assert "vk_status IN ('pending', 'error')" in cursor.queries[4]


@pytest.mark.parametrize("status", ["sent", "sending", "unknown", "blocked"])
def test_atomic_vk_delivery_claim_does_not_reclaim_unsafe_states(status):
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    cursor = Cursor([(property_id,), (property_id,), None, None, (status, "previous result")])
    claim = property_catalog.claim_source_listing_vk_delivery(
        str(listing_id), connection=Database(cursor),
    )

    assert claim == {"claimed": False, "status": status, "error": "previous result"}
    assert "SELECT vk_status, vk_error" in cursor.queries[-1]


def test_atomic_vk_delivery_claim_blocks_a_second_source_for_same_property():
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    other_listing_id = UUID("33333333-3333-4333-8333-333333333333")
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    cursor = Cursor([
        (property_id,),
        (property_id,),
        (other_listing_id, "sending"),
        ("blocked",),
    ])
    claim = property_catalog.claim_source_listing_vk_delivery(
        str(listing_id), connection=Database(cursor),
    )

    assert claim == {
        "claimed": False,
        "status": "blocked",
        "error": (
            "Another source for this property already has a VK publication "
            "or an unresolved delivery (sending)"
        ),
    }
    assert "property_id = %s AND id <> %s" in cursor.queries[3]
    assert "UPDATE source_listings" in cursor.queries[4]


def test_atomic_vk_delivery_claim_fails_closed_when_property_changes_before_row_lock():
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    original_property_id = UUID("11111111-1111-4111-8111-111111111111")
    relinked_property_id = UUID("33333333-3333-4333-8333-333333333333")
    cursor = Cursor([(original_property_id,), (relinked_property_id,)])

    claim = property_catalog.claim_source_listing_vk_delivery(
        str(listing_id), connection=Database(cursor),
    )

    assert claim is None
    assert "pg_advisory_xact_lock" in cursor.queries[1]
    assert "FOR UPDATE" in cursor.queries[2]
    assert len(cursor.queries) == 3


def test_atomic_vk_delivery_claim_returns_none_for_missing_source_listing():
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([None])
    assert property_catalog.claim_source_listing_vk_delivery(
        str(listing_id), connection=Database(cursor),
    ) is None


def test_atomic_vk_delivery_claim_rejects_invalid_uuid():
    with pytest.raises(ValueError, match="UUID"):
        property_catalog.claim_source_listing_vk_delivery(
            "not-a-uuid", connection=Database(Cursor([])),
        )


def test_enqueue_catalog_vk_delivery_is_idempotent_and_stores_only_photo_file_ids():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    cursor = Cursor([(delivery_id, "pending", 0)])
    result = property_catalog.enqueue_catalog_vk_delivery(
        source_listing_id="22222222-2222-4222-8222-222222222222",
        property_id="11111111-1111-4111-8111-111111111111",
        user_id=7,
        telegram_chat_id="-100123",
        draft_id="draft-1",
        listing={
            "source_url": "https://www.avito.ru/item/1",
            "title": "Квартира",
            "photos": [b"must-not-be-persisted"],
        },
        telegram_photo_file_ids=["telegram-file-1"],
        connection=Database(cursor),
    )

    assert result == {
        "id": str(delivery_id), "status": "pending", "attempts": 0, "created": True,
    }
    assert "ON CONFLICT (source_listing_id)" in cursor.queries[0]
    assert "WHERE status IN ('pending', 'processing', 'sending', 'unknown')" in cursor.queries[0]
    assert "DO NOTHING" in cursor.queries[0]
    stored = json.loads(cursor.params[0][6])
    assert stored["telegram_photo_file_ids"] == ["telegram-file-1"]
    assert "photos" not in stored["listing"]
    initial_progress = json.loads(cursor.params[0][7])
    assert initial_progress["photo_count"] == 1
    assert initial_progress["next_photo_index"] == 0
    assert initial_progress["vk_attachments"] == []


def test_enqueue_catalog_vk_delivery_returns_existing_active_request():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    cursor = Cursor([None, (delivery_id, "sending", 1)])
    result = property_catalog.enqueue_catalog_vk_delivery(
        source_listing_id="22222222-2222-4222-8222-222222222222",
        property_id="11111111-1111-4111-8111-111111111111",
        user_id=7, telegram_chat_id="123", draft_id="draft-1",
        listing={"title": "Квартира"}, connection=Database(cursor),
    )
    assert result == {
        "id": str(delivery_id), "status": "sending", "attempts": 1, "created": False,
    }
    assert len(cursor.queries) == 2
    assert "UPDATE catalog_vk_outbox" not in cursor.queries[1]
    assert "status IN ('pending', 'processing', 'sending', 'unknown')" in cursor.queries[1]
    assert "ORDER BY created_at DESC, id DESC" in cursor.queries[1]


def test_claim_next_catalog_vk_delivery_uses_skip_locked_and_returns_payload():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    cursor = Cursor([(
        delivery_id, listing_id, property_id, 7, "123", "draft-1",
        {"listing": {"title": "Квартира"}, "telegram_photo_file_ids": []}, 1,
        {"photo_count": 0, "next_photo_index": 0, "vk_attachments": [],
         "photo_stats": {"expected": 0, "uploaded": 0, "failed": 0}},
    )])
    result = property_catalog.claim_next_catalog_vk_delivery(
        worker_id="worker-test", connection=Database(cursor),
    )
    assert result["id"] == str(delivery_id)
    assert result["source_listing_id"] == str(listing_id)
    assert result["property_id"] == str(property_id)
    assert result["payload"]["listing"]["title"] == "Квартира"
    assert result["result"]["photo_count"] == 0
    assert any("FOR UPDATE SKIP LOCKED" in query for query in cursor.queries)
    assert any("next_photo_index" in query and "attempts = CASE" in query for query in cursor.queries)
    expired_processing_recovery = cursor.queries[0]
    assert "lease_until IS NULL OR lease_until <= clock_timestamp()" in expired_processing_recovery
    assert "attempts = attempts + CASE" in expired_processing_recovery
    assert "next_photo_index" in expired_processing_recovery
    assert "photo_count" in expired_processing_recovery
    assert "attempts + CASE" in expired_processing_recovery
    assert "THEN 1 ELSE 0" in expired_processing_recovery
    assert "END < %s" in expired_processing_recovery
    assert "SET status = 'pending'" in expired_processing_recovery
    assert "SET status = 'error'" not in expired_processing_recovery
    assert cursor.params[0] == (3, 3)
    assert any("status = 'pending'" in query for query in cursor.queries)
    assert any("status = 'processing'" in query for query in cursor.queries)


def test_claim_next_catalog_vk_delivery_blocks_existing_publication_for_same_property():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    existing_listing_id = UUID("33333333-3333-4333-8333-333333333333")
    cursor = Cursor([
        (
            delivery_id, listing_id, property_id, 7, "123", "draft-1",
            {"listing": {"title": "Дубликат"}, "telegram_photo_file_ids": []},
            1, {"photo_count": 0, "next_photo_index": 0},
        ),
        (existing_listing_id, "error", "error"),
    ])

    result = property_catalog.claim_next_catalog_vk_delivery(
        worker_id="worker-test", connection=Database(cursor),
    )

    assert result is None
    assert any("pg_advisory_xact_lock" in query for query in cursor.queries)
    duplicate_check = next(
        query for query in cursor.queries
        if "FROM source_listings AS source" in query
    )
    assert "source.property_id = %s" in duplicate_check
    assert "source.vk_status IN ('sent', 'sending', 'unknown')" in duplicate_check
    assert "source.vk_sent_at IS NOT NULL" in duplicate_check
    assert "jsonb_array_length(source.vk_message_ids)" in duplicate_check
    assert "delivery.status IN ('processing', 'sending', 'sent', 'partial', 'unknown')" in duplicate_check
    assert any("SET status = 'blocked'" in query for query in cursor.queries)
    assert any("UPDATE source_listings" in query and "vk_status = 'blocked'" in query for query in cursor.queries)
    assert any("UPDATE listing_drafts" in query and "'blocked'" in query for query in cursor.queries)
    assert any("INSERT INTO catalog_vk_notification_outbox" in query for query in cursor.queries)


def test_mark_catalog_vk_delivery_sending_updates_source_under_same_lease():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([(listing_id,), (listing_id,)])
    changed = property_catalog.mark_catalog_vk_delivery_sending(
        str(delivery_id), worker_id="worker-test", connection=Database(cursor),
    )
    assert changed is True
    assert "status = 'processing'" in cursor.queries[0]
    assert "lease_owner = %s AND lease_until > clock_timestamp()" in cursor.queries[0]
    assert "RETURNING source_listing_id" in cursor.queries[0]
    assert "UPDATE source_listings" in cursor.queries[1]
    assert "vk_status = 'sending'" in cursor.queries[1]
    assert "vk_status IN ('pending', 'error', 'sent')" in cursor.queries[1]


def test_mark_catalog_vk_delivery_sending_rejects_source_state_conflict():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([(listing_id,), None])
    changed = property_catalog.mark_catalog_vk_delivery_sending(
        str(delivery_id), worker_id="worker-test", connection=Database(cursor),
    )
    assert changed is False
    assert len(cursor.queries) == 2


def test_renew_catalog_vk_delivery_lease_requires_live_sending_owner():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    cursor = Cursor([(delivery_id,)])
    renewed = property_catalog.renew_catalog_vk_delivery_lease(
        str(delivery_id), worker_id="worker-test", lease_seconds=300,
        connection=Database(cursor),
    )
    assert renewed is True
    query = cursor.queries[0]
    assert "status IN ('processing', 'sending')" in query
    assert "lease_owner = %s" in query
    assert "lease_until > clock_timestamp()" in query
    assert "lease_until = clock_timestamp()" in query
    assert cursor.params[0] == (300, str(delivery_id), "worker-test")


def test_renew_catalog_vk_delivery_lease_rejects_invalid_worker():
    with pytest.raises(ValueError, match="worker_id"):
        property_catalog.renew_catalog_vk_delivery_lease(
            "44444444-4444-4444-8444-444444444444",
            worker_id="",
            connection=Database(Cursor([])),
        )

@pytest.mark.parametrize("status", ["sent", "partial", "error", "unknown", "blocked"])
def test_finish_catalog_vk_delivery_persists_terminal_or_retryable_state(status):
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    cursor = Cursor([(delivery_id, "draft-1", 7, status != "error")])
    changed = property_catalog.finish_catalog_vk_delivery(
        str(delivery_id), worker_id="worker-test", status=status,
        result={"photos_uploaded": 2, "vk_message_ids": ["vk-message-1"]},
        error="test error", connection=Database(cursor),
    )
    assert changed is True
    assert "status IN ('processing', 'sending')" in cursor.queries[0]
    assert "lease_owner = %s" in cursor.queries[0]
    if status == "error":
        # A final text-send attempt is counted when claimed after photo steps;
        # finalization must not count the same attempt a second time.
        expected_attempt_guard = "WHEN %s = 'error' AND status = 'processing'"
        progress_guard = "COALESCE((result->>'next_photo_index')::integer, 0)"
        photo_count_guard = "COALESCE((result->>'photo_count')::integer, 0)"
        assert cursor.queries[0].count(expected_attempt_guard) == 2
        assert cursor.queries[0].count(progress_guard) == 2
        assert cursor.queries[0].count(photo_count_guard) == 2
    assert "lease_until > clock_timestamp()" in cursor.queries[0]
    assert "next_photo_index" in cursor.queries[0]
    assert "photo_count" in cursor.queries[0]
    assert "RETURNING source_listing_id" in cursor.queries[0]
    assert cursor.params[0][0] == status
    assert json.loads(cursor.params[0][1]) == {
        "photos_uploaded": 2, "vk_message_ids": ["vk-message-1"],
    }
    assert "UPDATE source_listings" in cursor.queries[1]
    expected_source_status = "sent" if status == "partial" else status
    assert cursor.params[1][0] == expected_source_status
    assert cursor.params[1][1] == "test error"
    assert json.loads(cursor.params[1][2]) == ["vk-message-1"]
    assert "vk_sent_at = CASE" in cursor.queries[1]
    assert cursor.params[1][4] == status
    assert cursor.params[1][5] == json.dumps({"photos_uploaded": 2, "vk_message_ids": ["vk-message-1"]})
    assert "UPDATE listing_drafts" in cursor.queries[2]
    assert cursor.params[2] == (status, "draft-1", 7)
    if status == "error":
        # Retryable errors must not consume the one durable owner-notice slot.
        assert len(cursor.queries) == 3
        assert "INSERT INTO catalog_vk_notification_outbox" not in "\\n".join(cursor.queries)
    else:
        assert "INSERT INTO catalog_vk_notification_outbox" in cursor.queries[3]
        assert "ON CONFLICT (delivery_id) DO NOTHING" in cursor.queries[3]
        assert cursor.params[3][1] == property_catalog._catalog_vk_notification_text(status)
        assert cursor.params[3][2] == str(delivery_id)


def test_finish_catalog_vk_delivery_notifies_after_error_retry_budget_is_exhausted():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    cursor = Cursor([(delivery_id, "draft-1", 7, True)])
    changed = property_catalog.finish_catalog_vk_delivery(
        str(delivery_id), worker_id="worker-test", status="error",
        error="retry budget exhausted", connection=Database(cursor),
    )

    assert changed is True
    assert "completed_at IS NOT NULL" in cursor.queries[0]
    assert "INSERT INTO catalog_vk_notification_outbox" in cursor.queries[3]
    assert cursor.params[3][1] == property_catalog._catalog_vk_notification_text("error")


def test_finish_catalog_vk_delivery_does_not_touch_source_after_lease_conflict():
    cursor = Cursor([None])
    changed = property_catalog.finish_catalog_vk_delivery(
        "44444444-4444-4444-8444-444444444444",
        worker_id="stale-worker", status="unknown",
        result={"vk_message_ids": ["vk-message-1"]},
        connection=Database(cursor),
    )
    assert changed is False
    assert len(cursor.queries) == 1
    assert "RETURNING source_listing_id" in cursor.queries[0]
    # The source update must not run when the lease-fenced outbox update lost.
    assert not any("UPDATE source_listings" in query for query in cursor.queries)


def test_finish_catalog_vk_delivery_rejects_non_outbox_status():
    with pytest.raises(ValueError, match="status"):
        property_catalog.finish_catalog_vk_delivery(
            "44444444-4444-4444-8444-444444444444",
            worker_id="worker-test", status="done",
            connection=Database(Cursor([])),
        )



def test_update_catalog_vk_delivery_progress_releases_lease_for_next_photo():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    progress = {
        "photo_count": 2,
        "next_photo_index": 1,
        "vk_attachments": ["photo-1"],
        "photo_stats": {"expected": 2, "uploaded": 1, "failed": 0},
    }
    cursor = Cursor([(delivery_id,)])
    changed = property_catalog.update_catalog_vk_delivery_progress(
        str(delivery_id), worker_id="worker-test", result=progress,
        connection=Database(cursor),
    )
    assert changed is True
    assert "status = 'pending'" in cursor.queries[0]
    assert "status = 'processing'" in cursor.queries[0]
    assert "lease_until > clock_timestamp()" in cursor.queries[0]
    assert json.loads(cursor.params[0][0]) == progress



def test_enqueue_catalog_vk_delivery_does_not_reset_existing_active_progress():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    cursor = Cursor([None, (delivery_id, "pending", 1)])
    result = property_catalog.enqueue_catalog_vk_delivery(
        source_listing_id="22222222-2222-4222-8222-222222222222",
        property_id="11111111-1111-4111-8111-111111111111",
        user_id=7, telegram_chat_id="123", draft_id="draft-1",
        listing={"title": "Дом"},
        telegram_photo_file_ids=["photo-a", "photo-b"],
        connection=Database(cursor),
    )

    assert result == {
        "id": str(delivery_id), "status": "pending", "attempts": 1, "created": False,
    }
    assert len(cursor.queries) == 2
    assert "UPDATE catalog_vk_outbox" not in cursor.queries[1]
    assert "result = %s::jsonb" not in cursor.queries[1]


def test_enqueue_catalog_vk_delivery_creates_new_intent_after_terminal_error_history():
    delivery_id = UUID("55555555-5555-4555-8555-555555555555")
    cursor = Cursor([(delivery_id, "pending", 0)])
    result = property_catalog.enqueue_catalog_vk_delivery(
        source_listing_id="22222222-2222-4222-8222-222222222222",
        property_id="11111111-1111-4111-8111-111111111111",
        user_id=7, telegram_chat_id="123", draft_id="draft-2",
        listing={"title": "Повторная публикация"},
        connection=Database(cursor),
    )

    assert result == {
        "id": str(delivery_id), "status": "pending", "attempts": 0, "created": True,
    }
    assert len(cursor.queries) == 1
    assert "ON CONFLICT (source_listing_id)" in cursor.queries[0]
    assert "DO NOTHING" in cursor.queries[0]



def test_catalog_save_and_vk_outbox_insert_share_one_transaction():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    draft_id = "33333333-3333-4333-8333-333333333333"
    cursor = Cursor([
        None,
        ("pending_upload", "pending"),
        (delivery_id, "pending", 0),
        (draft_id,),
    ])
    result = property_catalog.create_or_update_property_from_draft(
        user_id=7,
        listing_draft_id=draft_id,
        draft={
            "source_url": "https://www.avito.ru/item/atomic-outbox",
            "title": "Дом",
            "address": "Пенза, улица Тестовая, 1",
            "photos_count": 1,
        },
        vk_delivery={
            "telegram_chat_id": "123",
            "draft_id": "33333333-3333-4333-8333-333333333333",
            "listing": {"title": "Дом", "source_url": "https://www.avito.ru/item/atomic-outbox"},
            "telegram_photo_file_ids": ["telegram-photo-1"],
        },
        connection=Database(cursor),
    )

    queries = cursor.queries
    event_index = next(i for i, query in enumerate(queries) if "INSERT INTO property_events" in query)
    savepoint_index = next(i for i, query in enumerate(queries) if "SAVEPOINT catalog_vk_outbox_enqueue" in query)
    outbox_index = next(i for i, query in enumerate(queries) if "INSERT INTO catalog_vk_outbox" in query)
    assert event_index < savepoint_index < outbox_index
    assert result["vk_delivery"] == {
        "id": str(delivery_id), "status": "pending", "attempts": 0, "created": True,
    }
    assert result["source_listing_id"] in str(cursor.params[outbox_index])
    draft_update_index = next(
        i for i, query in enumerate(queries) if "UPDATE listing_drafts" in query
    )
    assert outbox_index < draft_update_index
    assert cursor.params[draft_update_index][1:] == (draft_id, 7)
    draft_changes = json.loads(cursor.params[draft_update_index][0])
    assert draft_changes["property_id"] == result["property_id"]
    assert draft_changes["source_listing_id"] == result["source_listing_id"]
    assert draft_changes["catalog_status"] == "saved"
    assert draft_changes["vk_status"] == "pending"
    assert draft_changes["vk_delivery_id"] == str(delivery_id)



def test_recover_expired_catalog_vk_delivery_marks_source_and_outbox_unknown():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")

    class RecoveryCursor:
        def __init__(self):
            self.queries = []
            self.params = []
            self.fetchall_calls = 0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, query, params=None):
            self.queries.append(query)
            self.params.append(params)

        def fetchall(self):
            self.fetchall_calls += 1
            if self.fetchall_calls == 1:
                return [(
                    delivery_id, listing_id,
                    "33333333-3333-4333-8333-333333333333", 7, "123", "unknown",
                )]
            return [(delivery_id, "33333333-3333-4333-8333-333333333333", 7, "123", "unknown")]

    cursor = RecoveryCursor()
    recovered = property_catalog.recover_expired_catalog_vk_deliveries(
        connection=Database(cursor),
    )

    assert recovered == [{
        "id": str(delivery_id),
        "draft_id": "33333333-3333-4333-8333-333333333333",
        "user_id": 7,
        "telegram_chat_id": "123",
        "status": "unknown",
    }]
    assert "FOR UPDATE SKIP LOCKED" in cursor.queries[0]
    assert "status = 'sending'" in cursor.queries[0]
    assert "lease_until IS NULL OR lease_until <= clock_timestamp()" in cursor.queries[0]
    assert "status = 'processing'" in cursor.queries[0]
    assert "attempts >= %s" in cursor.queries[0]
    assert "UPDATE source_listings AS source" in cursor.queries[1]
    assert "WHEN delivery.status = 'sending' THEN 'unknown'" in cursor.queries[1]
    assert "ELSE 'error'" in cursor.queries[1]
    assert "UPDATE catalog_vk_outbox" in cursor.queries[2]
    assert "status = 'sending' THEN 'unknown' ELSE 'error'" in cursor.queries[2]
    assert "UPDATE listing_drafts AS draft" in cursor.queries[3]
    assert "jsonb_build_object('vk_status', delivery.status)" in cursor.queries[3]
    assert "INSERT INTO catalog_vk_notification_outbox" in cursor.queries[4]
    assert "draft.user_id = delivery.user_id" in cursor.queries[3]
    assert "INSERT INTO catalog_vk_notification_outbox" in cursor.queries[4]
    assert "ON CONFLICT (delivery_id) DO NOTHING" in cursor.queries[4]
    assert "lease_until IS NULL OR lease_until <= clock_timestamp()" in cursor.queries[0]
    assert "lease_until IS NULL OR lease_until <= clock_timestamp()" in cursor.queries[2]


def test_recover_expired_catalog_vk_processing_exhaustion_marks_error():
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")

    class RecoveryCursor:
        def __init__(self):
            self.queries = []
            self.params = []
            self.fetchall_calls = 0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, query, params=None):
            self.queries.append(query)
            self.params.append(params)

        def fetchall(self):
            self.fetchall_calls += 1
            if self.fetchall_calls == 1:
                return [(
                    delivery_id, listing_id,
                    "33333333-3333-4333-8333-333333333333", 7, "123", "error",
                )]
            return [(delivery_id, "33333333-3333-4333-8333-333333333333", 7, "123", "error")]

    cursor = RecoveryCursor()
    recovered = property_catalog.recover_expired_catalog_vk_deliveries(
        connection=Database(cursor),
    )
    assert recovered[0]["status"] == "error"
    assert "photo_count" in cursor.queries[0]
    assert "next_photo_index" in cursor.queries[0]
    assert "vk_status = CASE" in cursor.queries[1]
    assert "ELSE 'error'" in cursor.queries[1]
    assert "attempts = attempts + CASE" in cursor.queries[2]
    assert "UPDATE listing_drafts AS draft" in cursor.queries[3]
    assert "jsonb_build_object('vk_status', delivery.status)" in cursor.queries[3]



def test_claim_catalog_vk_notification_uses_skip_locked_and_live_lease():
    notice_id = UUID("55555555-5555-4555-8555-555555555555")
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    cursor = Cursor([(
        notice_id, delivery_id, "123", "VK: опубликовано", 2,
    )])
    notice = property_catalog.claim_next_catalog_vk_notification(
        worker_id="worker-test", connection=Database(cursor),
    )
    assert notice == {
        "id": str(notice_id), "delivery_id": str(delivery_id),
        "telegram_chat_id": "123", "message_text": "VK: опубликовано",
        "attempts": 2,
    }
    assert "FOR UPDATE SKIP LOCKED" in cursor.queries[1]
    assert "lease_until IS NULL OR lease_until <= clock_timestamp()" in cursor.queries[0]
    assert "status IN ('pending', 'error')" in cursor.queries[1]
    assert "attempts < 5" in cursor.queries[1]
    assert "lease_until =" in cursor.queries[1]


@pytest.mark.parametrize("status", ["sent", "error", "unknown", "failed"])
def test_finish_catalog_vk_notification_is_lease_fenced(status):
    notification_id = UUID("55555555-5555-4555-8555-555555555555")
    cursor = Cursor([(notification_id,)])
    changed = property_catalog.finish_catalog_vk_notification(
        str(notification_id), worker_id="worker-test", status=status,
        error="test outcome", retry_after_seconds=60,
        connection=Database(cursor),
    )
    assert changed is True
    query = cursor.queries[0]
    assert "status = 'sending'" in query
    assert "lease_owner = %s" in query
    assert "lease_until > clock_timestamp()" in query
    assert cursor.params[0][0] == status
    assert cursor.params[0][1] == status

def test_finish_catalog_vk_notification_preserves_long_server_retry_after():
    notice_id = UUID("55555555-5555-4555-8555-555555555555")
    cursor = Cursor([(notice_id,)])
    changed = property_catalog.finish_catalog_vk_notification(
        str(notice_id), worker_id="worker-test", status="error",
        retry_after_seconds=7200, connection=Database(cursor),
    )
    assert changed is True
    assert cursor.params[0][2] == 7200



def test_catalog_save_locks_existing_outbox_before_source_listing() -> None:
    delivery_id = UUID("44444444-4444-4444-8444-444444444444")
    draft_id = "33333333-3333-4333-8333-333333333333"
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    existing = (listing_id, property_id, "ready", "pending", None, False)
    cursor = Cursor([
        existing, (delivery_id, "pending"), existing,
        ("ready", "pending"),
        (delivery_id, "pending", 0),
        (draft_id,),
    ])
    result = property_catalog.create_or_update_property_from_draft(
        user_id=7,
        listing_draft_id=draft_id,
        draft={
            "source_url": "https://www.avito.ru/item/atomic-outbox-existing",
            "title": "Дом обновлён",
            "photos_count": 0,
        },
        vk_delivery={
            "telegram_chat_id": "123",
            "draft_id": draft_id,
            "listing": {"title": "Дом обновлён"},
            "telegram_photo_file_ids": [],
        },
        connection=Database(cursor),
    )
    outbox_lock = next(
        i for i, query in enumerate(cursor.queries)
        if "FROM catalog_vk_outbox" in query and "FOR UPDATE" in query
    )
    source_lock = next(
        i for i, query in enumerate(cursor.queries)
        if "FROM source_listings" in query and "FOR UPDATE" in query
    )
    outbox_write = next(
        i for i, query in enumerate(cursor.queries)
        if "INSERT INTO catalog_vk_outbox" in query
    )
    assert outbox_lock < source_lock < outbox_write
    assert result["source_listing_id"] == str(listing_id)
    assert result["vk_delivery"]["id"] == str(delivery_id)


@pytest.mark.parametrize(
    ("vk_status", "vk_sent_at", "outbox_status", "has_vk_message_ids"),
    [
        ("error", None, "processing", False),
        ("error", "2026-12-10T12:30:00+00:00", "error", False),
        ("sent", None, None, False),
        ("error", None, "error", True),
    ],
)
def test_property_relink_is_blocked_by_active_or_historical_vk_delivery(
    vk_status, vk_sent_at, outbox_status, has_vk_message_ids
):
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    target_property_id = UUID("99999999-9999-4999-8999-999999999999")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    delivery_row = (UUID("44444444-4444-4444-8444-444444444444"), outbox_status) if outbox_status else None
    cursor = Cursor([
        (listing_id, property_id, "ready", vk_status, vk_sent_at, has_vk_message_ids),
        delivery_row,
        (listing_id, property_id, "ready", vk_status, vk_sent_at, has_vk_message_ids),
    ])

    with pytest.raises(property_catalog.PropertyCatalogError, match="Cannot relink"):
        property_catalog.create_or_update_property_from_draft(
            user_id=7,
            target_property_id=str(target_property_id),
            draft={
                "source_url": "https://www.avito.ru/item/relink-protected",
                "address": "Пенза, улица Тестовая, 1",
                "photos_count": 0,
            },
            connection=Database(cursor),
        )

    outbox_lock = next(
        i for i, query in enumerate(cursor.queries)
        if "FROM catalog_vk_outbox" in query and "FOR UPDATE" in query
    )
    source_lock = next(
        i for i, query in enumerate(cursor.queries)
        if "FROM source_listings" in query and "FOR UPDATE" in query
    )
    assert outbox_lock < source_lock
    assert not any("UPDATE source_listings SET property_id" in query for query in cursor.queries)


def test_catalog_save_without_vk_enqueue_keeps_source_row_lock_path() -> None:
    source = inspect.getsource(property_catalog.create_or_update_property_from_draft)
    assert "if vk_delivery_request is not None or normalized_target is not None:" in source
    assert "FROM source_listings\n                        WHERE platform = %s AND normalized_url = %s\n                        FOR UPDATE" in source


def test_catalog_save_survives_missing_outbox_schema_when_lock_preflight_fails() -> None:
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    existing = (listing_id, property_id, "ready", "pending", None, False)

    class MissingOutboxCursor(Cursor):
        def execute(self, query, params=None):
            if "FROM catalog_vk_outbox" in query and "FOR UPDATE" in query:
                self.queries.append(query)
                self.params.append(params)
                raise RuntimeError("optional outbox schema unavailable")
            super().execute(query, params)

    cursor = MissingOutboxCursor([existing, existing, ("ready", "pending")])
    result = property_catalog.create_or_update_property_from_draft(
        user_id=7,
        draft={
            "source_url": "https://www.avito.ru/item/outbox-schema-missing",
            "title": "Дом",
            "photos_count": 0,
        },
        vk_delivery={
            "telegram_chat_id": "123",
            "draft_id": "33333333-3333-4333-8333-333333333333",
            "listing": {"title": "Дом"},
            "telegram_photo_file_ids": [],
        },
        connection=Database(cursor),
    )

    assert result["source_listing_id"] == str(listing_id)
    assert result["vk_delivery"] is None
    assert result["vk_delivery_error"] == "RuntimeError"
    assert any("ROLLBACK TO SAVEPOINT catalog_vk_outbox_lock" in q for q in cursor.queries)
    assert not any("INSERT INTO catalog_vk_outbox" in q for q in cursor.queries)



def test_get_source_listing_vk_status_returns_persisted_publication_time():
    from datetime import datetime, timezone

    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    sent_at = datetime(2026, 12, 10, 12, 30, tzinfo=timezone.utc)
    cursor = Cursor([("sent", None, '["123"]', sent_at)])
    result = property_catalog.get_source_listing_vk_status(
        str(listing_id), connection=Database(cursor),
    )
    assert result == {
        "status": "sent", "error": None, "message_ids": ["123"],
        "sent_at": sent_at.isoformat(),
    }
    assert "vk_sent_at" in cursor.queries[0]



def test_vk_edit_does_not_reset_original_publication_timestamp():
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([(listing_id,)])
    changed = property_catalog.set_source_listing_vk_status(
        str(listing_id), status="sent", message_ids=[123],
        publication_mode="edit", connection=Database(cursor),
    )
    assert changed is True
    assert "vk_sent_at = CASE" in cursor.queries[0]
    assert cursor.params[0][5] == "edit"



def test_vk_status_update_preserves_message_ids_when_omitted():
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([(listing_id,)])
    changed = property_catalog.set_source_listing_vk_status(
        str(listing_id), status="unknown", error="ambiguous",
        connection=Database(cursor),
    )
    assert changed is True
    assert "ELSE vk_message_ids" in cursor.queries[0]
    assert cursor.params[0][2:4] == ("[]", "[]")
