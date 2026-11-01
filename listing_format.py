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

    match = re.search(r"(?<!\d)(\d+)(?!\d)", normalized)
    if not match:
        return ""

    count = int(match.group(1))
    if count <= 0:
        return ""

    if count == 1:
        return "1-комнатная квартира"

    return f"{count}х комнатная квартира"
