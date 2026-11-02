"""Минимальная диагностика доступности публичной страницы объявления Циан.

Этот модуль делает один обычный HTTP GET без cookies, прокси, браузерной
эмуляции и обхода CAPTCHA. Он нужен только для теста доступности из Render.
"""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup


CIAN_HOSTS = {"cian.ru", "www.cian.ru"}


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
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            _walk_jsonld(json.loads(raw), structured)
        except (TypeError, ValueError):
            continue

    for key in ("title", "description", "price", "address"):
        if not result[key] and structured.get(key):
            result[key] = structured[key]
    if structured.get("image_count"):
        result["images_count"] = max(
            result["images_count"], int(structured["image_count"])
        )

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
