"""PostgreSQL property catalog repository.

A property is distinct from a source listing. The same source URL is idempotent;
cross-platform matching returns conservative user-confirmed candidates.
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



_ADDRESS_TYPE_TOKENS = {
    "ул", "улица", "пр", "прт", "проспект", "пер", "переулок",
    "ш", "шоссе", "бульвар", "б-р", "набережная", "наб",
    "микрорайон", "мкр", "площадь", "пл", "проезд", "дом", "д",
}


def normalize_address(value: str | None) -> str:
    """Normalize address spelling while ignoring street-type abbreviations."""
    text = str(value or "").casefold().replace("ё", "е")
    text = re.sub(r"(?<![а-я0-9])пр\s*[-.]?\s*т\.?(?![а-я0-9])", " ", text)
    text = re.sub(r"(?<![а-я0-9])б\s*[-.]?\s*р\.?(?![а-я0-9])", " ", text)
    tokens = re.findall(r"[0-9a-zа-я]+", text)
    return "".join(token for token in tokens if token not in _ADDRESS_TYPE_TOKENS)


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


def _room_key(value, property_type=None):
    """Comparable room/property category key, including non-numeric types."""
    text = " ".join(
        str(part or "").casefold().replace("ё", "е")
        for part in (value, property_type)
    )
    if re.search(r"студи", text):
        return "studio"
    if re.search(r"\bдом\b|\bкоттедж\b", text):
        return "house"
    number = _rooms(value)
    if number is not None:
        return f"rooms:{number}"
    if re.search(r"\bкомнат\b|\bкомната\b", text):
        return "room"
    return None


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
        "_vk_preuploaded_attachments", "_vk_photo_stats",
        "property_id", "source_listing_id", "property_source_listing_id",
        "catalog_user_id", "vk_delivery_id", "catalog_status", "status",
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


def _prepare_catalog_vk_delivery_request(
    *,
    user_id: int,
    telegram_chat_id: str | int,
    draft_id: str,
    listing: dict,
    telegram_photo_file_ids: list[str] | None = None,
) -> dict:
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("user_id must be a positive internal user ID")
    chat_id = str(telegram_chat_id or "").strip()
    if not chat_id or len(chat_id) > 32 or not chat_id.lstrip("-").isdigit():
        raise ValueError("telegram_chat_id must be a numeric Telegram chat ID")
    normalized_draft_id = str(draft_id or "").strip()
    if not normalized_draft_id or len(normalized_draft_id) > 128:
        raise ValueError("draft_id must be a non-empty string up to 128 characters")
    if not isinstance(listing, dict):
        raise ValueError("listing must be an object")
    if telegram_photo_file_ids is None:
        photo_values = []
    elif isinstance(telegram_photo_file_ids, list):
        photo_values = telegram_photo_file_ids
    else:
        raise ValueError("telegram_photo_file_ids must be a list")
    photo_ids = [str(value or "").strip() for value in photo_values]
    if len(photo_ids) > 10 or any(not value or len(value) > 512 for value in photo_ids):
        raise ValueError("telegram_photo_file_ids must contain up to 10 valid file IDs")

    safe_listing = _clean_payload({
        key: value for key, value in listing.items()
        if key not in {
            "property_id", "property_source_listing_id", "catalog_user_id",
            "status", "photos_count",
        }
    })
    payload = {"listing": safe_listing, "telegram_photo_file_ids": photo_ids}
    encoded_payload = json.dumps(payload, ensure_ascii=False)
    if len(encoded_payload.encode("utf-8")) > 128_000:
        raise ValueError("catalog VK delivery payload is too large")
    initial_progress = {
        "photo_count": len(photo_ids),
        "next_photo_index": 0,
        "vk_attachments": [],
        "photo_stats": {
            "expected": len(photo_ids), "uploaded": 0, "failed": 0,
        },
    }
    return {
        "user_id": user_id,
        "telegram_chat_id": chat_id,
        "draft_id": normalized_draft_id,
        "encoded_payload": encoded_payload,
        "encoded_progress": json.dumps(initial_progress, ensure_ascii=False),
    }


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
    vk_delivery: dict | None = None, listing_draft_id: str | None = None,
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
    vk_delivery_request = None
    vk_delivery_error = None
    if vk_delivery is not None:
        try:
            vk_delivery_request = _prepare_catalog_vk_delivery_request(
                user_id=user_id,
                telegram_chat_id=vk_delivery.get("telegram_chat_id"),
                draft_id=vk_delivery.get("draft_id"),
                listing=vk_delivery.get("listing"),
                telegram_photo_file_ids=vk_delivery.get("telegram_photo_file_ids"),
            )
        except Exception as exc:
            vk_delivery_error = type(exc).__name__
    try:
        photos_count = max(0, min(int(draft.get("photos_count") or 0), 10))
    except (TypeError, ValueError) as exc:
        raise ValueError("photos_count must be an integer") from exc
    media_status = "pending_upload" if photos_count else "none"

    normalized_draft_id = None
    if listing_draft_id is not None:
        from uuid import UUID
        try:
            normalized_draft_id = str(UUID(str(listing_draft_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("listing_draft_id must be a valid UUID") from exc

    normalized_target = None
    if target_property_id is not None:
        from uuid import UUID
        try:
            normalized_target = UUID(str(target_property_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("target_property_id must be a valid UUID") from exc

    def operation(db):
        delivery_error = vk_delivery_error
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))",
                    (source, normalized_url),
                )
                outbox_lock_ready = True
                existing_outbox = None
                if vk_delivery_request is not None or normalized_target is not None:
                    # Any explicit property-link action must serialize against
                    # outbox claim/finalization, even when VK sending was not
                    # requested in this callback. Always lock the latest outbox
                    # intent before locking the source row.
                    cursor.execute(
                        """
                        SELECT id, property_id, media_status, vk_status, vk_sent_at,
                               COALESCE(jsonb_array_length(vk_message_ids), 0) > 0
                        FROM source_listings
                        WHERE platform = %s AND normalized_url = %s
                        """,
                        (source, normalized_url),
                    )
                    existing = cursor.fetchone()
                    if existing is not None:
                        cursor.execute("SAVEPOINT catalog_vk_outbox_lock")
                        try:
                            cursor.execute(
                                """
                                SELECT id, status
                                FROM catalog_vk_outbox
                                WHERE source_listing_id = %s
                                ORDER BY created_at DESC, id DESC
                                LIMIT 1
                                FOR UPDATE
                                """,
                                (existing[0],),
                            )
                            existing_outbox = cursor.fetchone()
                        except Exception as exc:
                            # Preserve catalog-save behavior when the optional
                            # outbox schema is absent/incomplete. In that case
                            # skip enqueue below and report the failure only
                            # when this save actually requested VK enqueue.
                            cursor.execute("ROLLBACK TO SAVEPOINT catalog_vk_outbox_lock")
                            cursor.execute("RELEASE SAVEPOINT catalog_vk_outbox_lock")
                            outbox_lock_ready = False
                            if vk_delivery_request is not None:
                                delivery_error = type(exc).__name__
                        else:
                            cursor.execute("RELEASE SAVEPOINT catalog_vk_outbox_lock")
                        cursor.execute(
                            """
                            SELECT id, property_id, media_status, vk_status, vk_sent_at,
                                   COALESCE(jsonb_array_length(vk_message_ids), 0) > 0
                            FROM source_listings
                            WHERE id = %s
                            FOR UPDATE
                            """,
                            (existing[0],),
                        )
                        locked_existing = cursor.fetchone()
                        if locked_existing is None:
                            raise PropertyCatalogError(
                                "Source listing changed during VK outbox enqueue; retry save"
                            )
                        if str(locked_existing[1]) != str(existing[1]):
                            raise PropertyCatalogError(
                                "Source listing property changed during catalog save; retry"
                            )
                        existing = locked_existing
                else:
                    cursor.execute(
                        """
                        SELECT id, property_id, media_status, vk_status, vk_sent_at,
                               COALESCE(jsonb_array_length(vk_message_ids), 0) > 0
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
                    source_listing_id, old_property_id, old_media_status, old_vk_status, vk_sent_at, has_vk_message_ids = existing
                    property_id = old_property_id
                    if normalized_target is not None and str(normalized_target) != str(old_property_id):
                        outbox_status = existing_outbox[1] if existing_outbox else None
                        protected_source_states = {"sent", "partial", "sending", "unknown"}
                        protected_outbox_states = {
                            "pending", "processing", "sending", "sent", "partial", "unknown",
                        }
                        if (
                            vk_sent_at is not None
                            or has_vk_message_ids
                            or old_vk_status in protected_source_states
                            or outbox_status in protected_outbox_states
                        ):
                            raise PropertyCatalogError(
                                "Cannot relink a source listing while VK delivery is active, "
                                "ambiguous, or historically published"
                            )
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
                outbox = None
                if vk_delivery_request is not None and outbox_lock_ready:
                    cursor.execute("SAVEPOINT catalog_vk_outbox_enqueue")
                    try:
                        outbox = _insert_catalog_vk_outbox(
                            cursor,
                            source_listing_id=str(source_listing_id),
                            property_id=str(property_id),
                            request_data=vk_delivery_request,
                        )
                    except Exception as exc:
                        cursor.execute("ROLLBACK TO SAVEPOINT catalog_vk_outbox_enqueue")
                        cursor.execute("RELEASE SAVEPOINT catalog_vk_outbox_enqueue")
                        delivery_error = type(exc).__name__
                    else:
                        cursor.execute("RELEASE SAVEPOINT catalog_vk_outbox_enqueue")
                elif vk_delivery_request is not None:
                    outbox = None
                result = {
                    "property_id": str(property_id),
                    "source_listing_id": str(source_listing_id),
                    "source": source,
                    "is_new_property": is_new_property,
                    "is_new_listing": is_new_listing,
                    "media_status": statuses[0],
                    "vk_status": statuses[1],
                }
                if vk_delivery is not None:
                    result["vk_delivery"] = outbox
                    result["vk_delivery_error"] = delivery_error
                if normalized_draft_id is not None:
                    draft_changes = {
                        "property_id": result["property_id"],
                        "source_listing_id": result["source_listing_id"],
                        "catalog_status": "saved",
                        "duplicate_candidate": None,
                        "catalog_add_mode": None,
                    }
                    if vk_delivery_request is not None:
                        draft_changes["vk_status"] = (
                            outbox["status"] if outbox else "error"
                        )
                        if outbox and outbox.get("id"):
                            draft_changes["vk_delivery_id"] = outbox["id"]
                    cursor.execute(
                        """
                        UPDATE listing_drafts
                        SET payload = (payload - 'publish_preview_token') || %s::jsonb,
                            updated_at = NOW()
                        WHERE id = %s AND user_id = %s AND status = 'draft'
                        RETURNING id
                        """,
                        (
                            json.dumps(draft_changes, ensure_ascii=False),
                            normalized_draft_id, user_id,
                        ),
                    )
                    if cursor.fetchone() is None:
                        raise PropertyCatalogError(
                            "Persistent listing draft could not be linked to saved catalog object"
                        )
                return result

    return _with_connection(connection, operation)


