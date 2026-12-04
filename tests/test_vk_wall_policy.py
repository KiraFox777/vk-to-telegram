import vk_workflow


def test_wall_publish_is_blocked_by_queue_runtime_policy(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "false")
    sent = []
    monkeypatch.setattr(vk_workflow, "_publish_to_vk", lambda draft: (_ for _ in ()).throw(AssertionError("VK API must not be called")))
    monkeypatch.setattr(
        vk_workflow, "_send_message",
        lambda token, chat, text, keyboard=None: sent.append((text, keyboard)) or "sent",
    )

    result = vk_workflow._publish_draft(
        "telegram-token", "123", "draft-1", {"status": "preview_ready"}
    )

    assert result == "sent"
    assert sent
    assert "отключена" in sent[0][0]
