import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from district_house_rules import get_street_house_rule
from district_learning import normalize_district_rule_key
from address_utils import normalize_street_name
from listing_format import filter_characteristics, format_rooms


def _flatten_youla_field_definitions(fields):
    result = {}

    def walk(items):
        if not isinstance(items, list):
            return

        for item in items:
            if not isinstance(item, dict):
                continue

            slug = item.get("slug")
            if slug:
                result[slug] = item

            walk(item.get("subfields") or [])

    walk(fields)
    return result


def _normalize_youla_number(value, factor=None):
    try:
        number = Decimal(str(value).strip().replace(",", "."))
        if factor not in (None, "", 0, "0"):
            number /= Decimal(str(factor))
    except (InvalidOperation, ValueError, TypeError, ZeroDivisionError):
        return value

    if number == number.to_integral_value():
        return int(number)

    return float(number)


def _extract_youla_characteristics(product, state):
    entities = state.get("entities") or {}
    definitions = _flatten_youla_field_definitions(
        entities.get("fields") or []
    )

    excluded = {
        "category",
        "subcategory",
        "realty_hidden_location",
    }

    result = []

    for attribute in product.get("attributes") or []:
        if not isinstance(attribute, dict):
            continue

        slug = attribute.get("slug")
        if not slug or slug in excluded:
            continue

        definition = definitions.get(slug) or {}
        params = definition.get("params") or {}
        field_type = definition.get("type") or ""
        unit = params.get("unit") or ""

        raw_value = attribute.get("rawValue")
        source_values = attribute.get("values") or []

        values = []
        for item in source_values:
            if isinstance(item, dict):
                value = item.get("value")
            else:
                value = item

            if value is not None and str(value).strip():
                values.append(str(value).strip())

        if field_type in ("float", "int"):
            source = raw_value
            if source in (None, "") and values:
                source = values[0]

            if source in (None, ""):
                continue

            factor = params.get("floatFactor") if field_type == "float" else None
            value = _normalize_youla_number(source, factor)

        elif values:
            value = values[0] if len(values) == 1 else values

        elif raw_value not in (None, ""):
            value = raw_value

        else:
            continue

        if value in (None, "", []):
            continue

        if isinstance(value, list):
            display_value = ", ".join(str(item) for item in value)
        else:
            display_value = str(value)

        if unit:
            display_value = "{} {}".format(display_value, unit)

        result.append({
            "slug": slug,
            "title": definition.get("title") or slug,
            "type": field_type,
            "unit": unit,
            "value": value,
            "display_value": display_value,
            "raw_value": raw_value,
        })

    return result


YOULA_MARKER = "window.__YOULA_STATE__ = "


ADDRESS_DISTRICTS_PATH = (
    Path(__file__).resolve().parent
    / "address_districts_final.json"
)
STREET_DISTRICTS_PATH = (
    Path(__file__).resolve().parent
    / "address_districts_streets.json"
)
with STREET_DISTRICTS_PATH.open(
    "r",
    encoding="utf-8",
) as f:
    STREET_DISTRICTS = json.load(f)

with ADDRESS_DISTRICTS_PATH.open(
    "r",
    encoding="utf-8",
) as f:
    ADDRESS_DISTRICTS = json.load(f)


_LEARNED_DISTRICT_RULES = {"address": {}, "street": {}}


def set_learned_district_rules(rules) -> None:
    """Replace the in-memory learned rules snapshot supplied by Render."""
    global _LEARNED_DISTRICT_RULES
    normalized = {"address": {}, "street": {}}
    for item in rules or []:
        if not isinstance(item, dict):
            continue
        rule_type = str(item.get("rule_type") or "").strip().lower()
        key = str(item.get("normalized_key") or "").strip()
        district = str(item.get("district") or "").strip()
        if rule_type in normalized and key and district:
            normalized[rule_type][key] = district
    _LEARNED_DISTRICT_RULES = normalized


