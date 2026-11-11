from unittest.mock import patch

import app as server


def test_direct_cian_url_is_handed_to_worker_without_render_request():
    with patch.object(server.requests, "get") as get_mock:
        resolved = server.resolve_url("https://www.cian.ru/rent/flat/123456/")

    assert resolved == "https://www.cian.ru/rent/flat/123456/"
    get_mock.assert_not_called()


def test_http_cian_url_is_normalized_to_https_without_render_request():
    with patch.object(server.requests, "get") as get_mock:
        resolved = server.resolve_url("http://www.cian.ru/rent/flat/123456/")

    assert resolved == "https://www.cian.ru/rent/flat/123456/"
    get_mock.assert_not_called()


def test_direct_avito_url_is_handed_to_worker_without_render_request():
    with patch.object(server.requests, "get") as get_mock:
        resolved = server.resolve_url("https://www.avito.ru/moskva/kvartiry/123456")

    assert resolved == "https://www.avito.ru/moskva/kvartiry/123456"
    get_mock.assert_not_called()


def test_supported_worker_url_requires_https_and_exact_site_host():
    assert server._is_supported_worker_url("https://www.cian.ru/rent/flat/123/")
    assert server._is_supported_worker_url("https://www.avito.ru/item/123")
    assert not server._is_supported_worker_url("http://www.cian.ru/rent/flat/123/")
    assert not server._is_supported_worker_url("https://cian.ru.example.com/item/123")
    assert not server._is_supported_worker_url("https://avito.ru.evil.example/item/123")
    assert not server._is_supported_worker_url("https://user:pass@avito.ru/item/123")
