"""Address-to-district resolution, isolated from marketplace parsers.

The working address datasets are loaded lazily on the first real lookup.
Tests and standalone consumers may inject dictionaries explicitly.
"""
from functools import lru_cache
import json
import re
from pathlib import Path

from address_utils import normalize_street_name
from district_house_rules import get_street_house_rule


@lru_cache(maxsize=1)
def _load_district_data():
    base_dir = Path(__file__).resolve().parent
    street_path = base_dir / "address_districts_streets.json"
    address_path = base_dir / "address_districts_final.json"

    with street_path.open("r", encoding="utf-8") as file:
        street_districts = json.load(file)

    with address_path.open("r", encoding="utf-8") as file:
        address_districts = json.load(file)

    return address_districts, street_districts


def get_district_by_address(address: str, address_districts=None, street_districts=None) -> str:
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

    if address_districts is None or street_districts is None:
        loaded_address_districts, loaded_street_districts = _load_district_data()
        if address_districts is None:
            address_districts = loaded_address_districts
        if street_districts is None:
            street_districts = loaded_street_districts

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

        for key, value in address_districts.items():

            key_normalized = normalize_key(key)

            if key_normalized == exact_target:

                if isinstance(value, list):

                    return ", ".join(
                        str(item)
                        for item in value
                    )

                return str(value)

    # 14. РАЙОН ПО УЛИЦЕ
    # -------------------------------------------------

    for key, value in street_districts.items():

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
    for key, value in address_districts.items():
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

        for key, value in street_districts.items():
            if normalize_key(key) == passage_base_street:
                if isinstance(value, list):
                    return ", ".join(str(item) for item in value)
                return str(value)

        for key, value in address_districts.items():
            if normalize_key(key) == passage_base_street:
                if isinstance(value, list):
                    return ", ".join(str(item) for item in value)
                return str(value)

    print(
        "⚠️ Район не определён:",
        original_address,
        "| улица:",
        street_name,
        "| дом:",
        house,
    )

    return ""