def get_district_by_address(address: str) -> str:
    """
    Определяет район по адресу.

    Приоритет:
    1. Точный адрес из address_districts_final.json.
    2. Улица из address_districts_streets.json.
    3. Пустая строка.

    Главный принцип:
    из сложного адреса извлекается ТОЛЬКО НАЗВАНИЕ УЛИЦЫ.

    Поддерживаются варианты:

        Фонтанная улица, 13
        улица Фонтанная, 13

        Засечное, Фонтанная улица, 13
        Засечное, улица Фонтанная, 13

        ЖК Лугометрия, Яшиной улица, 16
        ЖК Лугометрия, улица Яшиной, 16

        Генерала Глазунова, 19
        улица Генерала Глазунова, 19

        65-летия Победы, 31
        улица 65-летия Победы, 31
    """

    if not address:
        return ""

    original_address = str(address).strip()

    if not original_address:
        return ""

    # Единая нормализация адреса применяется до извлечения улицы и района.
    original_address = normalize_street_name(original_address)

    # -------------------------------------------------
    # 1. БАЗОВАЯ НОРМАЛИЗАЦИЯ
    # -------------------------------------------------

    address = original_address.lower()
    address = address.replace("ё", "е")

    # Не уничтожаем запятые!
    # Они нужны для отделения ЖК / населённого пункта
    # от реальной улицы.
    address = re.sub(r"\s+", " ", address).strip()

    # -------------------------------------------------
    # 2. ТИПЫ УЛИЦ
    # -------------------------------------------------

    street_types = (
        r"улица|ул\.|проспект|пр-т|проезд|пр-д|пр|шоссе|площадь|пл"
    )

    # -------------------------------------------------
    # 3. НОРМАЛИЗАЦИЯ НАЗВАНИЯ УЛИЦЫ
    # -------------------------------------------------

    def normalize_street_name_local(name: str) -> str:

        name = str(name).strip().lower()
        name = name.replace("ё", "е")

        # Убираем тип улицы в начале.
        name = re.sub(
            rf"^(?:{street_types})\s+",
            "",
            name,
            flags=re.IGNORECASE,
        )

        # Убираем тип улицы в конце.
        name = re.sub(
            rf"\s+(?:{street_types})$",
            "",
            name,
            flags=re.IGNORECASE,
        )

        # Убираем кавычки вокруг ЖК и прочего,
        # если они каким-то образом попали сюда.
        name = name.strip(" ,.-")

        name = re.sub(
            r"\s+",
            " ",
            name,
        ).strip()

        return name

    # -------------------------------------------------
    # 4. РАЗБИВАЕМ АДРЕС ПО ЗАПЯТЫМ
    # -------------------------------------------------
    #
    # Это принципиально важно.
    #
    # Например:
    #
    # ЖК Лугометрия, Яшиной улица, 16
    #
    # превращается в:
    #
    # [
    #   "жк лугометрия",
    #   "яшиной улица",
    #   "16"
    # ]
    #
    # И мы НЕ позволяем ЖК попасть в название улицы.
    # -------------------------------------------------

    parts = [
        part.strip()
        for part in address.split(",")
        if part.strip()
    ]

    street_name = ""
    house = None
    house_pattern = r"(\d+[а-я]?(?:/\d+[а-я]?)?)"

    # Нумерованный проезд может быть записан в двух порядках:
    # "3й проезд Можайского" и "1й Онежский проезд".
    # В первом случае сохраняем номер проезда отдельно от названия улицы,
    # чтобы ниже можно было проверить и точный адрес, и район исходной улицы.
    for part in reversed(parts):
        passage_match = re.fullmatch(
            rf"(\d+й)\s+проезд\s+(.+?)(?:\s+{house_pattern})?",
            part,
            flags=re.IGNORECASE,
        )
        if passage_match:
            passage_number = passage_match.group(1).lower()
            passage_street = normalize_street_name_local(
                passage_match.group(2)
            )
            street_name = f"{passage_number} проезд {passage_street}"
            house = passage_match.group(3)
            break

        passage_match = re.fullmatch(
            rf"(\d+й\s+.+?\s+проезд)(?:\s+{house_pattern})?",
            part,
            flags=re.IGNORECASE,
        )
        if passage_match:
            street_name = normalize_street_name(
                passage_match.group(1)
            ).lower().replace("ё", "е")
            house = passage_match.group(2)
            break

    # -------------------------------------------------
    # 5. ИЩЕМ УЛИЦУ С ЯВНЫМ МАРКЕРОМ
    # -------------------------------------------------
    #
    # Сначала проверяем части справа налево.
    #
    # Поддерживаем:
    #
    # улица Фонтанная 13
    # Фонтанная улица 13
    #
    # Причём номер дома должен быть ЦЕЛИКОМ.
    # -------------------------------------------------

    for part in (reversed(parts) if not street_name else []):

        # ---------------------------------------------
        # Вариант:
        #
        # улица Фонтанная
        # улица Генерала Глазунова
        # ---------------------------------------------

        match = re.fullmatch(
            rf"(?:{street_types})\s+(.+?)"
            rf"(?:\s+{house_pattern})?",
            part,
            flags=re.IGNORECASE,
        )

        if match:

            candidate = match.group(1).strip()
            candidate_house = match.group(2)

            # Не принимаем пустое название.
            if candidate:

                street_name = normalize_street_name_local(
                    candidate
                )

                if candidate_house:
                    house = candidate_house

                break

        # ---------------------------------------------
        # Вариант:
        #
        # Фонтанная улица
        # Яшиной улица
        # Генерала Глазунова улица
        # ---------------------------------------------

        match = re.fullmatch(
            rf"(.+?)\s+(?:{street_types})"
            rf"(?:\s+{house_pattern})?",
            part,
            flags=re.IGNORECASE,
        )

        if match:

            candidate = match.group(1).strip()
            candidate_house = match.group(2)

            if candidate:

                street_name = normalize_street_name_local(
                    candidate
                )

                if candidate_house:
                    house = candidate_house

                break

    # -------------------------------------------------
    # 6. ЕСЛИ УЛИЦА И ТИП УЛИЦЫ НАХОДЯТСЯ
    # В ОДНОЙ ЧАСТИ, А ДОМ — ОТДЕЛЬНО
    # -------------------------------------------------
    #
    # Например:
    #
    # Засечное, Фонтанная улица, 13
    #
    # parts:
    #
    # Засечное
    # Фонтанная улица
    # 13
    #
    # В предыдущем блоке найдена улица,
    # теперь отдельно достаём дом.
    # -------------------------------------------------

    if street_name and house is None:

        for part in reversed(parts):

            match = re.fullmatch(
                house_pattern,
                part,
                flags=re.IGNORECASE,
            )

            if match:
                house = match.group(1)
                break

    # -------------------------------------------------
    # 7. ЗАПАСНОЙ ВАРИАНТ:
    # УЛИЦА БЕЗ СЛОВА "УЛИЦА"
    # -------------------------------------------------
    #
    # Например:
    #
    # Генерала Глазунова, 19
    # 65-летия Победы, 31
    # Новосёлов, 108
    #
    # Берём именно часть перед номером дома,
    # а если есть запятые — последнюю подходящую часть.
    # -------------------------------------------------

    if not street_name:

        # Ищем дом ТОЛЬКО в последней части.
        house_match = None
        house_part_index = None

        for index in range(len(parts) - 1, -1, -1):

            match = re.fullmatch(
                house_pattern,
                parts[index],
                flags=re.IGNORECASE,
            )

            if match:

                house_match = match
                house_part_index = index
                house = match.group(1)

                break

        # ---------------------------------------------
        # Если последняя часть — номер дома,
        # берём предыдущую часть как улицу.
        # ---------------------------------------------

        if house_part_index is not None:

            if house_part_index > 0:

                candidate = parts[
                    house_part_index - 1
                ].strip()

                candidate = normalize_street_name_local(
                    candidate
                )

                # Если это явно не мусор вроде ЖК,
                # принимаем как улицу.
                if candidate:

                    street_name = candidate

    # -------------------------------------------------
    # 8. ЕСЛИ АДРЕС БЕЗ ЗАПЯТЫХ
    # -------------------------------------------------
    #
    # Например:
    #
    # Генерала Глазунова 19
    #
    # Фонтанная улица 13
    #
    # улица Фонтанная 13
    # -------------------------------------------------

    if not street_name:

        # Улица + дом в одной строке.
        match = re.fullmatch(
            rf"(.+?)\s+{house_pattern}",
            address,
            flags=re.IGNORECASE,
        )

        if match:

            candidate = match.group(1).strip()
            house = match.group(2)

            street_name = normalize_street_name_local(
                candidate
            )

    # -------------------------------------------------
    # 9. ФИНАЛЬНАЯ ОЧИСТКА
    # -------------------------------------------------

    street_name = normalize_street_name_local(
        street_name
    )
    street_name = normalize_street_name(street_name).lower().replace("ё", "е")

    # На всякий случай убираем город / населённый пункт
    # только если они оказались в начале или конце.
    street_name = re.sub(
        r"^(?:пенза|засечное)\s*,?\s+",
        "",
        street_name,
        flags=re.IGNORECASE,
    )

    street_name = re.sub(
        r"\s*,?\s+(?:пенза|засечное)$",
        "",
        street_name,
        flags=re.IGNORECASE,
    )

    street_name = street_name.strip(" ,.-")

    # -------------------------------------------------
    # 10. ЕСЛИ УЛИЦА НЕ НАЙДЕНА
    # -------------------------------------------------

    if not street_name:

        print(
            "⚠️ Район не определён:",
            original_address,
            "| улица не извлечена",
            "| дом:",
            house,
        )

        return ""

    # -------------------------------------------------
    # 11. НОРМАЛИЗАЦИЯ КЛЮЧА JSON
    # -------------------------------------------------

    def normalize_key(key: str) -> str:

        key = normalize_street_name(str(key).replace(",", " "))
        key = str(key).strip().lower()
        key = key.replace("ё", "е")

        key = re.sub(
            rf"^(?:{street_types})\s+",
            "",
            key,
            flags=re.IGNORECASE,
        )

        key = re.sub(
            rf"\s+(?:{street_types})$",
            "",
            key,
            flags=re.IGNORECASE,
        )

        # В справочнике номера проездов встречаются как с "й",
        # так и без него: "3й проезд ..." / "3 проезд ...".
        # Для поиска приводим обе формы к одному ключу.
        key = re.sub(
            r"(?<![а-яё\w])(\d+)й\b",
            r"\1",
            key,
            flags=re.IGNORECASE,
        )

        key = re.sub(
            r"\s+",
            " ",
            key,
        ).strip()

        return key

    # -------------------------------------------------
    # 12. СПЕЦИАЛЬНОЕ ПРАВИЛО: УЛИЦА + НОМЕР ДОМА
    # -------------------------------------------------

    if house:
        house_rule = get_street_house_rule(street_name, house)
        if house_rule:
            return house_rule

    # -------------------------------------------------
    # 13. ТОЧНЫЙ АДРЕС
    # -------------------------------------------------

    if house:

        exact_target = normalize_key(
            f"{street_name} {house}"
        )

        for key, value in ADDRESS_DISTRICTS.items():

            key_normalized = normalize_key(key)

            if key_normalized == exact_target:

                if isinstance(value, list):

                    return ", ".join(
                        str(item)
                        for item in value
                    )

                return str(value)

    # Learned exact-address corrections are more specific than street-level
    # defaults, but never override the special house rules or curated exact map.
    learned_type, learned_key, learned_street, learned_house = (
        normalize_district_rule_key(original_address)
    )
    if learned_type == "address":
        # Compound house numbers (for example "3 к2") may not be parsed by
        # the legacy street/house extractor above. Re-check the protected
        # special house rule using the canonical learning key before applying
        # any learned correction.
        base_house_match = re.match(r"\d+[а-я]?", learned_house, flags=re.IGNORECASE)
        base_house = base_house_match.group(0) if base_house_match else learned_house
        protected_house_district = get_street_house_rule(learned_street, base_house)
        if protected_house_district:
            return protected_house_district
        learned_district = _LEARNED_DISTRICT_RULES["address"].get(learned_key)
        if learned_district:
            return learned_district

    # 14. РАЙОН ПО УЛИЦЕ
    # -------------------------------------------------

    for key, value in STREET_DISTRICTS.items():

        key_normalized = normalize_key(key)

        if key_normalized == street_name:

            if isinstance(value, list):

                return ", ".join(
                    str(item)
                    for item in value
                )

            return str(value)

    # -------------------------------------------------
    # 14. FALLBACK: РАЙОН ПО УЛИЦЕ ИЗ ОСНОВНОЙ БАЗЫ
    # -------------------------------------------------

    normalized_street_name = normalize_key(street_name)

    # Сначала ищем полное название улицы / проезда.
    for key, value in ADDRESS_DISTRICTS.items():
        if normalize_key(key) == normalized_street_name:
            if isinstance(value, list):
                return ", ".join(str(item) for item in value)
            return str(value)

    # Если это нумерованный проезд вида "3й проезд Можайского",
    # а отдельной записи для его номера и дома нет, используем район
    # базовой улицы ("Можайского"). Это общее правило для любых
    # нумерованных проездов, а не отдельный адресный хардкод.
    passage_base_match = re.fullmatch(
        r"\d+\s+проезд\s+(.+)",
        normalized_street_name,
        flags=re.IGNORECASE,
    )
    if passage_base_match:
        passage_base_street = normalize_key(
            passage_base_match.group(1)
        )

        for key, value in STREET_DISTRICTS.items():
            if normalize_key(key) == passage_base_street:
                if isinstance(value, list):
                    return ", ".join(str(item) for item in value)
                return str(value)

        for key, value in ADDRESS_DISTRICTS.items():
            if normalize_key(key) == passage_base_street:
                if isinstance(value, list):
                    return ", ".join(str(item) for item in value)
                return str(value)

    # Learned street rules are the final fallback and cannot replace any
    # curated street or address mapping above.
    if learned_type == "street":
        learned_district = _LEARNED_DISTRICT_RULES["street"].get(learned_key)
        if learned_district:
            return learned_district

    print(
        "⚠️ Район не определён:",
        original_address,
        "| улица:",
        street_name,
        "| дом:",
        house,
    )

    return ""

