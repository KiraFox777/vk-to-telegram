"""Owner-bound Telegram callbacks for the unified listing control card.

The persistent draft is authoritative. Existing VK editor workflows are invoked
as compatibility adapters until their in-memory state is migrated in a later step.
"""
from __future__ import annotations

import base64
import os

import requests

from listing_drafts import claim_listing_callback, get_listing_draft
from vk_database import send_database_prepare_message
from vk_workflow import send_prepare_message


def _telegram_api(token: str, method: str) -> str:
    return f"https://api.telegram.org/bot{token}/{method}"


def _answer_callback(token: str, callback_id: str, text: str = "") -> None:
    try:
        requests.post(
            _telegram_api(token, "answerCallbackQuery"),
            json={"callback_query_id": callback_id, "text": text[:180]},
            timeout=15,
        )
    except requests.RequestException:
        # The callback action is separately claimed in PostgreSQL; never repeat
        # a potentially completed external side effect just to answer the spinner.
        pass


def _download_photos(token: str, file_ids: list[str]) -> list[str]:
    photos = []
    for file_id in file_ids[:10]:
        response = requests.get(
            _telegram_api(token, "getFile"),
            params={"file_id": file_id},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        file_path = (payload.get("result") or {}).get("file_path")
        if not payload.get("ok") or not isinstance(file_path, str) or not file_path:
            raise RuntimeError("Telegram did not return a photo file path")
        image_response = requests.get(
            f"https://api.telegram.org/file/bot{token}/{file_path}",
            timeout=(10, 60),
        )
        image_response.raise_for_status()
        content_type = image_response.headers.get("Content-Type", "").split(";")[0].lower()
        if not content_type.startswith("image/"):
            raise RuntimeError("Telegram photo download returned a non-image file")
        if not image_response.content or len(image_response.content) > 20 * 1024 * 1024:
            raise RuntimeError("Telegram photo file is empty or exceeds the supported size")
        photos.append(base64.b64encode(image_response.content).decode("ascii"))
    return photos


def handle_listing_callback(callback_query: dict, actor: dict, token: str):
    data = callback_query.get("data")
    if not isinstance(data, str) or not data.startswith("listing|"):
        return None

    parts = data.split("|")
    if len(parts) != 3:
        return None
    _, action, draft_id = parts
    callback_id = str(callback_query.get("id") or "")
    message = callback_query.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = str(chat.get("id") or "")
    message_id = str(message.get("message_id") or "")
    if not callback_id or not chat_id or not message_id or not actor or not actor.get("id"):
        return None

    try:
        existing = get_listing_draft(draft_id, user_id=actor["id"])
    except Exception:
        _answer_callback(token, callback_id, "Не удалось проверить черновик")
        return None
    if existing is None:
        _answer_callback(token, callback_id, "Черновик не найден")
        return None
    control = (existing.get("payload") or {}).get("telegram_control") or {}
    if (
        str(control.get("chat_id") or "") != chat_id
        or str(control.get("message_id") or "") != message_id
    ):
        _answer_callback(token, callback_id, "Эта кнопка не принадлежит данному сообщению")
        return None

    try:
        claimed = claim_listing_callback(
            draft_id,
            user_id=actor["id"],
            callback_id=callback_id,
            action=action,
        )
    except Exception:
        _answer_callback(token, callback_id, "Не удалось проверить черновик")
        return None
    if claimed is None:
        _answer_callback(token, callback_id, "Черновик не найден или срок действия истёк")
        return None
    if claimed.get("duplicate"):
        _answer_callback(token, callback_id, "Это действие уже принято")
        return None

    payload = claimed["payload"]
    _answer_callback(token, callback_id, "Принято")
    result = dict(payload)
    result.pop("telegram_control", None)
    result.pop("telegram_media_message_ids", None)
    result.pop("telegram_photo_file_ids", None)
    result.pop("processed_callback_ids", None)
    result.pop("processed_actions", None)
    file_ids = payload.get("telegram_photo_file_ids") or []
    if file_ids:
        try:
            result["photos"] = _download_photos(token, file_ids)
        except Exception:
            # Never silently publish an incomplete set of photos.
            requests.post(
                _telegram_api(token, "sendMessage"),
                json={
                    "chat_id": chat_id,
                    "text": "Не удалось восстановить фотографии из Telegram. "
                            "Черновик сохранён; действие остановлено без отправки в VK.",
                },
                timeout=20,
            )
            return None

    if action in {"publish", "edit"}:
        # The existing wall workflow still owns preview + explicit publish
        # confirmation. No wall post is made by this callback itself.
        return send_prepare_message(token, chat_id, result)
    if action == "add":
        # The database workflow retains its explicit Add-to-DB confirmation.
        return send_database_prepare_message(token, chat_id, result)
    return None
