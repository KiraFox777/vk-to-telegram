import base64
import logging
import ipaddress
import os
import re
import socket
import uuid
import threading
import time
from urllib.parse import urljoin, urlsplit

import requests

from property_catalog import (
    create_or_update_property_from_draft, get_property_vk_publications,
    claim_source_listing_vk_delivery, get_source_listing_vk_status,
    set_source_listing_vk_status, set_catalog_vk_delivery_source_status,
)
from vk_action_policy import vk_actions_enabled
from listing_format import extract_rooms, filter_characteristics, format_rooms


logger = logging.getLogger(__name__)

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


def _telegram_send(token, chat_id, text, keyboard=None, *, allow_redirects=False):
    payload = {"chat_id": chat_id, "text": text}
    if keyboard:
        payload["reply_markup"] = {"inline_keyboard": keyboard}
    return requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json=payload,
        timeout=30,
        allow_redirects=allow_redirects,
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

    for draft_id, draft in _DB_DRAFTS.items():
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
        "property_id": result.get("property_id"),
        "property_source_listing_id": result.get("property_source_listing_id"),
        "catalog_user_id": result.get("catalog_user_id"),
    }
    _DB_DRAFTS[draft_id] = draft
    return draft_id

def send_database_prepare_message(token, chat_id, result):
    existing = _find_existing_database_draft(chat_id, result)

    if existing:
        draft_id, draft = existing
        for key in ("property_id", "property_source_listing_id", "catalog_user_id"):
            if result.get(key) is not None:
                draft[key] = result[key]
        status = draft.get("status")

        if status == "editing":
            return _telegram_send(
                token,
                chat_id,
                "Это объявление уже есть в черновиках базы. "
                "Продолжаем работу с существующим черновиком.",
                [
                    [
                        _button("✏️ Открыть черновик", f"vkdb|open|{draft_id}"),
                        _button("📥 Добавить в БД", f"vkdb|send|{draft_id}"),
                    ],
                    [_button("Отмена", f"vkdb|cancel|{draft_id}")],
                ],
            )

        if status == "sent":
            return _telegram_send(
                token,
                chat_id,
                "Это объявление уже отправлено в базу VK. "
                "Повторный черновик не создан.",
            )

        if status == "sending":
            return _telegram_send(
                token,
                chat_id,
                "Это объявление уже отправляется в базу VK. "
                "Новый черновик не создан.",
            )

        if status == "send_unknown":
            return _telegram_send(
                token,
                chat_id,
                "Результат отправки этого объявления в VK требует ручной проверки. "
                "Новый черновик не создан, повторная отправка не запускается. "
                "Проверь чат «Домики 3.0».",
            )

    draft_id = _create_database_draft(chat_id, result)
    return _telegram_send(
        token,
        chat_id,
        "Объявление обработано. Добавить его в базу VK?",
        [
            [
                _button("📥 Добавить в БД", f"vkdb|send|{draft_id}"),
                _button("✏️ Редактировать", f"vkdb|open|{draft_id}"),
            ],
            [_button("Отмена", f"vkdb|cancel|{draft_id}")],
        ],
    )

def is_vkdb_callback(callback_query):
    data = callback_query.get("data", "")
    return isinstance(data, str) and data.startswith("vkdb|")


def _editor_keyboard(draft_id, draft):
    keyboard = []
    fields = list(_DB_FIELDS.items())

    for index in range(0, len(fields), 2):
        row = []
        for key, label in fields[index:index + 2]:
            row.append(_button(label, f"vkdb|edit|{draft_id}|{key}"))
        keyboard.append(row)

    characteristics = filter_characteristics(draft.get("characteristics"))
    draft["characteristics"] = characteristics
    for index, item in enumerate(characteristics):
        if not isinstance(item, dict):
            continue
        label = str(item.get("title") or item.get("slug") or f"Характеристика {index + 1}")
        label = label[:28]
        keyboard.append([
            _button(f"Характеристика: {label}", f"vkdb|char|{draft_id}|{index}")
        ])

    keyboard.extend([
        [
            _button("➕ Добавить фото URL", f"vkdb|photo_add|{draft_id}"),
            _button("➖ Удалить фото", f"vkdb|photo_remove|{draft_id}"),
        ],
        [_button("🗑 Очистить все фото", f"vkdb|photo_clear|{draft_id}")],
        [
            _button("📥 Добавить в БД", f"vkdb|send|{draft_id}"),
            _button("Отмена", f"vkdb|cancel|{draft_id}"),
        ],
    ])
    return keyboard


