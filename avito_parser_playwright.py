import re
import logging
import time
from pathlib import Path
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright


LOG_DIR = Path("logs")
LOG_DIR.mkdir(parents=True, exist_ok=True)

logger = logging.getLogger("avito_diagnostics")
logger.setLevel(logging.INFO)
logger.propagate = False

if not logger.handlers:
    handler = logging.FileHandler(
        LOG_DIR / "avito_diagnostics.log",
        encoding="utf-8",
    )
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(levelname)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    logger.addHandler(handler)


def detect_captcha(page):
    """Эвристическая проверка текста и заголовка на признаки CAPTCHA."""
    try:
        title = (page.title() or "").lower()
    except Exception:
        title = ""

    try:
        url = (page.url or "").lower()
    except Exception:
        url = ""

    try:
        body = page.locator("body").inner_text(timeout=3000).lower()
    except Exception:
        body = ""

    markers = (
        "captcha",
        "капча",
        "подтвердите, что вы не робот",
        "я не робот",
    )
    return [
        marker for marker in markers
        if marker in title or marker in url or marker in body
    ]


def fetch_avito_page(url):
    print("=" * 60)
    print("AVITO PLAYWRIGHT")
    print("=" * 60)
    print("URL:", url)
    started_at = time.time()
    logger.info("REQUEST_START url=%s", url)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=r"D:\БОТ\AvitoParserProfile",
            executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            headless=False,
            locale="ru-RU",
        )
        page = context.pages[0] if context.pages else context.new_page()

        try:
            response = page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=100000,
            )
            print("Начальный HTTP:", response.status if response else None)
            logger.info("HTTP_STATUS status=%s", response.status if response else None)

            # Chrome остаётся видимым для ручного прохождения CAPTCHA.
            # После появления заголовка объявления продолжаем автоматически.
            loaded = False
            captcha_was_seen = False
            captcha_currently_present = False

            # Wait up to 5 minutes for CAPTCHA and listing page readiness.
            for second in range(300):
                page.wait_for_timeout(1000)
                title = page.title() or ""
                captcha_markers = detect_captcha(page)

                if captcha_markers:
                    captcha_currently_present = True

                    if not captcha_was_seen:
                        captcha_was_seen = True
                        print("CAPTCHA detected. Solve it in the Chrome window.")
                        logger.warning(
                            "CAPTCHA_DETECTED elapsed_sec=%.1f markers=%s url=%s",
                            time.time() - started_at,
                            ",".join(captcha_markers),
                            page.url,
                        )

                    if second % 10 == 9:
                        print(f"Waiting for CAPTCHA... {second + 1}/300 sec")
                    continue

                captcha_currently_present = False

                try:
                    has_heading = page.locator("h1").count() > 0
                except Exception:
                    has_heading = False

                if has_heading and ("Авито" in title or "Avito" in title):
                    page.wait_for_timeout(2000)

                    if not detect_captcha(page):
                        try:
                            has_heading = page.locator("h1").count() > 0
                        except Exception:
                            has_heading = False

                        if has_heading:
                            print("Listing page is ready.")
                            loaded = True
                            break

                if second % 10 == 9:
                    print(
                        f"Waiting for listing page... "
                        f"{second + 1}/300 sec | {title}"
                    )

            if not loaded:
                logger.warning(
                    "PAGE_TIMEOUT elapsed_sec=%.1f title=%r url=%s",
                    time.time() - started_at,
                    page.title(),
                    page.url,
                )

                if captcha_currently_present:
                    raise TimeoutError(
                        "CAPTCHA was not cleared within 300 seconds."
                    )

                raise TimeoutError(
                    "Listing page did not become ready within 300 seconds."
                )
            captcha_markers = detect_captcha(page)
            if captcha_markers:
                logger.warning(
                    "CAPTCHA_DETECTED elapsed_sec=%.1f markers=%s url=%s",
                    time.time() - started_at,
                    ",".join(captcha_markers),
                    page.url,
                )
            else:
                logger.info("CAPTCHA_NOT_DETECTED elapsed_sec=%.1f", time.time() - started_at)

            logger.info(
                "PAGE_LOADED elapsed_sec=%.1f title=%r url=%s",
                time.time() - started_at,
                page.title(),
                page.url,
            )
            final_title = page.title()
            final_url = page.url
            html = page.content()

            print("Итоговый заголовок:", final_title)
            print("TITLE:", final_title)
            print("HTML:", len(html))

            with open("avito_page.html", "w", encoding="utf-8") as f:
                f.write(html)

            page.screenshot(path="avito_page.png", full_page=True)
            return html, final_title, final_url

        except Exception:
            logger.exception(
                "REQUEST_ERROR elapsed_sec=%.1f",
                time.time() - started_at,
            )
            raise
        finally:
            context.close()


