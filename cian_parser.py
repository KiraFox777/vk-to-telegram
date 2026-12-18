"""Минимальная диагностика доступности публичной страницы объявления Циан.

Этот модуль делает один обычный HTTP GET без cookies, прокси, браузерной
эмуляции и обхода CAPTCHA. Он нужен только для теста доступности из Render.
"""
from __future__ import annotations
import re

from types import SimpleNamespace

import json
from io import BytesIO

from PIL import Image
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from district_resolver import get_district_by_address
from address_utils import normalize_street_name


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
    ):
        item = value.get(key)
        if item not in (None, "") and not found.get(target):
            if isinstance(item, (str, int, float)):
                found[target] = str(item).strip()

    def extract_offer_price(offer: Any) -> str:
        if isinstance(offer, list):
            for item in offer:
                price = extract_offer_price(item)
                if price:
                    return price
            return ""

        if not isinstance(offer, dict):
            return ""

        for key in ("price", "lowPrice", "highPrice"):
            item = offer.get(key)
            if item not in (None, "") and isinstance(item, (str, int, float)):
                return str(item).strip()

        return extract_offer_price(offer.get("offers"))

    if not found.get("price"):
        price = extract_offer_price(value.get("offers"))
        if price:
            found["price"] = price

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

    _walk_jsonld(value.get("@graph"), found)
    _walk_jsonld(value.get("item"), found)


def _is_address_only_description(text: str) -> bool:
    """Return True when a description is only a formatted postal address."""
    normalized = " ".join(str(text or "").split())
    if not normalized:
        return False

    starts_with_street = re.match(
        r"^(?:ул\.?|улица|проспект|пр-т|переулок|пер\.?|"
        r"набережная|бульвар|бул\.?|проезд|шоссе)(?=\s|,|$)",
        normalized,
        flags=re.IGNORECASE,
    )
    has_admin_area = re.search(
        r"\b(?:область|край|республика|район|сельсовет|"
        r"село|город|поселок|посёлок|деревня)\b",
        normalized,
        flags=re.IGNORECASE,
    )
    return bool(starts_with_street and has_admin_area and normalized.count(",") >= 2)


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

    return _parse_cian_response(url, response)


def parse_cian_html(
    html: str | bytes,
    url: str,
    status_code: int = 200,
    content_type: str = "text/html; charset=utf-8",
) -> dict[str, Any]:
    """Разбирает готовый HTML, полученный непосредственно через Playwright."""
    url = str(url or "").strip()
    if not _is_cian_url(url):
        raise ValueError("Нужна HTTPS-ссылка на cian.ru")

    raw_html = html.encode("utf-8") if isinstance(html, str) else bytes(html)
    response = SimpleNamespace(
        url=url,
        status_code=int(status_code),
        headers={"Content-Type": content_type},
        content=raw_html,
        text=raw_html.decode("utf-8", errors="replace"),
    )
    return _parse_cian_response(url, response)


