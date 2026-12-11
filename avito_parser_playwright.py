import re
import logging
import time
import os
from pathlib import Path
from bs4 import BeautifulSoup
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright
from worker_config import resolve_avito_chrome_profile


LOG_DIR = Path("logs")
logger = logging.getLogger("avito_diagnostics")


def setup_logging():
    original_handlers = tuple(logger.handlers)
    original_level = logger.level
    original_propagate = logger.propagate
    pending_handler = None

    try:
        logger.setLevel(logging.INFO)
        logger.propagate = False
        if not logger.handlers:
            logger.addHandler(logging.NullHandler())

        LOG_DIR.mkdir(parents=True, exist_ok=True)
        expected_log_path = os.path.normcase(
            os.path.abspath(os.fspath(LOG_DIR / "avito_diagnostics.log"))
        )
        file_handlers_for_path = tuple(
            handler
            for handler in logger.handlers
            if isinstance(handler, logging.FileHandler)
            and os.path.normcase(os.path.abspath(handler.baseFilename))
            == expected_log_path
        )
        has_parser_file_handler = any(
            getattr(handler, "_avito_parser_file_handler", False)
            for handler in file_handlers_for_path
        )
        has_file_handler_for_path = bool(file_handlers_for_path)
        if not has_parser_file_handler and not has_file_handler_for_path:
            pending_handler = logging.FileHandler(
                LOG_DIR / "avito_diagnostics.log",
                encoding="utf-8",
            )
            pending_handler.setFormatter(
                logging.Formatter(
                    "%(asctime)s | %(levelname)s | %(message)s",
                    datefmt="%Y-%m-%d %H:%M:%S",
                )
            )
            pending_handler._avito_parser_file_handler = True
            logger.addHandler(pending_handler)
            pending_handler = None
    except BaseException:
        try:
            if pending_handler is not None and pending_handler not in logger.handlers:
                _discard_pending_file_handler(logger, pending_handler)
            _restore_logging_state(
                logger, original_handlers, original_level, original_propagate
            )
        except BaseException:
            pass
        raise


def _discard_pending_file_handler(target_logger, handler):
    try:
        target_logger.removeHandler(handler)
    except BaseException:
        pass
    try:
        handler.close()
    except BaseException:
        pass


def _restore_logging_state(target_logger, handlers, level, propagate):
    original_handler_ids = {id(handler) for handler in handlers}
    for handler in tuple(target_logger.handlers):
        if id(handler) in original_handler_ids:
            continue
        try:
            target_logger.removeHandler(handler)
        except BaseException:
            pass
        try:
            handler.close()
        except BaseException:
            pass

    lock_acquired = False
    try:
        logging._acquireLock()
        lock_acquired = True
        target_logger.handlers[:] = handlers
        target_logger.setLevel(level)
        target_logger.propagate = propagate
    except BaseException:
        pass
    finally:
        if lock_acquired:
            try:
                logging._releaseLock()
            except BaseException:
                pass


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


def _avito_chrome_launch_options(environ=None):
    """Build portable Playwright launch options for the installed Chrome browser."""
    env = os.environ if environ is None else environ
    executable_path = str(env.get("AVITO_CHROME_EXECUTABLE_PATH", "")).strip()
    if executable_path:
        return {"executable_path": executable_path}

    channel = str(env.get("AVITO_CHROME_CHANNEL", "chrome")).strip()
    return {"channel": channel or "chrome"}


def _avito_page_diagnostics_dir(environ=None):
    """Return the explicitly configured directory for private page dumps."""
    env = os.environ if environ is None else environ
    enabled = str(env.get("AVITO_SAVE_PAGE_DIAGNOSTICS", "")).strip().lower()
    if enabled not in {"1", "true", "yes", "on"}:
        return None

    configured_dir = str(env.get("AVITO_DIAGNOSTICS_DIR", "")).strip()
    if not configured_dir:
        logger.warning(
            "PAGE_DIAGNOSTICS_SKIPPED reason=missing_diagnostics_directory"
        )
        return None

    return Path(configured_dir).expanduser()


def _save_avito_page_diagnostics(page, html, environ=None):
    """Save HTML and screenshot only when explicitly enabled with a target dir."""
    output_dir = _avito_page_diagnostics_dir(environ)
    if output_dir is None:
        return None

    html_path = output_dir / "avito_page.html"
    screenshot_path = output_dir / "avito_page.png"

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        html_path.write_text(html, encoding="utf-8")
        page.screenshot(path=str(screenshot_path), full_page=True)
    except Exception:
        logger.exception("PAGE_DIAGNOSTICS_SAVE_FAILED directory=%s", output_dir)
        return None

    logger.info("PAGE_DIAGNOSTICS_SAVED directory=%s", output_dir)
    return html_path, screenshot_path


