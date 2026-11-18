"""VK personal-message transport primitives for the internal team bot.

No API request is made on import. Tokens are read only from environment variables.
"""
from __future__ import annotations

import json
import os
import secrets
from typing import Any

import requests


VK_API_VERSION = "5.199"
VK_MESSAGES_SEND_URL = "https://api.vk.com/method/messages.send"


class VKDeliveryError(RuntimeError):
    """VK rejected a message or the delivery result could not be confirmed."""


def _token() -> str:
    return os.getenv("VK_ACCESS_TOKEN", "").strip() or os.getenv("VK_TOKEN", "").strip()


def _payload_json(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > 255:
        raise ValueError("VK keyboard payload must not exceed 255 UTF-8 bytes")
    return encoded


def text_button(label: str, payload: dict[str, Any], *, color: str = "secondary"):
    if color not in {"primary", "secondary", "positive", "negative"}:
        raise ValueError("Unsupported VK keyboard button color")
    return {
        "action": {
            "type": "text",
            "label": str(label)[:40],
            "payload": _payload_json(payload),
        },
        "color": color,
    }


def callback_button(label: str, payload: dict[str, Any], *, color: str = "secondary"):
    if color not in {"primary", "secondary", "positive", "negative"}:
        raise ValueError("Unsupported VK keyboard button color")
    return {
        "action": {
            "type": "callback",
            "label": str(label)[:40],
            "payload": _payload_json(payload),
        },
        "color": color,
    }


def build_keyboard(rows, *, one_time: bool = False, inline: bool = False):
    """Build a VK-native keyboard; rows is a list of button rows."""
    if not isinstance(rows, (list, tuple)) or len(rows) > 10:
        raise ValueError("VK keyboard must contain between 1 and 10 rows")
    normalized = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or not 1 <= len(row) <= 5:
            raise ValueError("Each VK keyboard row must contain 1 to 5 buttons")
        normalized.append(list(row))
    return {
        "one_time": bool(one_time),
        "inline": bool(inline),
        "buttons": normalized,
    }


def send_message(peer_id: str | int, text: str, *, keyboard=None, random_id=None):
    """Send a VK message to the original private peer; never logs the access token."""
    token = _token()
    if not token:
        raise RuntimeError("VK_ACCESS_TOKEN or VK_TOKEN is not configured")
    peer = str(peer_id).strip()
    if not peer.isdigit() or int(peer) <= 0:
        raise ValueError("peer_id must be a positive numeric VK peer ID")

    payload = {
        "peer_id": int(peer),
        "random_id": int(random_id if random_id is not None else secrets.randbelow(2**31 - 1) + 1),
        "message": str(text),
        "access_token": token,
        "v": VK_API_VERSION,
    }
    if keyboard is not None:
        payload["keyboard"] = json.dumps(keyboard, ensure_ascii=False)

    try:
        response = requests.post(VK_MESSAGES_SEND_URL, data=payload, timeout=30)
        response.raise_for_status()
        body = response.json()
    except Exception as exc:
        raise VKDeliveryError("VK message delivery could not be confirmed") from exc

    if not isinstance(body, dict) or body.get("error"):
        error = body.get("error", {}) if isinstance(body, dict) else {}
        raise VKDeliveryError(str(error.get("error_msg") or "VK API returned an invalid response"))
    return body.get("response")
