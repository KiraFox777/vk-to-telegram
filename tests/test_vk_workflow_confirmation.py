import threading

import pytest

import vk_workflow


def test_workflow_telegram_sender_disables_redirects_by_default(monkeypatch):
    calls = []

    class Response:
        status_code = 200
        ok = True

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr(vk_workflow.requests, "post", fake_post)
    vk_workflow._send_message("test-token", 123, "test")

    assert len(calls) == 1
    assert calls[0][1]["allow_redirects"] is False


class TelegramResponse:
    ok = True

    def json(self):
        return {"ok": True}


@pytest.fixture(autouse=True)
def isolate_drafts(monkeypatch):
    monkeypatch.setattr(vk_workflow, "_DRAFTS", {})
    monkeypatch.setattr(vk_workflow, "_PENDING_EDITS", {})


@pytest.fixture
def sent_messages(monkeypatch):
    messages = []

    def send_message(token, chat_id, text, keyboard=None):
        assert not vk_workflow._DRAFT_LOCK._is_owned()
        messages.append({
            "token": token,
            "chat_id": str(chat_id),
            "text": text,
            "keyboard": keyboard,
        })
        return TelegramResponse()

    monkeypatch.setattr(vk_workflow, "_send_message", send_message)
    return messages


def _callback(data, chat_id="42"):
    return {"data": data, "message": {"chat": {"id": chat_id}}}


def _new_draft():
    return vk_workflow.create_draft("42", {
        "title": "Однокомнатная квартира",
        "district": "Центр",
        "street": "Тестовая улица",
        "rooms": "1",
        "price": "50000",
        "photos": ["ZmFrZS1waG90bw=="],
    })


def _draft_snapshot(draft_id):
    acquired = vk_workflow._DRAFT_LOCK.acquire(timeout=1)
    assert acquired, "draft lock remained held across a network request"
    try:
        return vk_workflow._DRAFTS[draft_id].copy()
    finally:
        vk_workflow._DRAFT_LOCK.release()


def _preview(vk_workflow_module, sent_messages, draft_id):
    response = vk_workflow_module.handle_vk_callback(
        _callback(f"vk|preview|{draft_id}"), "test-token"
    )
    assert response.ok
    keyboard = sent_messages[-1]["keyboard"]
    confirmation_data = keyboard[1][0]["callback_data"]
    assert len(confirmation_data.encode("utf-8")) <= 64
    return confirmation_data.rsplit("|", 1)[1]


def test_initial_vk_action_requires_preview_before_confirmation(
    sent_messages, monkeypatch
):
    vk_workflow.send_prepare_message(
        "test-token", "42", {"title": "Однокомнатная квартира"}
    )
    initial_actions = [
        button["callback_data"]
        for row in sent_messages[-1]["keyboard"]
        for button in row
    ]
    preview_action = next(action for action in initial_actions if "|preview|" in action)
    draft_id = preview_action.rsplit("|", 1)[1]
    assert f"vk|preview|{draft_id}" in initial_actions
    assert not any("publish_now" in action for action in initial_actions)

    published = []
    monkeypatch.setattr(
        vk_workflow, "_publish_draft",
        lambda *args: published.append(args[2]),
    )
    vk_workflow.handle_vk_callback(
        _callback(f"vk|publish|{draft_id}|forged-token"), "test-token"
    )
    vk_workflow.handle_vk_callback(
        _callback(f"vk|publish_now|{draft_id}"), "test-token"
    )
    assert published == []


def test_confirmation_token_cannot_be_used_for_another_draft(
    sent_messages, monkeypatch
):
    first_id = _new_draft()
    second_id = _new_draft()
    token = _preview(vk_workflow, sent_messages, first_id)
    published = []
    monkeypatch.setattr(
        vk_workflow, "_publish_draft",
        lambda *args: published.append(args[2]),
    )

    vk_workflow.handle_vk_callback(
        _callback(f"vk|publish|{second_id}|{token}"), "test-token"
    )

    assert published == []
    assert vk_workflow._DRAFTS[second_id]["status"] == "editing"


@pytest.mark.parametrize(
    ("field", "changed_value"),
    [
        ("extra", "Изменённый текст"),
        ("photos", ["bmV3LWZha2UtcGhvdG8="]),
    ],
)
def test_content_change_after_preview_invalidates_confirmation(
    sent_messages, monkeypatch, field, changed_value
):
    draft_id = _new_draft()
    token = _preview(vk_workflow, sent_messages, draft_id)
    vk_workflow._DRAFTS[draft_id][field] = changed_value
    published = []
    monkeypatch.setattr(
        vk_workflow, "_publish_draft",
        lambda *args: published.append(args[2]),
    )

    vk_workflow.handle_vk_callback(
        _callback(f"vk|publish|{draft_id}|{token}"), "test-token"
    )

    assert published == []
    assert vk_workflow._DRAFTS[draft_id]["status"] == "editing"
    assert "preview_token" not in vk_workflow._DRAFTS[draft_id]