def extract_geo(html):
    """Получаем адрес, район и координаты из данных Avito."""

    print()
    print("=" * 60)
    print("ПОИСК GEO")
    print("=" * 60)

    address_match = re.search(
        r'\\"geo\\":\{.*?\\"address\\":\\"(.*?)\\"',
        html,
        re.DOTALL,
    )

    if not address_match:
        address_match = re.search(
            r'"geo"\s*:\s*\{.*?"address"\s*:\s*"([^"]+)"',
            html,
            re.DOTALL,
        )

    address = address_match.group(1) if address_match else ""

    district_match = re.search(
        r'\\"references\\":\[\{.*?\\"content\\":\\"(.*?)\\"',
        html,
        re.DOTALL,
    )

    if not district_match:
        district_match = re.search(
            r'"references"\s*:\s*\[.*?"content"\s*:\s*"([^"]+)"',
            html,
            re.DOTALL,
        )

    district = district_match.group(1) if district_match else ""

    coords_match = re.search(
        r'\\"coords\\":\{.*?'
        r'\\"lat\\":([0-9.-]+).*?'
        r'\\"lng\\":([0-9.-]+)',
        html,
        re.DOTALL,
    )

    if not coords_match:
        coords_match = re.search(
            r'"coords"\s*:\s*\{.*?'
            r'"lat"\s*:\s*([0-9.-]+).*?'
            r'"lng"\s*:\s*([0-9.-]+)',
            html,
            re.DOTALL,
        )

    if coords_match:
        lat, lng = coords_match.group(1), coords_match.group(2)
    else:
        lat, lng = "", ""

    print("ADDRESS:", address)
    print("DISTRICT:", district)
    print("LAT:", lat)
    print("LNG:", lng)

    return {
        "address": address,
        "district": district,
        "lat": lat,
        "lng": lng,
    }


def extract_data(html, page_title):
    soup = BeautifulSoup(html, "html.parser")

    # TITLE
    title = ""
    og_title = soup.find(
        "meta",
        attrs={"property": "og:title"},
    )

    if og_title:
        title = og_title.get("content", "").strip()

    if not title:
        title = page_title

    # DESCRIPTION
    description = ""
    og_description = soup.find(
        "meta",
        attrs={"property": "og:description"},
    )

    if og_description:
        description = og_description.get("content", "").strip()

    if not description:
        meta_description = soup.find(
            "meta",
            attrs={"name": "description"},
        )

        if meta_description:
            description = meta_description.get("content", "").strip()

    # PRICE
    price = ""
    price_meta = soup.find(
        "meta",
        attrs={"property": "product:price:amount"},
    )

    if price_meta:
        raw_price = price_meta.get("content", "").strip()

        if raw_price:
            try:
                price_number = int(float(raw_price))
                price = f"{price_number:,}".replace(",", " ") + " ₽"
            except ValueError:
                price = raw_price

    # PHOTOS
    photos = []

    for img in soup.find_all("img"):
        for attr in ("src", "data-src"):
            src = img.get(attr)

            if not src or "img.avito.st" not in src:
                continue

            src = src.replace("&quot;", "").replace(");", "").strip()

            if src not in photos:
                photos.append(src)

    photos = photos[:20]

    # GEO
    geo = extract_geo(html)

    return {
        "title": title,
        "price": price,
        "description": description,
        "address": geo["address"],
        "district": geo["district"],
        "lat": geo["lat"],
        "lng": geo["lng"],
        "photos": photos,
    }


