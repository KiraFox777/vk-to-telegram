"""Локальный Playwright-парсер публичных объявлений Циан.

Запускается только на компьютере пользователя. Chrome видимый, CAPTCHA
проходится вручную. Этот модуль не использует HTTP-запросы к странице
объявления из Render.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

from cian_parser import (
    _address_from_text,
    _collect_jsonld_images,
    _first_meta,
    _is_cian_url,
    _walk_jsonld,
    crop_cian_photo,
)

LOG_DIR = Path(__file__).resolve().parent / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

logger = logging.getLogger("cian_local_parser")
logger.setLevel(logging.INFO)
logger.propagate = False
if not logger.handlers:
    handler = logging.FileHandler(LOG_DIR / "cian_local_parser.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
    logger.addHandler(handler)

CIAN_WAIT_SECONDS = int(os.getenv("CIAN_PAGE_WAIT_SECONDS", "300"))
CIAN_MAX_PHOTOS = int(os.getenv("CIAN_MAX_PHOTOS", "20"))
CIAN_CROP_PERCENT = 15


def detect_captcha(page) -> list[str]:
    try:
        title = (page.title() or "").lower()
    except Exception:
        title = ""

    try:
        current_url = (page.url or "").lower()
    except Exception:
        current_url = ""

    try:
        body = page.locator("body").inner_text(timeout=3000).lower()
    except Exception:
        body = ""

    markers = (
        "captcha",
        "капча",
        "подтвердите, что вы не робот",
        "я не робот",
        "проверка безопасности",
        "verify you are human",
    )
    return [
        marker for marker in markers
        if marker in title or marker in current_url or marker in body
    ]


def _listing_is_ready(page) -> bool:
    if detect_captcha(page):
        return False

    try:
        heading = page.locator("h1").first.inner_text(timeout=1500).strip()
        if heading:
            return True
    except Exception:
        pass

    try:
        html = page.content()
        soup = BeautifulSoup(html, "html.parser")
        og_title = soup.find("meta", attrs={"property": "og:title"})
        return bool(og_title and og_title.get("content", "").strip())
    except Exception:
        return False


def fetch_cian_page(url: str) -> tuple[str, str, str, int | None]:
    url = str(url or "").strip()
    if not _is_cian_url(url):
        raise ValueError("Нужна HTTPS-ссылка на cian.ru")

    chrome_path = os.getenv(
        "CIAN_CHROME_EXECUTABLE",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    )
    profile_path = Path(
        os.getenv(
            "CIAN_CHROME_PROFILE",
            str(Path.home() / "AppData" / "Local" / "CianParser" / "ChromeProfile"),
        )
    )
    profile_path.mkdir(parents=True, exist_ok=True)

    launch_options = {
        "user_data_dir": str(profile_path),
        "headless": False,
        "locale": "ru-RU",
        "accept_downloads": False,
    }
    if Path(chrome_path).is_file():
        launch_options["executable_path"] = chrome_path

    started = time.time()
    logger.info("REQUEST_START url=%s", url)
    print("=" * 60)
    print("CIAN LOCAL PLAYWRIGHT")
    print("URL:", url)
    print("Chrome profile:", profile_path)

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(**launch_options)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.set_default_navigation_timeout(100000)
            response = page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=100000,
            )
            status_code = response.status if response else None
            print("Начальный HTTP:", status_code)
            logger.info("HTTP_STATUS status=%s", status_code)

            captcha_seen = False
            loaded = False

            for second in range(CIAN_WAIT_SECONDS):
                page.wait_for_timeout(1000)
                markers = detect_captcha(page)

                if markers:
                    if not captcha_seen:
                        captcha_seen = True
                        print(
                            "Обнаружена CAPTCHA Циан. Пройди её вручную "
                            "в открытом окне Chrome."
                        )
                        logger.warning(
                            "CAPTCHA_DETECTED markers=%s url=%s",
                            ",".join(markers),
                            page.url,
                        )
                    if second % 10 == 9:
                        print(
                            f"Ожидание прохождения CAPTCHA: "
                            f"{second + 1}/{CIAN_WAIT_SECONDS} сек."
                        )
                    continue

                if _listing_is_ready(page):
                    page.wait_for_timeout(1500)
                    if not detect_captcha(page) and _listing_is_ready(page):
                        loaded = True
                        break

                if second % 10 == 9:
                    print(
                        f"Ожидание страницы объявления: "
                        f"{second + 1}/{CIAN_WAIT_SECONDS} сек. | "
                        f"{page.title() or ''}"
                    )

            if not loaded:
                title = page.title() or ""
                if captcha_seen:
                    raise TimeoutError(
                        f"CAPTCHA Циан не пройдена за {CIAN_WAIT_SECONDS} секунд."
                    )
                raise TimeoutError(
                    f"Страница объявления не загрузилась за {CIAN_WAIT_SECONDS} "
                    f"секунд. Заголовок: {title!r}"
                )

            final_url = page.url
            final_title = page.title() or ""
            html = page.content()

            if detect_captcha(page):
                raise RuntimeError("После ожидания снова обнаружена CAPTCHA Циан.")

            logger.info(
                "PAGE_LOADED elapsed_sec=%.1f title=%r url=%s",
                time.time() - started,
                final_title,
                final_url,
            )
            print("Страница объявления загружена.")
            print("TITLE:", final_title)
            print("HTML:", len(html))
            return html, final_title, final_url, status_code

        except Exception:
            logger.exception("REQUEST_ERROR elapsed_sec=%.1f", time.time() - started)
            raise
        finally:
            context.close()


def extract_cian_data(
    html: str,
    page_title: str,
    final_url: str,
    status_code: int | None = None,
) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")

    title = (
        _first_meta(
            soup,
            ("property", "og:title"),
            ("name", "twitter:title"),
        )
        or page_title
    )
    description = _first_meta(
        soup,
        ("property", "og:description"),
        ("name", "description"),
    )
    price = _first_meta(
        soup,
        ("property", "product:price:amount"),
        ("property", "og:price:amount"),
        ("itemprop", "price"),
    )

    structured: dict[str, str] = {}
    documents: list[Any] = []

    for script in soup.find_all(
        "script",
        attrs={"type": "application/ld+json"},
    ):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            document = json.loads(raw)
        except (TypeError, ValueError):
            continue
        documents.append(document)
        _walk_jsonld(document, structured)

    if not title:
        title = structured.get("title", "")
    if not description:
        description = structured.get("description", "")
    if not price:
        price = structured.get("price", "")

    address = structured.get("address", "")
    if not address:
        address = _address_from_text(description)

    image_urls: list[str] = []
    for document in documents:
        _collect_jsonld_images(document, final_url, image_urls)

    if not image_urls:
        for meta in soup.find_all("meta"):
            prop = str(meta.get("property") or "").lower()
            if prop in ("og:image", "og:image:url"):
                from cian_parser import _add_image_url
                _add_image_url(meta.get("content"), final_url, image_urls)

    # Deduplicate while preserving page order.
    image_urls = list(dict.fromkeys(image_urls))[:CIAN_MAX_PHOTOS]

    return {
        "source": "cian",
        "url": final_url,
        "status_code": status_code,
        "title": title,
        "description": description,
        "price": price,
        "address": address,
        "images_count": len(image_urls),
        "image_urls": image_urls,
    }


def download_and_crop_photos(
    image_urls: list[str],
    referer: str,
    max_photos: int = CIAN_MAX_PHOTOS,
) -> list[bytes]:
    photos: list[bytes] = []
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Referer": referer,
    }

    with requests.Session() as session:
        for index, photo_url in enumerate(image_urls[:max_photos], 1):
            try:
                response = session.get(
                    photo_url,
                    headers=headers,
                    timeout=(10, 40),
                )
                response.raise_for_status()
                content_type = response.headers.get("Content-Type", "").lower()
                if not content_type.startswith("image/"):
                    raise ValueError(
                        f"Ожидалось изображение, получен Content-Type: {content_type}"
                    )

                cropped = crop_cian_photo(
                    response.content,
                    crop_percent=CIAN_CROP_PERCENT,
                )
                photos.append(cropped)
                print(f"Фото {index}: загружено и обрезано на {CIAN_CROP_PERCENT}%.")
                logger.info(
                    "PHOTO_OK index=%d bytes=%d",
                    index,
                    len(cropped),
                )
            except Exception as exc:
                print(f"Фото {index}: ошибка загрузки: {exc}")
                logger.exception("PHOTO_ERROR index=%d url=%s", index, photo_url)

    return photos


def parse_cian_listing(url: str) -> dict[str, Any]:
    html, page_title, final_url, status_code = fetch_cian_page(url)
    result = extract_cian_data(html, page_title, final_url, status_code)
    result["photos"] = download_and_crop_photos(
        result["image_urls"],
        referer=final_url,
    )
    result["images_count"] = len(result["image_urls"])
    print(
        "CIAN RESULT:",
        {
            key: value
            for key, value in result.items()
            if key not in ("photos", "image_urls")
        },
    )
    print("PHOTOS DOWNLOADED:", len(result["photos"]))
    return result


def main():
    url = input("Вставь ссылку на объявление Циан:\n").strip()
    if not url:
        print("Ссылка не указана.")
        return
    result = parse_cian_listing(url)
    for key in ("title", "price", "address", "description", "images_count"):
        print(f"{key.upper()}: {result.get(key)}")


if __name__ == "__main__":
    main()
