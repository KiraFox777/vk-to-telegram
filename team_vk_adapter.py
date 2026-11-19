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


def send_message(peer_id: str | int, text: str, *, keyboard=None, attachments=None, random_id=None):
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
    if attachments:
        payload["attachment"] = ",".join(str(item) for item in attachments)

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


def answer_message_event(event_id: str, user_id: str | int, peer_id: str | int, text: str):
    """Acknowledge a VK callback button press with a snackbar notification."""
    token = _token()
    if not token:
        raise RuntimeError("VK_ACCESS_TOKEN or VK_TOKEN is not configured")
    event = str(event_id or "").strip()
    user = str(user_id or "").strip()
    peer = str(peer_id or "").strip()
    if not event or not user.isdigit() or not peer.isdigit() or int(user) <= 0 or int(peer) <= 0:
        raise ValueError("VK callback identifiers are invalid")
    payload = {
        "event_id": event,
        "user_id": int(user),
        "peer_id": int(peer),
        "event_data": json.dumps(
            {"type": "show_snackbar", "text": str(text)[:90]},
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        "access_token": token,
        "v": VK_API_VERSION,
    }
    try:
        response = requests.post(
            "https://api.vk.com/method/messages.sendMessageEventAnswer",
            data=payload,
            timeout=20,
        )
        response.raise_for_status()
        body = response.json()
    except Exception as exc:
        raise VKDeliveryError("VK callback acknowledgement could not be confirmed") from exc
    if not isinstance(body, dict) or body.get("error"):
        error = body.get("error", {}) if isinstance(body, dict) else {}
        raise VKDeliveryError(str(error.get("error_msg") or "VK callback acknowledgement failed"))
    return body.get("response")



def upload_message_photos(peer_id: str | int, photos: list[bytes], *, claim_check=None) -> list[str]:
    """Upload photos to VK messages and return attachment identifiers."""
    token = _token()
    if not token:
        raise RuntimeError("VK_ACCESS_TOKEN or VK_TOKEN is not configured")
    peer = str(peer_id).strip()
    if not peer.isdigit() or int(peer) <= 0:
        raise ValueError("peer_id must be a positive numeric VK peer ID")
    attachments = []
    for index, photo_bytes in enumerate(photos[:10]):
        if not isinstance(photo_bytes, bytes) or not photo_bytes:
            continue
        try:
            if claim_check:
                claim_check()
            server_response = requests.get(
                "https://api.vk.com/method/photos.getMessagesUploadServer",
                params={"peer_id": int(peer), "access_token": token, "v": VK_API_VERSION},
                timeout=30,
            )
            server_response.raise_for_status()
            server_body = server_response.json()
            upload_url = (server_body.get("response") or {}).get("upload_url")
            if not upload_url:
                raise VKDeliveryError("VK did not return a photo upload URL")
            if claim_check:
                claim_check()
            upload_response = requests.post(
                upload_url,
                files={"photo": (f"listing_{index}.jpg", photo_bytes, "image/jpeg")},
                timeout=60,
            )
            upload_response.raise_for_status()
            upload_data = upload_response.json()
            if not all(key in upload_data for key in ("server", "photo", "hash")):
                raise VKDeliveryError("VK photo upload response is incomplete")
            if claim_check:
                claim_check()
            save_response = requests.post(
                "https://api.vk.com/method/photos.saveMessagesPhoto",
                data={
                    "server": upload_data["server"],
                    "photo": upload_data["photo"],
                    "hash": upload_data["hash"],
                    "access_token": token,
                    "v": VK_API_VERSION,
                },
                timeout=30,
            )
            save_response.raise_for_status()
            saved_body = save_response.json()
            saved = saved_body.get("response") or []
            if not saved:
                raise VKDeliveryError("VK did not confirm saving the uploaded photo")
            photo = saved[0]
            owner_id, photo_id = photo.get("owner_id"), photo.get("id")
            if owner_id is None or photo_id is None:
                raise VKDeliveryError("VK returned an invalid saved photo reference")
            attachments.append(f"photo{owner_id}_{photo_id}")
        except VKDeliveryError:
            raise
        except Exception as exc:
            raise VKDeliveryError("VK photo upload could not be confirmed") from exc
    return attachments
