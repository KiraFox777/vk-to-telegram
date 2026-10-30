import os
import re
import uuid
import requests

VK_PROFILE = "https://vk.ru/id89740500"
VK_CONTACT = "Ася Новикова"
VK_PHONE = "89631004508"

_DRAFTS = {}
_PENDING_EDITS = {}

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
    )


def _button(text, data):
    return {"text": text, "callback_data": data}


def create_draft(chat_id, result):
    draft_id = uuid.uuid4().hex
    price = str(result.get("price") or "").strip()
    price = re.sub(r"\s*(?:₽|руб\.?)\s*$", "", price, flags=re.IGNORECASE)

    title = str(result.get("title") or "").strip()
    if re.search(r"\bстуди[яи]\b", title, re.IGNORECASE):
        rooms = "Студия"
    else:
        rooms_match = re.search(
            r"\b(\d+)\s*[-‑–]?\s*к(?:\.|омнат)",
            title,
            re.IGNORECASE,
        )
        rooms = rooms_match.group(1) if rooms_match else ""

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

    _DRAFTS[draft_id] = {
        "chat_id": str(chat_id),
        "district": str(result.get("district") or "").strip(),
        "street": street,
        "rooms": rooms,
        "price": price,
        "extra": "",
        "status": "editing",
        "post_id": None,
    }
    return draft_id


