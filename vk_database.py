import base64
import ipaddress
import os
import re
import socket
import uuid
import threading
import time
from urllib.parse import urljoin, urlsplit

import requests
from telegram_control import show_control, return_to_main, complete_destination
from listing_format import extract_rooms, filter_characteristics, format_rooms


VK_DB_PEER_ID = int(os.getenv("VK_DB_PEER_ID", "2000000001"))
VK_DB_GROUP_ID = os.getenv("VK_DB_GROUP_ID", "19729510").strip()
VK_API_VERSION = "5.199"

_DB_DRAFTS = {}
_DB_PENDING_EDITS = {}
_DB_SEND_LOCK = threading.Lock()


class VKAPIError(RuntimeError):
    """VK явно отклонил запрос и вернул API error."""


class VKSendUnknown(RuntimeError):
    """Результат отправки сообщения VK нельзя подтвердить."""

_DB_FIELDS = {
    "title": "Заголовок",
    "price": "Цена",
    "address": "Полный адрес",
    "district": "Район",
    "rooms": "Количество комнат",
    "area": "Общая площадь",
    "floor": "Этаж",
    "total_floors": "Этажность дома",
    "deposit": "Залог",
    "prepayment": "Предоплата",
    "utilities": "Коммунальные платежи",
    "description": "Описание",
    "url": "Ссылка на объявление",
    "owner_phone": "Телефон собственника",
}


def _token():
    return (
        os.getenv("VK_ACCESS_TOKEN", "").strip()
        or os.getenv("VK_TOKEN", "").strip()
    )


def _telegram_send(token, chat_id, text, keyboard=None):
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


def _photos_list(value):
    if not isinstance(value, (list, tuple)):
        return []
    return [item for item in value if isinstance(item, str) and item.strip()][:10]


def _normalize_price(value):
    """Убирает разделители разрядов между цифрами, сохраняя валюту и остальной текст."""
    value = str(value or "").strip()
    return re.sub(r"(?<=\d)[\s\u00a0\u202f]+(?=\d)", "", value)



def _normalize_listing_url(value):
    from urllib.parse import urlsplit, urlunsplit

    value = str(value or "").strip()
    if not value:
        return ""

    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return value.rstrip("/")

    return urlunsplit((
        parts.scheme.lower(),
        parts.netloc.lower(),
        parts.path.rstrip("/"),
        parts.query,
        "",
    ))


def _find_existing_database_draft(chat_id, result):
    source_url = _normalize_listing_url(result.get("url"))
    if not source_url:
        return None

    for draft_id, draft in reversed(tuple(_DB_DRAFTS.items())):
        if str(draft.get("chat_id")) != str(chat_id):
            continue

        existing_url = _normalize_listing_url(draft.get("url"))
        if existing_url == source_url:
            return draft_id, draft

    return None

def _create_database_draft(chat_id, result):
    draft_id = uuid.uuid4().hex
    characteristics = filter_characteristics(result.get("characteristics"))
    title = str(result.get("title") or "").strip()
    rooms = extract_rooms(
        result.get("rooms"),
        title,
        result.get("description"),
    )

    draft = {
        "chat_id": str(chat_id),
        "status": "editing",
        "title": title,
        "price": _normalize_price(result.get("price")),
        "address": str(result.get("address") or "").strip(),
        "district": str(result.get("district") or "").strip(),
        "rooms": rooms,
        "area": str(result.get("area") or "").strip(),
        "floor": str(result.get("floor") or "").strip(),
        "total_floors": str(result.get("total_floors") or "").strip(),
        "deposit": str(result.get("deposit") or "").strip(),
        "prepayment": str(result.get("prepayment") or "").strip(),
        "utilities": str(result.get("utilities") or "").strip(),
        "description": str(result.get("description") or "").strip(),
        "url": str(result.get("url") or "").strip(),
        "owner_phone": str(result.get("owner_phone") or result.get("phone") or "").strip(),
        "characteristics": characteristics,
        "photos": _photos_list(result.get("photos")),
        "source": str(result.get("source") or result.get("url") or "").strip(),
        "source_type": str(result.get("source") or "").lower(),
    }
    _DB_DRAFTS[draft_id] = draft
    return draft_id

def _database_main_keyboard(draft_id, repeat):
    return [
        [_button("🔁 Повторно в БД" if repeat else "💾 Добавить в БД",
                 f"vkdb|send|{draft_id}")],
        [
            _button("✏️ Редактировать", f"vkdb|open|{draft_id}"),
            _button("Отмена", f"vkdb|cancel|{draft_id}"),
        ],
    ]


