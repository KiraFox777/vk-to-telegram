import hashlib
import json
import logging
import os
import re
import secrets
import threading
import uuid
import requests

from vk_action_policy import vk_actions_enabled
from listing_format import extract_rooms

logger = logging.getLogger(__name__)

VK_PROFILE = "https://vk.ru/id89740500"
VK_CONTACT = "Ася Новикова"
VK_PHONE = "89631004508"

_DRAFTS = {}
_PENDING_EDITS = {}
_DRAFT_LOCK = threading.RLock()

_FIELDS = {
    "district": "Район",
    "street": "Улица",
    "rooms": "Количество комнат",
    "price": "Цена",
    "extra": "Дополнительный текст",
}


def _normalize_street(value):
    street = str(value or "").strip()

    # Удаляем номер дома, корпус и строение в конце.
    street = re.sub(
        r"\s*,?\s*(?:(?:д(?:ом)?|корп(?:ус)?|стр(?:оение)?)\.?\s*)?"
        r"\d+[А-Яа-яA-Za-z]?(?:/\d+[А-Яа-яA-Za-z]?)?$",
        "",
        street,
        flags=re.IGNORECASE,
    ).strip(" ,")

    # Улица и её сокращения удаляются полностью.
    street = re.sub(r"^(?:ул\.?|улица)\s*", "", street, flags=re.IGNORECASE)
    street = re.sub(r"\s+(?:ул\.?|улица)$", "", street, flags=re.IGNORECASE)

    # Остальные типы сохраняем в сокращённом виде.
    types = [
        (r"^(?:проспект|пр-т\.?)\s*", "пр-т "),
        (r"^(?:переулок|пер\.?)\s*", "пер. "),
        (r"^(?:шоссе|ш\.?)\s*", "ш. "),
        (r"^(?:бульвар|б-р\.?)\s*", "б-р "),
        (r"^(?:набережная|наб\.?)\s*", "наб. "),
        (r"^(?:площадь|пл\.?)\s*", "пл. "),
    ]

    for pattern, replacement in types:
        if re.search(pattern, street, re.IGNORECASE):
            street = re.sub(
                pattern, replacement, street, count=1, flags=re.IGNORECASE
            )
            break

    # Если тип указан после названия, переносим его в начало.
    suffix_types = [
        (r"\s+(?:проспект|пр-т\.?)$", "пр-т "),
        (r"\s+(?:переулок|пер\.?)$", "пер. "),
        (r"\s+(?:шоссе|ш\.?)$", "ш. "),
        (r"\s+(?:бульвар|б-р\.?)$", "б-р "),
        (r"\s+(?:набережная|наб\.?)$", "наб. "),
        (r"\s+(?:площадь|пл\.?)$", "пл. "),
    ]

    for pattern, replacement in suffix_types:
        match = re.search(pattern, street, re.IGNORECASE)
        if match:
            street = replacement + street[:match.start()].strip()
            break

    # «Проезд» оставляем полностью.
    return re.sub(r"\s+", " ", street).strip(" ,")

def _send_message(token, chat_id, text, keyboard=None):
    payload = {"chat_id": chat_id, "text": text}
    if keyboard:
        payload["reply_markup"] = {"inline_keyboard": keyboard}
    return requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json=payload,
        timeout=30,
        allow_redirects=False,
    )


def _button(text, data):
    return {"text": text, "callback_data": data}