def send_prepare_message(token, chat_id, result):
    draft_id = create_draft(chat_id, result)
    return _send_message(
        token,
        chat_id,
        "Объявление обработано. Можно подготовить отдельный пост VK.",
        [[_button("Подготовить пост VK", f"vk|open|{draft_id}")]],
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
    lines = []

    district = draft.get("district", "").strip()
    street = _normalize_street(draft.get("street", ""))
    if district:
        lines.append(f"🔹 {district}")
    if street:
        lines.append(f"🔹 {street}")

    rooms = str(draft.get("rooms") or "").strip()
    if rooms.isdigit() and int(rooms) >= 2:
        lines.append(f"🏠 {rooms}х комнатная квартира")

    price = str(draft.get("price") or "").strip()
    price = re.sub(r"\s*(?:₽|руб\.?)\s*$", "", price, flags=re.IGNORECASE)
    if price:
        lines.append(f"💎 {price} ₽")

    extra = draft.get("extra", "").strip()
    if extra:
        lines.extend(["", extra])

    lines.extend([
        "",
        f"🔷 [id89740500|{VK_CONTACT}]",
        f"📞 {VK_PHONE}",
    ])
    return "\n".join(lines)


def _preview_keyboard(draft_id):
    return [
        [_button("Назад к редактированию", f"vk|open|{draft_id}")],
        [_button("Подтвердить и опубликовать", f"vk|publish|{draft_id}")],
        [_button("Отмена", f"vk|cancel|{draft_id}")],
    ]


def _publish_to_vk(draft):
    token = os.getenv("VK_ACCESS_TOKEN", "").strip()
    group_id = os.getenv("VK_GROUP_ID", "19729510").strip()

    if not token:
        return None, "Не задан VK_ACCESS_TOKEN в переменных окружения."
    if not group_id.isdigit() or int(group_id) <= 0:
        return None, "VK_GROUP_ID должен быть положительным числом."

    response = requests.post(
        "https://api.vk.com/method/wall.post",
        data={
            "owner_id": -int(group_id),
            "from_group": 1,
            "message": render_vk_post(draft),
            "access_token": token,
            "v": "5.199",
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()

    if "error" in payload:
        error = payload["error"]
        code = error.get("error_code", "unknown")
        message = error.get("error_msg", "Неизвестная ошибка VK API")
        return None, f"VK API ({code}): {message}"

    post_id = payload.get("response", {}).get("post_id")
    if not post_id:
        return None, "VK API не вернул ID опубликованного поста."

    return (
        f"https://vk.ru/wall-{int(group_id)}_{post_id}",
        None,
        post_id,
    )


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
            )
        except requests.RequestException:
            pass

    draft = _DRAFTS.get(draft_id)
    if not draft or draft["chat_id"] != chat_id:
        return _send_message(
            tg_token, chat_id,
            "Черновик не найден. Возможно, бот был перезапущен.",
        )

    if action == "open":
        if draft["status"] not in ("editing", "preview_ready"):
            return _send_message(tg_token, chat_id, "Этот черновик уже нельзя редактировать.")
        draft["status"] = "editing"
        return _send_message(
            tg_token, chat_id, _editor_text(draft),
            _editor_keyboard(draft_id),
        )

    if action == "edit" and len(data) == 4:
        if draft["status"] != "editing":
            return _send_message(tg_token, chat_id, "Сначала вернись к редактированию.")
        field = data[3]
        if field not in _FIELDS:
            return _send_message(tg_token, chat_id, "Неизвестное поле.")
        _PENDING_EDITS[chat_id] = (draft_id, field)
        return _send_message(
            tg_token, chat_id,
            f"Отправь новое значение поля «{_FIELDS[field]}» одним сообщением.",
        )

    if action == "preview":
        if draft["status"] not in ("editing", "preview_ready"):
            return _send_message(tg_token, chat_id, "Этот черновик уже обработан.")
        draft["status"] = "preview_ready"
        return _send_message(
            tg_token, chat_id,
            "Предпросмотр поста VK:\n\n" + render_vk_post(draft),
            _preview_keyboard(draft_id),
        )

    if action == "publish":
        if draft["status"] != "preview_ready":
            return _send_message(
                tg_token, chat_id,
                "Публикация доступна только после предпросмотра. Открой черновик и проверь текст.",
            )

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
            draft["status"] = "preview_ready"
            return _send_message(
                tg_token, chat_id,
                f"Не удалось обработать ответ VK: {type(exc).__name__}. Можно повторить попытку.",
            )

        if len(result) == 2:
            post_url, error = result
            if error:
                draft["status"] = "preview_ready"
                return _send_message(
                    tg_token, chat_id,
                    f"VK не опубликовал пост.\n{error}\n\n"
                    "Исправь настройки доступа или попробуй ещё раз.",
                    _preview_keyboard(draft_id),
                )

        post_url, _, post_id = result
        draft["status"] = "published"
        draft["post_id"] = post_id
        return _send_message(
            tg_token, chat_id,
            f"Пост опубликован в VK:\n{post_url}",
        )

    if action == "cancel":
        if draft["status"] in ("publishing", "published", "publish_unknown"):
            return _send_message(
                tg_token, chat_id,
                "Этот черновик уже отправлен на публикацию или опубликован; отменить действие здесь нельзя.",
            )
        _DRAFTS.pop(draft_id, None)
        _PENDING_EDITS.pop(chat_id, None)
        return _send_message(tg_token, chat_id, "Черновик VK отменён.")

    return _send_message(tg_token, chat_id, "Неизвестная команда VK.")


def handle_vk_message(chat_id, text, tg_token):
    chat_id = str(chat_id)
    pending = _PENDING_EDITS.get(chat_id)
    if not pending:
        return None

    draft_id, field = pending
    draft = _DRAFTS.get(draft_id)

    if not draft:
        _PENDING_EDITS.pop(chat_id, None)
        return _send_message(tg_token, chat_id, "Черновик не найден. Начни подготовку заново.")

    value = text.strip()
    if not value:
        return _send_message(tg_token, chat_id, "Значение пустое. Отправь новое значение.")

    if field == "rooms" and not value.isdigit():
        return _send_message(tg_token, chat_id, "Количество комнат укажи целым числом.")
    if field == "price" and not re.search(r"\d", value):
        return _send_message(tg_token, chat_id, "В цене должны быть цифры.")

    draft[field] = _normalize_street(value[:1000]) if field == "street" else value[:1000]
    draft["status"] = "editing"
    _PENDING_EDITS.pop(chat_id, None)

    return _send_message(
        tg_token, chat_id, "Поле обновлено.\n\n" + _editor_text(draft),
        _editor_keyboard(draft_id),
    )
