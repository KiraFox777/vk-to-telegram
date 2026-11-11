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
