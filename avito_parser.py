import json
import re
import requests
from PIL import Image
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
from html import unescape

from bs4 import BeautifulSoup

from avito_parser_playwright import fetch_avito_page
from district_resolver import get_district_by_address
from address_utils import normalize_street_name
from listing_format import filter_characteristics

# ============================================================
# НАСТРОЙКИ
# ============================================================

AVITO_CROP_PERCENT = 10


# ============================================================
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# ============================================================

def clean_text(text):
    if not text:
        return ""

    text = unescape(text)
    text = text.replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)

    return text.strip()


def decode_avito_string(text):
    """
    Декодируем строки, которые могли прийти
    в JSON-формате с экранированием.
    """

    if not text:
        return ""

    try:
        # JSON strings may contain either literal Unicode characters or
        # escaped sequences (for example, Cyrillic as \\u0422...). json.loads
        # handles both without corrupting already-decoded UTF-8 text.
        text = json.loads(f'"{text}"')
    except (json.JSONDecodeError, TypeError):
        # Keep the original value if the captured text is not valid JSON.
        pass

    return clean_text(text)


def extract_first(pattern, text, flags=0):
    match = re.search(pattern, text, flags)

    if match:
        return match.group(1)

    return ""


# ============================================================
# ФОТО
# ============================================================

def extract_avito_photos(html):
    """
    Ищем оригинальные фотографии Avito.
    """

    urls = re.findall(
        r'1280x960\\":\\"(https://[^\\"]+)',
        html
    )

    urls = list(dict.fromkeys(urls))

    return urls


# ============================================================
# ЦЕНА
# ============================================================

def extract_price(html):
    """
    Цена из meta product:price:amount.
    """

    meta = BeautifulSoup(html, "html.parser").find(
        "meta",
        attrs={"property": "product:price:amount"},
    )
    price = meta.get("content", "") if meta else ""

    if not price:
        price = extract_first(
            r'"price"\s*:\s*\{.*?"value"\s*:\s*(\d+)',
            html,
            re.DOTALL
        )

    if not price:
        price = extract_first(
            r'"price"\s*:\s*"?(\\?\d+)',
            html
        )

    return clean_text(price)


# ============================================================
# ОПИСАНИЕ
# ============================================================

def extract_description(html):
    """
    Основной способ:
    HTML-блок Avito с id="bx_item-description".

    Запасной способ:
    meta description.
    """

    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    # --------------------------------------------------------
    # Основной вариант
    # --------------------------------------------------------

    description_block = soup.select_one(
        '[data-marker="item-view/item-description"]'
    )

    if description_block:

        description = description_block.get_text(
            " ",
            strip=True
        )

        if description:
            return clean_text(description)

    # --------------------------------------------------------
    # Запасной вариант: meta description
    # --------------------------------------------------------

    meta = soup.find(
        "meta",
        attrs={
            "name": "description"
        }
    )

    if meta:

        description = meta.get(
            "content",
            ""
        )

        if description:

            # Убираем служебную первую часть:
            # "1-к. квартира... сдаётся..."
            # Но если не получится — оставляем всё.
            return clean_text(description)

    # --------------------------------------------------------
    # Ещё один запасной вариант
    # --------------------------------------------------------

    description = extract_first(
        r'"description"\s*:\s*"((?:\\.|[^"\\])*)"',
        html
    )

    if description:
        return decode_avito_string(
            description
        )

    return ""


# ============================================================
# АДРЕС
# ============================================================