def _editor_text(draft):
    lines = ["Редактор объявления для базы VK:"]
    for key, label in _DB_FIELDS.items():
        if key == "price":
            value = _normalize_price(draft.get(key))
            draft[key] = value
        elif key == "owner_phone":
            value = str(draft.get("owner_phone") or draft.get("phone") or "").strip()
        else:
            value = str(draft.get(key) or "").strip()
        if key == "rooms":
            value = format_rooms(value) or value
        lines.append(f"{label}: {value or '—'}")

    lines.append("")
    lines.append("Характеристики:")
    characteristics = filter_characteristics(draft.get("characteristics"))
    draft["characteristics"] = characteristics
    if characteristics:
        for item in characteristics:
            label = item.get("title") or item.get("slug") or "Характеристика"
            value = item.get("display_value")
            if value in (None, ""):
                value = item.get("value")
            lines.append(f"{label}: {value if value not in (None, '') else '—'}")
    else:
        lines.append("—")

    lines.extend([
        "",
        f"Фотографий: {len(draft.get('photos') or [])} из 10",
        "Фотографии отправляются в исходном порядке.",
    ])
    return "\n".join(lines)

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
        allow_redirects=False,
    )
    if 300 <= upload_response.status_code < 400:
        raise ValueError("Перенаправления VK API при получении upload URL запрещены.")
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
        allow_redirects=False,
    )
    if 300 <= file_response.status_code < 400:
        raise ValueError("Перенаправления сервера загрузки VK запрещены.")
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
        allow_redirects=False,
    )
    if 300 <= save_response.status_code < 400:
        raise ValueError("Перенаправления VK API при сохранении фотографии запрещены.")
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




def _edit_vk_message(token, message_id, text, attachments=None):
    """Edit one existing VK wall message; never fall back to creating a new post."""
    payload = {
        "peer_id": VK_DB_PEER_ID,
        "message_id": int(message_id),
        "message": text,
        "access_token": token,
        "v": VK_API_VERSION,
        "group_id": int(VK_DB_GROUP_ID),
        "attachment": ",".join(attachments or []),
    }
    response = requests.post(
        "https://api.vk.com/method/messages.edit",
        data=payload,
        timeout=30,
        allow_redirects=False,
    )
    if 300 <= response.status_code < 400:
        raise VKSendUnknown("VK returned a redirect while editing a message")
    response.raise_for_status()
    try:
        body = response.json()
    except ValueError as exc:
        raise VKSendUnknown("VK returned invalid JSON while editing a message") from exc
    if not isinstance(body, dict):
        raise VKSendUnknown("VK returned an invalid edit response")
    if "error" in body:
        error = body["error"]
        raise VKAPIError(
            f"VK API ({error.get('error_code', 'unknown')}): "
            f"{error.get('error_msg', 'messages.edit failed')}"
        )
    if body.get("response") != 1:
        raise VKSendUnknown("VK did not confirm the message edit")
    return True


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
        allow_redirects=False,
    )
    if 300 <= response.status_code < 400:
        raise VKSendUnknown("VK returned a redirect while sending a message")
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

