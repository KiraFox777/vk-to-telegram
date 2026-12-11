from unittest.mock import Mock, patch

import pytest

import app as server


@pytest.fixture(autouse=True)
def _stub_early_youla_ack_for_delivery_tests(monkeypatch):
    # These tests target listing delivery outcomes, not the receipt notice.
    monkeypatch.setattr(server, "_send_youla_acceptance_ack", lambda chat_id: True)


YOULA_URL = "https://www.youla.ru/moskva/realty/123"


def _telegram_response(ok=True):
    response = Mock(ok=ok, status_code=200 if ok else 400, text="response")
    response.json.return_value = {"ok": ok}
    return response


def test_extract_listing_url_uses_hidden_telegram_text_link():
    message = {
        "text": "Смотреть объявление",
        "entities": [
            {
                "type": "text_link",
                "offset": 0,
                "length": len("Смотреть объявление"),
                "url": YOULA_URL,
            }
        ],
    }

    assert server.extract_listing_url(message) == YOULA_URL


def test_extract_listing_url_supports_caption_links_and_trims_punctuation():
    assert server.extract_listing_url(
        {"caption": f"Объявление: {YOULA_URL}.)"}
    ) == YOULA_URL
    assert server.extract_listing_url(
        {
            "caption": "Посмотри",
            "caption_entities": [{"type": "text_link", "url": YOULA_URL}],
        }
    ) == YOULA_URL


def test_youla_host_matching_rejects_lookalike_domains():
    assert server._is_youla_host("https://youla.ru/item/1")
    assert server._is_youla_host("http://m.youla.ru/item/1")
    assert not server._is_youla_host("https://notyoula.ru/item/1")
    assert not server._is_youla_host("https://example.com/?next=youla.ru")
    assert not server._is_youla_host("https://user:pass@youla.ru/item/1")


def test_direct_youla_url_skips_redirect_probe():
    with patch.object(server.requests, "get") as get_mock:
        resolved = server.resolve_url("http://www.youla.ru/item/1")

    assert resolved == "https://www.youla.ru/item/1"
    get_mock.assert_not_called()


def test_telegram_hidden_youla_link_reaches_parser_and_replies_to_source_chat():
    message = {
        "chat": {"id": 321},
        "text": "Смотреть объявление",
        "entities": [{"type": "text_link", "url": YOULA_URL}],
    }
    telegram_response = _telegram_response()
    with (
        patch.object(server, "handle_vkdb_message", return_value=None),
        patch.object(server, "handle_vk_message", return_value=None),
        patch.object(server, "resolve_url", return_value=YOULA_URL),
        patch.object(server, "parse_youla", return_value={"photos": [], "state": {}}) as parser,
        patch.object(server, "find_phone_number", return_value=None),
        patch.object(server, "format_youla_text", return_value="<b>Объявление</b>"),
        patch.object(server.requests, "post", return_value=telegram_response) as send,
        patch.object(server, "send_prepare_message", return_value=Mock(ok=True)),
        patch.object(server, "send_database_prepare_message", return_value=Mock(ok=True)),
    ):
        response = server.app.test_client().post("/telegram", json={"message": message})

    assert response.status_code == 200
    parser.assert_called_once_with(YOULA_URL)
    assert send.call_args.kwargs["json"]["chat_id"] == 321
    assert send.call_args.kwargs["json"]["text"] == "<b>Объявление</b>"