def extract_youla_state(soup: BeautifulSoup) -> dict[str, Any]:
    """
    Извлекает JSON из window.__YOULA_STATE__.
    """
    for script in soup.find_all("script"):
        script_text = script.string or script.get_text()

        if YOULA_MARKER not in script_text:
            continue

        start = script_text.find(YOULA_MARKER)

        if start == -1:
            continue

        start += len(YOULA_MARKER)
        json_text = script_text[start:].lstrip()

        decoder = json.JSONDecoder()

        try:
            state, end = decoder.raw_decode(json_text)

            if not isinstance(state, dict):
                raise ValueError("YOULA STATE не является объектом")

            print("YOULA STATE BLOCK FOUND")
            print("STATE LOADED:", True)
            print("STATE JSON LENGTH:", end)
            print("STATE KEYS:", list(state.keys()))

            return state

        except json.JSONDecodeError as e:
            print("YOULA STATE JSON ERROR:", e)

            last_brace = json_text.rfind("}")

            if last_brace != -1:
                clean_json = json_text[:last_brace + 1]

                try:
                    state = json.loads(clean_json)

                    if isinstance(state, dict):
                        print("STATE LOADED WITH FALLBACK:", True)
                        print("STATE KEYS:", list(state.keys()))

                        return state

                except json.JSONDecodeError:
                    pass

            raise

    raise ValueError("YOULA STATE BLOCK NOT FOUND")


