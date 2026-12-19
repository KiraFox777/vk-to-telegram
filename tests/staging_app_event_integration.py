"""Staging Flask webhook integration using real PostgreSQL event claims.

External parsers and Telegram/VK delivery are stubbed: this exercises the app
routes plus real claim/heartbeat/finish persistence without live side effects.
"""
from uuid import uuid4

import database
import app as app_module
import team_events


class _TelegramResponse:
    ok = True
    status_code = 200
    text = "stubbed delivery"

    @staticmethod
    def json():
        return {"ok": True}


def _cleanup_event(platform, event_key):
    token = team_events._claim_tokens.get((platform, event_key))
    if token:
        team_events._stop_heartbeat(platform, event_key, token)
    with database.connect() as connection:
        with connection.transaction():
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM incoming_events WHERE platform = %s AND event_key = %s",
                    (platform, event_key),
                )


def _read_outcome(platform, event_key):
    with database.connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT outcome FROM incoming_events WHERE platform = %s AND event_key = %s",
                (platform, event_key),
            )
            row = cursor.fetchone()
    return row[0] if row else None


def test_telegram_webhook_uses_real_staging_claim_and_ignores_duplicate(monkeypatch):
    event_key = f"staging-app-telegram-{uuid4()}"
    sender_id = 900000101
    user = {"id": 801, "role": "user", "is_active": True}
    parsed = []
    deliveries = []

    monkeypatch.setattr(app_module, "queue_enabled", lambda: True)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_telegram_update", lambda update: user)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/staging-test")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: None)
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "")
    monkeypatch.setattr(app_module, "record_successful_processing", lambda url: None)
    monkeypatch.setattr(app_module, "handle_vkdb_message", lambda *args: None)
    monkeypatch.setattr(app_module, "handle_vk_message", lambda *args: None)
    monkeypatch.setattr(
        app_module,
        "_prepare_youla_listing",
        lambda url: parsed.append(url) or ({"photos": [], "state": {}}, "STAGING-TEST-RESULT", None),
    )
    monkeypatch.setattr(
        app_module.requests,
        "post",
        lambda url, **kwargs: deliveries.append((url, kwargs)) or _TelegramResponse(),
    )
    monkeypatch.setattr(app_module, "send_prepare_message", lambda *args: _TelegramResponse())
    monkeypatch.setattr(app_module, "send_database_prepare_message", lambda *args: _TelegramResponse())
    monkeypatch.setattr(app_module, "send_listing_control_card", lambda *args: {"draft_id": "draft"})

    update = {
        "update_id": event_key,
        "message": {
            "message_id": 900001,
            "from": {"id": sender_id},
            "chat": {"id": sender_id, "type": "private"},
            "text": "https://youla.ru/item/staging-test",
        },
    }

    try:
        client = app_module.app.test_client()
        first = client.post("/telegram", json=update)
        assert first.status_code == 200
        assert first.get_json() == {"ok": True}
        assert _read_outcome("telegram", event_key) == "done"
        assert parsed == ["https://youla.ru/item/staging-test"]
        assert len(deliveries) == 1
        assert deliveries[0][1]["json"]["text"] == "STAGING-TEST-RESULT"

        second = client.post("/telegram", json=update)
        assert second.status_code == 200
        assert second.get_json() == {"ok": True}
        assert parsed == ["https://youla.ru/item/staging-test"]
        assert len(deliveries) == 1
    finally:
        _cleanup_event("telegram", event_key)


def test_vk_webhook_uses_real_staging_claim_and_ignores_duplicate(monkeypatch):
    event_key = f"staging-app-vk-{uuid4()}"
    sender_id = 900000102
    actor = {"id": 802, "role": "user", "is_active": True}
    parsed = []
    deliveries = []
    claim_checks = []

    monkeypatch.setattr(app_module, "VK_SECRET", "staging-test-secret")
    monkeypatch.setattr(app_module, "queue_enabled", lambda: False)
    monkeypatch.setattr(app_module, "team_auth_enabled", lambda: True)
    monkeypatch.setattr(app_module, "authorize_vk_update", lambda update: actor)
    monkeypatch.setattr(app_module, "resolve_url", lambda url: "https://youla.ru/item/staging-test")
    monkeypatch.setattr(app_module, "get_previous_success", lambda url: None)
    monkeypatch.setattr(app_module, "format_previous_notice", lambda previous: "")
    monkeypatch.setattr(app_module, "record_successful_processing", lambda url: None)
    monkeypatch.setattr(
        app_module,
        "_prepare_youla_listing",
        lambda url: parsed.append(url) or ({"photos": [], "title": "Staging"}, "STAGING-TEST-RESULT", None),
    )

    def fake_send_youla_to_vk(*args, claim_check):
        assert callable(claim_check)
        claim_check()
        claim_checks.append(True)
        deliveries.append(args)

    monkeypatch.setattr(app_module, "_send_youla_to_vk", fake_send_youla_to_vk)

    update = {
        "type": "message_new",
        "secret": "staging-test-secret",
        "event_id": event_key,
        "object": {
            "message": {
                "from_id": sender_id,
                "peer_id": sender_id,
                "id": 900002,
                "text": "Посмотри https://youla.ru/item/staging-test",
            }
        },
    }

    try:
        client = app_module.app.test_client()
        first = client.post("/", json=update)
        assert first.status_code == 200
        assert first.get_data(as_text=True) == "ok"
        assert _read_outcome("vk", event_key) == "done"
        assert parsed == ["https://youla.ru/item/staging-test"]
        assert len(deliveries) == 1
        assert claim_checks == [True]

        second = client.post("/", json=update)
        assert second.status_code == 200
        assert second.get_data(as_text=True) == "ok"
        assert parsed == ["https://youla.ru/item/staging-test"]
        assert len(deliveries) == 1
        assert claim_checks == [True]
    finally:
        _cleanup_event("vk", event_key)
