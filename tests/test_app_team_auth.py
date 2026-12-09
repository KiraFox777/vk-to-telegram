import pytest

import app as app_module
from team_access import NotAuthorized


def _private_message_update():
    return {
        "message": {
            "from": {"id": 123456},
            "chat": {"id": 123456, "type": "private"},
            "text": "https://www.avito.ru/item/123",
        }
    }


def test_telegram_webhook_stops_unauthorized_update_before_workflows(monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test_webhook_secret_2026")
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)

    def deny(_update):
        raise NotAuthorized("not allowlisted")

    monkeypatch.setattr(app_module, "authorize_telegram_update", deny)
    monkeypatch.setattr(
        app_module, "handle_vkdb_message",
        lambda *args: pytest.fail("workflow handler must not run"),
    )
    monkeypatch.setattr(
        app_module, "handle_vk_message",
        lambda *args: pytest.fail("workflow handler must not run"),
    )
    monkeypatch.setattr(
        app_module, "resolve_url",
        lambda *args: pytest.fail("URL resolver must not run"),
    )

    response = app_module.app.test_client().post(
        "/telegram", json=_private_message_update(),
        headers={"X-Telegram-Bot-Api-Secret-Token": "test_webhook_secret_2026"},
    )

    assert response.status_code == 200
    assert response.get_json() == {"ok": True}


def test_telegram_webhook_fails_closed_when_authorization_backend_is_unavailable(monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test_webhook_secret_2026")
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)

    def unavailable(_update):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(app_module, "authorize_telegram_update", unavailable)
    monkeypatch.setattr(
        app_module, "handle_vkdb_message",
        lambda *args: pytest.fail("workflow handler must not run"),
    )

    response = app_module.app.test_client().post(
        "/telegram", json=_private_message_update(),
        headers={"X-Telegram-Bot-Api-Secret-Token": "test_webhook_secret_2026"},
    )

    assert response.status_code == 503
    assert response.get_json()["error"] == "authorization_unavailable"

def test_telegram_webhook_does_not_log_private_message_payload(monkeypatch, caplog):
    import logging

    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET", raising=False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: False)
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app_module, "handle_vk_message", lambda *args: None)
    monkeypatch.setattr(app_module.requests, "post", lambda *args, **kwargs: None)

    private_marker = "PRIVATE_TELEGRAM_MESSAGE_MUST_NOT_APPEAR_IN_LOGS"
    update = {
        "update_id": 987654321,
        "message": {
            "message_id": 12345,
            "from": {"id": 456789},
            "chat": {"id": 456789, "type": "private"},
            "text": private_marker,
        },
    }

    with caplog.at_level(logging.INFO):
        response = app_module.app.test_client().post("/telegram", json=update)

    assert response.status_code == 200
    assert "TELEGRAM_UPDATE_RECEIVED type=message message_present=True" in caplog.text
    assert private_marker not in caplog.text
    assert "987654321" not in caplog.text
    assert "456789" not in caplog.text


def test_telegram_webhook_rejects_spoofed_update_without_secret_header(monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test_webhook_secret_2026")
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(
        app_module, "authorize_telegram_update",
        lambda *_: pytest.fail("spoofed webhook must be rejected before identity lookup"),
    )
    response = app_module.app.test_client().post(
        "/telegram", json=_private_message_update()
    )
    assert response.status_code == 401
    assert response.get_json()["error"] == "webhook_authentication_failed"


def test_telegram_webhook_team_mode_fails_closed_without_secret_configuration(monkeypatch):
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET", raising=False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(
        app_module, "authorize_telegram_update",
        lambda *_: pytest.fail("identity lookup must not run without webhook secret config"),
    )
    response = app_module.app.test_client().post(
        "/telegram", json=_private_message_update()
    )
    assert response.status_code == 503
    assert response.get_json()["error"] == "telegram_webhook_secret_not_configured"




def test_youla_acceptance_ack_is_sent_before_server_side_processing(monkeypatch):
    calls = []

    def post(endpoint, **kwargs):
        calls.append((endpoint, kwargs))
        return True, object()

    monkeypatch.setattr(app_module, "_telegram_post_state", post)
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "test-token")

    state = app_module._send_youla_acceptance_ack(123456)

    assert state is True
    assert len(calls) == 1
    endpoint, kwargs = calls[0]
    assert endpoint.endswith("/sendMessage")
    assert kwargs["json"] == {
        "chat_id": 123456,
        "text": "Ссылку Youla принял. Готовлю объявление…",
    }
    assert kwargs["timeout"] == 20


