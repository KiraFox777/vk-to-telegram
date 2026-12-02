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
        (listing_id, property_id, "ready", "sent"),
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
    assert cursor.params[0] == ("sent", None, '["123", "124"]', str(listing_id))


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
    assert property_catalog.normalize_address("Москва, ул. Ёлочная, д. 5") == "москваулелочнаяд5"
    assert property_catalog._rooms("2-комнатная") == 2
    assert property_catalog._number("52,5 м²") == 52.5
    assert property_catalog._phone("+7 (999) 123-45-67") == "79991234567"


def test_duplicate_matching_requires_address_rooms_and_area_or_phone():
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    cursor = Cursor([(
        property_id, "Москва, ул. Тестовая, 1", "2", "50", "3", "9",
        listing_id, "avito", "https://www.avito.ru/item/123",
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
        listing_id, "avito", "https://www.avito.ru/item/123",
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



def test_get_property_vk_publications_excludes_current_source_listing():
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    current_listing = UUID("22222222-2222-4222-8222-222222222222")
    previous_listing = UUID("33333333-3333-4333-8333-333333333333")
    cursor = Cursor([(
        previous_listing, "avito", "sent", ["123"], "https://www.avito.ru/item/1",
    )])
    result = property_catalog.get_property_vk_publications(
        str(property_id), exclude_source_listing_id=str(current_listing),
        connection=Database(cursor),
    )
    assert result[0]["source_listing_id"] == str(previous_listing)
    assert "vk_status IN ('sent', 'sending', 'unknown')" in cursor.queries[0]
    assert cursor.params[0] == (str(property_id), str(current_listing), str(current_listing))


def test_atomic_vk_delivery_claim_updates_only_pending_or_error_status():
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    cursor = Cursor([(property_id,), None, ("sending",)])
    claim = property_catalog.claim_source_listing_vk_delivery(
        str(listing_id), connection=Database(cursor),
    )

    assert claim == {"claimed": True, "status": "sending", "error": None}
    assert "FOR UPDATE" in cursor.queries[0]
    assert "pg_advisory_xact_lock" in cursor.queries[1]
    assert "vk_status IN ('sent', 'sending', 'unknown')" in cursor.queries[2]
    assert "vk_status IN ('pending', 'error')" in cursor.queries[3]


@pytest.mark.parametrize("status", ["sent", "sending", "unknown", "blocked"])
def test_atomic_vk_delivery_claim_does_not_reclaim_unsafe_states(status):
    listing_id = UUID("22222222-2222-4222-8222-222222222222")
    property_id = UUID("11111111-1111-4111-8111-111111111111")
    cursor = Cursor([(property_id,), None, None, None, (status, "previous result")])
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
    assert "property_id = %s AND id <> %s" in cursor.queries[1]
    assert "UPDATE source_listings" in cursor.queries[2]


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