def _persist_catalog_vk_status(
    draft, status, *, error=None, message_ids=None, expected_statuses=None,
    publication_mode=None,
):
    source_listing_id = draft.get("property_source_listing_id")
    if not source_listing_id:
        return True
    try:
        delivery_id = draft.get("_catalog_vk_delivery_id")
        worker_id = draft.get("_catalog_vk_worker_id")
        if delivery_id and worker_id:
            return set_catalog_vk_delivery_source_status(
                delivery_id, worker_id, source_listing_id,
                status=status, error=error, message_ids=message_ids or [],
                expected_outbox_statuses=["sending"],
                publication_mode=publication_mode or draft.get("_vk_publication_mode") or "send",
            )
        return set_source_listing_vk_status(
            source_listing_id, status=status, error=error,
            message_ids=message_ids or [],
            expected_statuses=expected_statuses,
            publication_mode=publication_mode or draft.get("_vk_publication_mode") or "send",
        )
    except Exception:
        print("PROPERTY CATALOG VK STATUS UPDATE FAILED:", status)
        return False


def _refresh_catalog_from_database_draft(draft):
    source_listing_id = draft.get("property_source_listing_id")
    catalog_user_id = draft.get("catalog_user_id")
    if not source_listing_id or not catalog_user_id:
        return True
    payload = {
        "source_url": draft.get("url"),
        "title": draft.get("title"),
        "description": draft.get("description"),
        "price": draft.get("price"),
        "address": draft.get("address"),
        "district": draft.get("district"),
        "rooms": draft.get("rooms"),
        "area": draft.get("area"),
        "floor": draft.get("floor"),
        "total_floors": draft.get("total_floors"),
        "phone": draft.get("owner_phone"),
        "photos_count": len(draft.get("photos") or []),
    }
    updated = create_or_update_property_from_draft(
        user_id=int(catalog_user_id), draft=payload,
    )
    draft["property_id"] = updated["property_id"]
    draft["property_source_listing_id"] = updated["source_listing_id"]
    return True


def _database_send_result(notify, tg_token, chat_id, draft, text, keyboard=None):
    if notify:
        return _telegram_send(tg_token, chat_id, text, keyboard)
    return {
        "status": draft.get("status") or "unknown",
        "text": text,
        "vk_message_ids": list(draft.get("_vk_message_ids") or []),
        "publication_mode": draft.get("_vk_publication_mode") or "send",
        "vk_error": draft.get("_vk_error"),
    }