def _parse_cian_response(url: str, response) -> dict[str, Any]:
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
        "district": "",
        "phone": "",
        "rooms": "",
        "area": "",
        "floor": "",
        "floors": "",
        "deposit": "",
        "prepayment": "",
        "utilities": "",
        "images_count": 0,
        "image_urls": [],
        "access": "http_error",
        "reason": "",
    }

    if "html" not in content_type.lower() and response.status_code == 200:
        result["reason"] = "Ответ получен, но Content-Type не HTML"
        return result

    soup = BeautifulSoup(response.text, "html.parser")

    page_text = soup.get_text(" ", strip=True)

    financial_labels = {
        "utilities": "\u041e\u043f\u043b\u0430\u0442\u0430 \u0416\u041a\u0425",
        "deposit": "\u0417\u0430\u043b\u043e\u0433",
        "prepayment": "\u041f\u0440\u0435\u0434\u043e\u043f\u043b\u0430\u0442\u0430",
    }
    for field, label in financial_labels.items():
        label_node = soup.find(string=lambda value: value and value.strip() == label)
        if not label_node or not label_node.parent.parent:
            continue
        block_text = label_node.parent.parent.get_text(" ", strip=True)
        if block_text.startswith(label):
            result[field] = block_text[len(label):].strip()


    listing_title = (
        _first_meta(soup, ("property", "og:title"))
        or _first_meta(soup, ("name", "twitter:title"))
        or (soup.title.get_text(" ", strip=True) if soup.title else "")
    )
    normalized_title = listing_title.casefold().replace("ё", "е")

    # The listing title is authoritative for studios. Do not let unrelated
    # "1-комнатная" text elsewhere on the page override this classification.
    if re.search(r"\bстуди[яи]\b", normalized_title):
        result["rooms"] = "Студия"
    else:
        rooms_match = re.search(
            r"(\d+)\s*[-\u2011]?\s*\u043a\u043e\u043c\u043d(?:\.|\u0430\u0442\u043d)",
            page_text,
            re.IGNORECASE,
        )
        if rooms_match:
            result["rooms"] = rooms_match.group(1)

    area_match = re.search(
        r"\u041e\u0431\u0449\u0430\u044f \u043f\u043b\u043e\u0449\u0430\u0434\u044c\s*([\d.,]+)\s*(?:\u043c\u00b2|\u043c2)",
        page_text,
        re.IGNORECASE,
    )
    if area_match:
        result["area"] = area_match.group(1).replace(",", ".")

    floor_match = re.search(
        r"\u042d\u0442\u0430\u0436\s*(\d+)\s*\u0438\u0437\s*(\d+)",
        page_text,
        re.IGNORECASE,
    )
    if floor_match:
        result["floor"] = floor_match.group(1)
        result["floors"] = floor_match.group(2)

    phone_match = re.search(
        r'"offerPhone"\s*:\s*"(\+?[\d\s()-]{10,})"',
        response.text,
    )
    if phone_match:
        phone_digits = re.sub(r"\D", "", phone_match.group(1))
        if len(phone_digits) == 11:
            result["phone"] = "+" + phone_digits

    if response.status_code == 200:
        visible_text = soup.get_text(" ", strip=True).lower()
        page_title = soup.title.get_text(" ", strip=True).lower() if soup.title else ""
        challenge_text = visible_text + " " + page_title

        challenge_markers = (
            "captcha",
            "\u043a\u0430\u043f\u0447\u0430",
            "\u044f \u043d\u0435 \u0440\u043e\u0431\u043e\u0442",
            "\u043d\u0435 \u0440\u043e\u0431\u043e\u0442",
            "\u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u0435, \u0447\u0442\u043e \u0432\u044b \u043d\u0435 \u0440\u043e\u0431\u043e\u0442",
            "\u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 \u0431\u0435\u0437\u043e\u043f\u0430\u0441\u043d\u043e\u0441\u0442\u0438",
            "\u0434\u043e\u0441\u0442\u0443\u043f \u043e\u0433\u0440\u0430\u043d\u0438\u0447\u0435\u043d",
            "unusual traffic",
            "checking your browser",
            "verify you are human",
        )

        challenge_text_detected = any(
            marker in challenge_text for marker in challenge_markers
        )
        response_url = str(getattr(response, "url", "") or url).strip().lower()
        challenge_url_detected = bool(
            re.search(r"/(?:cian-)?captcha(?:[-_/]|$)|/challenge(?:[-_/]|$)", response_url)
        )

        captcha_dom_detected = False
        for tag in soup.find_all(True):
            attrs = tag.attrs
            if tag.name == "iframe":
                iframe_src = str(attrs.get("src", "")).lower()
                if "captcha" in iframe_src or "challenge" in iframe_src:
                    captcha_dom_detected = True
                    break

            marker_attrs = ("id", "class", "name", "action")
            marker_value = " ".join(str(attrs.get(key, "")) for key in marker_attrs).lower()
            if any(token in marker_value for token in ("captcha", "challenge", "recaptcha")):
                captcha_dom_detected = True
                break
            if attrs.get("data-sitekey"):
                captcha_dom_detected = True
                break

        if challenge_text_detected or challenge_url_detected or captcha_dom_detected:
            result["access"] = "challenge"
            result["reason"] = "CAPTCHA or access challenge detected"
            return result

    result["title"] = (
        _first_meta(soup, ("property", "og:title"))
        or _first_meta(soup, ("name", "twitter:title"))
        or (soup.title.get_text(" ", strip=True) if soup.title else "")
    )
    # Prefer the description block belonging to this listing. SEO meta
    # descriptions can contain only the property's address or page metadata.
    description_node = soup.find(attrs={"data-name": "Description"})
    result["description"] = (
        description_node.get_text(" ", strip=True)
        if description_node
        else (
            _first_meta(soup, ("property", "og:description"))
            or _first_meta(soup, ("name", "description"))
        )
    )
    title_price_source = (
        _first_meta(soup, ("property", "og:title"))
        or _first_meta(soup, ("name", "twitter:title"))
    )
    title_price_match = re.search(
        r"(\d[\d\s\u00a0\u202f]*)\s*(?:\u20bd|\u0440\u0443\u0431)",
        title_price_source,
        re.IGNORECASE,
    )
    title_has_currency = (
        "\u20bd" in title_price_source
        or "\u0440\u0443\u0431" in title_price_source.lower()
    )
    result["price"] = (
        re.sub(r"\s+", "", title_price_match.group(1))
        if title_price_match
        else (
            _first_meta(soup, ("property", "product:price:amount"))
            or _first_meta(soup, ("property", "og:price:amount"))
            or _first_meta(soup, ("itemprop", "price"))
        )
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

    # Do not use a generic JSON-LD description: the first description on
    # a Cian page may belong to the site, breadcrumbs, or another object.
    for key in ("title", "price", "address"):
        if not result[key] and structured.get(key):
            result[key] = structured[key]

    # Preserve address extraction from legacy address-only meta descriptions,
    # but never expose that address as the listing's description.
    if not result["address"]:
        result["address"] = _address_from_text(result["description"])
    if _is_address_only_description(result["description"]):
        result["description"] = ""

    result["address"] = normalize_street_name(result["address"])
    result["district"] = get_district_by_address(result["address"])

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

    if response.status_code in (403, 429):
        result["access"] = "blocked"
        result["reason"] = f"\u0421\u0430\u0439\u0442 \u043e\u0442\u0432\u0435\u0442\u0438\u043b HTTP {response.status_code}"
    elif response.status_code == 200:
        # A site title, SEO blurb or social preview image can also belong
        # to a loading page. Keep sparse listings with concrete details.
        has_details = any(result[key] for key in (
            "price", "address", "area", "floor", "phone", "deposit", "prepayment",
        ))
        has_description = description_node is not None and bool(result["description"])
        if not (has_details or has_description):
            result["access"] = "invalid_page"
            result["reason"] = "В полученной странице нет данных объявления ЦИАН"
            return result
        result["access"] = "ok"
        result["reason"] = "HTTP 200: HTML-\u0441\u0442\u0440\u0430\u043d\u0438\u0446\u0430 \u043f\u043e\u043b\u0443\u0447\u0435\u043d\u0430"
    else:
        result["access"] = "http_error"
        result["reason"] = f"\u041d\u0435\u043e\u0436\u0438\u0434\u0430\u043d\u043d\u044b\u0439 HTTP-\u0441\u0442\u0430\u0442\u0443\u0441: {response.status_code}"

    return result
