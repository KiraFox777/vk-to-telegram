"""Short-lived Redis-backed Telegram listing UI sessions.

PostgreSQL remains the source of truth. This cache is only an acceleration layer
for read-only/navigation callbacks; cache misses and Redis failures fall back to
the existing PostgreSQL authorization path.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time

logger = logging.getLogger("app")
logger.setLevel(logging.INFO)

_SESSION_TTL_SECONDS = 30 * 60
_AUTH_LEASE_SECONDS = 60
_NAVIGATION_ACTIONS = {
    "edit", "back", "photos_remove", "photos_clear_q",
    "photos_clear_cancel", "photos_done",
}

_client = None
_client_lock = threading.Lock()

# One Redis round trip: validates the cached owner/chat/control message,
# checks the short authorization lease and deduplicates the callback atomically.
_CLAIM_NAVIGATION_LUA = r"""
local raw = redis.call('GET', KEYS[1])
if not raw then return {'miss'} end
local session = cjson.decode(raw)
if tonumber(session.auth_until or 0) < tonumber(ARGV[1]) then
  return {'expired'}
end
if (ARGV[2] ~= '' and tostring(session.user_id or '') ~= ARGV[2])
  or tostring(session.telegram_user_id or '') ~= ARGV[3]
  or tostring(session.chat_id or '') ~= ARGV[4]
  or tostring(session.control_message_id or '') ~= ARGV[5] then
  return {'invalid'}
end
local payload = session.payload or {}
if ARGV[7] == 'back' and payload.pending_edit ~= nil and payload.pending_edit ~= cjson.null then
  return {'requires_db'}
end
if ARGV[7] == 'photos_done' and payload.pending_edit ~= nil and payload.pending_edit ~= cjson.null then
  return {'requires_db'}
end
local ids = session.processed_callback_ids or {}
for _, value in ipairs(ids) do
  if tostring(value) == ARGV[6] then return {'duplicate'} end
