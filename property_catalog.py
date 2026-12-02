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
    "foreigners_allowed",
)
_LISTING_FIELDS = (
    "title", "description", "price", "currency", "contact_phone",
)



def normalize_address(value: str | None) -> str:
    text = str(value or "").casefold().replace("ё", "е")
    return re.sub(r"[^0-9a-zа-я]+", "", text)


def _number(value):
    match = re.search(r"\d+(?:[.,]\d+)?", str(value or ""))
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
    return re.sub(r"\D+", "", str(value or ""))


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
        "processed_actions", "pending_edit", "duplicate_candidate",
        "duplicate_candidate_ids", "rejected_duplicate_property_ids",
        "property_id", "source_listing_id", "catalog_status",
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
        elif isinstance(value, bool):
            # Keep eligibility as a native boolean so PostgreSQL can filter it.
            pass
        else:
            value = str(value).strip()
            if not value:
                continue
        values[field] = value
    return values


def _update_property_fields(cursor, property_id, property_fields, attributes):
    updates = dict(property_fields)
    if "address" in property_fields:
        updates["normalized_address"] = normalize_address(property_fields["address"])
    if attributes:
        updates["attributes"] = attributes
    if not updates:
        return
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


def create_or_update_property_from_draft(
    *, user_id: int, draft: dict, target_property_id: str | None = None,
    connection=None,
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

    normalized_target = None
    if target_property_id is not None:
        from uuid import UUID
        try:
            normalized_target = UUID(str(target_property_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("target_property_id must be a valid UUID") from exc

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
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
                is_new_property = False
                is_new_listing = existing is None
                old_property_id = None

                if existing is None:
                    source_listing_id = uuid4()
                    if normalized_target is not None:
                        cursor.execute(
                            "SELECT id FROM properties WHERE id = %s AND status = 'active' FOR UPDATE",
                            (normalized_target,),
                        )
                        target = cursor.fetchone()
                        if target is None:
                            raise PropertyCatalogError("Selected existing property was not found")
                        property_id = target[0]
                        action = "source_linked"
                        _update_property_fields(cursor, property_id, property_fields, attributes)
                    else:
                        property_id = uuid4()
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
                        action = "created"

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
                else:
                    source_listing_id, old_property_id, old_media_status, _old_vk_status = existing
                    property_id = old_property_id
                    if normalized_target is not None and str(normalized_target) != str(old_property_id):
                        cursor.execute(
                            "SELECT id FROM properties WHERE id = %s AND status = 'active' FOR UPDATE",
                            (normalized_target,),
                        )
                        target = cursor.fetchone()
                        if target is None:
                            raise PropertyCatalogError("Selected existing property was not found")
                        property_id = target[0]
                        action = "source_relinked"
                        cursor.execute(
                            "UPDATE source_listings SET property_id = %s WHERE id = %s",
                            (property_id, source_listing_id),
                        )
                        cursor.execute(
                            """
                            INSERT INTO property_events (property_id, actor_user_id, action, changes)
                            VALUES (%s, %s, 'source_relinked', %s::jsonb)
                            """,
                            (
                                old_property_id, user_id,
                                json.dumps({"source_listing_id": str(source_listing_id),
                                            "new_property_id": str(property_id)}),
                            ),
                        )
                    else:
                        action = "updated"

                    _update_property_fields(cursor, property_id, property_fields, attributes)
                    listing_updates = dict(listing_fields)
                    listing_updates["source_url"] = original_url
                    listing_updates["payload"] = safe_payload
                    if photos_count and old_media_status != "ready":
                        listing_updates["media_status"] = "pending_upload"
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
                            "linked_to_existing": normalized_target is not None,
                        }, ensure_ascii=False),
                    ),
                )
                cursor.execute(
                    "SELECT media_status, vk_status FROM source_listings WHERE id = %s",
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


def find_duplicate_candidates(
    *, draft: dict, excluded_property_ids: list[str] | None = None,
    connection=None, limit: int = 3,
) -> list[dict]:
    """Find conservative same-address candidates; address alone never matches."""
    if not isinstance(draft, dict):
        raise ValueError("draft must be an object")
    address = normalize_address(draft.get("address"))
    rooms = _rooms(draft.get("rooms"))
    area = _number(draft.get("area"))
    phone = _phone(
        draft.get("contact_phone") or draft.get("owner_phone") or draft.get("phone")
    )
    if not address or rooms is None or (area is None and len(phone) < 10):
        return []

    source, _original_url, normalized_url = normalize_source_url(
        draft.get("source_url") or draft.get("url")
    )
    excluded = set()
    for value in excluded_property_ids or []:
        try:
            from uuid import UUID
            excluded.add(str(UUID(str(value))))
        except (ValueError, TypeError, AttributeError):
            continue

    def operation(db):
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT p.id, p.address, p.rooms, p.area, p.floor, p.total_floors,
                       latest.id, latest.platform, latest.source_url, latest.title,
                       latest.price, latest.contact_phone, latest.last_seen_at,
                       (SELECT COUNT(*) FROM property_media pm WHERE pm.property_id = p.id)
                FROM properties p
                LEFT JOIN LATERAL (
                    SELECT id, platform, source_url, title, price,
                           contact_phone, last_seen_at
                    FROM source_listings
                    WHERE property_id = p.id
                    ORDER BY last_seen_at DESC
                    LIMIT 1
                ) latest ON TRUE
                WHERE p.status = 'active'
                  AND p.normalized_address = %s
                  AND NOT EXISTS (
                      SELECT 1 FROM source_listings own
                      WHERE own.property_id = p.id
                        AND own.platform = %s AND own.normalized_url = %s
                  )
                ORDER BY p.updated_at DESC
                LIMIT 25
                """,
                (address, source, normalized_url),
            )
            rows = cursor.fetchall()
            candidates = []
            for row in rows:
                (
                    property_id, old_address, old_rooms, old_area, floor,
                    total_floors, source_listing_id, platform, source_url,
                    title, price, old_phone, last_seen_at, photo_count,
                ) = row
                property_key = str(property_id)
                if property_key in excluded or _rooms(old_rooms) != rooms:
                    continue
                old_area_number = _number(old_area)
                area_match = (
                    area is not None and old_area_number is not None
                    and abs(area - old_area_number) <= max(2.0, max(area, old_area_number) * 0.10)
                )
                old_phone_digits = _phone(old_phone)
                phone_match = (
                    len(phone) >= 10 and phone == old_phone_digits
                )
                if not (area_match or phone_match):
                    continue
                score = 40 + (40 if area_match else 0) + (20 if phone_match else 0)
                candidates.append({
                    "property_id": property_key,
                    "source_listing_id": str(source_listing_id) if source_listing_id else None,
                    "address": old_address,
                    "rooms": old_rooms,
                    "area": old_area,
                    "floor": floor,
                    "total_floors": total_floors,
                    "platform": platform,
                    "source_url": source_url,
                    "title": title,
                    "price": price,
                    "phone": old_phone,
                    "last_seen_at": last_seen_at,
                    "photo_count": int(photo_count or 0),
                    "score": score,
                })
            candidates.sort(
                key=lambda item: (item["score"], str(item["last_seen_at"] or "")),
                reverse=True,
            )
            return candidates[:max(1, min(int(limit), 5))]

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



def get_property_vk_publications(
    property_id: str, *, exclude_source_listing_id: str | None = None,
    connection=None,
) -> list[dict]:
    from uuid import UUID
    try:
        normalized_property_id = str(UUID(str(property_id)))
        excluded_listing_id = (
            str(UUID(str(exclude_source_listing_id)))
            if exclude_source_listing_id else None
        )
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("property and source listing IDs must be valid UUIDs") from exc

    def operation(db):
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, platform, vk_status, vk_message_ids, source_url
                FROM source_listings
                WHERE property_id = %s
                  AND (%s::uuid IS NULL OR id <> %s::uuid)
                  AND vk_status IN ('sent', 'sending', 'unknown')
                ORDER BY updated_at DESC
                """,
                (normalized_property_id, excluded_listing_id, excluded_listing_id),
            )
            rows = cursor.fetchall()
            result = []
            for row in rows:
                ids = row[3] if isinstance(row[3], list) else json.loads(row[3] or "[]")
                result.append({
                    "source_listing_id": str(row[0]),
                    "platform": row[1],
                    "status": row[2],
                    "message_ids": ids,
                    "source_url": row[4],
                })
            return result

    return _with_connection(connection, operation)


