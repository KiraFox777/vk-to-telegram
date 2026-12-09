import builtins
from unittest.mock import MagicMock, Mock, patch

import avito_parser_playwright as cian_loader
from avito_parser_playwright import _cian_page_ready


class FakeLocator:
    def __init__(self, *, text="", visible=False, count=0):
        self.text = text
        self.visible = visible
        self._count = count

    @property
    def first(self):
        return self

    def inner_text(self, timeout=None):
        return self.text

    def count(self):
        return self._count

    def is_visible(self):
        return self.visible


class FakePage:
    def __init__(
        self,
        *,
        body_text="",
        loader_visible=False,
        captcha_visible=False,
        iframe_count=0,
    ):
        self.body_text = body_text
        self.loader_visible = loader_visible
        self.captcha_visible = captcha_visible
        self.iframe_count = iframe_count

    def locator(self, selector):
        if selector == "body":
            return FakeLocator(text=self.body_text, count=1)
        if selector == "js-challenge-loader":
            return FakeLocator(
                visible=self.loader_visible,
                count=int(self.loader_visible),
            )
        if selector == "#id_captcha_frame_div":
            return FakeLocator(
                visible=self.captcha_visible,
                count=int(self.captcha_visible),
            )
        if selector.startswith("iframe["):
            return FakeLocator(count=self.iframe_count)
        raise AssertionError(f"Unexpected selector: {selector}")


def test_cian_listing_is_ready_without_active_challenge():
    html = """
    <html>
      <head>
        <meta property="og:title" content="2-комнатная квартира в Пензе">
      </head>
      <body><h1>2-комнатная квартира в Пензе</h1></body>
    </html>
    """
    page = FakePage(body_text="2-комнатная квартира в Пензе")

    ready, markers, debug = _cian_page_ready(
        page, html, "Объявление Cian", "https://penza.cian.ru/rent/flat/123/"
    )

    assert ready is True
    assert markers == []
    assert debug["content_ready"] is True
    assert debug["has_og_title"] is True


def test_active_servicepipe_challenge_is_not_ready():
    html = """
    <html>
      <head>
        <script src="https://servicepipe.tech/loaders/check.js"></script>
      </head>
      <body><div id="id_spinner"><js-challenge-loader></js-challenge-loader></div></body>
    </html>
    """
    page = FakePage(loader_visible=True)

    ready, markers, debug = _cian_page_ready(
        page, html, "", "https://penza.cian.ru/rent/flat/123/"
    )

    assert ready is False
    assert "active:js-challenge-loader" in markers
    assert debug["servicepipe_present"] is True


def test_servicepipe_script_alone_does_not_block_loaded_listing():
    html = """
    <html>
      <head>
        <script src="https://servicepipe.tech/loaders/check.js"></script>
        <meta property="og:title" content="Студия в Пензе">
      </head>
      <body><h1>Студия в Пензе</h1></body>
    </html>
    """
    page = FakePage(body_text="Студия в Пензе")

    ready, markers, debug = _cian_page_ready(
        page, html, "Студия в Пензе", "https://penza.cian.ru/rent/flat/456/"
    )

    assert ready is True
    assert markers == []
    assert debug["servicepipe_present"] is True
    assert debug["content_ready"] is True


class FakeCianLoadPage:
    def __init__(self):
        self.url = "https://penza.cian.ru/rent/flat/123/"
        self.on = Mock()
        self.set_extra_http_headers = Mock()
        self.goto = Mock(return_value=Mock(status=200))
        self.wait_for_timeout = Mock()
        self.content = Mock(return_value="<html>" + ("x" * 1000) + "</html>")
        self.title = Mock(return_value="Объявление Cian")
        self.locator = Mock(return_value=Mock(inner_text=Mock(return_value="")))
        self.add_init_script = Mock()
        self.reload = Mock()
        self.close = Mock()


def _fake_cdp(page):
    context = Mock()
    context.new_page.return_value = page
    browser = Mock(contexts=[context])
    playwright = Mock()
    playwright.chromium.connect_over_cdp.return_value = browser
    manager = MagicMock()
    manager.__enter__ = Mock(return_value=playwright)
    manager.__exit__ = Mock(return_value=False)
    return manager, context, playwright


def test_cian_fetch_does_not_import_solver_or_modify_browser_fingerprint():
    page = FakeCianLoadPage()
    manager, context, playwright = _fake_cdp(page)
    real_import = builtins.__import__
    imported_names = []

    def track_import(name, *args, **kwargs):
        imported_names.append(name)
        if name == "servicepipe_solver":
            raise AssertionError("Cian loader must not import the solver")
        return real_import(name, *args, **kwargs)

    with (
        patch.object(cian_loader, "sync_playwright", return_value=manager),
        patch.object(cian_loader, "_cian_page_ready", return_value=(True, [], {})),
        patch.object(cian_loader.time, "monotonic", side_effect=[0.0, 0.5]),
        patch.object(cian_loader.random, "randint", return_value=0),
        patch("builtins.__import__", side_effect=track_import),
    ):
        result = cian_loader.fetch_cian_page(
            "https://penza.cian.ru/rent/flat/123/", timeout_seconds=1
        )

    assert result[1:4] == (
        "Объявление Cian",
        page.url,
        200,
    )
    assert "servicepipe_solver" not in imported_names
    page.add_init_script.assert_not_called()
    context.add_cookies.assert_not_called()
    playwright.chromium.connect_over_cdp.assert_called_once_with(
        "http://127.0.0.1:9223"
    )
    page.close.assert_called_once()


