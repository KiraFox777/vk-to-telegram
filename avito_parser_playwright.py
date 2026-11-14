import re
import logging
import time
import random
import asyncio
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
        "\u043a\u0430\u043f\u0447\u0430",
        "\u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u0435, \u0447\u0442\u043e \u0432\u044b \u043d\u0435 \u0440\u043e\u0431\u043e\u0442",
        "\u044f \u043d\u0435 \u0440\u043e\u0431\u043e\u0442",
        "xpvnsulc",
        "\u043c\u044b \u0445\u043e\u0442\u0438\u043c \u0443\u0431\u0435\u0434\u0438\u0442\u044c\u0441\u044f",
        "\u043f\u0440\u043e\u0439\u0434\u0438\u0442\u0435 \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0443",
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


def _cian_page_ready(page, html: str, title: str, url: str):
    """Проверяет, что Cian показал содержимое объявления без активной проверки."""
    markers = []
    debug = {}

    title_lower = (title or "").lower()
    url_lower = (url or "").lower()
    html_lower = (html or "").lower()

    try:
        body_text = page.locator("body").inner_text(timeout=1000).lower()
    except Exception as exc:
        body_text = ""
        debug["body_error"] = repr(exc)

    text_markers = (
        "captcha",
        "капча",
        "подтвердите, что вы не робот",
        "я не робот",
        "xpvnsulc",
        "мы хотим убедиться",
        "пройдите проверку",
        "проверка безопасности",
    )
    for marker in text_markers:
        if marker in title_lower or marker in url_lower or marker in body_text:
            markers.append(f"text:{marker}")

    try:
        loader = page.locator("js-challenge-loader")
        if loader.count() and loader.first.is_visible():
            markers.append("active:js-challenge-loader")
    except Exception as exc:
        debug["loader_error"] = repr(exc)

    try:
        captcha_div = page.locator("#id_captcha_frame_div")
        if captcha_div.count() and captcha_div.first.is_visible():
            markers.append("visible:id_captcha_frame_div")
    except Exception as exc:
        debug["captcha_div_error"] = repr(exc)

    try:
        iframe_count = page.locator(
            "iframe[src*='captcha'], iframe[src*='challenge'], "
            "iframe[src*='qrator'], iframe[src*='ddos'], "
            "iframe[src*='servicepipe'][src*='captcha']"
        ).count()
        if iframe_count:
            markers.append(f"iframe_captcha_x{iframe_count}")
    except Exception as exc:
        debug["iframe_error"] = repr(exc)

    # Наличие Servicepipe в исходном HTML само по себе не означает,
    # что проверка ещё активна.
    debug["servicepipe_present"] = "servicepipe.tech" in html_lower

    soup = BeautifulSoup(html or "", "html.parser")
    og_title = soup.find("meta", attrs={"property": "og:title"})
    has_og_title = bool(og_title and og_title.get("content", "").strip())

    h1 = soup.find("h1")
    has_h1_text = bool(h1 and h1.get_text(" ", strip=True))

    has_cian_listing = any(
        marker in html_lower
        for marker in ('data-testid="offer-card"', 'itemprop="name"', "offer__name")
    )

    content_ready = has_og_title or has_h1_text or has_cian_listing
    debug["content_ready"] = content_ready
    debug["has_og_title"] = has_og_title
    debug["has_h1_text"] = has_h1_text
    debug["has_cian_listing"] = has_cian_listing

    ready = content_ready and not markers
    return ready, markers, debug


def _arm_cian_session(context, url, logger):
    """Использовать servicepipe-solver для получения сессионных cookies и внедрения их в контекст Playwright.
    Возвращает True в случае успеха, False в случае неудачи."""
    try:
        from servicepipe_solver import solve
    except ImportError:
        logger.warning("CIAN_ARM_SKIP reason=servicepipe_solver_not_installed")
        return False

    try:
        res = asyncio.run(solve(url))
    except Exception as exc:
        logger.warning("CIAN_ARM_ERROR err=%r", exc)
        return False

    if not res.ok:
        logger.warning(
            "CIAN_ARM_FAILED flow=%s url=%s",
            getattr(res, "flow", "unknown"),
            url,
        )
        return False

    cookies = []
    for name, value in (res.cookies or {}).items():
        cookies.append({
            "name": name,
            "value": value,
            "domain": ".cian.ru",
            "path": "/",
        })

    if not cookies:
        logger.warning("CIAN_ARM_EMPTY url=%s", url)
        return False

    try:
        context.add_cookies(cookies)
    except Exception as exc:
        logger.warning("CIAN_ARM_ADD_COOKIES_ERROR err=%r", exc)
        return False

    logger.info(
        "CIAN_ARM_OK cookies=%s flow=%s",
        ",".join(res.cookies.keys()),
        getattr(res, "flow", "unknown"),
    )
    return True


