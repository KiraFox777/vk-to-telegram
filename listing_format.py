import re


_ALLOWED_CHARACTERISTICS = {
    "балкон",
    "стиральная машина",
    "лифт",
}


def _normalize_characteristic_title(value):
    return " ".join(
        str(value or "").replace("ё", "е").casefold().split()
    )


def filter_characteristics(items):
    """Оставляет только согласованные характеристики объявления."""
    if not isinstance(items, (list, tuple)):
        return []

    result = []
    for item in items:
        if not isinstance(item, dict):
            continue

        title = item.get("title") or item.get("slug") or ""
        if _normalize_characteristic_title(title) in _ALLOWED_CHARACTERISTICS:
            result.append(item)

    return result



def extract_rooms(value, *fallback_values):
    """Извлекает число комнат из поля, заголовка или описания объявления."""
    candidates = (value, *fallback_values)

    room_patterns = (
        r"\b(\d+)\s*[-‑–]?\s*к(?:\.|омнат|\b)",
        r"\b(\d+)\s*[-‑–]?\s*[хx×]\s*(?:изолированн\w+\s+)?комнат",
        r"\b(\d+)\s+комнат",
    )

    for candidate in candidates:
        text = str(candidate or "").strip()
        if not text:
            continue

        normalized = text.casefold().replace("ё", "е")
        if re.search(r"\bстуди[яи]\b", normalized):
            return "Студия"

        if normalized in {"дом", "комната"}:
            return "Дом" if normalized == "дом" else "Комната"

        numeric_match = re.fullmatch(r"(\d+)(?:[.,]0+)?", normalized)
        if numeric_match:
            count = int(numeric_match.group(1))
            if count > 0:
                return str(count)
            continue

        for pattern in room_patterns:
            match = re.search(pattern, normalized, re.IGNORECASE)
            if match:
                count = int(match.group(1))
                if count > 0:
                    return str(count)

    return ""


def format_rooms(value):
    """Возвращает единый вид комнат: студия, 1-комнатная, 2х комнатная."""
    if isinstance(value, (list, tuple)):
        value = " ".join(str(item) for item in value)

    text = str(value or "").strip()
    if not text:
        return ""

    normalized = text.casefold().replace("ё", "е")

    if re.search(r"\bстуди[яи]\b", normalized):
        return "Студия"

    if normalized in {"дом", "комната"}:
        return "Дом" if normalized == "дом" else "Комната"

    match = re.search(r"(?<!\d)(\d+)(?!\d)", normalized)
    if not match:
        return ""

    count = int(match.group(1))
    if count <= 0:
        return ""

    if count == 1:
        return "1-комнатная квартира"

    return f"{count}х комнатная квартира"
