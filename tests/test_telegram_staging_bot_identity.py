from types import SimpleNamespace

import pytest

import app as app_module


class FakeResponse:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code
        self.ok = 200 <= status_code < 400

    def json(self):
        return self._body


class ImmediateThread:
    def __init__(self, *, target, **kwargs):
        self.target = target

    def start(self):
        self.target()


def _identity(username="KiraF_StagingBot", is_bot=True):
    return {"ok": True, "result": {"username": username, "is_bot": is_bot}}


@pytest.mark.parametrize("service_id", ["srv-dc7loojm8hqs738499bg", "srv-dcc5cr6q1p3s738efk3g"])
def test_startup_probe_checks_staging_bot_identity_without_changing_webhook(monkeypatch, capsys, service_id):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", service_id)
    monkeypatch.delenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", raising=False)
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "staging-token")
    monkeypatch.setattr(app_module.threading, "Thread", ImmediateThread)

    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith("/getMe"):
            return FakeResponse(_identity())
        return FakeResponse({"ok": True, "result": {"url": "https://vk-to-telegram-test-fra.onrender.com/telegram"}})

    monkeypatch.setattr(app_module.requests, "get", fake_get)
    monkeypatch.setattr(
        app_module.requests, "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("webhook must not be changed")),
    )

    app_module._start_staging_telegram_webhook_probe()

    assert [url.rsplit("/", 1)[-1] for url, _ in calls] == ["getMe", "getWebhookInfo"]
    assert all(kwargs["allow_redirects"] is False for _, kwargs in calls)
    output = capsys.readouterr().out
    assert "bot_identity=verified username=@KiraF_StagingBot" in output
    assert "staging-token" not in output


@pytest.mark.parametrize("service_id", ["srv-dc7loojm8hqs738499bg", "srv-dcc5cr6q1p3s738efk3g"])
@pytest.mark.parametrize(("username", "is_bot"), [("ProductionBot", True), ("KiraF_StagingBot", False)])
def test_startup_probe_stops_on_wrong_staging_bot_identity(monkeypatch, capsys, username, is_bot, service_id):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", service_id)
    monkeypatch.delenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", raising=False)
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "wrong-token")
    monkeypatch.setattr(app_module.threading, "Thread", ImmediateThread)

    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse(_identity(username=username, is_bot=is_bot))

    monkeypatch.setattr(app_module.requests, "get", fake_get)

    app_module._start_staging_telegram_webhook_probe()

    assert len(calls) == 1
    assert calls[0][0].endswith("/getMe")
    assert calls[0][1]["allow_redirects"] is False
    output = capsys.readouterr().out
    assert "bot_identity=mismatch" in output
    assert "wrong-token" not in output


def test_webhook_setup_rejects_redirect_or_non_staging_identity(monkeypatch):
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dcc5cr6q1p3s738efk3g")
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test-secret")
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "staging-token")

    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse(_identity(), status_code=302)

    monkeypatch.setattr(app_module.requests, "get", fake_get)
    monkeypatch.setattr(
        app_module.requests, "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("redirected getMe must not set webhook")),
    )

    assert app_module._configure_frankfurt_staging_telegram_webhook() is False
    assert len(calls) == 1
    assert calls[0][1]["allow_redirects"] is False


def test_production_probe_does_not_apply_staging_bot_username(monkeypatch, capsys):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-d90ja4btqb8s73ft58a0")
    monkeypatch.delenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", raising=False)
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "production-token")
    monkeypatch.setattr(app_module.threading, "Thread", ImmediateThread)

    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse({"ok": True, "result": {"url": "https://production.example/telegram"}})

    monkeypatch.setattr(app_module.requests, "get", fake_get)

    app_module._start_staging_telegram_webhook_probe()

    assert len(calls) == 1
    assert calls[0][0].endswith("/getWebhookInfo")
    assert calls[0][1]["allow_redirects"] is False
    output = capsys.readouterr().out
    assert "bot_identity=mismatch" not in output
    assert "production-token" not in output


def test_test_fra_service_cannot_mutate_acceptance_webhook(monkeypatch):
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dc7loojm8hqs738499bg")
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test-secret")
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "staging-token")

    def unexpected_request(*args, **kwargs):
        raise AssertionError("acceptance service must not mutate webhook through the test-FRA setup path")

    monkeypatch.setattr(app_module.requests, "get", unexpected_request)
    monkeypatch.setattr(app_module.requests, "post", unexpected_request)

    assert app_module._configure_frankfurt_staging_telegram_webhook() is False


