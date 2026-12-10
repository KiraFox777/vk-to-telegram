"""Persistent listing draft repository shared by Telegram workflows.

Photo bytes are deliberately excluded from JSONB. They belong in media storage;
this module stores listing metadata and Telegram control-message references only.
"""
from __future__ import annotations

import json
import logging
import time
from uuid import UUID, uuid4

from database import connect

_logger = logging.getLogger("app")
_logger.setLevel(logging.INFO)


class ListingDraftError(RuntimeError):
    """A listing draft could not be safely created or updated."""


def _positive_id(value, field: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a positive integer")
    try:
        normalized = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a positive integer") from exc
    if normalized <= 0:
        raise ValueError(f"{field} must be a positive integer")
    return normalized


def _safe_payload(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    safe = dict(payload)
    photos = safe.pop("photos", None)
    if isinstance(photos, (list, tuple)):
        safe["photos_count"] = len(photos)
    # Never persist raw image bytes or worker base64 blobs in PostgreSQL JSONB.
    for key in ("photo_bytes", "photos_base64", "media_bytes"):
        safe.pop(key, None)
    return safe


def _with_connection(connection, operation):
    own_connection = connection is None
    db = connection or connect()
    try:
        return operation(db)
    finally:
        if own_connection:
            db.close()


def create_or_update_listing_draft(
    *, user_id: int, platform: str, payload: dict,
    job_id: str | None = None, connection=None,
) -> str:
    """Create one persistent draft per queue job; duplicate calls are idempotent."""
    owner_id = _positive_id(user_id, "user_id")
    normalized_platform = str(platform or "").strip().lower()
    if normalized_platform not in {"telegram", "vk"}:
        raise ValueError("platform must be telegram or vk")
    normalized_job_id = None
    if job_id is not None:
        try:
            normalized_job_id = str(UUID(str(job_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("job_id must be a valid UUID") from exc
    encoded = json.dumps(_safe_payload(payload), ensure_ascii=False)
    draft_id = uuid4()

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO listing_drafts (id, user_id, job_id, platform, payload, status)
                    VALUES (%s, %s, %s, %s, %s::jsonb, 'draft')
                    ON CONFLICT (job_id) WHERE job_id IS NOT NULL
                    DO UPDATE SET
                        payload = listing_drafts.payload || EXCLUDED.payload,
                        updated_at = NOW()
                    WHERE listing_drafts.user_id = EXCLUDED.user_id
                      AND listing_drafts.platform = EXCLUDED.platform
                    RETURNING id
                    """,
                    (draft_id, owner_id, normalized_job_id, normalized_platform, encoded),
                )
                row = cursor.fetchone()
                if not row:
                    raise ListingDraftError("Draft insert did not return an ID")
                return str(row[0])

    return _with_connection(connection, operation)


def get_listing_draft(
    draft_id: str, *, user_id: int, connection=None,
) -> dict | None:
    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc
    owner_id = _positive_id(user_id, "user_id")

    def operation(db):
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, user_id, job_id, platform, payload, status,
                       created_at, updated_at
                FROM listing_drafts
                WHERE id = %s AND user_id = %s
                """,
                (normalized_id, owner_id),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            keys = (
                "id", "user_id", "job_id", "platform", "payload", "status",
                "created_at", "updated_at",
            )
            result = dict(zip(keys, row))
            result["id"] = str(result["id"])
            if result["job_id"] is not None:
                result["job_id"] = str(result["job_id"])
            return result

    return _with_connection(connection, operation)


def update_listing_draft(
    draft_id: str, *, user_id: int, changes: dict, connection=None,
) -> bool:
    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc
    owner_id = _positive_id(user_id, "user_id")
    encoded = json.dumps(_safe_payload(changes), ensure_ascii=False)

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = (payload - 'publish_preview_token') || %s::jsonb,
                        updated_at = NOW()
                    WHERE id = %s AND user_id = %s AND status = 'draft'
                    RETURNING id
                    """,
                    (encoded, normalized_id, owner_id),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


def set_listing_draft_control_message(
    draft_id: str, *, user_id: int, chat_id: str | int,
    message_id: str | int, connection=None,
) -> bool:
    owner_id = _positive_id(user_id, "user_id")
    chat = str(chat_id).strip()
    message = str(message_id).strip()
    if not chat or not message:
        raise ValueError("chat_id and message_id are required")
    encoded = json.dumps({
        "telegram_control": {"chat_id": chat, "message_id": message}
    })

    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = (payload - 'publish_preview_token') || %s::jsonb,
                        updated_at = NOW()
                    WHERE id = %s AND user_id = %s
                    RETURNING id
                    """,
                    (encoded, normalized_id, owner_id),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)




def set_listing_draft_media_metadata(
    draft_id: str, *, user_id: int, message_ids: list[int | str],
    file_ids: list[str], connection=None,
) -> bool:
    """Persist Telegram album message IDs and photo file IDs in one transaction."""
    owner_id = _positive_id(user_id, "user_id")
    normalized_message_ids = [str(value).strip() for value in message_ids]
    normalized_file_ids = [str(value).strip() for value in file_ids[:10]]
    if not normalized_message_ids or any(not value for value in normalized_message_ids):
        raise ValueError("message_ids must contain non-empty IDs")
    if not normalized_file_ids or any(not value for value in normalized_file_ids):
        raise ValueError("file_ids must contain non-empty IDs")
    encoded = json.dumps({
        "telegram_media_message_ids": normalized_message_ids,
        "telegram_photo_file_ids": normalized_file_ids,
    })
    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = (payload - 'publish_preview_token') || %s::jsonb,
                        updated_at = NOW()
                    WHERE id = %s AND user_id = %s
                    RETURNING id
                    """,
                    (encoded, normalized_id, owner_id),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


def set_listing_draft_media_messages(
    draft_id: str, *, user_id: int, message_ids: list[int | str],
    connection=None,
) -> bool:
    owner_id = _positive_id(user_id, "user_id")
    normalized_ids = [str(value).strip() for value in message_ids]
    if not normalized_ids or any(not value for value in normalized_ids):
        raise ValueError("message_ids must contain non-empty IDs")
    encoded = json.dumps({"telegram_media_message_ids": normalized_ids})

    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = (payload - 'publish_preview_token') || %s::jsonb,
                        updated_at = NOW()
                    WHERE id = %s AND user_id = %s
                    RETURNING id
                    """,
                    (encoded, normalized_id, owner_id),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)



def replace_listing_draft_media_metadata(
    draft_id: str, *, user_id: int, message_ids: list[int | str],
    file_ids: list[str], connection=None,
) -> bool:
    """Replace the Telegram album references, including the valid empty state."""
    owner_id = _positive_id(user_id, "user_id")
    normalized_message_ids = [str(value).strip() for value in message_ids]
    normalized_file_ids = [str(value).strip() for value in file_ids]
    if len(normalized_message_ids) > 10 or len(normalized_file_ids) > 10:
        raise ValueError("Telegram album metadata exceeds the 10-photo limit")
    if any(not value for value in normalized_message_ids + normalized_file_ids):
        raise ValueError("Telegram album metadata contains an empty reference")
    if len(normalized_message_ids) != len(normalized_file_ids):
        raise ValueError("Telegram album message and photo references must match")
    encoded = json.dumps({
        "telegram_media_message_ids": normalized_message_ids,
        "telegram_photo_file_ids": normalized_file_ids,
        "photos_count": len(normalized_file_ids),
    })
    normalized_id = str(UUID(str(draft_id)))

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = (payload - 'publish_preview_token') || %s::jsonb,
                        updated_at = NOW()
                    WHERE id = %s AND user_id = %s AND status = 'draft'
                    RETURNING id
                    """,
                    (encoded, normalized_id, owner_id),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


def claim_listing_callback(
    draft_id: str, *, user_id: int, callback_id: str, action: str,
    expected_chat_id: str | int | None = None,
    expected_message_id: str | int | None = None,
    pending_field: str | None = None,
    connection=None,
) -> dict | None:
    """Atomically validate the control message and claim one callback."""
    owner_id = _positive_id(user_id, "user_id")
    callback = str(callback_id or "").strip()
    normalized_action = str(action or "").strip().lower()
    if not callback or len(callback) > 256:
        raise ValueError("callback_id must be a non-empty string up to 256 characters")
    if normalized_action not in {
        "publish", "edit", "add", "add_db", "field", "pick", "district_page", "district_select",
        "edit_replace", "edit_append", "edit_prepend", "back", "photos_add",
        "photos_done", "photos_remove", "photo_remove",
        "photos_clear_q", "photos_clear_confirm", "photos_clear", "photos_clear_cancel",
        "publish_confirm", "add_confirm", "duplicate_update",
        "duplicate_reject", "duplicate_new", "foreigners_remove", "foreigners_keep",
    }:
        raise ValueError("unsupported listing callback action")
    # Selecting a field now only opens its mode chooser. The actual pending
    # edit is armed after the user selects replace/append/prepend.
    if normalized_action == "field" and pending_field is not None:
        raise ValueError("field selection must not arm a pending edit")
    if normalized_action == "photos_add":
        pending_field = "photos_add"
    if pending_field is not None and pending_field not in EDITABLE_LISTING_FIELDS | {"photos_add"}:
        raise ValueError("unsupported pending field")
    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc

    def operation(db):
        started = time.perf_counter()
        select_ms = fetch_ms = payload_ms = update_ms = 0.0
        outcome = "error"
        try:
            with db.transaction():
                with db.cursor() as cursor:
                    phase = time.perf_counter()
                    cursor.execute(
                        """
                        SELECT payload, status
                        FROM listing_drafts
                        WHERE id = %s AND user_id = %s
                          AND created_at > NOW() - INTERVAL '7 days'
                        FOR UPDATE
                        """,
                        (normalized_id, owner_id),
                    )
                    select_ms = (time.perf_counter() - phase) * 1000
                    phase = time.perf_counter()
                    row = cursor.fetchone()
                    fetch_ms = (time.perf_counter() - phase) * 1000
                    if row is None:
                        outcome = "not_found"
                        return None
                    phase = time.perf_counter()
                    payload = row[0] if isinstance(row[0], dict) else json.loads(row[0] or "{}")
                    control = payload.get("telegram_control") or {}
                    if (
                        expected_chat_id is not None
                        and str(control.get("chat_id") or "") != str(expected_chat_id)
                    ) or (
                        expected_message_id is not None
                        and str(control.get("message_id") or "") != str(expected_message_id)
                    ):
                        outcome = "control_mismatch"
                        return None
                    processed = payload.get("processed_callback_ids") or []
                    processed_actions = payload.get("processed_actions") or []
                    if callback in processed or (
                        normalized_action == "add_confirm"
                        and normalized_action in processed_actions
                    ):
                        outcome = "duplicate"
                        return {"duplicate": True, "payload": payload, "status": row[1]}
                    processed = (processed + [callback])[-100:]
                    if normalized_action == "add_confirm":
                        processed_actions = (processed_actions + [normalized_action])[-10:]
                    payload["processed_callback_ids"] = processed
                    payload["processed_actions"] = processed_actions
                    if pending_field is not None:
                        payload["pending_edit"] = pending_field
                    elif normalized_action in {
                        "back", "photos_done", "field", "pick", "district_select",
                        "foreigners_remove", "foreigners_keep",
                    }:
                        payload.pop("pending_edit", None)
                        payload.pop("pending_edit_mode", None)
                    payload_ms = (time.perf_counter() - phase) * 1000
                    phase = time.perf_counter()
                    cursor.execute(
                        """
                        UPDATE listing_drafts
                        SET payload = %s::jsonb, updated_at = NOW()
                        WHERE id = %s AND user_id = %s
                        """,
                        (json.dumps(payload, ensure_ascii=False), normalized_id, owner_id),
                    )
                    update_ms = (time.perf_counter() - phase) * 1000
                    outcome = "claimed"
                    return {"duplicate": False, "payload": payload, "status": row[1]}
        finally:
            total_ms = (time.perf_counter() - started) * 1000
            _logger.info(
                "LISTING_CALLBACK_CLAIM_PHASES action=%s outcome=%s "
                "select_for_update_ms=%.1f fetch_row_ms=%.1f "
                "payload_ms=%.1f update_ms=%.1f transaction_total_ms=%.1f",
                normalized_action, outcome, select_ms, fetch_ms,
                payload_ms, update_ms, total_ms,
            )

    return _with_connection(connection, operation)



def claim_listing_callback_for_telegram(
    draft_id: str, *, telegram_user_id: str | int, callback_id: str,
    action: str, expected_chat_id: str | int, expected_message_id: str | int,
    pending_field: str | None = None, connection=None,
) -> dict | None:
    """Authenticate the Telegram actor and claim/update their draft in one SQL statement."""
    identity = str(telegram_user_id or "").strip()
    if not identity.isdigit():
        raise ValueError("telegram_user_id must be numeric")
    callback = str(callback_id or "").strip()
    normalized_action = str(action or "").strip().lower()
    if not callback or len(callback) > 256:
        raise ValueError("callback_id must be a non-empty string up to 256 characters")
    if normalized_action not in {
        "publish", "edit", "add", "add_db", "field", "pick", "district_page", "district_select",
        "edit_replace", "edit_append", "edit_prepend", "back", "photos_add",
        "photos_done", "photos_remove", "photo_remove",
        "photos_clear_q", "photos_clear_confirm", "photos_clear", "photos_clear_cancel",
        "publish_confirm", "add_confirm", "duplicate_update",
        "duplicate_reject", "duplicate_new", "foreigners_remove", "foreigners_keep",
    }:
        raise ValueError("unsupported listing callback action")
    # Field selection only opens the edit-mode chooser. A pending edit is
    # armed later, after the user explicitly selects replace/append/prepend.
    if normalized_action == "field" and pending_field is not None:
        raise ValueError("field selection must not arm a pending edit")
    if normalized_action == "photos_add":
        pending_field = "photos_add"
    if pending_field is not None and pending_field not in EDITABLE_LISTING_FIELDS | {"photos_add"}:
        raise ValueError("unsupported pending field")
    chat_id = str(expected_chat_id or "").strip()
    message_id = str(expected_message_id or "").strip()
    if not chat_id or not message_id:
        raise ValueError("Telegram control chat and message IDs are required")
    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc

    def operation(db):
        started = time.perf_counter()
        outcome = "error"
        execute_ms = fetch_ms = transaction_ms = 0.0
        transaction_started = time.perf_counter()
        try:
            with db.transaction():
                with db.cursor() as cursor:
                    phase_started = time.perf_counter()
                    cursor.execute(
                        """
                        UPDATE listing_drafts AS d
                        SET payload = jsonb_set(
                            jsonb_set(
                                CASE
                                    WHEN %s::text IS NOT NULL THEN
                                        jsonb_set(d.payload, '{pending_edit}', to_jsonb(%s::text), true)
                                    WHEN %s::text IN ('back', 'photos_done', 'field', 'pick', 'district_select', 'foreigners_remove', 'foreigners_keep') THEN
                                        d.payload - 'pending_edit' - 'pending_edit_mode'
                                    ELSE d.payload
                                END,
                                '{processed_callback_ids}',
                                (
                                    SELECT COALESCE(jsonb_agg(recent.value ORDER BY recent.ordinality), '[]'::jsonb)
                                    FROM (
                                        SELECT item.value, item.ordinality
                                        FROM jsonb_array_elements(
                                            CASE WHEN jsonb_typeof(d.payload->'processed_callback_ids') = 'array'
                                                 THEN d.payload->'processed_callback_ids'
                                                 ELSE '[]'::jsonb END
                                            || jsonb_build_array(%s::text)
                                        ) WITH ORDINALITY AS item(value, ordinality)
                                        ORDER BY item.ordinality DESC
                                        LIMIT 100
                                    ) AS recent
                                ),
                                true
                            ),
                            '{processed_actions}',
                            CASE
                                WHEN %s::text = 'add_confirm' THEN (
                                    SELECT COALESCE(jsonb_agg(recent.value ORDER BY recent.ordinality), '[]'::jsonb)
                                    FROM (
                                        SELECT item.value, item.ordinality
                                        FROM jsonb_array_elements(
                                            CASE WHEN jsonb_typeof(d.payload->'processed_actions') = 'array'
                                                 THEN d.payload->'processed_actions'
                                                 ELSE '[]'::jsonb END
                                            || jsonb_build_array('add_confirm'::text)
                                        ) WITH ORDINALITY AS item(value, ordinality)
                                        ORDER BY item.ordinality DESC
                                        LIMIT 10
                                    ) AS recent
                                )
                                ELSE CASE
                                    WHEN jsonb_typeof(d.payload->'processed_actions') = 'array'
                                        THEN d.payload->'processed_actions'
                                    ELSE '[]'::jsonb
                                END
                            END,
                            true
                        ),
                        updated_at = NOW()
                        FROM user_identities AS i
                        JOIN users AS u ON u.id = i.user_id
                        WHERE d.id = %s
                          AND d.created_at > NOW() - INTERVAL '7 days'
                          AND d.user_id = u.id
                          AND i.platform = 'telegram'
                          AND i.platform_user_id = %s
                          AND u.is_active = TRUE
                          AND d.payload->'telegram_control'->>'chat_id' = %s
                          AND d.payload->'telegram_control'->>'message_id' = %s
                          AND NOT ((CASE WHEN jsonb_typeof(d.payload->'processed_callback_ids') = 'array'
                                 THEN d.payload->'processed_callback_ids'
                                 ELSE '[]'::jsonb END) ? %s)
                          AND (
                              %s::text <> 'add_confirm'
                              OR NOT ((CASE WHEN jsonb_typeof(d.payload->'processed_actions') = 'array'
                                       THEN d.payload->'processed_actions'
                                       ELSE '[]'::jsonb END) ? 'add_confirm')
                          )
                        RETURNING d.payload, d.status, u.id, u.role, u.display_name, u.is_active
                        """,
                        (
                            pending_field, pending_field, normalized_action,
                            callback, normalized_action,
                            normalized_id, identity, chat_id, message_id,
                            callback, normalized_action,
                        ),
                    )
                    execute_ms = (time.perf_counter() - phase_started) * 1000
                    phase_started = time.perf_counter()
                    row = cursor.fetchone()
                    fetch_ms = (time.perf_counter() - phase_started) * 1000
                    if row is None:
                        outcome = "not_claimed"
                        return None
                    payload = row[0] if isinstance(row[0], dict) else json.loads(row[0] or "{}")
                    outcome = "claimed"
                    return {
                        "duplicate": False,
                        "payload": payload,
                        "status": row[1],
                        "actor": {
                            "id": row[2],
                            "role": row[3],
                            "display_name": row[4],
                            "is_active": row[5],
                        },
                    }
        finally:
            transaction_ms = max(
                0.0, (time.perf_counter() - transaction_started) * 1000
                - execute_ms - fetch_ms,
            )
            _logger.info(
                "LISTING_CALLBACK_ATOMIC_CLAIM_PHASES action=%s outcome=%s "
                "execute_ms=%.1f fetch_ms=%.1f transaction_overhead_ms=%.1f total_ms=%.1f",
                normalized_action, outcome, execute_ms, fetch_ms, transaction_ms,
                (time.perf_counter() - started) * 1000,
            )

    return _with_connection(connection, operation)



def set_listing_draft_telegram_file_ids(
    draft_id: str, *, user_id: int, file_ids: list[str], connection=None,
) -> bool:
    owner_id = _positive_id(user_id, "user_id")
    normalized_ids = [str(value).strip() for value in file_ids]
    if any(not value for value in normalized_ids):
        raise ValueError("file_ids must be non-empty strings")
    encoded = json.dumps({"telegram_photo_file_ids": normalized_ids[:10]})
    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = payload || %s::jsonb, updated_at = NOW()
                    WHERE id = %s AND user_id = %s
                    RETURNING id
                    """,
                    (encoded, normalized_id, owner_id),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)



EDITABLE_LISTING_FIELDS = {
    "title", "price", "address", "district", "rooms", "area", "floor",
    "total_floors", "deposit", "prepayment", "utilities", "phone",
    "description", "foreigners_allowed",
}


def set_pending_listing_edit(
    draft_id: str, *, user_id: int, field: str, chat_id: str | int,
    mode: str = "replace", connection=None,
) -> bool:
    owner_id = _positive_id(user_id, "user_id")
    normalized_field = str(field or "").strip().lower()
    if normalized_field not in EDITABLE_LISTING_FIELDS and normalized_field != "photos_add":
        raise ValueError("unsupported listing field")
    normalized_mode = str(mode or "replace").strip().lower()
    if normalized_mode not in {"replace", "append", "prepend"}:
        raise ValueError("unsupported listing edit mode")
    normalized_chat = str(chat_id).strip()
    if not normalized_chat:
        raise ValueError("chat_id is required")
    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc
    encoded = json.dumps({
        "pending_edit": normalized_field,
        "pending_edit_mode": normalized_mode if normalized_field != "photos_add" else "replace",
    })

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                # A user can have only one active field prompt in a private chat.
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = payload - 'pending_edit' - 'pending_edit_mode' - 'publish_preview_token', updated_at = NOW()
                    WHERE user_id = %s AND status = 'draft'
                      AND payload->'telegram_control'->>'chat_id' = %s
                    """,
                    (owner_id, normalized_chat),
                )
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = (payload - 'publish_preview_token') || %s::jsonb,
                        updated_at = NOW()
                    WHERE id = %s AND user_id = %s AND status = 'draft'
                      AND created_at > NOW() - INTERVAL '7 days'
                    RETURNING id
                    """,
                    (encoded, normalized_id, owner_id),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


def get_pending_listing_edit(
    *, user_id: int, chat_id: str | int, connection=None,
) -> dict | None:
    owner_id = _positive_id(user_id, "user_id")
    chat = str(chat_id).strip()
    if not chat:
        raise ValueError("chat_id is required")

    def operation(db):
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, payload
                FROM listing_drafts
                WHERE user_id = %s AND status = 'draft'
                  AND created_at > NOW() - INTERVAL '7 days'
                  AND payload->>'pending_edit' IS NOT NULL
                  AND payload->'telegram_control'->>'chat_id' = %s
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (owner_id, chat),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            payload = row[1] if isinstance(row[1], dict) else json.loads(row[1] or "{}")
            return {"id": str(row[0]), "payload": payload}

    return _with_connection(connection, operation)


def complete_pending_listing_edit(
    draft_id: str, *, user_id: int, chat_id: str | int,
    value: str, connection=None,
) -> dict | None:
    owner_id = _positive_id(user_id, "user_id")
    chat = str(chat_id).strip()
    normalized_value = str(value or "").strip()
    if not chat:
        raise ValueError("chat_id is required")
    if not normalized_value:
        raise ValueError("value must not be empty")
    if len(normalized_value) > 4000:
        raise ValueError("value exceeds 4000 characters")
    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT payload FROM listing_drafts
                    WHERE id = %s AND user_id = %s AND status = 'draft'
                      AND created_at > NOW() - INTERVAL '7 days'
                    FOR UPDATE
                    """,
                    (normalized_id, owner_id),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                payload = row[0] if isinstance(row[0], dict) else json.loads(row[0] or "{}")
                control = payload.get("telegram_control") or {}
                field = payload.get("pending_edit")
                if (
                    str(control.get("chat_id") or "") != chat
                    or field not in EDITABLE_LISTING_FIELDS
                ):
                    return None
                mode = str(payload.get("pending_edit_mode") or "replace")
                current_value = str(payload.get(field) or "").strip()
                new_value = normalized_value
                if mode == "append":
                    if current_value:
                        separator = "\n" if field == "description" else " "
                        new_value = current_value + separator + new_value
                elif mode == "prepend":
                    if current_value:
                        separator = "\n" if field == "description" else " "
                        new_value = new_value + separator + current_value
                elif mode != "replace":
                    raise ValueError("unsupported listing edit mode")
                if len(new_value) > 4000:
                    raise ValueError("combined value exceeds 4000 characters")
                payload[field] = new_value
                payload.pop("pending_edit", None)
                payload.pop("pending_edit_mode", None)
                payload.pop("publish_preview_token", None)
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = %s::jsonb, updated_at = NOW()
                    WHERE id = %s AND user_id = %s
                    """,
                    (json.dumps(payload, ensure_ascii=False), normalized_id, owner_id),
                )
                return {"id": normalized_id, "payload": payload, "field": field}

    return _with_connection(connection, operation)



def add_listing_photo_file_id(
    draft_id: str, *, user_id: int, chat_id: str | int,
    file_id: str, connection=None,
) -> dict | None:
    owner_id = _positive_id(user_id, "user_id")
    chat = str(chat_id).strip()
    photo_id = str(file_id or "").strip()
    if not chat or not photo_id:
        raise ValueError("chat_id and file_id are required")
    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT payload FROM listing_drafts
                    WHERE id = %s AND user_id = %s AND status = 'draft'
                      AND created_at > NOW() - INTERVAL '7 days'
                    FOR UPDATE
                    """,
                    (normalized_id, owner_id),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                payload = row[0] if isinstance(row[0], dict) else json.loads(row[0] or "{}")
                control = payload.get("telegram_control") or {}
                if (
                    str(control.get("chat_id") or "") != chat
                    or payload.get("pending_edit") != "photos_add"
                ):
                    return None
                file_ids = list(payload.get("telegram_photo_file_ids") or [])
                if photo_id in file_ids:
                    return {"duplicate": True, "count": len(file_ids)}
                if len(file_ids) >= 10:
                    return {"limit_reached": True, "count": len(file_ids)}
                file_ids.append(photo_id)
                payload["telegram_photo_file_ids"] = file_ids
                payload["photos_count"] = len(file_ids)
                payload.pop("publish_preview_token", None)
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = %s::jsonb, updated_at = NOW()
                    WHERE id = %s AND user_id = %s
                    """,
                    (json.dumps(payload, ensure_ascii=False), normalized_id, owner_id),
                )
                return {"duplicate": False, "count": len(file_ids)}

    return _with_connection(connection, operation)


