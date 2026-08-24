import json
import re
from typing import Any

import requests
from bs4 import BeautifulSoup


YOULA_MARKER = "window.__YOULA_STATE__ = "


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

            # Запасной вариант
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

    result = []

    if isinstance(obj, dict):
        for value in obj.values():
            result.extend(find_all_strings(value))

    elif isinstance(obj, list):
        for value in obj:
            result.extend(find_all_strings(value))

    elif isinstance(obj, str):
        result.append(obj)

    return result


def extract_photos_from_state(state: dict[str, Any]) -> list[str]:
    """
    Достаёт фотографии из YOULA_STATE.

    Берём только оригинальные JPG:
    /files/images/orig/...

    Не берём:
    - 160_160
    - 780_780
    - png
    - gif
    - иконки
    """

    all_strings = find_all_strings(state)

    photo_pattern = re.compile(
        r"https?://cdn\d+\.youla\.io/"
        r"files/images/orig/"
        r"[^\"'\s]+?\.jpg",
        re.IGNORECASE,
    )

    photos = []

    for value in all_strings:

        value = value.replace("\\/", "/")

        matches = photo_pattern.findall(value)

        for photo in matches:

            photo = photo.strip()

            if "icon-" in photo.lower():
                continue

            if photo not in photos:
                photos.append(photo)

    return photos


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


def parse_youla(url: str) -> dict[str, Any]:
    """
    Основной Youla parser.

    Возвращает:

    {
        "title": "...",
        "price": "...",
        "description": "...",
        "photos": [...],
        "url": "..."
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
        "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
        "Referer": "https://youla.ru/",
    }

    response = requests.get(
        url,
        headers=headers,
        timeout=20,
    )

    print("YOULA STATUS:", response.status_code)

    if response.status_code != 200:
        raise RuntimeError(
            f"Youla вернула HTTP {response.status_code}"
        )

    soup = BeautifulSoup(
        response.text,
        "html.parser",
    )

    scripts = soup.find_all("script")

    print("SCRIPTS:", len(scripts))
    print("HTML LENGTH:", len(response.text))

    # -------------------------------------------------
    # YOULA STATE
    # -------------------------------------------------

    state = extract_youla_state(soup)

    # -------------------------------------------------
    # META
    # -------------------------------------------------

    meta_title, meta_description, meta_image = extract_meta(
        soup
    )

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

    description = meta_description

    if not description:
        description = "Описание не найдено"

    description = clean_text(
        description
    )

    # -------------------------------------------------
    # PRICE
    # -------------------------------------------------

    page_text = soup.get_text(
        " ",
        strip=True,
    )

    price = extract_price(
        title=title,
        description=description,
        text=page_text,
    )

    # -------------------------------------------------
    # PHOTOS
    # -------------------------------------------------

    photos = extract_photos_from_state(
        state
    )

    # ВАЖНО:
    # og:image здесь НЕ добавляем автоматически.
    #
    # Потому что она уже есть в YOULA_STATE.
    #
    # Иначе получалась лишняя 780_780 фотография.

    # -------------------------------------------------
    # FINAL UNIQUE
    # -------------------------------------------------

    unique_photos = []

    for photo in photos:

        if photo not in unique_photos:
            unique_photos.append(photo)

    photos = unique_photos

    print("YOULA PHOTOS:", len(photos))

    for photo in photos:
        print("YOULA PHOTO:", photo)

    # -------------------------------------------------
    # RESULT
    # -------------------------------------------------

    result = {
        "title": title,
        "price": price,
        "description": description,
        "photos": photos,
        "url": url,
    }

    return result


def format_youla_text(data: dict[str, Any]) -> str:
    """
    Формирует текст объявления для Telegram.
    """

    title = data.get(
        "title",
        "Название не найдено",
    )

    price = data.get(
        "price",
        "Цена не найдена",
    )

    description = data.get(
        "description",
        "",
    )

    url = data.get(
        "url",
        "",
    )

    return (
        "🏠 <b>Youla объявление</b>\n\n"
        f"📌 <b>{title}</b>\n\n"
        f"💰 {price}\n\n"
        f"📝 {description}\n\n"
        f"🔗 <b>Ссылка:</b>\n"
        f"{url}"
    )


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