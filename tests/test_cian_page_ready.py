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