def test_youla_acceptance_ack_does_not_retry_uncertain_telegram_send(monkeypatch):
    calls = []

    def post(endpoint, **kwargs):
        calls.append((endpoint, kwargs))
        return None, None

    monkeypatch.setattr(app_module, "_telegram_post_state", post)
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "test-token")

    state = app_module._send_youla_acceptance_ack(123456)

    assert state is None
    assert len(calls) == 1


def test_staging_bot_identity_diagnostic_does_not_change_webhook(monkeypatch, capsys):
    from types import SimpleNamespace

    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", "true")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_DIAGNOSTICS_ONLY", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-isolated-test")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SERVICE_ID", "srv-isolated-test")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_URL", "https://kiraf-add-object-acceptance-fra.onrender.com/telegram")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_BOT_USERNAME", "KiraF_StagingBot")
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "diagnostic_secret")
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "diagnostic-token")

    get_calls = []
    post_calls = []

    def fake_get(url, **kwargs):
        get_calls.append(url)
        return SimpleNamespace(
            ok=True, status_code=200,
            json=lambda: {"ok": True, "result": {"username": "KiraF_AcceptanceBot"}},
        )

    def fake_post(url, **kwargs):
        post_calls.append(url)
        return SimpleNamespace(ok=True, status_code=200, json=lambda: {"ok": True})

    monkeypatch.setattr(app_module.requests, "get", fake_get)
    monkeypatch.setattr(app_module.requests, "post", fake_post)

    assert app_module._configure_frankfurt_staging_telegram_webhook() is False
    assert len(get_calls) == 1 and get_calls[0].endswith("/getMe")
    assert post_calls == []
    output = capsys.readouterr().out
    assert "actual_username=@KiraF_AcceptanceBot" in output
    assert "expected_username=@KiraF_StagingBot" in output
    assert "webhook_unchanged=true" in output
    assert "diagnostic-token" not in output
    assert "diagnostic_secret" not in output


def test_frankfurt_staging_webhook_setup_sets_and_verifies_only_staging_bot(monkeypatch, capsys):
    from types import SimpleNamespace

    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dc7loojm8hqs738499bg")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SERVICE_ID", "srv-dc7loojm8hqs738499bg")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_URL", "https://vk-to-telegram-test-fra.onrender.com/telegram")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_BOT_USERNAME", "KiraF_StagingBot")
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "staging_secret_123")
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "staging-bot-token")

    get_calls = []
    post_calls = []

    def fake_get(url, **kwargs):
        get_calls.append(url)
        if url.endswith("/getMe"):
            return SimpleNamespace(
                ok=True,
                status_code=200,
                json=lambda: {"ok": True, "result": {"username": "KiraF_StagingBot"}},
            )
        return SimpleNamespace(
            ok=True,
            status_code=200,
            json=lambda: {
                "ok": True,
                "result": {"url": "https://vk-to-telegram-test-fra.onrender.com/telegram"},
            },
        )

    def fake_post(url, **kwargs):
        post_calls.append((url, kwargs))
        return SimpleNamespace(ok=True, status_code=200, json=lambda: {"ok": True, "result": True})

    monkeypatch.setattr(app_module.requests, "get", fake_get)
    monkeypatch.setattr(app_module.requests, "post", fake_post)

    assert app_module._configure_frankfurt_staging_telegram_webhook() is True
    assert get_calls[0].endswith("/getMe")
    assert get_calls[1].endswith("/getWebhookInfo")
    assert len(post_calls) == 1
    assert post_calls[0][0].endswith("/setWebhook")
    assert post_calls[0][1]["data"] == {
        "url": "https://vk-to-telegram-test-fra.onrender.com/telegram",
        "secret_token": "staging_secret_123",
        "drop_pending_updates": "false",
    }
    output = capsys.readouterr().out
    assert "STAGING_TELEGRAM_WEBHOOK_SETUP success" in output
    assert "staging_secret_123" not in output
    assert "staging-bot-token" not in output


def test_frankfurt_staging_webhook_setup_refuses_other_render_service(monkeypatch):
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dbv15mgm7kps739u5lh0")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SERVICE_ID", "srv-dc7loojm8hqs738499bg")
    monkeypatch.setattr(
        app_module.requests, "get",
        lambda *args, **kwargs: pytest.fail("must not call Telegram API outside Frankfurt"),
    )
    monkeypatch.setattr(
        app_module.requests, "post",
        lambda *args, **kwargs: pytest.fail("must not change webhook outside Frankfurt"),
    )

    assert app_module._configure_frankfurt_staging_telegram_webhook() is False