def prepare_database_actions(chat_id, result):
    # Reprocessing a sent listing is allowed only after an explicit new click.
    # Serialize lookup and creation so repeated worker results reuse one draft.
    with _DB_SEND_LOCK:
        existing = _find_existing_database_draft(chat_id, result)
        if existing:
            draft_id, draft = existing
            status = draft.get("status")
            if status == "sent":
                previous_id = draft_id
                draft_id = _create_database_draft(chat_id, result)
                _DB_DRAFTS[draft_id]["repeat_of"] = previous_id
                status = "new_repeat"
        else:
            status = None
        if status not in ("editing", "new_repeat", "sending", "send_unknown"):
            draft_id = _create_database_draft(chat_id, result)

    if status == "editing":
        repeat = bool(draft.get("repeat_of"))
        return (
            (
                "⚠️ Это объявление уже отправлялось в базу VK. "
                "Повторный черновик уже создан."
                if repeat else
                "📥 Домики 3.0\nЧерновик уже существует."
            ),
            _database_main_keyboard(draft_id, repeat),
            draft_id,
        )

    if status == "sending":
        return (
            "Это объявление уже отправляется в базу VK. "
            "Новый черновик не создан.",
            None,
            None,
        )

    if status == "send_unknown":
        return (
            "Результат отправки этого объявления в VK требует ручной проверки. "
            "Новый черновик не создан, повторная отправка не запускается. "
            "Проверь чат «Домики 3.0».",
            None,
            None,
        )

    repeat = status == "new_repeat"
    return (
        (
            "📥 Домики 3.0 · база VK\n"
            "⚠️ Это объявление уже отправлялось. Отправить обновлённую версию? "
            "Старая запись останется в чате."
            if repeat else
            "📥 Домики 3.0 · база VK"
        ),
        _database_main_keyboard(draft_id, repeat),
        draft_id,
    )


def send_database_prepare_message(token, chat_id, result):
    message, keyboard, _ = prepare_database_actions(chat_id, result)
    if keyboard is None:
        return _telegram_send(token, chat_id, message)
    return _telegram_send(token, chat_id, message, keyboard)


def bind_database_control(draft_id, chat_id, control):
    draft = _DB_DRAFTS.get(draft_id)
    if draft and draft["chat_id"] == str(chat_id):
        draft["_telegram_control"] = control


def _show_database_editor(token, chat_id, draft, text, keyboard):
    return show_control(token, chat_id, draft, text, keyboard, _telegram_send)


def snapshot_database_draft(draft_id, chat_id):
    """Read the current listing for an explicitly requested wall post."""
    with _DB_SEND_LOCK:
        draft = _DB_DRAFTS.get(draft_id)
        if not draft or str(draft.get("chat_id")) != str(chat_id):
            return None
        result = dict(draft)
        result["photos"] = list(draft.get("photos") or [])
        result["source"] = draft.get("source_type") or ""
        return result


def is_vkdb_callback(callback_query):
    data = callback_query.get("data", "")
    return isinstance(data, str) and data.startswith("vkdb|")


_DB_UI_LABELS = {
    "title": "📝 Заголовок", "price": "💰 Цена", "address": "📍 Адрес",
    "district": "🗺 Район", "rooms": "🏠 Комнаты", "area": "📐 Площадь",
    "floor": "🏢 Этаж", "total_floors": "🏬 Этажность", "deposit": "💳 Залог",
    "prepayment": "💵 Предоплата", "utilities": "🧾 КУ",
    "description": "📝 Описание", "url": "🔗 Ссылка", "owner_phone": "📞 Телефон",
}
_DB_QUICK = {
    "rooms": {"studio": "Студия", "1": "1", "2": "2", "3": "3", "4": "4"},
    "utilities": {"yes": "Включены", "no": "Не включены"},
}


def _ui_value(value, limit=180):
    value = str(value or "").strip()
    return value if len(value) <= limit else value[:limit - 1] + "…"


def _editor_keyboard(draft_id, draft):
    field_rows = [
        ("title", "utilities"), ("price", "address"), ("deposit", "rooms"),
        ("area", "floor"), ("total_floors", "prepayment"),
    ]
    keyboard = [
        [_button(_DB_UI_LABELS[key], f"vkdb|edit|{draft_id}|{key}") for key in row]
        for row in field_rows
    ]
    keyboard.extend([
        [_button("🗑 Очистить фото", f"vkdb|photo_clear|{draft_id}")],
        [
            _button("📷 Добавить фото", f"vkdb|photo_add|{draft_id}"),
            _button("➖ Удалить фото", f"vkdb|photo_remove|{draft_id}"),
        ],
        [_button(_DB_UI_LABELS["district"], f"vkdb|edit|{draft_id}|district")],
        [
            _button(_DB_UI_LABELS["description"], f"vkdb|edit|{draft_id}|description"),
            _button(_DB_UI_LABELS["owner_phone"], f"vkdb|edit|{draft_id}|owner_phone"),
        ],
        [_button(_DB_UI_LABELS["url"], f"vkdb|edit|{draft_id}|url")],
    ])
    characteristics = filter_characteristics(draft.get("characteristics"))
    draft["characteristics"] = characteristics
    for index, item in enumerate(characteristics):
        if not isinstance(item, dict):
            continue
        label = str(item.get("title") or item.get("slug") or f"Характеристика {index + 1}")
        keyboard.append([_button(f"⚙️ {label[:28]}", f"vkdb|char|{draft_id}|{index}")])
    label = "📥 Отправить повторно" if draft.get("repeat_of") else "📥 Добавить в БД"
    keyboard.extend([
        [_button(label, f"vkdb|send|{draft_id}")],
        ([_button("⬅️ Назад", f"vkdb|menu|{draft_id}"),
          _button("Отмена", f"vkdb|cancel|{draft_id}")] if draft.get("_telegram_control") else
         [_button("✖️ Отменить черновик", f"vkdb|cancel|{draft_id}")]),
    ])
    return keyboard