def fetch_avito_page(url):
    print("=" * 60)
    print("AVITO PLAYWRIGHT")
    print("=" * 60)
    print("URL:", url)
    started_at = time.time()
    logger.info("REQUEST_START url=%s", url)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=resolve_avito_chrome_profile(),
            **_avito_chrome_launch_options(),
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

            _save_avito_page_diagnostics(page, html)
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
    setup_logging()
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


def _cian_page_diagnostic_snapshot(page, html: str, title: str, url: str):
    """Capture a bounded, sanitized snapshot of a stalled Cian document."""
    from urllib.parse import urlsplit, urlunsplit

    def safe_url(raw_url):
        try:
            parts = urlsplit(str(raw_url or ""))
            return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))[:500]
        except Exception:
            return ""

    snapshot = {
        "url": safe_url(url),
        "title": (title or "")[:200],
        "html_length": len(html or ""),
    }
    try:
        state = page.evaluate(
            """() => {
                const body = document.body;
                const relevant = (value) => /captcha|challenge|servicepipe|qrator|ddos/i.test(value || "");
                return {
                    ready_state: document.readyState,
                    body_text_length: body ? (body.innerText || "").length : 0,
                    body_html_length: body ? (body.innerHTML || "").length : 0,
                    h1_count: document.querySelectorAll("h1").length,
                    script_sources: Array.from(document.scripts).map((item) => item.src).filter(relevant).slice(0, 20),
                    iframe_sources: Array.from(document.querySelectorAll("iframe")).map((item) => item.src).filter(relevant).slice(0, 20)
                };
            }"""
        )
        if isinstance(state, dict):
            for key, value in state.items():
                if key in {"script_sources", "iframe_sources"} and isinstance(value, list):
                    snapshot[key] = [safe_url(item) for item in value[:20]]
                elif key in {"ready_state", "body_text_length", "body_html_length", "h1_count"}:
                    snapshot[key] = value
    except Exception as exc:
        snapshot["snapshot_error"] = repr(exc)[:300]
    return snapshot


class CianPageNotReadyError(RuntimeError):
    """Cian page stayed behind a challenge or never exposed listing content."""

    def __init__(self, *, access: str, reason: str, url: str, title: str = ""):
        super().__init__(reason)
        self.access = access
        self.reason = reason
        self.url = url
        self.title = title