def find_all_strings(obj: Any) -> list[str]:
    """
    Рекурсивно собирает все строки из JSON.
    """
    result: list[str] = []

    if isinstance(obj, dict):
        for value in obj.values():
            result.extend(find_all_strings(value))

    elif isinstance(obj, list):
        for value in obj:
            result.extend(find_all_strings(value))

    elif isinstance(obj, str):
        result.append(obj)

    return result


def is_youla_photo(url: str) -> bool:
    """
    Проверяет, является ли URL оригинальной фотографией Youla.
    """
    return bool(
        re.search(
            r"https?://cdn\d+\.youla\.io/files/images/orig/[^\"'\s]+\.jpg",
            url,
            re.IGNORECASE,
        )
    )


def extract_photos_from_state(state: dict[str, Any]) -> list[str]:
    """
    Достаёт оригинальные JPG из YOULA_STATE.

    Важно:
    YOULA_STATE содержит не только фотографии объявления,
    но и фотографии профиля автора.

    Поэтому здесь:
    1. собираем только оригинальные JPG;
    2. удаляем дубли;
    3. отбрасываем очевидные изображения интерфейса;
    4. стараемся определить фотографии, которые находятся
       рядом с сущностями объявления.
    """

    all_strings = find_all_strings(state)

    photo_pattern = re.compile(
        r"https?://cdn\d+\.youla\.io/"
        r"files/images/orig/"
        r"[^\"'\s]+?\.jpg",
        re.IGNORECASE,
    )

    photos: list[str] = []

    for value in all_strings:
        value = value.replace("\\/", "/")

        matches = photo_pattern.findall(value)

        for photo in matches:
            photo = photo.strip()

            lower_photo = photo.lower()

            # Явно отбрасываем интерфейсные изображения.
            if "icon-" in lower_photo:
                continue

            if "avatar" in lower_photo:
                continue

            if "default" in lower_photo:
                continue

            if photo not in photos:
                photos.append(photo)

    return photos


