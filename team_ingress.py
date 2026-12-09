"""Fail-closed authentication helpers for private team-bot ingress.

The helpers are inert until TEAM_BOT_AUTH_ENABLED is explicitly enabled.
They do not open a database connection at import time.
"""
from __future__ import annotations

import hmac
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from typing import Any

from database import is_database_configured
from team_access import NotAuthorized, resolve_user


# Short-lived process-local cache for ordinary inbound updates. Listing
# callbacks deliberately bypass it and authorize inside the atomic draft claim.
_AUTH_CACHE_TTL_SECONDS = 5.0
_AUTH_CACHE_MAX_ENTRIES = 512
_auth_cache_lock = threading.RLock()
_auth_cache: OrderedDict[tuple[str, str], tuple[float, dict[str, Any]]] = OrderedDict()


def invalidate_authorization_cache() -> None:
    """Drop cached identities after team membership or role changes."""
    with _auth_cache_lock:
        _auth_cache.clear()


def _cached_user(platform: str, identity: str) -> dict[str, Any] | None:
    key = (platform, identity)
    now = time.monotonic()
    with _auth_cache_lock:
        entry = _auth_cache.get(key)
        if entry is None:
            return None
        expires_at, user = entry
        if expires_at <= now:
            _auth_cache.pop(key, None)
            return None
        _auth_cache.move_to_end(key)
        return dict(user)


def _cache_user(platform: str, identity: str, user: dict[str, Any]) -> None:
    key = (platform, identity)
    with _auth_cache_lock:
        _auth_cache[key] = (time.monotonic() + _AUTH_CACHE_TTL_SECONDS, dict(user))
        _auth_cache.move_to_end(key)
        while len(_auth_cache) > _AUTH_CACHE_MAX_ENTRIES:
            _auth_cache.popitem(last=False)


def team_auth_enabled() -> bool:
    return os.getenv("TEAM_BOT_AUTH_ENABLED", "false").strip().lower() in {
        "1", "true", "yes", "on",
    }


def telegram_webhook_secret_configured() -> bool:
    """Return whether TELEGRAM_WEBHOOK_SECRET is a valid Telegram webhook secret."""
    expected = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{1,256}", expected))


def verify_telegram_webhook_secret(supplied: str | None) -> bool:
    """Verify Telegram's webhook secret header without exposing the expected value."""
    expected = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
    if (
        not telegram_webhook_secret_configured()
        or not isinstance(supplied, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", supplied)
    ):
        return False
    return hmac.compare_digest(expected, supplied)


def telegram_actor(update: dict[str, Any]) -> tuple[str, str] | None:
    """Return (numeric sender ID, chat type) for a private message/callback only."""
    callback = update.get("callback_query")
    if isinstance(callback, dict):
        sender = callback.get("from") or {}
        message = callback.get("message") or {}
        chat = message.get("chat") or {}
    else:
        message = update.get("message") or {}
        sender = message.get("from") or {}
        chat = message.get("chat") or {}

    if not isinstance(sender, dict) or not isinstance(chat, dict):
        return None
    sender_id = str(sender.get("id") or "").strip()
    chat_type = str(chat.get("type") or "").strip().lower()
    if not sender_id.isdigit() or chat_type != "private":
        return None
    return sender_id, chat_type


def authorize_platform_user(
    platform: str, platform_user_id: str | int, *, connection=None,
):
    """Resolve an active allowlisted user or raise; DB outages never grant access."""
    if not is_database_configured():
        raise RuntimeError(
            "TEAM_BOT_AUTH_ENABLED requires DATABASE_URL; refusing unauthenticated access"
        )
    normalized_platform = str(platform or "").strip().lower()
    identity = str(platform_user_id or "").strip()
    if connection is None:
        cached = _cached_user(normalized_platform, identity)
        if cached is not None:
            return cached
    lookup_started = time.perf_counter()
    _auth_logger = logging.getLogger("app")
    _auth_logger.info("TEAM_AUTH_LOOKUP_START platform=%s", normalized_platform)
    user = (
        resolve_user(normalized_platform, identity)
        if connection is None
        else resolve_user(normalized_platform, identity, connection=connection)
    )
    _auth_logger.info(
        "TEAM_AUTH_LOOKUP_DONE platform=%s duration_ms=%d found=%s",
        normalized_platform,
        round((time.perf_counter() - lookup_started) * 1000),
        bool(user),
    )
    if user is None or not user.get("is_active"):
        raise NotAuthorized("This account is not authorized")
    if connection is None:
        _cache_user(normalized_platform, identity, user)
    return user


def authorize_telegram_update(update: dict[str, Any], *, connection=None):
    """Authorize a Telegram private message or callback by sender ID."""
    actor = telegram_actor(update)
    if actor is None:
        raise NotAuthorized("Only authorized private Telegram dialogs are allowed")
    return authorize_platform_user("telegram", actor[0], connection=connection)



def vk_private_actor(update: dict[str, Any]) -> str | None:
    """Return the sender ID only for VK direct messages and their callbacks."""
    if not isinstance(update, dict):
        return None
    event_type = update.get("type")
    event_object = update.get("object") or {}
    if not isinstance(event_object, dict):
        return None

    if event_type == "message_new":
        message = event_object.get("message") or event_object
        if not isinstance(message, dict):
            return None
        sender_id = message.get("from_id")
        peer_id = message.get("peer_id")
    elif event_type == "message_event":
        sender_id = event_object.get("user_id")
        peer_id = event_object.get("peer_id")
    else:
        return None

    try:
        sender = int(sender_id)
        peer = int(peer_id)
    except (TypeError, ValueError):
        return None
    # VK group chats use peer IDs in a separate high numeric range.
    if sender <= 0 or peer != sender:
        return None
    return str(sender)


def authorize_vk_update(update: dict[str, Any]):
    """Authorize a VK private message or keyboard callback by numeric sender ID."""
    actor_id = vk_private_actor(update)
    if actor_id is None:
        raise NotAuthorized("Only authorized private VK dialogs are allowed")
    return authorize_platform_user("vk", actor_id)
