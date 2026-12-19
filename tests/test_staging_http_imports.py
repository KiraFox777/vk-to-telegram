"""Verify staging WSGI import order without reaching live services."""
from pathlib import Path
import os
import subprocess
import sys
import unittest


REPO = Path(__file__).resolve().parents[1]
SCRIPT = r"""
import builtins, os, sys, threading
from pathlib import Path

def deny_network(event, args):
    if event.startswith("socket.") or event == "subprocess.Popen":
        raise RuntimeError("offline test")
sys.addaudithook(deny_network)
sys.path.insert(0, sys.argv[1])
staging = sys.argv[2] == "staging"
events = []
real_import = builtins.__import__
real_start = threading.Thread.start

def trace_import(name, globals=None, locals=None, fromlist=(), level=0):
    module = real_import(name, globals, locals, fromlist, level)
    if name == "netrc" and globals and globals.get("__name__") == "app":
        events.append("warm")
    return module

def trace_start(thread):
    if thread.name in {"staging-telegram-webhook-probe", "staging-dependency-probe"}:
        events.append(thread.name)
        return
    return real_start(thread)

builtins.__import__ = trace_import
threading.Thread.start = trace_start

import requests
original_prepare = requests.Session.prepare_request
env_defaults = (requests.Session().trust_env, requests.Session().verify)
import app
assert requests.Session.prepare_request is original_prepare
assert (requests.Session().trust_env, requests.Session().verify) == env_defaults == (True, True)
if staging:
    assert events == ["warm", "staging-telegram-webhook-probe", "staging-dependency-probe"], events
else:
    assert "warm" not in events, events

from unittest.mock import patch
from contextlib import ExitStack
from requests import Response
url = "https://www.avito.ru/item/123"
sent = []
def fake_send(session, prepared, **kwargs):
    sent.append((prepared, kwargs))
    response = Response()
    response.status_code = 200
    response._content = b'{"ok":true}'
    return response

with ExitStack() as stack:
    def mock(obj, name, value):
        stack.enter_context(patch.object(obj, name, value))
    mock(app, "telegram_webhook_secret_configured", lambda: True)
    mock(app, "verify_telegram_webhook_secret", lambda supplied: True)
    mock(app, "queue_enabled", lambda: True)
    mock(app, "team_auth_enabled", lambda: True)
    mock(app, "authorize_telegram_update", lambda body: {"id": 8, "role": "user", "is_active": True})
    mock(app, "handle_vkdb_message", lambda *args: None)
    mock(app, "handle_vk_message", lambda *args: None)
    mock(app, "resolve_url", lambda value: value)
    mock(app, "enqueue_for_user", lambda **kwargs: ("offline-job", True))
    mock(app, "get_previous_success", lambda url: None)
    mock(app, "format_previous_notice", lambda previous: "previous")
    mock(requests.Session, "send", fake_send)
    response = app.app.test_client().post("/telegram", json={
        "update_id": 7001,
        "message": {"message_id": 88, "text": url,
                    "from": {"id": 42}, "chat": {"id": 42, "type": "private"}},
    })
    assert response.status_code == 200
assert len(sent) == 2, len(sent)
for prepared, kwargs in sent:
    assert prepared.url == "https://api.telegram.org/botoffline-test/sendMessage"
    assert kwargs["verify"] is True
    assert kwargs["proxies"]["https"] == "http://offline-proxy.invalid:3128"
"""


class StagingHTTPImportsTest(unittest.TestCase):
    def _check(self, mode, service_id):
        inherited = {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "USERPROFILE"}
        env = {k: v for k, v in os.environ.items() if k.upper() in inherited}
        env.update(
            RENDER="true", RENDER_SERVICE_ID=service_id, TG_BOT_TOKEN="offline-test",
            TEAM_BOT_QUEUE_ENABLED="true", TEAM_BOT_AUTH_ENABLED="true",
            NETRC=str(REPO / "__unused_offline_test_netrc__"),
            HTTPS_PROXY="http://offline-proxy.invalid:3128",
        )
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", SCRIPT, str(REPO), mode],
            cwd=REPO, env=env, text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_acceptance_staging_warms_netrc_before_probes(self):
        self._check("staging", "srv-dcc5cr6q1p3s738efk3g")

    def test_production_does_not_eagerly_import_netrc(self):
        self._check("production", "srv-d90ja4btqb8s73ft58a0")


if __name__ == "__main__":
    unittest.main()
