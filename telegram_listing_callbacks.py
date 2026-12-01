"""Owner-bound Telegram callbacks and persistent editor for listing control cards."""
from __future__ import annotations

import base64

import requests

from listing_drafts import (
    EDITABLE_LISTING_FIELDS,
    claim_listing_callback,
    complete_pending_listing_edit,
    get_listing_draft,
    set_pending_listing_edit,
    update_listing_draft,
)
from vk_database import send_database_prepare_message
from vk_workflow import send_prepare_message


_FIELD_LABELS = {
    "title": "Заголовок",
    "phone": "Телефон",
    "description": "Описание",
    "price": "Цена",
    "address": "Адрес",
    "district": "Район",
    "rooms": "Комнаты",
    "area": "Площадь",
    "floor": "Этаж",
    "total_floors": "Этажность",
    "deposit": "Залог",
    "prepayment": "Предоплата",
    "utilities": "Коммунальные услуги",
}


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
        pass


def _edit_control_message(token: str, control: dict, text: str, keyboard: list) -> None:
    response = requests.post(
        _telegram_api(token, "editMessageText"),
        json={
            "chat_id": control["chat_id"],
            "message_id": control["message_id"],
            "text": text[:4000],
            "reply_markup": {"inline_keyboard": keyboard},
        },
        timeout=30,
    )
    response.raise_for_status()
    body = response.json()
    if not isinstance(body, dict) or body.get("ok") is not True:
        raise RuntimeError("Telegram did not accept the control-card update")


def _main_keyboard(draft_id: str) -> list:
    return [
        [{"text": "📤 Опубликовать", "callback_data": f"listing|publish|{draft_id}"}],
        [
            {"text": "✏️ Редактировать", "callback_data": f"listing|edit|{draft_id}"},
            {"text": "➕ Добавить объект", "callback_data": f"listing|add|{draft_id}"},
        ],
    ]


def _editor_keyboard(draft_id: str) -> list:
    keys = list(_FIELD_LABELS.items())
    keyboard = []
    for index in range(0, len(keys), 2):
        keyboard.append([
            {
                "text": _FIELD_LABELS[key],
                "callback_data": f"listing|field|{draft_id}|{key}",
            }
            for key, _label in keys[index:index + 2]
        ])
    keyboard.append([{"text": "⬅️ Назад", "callback_data": f"listing|back|{draft_id}"}])
    return keyboard


def _editor_text(payload: dict) -> str:
    lines = ["Редактирование объявления. Выберите поле:"]
    for key, label in _FIELD_LABELS.items():
        value = str(payload.get(key) or payload.get("owner_phone" if key == "phone" else key) or "").strip()
        lines.append(f"{label}: {value or '—'}")
    photo_count = int(payload.get("photos_count") or len(payload.get("telegram_photo_file_ids") or []))
    lines.append(f"Фотографии: {photo_count}")
    return "\n".join(lines)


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
    if len(parts) not in {3, 4}:
        return None
    _, action, draft_id = parts[:3]
    field = parts[3] if len(parts) == 4 else None
    if action == "field" and field not in EDITABLE_LISTING_FIELDS:
        return None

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
    payload = existing.get("payload") or {}
    control = payload.get("telegram_control") or {}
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

    if action == "edit":
        _edit_control_message(token, control, _editor_text(payload), _editor_keyboard(draft_id))
        return True

    if action == "field":
        set_pending_listing_edit(draft_id, user_id=actor["id"], field=field)
        prompt = (
            f"Введите новое значение поля «{_FIELD_LABELS[field]}».\n"
            "Отправьте одним сообщением. Для возврата нажмите кнопку ниже."
        )
        _edit_control_message(
            token, control, prompt,
            [[{"text": "⬅️ Назад", "callback_data": f"listing|back|{draft_id}"}]],
        )
        return True

    if action == "back":
        update_listing_draft(draft_id, user_id=actor["id"], changes={"pending_edit": None})
        refreshed = get_listing_draft(draft_id, user_id=actor["id"]) or {}
        _edit_control_message(
            token, control, "Объявление обработано. Выберите действие:",
            _main_keyboard(draft_id),
        )
        return True

    result = dict(payload)
    for key in (
        "telegram_control", "telegram_media_message_ids", "telegram_photo_file_ids",
        "processed_callback_ids", "processed_actions", "pending_edit",
    ):
        result.pop(key, None)

    if action in {"publish", "add"}:
        photo_file_ids = payload.get("telegram_photo_file_ids") or []
        expected_photos = int(payload.get("photos_count") or 0)
        if expected_photos and len(photo_file_ids) != expected_photos:
            requests.post(
                _telegram_api(token, "sendMessage"),
                json={
                    "chat_id": chat_id,
                    "text": "Не все фотографии доступны для восстановления. "
                            "Публикацию остановил, чтобы не отправлять объявление без фото.",
                },
                timeout=20,
            )
            return None
        if photo_file_ids:
            try:
                result["photos"] = _download_photos(token, photo_file_ids)
            except Exception:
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

    if action == "publish":
        # The existing wall workflow still owns preview + explicit publish confirmation.
        return send_prepare_message(token, chat_id, result)
    if action == "add":
        # The database workflow retains its explicit Add-to-DB confirmation.
        return send_database_prepare_message(token, chat_id, result)
    return None


def handle_pending_listing_message(message: dict, actor: dict, token: str) -> bool:
    """Consume the next private text message for the owner's active field edit."""
    chat = message.get("chat") or {}
    chat_id = str(chat.get("id") or "")
    text_value = str(message.get("text") or "").strip()
    if not chat_id or not text_value or not actor or not actor.get("id"):
        return False
    try:
        pending = __import__("listing_drafts").get_pending_listing_edit(
            user_id=actor["id"], chat_id=chat_id,
        )
    except Exception:
        return False
    if pending is None:
        return False
    try:
        updated = complete_pending_listing_edit(
            pending["id"], user_id=actor["id"], chat_id=chat_id,
            value=text_value,
        )
    except ValueError as exc:
        requests.post(
            _telegram_api(token, "sendMessage"),
            json={"chat_id": chat_id, "text": str(exc)},
            timeout=20,
        )
        return True
    if updated is None:
        return False
    payload = updated["payload"]
    control = payload.get("telegram_control") or {}
    _edit_control_message(
        token, control, _editor_text(payload), _editor_keyboard(updated["id"]),
    )
    return True