def _editor_text(draft):
    lines = ["✏️ Домики 3.0 · редактор объявления"]
    if draft.get("repeat_of"):
        lines.append("⚠️ Повторная отправка: старая запись останется в VK.")
    sections = [
        ("🏠 Объект", ("title", "address", "district", "rooms", "area", "floor", "total_floors")),
        ("💰 Условия", ("price", "deposit", "prepayment", "utilities")),
        ("📞 Контакты и описание", ("owner_phone", "url", "description")),
    ]
    for heading, fields in sections:
        lines.extend(["", heading])
        for key in fields:
            if key == "price":
                value = _normalize_price(draft.get(key))
                draft[key] = value
                if value.isascii() and value.isdigit() and len(value) <= 15:
                    value = f"{int(value):,}".replace(",", " ") + " ₽"
            elif key == "owner_phone":
                value = str(draft.get("owner_phone") or draft.get("phone") or "").strip()
            else:
                value = str(draft.get(key) or "").strip()
            if key == "rooms":
                value = format_rooms(value) or value
            limit = 600 if key == "description" else 120
            lines.append(f"{_DB_FIELDS[key]}: {_ui_value(value, limit) or '—'}")
    characteristics = filter_characteristics(draft.get("characteristics"))
    draft["characteristics"] = characteristics
    if characteristics:
        lines.extend(["", "⚙️ Характеристики"])
        for item in characteristics:
            label = item.get("title") or item.get("slug") or "Характеристика"
            value = item.get("display_value")
            if value in (None, ""):
                value = item.get("value")
            lines.append(f"{_ui_value(label, 45)}: {_ui_value(value, 80) or '—'}")
    lines.extend(["", f"📷 Фотографий: {len(draft.get('photos') or [])} из 10",
                  "Нажми поле, чтобы изменить его. Длинные значения сокращены только на экране."])
    return "\n".join(lines)


def _db_back_keyboard(draft_id):
    return [[_button("⬅️ Назад к полям", f"vkdb|open|{draft_id}")]]


def _db_edit_keyboard(draft_id, field):
    pairs = list(_DB_QUICK.get(field, {}).items())
    rows = [
        [_button(label, f"vkdb|quick|{draft_id}|{field}|{key}") for key, label in pairs[i:i + 2]]
        for i in range(0, len(pairs), 2)
    ]
    return rows + _db_back_keyboard(draft_id)


def _render_database_listing(draft):
    lines = []

    for key, label in (
        ("title", "Объявление"),
        ("price", "Цена"),
        ("address", "Адрес"),
        ("district", "Район"),
        ("rooms", "Комнаты"),
        ("area", "Общая площадь"),
        ("floor", "Этаж"),
        ("total_floors", "Этажность дома"),
        ("deposit", "Залог"),
        ("prepayment", "Предоплата"),
        ("utilities", "Коммунальные платежи"),
    ):
        if key == "price":
            value = _normalize_price(draft.get(key))
            draft[key] = value
        else:
            value = str(draft.get(key) or "").strip()
        if key == "rooms":
            value = format_rooms(value) or value
        if value:
            lines.append(f"{label}: {value}")

    characteristics = filter_characteristics(draft.get("characteristics"))
    draft["characteristics"] = characteristics
    if characteristics:
        lines.extend(["", "Характеристики:"])
        for item in characteristics:
            label = str(item.get("title") or item.get("slug") or "").strip()
            value = item.get("display_value")
            if value in (None, ""):
                value = item.get("value")
            if label and value not in (None, ""):
                lines.append(f"• {label}: {value}")

    description = str(draft.get("description") or "").strip()
    if description:
        lines.extend(["", "Описание:", description])

    owner_phone = str(draft.get("owner_phone") or draft.get("phone") or "").strip()
    if owner_phone:
        lines.extend(["", f"Телефон собственника: {owner_phone}"])

    url = str(draft.get("url") or "").strip()
    if url:
        lines.extend(["", f"Ссылка: {url}"])

    return "\n".join(lines).strip()

def _split_text(text, limit=3500):
    text = str(text or "").strip()
    if not text:
        return ["Объявление без текстовых данных."]

    chunks = []
    while len(text) > limit:
        split_at = text.rfind("\n", 0, limit)
        if split_at < limit // 2:
            split_at = text.rfind(" ", 0, limit)
        if split_at < limit // 2:
            split_at = limit
        chunks.append(text[:split_at].strip())
        text = text[split_at:].strip()

    if text:
        chunks.append(text)
    return chunks