def test_telegram_youla_single_photo_uses_send_photo():
    photo_url = "https://cdn.example/photo.jpg"
    message = {"chat": {"id": 654}, "text": YOULA_URL}
    telegram_response = _telegram_response()
    with (
        patch.object(server, "handle_vkdb_message", return_value=None),
        patch.object(server, "handle_vk_message", return_value=None),
        patch.object(server, "resolve_url", return_value=YOULA_URL),
        patch.object(
            server, "parse_youla", return_value={"photos": [photo_url], "state": {}}
        ),
        patch.object(server, "find_phone_number", return_value=None),
        patch.object(server, "format_youla_text", return_value="<b>Объявление</b>"),
        patch.object(server.requests, "post", return_value=telegram_response) as send,
        patch.object(server, "send_prepare_message", return_value=Mock(ok=True)),
        patch.object(server, "send_database_prepare_message", return_value=Mock(ok=True)),
    ):
        response = server.app.test_client().post("/telegram", json={"message": message})

    assert response.status_code == 200
    assert send.call_count == 1
    assert send.call_args.args[0].endswith("/sendPhoto")
    assert send.call_args.kwargs["json"]["chat_id"] == 654
    assert send.call_args.kwargs["json"]["photo"] == photo_url


def test_telegram_youla_album_rejection_falls_back_to_text():
    message = {"chat": {"id": 655}, "text": YOULA_URL}
    album_rejected = _telegram_response(ok=False)
    text_accepted = _telegram_response()
    with (
        patch.object(server, "handle_vkdb_message", return_value=None),
        patch.object(server, "handle_vk_message", return_value=None),
        patch.object(server, "resolve_url", return_value=YOULA_URL),
        patch.object(
            server,
            "parse_youla",
            return_value={"photos": ["https://cdn.example/1.jpg", "https://cdn.example/2.jpg"], "state": {}},
        ),
        patch.object(server, "find_phone_number", return_value=None),
        patch.object(server, "format_youla_text", return_value="<b>Объявление</b>"),
        patch.object(
            server.requests, "post", side_effect=[album_rejected, text_accepted]
        ) as send,
        patch.object(server, "send_prepare_message", return_value=Mock(ok=True)),
        patch.object(server, "send_database_prepare_message", return_value=Mock(ok=True)),
    ):
        response = server.app.test_client().post("/telegram", json={"message": message})

    assert response.status_code == 200
    assert send.call_count == 2
    assert send.call_args_list[0].args[0].endswith("/sendMediaGroup")
    assert send.call_args_list[1].args[0].endswith("/sendMessage")
    assert send.call_args_list[1].kwargs["json"]["chat_id"] == 655
    assert send.call_args_list[1].kwargs["json"]["text"] == "<b>Объявление</b>"


def test_telegram_youla_webpage_curl_failed_album_falls_back_to_text():
    message = {"chat": {"id": 656}, "text": YOULA_URL}
    album_rejected = Mock(
        ok=False,
        status_code=400,
        text="Bad Request: WEBPAGE_CURL_FAILED: failed to send message #2",
    )
    album_rejected.json.return_value = {
        "ok": False,
        "description": "Bad Request: WEBPAGE_CURL_FAILED: failed to send message #2",
    }
    text_accepted = _telegram_response()
    prepare_result = Mock(ok=True)
    database_result = Mock(ok=True)

    with (
        patch.object(server, "handle_vkdb_message", return_value=None),
        patch.object(server, "handle_vk_message", return_value=None),
        patch.object(server, "resolve_url", return_value=YOULA_URL),
        patch.object(
            server,
            "parse_youla",
            return_value={
                "photos": [
                    "https://cdn.example/1.jpg",
                    "https://cdn.example/2.jpg",
                    "https://cdn.example/3.jpg",
                    "https://cdn.example/4.jpg",
                ],
                "state": {},
            },
        ),
        patch.object(server, "find_phone_number", return_value=None),
        patch.object(server, "format_youla_text", return_value="<b>Объявление</b>"),
        patch.object(
            server.requests, "post", side_effect=[album_rejected, text_accepted]
        ) as send,
        patch.object(server, "send_prepare_message", return_value=prepare_result) as prepare,
        patch.object(
            server, "send_database_prepare_message", return_value=database_result
        ) as database,
    ):
        response = server.app.test_client().post("/telegram", json={"message": message})

    assert response.status_code == 200
    assert send.call_count == 2
    assert send.call_args_list[0].args[0].endswith("/sendMediaGroup")
    assert send.call_args_list[1].args[0].endswith("/sendMessage")
    assert send.call_args_list[1].kwargs["json"]["chat_id"] == 656
    assert send.call_args_list[1].kwargs["json"]["text"] == "<b>Объявление</b>"
    prepare.assert_called_once()
    database.assert_called_once()