def extract_avito_characteristics(html):
    """Извлекает нужные характеристики квартиры и дома из HTML Avito."""
    soup = BeautifulSoup(html, "html.parser")
    all_characteristics = []

    allowed_sections = {
        "О квартире",
        "О доме",
        "Условия аренды",
        "Условия сделки",
        "Об условиях",
    }

    for heading in soup.find_all(["h2", "h3", "h4"]):
        section = heading.get_text(" ", strip=True)
        if section not in allowed_sections:
            continue

        # Do not let a section consume the first list belonging to a
        # later section when its own markup has no list.
        next_block = heading.find_next(["ul", "h2", "h3", "h4"])
        if not next_block or next_block.name != "ul":
            continue
        ul = next_block

        for li in ul.find_all("li", recursive=False):
            parts = li.get_text(" ", strip=True).split(":", 1)
            if len(parts) != 2:
                continue

            title = clean_text(parts[0]).strip()
            value = clean_text(parts[1]).strip()

            if title and value:
                all_characteristics.append({
                    "section": section,
                    "title": title,
                    "value": value,
                })

    values = {
        item["title"]: item["value"]
        for item in all_characteristics
    }

    floor = values.get("Этаж", "")
    floor_match = re.search(r"(\d+)\s+из\s+(\d+)", floor, re.IGNORECASE)

    return {
        "characteristics": filter_characteristics(all_characteristics),
        "rooms": values.get("Количество комнат", ""),
        "area": values.get("Общая площадь", ""),
        "floor": floor_match.group(1) if floor_match else floor,
        "total_floors": (
            floor_match.group(2)
            if floor_match
            else values.get("Этажность дома") or values.get("Этажей в доме", "")
        ),
        "deposit": values.get("Залог", ""),
        "prepayment": values.get("Предоплата", ""),
    }

def extract_address(html):
    """
    Адрес берём из блока Расположение.
    Запасной вариант — JSON item.address / geo.address.
    """

    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    # --------------------------------------------------------
    # Основной вариант: блок Расположение
    # --------------------------------------------------------

    address_block = soup.select_one(
        "#item-view-address"
    )

    if address_block:

        # Берём span с адресом.
        span = address_block.find(
            "span"
        )

        if span:

            address = span.get_text(
                " ",
                strip=True
            )

            if address:
                return clean_text(address)

        # Если структура немного изменилась
        address = address_block.get_text(
            " ",
            strip=True
        )

        if address:

            address = re.sub(
                r"^Расположение\s*",
                "",
                address
            )

            return clean_text(address)

    # --------------------------------------------------------
    # JSON item.address
    # --------------------------------------------------------

    address = extract_first(
        r'"item"\s*:\s*\{.*?"address"\s*:\s*"((?:\\.|[^"\\])*)"',
        html,
        re.DOTALL
    )

    if address:
        return decode_avito_string(
            address
        )

    # --------------------------------------------------------
    # JSON geo.address
    # --------------------------------------------------------

    address = extract_first(
        r'"geo"\s*:\s*\{.*?"address"\s*:\s*"((?:\\.|[^"\\])*)"',
        html,
        re.DOTALL
    )

    if address:
        return decode_avito_string(
            address
        )

    return ""


# ============================================================
# КООРДИНАТЫ
# ============================================================

def extract_coordinates(html):
    """
    Координаты объявления из data-атрибутов карты Avito.
    """

    lat = extract_first(
        r'data-map-lat="(-?\d+(?:\.\d+)?)"',
        html
    )

    lng = extract_first(
        r'data-map-lon="(-?\d+(?:\.\d+)?)"',
        html
    )

    return lat, lng


# ============================================================
# ОБРЕЗКА ФОТО
# ============================================================

def crop_avito_photo(image_bytes):
    """
    Отрезаем нижние 10% фотографии.
    """

    image = Image.open(
        BytesIO(image_bytes)
    )

    crop_pixels = int(
        image.height * AVITO_CROP_PERCENT / 100
    )

    cropped = image.crop(
        (
            0,
            0,
            image.width,
            image.height - crop_pixels
        )
    )

    output = BytesIO()

    # На случай PNG/WebP переводим в RGB
    if cropped.mode != "RGB":
        cropped = cropped.convert("RGB")

    cropped.save(
        output,
        format="JPEG",
        quality=95
    )

    output.seek(0)

    return output