def _validate_public_photo_url(url):
    parts = urlsplit(url)

    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError("Допустимы только HTTP(S)-ссылки на фотографии.")

    if parts.username or parts.password:
        raise ValueError("Ссылки с логином или паролем запрещены.")

    host = parts.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        raise ValueError("Локальные адреса запрещены.")

    try:
        port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
        if port not in (80, 443):
            raise ValueError("Нестандартные порты запрещены.")

        records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = {
            ipaddress.ip_address(record[4][0].split("%")[0])
            for record in records
        }
    except ValueError:
        raise
    except OSError as exc:
        raise ValueError("Не удалось проверить адрес фотографии.") from exc

    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("Адрес фотографии должен быть публичным.")


def _safe_upload_url(value, base_url=None):
    """Оставляет в URL только безопасные сведения о хосте и типе пути."""
    if not isinstance(value, str) or not value.strip():
        return "—"

    try:
        resolved = urljoin(base_url, value) if base_url else value
        parts = urlsplit(resolved)
        host = parts.hostname or "unknown-host"
        try:
            ipaddress.ip_address(host)
            host = "<ip-host>"
        except ValueError:
            labels = host.lower().rstrip(".").split(".")
            host = ".".join(labels[-2:]) if len(labels) > 1 else host
        safe_segments = {
            "api", "file", "files", "get", "index.php", "messages",
            "method", "photos", "save", "server", "upload",
            "upload.php", "upload_server", "v1", "v2",
        }
        path = "/".join(
            segment if segment.lower() in safe_segments else "<segment>"
            for segment in parts.path.split("/")
            if segment
        )
        return f"{parts.scheme or '—'}://{host}/" + path
    except (TypeError, ValueError):
        return "<invalid-url>"


def _upload_redirect_diagnostics(response):
    """Показывает цепочку редиректов без query, секретов и произвольных path-сегментов."""
    history = getattr(response, "history", None) or []
    hops = []

    for index, hop in enumerate(history):
        request = getattr(hop, "request", None)
        if index + 1 < len(history):
            next_request = getattr(history[index + 1], "request", None)
        else:
            next_request = getattr(response, "request", None)

        source_method = getattr(request, "method", "?")
        next_method = getattr(next_request, "method", "?")
        target = _safe_upload_url(
            hop.headers.get("Location", ""),
            getattr(hop, "url", None),
        )
        hops.append(
            f"{hop.status_code} {source_method} -> {target} "
            f"(next={next_method})"
        )

    final_request = getattr(response, "request", None)
    final_method = getattr(final_request, "method", "?")
    final_url = _safe_upload_url(
        getattr(final_request, "url", None) or getattr(response, "url", None)
    )
    redirect_text = " | ".join(hops) if hops else "none"
    return (
        f"redirects=[{redirect_text}]; "
        f"final_request={final_method} {final_url}"
    )


def _upload_response_diagnostics(response):
    """Возвращает безопасную краткую диагностику ответа upload-сервера."""
    content_type = response.headers.get("Content-Type", "—").split(";")[0][:100]
    allow = response.headers.get("Allow", "—")[:100]
    body = response.text[:1200]
    body = re.sub(r"""https?://[^\s"'<>]+""", "<url>", body)
    body = re.sub(
        r"""(?i)(["']?(?:access_token|token|hash|secret|key|signature|photo|upload_url)["']?\s*[:=]\s*["']?)([^"'&,}\s]+)""",
        r"\1<redacted>",
        body,
    )
    body = re.sub(r"\b[A-Za-z0-9_+/=-]{80,}\b", "<redacted>", body)
    body = re.sub(r"[\r\n\t]+", " ", body)
    body = re.sub(r"[^\x20-\x7E\u0400-\u04FF]", " ", body)
    body = re.sub(r"\s{2,}", " ", body).strip()[:400] or "—"
    return (
        f"HTTP {response.status_code}; Content-Type={content_type}; "
        f"Allow={allow}; {_upload_redirect_diagnostics(response)}; body={body}"
    )


