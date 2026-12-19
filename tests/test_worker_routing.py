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


def test_cian_webhook_reports_existing_job_without_duplicate_enqueue():
    url = "https://www.cian.ru/rent/flat/987654321/"
    with (
        patch.object(server, "handle_vkdb_message", return_value=None),
        patch.object(server, "handle_vk_message", return_value=None),
        patch.object(server, "enqueue_cian_once", return_value=("job", False)) as enqueue,
        patch.object(server.requests, "post") as post,
    ):
        post.return_value.ok = True
        post.return_value.json.return_value = {"ok": True}
        response = server.app.test_client().post(
            "/telegram", json={"message": {"chat": {"id": 42}, "text": url}}
        )
    assert response.status_code == 200
    enqueue.assert_called_once_with(url, 42)
    assert "уже обрабатывается" in post.call_args.kwargs["json"]["text"]