def create_draft(chat_id, result):
    draft_id = uuid.uuid4().hex
    price = str(result.get("price") or "").strip()
    price = re.sub(r"\s*(?:₽|руб\.?)\s*$", "", price, flags=re.IGNORECASE)

    title = str(result.get("title") or "").strip()
    rooms = extract_rooms(
        result.get("rooms"),
        title,
        result.get("description"),
    )

    street = str(result.get("street") or "").strip()
    if not street:
        address = str(result.get("address") or "").strip()
        street_match = re.search(
            r"(?:^|,\s*)((?:ул\.|улица|пр-т|проспект|пер\.|переулок|ш\.|шоссе|проезд|бульвар|б-р|набережная|наб\.|площадь|пл\.)\s*[^,]+)",
            address,
            re.IGNORECASE,
        )
        if street_match:
            street = street_match.group(1).strip()
        else:
            bare_street_match = re.search(
                r"(?:^|,\s*)([^,]+?)\s*,\s*(?:д\.?\s*)?\d+[А-Яа-яA-Za-z]?(?:/\d+[А-Яа-яA-Za-z]?)?$",
                address,
            )
            if bare_street_match:
                street = bare_street_match.group(1).strip()
    street = re.sub(
        r"(?:,\s*|\s+)(?:д\.?\s*)?\d+[А-Яа-яA-Za-z]?(?:/\d+[А-Яа-яA-Za-z]?)?$",
        "",
        street,
        flags=re.IGNORECASE,
    ).strip(" ,")

    with _DRAFT_LOCK:
        _DRAFTS[draft_id] = {
            "chat_id": str(chat_id),
            "district": str(result.get("district") or "").strip(),
            "street": street,
            "rooms": rooms,
            "price": price,
            "area": str(result.get("area") or "").strip(),
            "floor": str(result.get("floor") or "").strip(),
            "total_floors": str(result.get("total_floors") or "").strip(),
            "deposit": str(result.get("deposit") or "").strip(),
            "prepayment": str(result.get("prepayment") or "").strip(),
            "utilities": str(result.get("utilities") or "").strip(),
            "owner_phone": str(result.get("owner_phone") or result.get("phone") or "").strip(),
            "source": str(result.get("source") or "").lower(),
            "extra": "",
            "status": "editing",
            "post_id": None,
            "photos": list(result.get("photos") or [])[:10]
            if isinstance(result.get("photos") or [], (list, tuple)) else [],
        }
    return draft_id


def send_prepare_message(token, chat_id, result):
    draft_id = create_draft(chat_id, result)
    return _send_message(
        token,
        chat_id,
        "Объявление обработано. Выбери действие для VK.",
        [
            [
                _button("✏️ Редактировать", f"vk|open|{draft_id}"),
                _button("👁 Предпросмотр", f"vk|preview|{draft_id}"),
            ]
        ],
    )


def is_vk_callback(callback_query):
    data = callback_query.get("data", "")
    return isinstance(data, str) and data.startswith("vk|")


def _editor_keyboard(draft_id):
    return [
        [
            _button("Район", f"vk|edit|{draft_id}|district"),
            _button("Улица", f"vk|edit|{draft_id}|street"),
        ],
        [
            _button("Комнаты", f"vk|edit|{draft_id}|rooms"),
            _button("Цена", f"vk|edit|{draft_id}|price"),
        ],
        [_button("Доп. текст", f"vk|edit|{draft_id}|extra")],
        [
            _button("Предпросмотр", f"vk|preview|{draft_id}"),
            _button("Отмена", f"vk|cancel|{draft_id}"),
        ],
    ]


def _editor_text(draft):
    lines = ["Черновик VK. Выбери поле для редактирования:"]
    for key, label in _FIELDS.items():
        lines.append(f"{label}: {draft.get(key) or '—'}")
    return "\n".join(lines)


def render_vk_post(draft):
    from listing_format import format_rooms
    lines = []

    district = draft.get("district", "").strip()
    street = _normalize_street(draft.get("street", ""))
    if district:
        lines.append(f"🔹 {district}")
    if street:
        lines.append(f"🔹 {street}")

    rooms = str(draft.get("rooms") or "").strip()
    room_label = format_rooms(rooms)
    if room_label:
        lines.append(f"🏠 {room_label}")

    price = str(draft.get("price") or "").strip()
    price = re.sub(
        r"\s*(?:руб\.?(?:\s*/\s*мес\.?)?|₽)\s*$",
        "",
        price,
        flags=re.IGNORECASE,
    )
    price = re.sub(r"(?<=\d)[\s\u00a0\u202f]+(?=\d)", "", price)
    if price:
        price_line = f"💎 {price} ₽"
        price_type = str(draft.get("price_type") or "").strip()
        if price_type == "За всё":
            price_line += " (за всё)"
        elif price_type == "+КУ":
            price_line += " + КУ"
        lines.append(price_line)

    details = [
        ("area", "📐 Общая площадь"),
        ("floor", "🏢 Этаж"),
        ("total_floors", "🏬 Этажность дома"),
        ("deposit", "💰 Залог"),
        ("prepayment", "💳 Предоплата"),
        ("utilities", "🧾 Коммунальные платежи"),
    ]
    for key, label in details:
        value = str(draft.get(key) or "").strip()
        if value:
            lines.append(f"{label}: {value}")

    owner_phone = str(draft.get("owner_phone") or draft.get("phone") or "").strip()
    if owner_phone:
        lines.append(f"☎️ Телефон собственника: {owner_phone}")

    extra = draft.get("extra", "").strip()
    if extra:
        lines.extend(["", extra])

    lines.extend([
        "",
        f"🔷 [id89740500|{VK_CONTACT}]",
        f"📞 {VK_PHONE}",
    ])
    return "\n".join(lines)