def test_webhook_setup_respects_diagnostics_only_mode(monkeypatch):
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", "true")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_DIAGNOSTICS_ONLY", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dcc5cr6q1p3s738efk3g")
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test-secret")
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "staging-token")

    def unexpected_request(*args, **kwargs):
        raise AssertionError("diagnostics-only mode must not call Telegram mutation APIs")

    monkeypatch.setattr(app_module.requests, "get", unexpected_request)
    monkeypatch.setattr(app_module.requests, "post", unexpected_request)

    assert app_module._configure_frankfurt_staging_telegram_webhook() is False


def test_webhook_setup_ignores_legacy_target_and_service_overrides(monkeypatch):
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", "true")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_DIAGNOSTICS_ONLY", "false")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dcc5cr6q1p3s738efk3g")
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_SERVICE_ID", "srv-dc7loojm8hqs738499bg")
    monkeypatch.setenv(
        "STAGING_TELEGRAM_WEBHOOK_URL",
        "https://vk-to-telegram-test-fra.onrender.com/telegram",
    )
    monkeypatch.setenv("STAGING_TELEGRAM_WEBHOOK_BOT_USERNAME", "ProductionBot")
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test-secret")
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "staging-token")

    expected_target = "https://kiraf-add-object-acceptance-fra.onrender.com/telegram"
    calls = []

    def fake_get(url, **kwargs):
        calls.append(("get", url, kwargs))
        if url.endswith("/getMe"):
            return FakeResponse(_identity())
        return FakeResponse({"ok": True, "result": {"url": expected_target}})

    def fake_post(url, **kwargs):
        calls.append(("post", url, kwargs))
        return FakeResponse({"ok": True})

    monkeypatch.setattr(app_module.requests, "get", fake_get)
    monkeypatch.setattr(app_module.requests, "post", fake_post)

    assert app_module._configure_frankfurt_staging_telegram_webhook() is True
    set_webhook = next(call for call in calls if call[0] == "post")
    assert set_webhook[1].endswith("/setWebhook")
    assert set_webhook[2]["data"]["url"] == expected_target
    assert set_webhook[2]["data"]["secret_token"] == "test-secret"
    assert set_webhook[2]["allow_redirects"] is False

def test_embedded_media_executor_is_opt_in_and_acceptance_only(monkeypatch):
    import media_sync_executor

    starts = []
    monkeypatch.setattr(
        media_sync_executor, "start_background_thread",
        lambda **kwargs: starts.append(kwargs) or SimpleNamespace(is_alive=lambda: True),
    )
    monkeypatch.setattr(app_module, "_MEDIA_SYNC_EXECUTOR_HANDLE", None)
    monkeypatch.delenv("MEDIA_SYNC_EXECUTOR_ENABLED", raising=False)
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dcc5cr6q1p3s738efk3g")
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test-secret")
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "staging-token")
    assert app_module._start_staging_media_executor() is None
    assert starts == []

    monkeypatch.setenv("MEDIA_SYNC_EXECUTOR_ENABLED", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dc7loojm8hqs738499bg")
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test-secret")
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "staging-token")

    assert app_module._start_staging_media_executor() is None
    assert starts == []

    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dcc5cr6q1p3s738efk3g")
    assert app_module._start_staging_media_executor() is None
    assert starts == []


def test_embedded_media_executor_requires_database_and_cloudru_preflight(monkeypatch):
    import media_sync_executor
    import media_storage
    import worker_config

    starts = []
    monkeypatch.setattr(
        media_sync_executor, "start_background_thread",
        lambda **kwargs: starts.append(kwargs) or SimpleNamespace(is_alive=lambda: True),
    )
    monkeypatch.setattr(worker_config, "resolve_database_environment", lambda: "staging")
    monkeypatch.setattr(worker_config, "validate_staging_database_url", lambda value: None)
    monkeypatch.setattr(media_storage, "create_cloudru_s3_client", lambda: object())
    monkeypatch.setattr(media_storage, "cloudru_bucket_name", lambda: "private-bucket")
    monkeypatch.setattr(app_module, "_MEDIA_SYNC_EXECUTOR_HANDLE", None)
    monkeypatch.setenv("MEDIA_SYNC_EXECUTOR_ENABLED", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dcc5cr6q1p3s738efk3g")
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "test-secret")
    monkeypatch.setenv("DATABASE_URL", "postgresql://staging.example/defaultdb")
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "staging-token")

    handle = app_module._start_staging_media_executor()

    assert handle is not None
    assert starts == [{
        "worker_id_prefix": "frankfurt-media-sync",
        "limit": 10,
        "poll_interval": 2.0,
    }]


