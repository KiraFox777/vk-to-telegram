"""PostgreSQL property catalog repository.

A property is distinct from a source listing. The same source URL is idempotent;
cross-platform object matching is deliberately left for an explicit later flow.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from database import connect


SUPPORTED_SOURCES = {"avito", "cian", "youla", "vk", "other"}

_PROPERTY_FIELDS = (
    "property_type", "deal_type", "country", "region", "city", "district",
    "address", "rooms", "area", "floor", "total_floors",
)
_LISTING_FIELDS = (
    "title", "description", "price", "currency", "contact_phone",
)



def normalize_address(value: str | None) -> str:
    text = str(value or "").casefold().replace("ё", "е")
    return re.sub(r"[^0-9a-zа-я]+", "", text)


def _number(value):
    match = re.search(r"\\d+(?:[.,]\\d+)?", str(value or ""))
    if not match:
        return None
    try:
        return float(match.group(0).replace(",", "."))
    except ValueError:
        return None


def _rooms(value):
    number = _number(value)
    return int(number) if number is not None else None


def _phone(value):
    return re.sub(r"\\D+", "", str(value or ""))


class PropertyCatalogError(RuntimeError):
    """The property catalog could not safely persist an object."""


def _with_connection(connection, operation):
    own_connection = connection is None
    db = connection or connect()
    try:
        return operation(db)
    finally:
        if own_connection:
            db.close()


def normalize_source_url(value: str) -> tuple[str, str, str]:
    url = str(value or "").strip()
    parts = urlsplit(url)
    if parts.scheme.lower() != "https" or not parts.hostname:
        raise ValueError("A source listing must have an absolute HTTPS URL")
    if parts.username or parts.password:
        raise ValueError("A source listing URL must not contain credentials")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("A source listing URL contains an invalid port") from exc
    if port not in (None, 443):
        raise ValueError("A source listing URL must use the standard HTTPS port")
    host = parts.hostname.lower().rstrip(".")
    source = next(
        (name for name in ("avito", "cian", "youla") if host == f"{name}.ru" or host.endswith(f".{name}.ru")),
        None,
    )
    if source is None:
        raise ValueError("Unsupported source listing host")
    normalized = urlunsplit(("https", host, parts.path.rstrip("/"), "", ""))
    return source, url, normalized


def _clean_payload(draft: dict) -> dict:
    excluded = {
        "photos", "photo_bytes", "photos_base64", "media_bytes",
        "telegram_control", "telegram_media_message_ids",
        "telegram_photo_file_ids", "processed_callback_ids",
        "processed_actions", "pending_edit",
    }
    clean = {}
    for key, value in draft.items():
        if key in excluded or value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, (str, int, float, bool, list, dict)):
            clean[key] = value
    return clean


def _nonempty_fields(source: dict, fields: tuple[str, ...]) -> dict:
    values = {}
    for field in fields:
        value = source.get(field)
        if value is None:
            continue
        if isinstance(value, str):
            value = value.strip()
            if not value:
                continue
        else:
            value = str(value).strip()
            if not value:
                continue
        values[field] = value
    return values


def create_or_update_property_from_draft(
    *, user_id: int, draft: dict, connection=None,
) -> dict:
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("user_id must be a positive internal user ID")
    if not isinstance(draft, dict):
        raise ValueError("draft must be an object")

    source_url = draft.get("source_url") or draft.get("url")
    source, original_url, normalized_url = normalize_source_url(source_url)
    property_fields = _nonempty_fields(draft, _PROPERTY_FIELDS)
    listing_fields = _nonempty_fields({
        **draft,
        "contact_phone": draft.get("contact_phone") or draft.get("owner_phone") or draft.get("phone"),
    }, _LISTING_FIELDS)
    attributes = draft.get("attributes")
    if not isinstance(attributes, dict):
        attributes = {}
    safe_payload = _clean_payload(draft)
    try:
        photos_count = max(0, min(int(draft.get("photos_count") or 0), 10))
    except (TypeError, ValueError) as exc:
        raise ValueError("photos_count must be an integer") from exc
    media_status = "pending_upload" if photos_count else "none"

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                # Serialize upserts for the same source URL without globally
                # locking the catalog or merging different listings by address.
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))",
                    (source, normalized_url),
                )
                cursor.execute(
                    """
                    SELECT id, property_id, media_status, vk_status
                    FROM source_listings
                    WHERE platform = %s AND normalized_url = %s
                    FOR UPDATE
                    """,
                    (source, normalized_url),
                )
                existing = cursor.fetchone()
                property_id = None
                source_listing_id = None
                is_new_property = False
                is_new_listing = existing is None

                if existing is None:
                    property_id = uuid4()
                    source_listing_id = uuid4()
                    columns = [
                        "id", "created_by", *_PROPERTY_FIELDS,
                        "normalized_address", "attributes",
                    ]
                    values = [property_id, user_id]
                    values.extend(property_fields.get(field) for field in _PROPERTY_FIELDS)
                    values.append(normalize_address(property_fields.get("address")))
                    values.append(json.dumps(attributes, ensure_ascii=False))
                    placeholders = ["%s"] * (len(columns) - 1) + ["%s::jsonb"]
                    cursor.execute(
                        f"INSERT INTO properties ({', '.join(columns)}) "
                        f"VALUES ({', '.join(placeholders)})",
                        tuple(values),
                    )
                    is_new_property = True
                    source_columns = [
                        "id", "property_id", "platform", "source_url",
                        "normalized_url", *_LISTING_FIELDS, "payload", "media_status",
                    ]
                    source_values = [
                        source_listing_id, property_id, source, original_url,
                        normalized_url,
                    ]
                    source_values.extend(listing_fields.get(field) for field in _LISTING_FIELDS)
                    source_values.extend([
                        json.dumps(safe_payload, ensure_ascii=False),
                        media_status,
                    ])
                    source_placeholders = (
                        ["%s"] * (len(source_columns) - 2)
                        + ["%s::jsonb", "%s"]
                    )
                    cursor.execute(
                        f"INSERT INTO source_listings ({', '.join(source_columns)}) "
                        f"VALUES ({', '.join(source_placeholders)})",
                        tuple(source_values),
                    )
                    action = "created"
                else:
                    source_listing_id, property_id, old_media_status, _old_vk_status = existing
                    updates = dict(property_fields)
                    if "address" in property_fields:
                        updates["normalized_address"] = normalize_address(property_fields["address"])
                    if attributes:
                        updates["attributes"] = attributes
                    if updates:
                        assignments = []
                        params = []
                        for key, value in updates.items():
                            if key == "attributes":
                                assignments.append("attributes = attributes || %s::jsonb")
                                params.append(json.dumps(value, ensure_ascii=False))
                            else:
                                assignments.append(f"{key} = %s")
                                params.append(value)
                        assignments.append("updated_at = NOW()")
                        params.append(property_id)
                        cursor.execute(
                            f"UPDATE properties SET {', '.join(assignments)} WHERE id = %s",
                            tuple(params),
                        )

                    listing_updates = dict(listing_fields)
                    listing_updates["source_url"] = original_url
                    listing_updates["payload"] = safe_payload
                    if photos_count and old_media_status != "ready":
                        listing_updates["media_status"] = "pending_upload"
                    if listing_updates:
                        assignments = []
                        params = []
                        for key, value in listing_updates.items():
                            if key == "payload":
                                assignments.append("payload = payload || %s::jsonb")
                                params.append(json.dumps(value, ensure_ascii=False))
                            else:
                                assignments.append(f"{key} = %s")
                                params.append(value)
                        assignments.extend(["last_seen_at = NOW()", "updated_at = NOW()"])
                        params.append(source_listing_id)
                        cursor.execute(
                            f"UPDATE source_listings SET {', '.join(assignments)} WHERE id = %s",
                            tuple(params),
                        )
                    action = "updated"

                cursor.execute(
                    """
                    INSERT INTO property_events (property_id, actor_user_id, action, changes)
                    VALUES (%s, %s, %s, %s::jsonb)
                    """,
                    (
                        property_id, user_id, action,
                        json.dumps({
                            "source": source,
                            "source_listing_id": str(source_listing_id),
                            "property_fields": property_fields,
                            "source_fields": listing_fields,
                            "photos_count": photos_count,
                        }, ensure_ascii=False),
                    ),
                )
                cursor.execute(
                    """
                    SELECT media_status, vk_status
                    FROM source_listings WHERE id = %s
                    """,
                    (source_listing_id,),
                )
                statuses = cursor.fetchone() or (media_status, "pending")
                return {
                    "property_id": str(property_id),
                    "source_listing_id": str(source_listing_id),
                    "source": source,
                    "is_new_property": is_new_property,
                    "is_new_listing": is_new_listing,
                    "media_status": statuses[0],
                    "vk_status": statuses[1],
                }

    return _with_connection(connection, operation)


def set_source_listing_vk_status(
    source_listing_id: str, *, status: str, error: str | None = None,
    message_ids: list[int | str] | None = None, connection=None,
) -> bool:
    allowed = {"pending", "sending", "sent", "error", "unknown", "blocked"}
    normalized_status = str(status or "").strip().lower()
    if normalized_status not in allowed:
        raise ValueError("unsupported VK delivery status")
    safe_error = str(error or "").strip()[:1000] or None
    encoded_ids = json.dumps([str(value) for value in (message_ids or [])])
    from uuid import UUID
    try:
        normalized_id = str(UUID(str(source_listing_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("source_listing_id must be a valid UUID") from exc

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE source_listings
                    SET vk_status = %s, vk_error = %s,
                        vk_message_ids = %s::jsonb, updated_at = NOW()
                    WHERE id = %s
                    RETURNING id
                    """,
                    (normalized_status, safe_error, encoded_ids, normalized_id),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)



def get_source_listing_vk_status(
    source_listing_id: str, *, connection=None,
) -> dict | None:
    from uuid import UUID
    try:
        normalized_id = str(UUID(str(source_listing_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("source_listing_id must be a valid UUID") from exc

    def operation(db):
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT vk_status, vk_error, vk_message_ids
                FROM source_listings WHERE id = %s
                """,
                (normalized_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            ids = row[2] if isinstance(row[2], list) else json.loads(row[2] or "[]")
            return {"status": row[0], "error": row[1], "message_ids": ids}

    return _with_connection(connection, operation)