def find_advertisement_photo_urls(
    state: dict[str, Any],
) -> list[str]:
    """
    Ищет фотографии объявления внутри YOULA_STATE.

    Берём только оригинальные JPG из CDN Youla.
    Дополнительно отбрасываем изображения, которые явно
    похожи на аватарки или интерфейсные изображения.
    """

    result: list[str] = []

    photo_pattern = re.compile(
        r"https?://cdn\d+\.youla\.io/"
        r"files/images/orig/"
        r"[^\"'\s]+?\.jpg",
        re.IGNORECASE,
    )

    def walk(obj: Any) -> None:

        if isinstance(obj, dict):

            for key, value in obj.items():

                key_lower = str(key).lower()

                photo_context = any(
                    word in key_lower
                    for word in (
                        "photo",
                        "photos",
                        "images",
                        "image",
                        "gallery",
                        "media",
                    )
                )

                if photo_context:

                    strings = find_all_strings(value)

                    for string in strings:

                        string = string.replace("\\/", "/")

                        matches = photo_pattern.findall(string)

                        for photo in matches:

                            photo = photo.strip()
                            lower_photo = photo.lower()

                            if "icon-" in lower_photo:
                                continue

                            if "avatar" in lower_photo:
                                continue

                            if "default" in lower_photo:
                                continue

                            if photo not in result:
                                result.append(photo)

                walk(value)

        elif isinstance(obj, list):

            for value in obj:
                walk(value)

    walk(state)

    return result