def find_duplicate_candidates(
    *, draft: dict, excluded_property_ids: list[str] | None = None,
    connection=None, limit: int = 3,
) -> list[dict]:
    """Find conservative same-address candidates, including studio/house/room."""
    if not isinstance(draft, dict):
        raise ValueError("draft must be an object")
    address = normalize_address(draft.get("address"))
    room_key = _room_key(draft.get("rooms"), draft.get("property_type"))
    area = _number(draft.get("area"))
    phone = _phone(
        draft.get("contact_phone") or draft.get("owner_phone") or draft.get("phone")
    )
    if not address or room_key is None or (area is None and len(phone) < 10):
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
                       p.property_type,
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
                LIMIT 500
                """,
                (address, source, normalized_url),
            )
            rows = cursor.fetchall()
            candidates = []
            for row in rows:
                (
                    property_id, old_address, old_rooms, old_area, floor,
                    total_floors, old_property_type, source_listing_id, platform,
                    source_url, title, price, old_phone, last_seen_at, photo_count,
                ) = row
                property_key = str(property_id)
                if property_key in excluded:
                    continue
                if _room_key(old_rooms, old_property_type) != room_key:
                    continue
                old_area_number = _number(old_area)
                area_match = (
                    area is not None and old_area_number is not None
                    and abs(area - old_area_number) <= max(
                        2.0, max(area, old_area_number) * 0.10
                    )
                )
                old_phone_digits = _phone(old_phone)
                phone_match = len(phone) >= 10 and phone == old_phone_digits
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
                    "match_reasons": [
                        reason for matched, reason in (
                            (area_match, "area"), (phone_match, "phone"),
                        ) if matched
                    ],
                })
            candidates.sort(
                key=lambda item: (item["score"], str(item["last_seen_at"] or "")),
                reverse=True,
            )
            return candidates[:max(1, min(int(limit), 5))]

    return _with_connection(connection, operation)


def set_source_listing_vk_status(
    source_listing_id: str, *, status: str, error: str | None = None,
    message_ids: list[int | str] | None = None,
    expected_statuses: list[str] | tuple[str, ...] | None = None,
    publication_mode: str = "send",
    connection=None,
) -> bool:
    allowed = {"pending", "sending", "sent", "error", "unknown", "blocked"}
    normalized_status = str(status or "").strip().lower()
    if normalized_status not in allowed:
        raise ValueError("unsupported VK delivery status")
    expected = None
    if expected_statuses is not None:
        expected = [str(value or "").strip().lower() for value in expected_statuses]
        if not expected or any(value not in allowed for value in expected):
            raise ValueError("unsupported expected VK delivery status")
    safe_error = str(error or "").strip()[:1000] or None
    encoded_ids = json.dumps([str(value) for value in (message_ids or [])])
    normalized_publication_mode = str(publication_mode or "send").strip().lower()
    if normalized_publication_mode not in {"send", "edit"}:
        raise ValueError("publication_mode must be send or edit")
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
                        vk_message_ids = CASE
                            WHEN %s::jsonb <> '[]'::jsonb THEN %s::jsonb
                            ELSE vk_message_ids
                        END,
                        vk_sent_at = CASE
                            WHEN %s IN ('sent', 'partial') AND %s <> 'edit'
                                 AND jsonb_array_length(%s::jsonb) > 0
                            THEN clock_timestamp() ELSE vk_sent_at END,
                        updated_at = NOW()
                    WHERE id = %s
                      AND (%s::text[] IS NULL OR vk_status = ANY(%s::text[]))
                    RETURNING id
                    """,
                    (
                        normalized_status, safe_error, encoded_ids, encoded_ids,
                        normalized_status, normalized_publication_mode, encoded_ids,
                        normalized_id, expected, expected,
                    ),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)