def _upload_message_photo_once(token, photo, index):
    if not isinstance(photo, str) or not photo.strip():
        raise ValueError("Пустые данные фотографии.")

    photo = photo.strip()
    if photo.startswith(("https://", "http://")):
        _validate_public_photo_url(photo)

        with requests.get(
            photo,
            timeout=(10, 30),
            headers={"User-Agent": "Mozilla/5.0"},
            allow_redirects=False,
            stream=True,
        ) as response:
            if 300 <= response.status_code < 400:
                raise ValueError("Перенаправления при загрузке фотографий запрещены.")
            response.raise_for_status()

            content_type = response.headers.get(
                "Content-Type", ""
            ).split(";")[0].lower()

            extensions = {
                "image/jpeg": "jpg",
                "image/jpg": "jpg",
                "image/png": "png",
                "image/webp": "webp",
                "image/gif": "gif",
            }
            if content_type not in extensions:
                raise ValueError("Допустимы только JPEG, PNG, WebP и GIF.")

            max_photo_size = 15 * 1024 * 1024
            content_length = response.headers.get("Content-Length")
            if content_length and int(content_length) > max_photo_size:
                raise ValueError("Фотография превышает лимит 15 МБ.")

            chunks = []
            total_size = 0
            for chunk in response.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total_size += len(chunk)
                if total_size > max_photo_size:
                    raise ValueError("Фотография превышает лимит 15 МБ.")
                chunks.append(chunk)

            image_data = b"".join(chunks)
            extension = extensions[content_type]
    else:
        image_data = base64.b64decode(photo, validate=True)
        content_type = "image/jpeg"
        extension = "jpg"

    if not image_data:
        raise ValueError("Файл фотографии пуст.")

    upload_response = requests.post(
        "https://api.vk.com/method/photos.getMessagesUploadServer",
        data={
            "peer_id": VK_DB_PEER_ID,
            "access_token": token,
            "v": VK_API_VERSION,
        },
        timeout=30,
    )
    try:
        upload_response.raise_for_status()
    except requests.HTTPError as exc:
        print(
            f"VK DATABASE PHOTO {index}: ошибка получения upload URL: "
            f"{_upload_response_diagnostics(upload_response)}"
        )
        raise ValueError(
            f"photos.getMessagesUploadServer вернул HTTP {upload_response.status_code}."
        ) from exc

    try:
        upload_payload = upload_response.json()
    except ValueError as exc:
        print(
            f"VK DATABASE PHOTO {index}: некорректный JSON upload API: "
            f"{_upload_response_diagnostics(upload_response)}"
        )
        raise ValueError("VK вернул некорректный JSON при запросе upload URL.") from exc

    if not isinstance(upload_payload, dict):
        raise ValueError("VK вернул неожиданный формат ответа upload API.")

    if "error" in upload_payload:
        error = upload_payload["error"]
        if isinstance(error, dict):
            raise ValueError(
                f"photos.getMessagesUploadServer: "
                f"{error.get('error_msg', 'ошибка VK API')}"
            )
        raise ValueError("photos.getMessagesUploadServer: некорректный объект ошибки VK.")

    upload_data = upload_payload.get("response")
    upload_url = upload_data.get("upload_url") if isinstance(upload_data, dict) else None
    if not isinstance(upload_url, str) or not upload_url.startswith("https://"):
        raise ValueError("VK не вернул корректный HTTPS-адрес загрузки фотографии.")

    print(
        f"VK DATABASE PHOTO {index}: uploading file "
        f"size={len(image_data)} bytes; Content-Type={content_type}"
    )
    file_response = requests.post(
        upload_url,
        files={
            "photo": (
                f"database_{index}.{extension}",
                image_data,
                content_type,
            )
        },
        timeout=60,
    )
    if getattr(file_response, "history", None):
        print(
            f"VK DATABASE PHOTO {index}: upload redirect diagnostics: "
            f"{_upload_redirect_diagnostics(file_response)}"
        )
    try:
        file_response.raise_for_status()
    except requests.HTTPError as exc:
        print(
            f"VK DATABASE PHOTO {index}: upload endpoint отклонил файл: "
            f"{_upload_response_diagnostics(file_response)}"
        )
        raise ValueError(
            f"Сервер загрузки VK вернул HTTP {file_response.status_code}."
        ) from exc

    try:
        file_payload = file_response.json()
    except ValueError as exc:
        print(
            f"VK DATABASE PHOTO {index}: некорректный JSON upload endpoint: "
            f"{_upload_response_diagnostics(file_response)}"
        )
        raise ValueError("Сервер загрузки VK вернул некорректный JSON.") from exc

    if not isinstance(file_payload, dict):
        raise ValueError("Сервер загрузки VK вернул неожиданный формат ответа.")

    if file_payload.get("error"):
        raise ValueError("Ошибка загрузки файла на сервер VK.")

    server_value = file_payload.get("server")
    photo_value = file_payload.get("photo")
    hash_value = file_payload.get("hash")
    if (
        isinstance(server_value, bool)
        or not isinstance(server_value, (int, str))
        or not str(server_value).strip()
        or not isinstance(photo_value, str)
        or not photo_value.strip()
        or not isinstance(hash_value, str)
        or not hash_value.strip()
    ):
        print(
            f"VK DATABASE PHOTO {index}: неполный ответ upload endpoint: "
            f"{_upload_response_diagnostics(file_response)}"
        )
        raise ValueError(
            "VK вернул неполные или пустые данные фотографии "
            "(server/photo/hash); вызов photos.saveMessagesPhoto отменён."
        )

    save_response = requests.post(
        "https://api.vk.com/method/photos.saveMessagesPhoto",
        data={
            "server": server_value,
            "photo": photo_value,
            "hash": hash_value,
            "access_token": token,
            "v": VK_API_VERSION,
        },
        timeout=30,
    )
    save_response.raise_for_status()
    save_payload = save_response.json()

    if "error" in save_payload:
        error = save_payload["error"]
        raise ValueError(
            f"photos.saveMessagesPhoto: {error.get('error_msg', 'ошибка VK API')}"
        )

    saved_photos = save_payload.get("response") or []
    if not saved_photos:
        raise ValueError("VK не сохранил фотографию.")

    saved = saved_photos[0]
    owner_id = saved.get("owner_id")
    photo_id = saved.get("id")
    if owner_id is None or photo_id is None:
        raise ValueError("VK вернул неполные данные сохранённой фотографии.")

    return f"photo{owner_id}_{photo_id}"


