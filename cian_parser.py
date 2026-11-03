"""Минимальная диагностика доступности публичной страницы объявления Циан.

Этот модуль делает один обычный HTTP GET без cookies, прокси, браузерной
эмуляции и обхода CAPTCHA. Он нужен только для теста доступности из Render.
"""
from __future__ import annotations

import json
from io import BytesIO

from PIL import Image
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup


CIAN_HOSTS = {"cian.ru", "www.cian.ru"}


CIAN_CROP_PERCENT = 15


def crop_cian_photo(image_bytes, crop_percent=CIAN_CROP_PERCENT):
    """Crop a fixed percentage from the bottom and return JPEG bytes."""
    if not 0 <= crop_percent < 100:
        raise ValueError("crop_percent must be between 0 and 99.99")

    image = Image.open(BytesIO(image_bytes))
    image.load()

    crop_pixels = int(image.height * crop_percent / 100)

    cropped = image.crop(
        (0, 0, image.width, image.height - crop_pixels)
    )

    output = BytesIO()

    if cropped.mode != "RGB":
        cropped = cropped.convert("RGB")

    cropped.save(output, format="JPEG", quality=95)
    output.seek(0)

    return output.getvalue()


def _is_cian_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme == "https"
        and (host in CIAN_HOSTS or host.endswith(".cian.ru"))
    )


def _first_meta(soup: BeautifulSoup, *selectors: tuple[str, str]) -> str:
    for attr, value in selectors:
        tag = soup.find("meta", attrs={attr: value})
        if tag and tag.get("content"):
            return str(tag["content"]).strip()
    return ""


def _walk_jsonld(value: Any, found: dict[str, str]) -> None:
    if isinstance(value, list):
        for item in value:
            _walk_jsonld(item, found)
        return

    if not isinstance(value, dict):
        return

    for key, target in (
        ("name", "title"),
        ("description", "description"),
        ("price", "price"),
    ):
        item = value.get(key)
        if item not in (None, "") and not found.get(target):
            if isinstance(item, (str, int, float)):
                found[target] = str(item).strip()

    address = value.get("address")
    if isinstance(address, str) and address and not found.get("address"):
        found["address"] = address.strip()
    elif isinstance(address, dict) and not found.get("address"):
        address_parts = [
            str(address.get(key, "")).strip()
            for key in (
                "addressLocality",
                "streetAddress",
                "addressRegion",
            )
            if address.get(key)
        ]
        if address_parts:
            found["address"] = ", ".join(address_parts)

    image = value.get("image")
    if image and not found.get("image_count"):
        if isinstance(image, list):
            found["image_count"] = str(len(image))
        else:
            found["image_count"] = "1"

    _walk_jsonld(value.get("offers"), found)
    _walk_jsonld(value.get("@graph"), found)
    _walk_jsonld(value.get("item"), found)


def _address_from_text(text: str) -> str:
    """Extract a street address from listing description."""
    import re

    text = " ".join(str(text or "").split())

    street_words = [
        "\u0443\u043b\u0438\u0446\u0430",
        "\u043f\u0440\u043e\u0441\u043f\u0435\u043a\u0442",
        "\u043f\u0435\u0440\u0435\u0443\u043b\u043e\u043a",
        "\u043d\u0430\u0431\u0435\u0440\u0435\u0436\u043d\u0430\u044f",
        "\u0431\u0443\u043b\u044c\u0432\u0430\u0440",
        "\u043f\u0440\u043e\u0435\u0437\u0434",
        "\u0448\u043e\u0441\u0441\u0435",
        "\u0442\u0443\u043f\u0438\u043a",
        "\u0443\u043b",
        "\u043f\u0440-\u0442",
        "\u043f\u0435\u0440",
        "\u043d\u0430\u0431",
        "\u0431-\u0440",
    ]

    street_words.sort(key=len, reverse=True)
    alternatives = "|".join(re.escape(word) for word in street_words)
    house_word = "\u0434"

    pattern = (
        r"(?<!\w)(?:" + alternatives + r")\.?\s*"
        r"[^,;]{2,70}"
        r"(?:,\s*(?:" + re.escape(house_word) + r"\.?\s*)?\d+\w?)?"
    )

    match = re.search(pattern, text, flags=re.IGNORECASE)
    return match.group(0).strip(" ,.;") if match else ""


def _add_image_url(
    value: Any,
    base_url: str,
    found: set[str] | list[str],
) -> None:
    """Normalize and validate an image URL."""
    if isinstance(value, dict):
        value = value.get("url") or value.get("contentUrl")
    if not isinstance(value, str):
        return

    value = value.strip()
    if not value:
        return

    absolute = urljoin(base_url, value)
    parsed = urlparse(absolute)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return

    image_path = parsed.path.lower()
    if image_path.endswith(".svg") or any(
        marker in image_path
        for marker in ("logo", "icon", "avatar", "favicon")
    ):
        return

    normalized = parsed._replace(query="", fragment="").geturl()

    if isinstance(found, set):
        found.add(normalized)
    elif normalized not in found:
        found.append(normalized)