def test_cian_fetch_polls_when_navigation_commit_times_out():
    page = FakeCianLoadPage()
    page.goto.side_effect = cian_loader.PlaywrightTimeoutError(
        "navigation commit timed out"
    )
    manager, _context, _ = _fake_cdp(page)

    with (
        patch.object(cian_loader, "sync_playwright", return_value=manager),
        patch.object(
            cian_loader,
            "_cian_page_ready",
            return_value=(False, [], {"content_ready": False}),
        ),
        patch.object(cian_loader.time, "monotonic", side_effect=[0.0, 0.5, 2.0]),
        patch.object(cian_loader.random, "randint", return_value=0),
    ):
        try:
            cian_loader.fetch_cian_page(
                "https://penza.cian.ru/rent/flat/123/", timeout_seconds=1
            )
        except cian_loader.CianPageNotReadyError as exc:
            assert exc.access == "unavailable"
        else:
            raise AssertionError("An unready page must time out")

    page.goto.assert_called_once_with(
        "https://penza.cian.ru/rent/flat/123/",
        wait_until="commit",
        timeout=1000,
        referer="https://www.cian.ru/",
    )
    assert page.content.call_count >= 1
    page.close.assert_not_called()


def test_cian_fetch_returns_listing_after_manual_challenge_resolution():
    page = FakeCianLoadPage()
    manager, context, _ = _fake_cdp(page)

    with (
        patch.object(cian_loader, "sync_playwright", return_value=manager),
        patch.object(
            cian_loader,
            "_cian_page_ready",
            side_effect=[
                (False, ["active:js-challenge-loader"], {"content_ready": False}),
                (True, [], {"content_ready": True}),
            ],
        ),
        patch.object(cian_loader.time, "monotonic", side_effect=[0.0, 0.5, 0.5]),
        patch.object(cian_loader.random, "randint", return_value=0),
    ):
        result = cian_loader.fetch_cian_page(
            "https://penza.cian.ru/rent/flat/123/", timeout_seconds=1
        )

    assert result[1] == "Объявление Cian"
    assert page.wait_for_timeout.call_count == 3
    page.add_init_script.assert_not_called()
    context.add_cookies.assert_not_called()
    page.close.assert_called_once()


def test_cian_fetch_reloads_original_after_manual_challenge_in_other_tab():
    page = FakeCianLoadPage()
    other_page = FakeCianLoadPage()
    manager, context, _ = _fake_cdp(page)
    context.pages = [page, other_page]

    with (
        patch.object(cian_loader, "sync_playwright", return_value=manager),
        patch.object(
            cian_loader,
            "_cian_page_ready",
            side_effect=[
                (False, [], {"content_ready": False}),  # Original tab is blank.
                (False, ["active:js-challenge-loader"], {"content_ready": False}),
                (False, [], {"content_ready": False}),  # Still waiting on original.
                (True, [], {"content_ready": True}),  # User solved challenge elsewhere.
                (True, [], {"content_ready": True}),  # Reloaded original is now ready.
            ],
        ),
        patch.object(cian_loader.time, "monotonic", side_effect=[0.0, 0.5, 1.0, 1.5, 1.5]),
        patch.object(cian_loader.random, "randint", return_value=0),
    ):
        result = cian_loader.fetch_cian_page(
            "https://penza.cian.ru/rent/flat/123/", timeout_seconds=2
        )

    assert result[1] == "Объявление Cian"
    page.reload.assert_called_once_with(
        wait_until="commit",
        timeout=500,
    )
    page.close.assert_called_once()


def test_cian_fetch_keeps_challenge_tab_open_after_timeout():
    page = FakeCianLoadPage()
    manager, context, _ = _fake_cdp(page)

    with (
        patch.object(cian_loader, "sync_playwright", return_value=manager),
        patch.object(
            cian_loader,
            "_cian_page_ready",
            return_value=(False, ["active:js-challenge-loader"], {"content_ready": False}),
        ),
        patch.object(cian_loader.time, "monotonic", side_effect=[0.0, 0.5, 2.0]),
        patch.object(cian_loader.random, "randint", return_value=0),
    ):
        try:
            cian_loader.fetch_cian_page(
                "https://penza.cian.ru/rent/flat/123/", timeout_seconds=1
            )
        except cian_loader.CianPageNotReadyError as exc:
            assert "challenge was not resolved" in str(exc)
            assert exc.access == "challenge"
            assert exc.url == page.url
        else:
            raise AssertionError("An unresolved challenge must time out")

    page.close.assert_not_called()
    page.add_init_script.assert_not_called()
    context.add_cookies.assert_not_called()



def test_cian_fetch_classifies_missing_listing_without_challenge_separately():
    page = FakeCianLoadPage()
    manager, _context, _ = _fake_cdp(page)

    with (
        patch.object(cian_loader, "sync_playwright", return_value=manager),
        patch.object(
            cian_loader,
            "_cian_page_ready",
            return_value=(False, [], {"content_ready": False}),
        ),
        patch.object(cian_loader.time, "monotonic", side_effect=[0.0, 0.5, 2.0]),
        patch.object(cian_loader.random, "randint", return_value=0),
    ):
        try:
            cian_loader.fetch_cian_page(
                "https://penza.cian.ru/rent/flat/123/", timeout_seconds=1
            )
        except cian_loader.CianPageNotReadyError as exc:
            assert exc.access == "unavailable"
            assert exc.url == page.url
            assert "did not become ready" in exc.reason
        else:
            raise AssertionError("A page without listing content must time out")