def _download_and_crop_avito_photo(index, photo_url, total):
    """Download and crop one image; safe to run in a bounded thread pool."""
    try:
        response = requests.get(
            photo_url,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=30,
        )
        if response.status_code != 200:
            print(
                f"Фото {index + 1}/{total}: STATUS {response.status_code}",
                flush=True,
            )
            return None
        cropped = crop_avito_photo(response.content)
        print(
            f"[Avito Parser] Фото {index + 1}/{total}: OK "
            f"({len(response.content)} байт исходного файла)",
            flush=True,
        )
        return cropped
    except Exception as exc:
        # Do not log request URLs: they may contain private listing data.
        print(
            f"[Avito Parser] Фото {index + 1}/{total}: ОШИБКА {type(exc).__name__}",
            flush=True,
        )
        return None


# ============================================================
# ОСНОВНОЙ ПАРСЕР
# ============================================================

def parse_avito(url):
    """
    Парсит объявление Avito.

    Возвращает:

        title
        price
        description
        address
        latitude
        longitude
        photos
        url
    """

    print()
    print("=" * 60)
    print("AVITO PARSER")
    print("=" * 60)

    print("URL:", url)

    # --------------------------------------------------------
    # Получаем страницу через Playwright
    # --------------------------------------------------------

    html, title, final_url = fetch_avito_page(
        url
    )

    characteristics_data = extract_avito_characteristics(html)

    print()
    print("TITLE:", title)
    print("HTML:", len(html))

    # --------------------------------------------------------
    # Фотографии
    # --------------------------------------------------------

    photo_urls = extract_avito_photos(
        html
    )

    print(
        "ФОТО:",
        len(photo_urls)
    )

    # --------------------------------------------------------
    # Данные
    # --------------------------------------------------------

    print("[Avito Parser] Извлечение цены, описания, адреса и координат...", flush=True)
    price = extract_price(
        html
    )

    description = extract_description(
        html
    )

    address = normalize_street_name(extract_address(html))
    district = get_district_by_address(address) if address else ""
    latitude, longitude = extract_coordinates(
        html
    )
    print(
        f"[Avito Parser] ДАННЫЕ ИЗВЛЕЧЕНЫ: price={bool(price)} address={address!r} "
        f"district={district!r} coordinates={latitude},{longitude}",
        flush=True,
    )

    # --------------------------------------------------------
    # Скачиваем фотографии
    # и обрезаем нижние 10%
    # --------------------------------------------------------

    photos = []
    print(
        f"[Avito Parser] НАЧАЛО ПАРАЛЛЕЛЬНОЙ ЗАГРУЗКИ ФОТО: {len(photo_urls)} шт.",
        flush=True,
    )
    if photo_urls:
        # Keep concurrency bounded to avoid overwhelming Avito or local bandwidth.
        worker_count = min(6, len(photo_urls))
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            downloaded = list(executor.map(
                lambda item: _download_and_crop_avito_photo(item[0], item[1], len(photo_urls)),
                enumerate(photo_urls),
            ))
        # executor.map preserves input order even when downloads finish out of order.
        photos = [photo for photo in downloaded if photo is not None]

    # --------------------------------------------------------
    # Результат
    # --------------------------------------------------------

    print(
        f"[Avito Parser] ПАРСИНГ ЗАВЕРШЁН: скачано фото {len(photos)}/{len(photo_urls)}",
        flush=True,
    )

    return {
        "title": clean_text(title),
        "price": price,
        "description": description,
        "address": address,
        "district": district,
        "latitude": latitude,
        "longitude": longitude,
        "photos": photos,
        "url": final_url,
        "characteristics": characteristics_data["characteristics"],
        "rooms": characteristics_data["rooms"],
        "area": characteristics_data["area"],
        "deposit": characteristics_data["deposit"],
        "prepayment": characteristics_data["prepayment"],
        "floor": characteristics_data["floor"],
        "total_floors": characteristics_data["total_floors"],
    }