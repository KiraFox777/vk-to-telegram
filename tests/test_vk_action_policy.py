import vk_action_policy


def test_vk_actions_fail_closed_when_queue_enabled_and_flag_disabled(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "false")
    assert vk_action_policy.vk_actions_enabled() is False


def test_vk_actions_allow_explicit_enable(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.setenv("WORKER_VK_ACTIONS_ENABLED", "true")
    assert vk_action_policy.vk_actions_enabled() is True


def test_vk_actions_default_closed_in_queue_mode(monkeypatch):
    monkeypatch.setenv("TEAM_BOT_QUEUE_ENABLED", "true")
    monkeypatch.delenv("WORKER_VK_ACTIONS_ENABLED", raising=False)
    assert vk_action_policy.vk_actions_enabled() is False


def test_vk_actions_legacy_mode_remains_enabled_without_queue_flag(monkeypatch):
    monkeypatch.delenv("TEAM_BOT_QUEUE_ENABLED", raising=False)
    monkeypatch.delenv("WORKER_VK_ACTIONS_ENABLED", raising=False)
    assert vk_action_policy.vk_actions_enabled() is True