def test_frankfurt_staging_webhook_setup_refuses_wrong_bot_identity(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dc7loojm8hqs738499bg")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SERVICE_ID", "srv-dc7loojm8hqs738499bg")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_URL", "https://vk-to-telegram-test-fra.onrender.com/telegram")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_BOT_USERNAME", "KiraF_StagingBot")
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "staging_secret_123")
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "unexpected-bot-token")
    monkeypatch.setattr(
        app_module.requests, "get",
        lambda *args, **kwargs: SimpleNamespace(
            ok=True, status_code=200,
            json=lambda: {"ok": True, "result": {"username": "ProductionBot"}},
        ),
    )
    monkeypatch.setattr(
        app_module.requests, "post",
        lambda *args, **kwargs: pytest.fail("must not set webhook for an unexpected bot"),
    )

    assert app_module._configure_frankfurt_staging_telegram_webhook() is False


def test_telegram_update_type_classifies_callback_and_unknown_payloads():
    assert app_module._telegram_update_type({"callback_query": {"id": "x"}}) == "callback_query"
    assert app_module._telegram_update_type({"message": {"text": "private"}}) == "message"
    assert app_module._telegram_update_type({"type": "custom_update"}) == "custom_update"
    assert app_module._telegram_update_type({"update_id": 123}) == "unknown"
    assert app_module._telegram_update_type(None) == "invalid"


def test_staging_webhook_setup_rejects_non_render_target(monkeypatch):
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-isolated-test")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SERVICE_ID", "srv-isolated-test")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_URL", "https://example.com/telegram")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_BOT_USERNAME", "KiraF_TestBot")
    monkeypatch.setattr(
        app_module.requests, "get",
        lambda *args, **kwargs: pytest.fail("invalid target must be rejected before Telegram API calls"),
    )
    monkeypatch.setattr(
        app_module.requests, "post",
        lambda *args, **kwargs: pytest.fail("invalid target must never change a webhook"),
    )
    assert app_module._configure_frankfurt_staging_telegram_webhook() is False


def test_staging_webhook_setup_requires_exact_configured_service_id(monkeypatch):
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-another-service")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SERVICE_ID", "srv-isolated-test")
    monkeypatch.setattr(
        app_module.requests, "get",
        lambda *args, **kwargs: pytest.fail("service mismatch must be rejected before Telegram API calls"),
    )
    assert app_module._configure_frankfurt_staging_telegram_webhook() is False


def test_isolated_staging_webhook_setup_uses_explicit_service_bot_and_url(monkeypatch, capsys):
    from types import SimpleNamespace

    target_url = "https://kiraf-add-object-acceptance-fra.onrender.com/telegram"
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-isolated-test")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SERVICE_ID", "srv-isolated-test")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_URL", target_url)
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_BOT_USERNAME", "KiraF_AcceptanceBot")
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "isolated_secret_123")
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "isolated-test-token")

    get_calls = []
    post_calls = []

    def fake_get(url, **kwargs):
        get_calls.append(url)
        if url.endswith("/getMe"):
            return SimpleNamespace(
                ok=True, status_code=200,
                json=lambda: {"ok": True, "result": {"username": "KiraF_AcceptanceBot"}},
            )
        return SimpleNamespace(
            ok=True, status_code=200,
            json=lambda: {"ok": True, "result": {"url": target_url}},
        )

    def fake_post(url, **kwargs):
        post_calls.append((url, kwargs))
        return SimpleNamespace(
            ok=True, status_code=200,
            json=lambda: {"ok": True, "result": True},
        )

    monkeypatch.setattr(app_module.requests, "get", fake_get)
    monkeypatch.setattr(app_module.requests, "post", fake_post)

    assert app_module._configure_frankfurt_staging_telegram_webhook() is True
    assert len(get_calls) == 2
    assert len(post_calls) == 1
    assert post_calls[0][1]["data"] == {
        "url": target_url,
        "secret_token": "isolated_secret_123",
        "drop_pending_updates": "false",
    }
    output = capsys.readouterr().out
    assert "bot=@KiraF_AcceptanceBot" in output
    assert "kiraf-add-object-acceptance-fra.onrender.com" in output
    assert "isolated_secret_123" not in output
    assert "isolated-test-token" not in output