def test_confirmation_can_only_be_used_once(sent_messages, monkeypatch):
    draft_id = _new_draft()
    token = _preview(vk_workflow, sent_messages, draft_id)
    published = []

    def publish_to_vk(draft):
        published.append(draft.copy())
        return "https://vk.ru/wall-1_2", None, 2, 1, 0

    monkeypatch.setattr(vk_workflow, "_publish_to_vk", publish_to_vk)
    confirmation = _callback(f"vk|publish|{draft_id}|{token}")
    vk_workflow.handle_vk_callback(confirmation, "test-token")
    vk_workflow.handle_vk_callback(confirmation, "test-token")

    assert len(published) == 1
    assert vk_workflow._DRAFTS[draft_id]["status"] == "published"


def test_preview_must_be_accepted_by_telegram_before_confirmation(
    monkeypatch, sent_messages
):
    draft_id = _new_draft()
    captured = {}

    class RejectedPreview:
        ok = True

        def json(self):
            return {"ok": False}

    def reject_preview(_token, _chat_id, _text, keyboard=None):
        captured["keyboard"] = keyboard
        return RejectedPreview()

    monkeypatch.setattr(vk_workflow, "_send_message", reject_preview)
    vk_workflow.handle_vk_callback(
        _callback(f"vk|preview|{draft_id}"), "test-token"
    )
    token = captured["keyboard"][1][0]["callback_data"].rsplit("|", 1)[1]
    published = []
    monkeypatch.setattr(
        vk_workflow, "_publish_draft",
        lambda *args: published.append(args[2]),
    )

    vk_workflow.handle_vk_callback(
        _callback(f"vk|publish|{draft_id}|{token}"), "test-token"
    )

    assert published == []
    assert vk_workflow._DRAFTS[draft_id]["status"] == "editing"


def test_successful_preview_then_explicit_confirmation_publishes_once(
    sent_messages, monkeypatch
):
    draft_id = _new_draft()
    token = _preview(vk_workflow, sent_messages, draft_id)
    preview_message = sent_messages[-1]
    assert preview_message["text"].startswith("Предпросмотр поста VK:")
    published = []

    monkeypatch.setattr(
        vk_workflow, "_publish_to_vk",
        lambda draft: published.append(draft.copy())
        or ("https://vk.ru/wall-1_2", None, 2, 1, 0),
    )
    response = vk_workflow.handle_vk_callback(
        _callback(f"vk|publish|{draft_id}|{token}"), "test-token"
    )

    assert response.ok
    assert len(published) == 1
    assert vk_workflow._DRAFTS[draft_id]["status"] == "published"


def test_missing_draft_cleans_only_current_pending_edit_and_sends_unlocked(
    sent_messages
):
    pending = ("missing-draft", "extra")
    vk_workflow._PENDING_EDITS["42"] = pending

    response = vk_workflow.handle_vk_message("42", "unused", "test-token")

    assert response.ok
    assert "Черновик не найден" in sent_messages[-1]["text"]
    assert "42" not in vk_workflow._PENDING_EDITS


def test_stale_pending_edit_does_not_overwrite_newer_edit(sent_messages):
    draft_id = _new_draft()
    stale_pending = (draft_id, "extra")
    newer_pending = (draft_id, "price")
    vk_workflow._PENDING_EDITS["42"] = stale_pending

    class ReplacedPendingText:
        def strip(self):
            with vk_workflow._DRAFT_LOCK:
                vk_workflow._PENDING_EDITS["42"] = newer_pending
            return "Must not be applied"

    response = vk_workflow.handle_vk_message(
        "42", ReplacedPendingText(), "test-token"
    )

    assert response.ok
    assert vk_workflow._DRAFTS[draft_id]["extra"] == ""
    assert vk_workflow._PENDING_EDITS["42"] == newer_pending
    assert "Сначала вернись" in sent_messages[-1]["text"]