def _collect_jsonld_images(
    value: Any,
    base_url: str,
    found: list[str],
) -> None:
    """Collect images only from JSON-LD objects describing real estate."""
    listing_types = {
        "product",
        "apartment",
        "house",
        "residence",
        "accommodation",
        "realestatelisting",
        "singlefamilyresidence",
    }

    if isinstance(value, list):
        for item in value:
            _collect_jsonld_images(item, base_url, found)
        return

    if not isinstance(value, dict):
        return

    raw_types = value.get("@type", [])
    if isinstance(raw_types, str):
        raw_types = [raw_types]

    types = {
        str(item).rsplit("/", 1)[-1].lower()
        for item in raw_types
    }

    if types & listing_types:
        for key in ("image", "images"):
            images = value.get(key)
            if isinstance(images, list):
                for image_item in images:
                    _add_image_url(image_item, base_url, found)
            elif images:
                _add_image_url(images, base_url, found)

    for key, item in value.items():
        if key not in ("image", "images") and isinstance(item, (dict, list)):
            _collect_jsonld_images(item, base_url, found)

def _extract_html_images(soup: BeautifulSoup, base_url: str) -> set[str]:
    found: set[str] = set()

    for meta in soup.find_all("meta"):
        key = str(meta.get("property") or meta.get("name") or "").lower()
        if key in ("og:image", "og:image:url", "twitter:image"):
            _add_image_url(meta.get("content"), base_url, found)

    for tag in soup.find_all("img"):
        for attr in ("src", "data-src", "data-original", "data-lazy-src"):
            _add_image_url(tag.get(attr), base_url, found)

        srcset = tag.get("srcset")
        if srcset:
            for candidate in str(srcset).split(","):
                candidate_url = candidate.strip().split(" ")[0]
                _add_image_url(candidate_url, base_url, found)

    return found


def probe_cian_listing(url: str) -> dict[str, Any]:
    """Выполняет один запрос к URL Циан и возвращает диагностические данные."""
    url = str(url or "").strip()
    if not _is_cian_url(url):
        raise ValueError("Нужна HTTPS-ссылка на cian.ru")

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": (
            "text/html,application/xhtml+xml,"
            "application/xml;q=0.9,*/*;q=0.8"
        ),
        "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
    }

    response = requests.get(
        url,
        headers=headers,
        timeout=20,
        allow_redirects=True,
    )

    content_type = response.headers.get("Content-Type", "")
    result: dict[str, Any] = {
        "source": "cian",
        "requested_url": url,
        "final_url": response.url,
        "status_code": response.status_code,
        "content_type": content_type,
        "html_bytes": len(response.content),
        "title": "",
        "description": "",
        "price": "",
        "address": "",
        "images_count": 0,
        "image_urls": [],
        "access": "http_error",
        "reason": "",
    }

    if "html" not in content_type.lower() and response.status_code == 200:
        result["reason"] = "Ответ получен, но Content-Type не HTML"
        return result

    soup = BeautifulSoup(response.text, "html.parser")
    result["title"] = (
        _first_meta(soup, ("property", "og:title"))
        or _first_meta(soup, ("name", "twitter:title"))
        or (soup.title.get_text(" ", strip=True) if soup.title else "")
    )
    result["description"] = (
        _first_meta(soup, ("property", "og:description"))
        or _first_meta(soup, ("name", "description"))
    )
    result["price"] = (
        _first_meta(soup, ("property", "product:price:amount"))
        or _first_meta(soup, ("property", "og:price:amount"))
        or _first_meta(soup, ("itemprop", "price"))
    )
    result["images_count"] = len(
        soup.find_all("meta", attrs={"property": "og:image"})
    )

    structured: dict[str, str] = {}
    structured_documents: list[Any] = []

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            document = json.loads(raw)
            structured_documents.append(document)
            _walk_jsonld(document, structured)
        except (TypeError, ValueError):
            continue

    for key in ("title", "description", "price", "address"):
        if not result[key] and structured.get(key):
            result[key] = structured[key]

    # Legacy comment replaced with ASCII text.
    if not result["address"]:
        result["address"] = _address_from_text(result["description"])

    # Legacy comment replaced with ASCII text.
    # Legacy comment replaced with ASCII text.
    structured_count = int(structured.get("image_count") or 0)
    result["images_count"] = max(
        result["images_count"],
        structured_count,
    )

    image_urls: list[str] = []
    for document in structured_documents:
        _collect_jsonld_images(document, response.url, image_urls)

    # Use og:image only when listing photos were not found in JSON-LD.
    if not image_urls:
        for meta in soup.find_all("meta"):
            key = str(meta.get("property") or "").lower()
            if key in ("og:image", "og:image:url"):
                _add_image_url(meta.get("content"), response.url, image_urls)

    result["image_urls"] = image_urls

    if image_urls:
        result["images_count"] = len(image_urls)
    else:
        result["images_count"] = 0

    visible_text = soup.get_text(" ", strip=True).lower()
    challenge_markers = (
        "captcha",
        "подтвердите, что вы не робот",
        "проверка безопасности",
        "доступ ограничен",
        "unusual traffic",
        "checking your browser",
        "verify you are human",
    )

    if response.status_code in (403, 429):
        result["access"] = "blocked"
        result["reason"] = f"Сайт ответил HTTP {response.status_code}"
    elif any(marker in visible_text for marker in challenge_markers):
        result["access"] = "challenge"
        result["reason"] = "В ответе обнаружены признаки проверки/ограничения доступа"
    elif response.status_code == 200:
        result["access"] = "ok"
        result["reason"] = "HTTP 200: HTML-страница получена"
    else:
        result["access"] = "http_error"
        result["reason"] = f"Неожиданный HTTP-статус: {response.status_code}"

    return result
