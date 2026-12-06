from pathlib import Path

import pytest

from avito_parser import (
    extract_address,
    extract_avito_characteristics,
    extract_avito_photos,
    extract_coordinates,
    extract_description,
    extract_price,
)


FIXTURES_DIR = Path(__file__).parent / "fixtures" / "avito"


@pytest.fixture
def primary_html():
    return (FIXTURES_DIR / "listing_primary.html").read_text(encoding="utf-8")


@pytest.fixture
def fallback_html():
    return (FIXTURES_DIR / "listing_fallbacks.html").read_text(encoding="utf-8")


def test_extract_price_prefers_product_price_meta(primary_html):
    assert extract_price(primary_html) == "85000"


def test_extract_price_uses_json_fallback(fallback_html):
    assert extract_price(fallback_html) == "123456"


def test_extract_description_prefers_listing_description_block(primary_html):
    assert extract_description(primary_html) == "Светлая тестовая квартира & тихий двор."


def test_extract_description_uses_meta_fallback(fallback_html):
    assert extract_description(fallback_html) == "Запасное описание тестового объекта"


def test_extract_address_prefers_listing_address_block(primary_html):
    assert extract_address(primary_html) == "ул. Тестовая, 12"


def test_extract_address_uses_item_json_fallback(fallback_html):
    assert extract_address(fallback_html) == "Тестовый проспект, 34"


def test_extract_coordinates_reads_map_data_attributes(primary_html):
    assert extract_coordinates(primary_html) == ("55.755800", "-37.617300")


def test_extract_coordinates_returns_empty_values_when_missing(fallback_html):
    assert extract_coordinates(fallback_html) == ("", "")


def test_extract_characteristics_maps_listing_fields_and_filters_allowed_items(primary_html):
    result = extract_avito_characteristics(primary_html)

    assert result["rooms"] == "2"
    assert result["area"] == "54 м²"
    assert result["floor"] == "5"
    assert result["total_floors"] == "9"
    assert [
        (item["title"], item["value"])
        for item in result["characteristics"]
    ] == [
        ("Балкон", "Есть"),
        ("Стиральная машина", "Есть"),
    ]


def test_extract_avito_photos_deduplicates_urls_and_preserves_order(primary_html):
    assert extract_avito_photos(primary_html) == [
        "https://img.avito.st/test/primary-one.jpg",
        "https://img.avito.st/test/primary-two.jpg",
    ]


def test_extract_avito_photos_returns_empty_list_without_matching_payload(fallback_html):
    assert extract_avito_photos(fallback_html) == []

def test_extract_address_preserves_unescaped_unicode_in_json():
    html = '''
    <script type="application/json">
      {"item": {"address": "Обычная кириллица, улица Тестовая, 56"}}
    </script>
    '''

    assert extract_address(html) == "Обычная кириллица, улица Тестовая, 56"

def test_extract_price_reads_meta_when_content_attribute_precedes_property():
    html = '''
    <meta content="99000" property="product:price:amount">
    '''

    assert extract_price(html) == "99000"



def test_extract_characteristics_does_not_cross_into_following_section():
    html = """
    <h2>О квартире</h2>
    <p>В этом разделе нет списка характеристик.</p>
    <h2>О доме</h2>
    <ul>
      <li>Лифт: Есть</li>
    </ul>
    """

    result = extract_avito_characteristics(html)

    assert result["characteristics"] == [
        {"section": "О доме", "title": "Лифт", "value": "Есть"}
    ]


def test_extract_description_json_fallback_allows_whitespace_around_colon():
    html = '''
    <script type="application/json">
      {
        "description" \n          : "Описание из JSON без HTML и meta"
      }
    </script>
    '''

    assert extract_description(html) == "Описание из JSON без HTML и meta"