def set_catalog_vk_delivery_source_status(
    delivery_id: str,
    worker_id: str,
    source_listing_id: str,
    *,
    status: str,
    error: str | None = None,
    message_ids: list[int | str] | None = None,
    expected_outbox_statuses: list[str] | tuple[str, ...] = ("processing", "sending"),
    publication_mode: str = "send",
    connection=None,
) -> bool:
    """Update a source status only while this worker owns a live outbox lease."""
    allowed_source = {"pending", "sending", "sent", "error", "unknown", "blocked"}
    allowed_outbox = {"processing", "sending"}
    normalized_status = str(status or "").strip().lower()
    expected = [str(value or "").strip().lower() for value in expected_outbox_statuses]
    if normalized_status not in allowed_source:
        raise ValueError("unsupported VK delivery status")
    if not expected or any(value not in allowed_outbox for value in expected):
        raise ValueError("unsupported expected outbox status")
    worker = str(worker_id or "").strip()
    if not worker or len(worker) > 128:
        raise ValueError("worker_id must be a non-empty string up to 128 characters")
    from uuid import UUID
    try:
        normalized_delivery_id = str(UUID(str(delivery_id)))
        normalized_listing_id = str(UUID(str(source_listing_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("delivery_id and source_listing_id must be valid UUIDs") from exc
    safe_error = str(error or "").strip()[:1000] or None
    encoded_ids = json.dumps([str(value) for value in (message_ids or [])])
    normalized_publication_mode = str(publication_mode or "send").strip().lower()
    if normalized_publication_mode not in {"send", "edit"}:
        raise ValueError("publication_mode must be send or edit")

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                # Lock the outbox row first so recovery/finalization cannot race
                # a stale source-listing status write.
                cursor.execute(
                    """
                    SELECT id
                    FROM catalog_vk_outbox
                    WHERE id = %s AND source_listing_id = %s
                      AND status = ANY(%s::text[])
                      AND lease_owner = %s
                      AND lease_until > clock_timestamp()
                    FOR UPDATE
                    """,
                    (normalized_delivery_id, normalized_listing_id, expected, worker),
                )
                if cursor.fetchone() is None:
                    return False
                cursor.execute(
                    """
                    UPDATE source_listings
                    SET vk_status = %s, vk_error = %s,
                        vk_message_ids = CASE
                            WHEN %s::jsonb <> '[]'::jsonb THEN %s::jsonb
                            ELSE vk_message_ids
                        END,
                        vk_sent_at = CASE
                            WHEN %s IN ('sent', 'partial') AND %s <> 'edit'
                                 AND jsonb_array_length(%s::jsonb) > 0
                            THEN clock_timestamp() ELSE vk_sent_at END,
                        updated_at = NOW()
                    WHERE id = %s
                    RETURNING id
                    """,
                    (
                        normalized_status, safe_error, encoded_ids,
                        encoded_ids, normalized_status, normalized_publication_mode,
                        encoded_ids, normalized_listing_id,
                    ),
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
                SELECT vk_status, vk_error, vk_message_ids, vk_sent_at
                FROM source_listings WHERE id = %s
                """,
                (normalized_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            ids = row[2] if isinstance(row[2], list) else json.loads(row[2] or "[]")
            return {
                "status": row[0], "error": row[1], "message_ids": ids,
                "sent_at": row[3].isoformat() if row[3] else None,
            }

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
                  AND (
                      vk_status IN ('sent', 'sending', 'unknown')
                      OR vk_sent_at IS NOT NULL
                      OR COALESCE(jsonb_array_length(vk_message_ids), 0) > 0
                  )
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
                # Read the property key without taking the source-row lock.
                # All claim paths acquire the property advisory lock before any
                # source-listing row lock; reversing that order can deadlock with
                # the durable outbox claimer (outbox row -> advisory -> source row).
                cursor.execute(
                    "SELECT property_id FROM source_listings WHERE id = %s",
                    (normalized_id,),
                )
                source = cursor.fetchone()
                if source is None:
                    return None
                property_id = str(source[0])

                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtext('catalog_vk_delivery'), hashtext(%s))",
                    (property_id,),
                )
                cursor.execute(
                    "SELECT property_id FROM source_listings WHERE id = %s FOR UPDATE",
                    (normalized_id,),
                )
                locked_source = cursor.fetchone()
                if locked_source is None:
                    return None
                # A concurrent relink may have changed the property between the
                # initial read and lock acquisition. Fail closed; caller can retry.
                if str(locked_source[0]) != property_id:
                    return None
                cursor.execute(
                    """
                    SELECT id, vk_status
                    FROM source_listings
                    WHERE property_id = %s AND id <> %s
                      AND (
                          vk_status IN ('sent', 'sending', 'unknown')
                          OR vk_sent_at IS NOT NULL
                          OR COALESCE(jsonb_array_length(vk_message_ids), 0) > 0
                      )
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


_CATALOG_VK_OUTBOX_STATUSES = {
    "pending", "processing", "sending", "sent", "partial", "error", "unknown", "blocked",
}


def _insert_catalog_vk_outbox(
    cursor, *, source_listing_id: str, property_id: str, request_data: dict,
) -> dict:
    delivery_id = uuid4()
    cursor.execute(
        """
        INSERT INTO catalog_vk_outbox (
            id, source_listing_id, property_id, user_id,
            telegram_chat_id, draft_id, payload, status, result
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, 'pending', %s::jsonb)
        ON CONFLICT (source_listing_id)
        WHERE status IN ('pending', 'processing', 'sending', 'unknown')
        DO NOTHING
        RETURNING id, status, attempts
        """,
        (
            delivery_id, source_listing_id, property_id,
            request_data["user_id"], request_data["telegram_chat_id"],
            request_data["draft_id"], request_data["encoded_payload"],
            request_data["encoded_progress"],
        ),
    )
    inserted = cursor.fetchone()
    if inserted is not None:
        return {
            "id": str(inserted[0]), "status": inserted[1],
            "attempts": inserted[2], "created": True,
        }

    # A previous error row is historical evidence, not a reusable queue slot.
    # Migration 009 deliberately allows multiple terminal rows per source so each
    # user-confirmed repeat gets a fresh UUID. The partial unique index guarantees
    # at most one active row; return that row after an idempotency conflict.
    cursor.execute(
        """
        SELECT id, status, attempts
        FROM catalog_vk_outbox
        WHERE source_listing_id = %s
          AND status IN ('pending', 'processing', 'sending', 'unknown')
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (source_listing_id,),
    )
    existing = cursor.fetchone()
    if existing is None:
        raise PropertyCatalogError(
            "Catalog VK delivery conflict was detected but its row is missing"
        )
    return {
        "id": str(existing[0]), "status": existing[1],
        "attempts": existing[2], "created": False,
    }


def enqueue_catalog_vk_delivery(
    *,
    source_listing_id: str,
    property_id: str,
    user_id: int,
    telegram_chat_id: str | int,
    draft_id: str,
    listing: dict,
    telegram_photo_file_ids: list[str] | None = None,
    connection=None,
) -> dict:
    """Persist a single idempotent VK delivery request without downloading photos."""
    from uuid import UUID
    try:
        normalized_listing_id = str(UUID(str(source_listing_id)))
        normalized_property_id = str(UUID(str(property_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("source_listing_id and property_id must be valid UUIDs") from exc
    request_data = _prepare_catalog_vk_delivery_request(
        user_id=user_id, telegram_chat_id=telegram_chat_id, draft_id=draft_id,
        listing=listing, telegram_photo_file_ids=telegram_photo_file_ids,
    )

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                return _insert_catalog_vk_outbox(
                    cursor, source_listing_id=normalized_listing_id,
                    property_id=normalized_property_id, request_data=request_data,
                )

    return _with_connection(connection, operation)


def _catalog_vk_notification_text(status: str) -> str:
    return {
        "sent": "VK: объявление опубликовано в «Домики 3.0».",
        "partial": "VK: текст опубликован, но часть фотографий загрузить не удалось.",
        "error": "VK: отправка отклонена или не завершилась. Объект сохранён в PostgreSQL.",
        "unknown": "VK: результат отправки неизвестен. Автоматический повтор запрещён; нужна ручная проверка.",
        "blocked": "VK: отправка заблокирована настройкой безопасности или защитой от дублей.",
    }.get(str(status or "").lower(), "VK: статус отправки обновлён.")


def claim_next_catalog_vk_notification(
    *, worker_id: str, lease_seconds: int = 90, connection=None,
) -> dict | None:
    """Claim one durable owner notice; expired sends become unknown, never resent."""
    worker = str(worker_id or "").strip()
    if not worker or len(worker) > 128:
        raise ValueError("worker_id must be a non-empty string up to 128 characters")
    lease = max(30, min(int(lease_seconds), 600))

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE catalog_vk_notification_outbox
                    SET status = 'unknown', lease_owner = NULL, lease_until = NULL,
                        last_error = COALESCE(last_error, 'Notification send lease expired; remote outcome is unknown'),
                        updated_at = NOW()
                    WHERE status = 'sending'
                      AND (lease_until IS NULL OR lease_until <= clock_timestamp())
                    """
                )
                cursor.execute(
                    """
                    WITH candidate AS (
                        SELECT id
                        FROM catalog_vk_notification_outbox
                        WHERE status IN ('pending', 'error')
                          AND available_at <= clock_timestamp()
                          AND attempts < 5
                        ORDER BY available_at, created_at, id
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    )
                    UPDATE catalog_vk_notification_outbox AS notice
                    SET status = 'sending', attempts = notice.attempts + 1,
                        lease_owner = %s,
                        lease_until = clock_timestamp() + (%s * INTERVAL '1 second'),
                        updated_at = NOW()
                    FROM candidate
                    WHERE notice.id = candidate.id
                    RETURNING notice.id, notice.delivery_id, notice.telegram_chat_id,
                        notice.message_text, notice.attempts
                    """,
                    (worker, lease),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                return {
                    "id": str(row[0]), "delivery_id": str(row[1]),
                    "telegram_chat_id": row[2], "message_text": row[3],
                    "attempts": row[4],
                }

    return _with_connection(connection, operation)


def finish_catalog_vk_notification(
    notification_id: str,
    *,
    worker_id: str,
    status: str,
    error: str | None = None,
    retry_after_seconds: int = 30,
    connection=None,
) -> bool:
    from uuid import UUID
    normalized_status = str(status or "").strip().lower()
    if normalized_status not in {"sent", "error", "unknown", "failed"}:
        raise ValueError("invalid catalog VK notification status")
    worker = str(worker_id or "").strip()
    if not worker or len(worker) > 128:
        raise ValueError("worker_id must be a non-empty string up to 128 characters")
    try:
        normalized_id = str(UUID(str(notification_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("notification_id must be a valid UUID") from exc
    retry_after = max(5, int(retry_after_seconds))
    safe_error = str(error or "").strip()[:1000] or None

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE catalog_vk_notification_outbox
                    SET status = %s,
                        available_at = CASE WHEN %s = 'error'
                            THEN clock_timestamp() + (%s * INTERVAL '1 second')
                            ELSE available_at END,
                        lease_owner = NULL, lease_until = NULL,
                        last_error = %s,
                        sent_at = CASE WHEN %s = 'sent' THEN NOW() ELSE sent_at END,
                        updated_at = NOW()
                    WHERE id = %s AND status = 'sending'
                      AND lease_owner = %s AND lease_until > clock_timestamp()
                    RETURNING id
                    """,
                    (
                        normalized_status, normalized_status, retry_after,
                        safe_error, normalized_status, normalized_id, worker,
                    ),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


def claim_next_catalog_vk_delivery(
    *,
    worker_id: str,
    lease_seconds: int = 300,
    max_attempts: int = 3,
    connection=None,
) -> dict | None:
    worker = str(worker_id or "").strip()
    if not worker or len(worker) > 128:
        raise ValueError("worker_id must be a non-empty string up to 128 characters")
    lease = max(60, min(int(lease_seconds), 1800))
    attempts_limit = max(1, min(int(max_attempts), 10))

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                # Expired sending leases are recovered separately so owners can be notified.
                cursor.execute(
                    """
                    UPDATE catalog_vk_outbox
                    SET status = 'pending',
                        attempts = attempts + CASE
                            WHEN COALESCE((result->>'next_photo_index')::integer, 0)
                                 < COALESCE((result->>'photo_count')::integer, 0)
                            THEN 1 ELSE 0
                        END,
                        lease_until = NULL, lease_owner = NULL,
                        error = COALESCE(error, 'Worker lease expired before VK sending began'),
                        completed_at = NULL,
                        updated_at = NOW()
                    WHERE status = 'processing'
                      AND (lease_until IS NULL OR lease_until <= clock_timestamp())
                      AND attempts < %s
                      AND attempts + CASE
                          WHEN COALESCE((result->>'next_photo_index')::integer, 0)
                               < COALESCE((result->>'photo_count')::integer, 0)
                          THEN 1 ELSE 0
                      END < %s
                    """,
                    (attempts_limit, attempts_limit),
                )
                cursor.execute(
                    """
                    WITH candidate AS (
                        SELECT id
                        FROM catalog_vk_outbox
                        WHERE attempts < %s
                          AND (
                              status = 'pending'
                              OR (
                                  status = 'error'
                                  AND updated_at <= NOW()
                                      - (LEAST(300, 5 * GREATEST(attempts, 1)) * INTERVAL '1 second')
                              )
                          )
                        ORDER BY created_at, id
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    )
                    UPDATE catalog_vk_outbox AS delivery
                    SET status = 'processing',
                        attempts = CASE
                            WHEN COALESCE((delivery.result->>'next_photo_index')::integer, 0)
                                 >= COALESCE((delivery.result->>'photo_count')::integer, 0)
                            THEN delivery.attempts + 1
                            ELSE delivery.attempts
                        END,
                        lease_until = clock_timestamp() + (%s * INTERVAL '1 second'),
                        lease_owner = %s, updated_at = NOW()
                    FROM candidate
                    WHERE delivery.id = candidate.id
                    RETURNING delivery.id, delivery.source_listing_id,
                        delivery.property_id, delivery.user_id,
                        delivery.telegram_chat_id, delivery.draft_id,
                        delivery.payload, delivery.attempts, delivery.result
                    """,
                    (attempts_limit, lease, worker),
                )
                row = cursor.fetchone()
                if row is None:
                    return None

                # Serialize deliveries for the same property, including rows
                # created from different source URLs. The advisory lock is held
                # until this claim transaction commits, so a concurrent claimant
                # re-checks after the first claim becomes visible.
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtext('catalog_vk_delivery'), hashtext(%s))",
                    (str(row[2]),),
                )
                cursor.execute(
                    """
                    SELECT source.id, source.vk_status, delivery.status
                    FROM source_listings AS source
                    LEFT JOIN catalog_vk_outbox AS delivery
                      ON delivery.source_listing_id = source.id
                    WHERE source.property_id = %s
                      AND source.id <> %s
                      AND (
                          source.vk_status IN ('sent', 'sending', 'unknown')
                          OR source.vk_sent_at IS NOT NULL
                          OR COALESCE(jsonb_array_length(source.vk_message_ids), 0) > 0
                          OR delivery.status IN ('processing', 'sending', 'sent', 'partial', 'unknown')
                      )
                    ORDER BY source.updated_at DESC
                    LIMIT 1
                    """,
                    (str(row[2]), str(row[1])),
                )
                existing_publication = cursor.fetchone()
                if existing_publication is not None:
                    reason = (
                        "Another source for this property already has a VK publication "
                        "or an unresolved delivery"
                    )
                    cursor.execute(
                        """
                        UPDATE catalog_vk_outbox
                        SET status = 'blocked', error = %s,
                            lease_owner = NULL, lease_until = NULL,
                            completed_at = NOW(), updated_at = NOW()
                        WHERE id = %s AND status = 'processing' AND lease_owner = %s
                        """,
                        (reason, row[0], worker),
                    )
                    cursor.execute(
                        """
                        UPDATE source_listings
                        SET vk_status = 'blocked', vk_error = %s, updated_at = NOW()
                        WHERE id = %s
                        """,
                        (reason, row[1]),
                    )
                    cursor.execute(
                        """
                        UPDATE listing_drafts
                        SET payload = (payload - 'publish_preview_token')
                                      || jsonb_build_object('vk_status', 'blocked'),
                            updated_at = NOW()
                        WHERE id = %s AND user_id = %s AND status = 'draft'
                        """,
                        (row[5], row[3]),
                    )
                    cursor.execute(
                        """
                        INSERT INTO catalog_vk_notification_outbox
                            (id, delivery_id, telegram_chat_id, message_text)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (delivery_id) DO NOTHING
                        """,
                        (
                            str(uuid4()), str(row[0]), row[4],
                            _catalog_vk_notification_text("blocked"),
                        ),
                    )
                    return None

                keys = (
                    "id", "source_listing_id", "property_id", "user_id",
                    "telegram_chat_id", "draft_id", "payload", "attempts", "result",
                )
                result = dict(zip(keys, row))
                result["id"] = str(result["id"])
                result["source_listing_id"] = str(result["source_listing_id"])
                result["property_id"] = str(result["property_id"])
                if not isinstance(result["payload"], dict):
                    result["payload"] = json.loads(result["payload"] or "{}")
                if not isinstance(result["result"], dict):
                    result["result"] = json.loads(result["result"] or "{}")
                return result

    return _with_connection(connection, operation)



def recover_expired_catalog_vk_deliveries(
    *, max_attempts: int = 3, connection=None,
) -> list[dict]:
    """Recover expired sends as unknown and exhausted pre-send work as error."""
    attempts_limit = max(1, min(int(max_attempts), 10))

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, source_listing_id, draft_id, user_id, telegram_chat_id,
                        CASE WHEN status = 'sending' THEN 'unknown' ELSE 'error' END
                    FROM catalog_vk_outbox
                    WHERE (lease_until IS NULL OR lease_until <= clock_timestamp())
                      AND (
                          status = 'sending'
                          OR (
                              status = 'processing'
                              AND (
                                  attempts >= %s
                                  OR attempts + CASE
                                      WHEN COALESCE((result->>'next_photo_index')::integer, 0)
                                           < COALESCE((result->>'photo_count')::integer, 0)
                                      THEN 1 ELSE 0
                                  END >= %s
                              )
                          )
                      )
                    ORDER BY lease_until NULLS FIRST, id
                    FOR UPDATE SKIP LOCKED
                    LIMIT 50
                    """,
                    (attempts_limit, attempts_limit),
                )
                rows = cursor.fetchall()
                if not rows:
                    return []
                delivery_ids = [row[0] for row in rows]
                cursor.execute(
                    """
                    UPDATE source_listings AS source
                    SET vk_status = CASE
                            WHEN delivery.status = 'sending' THEN 'unknown'
                            ELSE 'error'
                        END,
                        vk_error = COALESCE(
                            source.vk_error,
                            CASE
                                WHEN delivery.status = 'sending'
                                THEN 'VK delivery outcome unknown after outbox sending lease expired'
                                ELSE 'VK delivery preparation exhausted its retry limit before sending'
                            END
                        ),
                        updated_at = NOW()
                    FROM catalog_vk_outbox AS delivery
                    WHERE delivery.id = ANY(%s::uuid[])
                      AND source.id = delivery.source_listing_id
                    """,
                    (delivery_ids,),
                )
                cursor.execute(
                    """
                    UPDATE catalog_vk_outbox
                    SET status = CASE WHEN status = 'sending' THEN 'unknown' ELSE 'error' END,
                        error = COALESCE(
                            error,
                            CASE
                                WHEN status = 'sending'
                                THEN 'VK delivery outcome unknown after sending lease expired'
                                ELSE 'VK delivery preparation exhausted its retry limit before sending'
                            END
                        ),
                        attempts = attempts + CASE
                            WHEN status = 'processing' AND attempts < %s
                                 AND COALESCE((result->>'next_photo_index')::integer, 0)
                                     < COALESCE((result->>'photo_count')::integer, 0)
                            THEN 1 ELSE 0
                        END,
                        lease_until = NULL, lease_owner = NULL,
                        completed_at = NOW(), updated_at = NOW()
                    WHERE id = ANY(%s::uuid[])
                      AND (lease_until IS NULL OR lease_until <= clock_timestamp())
                    RETURNING id, draft_id, user_id, telegram_chat_id, status
                    """,
                    (attempts_limit, delivery_ids),
                )
                recovered = cursor.fetchall()
                # Persist the Telegram draft's VK status in this same recovery
                # transaction. Otherwise a transient draft-update failure after
                # recovery would leave a stale UI state forever: the terminal
                # outbox row is no longer eligible for recovery on the next pass.
                cursor.execute(
                    """
                    UPDATE listing_drafts AS draft
                    SET payload = (draft.payload - 'publish_preview_token')
                                  || jsonb_build_object('vk_status', delivery.status),
                        updated_at = NOW()
                    FROM catalog_vk_outbox AS delivery
                    WHERE delivery.id = ANY(%s::uuid[])
                      AND draft.id = delivery.draft_id
                      AND draft.user_id = delivery.user_id
                      AND draft.status = 'draft'
                    """,
                    (delivery_ids,),
                )
                for row in recovered:
                    recovered_status = str(row[4] or "unknown")
                    if recovered_status == "error":
                        notice_text = (
                            "VK: обработка объявления исчерпала лимит попыток до отправки. "
                            "Объявление не опубликовано; проверьте данные и повторите позже."
                        )
                    else:
                        notice_text = (
                            "VK: результат отправки неизвестен после сбоя обработчика. "
                            "Автоматический повтор запрещён; проверьте чат «Домики 3.0»."
                        )
                    cursor.execute(
                        """
                        INSERT INTO catalog_vk_notification_outbox
                            (id, delivery_id, telegram_chat_id, message_text)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (delivery_id) DO NOTHING
                        """,
                        (str(uuid4()), row[0], row[3], notice_text),
                    )
                return [
                    {
                        "id": str(row[0]), "draft_id": row[1],
                        "user_id": row[2], "telegram_chat_id": row[3],
                        "status": row[4],
                    }
                    for row in recovered
                ]

    return _with_connection(connection, operation)


def update_catalog_vk_delivery_progress(
    delivery_id: str,
    *,
    worker_id: str,
    result: dict,
    connection=None,
) -> bool:
    """Persist one photo-step result and release the lease for the next step."""
    from uuid import UUID
    worker = str(worker_id or "").strip()
    if not worker or len(worker) > 128:
        raise ValueError("worker_id must be a non-empty string up to 128 characters")
    try:
        normalized_id = str(UUID(str(delivery_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("delivery_id must be a valid UUID") from exc
    encoded_result = json.dumps(result or {}, ensure_ascii=False)

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE catalog_vk_outbox
                    SET status = 'pending', result = %s::jsonb,
                        error = NULL, lease_until = NULL, lease_owner = NULL,
                        updated_at = NOW()
                    WHERE id = %s AND status = 'processing'
                      AND lease_owner = %s AND lease_until > clock_timestamp()
                    RETURNING id
                    """,
                    (encoded_result, normalized_id, worker),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)


class _CatalogVKSourceStatusConflict(RuntimeError):
    """The linked source listing cannot enter the outbox-owned sending state."""


def mark_catalog_vk_delivery_sending(
    delivery_id: str, *, worker_id: str, lease_seconds: int = 300, connection=None,
) -> bool:
    from uuid import UUID
    worker = str(worker_id or "").strip()
    if not worker or len(worker) > 128:
        raise ValueError("worker_id must be a non-empty string up to 128 characters")
    try:
        normalized_id = str(UUID(str(delivery_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("delivery_id must be a valid UUID") from exc
    lease = max(60, min(int(lease_seconds), 1800))

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                # The outbox row is always locked first. This is the same order
                # used by catalog finalization/recovery and prevents a stale
                # source-status transition from racing a recovered lease.
                cursor.execute(
                    """
                    UPDATE catalog_vk_outbox
                    SET status = 'sending',
                        lease_until = clock_timestamp() + (%s * INTERVAL '1 second'),
                        updated_at = NOW()
                    WHERE id = %s AND status = 'processing'
                      AND lease_owner = %s AND lease_until > clock_timestamp()
                    RETURNING source_listing_id
                    """,
                    (lease, normalized_id, worker),
                )
                row = cursor.fetchone()
                if row is None:
                    return False

                # Repeat publication of the same source is allowed, so a prior
                # sent state may transition back to sending only under this
                # fresh outbox claim. Other states are not silently overwritten.
                cursor.execute(
                    """
                    UPDATE source_listings
                    SET vk_status = 'sending', vk_error = NULL, updated_at = NOW()
                    WHERE id = %s AND vk_status IN ('pending', 'error', 'sent')
                    RETURNING id
                    """,
                    (row[0],),
                )
                if cursor.fetchone() is None:
                    # Raising inside the transaction rolls the outbox update
                    # back as well; never leave outbox='sending' with a stale
                    # source-listing state.
                    raise _CatalogVKSourceStatusConflict()
                return True

    try:
        return _with_connection(connection, operation)
    except _CatalogVKSourceStatusConflict:
        return False



def renew_catalog_vk_delivery_lease(
    delivery_id: str,
    *,
    worker_id: str,
    lease_seconds: int = 300,
    connection=None,
) -> bool:
    """Extend a live processing/sending lease; never resurrect an expired or recovered lease."""
    from uuid import UUID
    worker = str(worker_id or "").strip()
    if not worker or len(worker) > 128:
        raise ValueError("worker_id must be a non-empty string up to 128 characters")
    try:
        normalized_id = str(UUID(str(delivery_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("delivery_id must be a valid UUID") from exc
    lease = max(60, min(int(lease_seconds), 1800))

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE catalog_vk_outbox
                    SET lease_until = clock_timestamp() + (%s * INTERVAL '1 second'),
                        updated_at = NOW()
                    WHERE id = %s AND status IN ('processing', 'sending')
                      AND lease_owner = %s
                      AND lease_until > clock_timestamp()
                    RETURNING id
                    """,
                    (lease, normalized_id, worker),
                )
                return cursor.fetchone() is not None

    return _with_connection(connection, operation)

def finish_catalog_vk_delivery(
    delivery_id: str,
    *,
    worker_id: str,
    status: str,
    result: dict | None = None,
    error: str | None = None,
    connection=None,
) -> bool:
    from uuid import UUID
    normalized_status = str(status or "").strip().lower()
    if normalized_status not in _CATALOG_VK_OUTBOX_STATUSES - {"pending", "processing", "sending"}:
        raise ValueError("invalid catalog VK delivery status")
    worker = str(worker_id or "").strip()
    if not worker or len(worker) > 128:
        raise ValueError("worker_id must be a non-empty string up to 128 characters")
    try:
        normalized_id = str(UUID(str(delivery_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("delivery_id must be a valid UUID") from exc
    encoded_result = json.dumps(result or {}, ensure_ascii=False)
    safe_error = str(error or "").strip()[:1000] or None

    def operation(db):
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE catalog_vk_outbox
                    SET status = %s, result = %s::jsonb, error = %s,
                        lease_until = NULL, lease_owner = NULL,
                        attempts = attempts + CASE
                            WHEN %s = 'error' AND status = 'processing'
                                 AND COALESCE((result->>'next_photo_index')::integer, 0)
                                     < COALESCE((result->>'photo_count')::integer, 0)
                            THEN 1 ELSE 0
                        END,
                        completed_at = CASE
                            WHEN %s IN ('sent', 'partial', 'unknown', 'blocked')
                                 OR attempts + CASE
                                     WHEN %s = 'error' AND status = 'processing'
                                          AND COALESCE((result->>'next_photo_index')::integer, 0)
                                              < COALESCE((result->>'photo_count')::integer, 0)
                                     THEN 1 ELSE 0
                                 END >= 3 THEN NOW()
                            ELSE NULL
                        END,
                        updated_at = NOW()
                    WHERE id = %s AND status IN ('processing', 'sending')
                      AND lease_owner = %s AND lease_until > clock_timestamp()
                    RETURNING source_listing_id, draft_id, user_id,
                        completed_at IS NOT NULL
                    """,
                    (
                        normalized_status, encoded_result, safe_error,
                        normalized_status, normalized_status, normalized_status,
                        normalized_id, worker,
                    ),
                )
                finalized = cursor.fetchone()
                if finalized is None:
                    return False

                # Keep source listing and persistent Telegram draft aligned with
                # the outbox in this same transaction. A partial publication means
                # the VK text exists even though some photos failed.
                source_status = "sent" if normalized_status == "partial" else normalized_status
                message_ids = (result or {}).get("vk_message_ids") or []
                encoded_ids = json.dumps([str(value) for value in message_ids])
                cursor.execute(
                    """
                    UPDATE source_listings
                    SET vk_status = %s,
                        vk_error = %s,
                        vk_message_ids = CASE
                            WHEN %s::jsonb <> '[]'::jsonb THEN %s::jsonb
                            ELSE vk_message_ids
                        END,
                        vk_sent_at = CASE
                            WHEN %s IN ('sent', 'partial')
                                 AND COALESCE((%s::jsonb)->>'publication_mode', 'send') <> 'edit'
                                 AND jsonb_array_length(%s::jsonb) > 0
                            THEN clock_timestamp() ELSE vk_sent_at END,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (
                        source_status, safe_error, encoded_ids, encoded_ids,
                        normalized_status, encoded_result, encoded_ids, finalized[0],
                    ),
                )
                cursor.execute(
                    """
                    UPDATE listing_drafts
                    SET payload = (payload - 'publish_preview_token')
                                  || jsonb_build_object('vk_status', %s),
                        updated_at = NOW()
                    WHERE id = %s AND user_id = %s AND status = 'draft'
                    """,
                    (normalized_status, finalized[1], finalized[2]),
                )
                # An error with a live retry budget is not a final outcome.
                # Do not consume the one-notice-per-delivery slot until the
                # delivery succeeds, becomes ambiguous/blocked, or exhausts retries.
                if normalized_status != "error" or finalized[3]:
                    cursor.execute(
                        """
                        INSERT INTO catalog_vk_notification_outbox
                            (id, delivery_id, telegram_chat_id, message_text)
                        SELECT %s, id, telegram_chat_id, %s
                        FROM catalog_vk_outbox
                        WHERE id = %s
                        ON CONFLICT (delivery_id) DO NOTHING
                        """,
                        (str(uuid4()), _catalog_vk_notification_text(normalized_status), normalized_id),
                    )
                return True

    return _with_connection(connection, operation)
