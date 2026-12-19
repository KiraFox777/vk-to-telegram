"""Fail-closed policy for external VK writes from queue-enabled deployments."""
from __future__ import annotations

import os


def vk_actions_enabled() -> bool:
    configured = os.getenv("WORKER_VK_ACTIONS_ENABLED")
    if configured is not None:
        return configured.strip().lower() in {"1", "true", "yes", "on"}
    queue_mode = os.getenv("TEAM_BOT_QUEUE_ENABLED", "false").strip().lower()
    if queue_mode in {"1", "true", "yes", "on"}:
        return False
    return True