def extract_meta(soup: BeautifulSoup):
    """
    Извлекает OG meta-информацию.
    """

    title = None
    description = None
    image = None

    meta = soup.find(
        "meta",
        attrs={"property": "og:title"},
    )

    if meta:
        title = meta.get("content")

    meta = soup.find(
        "meta",
        attrs={"property": "og:description"},
    )

    if meta:
        description = meta.get("content")

    meta = soup.find(
        "meta",
        attrs={"property": "og:image"},
    )

    if meta:
        image = meta.get("content")

    return (
        title.strip() if title else None,
        description.strip() if description else None,
        image.strip() if image else None,
    )


def extract_price(
    title: str = "",
    description: str = "",
    text: str = "",
) -> str:
    """
    Ищет цену:
    20 000 руб.
    20000 руб.
    20 000 ₽
    """

    source = " ".join(
        [
            title,
            description,
            text,
        ]
    )

    patterns = [
        r"\b\d{1,3}(?:[\s\u00a0]\d{3})+\s*(?:руб\.?|₽)",
        r"\b\d{4,}\s*(?:руб\.?|₽)",
    ]

    for pattern in patterns:

        match = re.search(
            pattern,
            source,
            re.IGNORECASE,
        )

        if match:
            return match.group(0).strip()

    return "Цена не найдена"


def clean_text(text: str) -> str:
    """
    Убирает лишние пробелы.
    """

    text = re.sub(
        r"\s+",
        " ",
        text,
    )

    return text.strip()


def parse_Youla_photos(
    state: dict[str, Any],
) -> list[str]:
    """
    Определяет фотографии объявления.
    """

    photos = extract_photos_from_state(state)

    if not photos:
        return []

    groups: dict[str, list[str]] = {}

    for photo in photos:
        match = re.search(
            r"/files/images/orig/([^/]+/[^/]+)/",
            photo,
            re.IGNORECASE,
        )

        if match:
            group = match.group(1)
            groups.setdefault(group, []).append(photo)

    if groups:
        best_group = max(
            groups,
            key=lambda group: len(groups[group]),
        )
        photos = groups[best_group]

    return photos