def _preview_keyboard(draft_id, confirmation_token):
    return [
        [_button("Назад к редактированию", f"vk|open|{draft_id}")],
        [
            _button(
                "Подтвердить и опубликовать",
                f"vk|publish|{draft_id}|{confirmation_token}",
            )
        ],
        [_button("Отмена", f"vk|cancel|{draft_id}")],
    ]


def _clear_preview(draft):
    draft.pop("preview_token", None)
    draft.pop("preview_fingerprint", None)


def _draft_fingerprint(draft):
    content = {
        key: value
        for key, value in draft.items()
        if key not in {"status", "post_id", "preview_token", "preview_fingerprint"}
    }
    encoded = json.dumps(
        content, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _show_preview(tg_token, chat_id, draft_id, draft):
    with _DRAFT_LOCK:
        if _DRAFTS.get(draft_id) is not draft or draft["status"] not in (
            "editing", "preview_ready",
        ):
            preview_state_invalid = True
        else:
            preview_state_invalid = False
            confirmation_token = secrets.token_hex(8)
            fingerprint = _draft_fingerprint(draft)
            preview_text = "Предпросмотр поста VK:\n\n" + render_vk_post(draft)
            draft["status"] = "preview_ready"
            draft["preview_token"] = confirmation_token
            draft["preview_fingerprint"] = fingerprint
    if preview_state_invalid:
        return _send_message(tg_token, chat_id, "Этот черновик уже обработан.")
    try:
        response = _send_message(
            tg_token,
            chat_id,
            preview_text,
            _preview_keyboard(draft_id, confirmation_token),
        )
    except Exception:
        with _DRAFT_LOCK:
            if draft.get("preview_token") == confirmation_token:
                _clear_preview(draft)
                draft["status"] = "editing"
        raise

    try:
        accepted = response.ok and response.json().get("ok") is True
    except (AttributeError, TypeError, ValueError):
        accepted = False
    if not accepted:
        with _DRAFT_LOCK:
            if draft.get("preview_token") == confirmation_token:
                _clear_preview(draft)
                draft["status"] = "editing"
    return response


def _upload_photo_to_vk(token, group_id, photo, index):
    """Загружает одну фотографию в альбом стены сообщества VK."""
    import base64

    if not isinstance(photo, str) or not photo.strip():
        raise ValueError("Пустые или некорректные данные фотографии.")

    photo = photo.strip()
    photo_source = "URL" if photo.startswith(("https://", "http://")) else "Base64"
    logger.debug("VK PHOTO %s: START source=%s", index, photo_source)

    if photo.startswith(("https://", "http://")):
        response = requests.get(
            photo,
            timeout=(10, 30),
            headers={"User-Agent": "Mozilla/5.0"},
        )
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").split(";")[0].lower()
        logger.debug("VK PHOTO %s: SOURCE HTTP %s, type=%s, bytes=%s", index, response.status_code, content_type, len(response.content))
        if not content_type.startswith("image/"):
            raise ValueError("Источник вернул не изображение.")
        image_data = response.content
        extension = {
            "image/png": "png",
            "image/webp": "webp",
            "image/gif": "gif",
        }.get(content_type, "jpg")
    else:
        image_data = base64.b64decode(photo, validate=True)
        logger.debug("VK PHOTO %s: BASE64 decoded, bytes=%s", index, len(image_data))
        content_type = "image/jpeg"
        extension = "jpg"

    if not image_data:
        raise ValueError("Файл фотографии пуст.")

    logger.debug("VK PHOTO %s: requesting photos.getWallUploadServer", index)
    upload_response = requests.post(
        "https://api.vk.com/method/photos.getWallUploadServer",
        data={
            "group_id": int(group_id),
            "access_token": token,
            "v": "5.199",
        },
        timeout=30,
    )
    upload_response.raise_for_status()
    logger.debug("VK PHOTO %s: getWallUploadServer HTTP %s", index, upload_response.status_code)
    upload_payload = upload_response.json()

    if "error" in upload_payload:
        error = upload_payload["error"]
        print(f"VK PHOTO {index}: getWallUploadServer VK ERROR code={error.get('error_code')} message={error.get('error_msg')}")
        raise ValueError(
            f"photos.getWallUploadServer: "
            f"{error.get('error_msg', 'ошибка VK API')}"
        )

    upload_url = upload_payload.get("response", {}).get("upload_url")
    if not upload_url:
        raise ValueError("VK не вернул адрес загрузки фотографии.")

    file_response = requests.post(
        upload_url,
        files={
            "photo": (
                f"photo_{index}.{extension}",
                image_data,
                content_type,
            )
        },
        timeout=60,
    )
    file_response.raise_for_status()
    logger.debug("VK PHOTO %s: FILE UPLOAD HTTP %s", index, file_response.status_code)
    file_payload = file_response.json()

    if file_payload.get("error"):
        print(f"VK PHOTO {index}: FILE UPLOAD ERROR: {str(file_payload.get('error'))[:300]}")
        raise ValueError("Ошибка загрузки файла на сервер VK.")

    if not all(key in file_payload for key in ("server", "photo", "hash")):
        raise ValueError("Сервер VK вернул неполные данные фотографии.")

    logger.debug("VK PHOTO %s: requesting photos.saveWallPhoto", index)
    save_response = requests.post(
        "https://api.vk.com/method/photos.saveWallPhoto",
        data={
            "group_id": int(group_id),
            "server": file_payload["server"],
            "photo": file_payload["photo"],
            "hash": file_payload["hash"],
            "access_token": token,
            "v": "5.199",
        },
        timeout=30,
    )
    save_response.raise_for_status()
    logger.debug("VK PHOTO %s: saveWallPhoto HTTP %s", index, save_response.status_code)
    save_payload = save_response.json()

    if "error" in save_payload:
        error = save_payload["error"]
        print(f"VK PHOTO {index}: saveWallPhoto VK ERROR code={error.get('error_code')} message={error.get('error_msg')}")
        raise ValueError(
            f"photos.saveWallPhoto: "
            f"{error.get('error_msg', 'ошибка VK API')}"
        )

    saved_photos = save_payload.get("response") or []
    if not saved_photos:
        raise ValueError("VK не сохранил фотографию.")

    saved = saved_photos[0]
    owner_id = saved.get("owner_id")
    photo_id = saved.get("id")

    if owner_id is None or photo_id is None:
        raise ValueError("VK вернул неполные данные сохранённой фотографии.")

    attachment = f"photo{owner_id}_{photo_id}"
    logger.debug("VK PHOTO %s: SUCCESS attachment=%s", index, attachment)
    return attachment


def _publish_to_vk(draft):
    token = (
        os.getenv("VK_TOKEN", "").strip()
        or os.getenv("VK_ACCESS_TOKEN", "").strip()
    )
    group_id = os.getenv("VK_GROUP_ID", "19729510").strip()

    if not token:
        return None, "Не задан VK_TOKEN или VK_ACCESS_TOKEN в переменных окружения."
    if not group_id.isdigit() or int(group_id) <= 0:
        return None, "VK_GROUP_ID должен быть положительным числом."

    photos = draft.get("photos") or []
    attachments = []
    failed_photos = 0

    for index, photo in enumerate(photos[:10], start=1):
        try:
            attachment = _upload_photo_to_vk(
                token, group_id, photo, index
            )
            attachments.append(attachment)
            logger.debug("VK PHOTO %s: UPLOAD COMPLETE", index)
        except Exception as exc:
            failed_photos += 1
            print(
                f"VK PHOTO {index}: пропущено "
                f"({type(exc).__name__}: {str(exc)[:200]})"
            )

    post_data = {
        "owner_id": -int(group_id),
        "from_group": 1,
        "message": render_vk_post(draft),
        "access_token": token,
        "v": "5.199",
    }

    if attachments:
        post_data["attachments"] = ",".join(attachments)

    logger.debug("VK WALL: posting with %s photos, failed=%s", len(attachments), failed_photos)
    response = requests.post(
        "https://api.vk.com/method/wall.post",
        data=post_data,
        timeout=30,
    )
    response.raise_for_status()
    logger.debug("VK WALL: HTTP %s", response.status_code)
    payload = response.json()
    if not isinstance(payload, dict):
        raise requests.RequestException("VK wall.post returned an invalid response shape")

    if "error" in payload:
        error = payload["error"]
        if not isinstance(error, dict) or not error.get("error_msg"):
            raise requests.RequestException("VK wall.post returned an incomplete error response")
        code = error.get("error_code", "unknown")
        message = error["error_msg"]
        print(f"VK WALL: VK ERROR code={code} message={message}")
        return None, f"VK API ({code}): {message}"

    response_data = payload.get("response")
    if not isinstance(response_data, dict):
        raise requests.RequestException("VK wall.post response did not confirm publication")
    post_id = response_data.get("post_id")
    if not post_id:
        # VK may have accepted the post even when its response is incomplete.
        # Treat this as ambiguous so the editor cannot publish a duplicate.
        raise requests.RequestException("VK wall.post did not return a post ID.")

    return (
        f"https://vk.ru/wall-{int(group_id)}_{post_id}",
        None,
        post_id,
        len(attachments),
        failed_photos,
    )


def _publish_draft(tg_token, chat_id, draft_id, draft):
    if not vk_actions_enabled():
        draft["status"] = "editing"
        return _send_message(
            tg_token, chat_id,
            "Публикация в VK сейчас отключена настройкой безопасности. "
            "Черновик сохранён, публикация не выполнялась.",
            _editor_keyboard(draft_id),
        )
    _clear_preview(draft)
    draft["status"] = "publishing"

    try:
        result = _publish_to_vk(draft)
    except requests.RequestException as exc:
        draft["status"] = "publish_unknown"
        return _send_message(
            tg_token, chat_id,
            "Не удалось подтвердить результат запроса к VK. Пост мог успеть опубликоваться.\n"
            "Проверь стену сообщества вручную перед повторной попыткой.\n"
            f"Техническая ошибка: {type(exc).__name__}",
        )
    except (ValueError, TypeError) as exc:
        draft["status"] = "editing"
        return _send_message(
            tg_token, chat_id,
            f"Не удалось обработать ответ VK: {type(exc).__name__}. Проверь черновик и создай новый предпросмотр.",
            _editor_keyboard(draft_id),
        )

    if len(result) == 2:
        post_url, error = result
        if error:
            draft["status"] = "editing"
            return _send_message(
                tg_token, chat_id,
                f"VK не опубликовал пост.\n{error}\n\n"
                "Исправь настройки доступа, проверь черновик и создай новый предпросмотр.",
                _editor_keyboard(draft_id),
            )

    post_url, _, post_id, uploaded, failed = result
    draft["status"] = "published"
    draft["post_id"] = post_id

    message = f"Пост опубликован в VK:\n{post_url}"
    if draft.get("photos"):
        message += (
            f"\n\nЗагружено фотографий: {uploaded} из {len(draft['photos'])}."
            f" Не удалось загрузить: {failed}."
        )

    return _send_message(tg_token, chat_id, message)


def handle_vk_callback(callback_query, tg_token):
    if not is_vk_callback(callback_query):
        return None

    callback_id = callback_query.get("id")
    data = callback_query["data"].split("|")
    message = callback_query.get("message") or {}
    chat_id = str((message.get("chat") or {}).get("id", ""))
    action = data[1] if len(data) > 1 else ""
    draft_id = data[2] if len(data) > 2 else ""

    if callback_id:
        try:
            requests.post(
                f"https://api.telegram.org/bot{tg_token}/answerCallbackQuery",
                json={"callback_query_id": callback_id},
                timeout=15,
                allow_redirects=False,
            )
        except requests.RequestException:
            pass

    with _DRAFT_LOCK:
        draft = _DRAFTS.get(draft_id)
        if not draft or draft["chat_id"] != chat_id:
            draft = None
    if draft is None:
        return _send_message(
            tg_token, chat_id,
            "Черновик не найден. Возможно, бот был перезапущен.",
        )

    if action == "open":
        with _DRAFT_LOCK:
            if (
                _DRAFTS.get(draft_id) is not draft
                or draft["status"] not in ("editing", "preview_ready")
            ):
                editor_text = None
            else:
                _clear_preview(draft)
                draft["status"] = "editing"
                editor_text = _editor_text(draft)
        if editor_text is None:
            return _send_message(tg_token, chat_id, "Этот черновик уже нельзя редактировать.")
        return _send_message(
            tg_token, chat_id, editor_text,
            _editor_keyboard(draft_id),
        )

    if action == "edit" and len(data) == 4:
        field = data[3]
        if field not in _FIELDS:
            return _send_message(tg_token, chat_id, "Неизвестное поле.")
        with _DRAFT_LOCK:
            if (
                _DRAFTS.get(draft_id) is not draft
                or draft["status"] != "editing"
            ):
                pending_edit = False
            else:
                _PENDING_EDITS[chat_id] = (draft_id, field)
                pending_edit = True
        if not pending_edit:
            return _send_message(tg_token, chat_id, "Сначала вернись к редактированию.")
        return _send_message(
            tg_token, chat_id,
            f"Отправь новое значение поля «{_FIELDS[field]}» одним сообщением.",
        )

    if action == "preview":
        return _show_preview(tg_token, chat_id, draft_id, draft)

    if action == "publish":
        confirmation_token = data[3] if len(data) == 4 else ""
        with _DRAFT_LOCK:
            if (
                _DRAFTS.get(draft_id) is not draft
                or draft["status"] != "preview_ready"
                or not confirmation_token
                or confirmation_token != draft.get("preview_token")
            ):
                publish_error = (
                    "Предпросмотр устарел или отсутствует. "
                    "Открой черновик и создай новый предпросмотр."
                )
                editor_text = None
            else:
                try:
                    fingerprint_matches = (
                        _draft_fingerprint(draft)
                        == draft.get("preview_fingerprint")
                    )
                except (TypeError, ValueError):
                    fingerprint_matches = False
                if not fingerprint_matches:
                    _clear_preview(draft)
                    draft["status"] = "editing"
                    publish_error = (
                        "Черновик изменился после предпросмотра. "
                        "Проверь его и создай новый предпросмотр."
                    )
                    editor_text = _editor_text(draft)
                else:
                    _clear_preview(draft)
                    draft["status"] = "publishing"
                    publish_error = None
                    editor_text = None
        if publish_error:
            return _send_message(
                tg_token, chat_id, publish_error,
                *([_editor_keyboard(draft_id)] if editor_text is not None else []),
            )
        return _publish_draft(tg_token, chat_id, draft_id, draft)

    if action == "cancel":
        with _DRAFT_LOCK:
            if _DRAFTS.get(draft_id) is not draft:
                cancel_blocked = True
            elif draft["status"] in ("publishing", "published", "publish_unknown"):
                cancel_blocked = True
            else:
                _DRAFTS.pop(draft_id, None)
                _PENDING_EDITS.pop(chat_id, None)
                cancel_blocked = False
        if cancel_blocked:
            return _send_message(
                tg_token, chat_id,
                "Этот черновик уже отправлен на публикацию или опубликован; отменить действие здесь нельзя.",
            )
        return _send_message(tg_token, chat_id, "Черновик VK отменён.")

    return _send_message(tg_token, chat_id, "Неизвестная команда VK.")


def handle_vk_message(chat_id, text, tg_token):
    chat_id = str(chat_id)
    with _DRAFT_LOCK:
        pending = _PENDING_EDITS.get(chat_id)
        if pending:
            draft_id, field = pending
            draft = _DRAFTS.get(draft_id)
        else:
            draft = None

        if pending and not draft:
            if _PENDING_EDITS.get(chat_id) == pending and draft_id not in _DRAFTS:
                _PENDING_EDITS.pop(chat_id, None)
            missing_draft = True
        else:
            missing_draft = False

    if not pending:
        return None

    if missing_draft:
        return _send_message(tg_token, chat_id, "Черновик не найден. Начни подготовку заново.")

    value = text.strip()
    if not value:
        return _send_message(tg_token, chat_id, "Значение пустое. Отправь новое значение.")

    if field == "rooms" and not value.isdigit() and value.strip().casefold() != "студия":
        return _send_message(tg_token, chat_id, "Количество комнат укажи целым числом.")
    if field == "price" and not re.search(r"\d", value):
        return _send_message(tg_token, chat_id, "В цене должны быть цифры.")

    stale_edit = False
    with _DRAFT_LOCK:
        if (
            _PENDING_EDITS.get(chat_id) != pending
            or _DRAFTS.get(draft_id) is not draft
            or draft["status"] != "editing"
        ):
            stale_edit = True
        else:
            draft[field] = _normalize_street(value[:1000]) if field == "street" else value[:1000]
            _clear_preview(draft)
            draft["status"] = "editing"
            _PENDING_EDITS.pop(chat_id, None)
            editor_text = _editor_text(draft)

    if stale_edit:
        return _send_message(
            tg_token, chat_id, "Сначала вернись к редактированию."
        )

    return _send_message(
        tg_token, chat_id, "Поле обновлено.\n\n" + editor_text,
        _editor_keyboard(draft_id),
    )