end
table.insert(ids, ARGV[6])
while #ids > 100 do table.remove(ids, 1) end
session.processed_callback_ids = ids
redis.call('SET', KEYS[1], cjson.encode(session), 'EX', tonumber(ARGV[8]))
return {'claimed', cjson.encode(session)}
"""


def enabled() -> bool:
    return (
        os.getenv("LISTING_UI_REDIS_ENABLED", "false").strip().lower()
        in {"1", "true", "yes", "on"}
        and bool(os.getenv("REDIS_URL", "").strip())
    )


def _redis_client():
    global _client
    if not enabled():
        return None
    if _client is not None:
        return _client
    with _client_lock:
        if _client is None:
            try:
                import redis
                _client = redis.Redis.from_url(
                    os.environ["REDIS_URL"].strip(),
                    decode_responses=True,
                    socket_connect_timeout=0.35,
                    socket_timeout=0.35,
                    health_check_interval=30,
                    max_connections=32,
                )
            except Exception as exc:
                logger.warning("LISTING_UI_REDIS_INIT_FAILED error_type=%s", type(exc).__name__)
                return None
    return _client


def _session_key(draft_id: str) -> str:
    return f"kiraf:listing-ui:session:{draft_id}"


def warm_listing_ui_session(
    draft_id: str, *, user_id: int | None, telegram_user_id: str | int,
    chat_id: str | int, control_message_id: str | int,
    payload: dict, role: str | None = None, display_name: str | None = None,
) -> bool:
    """Seed a session after the Telegram control message is durably recorded."""
    client = _redis_client()
    if client is None:
        return False
    chat = str(chat_id).strip()
    telegram_id = str(telegram_user_id).strip()
    message = str(control_message_id).strip()
    if (
        not chat or not telegram_id or not message
        or chat != telegram_id or not chat.isdigit() or int(chat) <= 0
    ):
        # Only positive-ID private-chat sessions are eligible for the fast path.
        return False
    session = {
        "draft_id": str(draft_id),
        "user_id": int(user_id),
        "telegram_user_id": telegram_id,
        "chat_id": chat,
        "control_message_id": message,
        "payload": dict(payload or {}),
        "role": role,
        "display_name": display_name,
        "auth_until": int(time.time()) + _AUTH_LEASE_SECONDS,
        "processed_callback_ids": [],
    }
    try:
        client.set(
            _session_key(draft_id),
            json.dumps(session, ensure_ascii=False, separators=(",", ":"), default=str),
            ex=_SESSION_TTL_SECONDS,
        )
        logger.info("LISTING_UI_SESSION_WARMED draft_id=%s", str(draft_id))
        return True
    except Exception as exc:
        logger.warning("LISTING_UI_SESSION_WARM_FAILED error_type=%s", type(exc).__name__)
        return False


def claim_cached_navigation(
    draft_id: str, *, user_id: int | None, telegram_user_id: str | int,
    callback_id: str, action: str, chat_id: str | int,
    message_id: str | int,
) -> dict:
    """Return claimed/duplicate/miss/requires_db/unavailable without raising."""
    if action not in _NAVIGATION_ACTIONS:
        return {"status": "requires_db"}
    client = _redis_client()
    if client is None:
        return {"status": "unavailable"}
    try:
        result = client.eval(
            _CLAIM_NAVIGATION_LUA,
            1,
            _session_key(draft_id),
            int(time.time()),
            str(int(user_id)) if user_id is not None else "",
            str(telegram_user_id),
            str(chat_id),
            str(message_id),
            str(callback_id),
            action,
            _SESSION_TTL_SECONDS,
        )
        status = str(result[0]) if result else "miss"
        if status != "claimed":
            return {"status": status}
        session = json.loads(result[1])
        return {
            "status": "claimed",
            "payload": session.get("payload") or {},
            "actor": {
                "id": int(session["user_id"]),
                "role": session.get("role"),
                "display_name": session.get("display_name"),
                "is_active": True,
            },
        }
    except Exception as exc:
        logger.warning("LISTING_UI_REDIS_CLAIM_FAILED error_type=%s", type(exc).__name__)
        return {"status": "unavailable"}


def refresh_listing_ui_session(
    draft_id: str, *, user_id: int, telegram_user_id: str | int,
    chat_id: str | int, control_message_id: str | int,
    payload: dict, role: str | None = None, display_name: str | None = None,
) -> bool:
    """Refresh a DB-authorized session while preserving its Redis dedupe ring."""
    client = _redis_client()
    if client is None:
        return False
    key = _session_key(draft_id)
    try:
        raw = client.get(key)
        processed = []
        if raw:
            previous = json.loads(raw)
            if int(previous.get("user_id") or 0) != int(user_id):
                return False
            processed = list(previous.get("processed_callback_ids") or [])[-100:]
        chat = str(chat_id).strip()
        telegram_id = str(telegram_user_id).strip()
        message = str(control_message_id).strip()
        if (
            not chat or not telegram_id or not message
            or chat != telegram_id or not chat.isdigit() or int(chat) <= 0
        ):
            return False
        session = {
            "draft_id": str(draft_id),
            "user_id": int(user_id),
            "telegram_user_id": telegram_id,
            "chat_id": chat,
            "control_message_id": message,
            "payload": dict(payload or {}),
            "role": role,
            "display_name": display_name,
            "auth_until": int(time.time()) + _AUTH_LEASE_SECONDS,
            "processed_callback_ids": processed,
        }
        client.set(
            key,
            json.dumps(session, ensure_ascii=False, separators=(",", ":"), default=str),
            ex=_SESSION_TTL_SECONDS,
        )
        return True
    except Exception as exc:
        logger.warning("LISTING_UI_REDIS_REFRESH_FAILED error_type=%s", type(exc).__name__)
        return False


def update_listing_ui_session(
    draft_id: str, *, user_id: int, payload: dict,
) -> bool:
    client = _redis_client()
    if client is None:
        return False
    try:
        raw = client.get(_session_key(draft_id))
        if not raw:
            return False
        session = json.loads(raw)
        if int(session.get("user_id") or 0) != int(user_id):
            return False
        session["payload"] = dict(payload or {})
        client.set(
            _session_key(draft_id),
            json.dumps(session, ensure_ascii=False, separators=(",", ":"), default=str),
            ex=_SESSION_TTL_SECONDS,
        )
        return True
    except Exception as exc:
        logger.warning("LISTING_UI_REDIS_UPDATE_FAILED error_type=%s", type(exc).__name__)
        return False


def invalidate_listing_ui_session(draft_id: str, *, user_id: int | None = None) -> bool:
    client = _redis_client()
    if client is None:
        return False
    try:
        key = _session_key(draft_id)
        if user_id is not None:
            raw = client.get(key)
            if not raw:
                return False
            session = json.loads(raw)
            if int(session.get("user_id") or 0) != int(user_id):
                return False
        return bool(client.delete(key))
    except Exception as exc:
        logger.warning("LISTING_UI_REDIS_INVALIDATE_FAILED error_type=%s", type(exc).__name__)
        return False


def reset_client_for_tests() -> None:
    global _client
    _client = None