def parse_youla(url: str) -> dict[str, Any]:
    """
    Основной Youla parser.

    Возвращает:

    {
        "title": "...",
        "price": "...",
        "description": "...",
        "photos": [...],
        "url": "...",
        "address": "...",
        "district": "...",
        "state": {...}
    }
    """

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 "
            "(KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": (
            "text/html,application/xhtml+xml,"
            "application/xml;q=0.9,"
            "image/avif,image/webp,"
            "image/apng,*/*;q=0.8"
        ),
        "Accept-Language": (
            "ru-RU,ru;q=0.9,en;q=0.8"
        ),
        "Referer": "https://youla.ru/",
    }

    response = requests.get(
        url,
        headers=headers,
        timeout=20,
    )

    print(
        "YOULA STATUS:",
        response.status_code,
    )

    if response.status_code != 200:
        raise RuntimeError(
            f"Youla вернула HTTP {response.status_code}"
        )

    soup = BeautifulSoup(
        response.text,
        "html.parser",
    )

    scripts = soup.find_all("script")

    print(
        "SCRIPTS:",
        len(scripts),
    )

    print(
        "HTML LENGTH:",
        len(response.text),
    )

    # -------------------------------------------------
    # YOULA STATE
    # -------------------------------------------------

    state = extract_youla_state(soup)

    if not isinstance(state, dict):
        raise ValueError("Youla не вернула данные объявления.")

    entities = state.get("entities") or {}
    products = entities.get("products") or []

    if not products or not isinstance(products[0], dict):
        raise ValueError(
            "Объявление Youla недоступно или удалено: карточка товара не найдена."
        )

    product = products[0]
    characteristics = _extract_youla_characteristics(product, state)
    characteristic_values = {
        item["slug"]: item["value"] for item in characteristics
    }

    # -------------------------------------------------
    # META
    # -------------------------------------------------

    (
        meta_title,
        meta_description,
        meta_image,
    ) = extract_meta(soup)

    # -------------------------------------------------
    # TITLE
    # -------------------------------------------------

    title = meta_title

    if not title and soup.title:
        title = soup.title.get_text(
            strip=True
        )

    if not title:
        title = "Название не найдено"

    # -------------------------------------------------
    # DESCRIPTION
    # -------------------------------------------------

    # Полное авторское описание для базы VK.
    description = clean_text(product.get("description") or "")

    # Старое описание из метатега оставляем для прежнего формата Telegram.
    telegram_description = clean_text(meta_description or "")

    # -------------------------------------------------
    # PRICE
    # -------------------------------------------------

    page_text = soup.get_text(
        " ",
        strip=True,
    )

    price = extract_price(
        title=title,
        description=meta_description or "",
        text=page_text,
    )

    # -------------------------------------------------
    # PHOTOS
    # -------------------------------------------------

    photos = parse_Youla_photos(
        state
    )

    # -------------------------------------------------
    # FINAL UNIQUE
    # -------------------------------------------------

    unique_photos: list[str] = []

    for photo in photos:

        if not is_youla_photo(photo):
            continue

        if photo not in unique_photos:
            unique_photos.append(photo)

    photos = unique_photos

    print(
        "YOULA PHOTOS:",
        len(photos),
    )

    for photo in photos:
        print(
            "YOULA PHOTO:",
            photo,
        )

    # -------------------------------------------------
    # ADDRESS
    # -------------------------------------------------

    location = product.get("location") or {}

    address = location.get(
        "description",
        "",
    )

    address = address.strip()

    print(
        "YOULA ADDRESS RAW:",
        address,
    )

    # -------------------------------------------------
    # ОЧИЩАЕМ АДРЕС
    # -------------------------------------------------

    street = re.sub(
        r"^Пензенская область\s*,\s*",
        "",
        address,
        flags=re.IGNORECASE,
    )

    street = re.sub(
        r"^Пензенский район\s*,\s*",
        "",
        street,
        flags=re.IGNORECASE,
    )

    street = re.sub(
        r"^городской округ Пенза\s*,\s*",
        "",
        street,
        flags=re.IGNORECASE,
    )

    street = re.sub(
        r"^Пенза\s*,\s*",
        "",
        street,
        flags=re.IGNORECASE,
    )

    street = re.sub(
        r"^(?:Октябрьский|Железнодорожный|Ленинский|Первомайский)\s+район\s*,\s*",
        "",
        street,
        flags=re.IGNORECASE,
    )

    street = street.strip(
        " ,"
    )

    print(
        "YOULA STREET:",
        street,
    )

    # -------------------------------------------------

    # Убираем населённый пункт "Засечное" из отображаемого адреса.
    # Youla может отдавать его как первым, так и последним элементом.
    street = re.sub(
        r"^\s*Засечное\s*,\s*",
        "",
        street,
        flags=re.IGNORECASE,
    )

    street = re.sub(
        r"\s*,\s*Засечное\s*$",
        "",
        street,
        flags=re.IGNORECASE,
    )

    street = street.strip(" ,")
    # DISTRICT
    # -------------------------------------------------

    district = get_district_by_address(
        street
    )

    print(
        "YOULA DISTRICT:",
        district,
    )

    # -------------------------------------------------
    # RESULT
    # -------------------------------------------------

    result = {
        "title": title,
        "price": price,
        "description": description,
        "telegram_description": telegram_description,
        "photos": photos,
        "url": url,
        "address": re.sub(
            r"\s{2,}",
            " ",
            re.sub(
                r"(?i)(?<!\w)(\u0443\u043b\u0438\u0446\u0430|\u0443\u043b\.)(?=\s+)",
                "",
                street,
            ),
        ).strip(" ,"),
        "district": district,
        "rooms": characteristic_values.get("komnat_v_kvartire", ""),
        "area": characteristic_values.get("realty_obshaya_ploshad", ""),
        "floor": characteristic_values.get("realty_etaj", ""),
        "total_floors": characteristic_values.get("realty_etajnost_doma", ""),
        "deposit": characteristic_values.get("realty_rent_deposit", ""),
        "characteristics": filter_characteristics(characteristics),
        "state": state,
    }

    return result


