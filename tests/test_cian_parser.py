import pytest
from cian_parser import parse_cian_html


URL = "https://www.cian.ru/rent/flat/123456/"


def test_parse_listing_html():
    html = """
    <html>
      <head>
        <title>Квартира в аренду</title>
        <meta property="og:title" content="2-комнатная квартира, 75000 руб.">
        <meta property="og:description" content="Квартира после ремонта">
      </head>
      <body>
        <div>2-комнатная квартира</div>
        <div>Общая площадь 54,5 м²</div>
        <div>Этаж 5 из 9</div>
      </body>
    </html>
    """
    result = parse_cian_html(html, URL)
    assert result["source"] == "cian"
    assert result["title"] == "2-комнатная квартира, 75000 руб."
    assert result["description"] == "Квартира после ремонта"
    assert result["rooms"] == "2"
    assert result["area"] == "54.5"
    assert result["floor"] == "5"
    assert result["floors"] == "9"


def test_studio_title_overrides_unrelated_room_count_on_page():
    html = """
    <html>
      <head>
        <meta property="og:title" content="Сдаётся студия 14 000 руб./мес., 28 м.кв.">
      </head>
      <body>
        <div>Похожие объявления: 1-комнатная квартира</div>
        <div>Общая площадь 28 м²</div>
      </body>
    </html>
    """
    result = parse_cian_html(html, URL)

    assert result["title"] == "Сдаётся студия 14 000 руб./мес., 28 м.кв."
    assert result["rooms"] == "Студия"



def test_listing_description_block_overrides_address_seo_metadata():
    html = """
    <html>
      <head>
        <meta property="og:description"
              content="ул. Олимпийская, 6, Пензенская область, Пензенский район, Засечное село">
      </head>
      <body>
        <div data-name="Description">
          Светлая уютная студия после ремонта. Рядом остановка и магазины.
        </div>
      </body>
    </html>
    """
    result = parse_cian_html(html, URL)

    assert result["description"] == (
        "Светлая уютная студия после ремонта. Рядом остановка и магазины."
    )


def test_address_only_seo_description_is_not_returned_as_listing_description():
    html = """
    <html>
      <head>
        <meta property="og:description"
              content="ул. Олимпийская, 6, Пензенская область, Пензенский район, Засечное село">
      </head>
      <body></body>
    </html>
    """
    result = parse_cian_html(html, URL)

    assert result["description"] == ""
    assert result["address"] == "Олимпийская, 6"


def test_generic_jsonld_description_is_not_used_for_listing():
    html = """
    <html>
      <head>
        <script type="application/ld+json">
          {"@type": "WebPage", "description": "Описание главной страницы сайта"}
        </script>
      </head>
      <body></body>
    </html>
    """
    result = parse_cian_html(html, URL)

    assert result["description"] == ""


@pytest.mark.parametrize("html", [
    "",
    "<html><head><title>CIAN</title></head><body>Welcome</body></html>",
    "<title>Почти готово</title><body>Подождите немного</body>",
    '<meta property="og:image" content="https://www.cian.ru/logo.jpg"><title>Welcome</title>',
])
def test_http_200_without_listing_details_is_invalid(html):
    result = parse_cian_html(html, URL)
    assert result["access"] == "invalid_page"
    assert result["reason"]


@pytest.mark.parametrize("html", [
    '<meta property="og:title" content="2-комнатная квартира">'
    '<div>Общая площадь 54,5 м²</div><div>Этаж 5 из 9</div>',
    '<meta property="og:title" content="Комната, 18000 руб.">',
    '<title>Лофт у реки</title><div data-name="Description">Сдаётся на месяц</div>',
    '<title>Студия у метро</title><div>Общая площадь 28 м²</div>',
])
def test_partial_listing_does_not_require_all_fields(html):
    assert parse_cian_html(html, URL)["access"] == "ok"


@pytest.mark.parametrize("code", [403, 429])
def test_blocked_response_keeps_its_classification(code):
    assert parse_cian_html("<title>Welcome</title>", URL, status_code=code)["access"] == "blocked"


def test_detect_captcha_challenge():
    html = "<html><body>Подтвердите, что вы не робот</body></html>"
    result = parse_cian_html(html, URL)
    assert result["access"] == "challenge"


def test_non_html_response_is_not_parsed_as_listing():
    result = parse_cian_html(
        "<html>not a listing</html>",
        URL,
        content_type="application/json",
    )
    assert result["access"] == "http_error"


def test_reject_non_cian_url():
    with pytest.raises(ValueError):
        parse_cian_html("<html></html>", "https://example.com/")