def test_startup_probe_starts_media_executor_only_after_staging_identity_verifies(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dcc5cr6q1p3s738efk3g")
    monkeypatch.delenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", raising=False)
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "staging-token")
    monkeypatch.setattr(app_module.threading, "Thread", ImmediateThread)
    starts = []
    monkeypatch.setattr(
        app_module, "_start_staging_media_executor",
        lambda: starts.append("started"),
    )
    monkeypatch.setattr(
        app_module.requests, "get",
        lambda url, **kwargs: FakeResponse(
            _identity(username="WrongBot") if url.endswith("/getMe")
            else {"ok": True, "result": {"url": ""}}
        ),
    )

    app_module._start_staging_telegram_webhook_probe()
    assert starts == []

    expected_owner_url = "https://kiraf-add-object-acceptance-fra.onrender.com/telegram"
    monkeypatch.setattr(
        app_module.requests, "get",
        lambda url, **kwargs: FakeResponse(
            _identity() if url.endswith("/getMe")
            else {"ok": True, "result": {"url": expected_owner_url}}
        ),
    )
    app_module._start_staging_telegram_webhook_probe()
    assert starts == ["started"]



def test_startup_probe_does_not_start_media_executor_for_foreign_webhook_target(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dcc5cr6q1p3s738efk3g")
    monkeypatch.delenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", raising=False)
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "staging-token")
    monkeypatch.setattr(app_module.threading, "Thread", ImmediateThread)
    starts = []
    monkeypatch.setattr(
        app_module, "_start_staging_media_executor",
        lambda: starts.append("started"),
    )
    monkeypatch.setattr(
        app_module.requests, "get",
        lambda url, **kwargs: FakeResponse(
            _identity() if url.endswith("/getMe")
            else {"ok": True, "result": {
                "url": "https://vk-to-telegram-test-fra.onrender.com/telegram",
            }}
        ),
    )

    app_module._start_staging_telegram_webhook_probe()

    assert starts == []


def test_startup_probe_does_not_start_executor_when_webhook_info_is_not_ok(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("TEAM_BOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dcc5cr6q1p3s738efk3g")
    monkeypatch.delenv("STAGING_TELEGRAM_WEBHOOK_SET_ON_START", raising=False)
    monkeypatch.setattr(app_module, "TG_BOT_TOKEN", "staging-token")
    monkeypatch.setattr(app_module.threading, "Thread", ImmediateThread)
    starts = []
    monkeypatch.setattr(
        app_module, "_start_staging_media_executor",
        lambda: starts.append("started"),
    )
    expected_owner_url = "https://kiraf-add-object-acceptance-fra.onrender.com/telegram"
    monkeypatch.setattr(
        app_module.requests, "get",
        lambda url, **kwargs: FakeResponse(
            _identity() if url.endswith("/getMe")
            else {"ok": False, "result": {"url": expected_owner_url}}
        ),
    )

    app_module._start_staging_telegram_webhook_probe()

    assert starts == []



def test_embedded_media_executor_shutdown_stops_and_joins_handle(monkeypatch, capsys):
    calls = []

    class FakeHandle:
        def stop(self):
            calls.append("stop")

        def join(self, timeout=None):
            calls.append(("join", timeout))
            return True

    handle = FakeHandle()
    monkeypatch.setattr(app_module, "_MEDIA_SYNC_EXECUTOR_HANDLE", handle)

    assert app_module._stop_staging_media_executor(timeout=3.0) is True
    assert calls == ["stop", ("join", 3.0)]
    assert app_module._MEDIA_SYNC_EXECUTOR_HANDLE is None
    assert "MEDIA_SYNC_EXECUTOR stopped" in capsys.readouterr().out


def test_embedded_media_executor_shutdown_reports_timeout_without_clearing_handle(monkeypatch, capsys):
    class FakeHandle:
        def stop(self):
            pass

        def join(self, timeout=None):
            return False

    handle = FakeHandle()
    monkeypatch.setattr(app_module, "_MEDIA_SYNC_EXECUTOR_HANDLE", handle)

    assert app_module._stop_staging_media_executor(timeout=0.01) is False
    assert app_module._MEDIA_SYNC_EXECUTOR_HANDLE is handle
    assert "MEDIA_SYNC_EXECUTOR shutdown_timeout" in capsys.readouterr().out



def test_gunicorn_worker_exit_uses_app_executor_shutdown_without_signal_override(monkeypatch):
    import runpy
    from pathlib import Path

    calls = []
    monkeypatch.setattr(
        app_module,
        "_stop_staging_media_executor",
        lambda *, timeout: calls.append(timeout) or False,
    )
    config_path = Path(__file__).resolve().parents[1] / "gunicorn.conf.py"
    config = runpy.run_path(str(config_path))

    server = object()
    worker = object()
    config["worker_exit"](server, worker)

    assert calls == [10.0]
