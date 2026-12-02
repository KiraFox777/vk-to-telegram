"""Persistent, precedence-safe district corrections learned in the editor."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from address_utils import normalize_street_name
from database import connect
from district_house_rules import get_street_house_rule

logger = logging.getLogger("app")
_ROOT = Path(__file__).resolve().parent


def _load_mapping(filename: str) -> dict:
    with (_ROOT / filename).open("r", encoding="utf-8-sig") as source:
        value = json.load(source)
    return value if isinstance(value, dict) else {}


_ADDRESS_DISTRICTS = _load_mapping("address_districts_final.json")
_STREET_DISTRICTS = _load_mapping("address_districts_streets.json")

_STREET_TYPES = (
    r"улица|ул\.?|проспект|пр-т|пр-кт|проезд|пр-д|пр|шоссе|площадь|пл\."
)
_HOUSE_PATTERN = (
    r"(?:д(?:ом)?\.?\s*)?"
    r"(\d+[а-я]?(?:/\d+[а-я]?)?(?:\s*(?:к|корп(?:ус)?|стр(?:оение)?)\.?\s*\d+[а-я]?)?)"
)


def _normalize_street(value: str) -> str:
    text = normalize_street_name(str(value or "")).casefold().replace("ё", "е")
    text = re.sub(rf"^(?:{_STREET_TYPES})\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(rf"\s+(?:{_STREET_TYPES})$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip(" ,.-")
    text = re.sub(r"(?<![а-яё\w])(\d+)й\b", r"\1", text)
    return text


def normalize_district_rule_key(address: str) -> tuple[str, str, str, str]:
    """Return (type, key, normalized street, house); type is address or street."""
    raw = normalize_street_name(str(address or "")).strip()
    if not raw:
        return "", "", "", ""

    parts = [part.strip() for part in raw.split(",") if part.strip()]
    candidate = parts[-1] if parts else raw
    house = ""
    street_part = candidate

    match = re.fullmatch(_HOUSE_PATTERN, candidate, flags=re.IGNORECASE)
    if match:
        if len(parts) < 2:
            return "", "", "", ""
        house = re.sub(r"\s+", " ", match.group(1).casefold().replace("ё", "е")).strip()
        street_part = parts[-2]
    else:
        match = re.fullmatch(
            rf"(.+?)\s+{_HOUSE_PATTERN}",
            candidate,
            flags=re.IGNORECASE,
        )
        if match:
            street_part = match.group(1)
            house = re.sub(r"\s+", " ", match.group(2).casefold().replace("ё", "е")).strip()

    street = _normalize_street(street_part)
    if not street:
        return "", "", "", ""
    if house:
        return "address", f"{street}|{house}", street, house
    return "street", street, street, ""


def _static_key_set(mapping: dict, rule_type: str) -> set[str]:
    result = set()
    for key in mapping:
        current_type, normalized_key, _street, _house = normalize_district_rule_key(str(key))
        if current_type == rule_type and normalized_key:
            result.add(normalized_key)
    return result


_STATIC_EXACT_KEYS = _static_key_set(_ADDRESS_DISTRICTS, "address")
_STATIC_STREET_KEYS = (
    _static_key_set(_STREET_DISTRICTS, "street")
    | _static_key_set(_ADDRESS_DISTRICTS, "street")
)


def learn_district_rule(
    address: str, district: str, *, user_id: int | None = None, connection=None,
) -> dict:
    """Insert a correction without overriding static or previously learned rules."""
    selected = str(district or "").strip()
    rule_type, key, street, house = normalize_district_rule_key(address)
    if not selected or not rule_type or not key:
        return {"status": "invalid_address"}

    if rule_type == "address":
        # Explicit house-number rules always outrank learned corrections.
        base_house_match = re.match(r"\d+[а-я]?", house, flags=re.IGNORECASE)
        base_house = base_house_match.group(0) if base_house_match else house
        if get_street_house_rule(street, base_house):
            return {"status": "protected_house_rule"}
        if key in _STATIC_EXACT_KEYS:
            return {"status": "protected_exact_rule"}
    elif key in _STATIC_STREET_KEYS:
        return {"status": "protected_street_rule"}

    own_connection = connection is None
    db = connection or connect()
    try:
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO district_learning_rules
                        (rule_type, normalized_key, district, source_address, created_by)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (rule_type, normalized_key) DO NOTHING
                    RETURNING district
                    """,
                    (rule_type, key, selected, str(address or "")[:500], user_id),
                )
                inserted = cursor.fetchone()
                if inserted:
                    return {"status": "saved", "district": str(inserted[0])}
                cursor.execute(
                    """
                    SELECT district
                    FROM district_learning_rules
                    WHERE rule_type = %s AND normalized_key = %s
                    """,
                    (rule_type, key),
                )
                existing = cursor.fetchone()
                existing_district = str(existing[0]) if existing else ""
                if existing_district == selected:
                    return {"status": "already_exists", "district": existing_district}
                return {"status": "existing_rule_conflict", "district": existing_district}
    finally:
        if own_connection and db is not None:
            db.close()


def get_learned_district_rules(*, connection=None) -> list[dict]:
    own_connection = connection is None
    db = connection
    try:
        if db is None:
            db = connect()
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT rule_type, normalized_key, district
                FROM district_learning_rules
                ORDER BY id
                """
            )
            return [
                {
                    "rule_type": str(row[0]),
                    "normalized_key": str(row[1]),
                    "district": str(row[2]),
                }
                for row in cursor.fetchall()
            ]
    except Exception as exc:
        # Keep parsing available before the staging migration is approved/applied.
        logger.warning("DISTRICT_RULES_READ_FAILED error_type=%s", type(exc).__name__)
        return []
    finally:
        if own_connection and db is not None:
            db.close()