def _send_database_draft(tg_token, chat_id, draft_id, draft, *, notify=True):
    def persist_status(*args, **kwargs):
        draft["_vk_error"] = kwargs.get("error")
        return _persist_catalog_vk_status(*args, **kwargs)

    try:
        _refresh_catalog_from_database_draft(draft)
    except Exception:
        draft["status"] = "editing"
        persist_status(
            draft, "error", error="PostgreSQL catalog update failed before VK send",
        )
        return _database_send_result(
            notify, tg_token, chat_id, draft,
            "Не удалось обновить карточку объекта в PostgreSQL. "
            "В VK ничего не отправлял.",
        )

    source_listing_id = draft.get("property_source_listing_id")
    property_id = draft.get("property_id")
    outbox_managed = bool(
        draft.get("_catalog_vk_outbox_managed")
        and draft.get("_catalog_vk_delivery_id")
        and draft.get("_catalog_vk_worker_id")
    )
    if property_id and source_listing_id and not outbox_managed:
        try:
            previous_publications = get_property_vk_publications(
                property_id, exclude_source_listing_id=source_listing_id,
            )
        except Exception:
            return _database_send_result(
                notify, tg_token, chat_id, draft,
                "Не удалось проверить существующие публикации объекта в VK. "
                "Повторную отправку не запускал.",
            )
        if previous_publications:
            draft["status"] = "blocked"
            persist_status(
                draft, "blocked",
                error="Existing VK publication for this property; update workflow required",
            )
            return _database_send_result(notify, tg_token, chat_id, draft, "Объект обновлён в PostgreSQL, но для него уже есть публикация в VK. "
                "Чтобы не создать дубль, повторную карточку не отправлял. "
                "Обновление существующего сообщения VK подключим отдельным шагом.",
            )


    if not vk_actions_enabled():
        draft["status"] = "blocked"
        persist_status(
            draft, "blocked", error="VK writes are disabled by runtime policy",
        )
        return _database_send_result(notify, tg_token, chat_id, draft, "Сохранение в PostgreSQL выполнено, но отправка в VK сейчас отключена "
            "настройкой безопасности. Черновик и статус сохранены.",
        )

    token = _token()
    if not token:
        draft["status"] = "editing"
        persist_status(draft, "error", error="VK token is not configured")
        return _database_send_result(notify, tg_token, chat_id, draft, "Не задан VK_TOKEN или VK_ACCESS_TOKEN. Объявление пока не отправлено.",
        )

    if not VK_DB_GROUP_ID.isdigit() or int(VK_DB_GROUP_ID) <= 0:
        draft["status"] = "editing"
        persist_status(draft, "error", error="VK_DB_GROUP_ID is invalid")
        return _database_send_result(notify, tg_token, chat_id, draft, "Некорректный VK_DB_GROUP_ID. Объявление пока не отправлено.",
        )

    if not source_listing_id:
        return _database_send_result(
            notify, tg_token, chat_id, draft,
            "Не найдена связь с объявлением в PostgreSQL. В VK ничего не отправлял.",
        )
    with _DB_SEND_LOCK:
        if draft.get("status") != "editing":
            return _database_send_result(notify, tg_token, chat_id, draft, "Отправка этого черновика уже запущена или завершена. "
                "Повторная отправка заблокирована.",
            )
        draft["status"] = "sending"

    if outbox_managed:
        # team_worker_api has already claimed the outbox row and atomically
        # moved the linked source listing to sending under that live lease.
        # Do not attempt a second legacy source-listing claim here.
        claim = {"claimed": True, "status": "sending", "error": None}
    else:
        try:
            claim = claim_source_listing_vk_delivery(source_listing_id)
        except Exception:
            draft["status"] = "editing"
            return _database_send_result(
                notify, tg_token, chat_id, draft,
                "Не удалось атомарно зарезервировать отправку в PostgreSQL. В VK ничего не отправлял.",
            )
    if claim is None:
        draft["status"] = "editing"
        return _database_send_result(
            notify, tg_token, chat_id, draft,
            "Связь с объявлением в PostgreSQL не найдена. В VK ничего не отправлял.",
        )
    if not claim["claimed"]:
        current_status = claim["status"]
        draft["status"] = current_status
        notes = {
            "sent": "Объявление уже отправлено в VK. Повторную отправку заблокировал.",
            "sending": "Отправка в VK уже выполняется. Повтор заблокирован.",
            "unknown": "Результат предыдущей отправки в VK неизвестен. Сначала проверь чат «Домики 3.0» вручную.",
            "blocked": "Отправка этого объявления заблокирована политикой безопасности.",
        }
        return _database_send_result(
            notify, tg_token, chat_id, draft,
            notes.get(current_status, "Отправка уже обработана или требует проверки. Повтор заблокирован."),
        )

    photos = draft.get("photos") or []
    preuploaded = draft.get("_vk_preuploaded_attachments")
    if isinstance(preuploaded, list):
        attachments = [str(value) for value in preuploaded if str(value).strip()]
        photo_stats = draft.get("_vk_photo_stats") or {}
        failed_photos = int(photo_stats.get("failed") or 0)
        expected_photos = int(
            photo_stats.get("expected") or (len(attachments) + failed_photos)
        )
    else:
        attachments = []
        failed_photos = 0
        expected_photos = len(photos[:10])
        for index, photo in enumerate(photos[:10], start=1):
            try:
                attachments.append(_upload_message_photo(token, photo, index))
            except Exception as exc:
                failed_photos += 1
                print(
                    f"VK DATABASE PHOTO {index} FAILED: "
                    f"{type(exc).__name__}: {str(exc)[:250]}"
                )

    draft["_vk_photo_stats"] = {
        "expected": expected_photos,
        "uploaded": len(attachments),
        "failed": failed_photos,
    }
    chunks = _split_text(_render_database_listing(draft))
    sent_count = 0
    message_ids = []
    publication_mode = "send"

    # A recent publication can be edited in place. VK's edit endpoint is used
    # only when every existing text part maps one-to-one to the new text parts;
    # otherwise the operation is blocked rather than leaving stale fragments or
    # creating a duplicate publication.
    if draft.get("_catalog_vk_outbox_managed"):
        try:
            previous_vk = get_source_listing_vk_status(source_listing_id)
        except Exception as exc:
            logger.warning(
                "VK_PREVIOUS_PUBLICATION_LOOKUP_FAILED error_type=%s",
                type(exc).__name__,
            )
            previous_vk = None
        if not isinstance(previous_vk, dict):
            draft["status"] = "error"
            persist_status(
                draft, "error",
                error="Could not verify the previous VK publication before sending",
                expected_statuses=["sending"],
            )
            return _database_send_result(
                notify, tg_token, chat_id, draft,
                "Не удалось проверить предыдущую публикацию в VK. Новую отправку не запускал.",
            )

        sent_at_value = previous_vk.get("sent_at")
        old_ids = [str(value) for value in (previous_vk.get("message_ids") or [])]
        if sent_at_value:
            if not old_ids:
                draft["status"] = "error"
                persist_status(
                    draft, "error",
                    error="VK publication timestamp exists but its message IDs are missing",
                    expected_statuses=["sending"],
                )
                return _database_send_result(
                    notify, tg_token, chat_id, draft,
                    "В базе есть время предыдущей публикации, но нет ID сообщения VK. "
                    "Повторную отправку остановил для ручной проверки.",
                )
            try:
                from datetime import datetime, timezone

                sent_at = datetime.fromisoformat(str(sent_at_value).replace("Z", "+00:00"))
                if sent_at.tzinfo is None:
                    sent_at = sent_at.replace(tzinfo=timezone.utc)
                age_seconds = (datetime.now(timezone.utc) - sent_at).total_seconds()
                if age_seconds < 0:
                    raise ValueError("publication timestamp is in the future")
                can_edit_recent = age_seconds < 24 * 60 * 60
            except (TypeError, ValueError, OverflowError):
                draft["status"] = "error"
                persist_status(
                    draft, "error",
                    error="VK publication timestamp is invalid",
                    expected_statuses=["sending"],
                )
                return _database_send_result(
                    notify, tg_token, chat_id, draft,
                    "Не удалось проверить время предыдущей публикации VK. "
                    "Новая отправка остановлена для ручной проверки.",
                )
            if can_edit_recent:
                if failed_photos:
                    draft["status"] = "blocked"
                    draft["_vk_message_ids"] = old_ids
                    draft["_vk_publication_mode"] = "edit"
                    persist_status(
                        draft, "blocked",
                        error="VK photo preparation was incomplete; recent publication was left unchanged",
                        message_ids=old_ids, publication_mode="edit",
                    )
                    return _database_send_result(
                        notify, tg_token, chat_id, draft,
                        "Не все фотографии удалось подготовить. Существующая публикация VK не изменена; "
                        "повторите сохранение после восстановления фотографий.",
                    )
                if len(old_ids) != len(chunks):
                    draft["status"] = "blocked"
                    draft["_vk_message_ids"] = old_ids
                    draft["_vk_publication_mode"] = "edit"
                    persist_status(
                        draft, "blocked",
                        error="Recent VK publication has a different number of text parts; manual reconciliation required",
                        message_ids=old_ids, publication_mode="edit",
                    )
                    return _database_send_result(
                        notify, tg_token, chat_id, draft,
                        "После изменения объявления поменялось количество текстовых частей. "
                        "Чтобы не оставить старые фрагменты и не создать дубль, "
                        "автоматическую правку остановил. Нужна ручная проверка публикации VK.",
                    )
                publication_mode = "edit"
                try:
                    for index, chunk in enumerate(chunks):
                        _edit_vk_message(
                            token, old_ids[index], chunk,
                            attachments if index == 0 else [],
                        )
                        message_ids.append(old_ids[index])
                        sent_count += 1
                except Exception as exc:
                    draft["status"] = "send_unknown"
                    draft["_vk_message_ids"] = old_ids
                    draft["_vk_publication_mode"] = "edit"
                    persist_status(
                        draft, "unknown",
                        error=f"VK edit outcome unknown ({type(exc).__name__})",
                        message_ids=old_ids, publication_mode="edit",
                    )
                    return _database_send_result(
                        notify, tg_token, chat_id, draft,
                        "Не удалось подтвердить редактирование публикации VK. "
                        "Новая публикация не создавалась во избежание дубля. "
                        "Проверь чат «Домики 3.0» вручную.",
                    )
                draft["_vk_message_ids"] = list(old_ids)
                draft["_vk_publication_mode"] = "edit"
                draft["status"] = "sent"
                if not persist_status(
                    draft, "sent", message_ids=old_ids,
                    expected_statuses=["sending"], publication_mode="edit",
                ):
                    draft["status"] = "send_unknown"
                    return _database_send_result(
                        notify, tg_token, chat_id, draft,
                        "VK подтвердил изменение, но PostgreSQL не подтвердил сохранение результата. "
                        "Повторную отправку не запускал; проверь публикацию вручную.",
                    )
                return _database_send_result(
                    notify, tg_token, chat_id, draft,
                    "Объявление обновлено в существующей публикации VK.",
                )

    for index, chunk in enumerate(chunks):
        try:
            response_id = _send_vk_message(
                token, chunk, attachments if index == 0 else None,
            )
            message_ids.append(response_id)
            draft["_vk_message_ids"] = list(message_ids)
            sent_count += 1
            # Checkpoint each accepted VK message immediately. If a later chunk
            # or the process fails, recovery can retain IDs for manual review.
            if not persist_status(
                draft, "sending", message_ids=message_ids,
                expected_statuses=["sending"],
            ):
                draft["status"] = "send_unknown"
                return _database_send_result(
                    notify, tg_token, chat_id, draft,
                    "VK принял часть публикации, но не удалось сохранить ID сообщения. "
                    "Повтор заблокирован; проверь чат «Домики 3.0» вручную.",
                )
        except VKAPIError as exc:
            if sent_count:
                draft["status"] = "send_unknown"
                persist_status(
                    draft, "unknown", error=str(exc), message_ids=message_ids,
                    expected_statuses=["sending"],
                )
                return _database_send_result(
                    notify, tg_token, chat_id, draft,
                    "Часть текста уже отправлена, а следующий фрагмент отклонён VK.\n"
                    "Повторная отправка заблокирована. Проверь чат «Домики 3.0» вручную.\n"
                    f"Ошибка: {str(exc)[:300]}",
                )
            draft["status"] = "editing"
            persist_status(
                draft, "error", error=str(exc), expected_statuses=["sending"],
            )
            return _database_send_result(notify, tg_token, chat_id, draft, f"VK явно отклонил отправку: {str(exc)[:400]}\n"
                "Карточка PostgreSQL сохранена; VK-часть можно проверить и повторить.",
                _editor_keyboard(draft_id, draft),
            )
        except Exception as exc:
            draft["status"] = "send_unknown"
            persist_status(
                draft, "unknown", error=f"{type(exc).__name__}: {str(exc)[:250]}",
                message_ids=message_ids, expected_statuses=["sending"],
            )
            return _database_send_result(notify, tg_token, chat_id, draft, "Не удалось достоверно определить результат отправки в VK.\n"
                "Повторная отправка заблокирована, чтобы не создать дубль. "
                "Проверь чат «Домики 3.0» вручную.\n"
                f"Ошибка: {type(exc).__name__}: {str(exc)[:250]}",
            )

    if not persist_status(
        draft, "sent", message_ids=message_ids, expected_statuses=["sending"],
        publication_mode=publication_mode,
    ):
        draft["status"] = "send_unknown"
        return _database_send_result(notify, tg_token, chat_id, draft, "VK принял объявление, но не удалось записать итоговый статус в PostgreSQL. "
            "Повторную отправку не запускай; проверь чат «Домики 3.0».",
        )
    draft["status"] = "sent"
    message = (
        "Объявление сохранено в PostgreSQL и отправлено в базу VK — чат «Домики 3.0».\n"
        f"Текстовых сообщений: {sent_count}.\n"
        f"Фотографий загружено: {len(attachments)} из {expected_photos}."
    )
    if failed_photos:
        message += f"\nНе удалось загрузить фотографий: {failed_photos}."
    return _database_send_result(notify, tg_token, chat_id, draft, message)