def _mock_vk_wall_event_claims(monkeypatch, claim_results, outcomes):
    claims = iter(claim_results)
    monkeypatch.setattr(server, "claim_incoming_event", lambda *args: next(claims))
    monkeypatch.setattr(server, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(server, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(
        server, "finish_incoming_event",
        lambda platform, event_key, outcome: outcomes.append((platform, event_key, outcome)) or True,
    )


def test_vk_wall_post_rejection_is_durably_retryable(monkeypatch):
    monkeypatch.setattr(server, "VK_SECRET", "test-secret")
    outcomes = []
    _mock_vk_wall_event_claims(monkeypatch, [True], outcomes)
    event = {
        "type": "wall_post_new",
        "secret": "test-secret",
        "group_id": 77,
        "object": {"post_type": "post", "id": 991, "text": "Новое объявление"},
    }
    with patch.object(server, "send_to_tg", return_value=False) as send:
        response = server.app.test_client().post("/", json=event)

    assert response.status_code == 503
    assert outcomes == [("vk", "wall_post_new:77:991", "error")]
    send.assert_called_once()
    assert send.call_args.args[0] == event["object"]
    assert callable(send.call_args.kwargs["claim_check"])


def test_vk_wall_post_is_deduplicated_after_confirmed_delivery_across_handler_instances(monkeypatch):
    monkeypatch.setattr(server, "VK_SECRET", "test-secret")
    outcomes = []
    _mock_vk_wall_event_claims(monkeypatch, [True, False], outcomes)
    event = {
        "type": "wall_post_new",
        "secret": "test-secret",
        "group_id": 77,
        "object": {"post_type": "post", "id": 992, "text": "Новое объявление"},
    }
    client = server.app.test_client()
    with patch.object(server, "send_to_tg", return_value=True) as send:
        first = client.post("/", json=event)
        duplicate = client.post("/", json=event)

    assert first.status_code == 200
    assert duplicate.status_code == 200
    assert outcomes == [("vk", "wall_post_new:77:992", "done")]
    send.assert_called_once()


def test_vk_wall_post_uncertain_delivery_is_durably_suppressed(monkeypatch):
    monkeypatch.setattr(server, "VK_SECRET", "test-secret")
    outcomes = []
    _mock_vk_wall_event_claims(monkeypatch, [True, False], outcomes)
    event = {
        "type": "wall_post_new",
        "secret": "test-secret",
        "group_id": 77,
        "object": {"post_type": "post", "id": 993, "text": "Новое объявление"},
    }
    client = server.app.test_client()
    with patch.object(server, "send_to_tg", return_value=None) as send:
        first = client.post("/", json=event)
        duplicate = client.post("/", json=event)

    assert first.status_code == 200
    assert duplicate.status_code == 200
    assert outcomes == [("vk", "wall_post_new:77:993", "unknown")]
    send.assert_called_once()


def test_vk_wall_post_active_processing_duplicate_requests_retry(monkeypatch):
    monkeypatch.setattr(server, "VK_SECRET", "test-secret")
    monkeypatch.setattr(server, "claim_incoming_event", lambda *args: None)
    monkeypatch.setattr(
        server, "send_to_tg",
        lambda *args, **kwargs: pytest.fail("active duplicate must not send concurrently"),
    )
    response = server.app.test_client().post("/", json={
        "type": "wall_post_new", "secret": "test-secret", "group_id": 77,
        "object": {"post_type": "post", "id": 994, "text": "Новое объявление"},
    })
    assert response.status_code == 503
    assert response.get_data(as_text=True) == "retry"


@pytest.mark.parametrize(
    "missing",
    ["group_id", "post_id"],
)
def test_vk_wall_post_without_stable_identity_fails_closed(monkeypatch, missing):
    monkeypatch.setattr(server, "VK_SECRET", "test-secret")
    monkeypatch.setattr(
        server, "claim_incoming_event",
        lambda *args: pytest.fail("must validate durable identity before DB claim"),
    )
    event = {
        "type": "wall_post_new",
        "secret": "test-secret",
        "group_id": 77,
        "object": {"post_type": "post", "id": 995, "text": "Новое объявление"},
    }
    if missing == "group_id":
        event.pop("group_id")
    else:
        event["object"].pop("id")
    response = server.app.test_client().post("/", json=event)
    assert response.status_code == 503
    assert response.get_data(as_text=True) == "retry"


def test_vk_wall_post_claim_database_failure_requests_retry(monkeypatch):
    monkeypatch.setattr(server, "VK_SECRET", "test-secret")
    monkeypatch.setattr(
        server, "claim_incoming_event",
        lambda *args: (_ for _ in ()).throw(RuntimeError("database unavailable")),
    )
    monkeypatch.setattr(
        server, "send_to_tg",
        lambda *args, **kwargs: pytest.fail("must not send without durable claim"),
    )
    response = server.app.test_client().post("/", json={
        "type": "wall_post_new", "secret": "test-secret", "group_id": 77,
        "object": {"post_type": "post", "id": 996, "text": "Новое объявление"},
    })
    assert response.status_code == 503
    assert response.get_data(as_text=True) == "retry"


def test_vk_photo_download_uses_largest_available_rendition():
    photo_response = Mock(content=b"largest-image", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    post = {
        "text": "Объявление",
        "attachments": [{
            "type": "photo",
            "photo": {
                "sizes": [
                    {"url": "https://cdn.example/large.jpg", "width": 1600, "height": 1200},
                    {"url": "https://cdn.example/small.jpg", "width": 320, "height": 240},
                ]
            },
        }],
    }

    with (
        patch.object(server.requests, "get", return_value=photo_response) as download,
        patch.object(server.requests, "post", return_value=_telegram_response()) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is True
    assert download.call_args.args[0] == "https://cdn.example/large.jpg"
    send.assert_called_once()


def test_vk_photo_json_rejection_falls_back_to_text_delivery():
    photo_response = Mock(content=b"image-bytes", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    album_rejected = _telegram_response(ok=False)
    text_accepted = _telegram_response()
    post = {
        "text": "Квартира < 50 м²",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/photo.jpg"}]}}
        ],
    }

    with (
        patch.object(server.requests, "get", return_value=photo_response),
        patch.object(server.requests, "post", side_effect=[album_rejected, text_accepted]) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is True
    assert send.call_count == 2
    assert send.call_args_list[0].args[0].endswith("/sendPhoto")
    assert send.call_args_list[1].args[0].endswith("/sendMessage")
    assert "&lt;" in send.call_args_list[1].kwargs["data"]["text"]


def test_vk_photo_download_exceptions_fall_back_to_html_escaped_text():
    text_response = _telegram_response()
    post = {
        "text": "Новое < объявление & ремонт",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/photo.jpg"}]}}
        ],
    }

    with (
        patch.object(
            server.requests,
            "get",
            side_effect=server.requests.ConnectionError("download failed"),
        ) as download,
        patch.object(server.time, "sleep"),
        patch.object(server.requests, "post", return_value=text_response) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is True
    assert download.call_count == 3
    assert send.call_count == 1
    assert send.call_args.args[0].endswith("/sendMessage")
    sent_text = send.call_args.kwargs["data"]["text"]
    assert "Новое &lt; объявление &amp; ремонт" in sent_text
    assert "<b>Контакты:</b>" in sent_text


def test_vk_send_photo_read_timeout_is_uncertain_without_fallback():
    photo_response = Mock(content=b"image-bytes", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    post = {
        "text": "Объявление",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/photo.jpg"}]}}
        ],
    }

    with (
        patch.object(server.requests, "get", return_value=photo_response),
        patch.object(
            server.requests,
            "post",
            side_effect=server.requests.ReadTimeout("photo send timed out"),
        ) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is None
    assert send.call_count == 1
    assert send.call_args_list[0].args[0].endswith("/sendPhoto")


def test_vk_send_media_group_connection_error_is_uncertain_without_fallback():
    photo_response = Mock(content=b"image-bytes", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    post = {
        "text": "Объявление",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/1.jpg"}]}},
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/2.jpg"}]}},
        ],
    }

    with (
        patch.object(server.requests, "get", return_value=photo_response),
        patch.object(
            server.requests,
            "post",
            side_effect=server.requests.ConnectionError("album send failed"),
        ) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is None
    assert send.call_count == 1
    assert send.call_args_list[0].args[0].endswith("/sendMediaGroup")


def test_vk_media_group_json_rejection_falls_back_to_text():
    photo_response = Mock(content=b"image-bytes", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    group_rejected = _telegram_response(ok=True)
    group_rejected.json.return_value = {"ok": False}
    text_response = _telegram_response()
    post = {
        "text": "Объявление",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/1.jpg"}]}},
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/2.jpg"}]}},
        ],
    }

    with (
        patch.object(server.requests, "get", return_value=photo_response),
        patch.object(server.requests, "post", side_effect=[group_rejected, text_response]) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is True
    assert send.call_count == 2
    assert send.call_args_list[0].args[0].endswith("/sendMediaGroup")
    assert send.call_args_list[1].args[0].endswith("/sendMessage")


def test_vk_media_http_json_contradiction_is_uncertain_without_text_fallback():
    photo_response = Mock(content=b"image-bytes", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    http_error = Mock(ok=False, status_code=500, text="server error")
    http_error.json.return_value = {"ok": True}
    post = {
        "text": "Объявление",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/photo.jpg"}]}}
        ],
    }

    with (
        patch.object(server.requests, "get", return_value=photo_response),
        patch.object(server.requests, "post", return_value=http_error) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is None
    send.assert_called_once()
    assert send.call_args.args[0].endswith("/sendPhoto")


def test_vk_failed_text_fallback_returns_delivery_failure():
    photo_response = Mock(content=b"image-bytes", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    media_error = _telegram_response(ok=False)
    text_error = _telegram_response(ok=False)
    post = {
        "text": "Объявление",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/photo.jpg"}]}}
        ],
    }

    with (
        patch.object(server.requests, "get", return_value=photo_response),
        patch.object(server.requests, "post", side_effect=[media_error, text_error]) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is False
    assert send.call_count == 2
    assert send.call_args_list[1].args[0].endswith("/sendMessage")


def test_vk_media_confirmed_rejection_falls_back_to_text_once():
    photo_response = Mock(content=b"image-bytes", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    rejected = _telegram_response(ok=False)
    text_accepted = _telegram_response()
    post = {
        "text": "Объявление",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/photo.jpg"}]}}
        ],
    }
    with (
        patch.object(server.requests, "get", return_value=photo_response),
        patch.object(server.requests, "post", side_effect=[rejected, text_accepted]) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is True
    assert send.call_count == 2
    assert send.call_args_list[1].args[0].endswith("/sendMessage")


def test_vk_successful_media_delivery_does_not_send_text_fallback():
    photo_response = Mock(content=b"image-bytes", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    post = {
        "text": "Объявление",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/photo.jpg"}]}}
        ],
    }
    with (
        patch.object(server.requests, "get", return_value=photo_response),
        patch.object(server.requests, "post", return_value=_telegram_response()) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is True
    send.assert_called_once()
    assert send.call_args.args[0].endswith("/sendPhoto")


@pytest.mark.parametrize(
    "error_type",
    [
        server.requests.ReadTimeout,
        server.requests.ConnectionError,
    ],
)
def test_vk_uncertain_media_result_sends_no_text_fallback(error_type):
    photo_response = Mock(content=b"image-bytes", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    post = {
        "text": "Объявление",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/photo.jpg"}]}}
        ],
    }
    with (
        patch.object(server.requests, "get", return_value=photo_response),
        patch.object(server.requests, "post", side_effect=error_type("network failed")) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is None
    send.assert_called_once()
    assert send.call_args.args[0].endswith("/sendPhoto")


def test_vk_connect_timeout_is_definitely_not_sent_and_allows_text_fallback():
    photo_response = Mock(content=b"image-bytes", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    text_accepted = _telegram_response()
    post = {
        "text": "Объявление",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/photo.jpg"}]}}
        ],
    }
    with (
        patch.object(server.requests, "get", return_value=photo_response),
        patch.object(
            server.requests,
            "post",
            side_effect=[server.requests.ConnectTimeout("connection not established"), text_accepted],
        ) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is True
    assert send.call_count == 2
    assert send.call_args_list[0].args[0].endswith("/sendPhoto")
    assert send.call_args_list[1].args[0].endswith("/sendMessage")


def test_youla_read_timeout_does_not_send_text_or_error_duplicate():
    message = {"chat": {"id": 701}, "text": YOULA_URL}
    photo_url = "https://cdn.example/photo.jpg"
    with (
        patch.object(server, "handle_vkdb_message", return_value=None),
        patch.object(server, "handle_vk_message", return_value=None),
        patch.object(server, "resolve_url", return_value=YOULA_URL),
        patch.object(server, "parse_youla", return_value={"photos": [photo_url], "state": {}}),
        patch.object(server, "find_phone_number", return_value=None),
        patch.object(server, "format_youla_text", return_value="<b>Объявление</b>"),
        patch.object(
            server.requests,
            "post",
            side_effect=server.requests.ReadTimeout("Telegram response timed out"),
        ) as send,
        patch.object(server, "send_prepare_message") as prepare,
        patch.object(server, "send_database_prepare_message") as database,
    ):
        response = server.app.test_client().post("/telegram", json={"message": message})

    assert response.status_code == 200
    send.assert_called_once()
    assert send.call_args.args[0].endswith("/sendPhoto")
    prepare.assert_not_called()
    database.assert_not_called()


def test_youla_connect_timeout_allows_one_safe_text_fallback():
    message = {"chat": {"id": 702}, "text": YOULA_URL}
    photo_url = "https://cdn.example/photo.jpg"
    accepted = _telegram_response()
    with (
        patch.object(server, "handle_vkdb_message", return_value=None),
        patch.object(server, "handle_vk_message", return_value=None),
        patch.object(server, "resolve_url", return_value=YOULA_URL),
        patch.object(server, "parse_youla", return_value={"photos": [photo_url], "state": {}}),
        patch.object(server, "find_phone_number", return_value=None),
        patch.object(server, "format_youla_text", return_value="<b>Объявление</b>"),
        patch.object(
            server.requests,
            "post",
            side_effect=[server.requests.ConnectTimeout("connection not established"), accepted],
        ) as send,
        patch.object(server, "send_prepare_message", return_value=Mock(ok=True)) as prepare,
        patch.object(server, "send_database_prepare_message", return_value=Mock(ok=True)) as database,
    ):
        response = server.app.test_client().post("/telegram", json={"message": message})

    assert response.status_code == 200
    assert send.call_count == 2
    assert send.call_args_list[0].args[0].endswith("/sendPhoto")
    assert send.call_args_list[1].args[0].endswith("/sendMessage")
    prepare.assert_called_once()
    database.assert_called_once()


def test_vk_wall_post_does_not_retry_after_confirmed_send_when_done_ack_is_lost(monkeypatch):
    monkeypatch.setattr(server, "VK_SECRET", "test-secret")
    outcomes = []
    _mock_vk_wall_event_claims(monkeypatch, [True, False], outcomes)

    def finish(platform, event_key, outcome):
        outcomes.append((platform, event_key, outcome))
        if outcome == "done":
            raise RuntimeError("database acknowledgement lost")
        return True

    monkeypatch.setattr(server, "finish_incoming_event", finish)
    event = {
        "type": "wall_post_new",
        "secret": "test-secret",
        "group_id": 77,
        "object": {"post_type": "post", "id": 997, "text": "Новое объявление"},
    }
    client = server.app.test_client()
    with patch.object(server, "send_to_tg", return_value=True) as send:
        first = client.post("/", json=event)
        retry = client.post("/", json=event)

    assert first.status_code == 200
    assert retry.status_code == 200
    assert outcomes == [
        ("vk", "wall_post_new:77:997", "done"),
    ]
    send.assert_called_once()


def test_vk_send_to_tg_quarantines_redirect_without_text_fallback():
    photo_response = Mock(content=b"image-bytes", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    redirect = Mock(ok=True, status_code=307)
    redirect.json.return_value = {"ok": True}
    post = {
        "text": "Объявление",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/photo.jpg"}]}}
        ],
    }

    with (
        patch.object(server.requests, "get", return_value=photo_response),
        patch.object(server.requests, "post", return_value=redirect) as send,
    ):
        delivered = server.send_to_tg(post)

    assert delivered is None
    assert send.call_count == 1
    assert send.call_args.kwargs["allow_redirects"] is False


def test_vk_send_to_tg_checks_claim_before_media_and_text_fallback():
    photo_response = Mock(content=b"image-bytes", headers={"Content-Type": "image/jpeg"})
    photo_response.raise_for_status.return_value = None
    media_rejected = _telegram_response(ok=False)
    text_accepted = _telegram_response()
    post = {
        "text": "Объявление",
        "attachments": [
            {"type": "photo", "photo": {"sizes": [{"url": "https://cdn.example/photo.jpg"}]}}
        ],
    }
    checks = []
    with (
        patch.object(server.requests, "get", return_value=photo_response),
        patch.object(server.requests, "post", side_effect=[media_rejected, text_accepted]) as send,
    ):
        delivered = server.send_to_tg(post, claim_check=lambda: checks.append("owned"))

    assert delivered is True
    assert checks == ["owned", "owned"]
    assert send.call_count == 2



def test_vk_wall_post_idempotency_key_is_scoped_by_group(monkeypatch):
    monkeypatch.setattr(server, "VK_SECRET", "test-secret")
    claimed_keys = []
    def claim(platform, event_key, group_id):
        claimed_keys.append((platform, event_key, group_id))
        return True
    monkeypatch.setattr(server, "claim_incoming_event", claim)
    monkeypatch.setattr(server, "ensure_incoming_event_claim", lambda *args: True)
    monkeypatch.setattr(server, "begin_incoming_event_sending", lambda *args: True)
    monkeypatch.setattr(server, "finish_incoming_event", lambda *args: True)
    event = {
        "type": "wall_post_new",
        "secret": "test-secret",
        "group_id": 77,
        "object": {"post_type": "post", "id": 998, "text": "Новое объявление"},
    }
    with patch.object(server, "send_to_tg", return_value=True) as send:
        first = server.app.test_client().post("/", json=event)
        event["group_id"] = 78
        second = server.app.test_client().post("/", json=event)

    assert first.status_code == 200
    assert second.status_code == 200
    assert claimed_keys == [
        ("vk", "wall_post_new:77:998", 77),
        ("vk", "wall_post_new:78:998", 78),
    ]
    assert send.call_count == 2