def remove_listing_photo_file_id(
    draft_id: str, *, user_id: int, index: int, connection=None,
) -> dict | None:
    owner_id = _positive_id(user_id, "user_id")
    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError("photo index must be a non-negative integer")

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT payload FROM listing_drafts
                    WHERE id = %s AND user_id = %s AND status = 'draft'
                      AND created_at > NOW() - INTERVAL '7 days'
                    FOR UPDATE
                    """,
                    (normalized_id, owner_id),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                payload = row[0] if isinstance(row[0], dict) else json.loads(row[0] or "{}")
                file_ids = list(payload.get("telegram_photo_file_ids") or [])
                if index >= len(file_ids):
                    return None
                file_ids.pop(index)
                payload["telegram_photo_file_ids"] = file_ids
                payload["photos_count"] = len(file_ids)
                payload.pop("publish_preview_token", None)
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = %s::jsonb, updated_at = NOW()
                    WHERE id = %s AND user_id = %s
                    """,
                    (json.dumps(payload, ensure_ascii=False), normalized_id, owner_id),
                )
                return {"payload": payload, "count": len(file_ids)}

    return _with_connection(connection, operation)


def clear_listing_photo_file_ids(
    draft_id: str, *, user_id: int, connection=None,
) -> bool:
    owner_id = _positive_id(user_id, "user_id")
    try:
        normalized_id = str(UUID(str(draft_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("draft_id must be a valid UUID") from exc
    encoded = json.dumps({
        "telegram_photo_file_ids": [],
        "photos_count": 0,
        "pending_edit": None,
        "publish_preview_token": None,
    })

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = payload || %s::jsonb, updated_at = NOW()
                    WHERE id = %s AND user_id = %s AND status = 'draft'
                    RETURNING id
                    """,
                    (encoded, normalized_id, owner_id),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


def set_listing_draft_preview_token(
    draft_id: str, *, user_id: int, token: str, connection=None,
) -> bool:
    owner_id = _positive_id(user_id, "user_id")
    normalized_token = str(token or "").strip()
    if not normalized_token or len(normalized_token) > 32:
        raise ValueError("preview token is invalid")
    normalized_id = str(UUID(str(draft_id)))
    encoded = json.dumps({"publish_preview_token": normalized_token})

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = (payload - 'publish_preview_token') || %s::jsonb,
                        updated_at = NOW()
                    WHERE id = %s AND user_id = %s
                      AND status = 'draft'
                      AND created_at > NOW() - INTERVAL '7 days'
                    RETURNING id
                    """,
                    (encoded, normalized_id, owner_id),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


def claim_listing_draft_action(
    draft_id: str, *, user_id: int, action: str, token: str,
    connection=None,
) -> dict | None:
    normalized_action = str(action or "").strip().lower()
    if normalized_action != "publish":
        raise ValueError("unsupported persistent listing action")
    owner_id = _positive_id(user_id, "user_id")
    normalized_token = str(token or "").strip()
    normalized_id = str(UUID(str(draft_id)))

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT payload, status
                    FROM listing_drafts
                    WHERE id = %s AND user_id = %s AND status = 'draft'
                      AND created_at > NOW() - INTERVAL '7 days'
                    FOR UPDATE
                    """,
                    (normalized_id, owner_id),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                payload = row[0] if isinstance(row[0], dict) else json.loads(row[0] or "{}")
                if payload.get("publish_preview_token") != normalized_token:
                    return None
                payload.pop("publish_preview_token", None)
                payload["publish_status"] = "publishing"
                encoded = json.dumps(payload, ensure_ascii=False)
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET status = 'publishing', payload = %s::jsonb, updated_at = NOW()
                    WHERE id = %s AND user_id = %s AND status = 'draft'
                    RETURNING id
                    """,
                    (encoded, normalized_id, owner_id),
                )
                if cursor.fetchone() is None:
                    return None
                return payload

    return _with_connection(connection, operation)


def finish_listing_draft_action(
    draft_id: str, *, user_id: int, status: str, changes: dict | None = None,
    connection=None,
) -> bool:
    allowed = {"draft", "published", "unknown"}
    normalized_status = str(status or "").strip().lower()
    if normalized_status not in allowed:
        raise ValueError("unsupported persistent listing action status")
    owner_id = _positive_id(user_id, "user_id")
    normalized_id = str(UUID(str(draft_id)))
    encoded = json.dumps(changes or {}, ensure_ascii=False)

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET status = %s,
                        payload = (payload - 'publish_preview_token') || %s::jsonb,
                        updated_at = NOW()
                    WHERE id = %s AND user_id = %s AND status = 'publishing'
                    RETURNING id
                    """,
                    (normalized_status, encoded, normalized_id, owner_id),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)