def send_catalog_listing_to_vk(draft: dict) -> dict:
    """Send a PostgreSQL-backed listing to VK without creating a legacy Telegram message."""
    result = _send_database_draft("", "", "persistent", draft, notify=False)
    result["photo_stats"] = draft.get("_vk_photo_stats") or {
        "expected": len(draft.get("photos") or []),
        "uploaded": 0,
        "failed": 0,
    }
    result["vk_message_ids"] = list(
        result.get("vk_message_ids") or draft.get("_vk_message_ids") or []
    )
    source_listing_id = draft.get("property_source_listing_id")
    # Outbox-managed sends already checkpoint source state under the live
    # outbox lease; a second read is unnecessary and can race finalization.
    if source_listing_id and not draft.get("_catalog_vk_outbox_managed"):
        try:
            durable = get_source_listing_vk_status(source_listing_id)
            if durable:
                result["status"] = durable["status"]
                result["vk_error"] = durable.get("error")
                result["vk_message_ids"] = (
                    durable.get("message_ids") or result["vk_message_ids"]
                )
        except Exception:
            result["status"] = "unknown"
    return result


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
                allow_redirects=False,
            )
        except requests.RequestException:
            pass

    draft = _DB_DRAFTS.get(draft_id)
    if not draft or draft["chat_id"] != chat_id:
        return _telegram_send(
            tg_token, chat_id,
            "Черновик базы не найден. Возможно, бот был перезапущен.",
        )

    if action == "open":
        _DB_PENDING_EDITS.pop(chat_id, None)
        if draft["status"] != "editing":
            return _telegram_send(tg_token, chat_id, "Этот черновик уже отправляется или отправлен.")
        return _telegram_send(
            tg_token, chat_id,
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
        return _telegram_send(
            tg_token, chat_id,
            f"Отправь новое значение поля «{_DB_FIELDS[field]}» одним сообщением.\n"
            "Чтобы очистить поле, отправь символ —.",
        )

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
        return _telegram_send(
            tg_token, chat_id,
            f"Отправь новое значение характеристики «{label}».\n"
            "Чтобы очистить значение, отправь символ —.",
        )

    if action == "photo_add":
        if draft["status"] != "editing":
            return _telegram_send(tg_token, chat_id, "Этот черновик сейчас нельзя редактировать.")
        _DB_PENDING_EDITS[chat_id] = (draft_id, "photo_add")
        return _telegram_send(
            tg_token, chat_id,
            "Отправь прямую HTTP(S)-ссылку на фотографию. Максимум 10 фотографий.",
        )

    if action == "photo_remove":
        if draft["status"] != "editing":
            return _telegram_send(tg_token, chat_id, "Этот черновик сейчас нельзя редактировать.")
        if not draft.get("photos"):
            return _telegram_send(tg_token, chat_id, "В черновике нет фотографий.")
        _DB_PENDING_EDITS[chat_id] = (draft_id, "photo_remove")
        return _telegram_send(
            tg_token, chat_id,
            "Отправь номер фотографии, которую нужно удалить (начиная с 1).\n"
            f"Сейчас фотографий: {len(draft['photos'])}.",
        )

    if action == "photo_clear":
        _DB_PENDING_EDITS.pop(chat_id, None)
        if draft["status"] != "editing":
            return _telegram_send(tg_token, chat_id, "Этот черновик сейчас нельзя редактировать.")
        draft["photos"] = []
        return _telegram_send(
            tg_token, chat_id,
            "Все фотографии удалены из черновика.\n\n" + _editor_text(draft),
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
        return _telegram_send(tg_token, chat_id, "Черновик базы отменён.")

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
            return _telegram_send(
                tg_token, chat_id,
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

    return _telegram_send(
        tg_token, chat_id,
        "Изменение сохранено в черновике.\n\n" + _editor_text(draft),
        _editor_keyboard(draft_id, draft),
    )