def fetch_cian_page(url, timeout_seconds=300):
    """Open and read a Cian listing in the shared Chrome CDP session."""
    print("=" * 60)
    print("CIAN PLAYWRIGHT CDP - AUTO NAVIGATION")
    print("=" * 60)
    print("URL:", url)

    started_at = time.time()
    deadline = time.monotonic() + timeout_seconds
    page = None
    keep_page = False

    with sync_playwright() as p:
        try:
            cdp_url = os.getenv("CIAN_CDP_URL", "http://127.0.0.1:9223").strip() or "http://127.0.0.1:9223"
            browser = p.chromium.connect_over_cdp(cdp_url)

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
            # Cian page diagnostics: never collect cookies or authorization headers.
            from urllib.parse import urlsplit, urlunsplit

            servicepipe_log = []
            network_errors = []
            js_errors = []
            console_errors = []
            main_document_response = {"response": None}

            def _safe_url(raw_url):
                parts = urlsplit(raw_url)
                return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))[:500]

            def _safe_message(value):
                return re.sub(
                    r"https?://[^\s]+",
                    lambda match: _safe_url(match.group(0)),
                    str(value),
                )[:1000]

            def _selected_headers(headers, allowed_names):
                try:
                    return {
                        name: str(headers.get(name, ""))[:300]
                        for name in allowed_names
                        if headers.get(name)
                    }
                except Exception:
                    return {}

            def _on_request(request):
                try:
                    if "servicepipe.tech" not in request.url:
                        return
                    item = {
                        "method": getattr(request, "method", ""),
                        "url": _safe_url(request.url),
                        "resource_type": request.resource_type,
                        "headers": _selected_headers(
                            getattr(request, "headers", {}),
                            (
                                "origin",
                                "access-control-request-method",
                                "access-control-request-headers",
                                "content-type",
                            ),
                        ),
                    }
                    logger.info("CIAN_SERVICEPIPE_REQUEST %s", item)
                except Exception as exc:
                    logger.debug("CIAN_SERVICEPIPE_REQUEST_HOOK_ERROR err=%r", exc)

            def _on_response(resp):
                try:
                    resource_type = resp.request.resource_type
                    is_document = resource_type == "document"
                    is_servicepipe = "servicepipe.tech" in resp.url
                    if is_document:
                        try:
                            if resp.request.frame == page.main_frame:
                                # Keep the latest main-frame response. This also captures
                                # a manual Chrome refresh after the initial goto timed out.
                                main_document_response["response"] = resp
                        except Exception:
                            pass
                    if is_document or is_servicepipe or resp.status >= 400:
                        item = {
                            "method": getattr(resp.request, "method", ""),
                            "url": _safe_url(resp.url),
                            "status": resp.status,
                            "resource_type": resource_type,
                        }
                        if is_servicepipe:
                            item["cors_headers"] = _selected_headers(
                                resp.headers,
                                (
                                    "access-control-allow-origin",
                                    "access-control-allow-methods",
                                    "access-control-allow-headers",
                                    "access-control-allow-credentials",
                                    "vary",
                                ),
                            )
                        if is_servicepipe:
                            servicepipe_log.append(item)
                            del servicepipe_log[:-50]
                        logger.info("CIAN_RESPONSE %s", item)
                except Exception as exc:
                    logger.debug("CIAN_RESPONSE_DIAGNOSTIC_ERROR err=%r", exc)

            def _on_request_failed(request):
                try:
                    item = {
                        "method": getattr(request, "method", ""),
                        "url": _safe_url(request.url),
                        "resource_type": request.resource_type,
                        "headers": _selected_headers(
                            getattr(request, "headers", {}),
                            (
                                "origin",
                                "access-control-request-method",
                                "access-control-request-headers",
                                "content-type",
                            ),
                        ) if "servicepipe.tech" in request.url else {},
                        "failure": _safe_message(request.failure or "")[:300],
                    }
                    network_errors.append(item)
                    del network_errors[:-50]
                    logger.warning("CIAN_REQUEST_FAILED %s", item)
                except Exception as exc:
                    logger.debug("CIAN_REQUEST_FAILED_HOOK_ERROR err=%r", exc)

            def _on_page_error(error):
                try:
                    message = _safe_message(error)
                    js_errors.append(message)
                    del js_errors[:-50]
                    logger.warning("CIAN_PAGE_ERROR_JS %s", message)
                except Exception as exc:
                    logger.debug("CIAN_PAGE_ERROR_HOOK_ERROR err=%r", exc)

            def _on_console(message):
                try:
                    if message.type == "error":
                        value = _safe_message(message.text)
                        console_errors.append(value)
                        del console_errors[:-50]
                        logger.warning("CIAN_CONSOLE_ERROR %s", value)
                except Exception as exc:
                    logger.debug("CIAN_CONSOLE_HOOK_ERROR err=%r", exc)

            page.on("request", _on_request)
            page.on("response", _on_response)
            page.on("requestfailed", _on_request_failed)
            page.on("pageerror", _on_page_error)
            page.on("console", _on_console)

            try:
                page.set_extra_http_headers({
                    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                })
            except Exception as e:
                logger.warning("CIAN_HEADERS_ERROR err=%r", e)

            # Do not wait for DOMContentLoaded here: Cian may keep navigation
            # pending while a manual challenge is displayed. Commit is enough to
            # start polling the live page without blocking the challenge workflow.
            navigation_timeout_ms = min(15_000, max(1, int(timeout_seconds * 1000)))
            response = None
            try:
                response = page.goto(
                    url,
                    wait_until="commit",
                    timeout=navigation_timeout_ms,
                    referer="https://www.cian.ru/",
                )
            except PlaywrightTimeoutError as navigation_error:
                logger.warning(
                    "CIAN_NAVIGATION_COMMIT_TIMEOUT timeout_ms=%s err=%r url=%s",
                    navigation_timeout_ms,
                    navigation_error,
                    _safe_url(url),
                )

            # --- Poll listing readiness and any manual challenge resolution ---
            poll_interval_ms = 500
            poll_count = 0
            html = ""
            final_title = ""
            final_url = ""
            markers = []
            last_debug = {}
            ready = False
            challenged_other_tabs = set()
            reloaded_after_other_tab_challenge = False

            while time.monotonic() < deadline:
                page.wait_for_timeout(poll_interval_ms)
                poll_count += 1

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

                # A manual challenge may be solved in another Cian tab within
                # this same browser context. Reload the original listing once
                # after that tab becomes ready so it can reuse the new session.
                if not reloaded_after_other_tab_challenge:
                    try:
                        other_pages = tuple(context.pages)
                    except Exception:
                        other_pages = ()

                    for other_page in other_pages:
                        if other_page is page:
                            continue
                        try:
                            other_url = other_page.url or ""
                            other_host = (urlsplit(other_url).hostname or "").lower()
                            if not (
                                other_host == "cian.ru"
                                or other_host.endswith(".cian.ru")
                            ):
                                continue
                            other_html = other_page.content()
                            other_title = other_page.title() or ""
                            other_ready, other_markers, _other_debug = _cian_page_ready(
                                other_page, other_html, other_title, other_url
                            )
                            other_page_id = id(other_page)
                            if other_markers:
                                challenged_other_tabs.add(other_page_id)
                            elif other_ready and other_page_id in challenged_other_tabs:
                                logger.info(
                                    "CIAN_EXTERNAL_TAB_CHALLENGE_RESOLVED "
                                    "action=reload_original_listing"
                                )
                                remaining_ms = max(
                                    1, int((deadline - time.monotonic()) * 1000)
                                )
                                try:
                                    page.reload(
                                        wait_until="commit",
                                        timeout=min(15_000, remaining_ms),
                                    )
                                except PlaywrightTimeoutError as reload_error:
                                    logger.warning(
                                        "CIAN_RELOAD_COMMIT_TIMEOUT error_type=%s; "
                                        "continuing readiness polling",
                                        type(reload_error).__name__,
                                    )
                                reloaded_after_other_tab_challenge = True
                                break
                        except Exception as other_page_error:
                            logger.debug(
                                "CIAN_OTHER_TAB_CHECK_ERROR error_type=%s",
                                type(other_page_error).__name__,
                            )

                if poll_count == 1 or poll_count % 20 == 0:
                    snapshot = _cian_page_diagnostic_snapshot(
                        page, html, final_title, final_url
                    )
                    logger.info(
                        "CIAN_POLL_SNAPSHOT poll=%s elapsed_sec=%.1f "
                        "ready=%s markers=%s snapshot=%s",
                        poll_count,
                        time.time() - started_at,
                        ready,
                        markers,
                        snapshot,
                    )
                if ready:
                    break

            if not ready:
                keep_page = True
                print("CIAN DEBUG URL:", final_url)
                print("CIAN DEBUG TITLE:", final_title)
                print("CIAN DEBUG MARKERS:", repr(markers))
                print("CIAN DEBUG INFO:", repr(last_debug))
                print("CIAN DEBUG SERVICEPIPE:", servicepipe_log[-20:])
                print("CIAN DEBUG NETWORK ERRORS:", network_errors[-20:])
                print("CIAN DEBUG JS ERRORS:", js_errors[-10:])
                print("CIAN DEBUG CONSOLE ERRORS:", console_errors[-10:])
                final_snapshot = _cian_page_diagnostic_snapshot(
                    page, html, final_title, final_url
                )
                print("CIAN DEBUG DOCUMENT SNAPSHOT:", repr(final_snapshot))
                logger.warning(
                    "CIAN_FINAL_DOCUMENT_SNAPSHOT elapsed_sec=%.1f snapshot=%s",
                    time.time() - started_at,
                    final_snapshot,
                )
                try:
                    print(
                        "CIAN DEBUG BODY:",
                        page.locator("body").inner_text(timeout=3000)[:2000],
                    )
                except Exception as debug_error:
                    print("CIAN DEBUG BODY ERROR:", repr(debug_error))
                servicepipe_failures = [
                    item
                    for item in network_errors
                    if "servicepipe.tech" in item.get("url", "").lower()
                    and item.get("failure")
                ]
                if "active:js-challenge-loader" in markers and servicepipe_failures:
                    logger.warning(
                        "CIAN_CHALLENGE_SERVICEPIPE_LOAD_FAILURE markers=%s failures=%s",
                        ["active:js-challenge-loader"],
                        servicepipe_failures[-20:],
                    )

                challenge_detected = any(
                    marker.startswith(("active:", "visible:", "iframe_captcha", "text:"))
                    for marker in markers
                )
                access = "challenge" if challenge_detected else "unavailable"
                reason = (
                    f"Cian challenge was not resolved within {timeout_seconds} seconds."
                    if challenge_detected
                    else f"Cian listing page did not become ready within {timeout_seconds} seconds."
                )
                raise CianPageNotReadyError(
                    access=access,
                    reason=reason,
                    url=final_url or url,
                    title=final_title,
                )

            # A timed-out navigation may still yield a ready page after manual refresh.
            # Do not invent HTTP 200 when Playwright never returned a main-document response.
            captured_document_response = main_document_response.get("response")
            effective_response = captured_document_response or response
            status_code = effective_response.status if effective_response is not None else 0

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
                    page.close()
                except Exception:
                    pass


if __name__ == "__main__":
    main()