def main():
    print()
    print("=" * 60)
    print("AVITO PARSER")
    print("=" * 60)

    url = input(
        "Вставь ссылку на объявление Avito:\n"
    ).strip()

    if not url:
        print("Ссылка не указана.")
        return

    html, page_title, final_url = fetch_avito_page(url)

    data = extract_data(html, page_title)
    data["url"] = final_url

    print()
    print("=" * 60)
    print("РЕЗУЛЬТАТ")
    print("=" * 60)

    print("\nTITLE:")
    print(data["title"])

    print("\nPRICE:")
    print(data["price"])

    print("\nDESCRIPTION:")
    print(data["description"])

    print("\nADDRESS:")
    print(data["address"])

    print("\nDISTRICT:")
    print(data["district"])

    print("\nCOORDINATES:")
    print(data["lat"], data["lng"])

    print("\nIMAGES:", len(data["photos"]))

    for i, photo in enumerate(data["photos"], 1):
        print(f"{i}. {photo}")

    print("\nURL:")
    print(data["url"])

    print("=" * 60)
    print("ГОТОВО")
    print("=" * 60)


if __name__ == "__main__":
    main()

def fetch_cian_page(url, timeout_seconds=300):
    """Fetch a Cian listing in the existing persistent Chrome profile."""
    print("=" * 60)
    print("CIAN PLAYWRIGHT")
    print("=" * 60)
    print("URL:", url)

    started_at = time.time()
    response_status = None
    content_type = "text/html; charset=utf-8"

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=r"D:\БОТ\AvitoParserProfile",
            executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            headless=False,
            locale="ru-RU",
        )
        page = context.pages[0] if context.pages else context.new_page()

        try:
            response = page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=100000,
            )

            if response:
                response_status = response.status
                content_type = response.headers.get(
                    "content-type",
                    content_type,
                )

            loaded = False
            for second in range(timeout_seconds):
                page.wait_for_timeout(1000)

                markers = detect_captcha(page)
                if markers:
                    if second == 0 or second % 10 == 9:
                        print(
                            "CIAN CAPTCHA: ожидаю ручного прохождения "
                            f"({second + 1}/{timeout_seconds} сек.)"
                        )
                    continue

                try:
                    has_heading = page.locator("h1").count() > 0
                    body_text = page.locator("body").inner_text(timeout=3000)
                except Exception:
                    has_heading = False
                    body_text = ""

                if has_heading and len(body_text.strip()) > 100:
                    page.wait_for_timeout(2000)
                    if not detect_captcha(page):
                        loaded = True
                        break

                if second % 10 == 9:
                    print(
                        f"Ожидаю страницу Циана: "
                        f"{second + 1}/{timeout_seconds} сек."
                    )

            html = page.content()
            final_url = page.url
            final_title = page.title() or ""

            if not loaded and not detect_captcha(page):
                raise TimeoutError(
                    "Страница объявления Циана не загрузилась "
                    f"за {timeout_seconds} секунд."
                )

            print("CIAN TITLE:", final_title)
            print("CIAN URL:", final_url)
            print("CIAN HTTP:", response_status)
            print("CIAN HTML:", len(html))
            print("CIAN ELAPSED:", round(time.time() - started_at, 1))

            return (
                html,
                final_title,
                final_url,
                response_status or 200,
                content_type,
            )

        except Exception:
            logger.exception("CIAN_PAGE_ERROR url=%s", url)
            raise
        finally:
            context.close()