def claim_source_listing_vk_delivery(source_listing_id: str, *, connection=None) -> dict | None:
    """Atomically claim one VK delivery and serialize claims per catalog property."""
    from uuid import UUID
    try:
        normalized_id = str(UUID(str(source_listing_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("source_listing_id must be a valid UUID") from exc

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    "SELECT property_id FROM source_listings WHERE id = %s FOR UPDATE",
                    (normalized_id,),
                )
                source = cursor.fetchone()
                if source is None:
                    return None
                property_id = str(source[0])

                # Different source URLs can refer to the same property. Serialize
                # their VK claims so two callbacks cannot publish duplicate cards.
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtext('catalog_vk_delivery'), hashtext(%s))",
                    (property_id,),
                )
                cursor.execute(
                    """
                    SELECT id, vk_status
                    FROM source_listings
                    WHERE property_id = %s AND id <> %s
                      AND vk_status IN ('sent', 'sending', 'unknown')
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """,
                    (property_id, normalized_id),
                )
                existing_publication = cursor.fetchone()
                if existing_publication is not None:
                    reason = (
                        "Another source for this property already has a VK publication "
                        f"or an unresolved delivery ({existing_publication[1]})"
                    )
                    cursor.execute(
                        """
                        UPDATE source_listings
                        SET vk_status = 'blocked', vk_error = %s, updated_at = NOW()
                        WHERE id = %s AND vk_status IN ('pending', 'error')
                        RETURNING vk_status
                        """,
                        (reason, normalized_id),
                    )
                    blocked = cursor.fetchone()
                    if blocked is not None:
                        return {"claimed": False, "status": "blocked", "error": reason}

                cursor.execute(
                    """
                    UPDATE source_listings
                    SET vk_status = 'sending', vk_error = NULL, updated_at = NOW()
                    WHERE id = %s AND vk_status IN ('pending', 'error')
                    RETURNING vk_status
                    """,
                    (normalized_id,),
                )
                claimed = cursor.fetchone()
                if claimed is not None:
                    return {"claimed": True, "status": claimed[0], "error": None}

                cursor.execute(
                    """
                    SELECT vk_status, vk_error
                    FROM source_listings WHERE id = %s
                    """,
                    (normalized_id,),
                )
                current = cursor.fetchone()
                if current is None:
                    return None
                return {"claimed": False, "status": current[0], "error": current[1]}

    return _with_connection(connection, operation)