def test_confirmation_racing_with_draft_change_never_publishes_changed_content(
    sent_messages, monkeypatch
):
    draft_id = _new_draft()
    token = _preview(vk_workflow, sent_messages, draft_id)
    vk_workflow._PENDING_EDITS["42"] = (draft_id, "extra")
    published_contents = []
    failures = []
    gate = threading.Barrier(3)

    def fake_publish(draft):
        published_contents.append(draft["extra"])
        return "https://vk.ru/wall-1_2", None, 2, 0, 0

    monkeypatch.setattr(vk_workflow, "_publish_to_vk", fake_publish)

    def edit_draft():
        try:
            gate.wait()
            vk_workflow.handle_vk_message(
                "42", "Changed after preview", "test-token"
            )
        except Exception as exc:
            failures.append(exc)

    def confirm_draft():
        try:
            gate.wait()
            vk_workflow.handle_vk_callback(
                _callback(f"vk|publish|{draft_id}|{token}"), "test-token"
            )
        except Exception as exc:
            failures.append(exc)

    edit_thread = threading.Thread(target=edit_draft)
    confirm_thread = threading.Thread(target=confirm_draft)
    edit_thread.start()
    confirm_thread.start()
    gate.wait()
    edit_thread.join(timeout=5)
    confirm_thread.join(timeout=5)

    assert not edit_thread.is_alive()
    assert not confirm_thread.is_alive()
    assert failures == []
    if published_contents:
        assert published_contents == [""]
        assert vk_workflow._DRAFTS[draft_id]["status"] == "published"
    else:
        assert vk_workflow._DRAFTS[draft_id]["extra"] == "Changed after preview"
        assert vk_workflow._DRAFTS[draft_id]["status"] == "editing"


def test_in_flight_vk_request_blocks_cancel_edit_and_repeated_confirmation(
    sent_messages, monkeypatch
):
    draft_id = _new_draft()
    token = _preview(vk_workflow, sent_messages, draft_id)
    vk_workflow._PENDING_EDITS["42"] = (draft_id, "extra")
    request_started = threading.Event()
    allow_response = threading.Event()
    publish_calls = []
    failures = []

    def blocked_publish(draft):
        publish_calls.append(draft.copy())
        request_started.set()
        if not allow_response.wait(timeout=5):
            raise AssertionError("mock VK response was not released")
        return "https://vk.ru/wall-1_2", None, 2, 0, 0

    monkeypatch.setattr(vk_workflow, "_publish_to_vk", blocked_publish)
    confirmation = _callback(f"vk|publish|{draft_id}|{token}")

    def confirm():
        try:
            vk_workflow.handle_vk_callback(confirmation, "test-token")
        except Exception as exc:
            failures.append(exc)

    thread = threading.Thread(target=confirm)
    thread.start()
    try:
        assert request_started.wait(timeout=5)
        draft = _draft_snapshot(draft_id)
        assert draft["status"] == "publishing"

        vk_workflow.handle_vk_callback(
            _callback(f"vk|cancel|{draft_id}"), "test-token"
        )
        vk_workflow.handle_vk_message(
            "42", "Must not edit during publication", "test-token"
        )
        vk_workflow.handle_vk_callback(confirmation, "test-token")

        draft = _draft_snapshot(draft_id)
        assert draft["status"] == "publishing"
        assert draft["extra"] == ""
        assert draft_id in vk_workflow._DRAFTS
        assert len(publish_calls) == 1
    finally:
        allow_response.set()
        thread.join(timeout=5)

    assert not thread.is_alive()
    assert failures == []
    with vk_workflow._DRAFT_LOCK:
        assert vk_workflow._DRAFTS[draft_id]["status"] == "published"


def test_uncertain_vk_response_stays_unknown_and_cannot_be_retried(
    sent_messages, monkeypatch
):
    draft_id = _new_draft()
    token = _preview(vk_workflow, sent_messages, draft_id)
    publish_calls = []

    def uncertain_publish(_draft):
        publish_calls.append(True)
        raise vk_workflow.requests.RequestException("mock response lost")

    monkeypatch.setattr(vk_workflow, "_publish_to_vk", uncertain_publish)
    confirmation = _callback(f"vk|publish|{draft_id}|{token}")

    vk_workflow.handle_vk_callback(confirmation, "test-token")
    vk_workflow.handle_vk_callback(confirmation, "test-token")

    assert _draft_snapshot(draft_id)["status"] == "publish_unknown"
    assert len(publish_calls) == 1

def test_missing_vk_post_id_is_unknown_and_cannot_be_retried(
    sent_messages, monkeypatch
):
    draft_id = _new_draft()
    vk_workflow._DRAFTS[draft_id]["photos"] = []
    token = _preview(vk_workflow, sent_messages, draft_id)
    wall_post_calls = []

    class ApiResponse:
        status_code = 200

        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    def fake_post(url, **_kwargs):
        if url.endswith("/wall.post"):
            wall_post_calls.append(url)
            return ApiResponse({"response": {}})
        return ApiResponse({"ok": True})

    monkeypatch.setenv("VK_TOKEN", "test-token")
    monkeypatch.setenv("VK_GROUP_ID", "19729510")
    monkeypatch.setattr(vk_workflow.requests, "post", fake_post)

    confirmation = _callback(f"vk|publish|{draft_id}|{token}")
    vk_workflow.handle_vk_callback(confirmation, "test-token")
    vk_workflow.handle_vk_callback(confirmation, "test-token")

    assert _draft_snapshot(draft_id)["status"] == "publish_unknown"
    assert len(wall_post_calls) == 1