def fetch_cian_page(url, timeout_seconds=300):
    """Open and read a Cian listing in the shared Chrome CDP session."""
    print("=" * 60)
    print("CIAN PLAYWRIGHT CDP - AUTO NAVIGATION")
    print("=" * 60)
    print("URL:", url)

    started_at = time.time()
    page = None
    keep_page = False

    # --- Stealth init script (runs before any page script) ---
    stealth_init = r"""
        (() => {
            try {
                Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            } catch (e) {}

            try {
                Object.defineProperty(navigator, 'languages', {
                    get: () => ['ru-RU', 'ru', 'en-US', 'en'],
                });
            } catch (e) {}

            if (!window.chrome) window.chrome = {};
            if (!window.chrome.runtime) window.chrome.runtime = {};

            try {
                const origQuery = window.navigator.permissions && window.navigator.permissions.query;
                if (origQuery) {
                    window.navigator.permissions.query = (parameters) => (
                        parameters && parameters.name === 'notifications'
                            ? Promise.resolve({ state: Notification.permission })
                            : origQuery(parameters)
                    );
                }
            } catch (e) {}

            try {
                const getParam = WebGLRenderingContext.prototype.getParameter;
                WebGLRenderingContext.prototype.getParameter = function(p) {
                    if (p === 37445) return 'Google Inc. (NVIDIA)';
                    if (p === 37446) return 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)';
                    return getParam.apply(this, [p]);
                };
            } catch (e) {}

            try {
                Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });
            } catch (e) {}

            try {
                Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });
            } catch (e) {}
        })();
    """

    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp(
                "http://127.0.0.1:9223"
            )

            if not browser.contexts:
                raise RuntimeError("No browser context found in Cian Chrome.")

            context = browser.contexts[0]

            # Если контекст создавался вручную/другим запуском — выставим реалистичный таймаут
            try:
                context.set_default_timeout(60_000)
            except Exception:
                pass

            page = context.new_page()

            # Диагностика: записывать ответы servicepipe.tech
            servicepipe_log = []

            def _on_response(resp):
                if "servicepipe.tech" in resp.url:
                    servicepipe_log.append({
                        "url": resp.url,
                        "status": resp.status,
                    })

            try:
                page.on("response", _on_response)
            except Exception as exc:
                logger.warning("CIAN_RESPONSE_HOOK_ERROR err=%r", exc)

            # Маскировка применяется ДО навигации
            try:
                page.add_init_script(stealth_init)
            except Exception as e:
                logger.warning("CIAN_INIT_SCRIPT_ERROR err=%r", e)

            # Реалистичные HTTP-заголовки
            try:
                page.set_extra_http_headers({
                    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                    "Upgrade-Insecure-Requests": "1",
                })
            except Exception as e:
                logger.warning("CIAN_HEADERS_ERROR err=%r", e)

            # Получить сессионные cookies Servicepipe и внедрить их до навигации
            _arm_cian_session(context, url, logger)

            # Небольшая человеческая пауза перед переходом
            page.wait_for_timeout(random.randint(800, 2200))

            response = page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=timeout_seconds * 1000,
                referer="https://www.cian.ru/",
            )

            # --- Цикл ожидания готовности объявления / ручного прохождения проверки ---
            deadline = time.monotonic() + timeout_seconds
            poll_interval_ms = 500
            html = ""
            final_title = ""
            final_url = ""
            markers = []
            last_debug = {}
            ready = False

            while time.monotonic() < deadline:
                page.wait_for_timeout(poll_interval_ms)

                try:
                    html = page.content()
                    final_title = page.title() or ""
                    final_url = page.url
                except Exception:
                    continue

                ready, markers, last_debug = _cian_page_ready(
                    page, html, final_title, final_url
                )
                if ready:
                    break

            if not ready:
                keep_page = True
                print("CIAN DEBUG URL:", final_url)
                print("CIAN DEBUG TITLE:", final_title)
                print("CIAN DEBUG MARKERS:", repr(markers))
                print("CIAN DEBUG INFO:", repr(last_debug))
                print("CIAN DEBUG SERVICEPIPE:", servicepipe_log)
                try:
                    print(
                        "CIAN DEBUG BODY:",
                        page.locator("body").inner_text(timeout=3000)[:2000],
                    )
                except Exception as debug_error:
                    print("CIAN DEBUG BODY ERROR:", repr(debug_error))
                raise RuntimeError(
                    "Cian page did not become ready (challenge, missing content, or timeout)."
                )

            status_code = response.status if response else 200

            if len(html) < 1000:
                keep_page = True
                raise RuntimeError("Cian page HTML is too short.")

            print("CIAN TITLE:", final_title)
            print("CIAN URL:", final_url)
            print("CIAN STATUS:", status_code)
            print("CIAN HTML:", len(html))
            print("CIAN ELAPSED:", round(time.time() - started_at, 1))

            return (
                html,
                final_title,
                final_url,
                status_code,
                "text/html; charset=utf-8",
            )

        except Exception:
            logger.exception("CIAN_PAGE_ERROR url=%s", url)
            raise

        finally:
            if page is not None and not keep_page:
                try:
                    page.wait_for_timeout(random.randint(500, 1500))
                except Exception:
                    pass
                try:
                    page.close()
                except Exception:
                    pass


if __name__ == "__main__":
    main()