def _upload_message_photo(token, photo, index):
    last_error = None

    for attempt in range(1, 4):
        try:
            attachment = _upload_message_photo_once(token, photo, index)

            if attempt > 1:
                print(
                    f"VK DATABASE PHOTO {index}: "
                    f"успешно загружено с попытки {attempt}/3"
                )

            return attachment

        except Exception as exc:
            last_error = exc
            print(
                f"VK DATABASE PHOTO {index}, попытка {attempt}/3: "
                f"{type(exc).__name__}: {str(exc)[:200]}"
            )

            if attempt < 3:
                time.sleep(attempt)

    raise last_error




def _send_vk_message(token, text, attachments=None):
    payload = {
        "peer_id": VK_DB_PEER_ID,
        "random_id": uuid.uuid4().int % 2147483647,
        "message": text,
        "access_token": token,
        "v": VK_API_VERSION,
        "group_id": int(VK_DB_GROUP_ID),
    }
    if attachments:
        payload["attachment"] = ",".join(attachments)

    response = requests.post(
        "https://api.vk.com/method/messages.send",
        data=payload,
        timeout=30,
    )
    response.raise_for_status()

    try:
        result = response.json()
    except ValueError as exc:
        raise VKSendUnknown("VK вернул некорректный JSON после отправки.") from exc

    if "error" in result:
        error = result["error"]
        raise VKAPIError(
            f"VK API ({error.get('error_code', 'unknown')}): "
            f"{error.get('error_msg', 'ошибка messages.send')}"
        )

    if not result.get("response"):
        raise VKSendUnknown("VK не вернул ID отправленного сообщения.")

    return result["response"]

def _send_database_draft(tg_token, chat_id, draft_id, draft):
    token = _token()
    if not token:
        return _telegram_send(
            tg_token, chat_id,
            "Не задан VK_TOKEN или VK_ACCESS_TOKEN. Объявление пока не отправлено.",
        )

    if not VK_DB_GROUP_ID.isdigit() or int(VK_DB_GROUP_ID) <= 0:
        return _telegram_send(
            tg_token, chat_id,
            "Некорректный VK_DB_GROUP_ID. Объявление пока не отправлено.",
        )

    with _DB_SEND_LOCK:
        if draft.get("status") != "editing":
            return _telegram_send(
                tg_token, chat_id,
                "Отправка этого черновика уже запущена или завершена. "
                "Повторная отправка заблокирована.",
            )
        draft["status"] = "sending"

    attachments = []
    failed_photos = 0
    photos = draft.get("photos") or []

    for index, photo in enumerate(photos[:10], start=1):
        try:
            attachments.append(_upload_message_photo(token, photo, index))
        except Exception as exc:
            failed_photos += 1
            print(
                f"VK DATABASE PHOTO {index} FAILED: "
                f"{type(exc).__name__}: {str(exc)[:250]}"
            )

    chunks = _split_text(_render_database_listing(draft))
    sent_count = 0

    for index, chunk in enumerate(chunks):
        try:
            _send_vk_message(
                token,
                chunk,
                attachments if index == 0 else None,
            )
            sent_count += 1
        except VKAPIError as exc:
            if sent_count:
                draft["status"] = "send_unknown"
                return _telegram_send(
                    tg_token, chat_id,
                    "Часть текста уже отправлена, а следующий фрагмент отклонён VK.\n"
                    "Повторная отправка заблокирована. Проверь чат «Домики 3.0» вручную.\n"
                    f"Ошибка: {str(exc)[:300]}",
                )
            draft["status"] = "editing"
            return _telegram_send(
                tg_token, chat_id,
                f"VK явно отклонил отправку: {str(exc)[:400]}\n"
                "Черновик сохранён, его можно исправить и отправить повторно.",
                _editor_keyboard(draft_id, draft),
            )
        except Exception as exc:
            draft["status"] = "send_unknown"
            return _telegram_send(
                tg_token, chat_id,
                "Не удалось достоверно определить результат отправки в VK.\n"
                "Повторная отправка заблокирована, чтобы не создать дубль. "
                "Проверь чат «Домики 3.0» вручную.\n"
                f"Ошибка: {type(exc).__name__}: {str(exc)[:250]}",
            )
    draft["status"] = "sent"
    message = (
        "Объявление отправлено в базу VK — чат «Домики 3.0».\n"
        f"Текстовых сообщений: {sent_count}.\n"
        f"Фотографий загружено: {len(attachments)} из {len(photos)}."
    )
    if failed_photos:
        message += f"\nНе удалось загрузить фотографий: {failed_photos}."
    return complete_destination(tg_token, chat_id, draft, message, "vkdb|", _telegram_send)


