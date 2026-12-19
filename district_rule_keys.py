"""Pure normalization helpers shared by district learning and resolution."""
from __future__ import annotations

import re

from address_utils import normalize_street_name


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