def format_youla_text(data: dict[str, Any]) -> str:
    """Формирует компактный текст объявления для Telegram."""
    from html import escape

    title = data.get("title") or "Название не найдено"
    price = data.get("price") or "Цена не найдена"
    # Сначала используем авторское описание из данных карточки Youla.
    # SEO-текст из og:description — только запасной вариант.
    description = (
        data.get("description")
        or data.get("telegram_description")
        or ""
    )
    url = data.get("url", "")
    street = data.get("address", "")
    district = data.get("district", "")

    lines = [
        "🏠 <b>Youla объявление</b>",
        "",
        f"📌 <b>{title}</b>",
        "",
        f"💰 {price}",
    ]

    room_label = format_rooms(data.get("rooms") or title)
    if room_label:
        lines.append(f"🏠 {escape(room_label)}")

    for key, label in (
        ("area", "Общая площадь"),
        ("floor", "Этаж"),
        ("total_floors", "Этажность дома"),
        ("deposit", "Предоплата"),
    ):
        value = str(data.get(key) or "").strip()
        if value:
            lines.append(f"{label}: {escape(value)}")

    if street:
        lines.append(f"📍 <b>Адрес:</b> {escape(str(street))}")
    if district:
        lines.append(f"🏙 <b>Район:</b> {escape(str(district))}")

    characteristics = filter_characteristics(data.get("characteristics"))
    if characteristics:
        lines.extend(["", "<b>Характеристики:</b>"])
        for item in characteristics:
            value = item.get("display_value")
            if value in (None, ""):
                value = item.get("value")
            if value not in (None, ""):
                label = escape(str(item.get("title") or ""))
                lines.append(f"• {label}: {escape(str(value))}")

    if description:
        lines.extend(["", f"📝 {description}"])

    if url:
        lines.extend(["", "🔗 <b>Ссылка:</b>", str(url)])

    return "\n".join(lines)

if __name__ == "__main__":

    url = (
        "https://youla.ru/penza/"
        "nedvijimost/arenda-kvartiri/"
        "kvartira-2-komnaty-28-m2-"
        "6894fd88a7d638eb2d053e04"
    )

    try:

        data = parse_youla(url)

        print()
        print("=" * 60)
        print("RESULT")
        print("=" * 60)
        print()

        print(
            format_youla_text(data)
        )

        print()
        print("PHOTOS:")
        print()

        for i, photo in enumerate(
            data["photos"],
            start=1,
        ):
            print(
                f"{i}. {photo}"
            )

    except Exception as e:

        print(
            "Ошибка парсера Youla:",
            e,
        )