def handle_vkdb_callback(callback_query, tg_token):
    if not is_vkdb_callback(callback_query):
        return None

    callback_id = callback_query.get("id")
    parts = callback_query["data"].split("|")
    message = callback_query.get("message") or {}
    chat_id = str((message.get("chat") or {}).get("id", ""))
    action = parts[1] if len(parts) > 1 else ""
    draft_id = parts[2] if len(parts) > 2 else ""

    if callback_id:
        try:
            requests.post(
                f"https://api.telegram.org/bot{tg_token}/answerCallbackQuery",
                json={"callback_query_id": callback_id},
                timeout=15,
            )
        except requests.RequestException:
            pass

    draft = _DB_DRAFTS.get(draft_id)
    if not draft or draft["chat_id"] != chat_id:
        return _telegram_send(
            tg_token, chat_id,
            "Черновик базы не найден. Возможно, бот был перезапущен.",
        )

    control = draft.get("_telegram_control")
    clicked_id = message.get("message_id")
    if control and isinstance(clicked_id, int) and clicked_id != control.get("message_id"):
        return _telegram_send(tg_token, chat_id, "Это меню устарело. Открой последнее объявление.")

    if action == "menu" and draft.get("_telegram_control"):
        _DB_PENDING_EDITS.pop(chat_id, None)
        draft.pop("_clear_confirmation", None)
        return return_to_main(tg_token, chat_id, draft, _telegram_send)

    if action == "open":
        if draft["status"] != "editing":
            return _telegram_send(tg_token, chat_id, "Этот черновик уже отправляется или отправлен.")
        _DB_PENDING_EDITS.pop(chat_id, None)
        draft.pop("_clear_confirmation", None)
        return _show_database_editor(
            tg_token, chat_id, draft,
            _editor_text(draft),
            _editor_keyboard(draft_id, draft),
        )

    if action == "edit" and len(parts) == 4:
        field = parts[3]
        if field not in _DB_FIELDS:
            return _telegram_send(tg_token, chat_id, "Неизвестное поле.")
        if draft["status"] != "editing":
            return _telegram_send(tg_token, chat_id, "Этот черновик сейчас нельзя редактировать.")
        _DB_PENDING_EDITS[chat_id] = (draft_id, field)
        return _show_database_editor(
            tg_token, chat_id, draft,
            f"✏️ {_DB_UI_LABELS[field]}\nСейчас: {_ui_value(draft.get(field), 300) or '—'}\n\n"
            + ("Отправь новое значение сообщением или выбери вариант ниже.\n"
               if field in _DB_QUICK else "Отправь новое значение одним сообщением.\n")
            + "Чтобы очистить поле, отправь символ —.",
            _db_edit_keyboard(draft_id, field),
        )

    if action == "quick" and len(parts) == 5:
        field, choice = parts[3:5]
        value = _DB_QUICK.get(field, {}).get(choice)
        if draft["status"] != "editing" or value is None or _DB_PENDING_EDITS.get(chat_id) != (draft_id, field):
            return _telegram_send(tg_token, chat_id, "Этот выбор устарел. Открой актуальный черновик.")
        return handle_vkdb_message(chat_id, value, tg_token)

    if action == "char" and len(parts) == 4:
        try:
            index = int(parts[3])
            item = draft["characteristics"][index]
        except (ValueError, IndexError, TypeError):
            return _telegram_send(tg_token, chat_id, "Характеристика не найдена.")
        if draft["status"] != "editing":
            return _telegram_send(tg_token, chat_id, "Этот черновик сейчас нельзя редактировать.")
        label = item.get("title") or item.get("slug") or f"Характеристика {index + 1}"
        _DB_PENDING_EDITS[chat_id] = (draft_id, f"char:{index}")
        return _show_database_editor(
            tg_token, chat_id, draft,
            f"Отправь новое значение характеристики «{label}».\n"
            "Чтобы очистить значение, отправь символ —.",
            _db_back_keyboard(draft_id),
        )

    if action == "photo_add":
        if draft["status"] != "editing":
            return _telegram_send(tg_token, chat_id, "Этот черновик сейчас нельзя редактировать.")
        _DB_PENDING_EDITS[chat_id] = (draft_id, "photo_add")
        return _show_database_editor(
            tg_token, chat_id, draft,
            "📷 Отправь прямую HTTP(S)-ссылку на фотографию. Максимум 10 фото.",
            _db_back_keyboard(draft_id),
        )

    if action == "photo_remove":
        if draft["status"] != "editing":
            return _telegram_send(tg_token, chat_id, "Этот черновик сейчас нельзя редактировать.")
        if not draft.get("photos"):
            return _telegram_send(tg_token, chat_id, "В черновике нет фотографий.")
        _DB_PENDING_EDITS[chat_id] = (draft_id, "photo_remove")
        return _show_database_editor(
            tg_token, chat_id, draft,
            "Отправь номер фотографии, которую нужно удалить (начиная с 1).\n"
            f"Сейчас фотографий: {len(draft['photos'])}.",
            _db_back_keyboard(draft_id),
        )

    if action == "photo_clear":
        if draft["status"] != "editing":
            return _telegram_send(tg_token, chat_id, "Этот черновик сейчас нельзя редактировать.")
        _DB_PENDING_EDITS.pop(chat_id, None)
        photos = tuple(draft.get("photos") or [])
        if not photos:
            return _show_database_editor(tg_token, chat_id, draft, "В черновике нет фотографий.",
                                  _editor_keyboard(draft_id, draft))
        nonce = uuid.uuid4().hex[:8]
        draft["_clear_confirmation"] = (nonce, photos)
        return _show_database_editor(
            tg_token, chat_id, draft,
            f"🗑 Удалить все {len(photos)} фото из этого черновика? Уже отправленные сообщения не изменятся.",
            [
                [_button("🗑 Да, очистить", f"vkdb|clear_ok|{draft_id}|{nonce}")],
                [_button("⬅️ Назад, оставить фото", f"vkdb|open|{draft_id}")],
            ],
        )

    if action == "clear_ok" and len(parts) == 4:
        cleared = False
        with _DB_SEND_LOCK:
            confirmation = draft.get("_clear_confirmation")
            if (draft["status"] == "editing" and confirmation
                    and confirmation == (parts[3], tuple(draft.get("photos") or []))):
                draft.pop("_clear_confirmation", None)
                draft["photos"] = []
                cleared = True
        if not cleared:
            return _telegram_send(tg_token, chat_id, "Подтверждение устарело. Открой актуальный черновик.")
        return _show_database_editor(
            tg_token, chat_id, draft, "Фото удалены из черновика.\n\n" + _editor_text(draft),
            _editor_keyboard(draft_id, draft),
        )

    if action == "send":
        if draft["status"] != "editing":
            return _telegram_send(
                tg_token, chat_id,
                "Этот черновик уже отправляется, отправлен или ожидает проверки результата.",
            )
        _DB_PENDING_EDITS.pop(chat_id, None)
        return _send_database_draft(tg_token, chat_id, draft_id, draft)

    if action == "cancel":
        if draft["status"] != "editing":
            return _telegram_send(tg_token, chat_id, "Отменить этот черновик уже нельзя.")
        _DB_DRAFTS.pop(draft_id, None)
        _DB_PENDING_EDITS.pop(chat_id, None)
        return complete_destination(tg_token, chat_id, draft, "Черновик базы отменён.", "vkdb|", _telegram_send)

    return _telegram_send(tg_token, chat_id, "Неизвестная команда базы VK.")


def handle_vkdb_message(chat_id, text, tg_token):
    chat_id = str(chat_id)
    pending = _DB_PENDING_EDITS.get(chat_id)
    if not pending:
        return None

    draft_id, field = pending
    draft = _DB_DRAFTS.get(draft_id)

    if not draft:
        _DB_PENDING_EDITS.pop(chat_id, None)
        return _telegram_send(tg_token, chat_id, "Черновик базы не найден. Начни подготовку заново.")

    if draft["status"] != "editing":
        _DB_PENDING_EDITS.pop(chat_id, None)
        return _telegram_send(tg_token, chat_id, "Этот черновик сейчас нельзя редактировать.")

    value = str(text or "").strip()
    if not value:
        return _telegram_send(tg_token, chat_id, "Пустое значение. Отправь значение ещё раз.")

    _DB_PENDING_EDITS.pop(chat_id, None)

    if value == "—":
        value = ""

    if field == "photo_add":
        if not value.startswith(("https://", "http://")):
            _DB_PENDING_EDITS[chat_id] = (draft_id, field)
            return _telegram_send(tg_token, chat_id, "Нужна прямая HTTP(S)-ссылка на фотографию.")
        if len(draft["photos"]) >= 10:
            return _show_database_editor(
                tg_token, chat_id, draft,
                "Уже добавлено 10 фотографий — это максимальное количество.\n\n"
                + _editor_text(draft),
                _editor_keyboard(draft_id, draft),
            )
        draft["photos"].append(value)

    elif field == "photo_remove":
        if not value.isdigit():
            _DB_PENDING_EDITS[chat_id] = (draft_id, field)
            return _telegram_send(tg_token, chat_id, "Отправь номер фотографии цифрами.")
        index = int(value) - 1
        if index < 0 or index >= len(draft["photos"]):
            _DB_PENDING_EDITS[chat_id] = (draft_id, field)
            return _telegram_send(
                tg_token, chat_id,
                f"Номер должен быть от 1 до {len(draft['photos'])}.",
            )
        draft["photos"].pop(index)

    elif field.startswith("char:"):
        try:
            index = int(field.split(":", 1)[1])
            item = draft["characteristics"][index]
        except (ValueError, IndexError, TypeError):
            return _telegram_send(tg_token, chat_id, "Характеристика не найдена.")
        item["value"] = value
        item["display_value"] = value

    elif field in _DB_FIELDS:
        if field == "price":
            value = _normalize_price(value)
        draft[field] = value[:4000]

    else:
        return _telegram_send(tg_token, chat_id, "Неизвестное поле редактора.")

    return _show_database_editor(
        tg_token, chat_id, draft,
        "Изменение сохранено в черновике.\n\n" + _editor_text(draft),
        _editor_keyboard(draft_id, draft),
    )