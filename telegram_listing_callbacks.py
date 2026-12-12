"""Owner-bound Telegram callbacks and persistent editor for listing control cards."""
from __future__ import annotations

import os
import base64
from concurrent.futures import ThreadPoolExecutor
import logging
import secrets
import threading
import time
from datetime import datetime, timezone
from uuid import uuid4

import requests
from requests.adapters import HTTPAdapter

from property_catalog import (
    create_or_update_property_from_draft, find_duplicate_candidates,
)
from district_options import get_district_options
from district_learning import learn_district_rule

from listing_drafts import (
    EDITABLE_LISTING_FIELDS,
    claim_listing_callback_for_telegram, claim_listing_draft_action,
    add_listing_photo_file_id, clear_listing_photo_file_ids,
    complete_pending_listing_edit, finish_listing_draft_action,
    get_listing_draft, get_pending_listing_edit,
    remove_listing_photo_file_id, replace_listing_draft_media_metadata,
    set_listing_draft_control_message, set_listing_draft_preview_token,
    set_pending_listing_edit, update_listing_draft,
)
from vk_database import send_catalog_listing_to_vk
from team_worker_api import _format_listing
from vk_action_policy import vk_actions_enabled
from media_repository import enqueue_media_assets, link_draft_media_to_property
from vk_workflow import _publish_to_vk, render_vk_post
from listing_ui_state import (
    claim_cached_navigation, refresh_listing_ui_session,
    update_listing_ui_session, invalidate_listing_ui_session,
)


_telegram_http_local = threading.local()
# Use Flask's app logger so callback diagnostics share its configured Render handler.
_logger = logging.getLogger("app")
_logger.setLevel(logging.INFO)
# Keep callback acknowledgements off the webhook's critical path without
# creating an unbounded thread for every Telegram update.
_callback_ack_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="telegram-callback-ack")


_callback_timing_local = threading.local()


def _telegram_session():
    """Reuse HTTPS connections per Gunicorn thread for Telegram API calls."""
    session = getattr(_telegram_http_local, "session", None)
    if session is None:
        session = requests.Session()
        adapter = HTTPAdapter(
            pool_connections=2,
            pool_maxsize=8,
            max_retries=0,
        )
        session.mount("https://", adapter)
        _telegram_http_local.session = session
    return session


def _telegram_post(url, *args, **kwargs):
    """Send a Telegram Bot API POST without following or accepting redirects."""
    kwargs["allow_redirects"] = False
    response = _telegram_session().post(url, *args, **kwargs)
    status_code = getattr(response, "status_code", None)
    if isinstance(status_code, int) and 300 <= status_code < 400:
        raise requests.RequestException(
            "Telegram Bot API redirect response was not followed"
        )
    return response


_FIELD_LABELS = {
    "title": "🏠 Заголовок",
    "description": "📝 Описание",
    "price": "💰 Цена",
    "address": "📍 Адрес",
    "district": "🗺 Район",
    "rooms": "🚪 Комнаты",
    "area": "📐 Площадь",
    "floor": "🏢 Этаж",
    # The editor exposes one canonical "Залог" field; legacy prepayment is
    # used as a fallback when older parser payloads have not populated deposit.
    "deposit": "🔑 Залог",
    "utilities": "💡 Коммунальные услуги",
    "phone": "📞 Телефон",
    "foreigners_allowed": "🇦🇪 Можно иностранцев",
}

_DISTRICT_OPTIONS = get_district_options()
_DISTRICT_PAGE_SIZE = 10
_DISTRICT_PAGE_COUNT = max(1, (len(_DISTRICT_OPTIONS) + _DISTRICT_PAGE_SIZE - 1) // _DISTRICT_PAGE_SIZE)

_FIELD_CHOICE_VALUES = {
    "u1": ("utilities", "Включены"),
    "u0": ("utilities", "Не включены"),
    "rs": ("rooms", "Студия"),
    "r2": ("rooms", "2х комнатная квартира"),
    "r3": ("rooms", "3х комнатная квартира"),
    "rh": ("rooms", "Дом"),
    "rc": ("rooms", "Комната"),
}


def _telegram_api(token: str, method: str) -> str:
    return f"https://api.telegram.org/bot{token}/{method}"


class _TelegramAPIError(RuntimeError):
    """Sanitized Telegram API failure; never includes request URLs or bot tokens."""


def _telegram_api_error(response, operation: str, token: str) -> _TelegramAPIError:
    try:
        body = response.json()
    except (ValueError, AttributeError):
        body = {}
    code = body.get("error_code") if isinstance(body, dict) else None
    description = body.get("description") if isinstance(body, dict) else None
    description = str(description or "").replace(token, "[REDACTED]")[:300]
    status = getattr(response, "status_code", "unknown")
    details = f"HTTP {status}"
    if code is not None:
        details += f", API {code}"
    if description:
        details += f": {description}"
    return _TelegramAPIError(f"Telegram {operation} failed ({details})")


def _answer_callback(
    token: str, callback_id: str, text: str = "", *,
    queued_at: float | None = None, timing: dict | None = None,
) -> None:
    started = time.perf_counter()
    trace_id = (timing or {}).get("trace_id", "-")
    if queued_at is not None:
        _logger.info(
            "TELEGRAM_CALLBACK_ACK_QUEUE_WAIT trace_id=%s duration_ms=%d",
            trace_id, round((started - queued_at) * 1000),
        )
    response = None
    body = {}
    transport_error = None
    try:
        response = _telegram_post(
            _telegram_api(token, "answerCallbackQuery"),
            json={"callback_query_id": callback_id, "text": text[:180]},
            timeout=15,
        )
        returned_at = time.perf_counter()
        try:
            body = response.json()
        except (ValueError, AttributeError):
            body = {}
        if timing is not None:
            timing["ack_returned_at"] = returned_at
            timing["ack_http_status"] = getattr(response, "status_code", None)
            timing["ack_api_ok"] = bool(response.ok and isinstance(body, dict) and body.get("ok") is True)
            timing["ack_error_code"] = body.get("error_code") if isinstance(body, dict) else None
            parameters = body.get("parameters") if isinstance(body, dict) else None
            timing["ack_retry_after"] = parameters.get("retry_after") if isinstance(parameters, dict) else None
        _logger.info(
            "TELEGRAM_CALLBACK_ACK_RESULT trace_id=%s http_status=%s api_ok=%s error_code=%s retry_after=%s",
            trace_id, getattr(response, "status_code", "unknown"),
            bool(response.ok and isinstance(body, dict) and body.get("ok") is True),
            body.get("error_code") if isinstance(body, dict) else None,
            (body.get("parameters", {}).get("retry_after")
             if isinstance(body, dict) and isinstance(body.get("parameters"), dict) else None),
        )
    except requests.RequestException as exc:
        transport_error = type(exc).__name__
        _logger.warning("TELEGRAM_CALLBACK_ACK_FAILED trace_id=%s error_type=%s", trace_id, transport_error)
    finally:
        if timing is not None and timing.get("ack_returned_at") is None:
            timing["ack_returned_at"] = time.perf_counter()
            timing["ack_transport_error"] = transport_error or "unknown"
        _logger.info(
            "TELEGRAM_CALLBACK_ACK trace_id=%s duration_ms=%d",
            trace_id, round((time.perf_counter() - started) * 1000),
        )


def listing_callback_feedback(callback_data: str) -> str:
    """Short Telegram toast for immediate, consistent feedback on editor actions."""
    parts = str(callback_data or "").split("|")
    action = parts[1] if len(parts) > 1 else ""
    return {
        "edit": "✏️ Открываю редактор…",
        "back": "↩️ Возвращаюсь…",
        "field": "📝 Выбираю поле…",
        "pk": "✅ Сохраняю выбор…",
        "dp": "🗺 Открываю районы…",
        "ds": "🗺 Сохраняю район…",
        "edit_replace": "✏️ Режим замены…",
        "edit_append": "➕ Режим добавления…",
        "edit_prepend": "⬆️ Режим добавления в начало…",
        "er": "✏️ Режим замены…",
        "ea": "➕ Режим добавления…",
        "ep": "⬆️ Режим добавления в начало…",
        "photos_add": "📷 Жду фотографию…",
        "photos_remove": "🗑 Подготовка удаления…",
        "photo_remove": "🗑 Удаляю фотографию…",
        "photos_clear_q": "🧹 Подготовка очистки…",
        "photos_clear": "🧹 Удаляю фотографии…",
        "photos_clear_cancel": "↩️ Отменяю очистку…",
        "photos_done": "💾 Сохраняю фотографии…",
        "add": "🔷 Добавляю объект…",
        "add_db": "💾 Сохраняю в базу…",
        "publish": "📤 Подготавливаю публикацию…",
        "fr": "🗑 Подготавливаю удаление отметки…",
        "fk": "↩️ Оставляю отметку…",
        "dr": "🔄 Проверяю совпадения…",
        "du": "🔗 Связываю объявление…",
    }.get(action, "⏳ Выполняю действие…")


def schedule_listing_callback_ack(token: str, callback_id: str, text: str = ""):
    """Acknowledge a listing button immediately on a bounded background pool."""
    if not token or not callback_id:
        return None
    queued_at = time.perf_counter()
    timing = {"trace_id": secrets.token_hex(4), "queued_at": queued_at}
    try:
        future = _callback_ack_executor.submit(
            _answer_callback, token, callback_id, text,
            queued_at=queued_at, timing=timing,
        )
        future.callback_timing = timing
        return future
    except RuntimeError:
        _answer_callback(token, callback_id, text, queued_at=queued_at, timing=timing)
        return None


def _edit_control_message(token: str, control: dict, text: str, keyboard: list) -> None:
    timing = getattr(_callback_timing_local, "state", None)
    _callback_timing_local.state = None
    started = time.perf_counter()
    trace_id = (timing or {}).get("trace_id", "-")
    ack_at = (timing or {}).get("ack_returned_at")
    _logger.info(
        "TELEGRAM_CONTROL_EDIT_START trace_id=%s ack_finished=%s gap_after_ack_ms=%s",
        trace_id, ack_at is not None,
        round((started - ack_at) * 1000) if ack_at is not None else "pending",
    )
    response = None
    body = {}
    no_op = False
    try:
        response = _telegram_post(
            _telegram_api(token, "editMessageText"),
            json={
                "chat_id": control["chat_id"],
                "message_id": control["message_id"],
                "text": text[:4000],
                "reply_markup": {"inline_keyboard": keyboard},
            },
            timeout=30,
        )
        try:
            body = response.json()
        except (ValueError, AttributeError):
            body = {}
        if not response.ok or not isinstance(body, dict) or body.get("ok") is not True:
            description = str(body.get("description") or "") if isinstance(body, dict) else ""
            # Telegram returns HTTP/API 400 when the requested text and keyboard
            # already match the message. That is an idempotent no-op, not a failure.
            if (
                getattr(response, "status_code", None) == 400
                and isinstance(body, dict)
                and body.get("error_code") == 400
                and description.startswith("Bad Request: message is not modified:")
            ):
                no_op = True
                _logger.info("TELEGRAM_CONTROL_EDIT_NOOP trace_id=%s reason=message_not_modified", trace_id)
                return
            raise _telegram_api_error(response, "editMessageText", token)
    finally:
        returned_at = time.perf_counter()
        parameters = body.get("parameters") if isinstance(body, dict) else None
        ack_at = (timing or {}).get("ack_returned_at")
        api_ok = bool(
            no_op or (
                response is not None and response.ok
                and isinstance(body, dict) and body.get("ok") is True
            )
        )
        _logger.info(
            "TELEGRAM_CONTROL_EDIT_RETURN trace_id=%s duration_ms=%d http_status=%s api_ok=%s noop=%s error_code=%s retry_after=%s ack_finished_before_edit_start=%s gap_after_ack_ms=%s",
            trace_id, round((returned_at - started) * 1000),
            getattr(response, "status_code", "no-response"),
            api_ok, no_op,
            body.get("error_code") if isinstance(body, dict) else None,
            parameters.get("retry_after") if isinstance(parameters, dict) else None,
            ack_at is not None and ack_at <= started,
            round((started - ack_at) * 1000) if ack_at is not None and ack_at <= started else "pending",
        )
    _logger.info("TELEGRAM_CONTROL_EDIT duration_ms=%d", round((time.perf_counter() - started) * 1000))


def _main_keyboard(draft_id: str) -> list:
    # Telegram inline-keyboard buttons have no configurable background color.
    # Give the database action a dedicated row and a blue visual marker instead.
    return [
        [{"text": "📤 Опубликовать", "callback_data": f"listing|publish|{draft_id}"}],
        [{"text": "✏️ Редактировать", "callback_data": f"listing|edit|{draft_id}"}],
        [{"text": "🔷 ➕ Добавить объект", "callback_data": f"listing|add|{draft_id}"}],
    ]


def _editor_keyboard(draft_id: str) -> list:
    # Keep the most-used fields first and place the photo-clear action beside
    # the final contact field, rather than burying it below the whole form.
    field_rows = [
        # Keep the requested positions stable: Utilities takes Description's
        # former top-row position; Description takes Phone's former position;
        # Phone takes Utilities' former position.
        ("title", "utilities"),
        ("price", "address"),
        ("deposit", "rooms"),
        ("area", "floor"),
    ]
    keyboard = []
    for row in field_rows:
        keyboard.append([
            {
                "text": _FIELD_LABELS[key],
                "callback_data": f"listing|field|{draft_id}|{key}",
            }
            for key in row
        ])
    # Keep the photo controls together immediately above the one-way
    # foreigner permission; district follows it, before description and phone.
    keyboard.extend([
        [{"text": "🗑 Очистить фото", "callback_data": f"listing|photos_clear_q|{draft_id}"}],
        [
            {"text": "📷 Добавить фото", "callback_data": f"listing|photos_add|{draft_id}"},
            {"text": "➖ Удалить фото", "callback_data": f"listing|photos_remove|{draft_id}"},
        ],
        [{"text": _FIELD_LABELS["foreigners_allowed"], "callback_data": f"listing|field|{draft_id}|fa"}],
        [{"text": _FIELD_LABELS["district"], "callback_data": f"listing|field|{draft_id}|district"}],
        [
            {"text": _FIELD_LABELS["description"], "callback_data": f"listing|field|{draft_id}|description"},
            {"text": "📞 Телефон", "callback_data": f"listing|field|{draft_id}|phone"},
        ],
        [{"text": "💾 Добавить в БД", "callback_data": f"listing|add_db|{draft_id}"}],
        [{"text": "⬅️ Назад", "callback_data": f"listing|back|{draft_id}"}],
    ])
    return keyboard


def _editor_text(payload: dict, notice: str | None = None) -> str:
    lines = ["✏️ Редактирование объявления. Выберите поле:"]
    if notice:
        lines.extend([notice, ""])
    for key, label in _FIELD_LABELS.items():
        if key == "foreigners_allowed":
            value = "Можно" if payload.get(key) is True else "—"
        else:
            value = str(payload.get(key) or (payload.get("prepayment") if key == "deposit" else None) or payload.get("owner_phone" if key == "phone" else key) or "").strip()
        lines.append(f"{label}: {value or '—'}")
    photo_count = int(payload.get("photos_count") or len(payload.get("telegram_photo_file_ids") or []))
    lines.append(f"📷 Фотографии: {photo_count} из 10")
    return "\n".join(lines)


def _district_picker_keyboard(draft_id: str, page: int) -> list:
    start = page * _DISTRICT_PAGE_SIZE
    end = min(start + _DISTRICT_PAGE_SIZE, len(_DISTRICT_OPTIONS))
    keyboard = []
    for index in range(start, end, 2):
        row = []
        for option_index in range(index, min(index + 2, end)):
            row.append({
                "text": _DISTRICT_OPTIONS[option_index],
                "callback_data": f"listing|ds|{draft_id}|{option_index}",
            })
        keyboard.append(row)
    navigation = []
    if page > 0:
        navigation.append({
            "text": "⬅️ Предыдущие",
            "callback_data": f"listing|dp|{draft_id}|{page - 1}",
        })
    if page + 1 < _DISTRICT_PAGE_COUNT:
        navigation.append({
            "text": "Следующие ➡️",
            "callback_data": f"listing|dp|{draft_id}|{page + 1}",
        })
    if navigation:
        keyboard.append(navigation)
    keyboard.append([{"text": "↩️ Назад", "callback_data": f"listing|edit|{draft_id}"}])
    return keyboard


def _field_choice_keyboard(draft_id: str, field: str) -> list:
    choices = {
        "utilities": [
            ("Включены", "u1"),
            ("Не включены", "u0"),
        ],
        "rooms": [
            ("Студия", "rs"),
            ("2х Комнатная", "r2"),
            ("3х Комнатная", "r3"),
            ("Дом", "rh"),
            ("Комната", "rc"),
        ],
    }
    options = choices[field]
    keyboard = []
    for label, token in options:
        keyboard.append([{
            "text": label,
            "callback_data": f"listing|pk|{draft_id}|{token}",
        }])
    keyboard.append([{"text": "↩️ Назад", "callback_data": f"listing|edit|{draft_id}"}])
    return keyboard


def _download_photos(token: str, file_ids: list[str]) -> list[str]:
    photos = []
    for file_id in file_ids[:10]:
        response = requests.get(
            _telegram_api(token, "getFile"),
            params={"file_id": file_id},
            timeout=20,
        )
        try:
            payload = response.json()
        except (ValueError, AttributeError):
            payload = {}
        if not response.ok or not isinstance(payload, dict) or payload.get("ok") is not True:
            raise _telegram_api_error(response, "getFile", token)
        file_path = (payload.get("result") or {}).get("file_path")
        if not isinstance(file_path, str) or not file_path:
            raise RuntimeError("Telegram getFile response omitted file_path")
        image_response = requests.get(
            f"https://api.telegram.org/file/bot{token}/{file_path}",
            timeout=(10, 60),
        )
        if not image_response.ok:
            raise _telegram_api_error(image_response, "downloadFile", token)
        content_type = image_response.headers.get("Content-Type", "").split(";")[0].lower()
        if not content_type.startswith("image/"):
            raise RuntimeError("Telegram photo download returned a non-image file")
        if not image_response.content or len(image_response.content) > 20 * 1024 * 1024:
            raise RuntimeError("Telegram photo file is empty or exceeds the supported size")
        photos.append(base64.b64encode(image_response.content).decode("ascii"))
    return photos






def _refresh_telegram_media_album(
    token: str, draft_id: str, user_id: int, payload: dict,
) -> tuple[dict | None, str | None]:
    """Publish the current draft photos as a fresh album and retire the old one."""
    control = payload.get("telegram_control") or {}
    chat_id = str(control.get("chat_id") or "")
    if not chat_id:
        return None, "Не найден чат исходного альбома."

    old_message_ids = [
        str(value) for value in (payload.get("telegram_media_message_ids") or [])
        if str(value).strip()
    ]
    file_ids = [
        str(value) for value in (payload.get("telegram_photo_file_ids") or [])[:10]
        if str(value).strip()
    ]
    new_message_ids: list[str] = []
    new_file_ids: list[str] = []

    try:
        if len(file_ids) == 1:
            response = _telegram_post(
                _telegram_api(token, "sendPhoto"),
                json={
                    "chat_id": chat_id,
                    "photo": file_ids[0],
                    "caption": _format_listing(payload)[:1024],
                },
                timeout=60,
            )
        elif len(file_ids) > 1:
            media = [
                {
                    "type": "photo",
                    "media": file_id,
                    **({"caption": _format_listing(payload)[:1024]} if index == 0 else {}),
                }
                for index, file_id in enumerate(file_ids)
            ]
            response = _telegram_post(
                _telegram_api(token, "sendMediaGroup"),
                json={"chat_id": chat_id, "media": media},
                timeout=90,
            )
        else:
            response = None

        if response is not None:
            try:
                body = response.json()
            except (ValueError, AttributeError):
                body = {}
            if (
                not response.ok or not isinstance(body, dict)
                or body.get("ok") is not True
            ):
                raise RuntimeError("Telegram did not confirm the replacement album")
            delivered = body.get("result")
            messages = (
                delivered if isinstance(delivered, list)
                else [delivered] if isinstance(delivered, dict) else []
            )
            for item in messages:
                if not isinstance(item, dict) or item.get("message_id") is None:
                    continue
                new_message_ids.append(str(item["message_id"]))
                sizes = item.get("photo") or []
                if isinstance(sizes, list) and sizes:
                    largest = sizes[-1]
                    if isinstance(largest, dict) and largest.get("file_id"):
                        new_file_ids.append(str(largest["file_id"]))
            if (
                len(new_message_ids) != len(file_ids)
                or len(new_file_ids) != len(file_ids)
            ):
                raise RuntimeError("Telegram replacement album returned incomplete media references")

        if not replace_listing_draft_media_metadata(
            draft_id, user_id=user_id,
            message_ids=new_message_ids, file_ids=new_file_ids,
        ):
            raise RuntimeError("Could not persist replacement album references")
    except Exception as exc:
        _logger.warning(
            "LISTING_EDITOR_ALBUM_REFRESH_FAILED error_type=%s",
            type(exc).__name__,
        )
        return None, "Не удалось подтвердить обновление альбома. Старые сообщения не удалялись; перед повторной отправкой проверьте чат."

    updated = dict(payload)
    updated["telegram_media_message_ids"] = new_message_ids
    updated["telegram_photo_file_ids"] = new_file_ids
    updated["photos_count"] = len(new_file_ids)

    delete_failures = 0
    for message_id in old_message_ids:
        if message_id in new_message_ids:
            continue
        try:
            deleted = _telegram_post(
                _telegram_api(token, "deleteMessage"),
                json={"chat_id": chat_id, "message_id": message_id},
                timeout=20,
            )
            try:
                delete_body = deleted.json()
            except (ValueError, AttributeError):
                delete_body = {}
            if (
                not deleted.ok or not isinstance(delete_body, dict)
                or delete_body.get("ok") is not True
            ):
                delete_failures += 1
        except requests.RequestException:
            delete_failures += 1

    warning = None
    if delete_failures:
        _logger.warning(
            "LISTING_EDITOR_OLD_ALBUM_CLEANUP_INCOMPLETE failed=%d total=%d",
            delete_failures, len(old_message_ids),
        )
        warning = "Новый альбом отправлен, но часть старых фотографий Telegram не позволил удалить."

    # Telegram media groups cannot carry inline keyboards. Move the editor
    # controls into a fresh message directly after the replacement album.
    old_control = payload.get("telegram_control") or {}
    old_control_message_id = str(old_control.get("message_id") or "")
    try:
        control_response = _telegram_post(
            _telegram_api(token, "sendMessage"),
            json={
                "chat_id": chat_id,
                "text": (_editor_text(updated) + ("\n\n⚠️ " + warning if warning else ""))[:4000],
                "reply_markup": {"inline_keyboard": _editor_keyboard(draft_id)},
            },
            timeout=30,
        )
        try:
            control_body = control_response.json()
        except (ValueError, AttributeError):
            control_body = {}
        if (
            not control_response.ok or not isinstance(control_body, dict)
            or control_body.get("ok") is not True
            or not isinstance(control_body.get("result"), dict)
            or control_body["result"].get("message_id") is None
        ):
            raise RuntimeError("Telegram did not confirm the replacement editor controls")
        new_control_message_id = str(control_body["result"]["message_id"])
        if not set_listing_draft_control_message(
            draft_id, user_id=user_id, chat_id=chat_id,
            message_id=new_control_message_id,
        ):
            try:
                _telegram_post(
                    _telegram_api(token, "deleteMessage"),
                    json={"chat_id": chat_id, "message_id": new_control_message_id},
                    timeout=15,
                )
            except requests.RequestException:
                pass
            raise RuntimeError("Could not persist replacement editor control reference")
        updated["telegram_control"] = {
            "chat_id": chat_id, "message_id": new_control_message_id,
        }
        if old_control_message_id and old_control_message_id != new_control_message_id:
            try:
                old_control_response = _telegram_post(
                    _telegram_api(token, "deleteMessage"),
                    json={"chat_id": chat_id, "message_id": old_control_message_id},
                    timeout=20,
                )
                old_control_body = old_control_response.json()
                if (
                    not old_control_response.ok
                    or not isinstance(old_control_body, dict)
                    or old_control_body.get("ok") is not True
                ):
                    warning = warning or "Новое меню создано, но старое сообщение управления не удалось убрать."
                    try:
                        _telegram_post(
                            _telegram_api(token, "editMessageText"),
                            json={
                                "chat_id": chat_id,
                                "message_id": old_control_message_id,
                                "text": "Редактор обновлён. Используйте новое меню ниже.",
                                "reply_markup": {"inline_keyboard": []},
                            },
                            timeout=20,
                        )
                    except requests.RequestException:
                        pass
                    try:
                        _telegram_post(
                            _telegram_api(token, "editMessageText"),
                            json={
                                "chat_id": chat_id,
                                "message_id": new_control_message_id,
                                "text": (_editor_text(updated) + "\n\n⚠️ " + warning)[:4000],
                                "reply_markup": {"inline_keyboard": _editor_keyboard(draft_id)},
                            },
                            timeout=20,
                        )
                    except requests.RequestException:
                        pass
            except (requests.RequestException, ValueError, AttributeError):
                warning = warning or "Новое меню создано, но старое сообщение управления не удалось убрать."
    except Exception as exc:
        _logger.warning(
            "LISTING_EDITOR_CONTROL_REFRESH_FAILED error_type=%s",
            type(exc).__name__,
        )
        warning = warning or "Фото обновлены, но меню не удалось перенести. Старое меню оставлено; откройте редактор повторно."

    _logger.info(
        "LISTING_EDITOR_ALBUM_REFRESHED photos=%d replaced_messages=%d control_replaced=%s",
        len(new_file_ids), len(old_message_ids),
        str(updated.get("telegram_control", {}).get("message_id") or "") != old_control_message_id,
    )
    return updated, warning


def _show_duplicate_candidate(token: str, control: dict, draft_id: str, candidate: dict) -> None:
    address = candidate.get("address") or "Адрес не указан"
    rooms = candidate.get("rooms") or "—"
    area = candidate.get("area") or "—"
    floor = candidate.get("floor") or "—"
    total_floors = candidate.get("total_floors") or "—"
    price = candidate.get("price") or "—"
    phone = candidate.get("phone") or "—"
    source = candidate.get("platform") or "неизвестно"
    last_seen = candidate.get("last_seen_at") or "дата неизвестна"
    photos = int(candidate.get("photo_count") or 0)
    title = candidate.get("title") or "Существующий объект"
    source_url = candidate.get("source_url") or ""
    text = (
        "В базе найден похожий объект. Сравните перед добавлением.\n\n"
        f"{title}\nАдрес: {address}\nЦена: {price}\nТелефон: {phone}\n"
        f"Комнаты: {rooms}; площадь: {area}; этаж: {floor}/{total_floors}\n"
        f"Фото в хранилище: {photos}\nИсточник: {source}\n"
        f"Последнее обновление: {last_seen}"
    )
    if source_url:
        text += f"\nСсылка: {source_url}"
    keyboard = [
        [{
            "text": "🔄 Обновить существующий",
            "callback_data": f"listing|du|{draft_id}|{str(candidate['property_id']).replace('-', '')[:12]}",
        }],
        [{
            "text": "Это не тот объект",
            "callback_data": f"listing|dr|{draft_id}|{str(candidate['property_id']).replace('-', '')[:12]}",
        }],
        [{
            "text": "Создать новый объект",
            "callback_data": f"listing|duplicate_new|{draft_id}",
        }],
        [{"text": "⬅️ Назад", "callback_data": f"listing|back|{draft_id}"}],
    ]
    _edit_control_message(token, control, text, keyboard)




def _catalog_vk_outbox_enabled() -> bool:
    queue_mode = os.getenv("TEAM_BOT_QUEUE_ENABLED", "false").strip().lower()
    return queue_mode in {"1", "true", "yes", "on"} and vk_actions_enabled()


def _schedule_catalog_vk_delivery_if_queued(result: dict | None, actor: dict) -> None:
    """Wake the durable outbox after the Telegram editor has shown its queued state."""
    if not isinstance(result, dict) or result.get("status") not in {"pending", "processing"}:
        return
    if not result.get("delivery_id"):
        return
    try:
        from team_worker_api import schedule_catalog_vk_delivery
        # The actor ID is useful for diagnostics but is not a unique lease
        # owner across multiple Render instances or concurrent callback runs.
        schedule_catalog_vk_delivery(f"catalog-{actor['id']}-{uuid4().hex}")
    except Exception as exc:
        _logger.warning(
            "CATALOG_VK_OUTBOX_SCHEDULE_FAILED error_type=%s",
            type(exc).__name__,
        )


def _prepare_property_catalog_add(
    *, token: str, chat_id: str, draft_id: str, actor: dict,
    payload: dict, result: dict, target_property_id: str | None = None,
    send_to_vk: bool = True,
):
    result["photos_count"] = int(
        payload.get("photos_count") or len(result.get("photos") or [])
    )
    vk_enabled = bool(send_to_vk and _catalog_vk_outbox_enabled())
    vk_queue_error = None
    vk_delivery_request = None
    if vk_enabled:
        photo_file_ids = payload.get("telegram_photo_file_ids") or []
        if result["photos_count"] and len(photo_file_ids) != result["photos_count"]:
            vk_queue_error = "Не все фотографии доступны для восстановления."
        else:
            if not result["photos_count"]:
                photo_file_ids = []
            vk_delivery_request = {
                "telegram_chat_id": chat_id,
                "draft_id": draft_id,
                "listing": result,
                "telegram_photo_file_ids": photo_file_ids,
            }
    try:
        catalog = create_or_update_property_from_draft(
            user_id=actor["id"], draft=result,
            target_property_id=target_property_id,
            vk_delivery=vk_delivery_request,
            listing_draft_id=draft_id,
        )
        # The draft is now linked to a catalog object. Re-enqueueing is safe:
        # media source keys are stable per draft and duplicate jobs are idempotent.
        try:
            file_ids = payload.get("telegram_photo_file_ids") or []
            if file_ids:
                enqueue_media_assets(
                    [{"file_id": file_id, "sort_order": index}
                     for index, file_id in enumerate(file_ids[:10])],
                    draft_id=draft_id,
                )
            link_draft_media_to_property(
                draft_id, catalog["property_id"],
                source_listing_id=catalog["source_listing_id"],
            )
        except Exception as media_exc:
            _logger.warning(
                "DRAFT_MEDIA_LINK_FAILED draft_id=%s error_type=%s",
                str(draft_id)[:64], type(media_exc).__name__,
            )
        invalidate_listing_ui_session(draft_id, user_id=actor["id"])
    except Exception:
        # Keep this handler independent of callback-local variables: the catalog
        # save can also be reached from duplicate-resolution callbacks.
        _logger.exception("LISTING_CALLBACK_CATALOG_SAVE_FAILED")
        _telegram_post(
            _telegram_api(token, "sendMessage"),
            json={
                "chat_id": chat_id,
                "text": "Не удалось сохранить объект в PostgreSQL. "
                        "Отправку в VK не запускал; черновик остался доступен.",
            },
            timeout=20,
        )
        return None

    result["property_id"] = catalog["property_id"]
    result["property_source_listing_id"] = catalog["source_listing_id"]
    result["catalog_user_id"] = actor["id"]
    result["url"] = result.get("url") or result.get("source_url")
    result["photos_count"] = int(payload.get("photos_count") or len(result.get("photos") or []))
    result["status"] = "editing"
    if not send_to_vk:
        vk_result = {
            "status": "not_requested",
            "text": "VK не запускался: выбрано сохранение только в PostgreSQL.",
        }
    elif not vk_enabled:
        vk_result = {
            "status": "blocked",
            "text": "VK-очередь не включена или публикация запрещена настройкой. Объект сохранён в PostgreSQL.",
        }
    elif vk_queue_error:
        vk_result = {
            "status": "error",
            "text": (
                "Объект сохранён в PostgreSQL, но очередь VK не создана: "
                + vk_queue_error
                + " Автоматического повтора нет; требуется ручная проверка причины."
            ),
        }
    elif catalog.get("vk_delivery_error"):
        vk_result = {
            "status": "error",
            "text": (
                "Объект сохранён в PostgreSQL, но очередь VK не создана "
                f"({catalog['vk_delivery_error']}). Автоматического повтора нет; "
                "требуется ручная проверка причины."
            ),
        }
    else:
        delivery = catalog.get("vk_delivery")
        if not delivery:
            vk_result = {
                "status": "error",
                "text": "Объект сохранён в PostgreSQL, но подтверждение создания VK-задачи "
                "не получено. Автоматического повтора нет; требуется ручная проверка.",
            }
        else:
            delivery_status = delivery["status"]
            raw_attempts = delivery.get("attempts")
            try:
                delivery_attempts = int(raw_attempts)
            except (TypeError, ValueError):
                delivery_attempts = None
            # The worker's current default retry budget is three attempts.
            # Missing attempt metadata must fail closed rather than promise a retry.
            retryable_error = (
                delivery_status == "error"
                and delivery_attempts is not None
                and delivery_attempts < 3
            )
            delivery_text = {
                "pending": (
                    "Отправка добавлена в очередь. Telegram уже подтвердил сохранение; "
                    "фотографии и публикация в VK обрабатываются отдельно."
                ),
                "processing": "Задача VK уже обрабатывается.",
                "sending": "Отправка этого объекта в VK уже выполняется.",
                "sent": "Для этого источника публикация в VK уже подтверждена.",
                "partial": "Публикация уже выполнена, но часть фотографий не загрузилась.",
                "error": (
                    "Предыдущая попытка завершилась ошибкой. Очередь повторит отправку "
                    "автоматически после паузы."
                    if retryable_error else
                    "Лимит автоматических попыток исчерпан или состояние попыток "
                    "не подтверждено. Требуется ручная проверка; автоматический повтор "
                    "не выполняется."
                ),
                "unknown": "Результат предыдущей отправки неизвестен. Автоматический повтор запрещён.",
                "blocked": "Повторная публикация заблокирована защитой от дублей или настройкой безопасности.",
            }.get(delivery_status, "Статус VK-задачи сохранён в очереди.")
            vk_result = {
                "status": delivery_status,
                "delivery_id": delivery["id"],
                "text": delivery_text,
            }
            if delivery_status == "error":
                vk_result["retryable"] = retryable_error
    # A valid VK delivery request was linked to the persistent draft in the
    # same transaction that inserted the outbox row. Do not write the initial
    # status again here: a polling Worker may already have finalized the delivery
    # and atomically stored a newer status before this callback resumes.
    if (
        not vk_enabled or vk_queue_error
        or catalog.get("vk_delivery_error") or not catalog.get("vk_delivery")
    ):
        update_listing_draft(
            draft_id, user_id=actor["id"],
            changes={
                "vk_status": vk_result.get("status", "unknown"),
                **({"vk_delivery_id": vk_result["delivery_id"]} if vk_result.get("delivery_id") else {}),
            },
        )
    status_text = {
        "sent": "VK: объявление отправлено в «Домики 3.0».",
        "partial": "VK: текст опубликован, но часть фотографий не загрузилась.",
        "blocked": "VK: отправка заблокирована настройкой безопасности или защитой от дублей.",
        "error": "VK: требуется проверить состояние повторной попытки.",
        "unknown": "VK: результат неизвестен. Повтор запрещён до ручной проверки.",
        "sending": "VK: отправка отмечена как выполняющаяся.",
        "pending": "VK: отправка поставлена в очередь.",
        "processing": "VK: задача передана обработчику.",
        "editing": "VK: отправка не выполнена.",
        "not_requested": "VK не запрашивалась (сохранение только в БД).",
    }.get(vk_result.get("status"), "VK: статус не определён.")
    if vk_result.get("status") == "error":
        if vk_result.get("delivery_id"):
            status_text = (
                "VK: задача ожидает автоматического повтора."
                if vk_result.get("retryable") else
                "VK: лимит попыток исчерпан или не подтверждён; требуется ручная проверка."
            )
        else:
            status_text = "VK: задача не создана; автоматического повтора нет."
    text = (
        "Объект сохранён в PostgreSQL.\n"
        f"{status_text}\n\n"
        f"{vk_result.get('text') or ''}"
    ).strip()
    _edit_control_message(token, payload.get("telegram_control") or {}, text, _main_keyboard(draft_id))
    return vk_result





def _load_draft_photos(payload: dict, token: str):
    photo_file_ids = payload.get("telegram_photo_file_ids") or []
    expected_photos = int(payload.get("photos_count") or 0)
    if expected_photos and len(photo_file_ids) != expected_photos:
        return None, "Не все фотографии доступны для восстановления."
    if not photo_file_ids:
        return [], None
    try:
        return _download_photos(token, photo_file_ids), None
    except Exception as exc:
        # Never log requests exceptions: their string form may contain the bot token URL.
        if isinstance(exc, _TelegramAPIError):
            logging.getLogger(__name__).warning("Draft photo restore failed: %s", str(exc)[:360])
        elif isinstance(exc, RuntimeError):
            # RuntimeError messages in this module are fixed diagnostics, but redact the
            # configured token defensively before writing any detail to logs.
            safe_detail = str(exc).replace(token, "[REDACTED]")[:240]
            logging.getLogger(__name__).warning(
                "Draft photo restore failed: %s", safe_detail,
            )
        else:
            logging.getLogger(__name__).warning(
                "Draft photo restore failed: %s", type(exc).__name__,
            )
        return None, "Не удалось восстановить фотографии из Telegram."


def _restore_draft_photos(payload: dict, result: dict, token: str, chat_id: str) -> bool:
    photos, error = _load_draft_photos(payload, token)
    if error:
        _telegram_post(
            _telegram_api(token, "sendMessage"),
            json={"chat_id": chat_id, "text": error + " Действие остановлено."},
            timeout=20,
        )
        return False
    result["photos"] = photos
    result["photos_count"] = len(photos)
    return True


def _duplicate_result_payload(payload: dict) -> dict:
    result = dict(payload)
    for key in (
        "telegram_control", "telegram_media_message_ids", "telegram_photo_file_ids",
        "processed_callback_ids", "processed_actions", "pending_edit", "pending_edit_mode",
        "duplicate_candidate", "duplicate_candidate_ids",
        "rejected_duplicate_property_ids", "property_id", "source_listing_id",
        "catalog_status", "catalog_add_mode",
    ):
        result.pop(key, None)
    return result





def _publish_preview(
    token: str, callback_id: str, control: dict, draft_id: str,
    actor: dict, payload: dict, result: dict,
) -> bool:
    preview_token = secrets.token_hex(8)
    if not set_listing_draft_preview_token(
        draft_id, user_id=actor["id"], token=preview_token,
    ):
        _answer_callback(token, callback_id, "Черновик уже обработан или истёк")
        return False
    preview = dict(result)
    preview["street"] = preview.get("street") or preview.get("address") or ""
    preview["extra"] = preview.get("extra") or preview.get("description") or ""
    for key in (
        "district", "rooms", "price", "area", "floor", "total_floors",
        "deposit", "prepayment", "utilities", "owner_phone", "phone", "extra",
    ):
        if preview.get(key) is None:
            preview[key] = ""
    photo_count = int(payload.get("photos_count") or 0)
    preview_text = (
        "Предпросмотр публикации в VK. Пост не опубликован.\n\n"
        + render_vk_post(preview)
        + f"\n\nФотографий к публикации: {photo_count}"
    )
    keyboard = [
        [{
            "text": "Подтвердить публикацию",
            "callback_data": f"listing|pc|{draft_id}|{preview_token}",
        }],
        [{"text": "✏️ Редактировать", "callback_data": f"listing|edit|{draft_id}"}],
        [{"text": "⬅️ Назад", "callback_data": f"listing|back|{draft_id}"}],
    ]
    _edit_control_message(token, control, preview_text, keyboard)
    return True


def _confirm_persistent_publish(
    token: str, callback_id: str, draft_id: str, actor: dict,
    preview_token: str, payload: dict,
) -> bool:
    claimed = claim_listing_draft_action(
        draft_id, user_id=actor["id"], action="publish", token=preview_token,
    )
    if claimed is None:
        _answer_callback(token, callback_id, "Предпросмотр устарел или уже использован")
        return False
    control = claimed.get("telegram_control") or {}
    if not vk_actions_enabled():
        finish_listing_draft_action(
            draft_id, user_id=actor["id"], status="draft",
            changes={
                "publish_status": "blocked",
                "publish_error": "VK writes are disabled by runtime policy",
            },
        )
        _edit_control_message(
            token, control,
            "Публикация в VK отключена настройкой безопасности. Пост не отправлялся.",
            _main_keyboard(draft_id),
        )
        return True

    photos, photo_error = _load_draft_photos(claimed, token)
    if photo_error:
        finish_listing_draft_action(
            draft_id, user_id=actor["id"], status="draft",
            changes={"publish_status": "error", "publish_error": photo_error},
        )
        _edit_control_message(
            token, control, photo_error + " Исправьте фотографии и создайте новый предпросмотр.",
            _main_keyboard(draft_id),
        )
        return True

    publish_draft = dict(claimed)
    publish_draft["photos"] = photos
    publish_draft["street"] = publish_draft.get("street") or publish_draft.get("address") or ""
    publish_draft["extra"] = publish_draft.get("extra") or publish_draft.get("description") or ""
    try:
        result = _publish_to_vk(publish_draft)
    except requests.RequestException as exc:
        finish_listing_draft_action(
            draft_id, user_id=actor["id"], status="unknown",
            changes={
                "publish_status": "unknown",
                "publish_error": type(exc).__name__,
            },
        )
        _edit_control_message(
            token, control,
            "Не удалось подтвердить результат запроса к VK. Пост мог успеть опубликоваться. "
            "Повтор заблокирован — сначала проверьте стену сообщества вручную.",
            [],
        )
        return True
    except Exception as exc:
        finish_listing_draft_action(
            draft_id, user_id=actor["id"], status="unknown",
            changes={
                "publish_status": "unknown",
                "publish_error": type(exc).__name__,
            },
        )
        _edit_control_message(
            token, control,
            "Не удалось достоверно определить результат публикации VK. "
            "Повтор заблокирован; проверьте стену сообщества вручную.",
            [],
        )
        return True

    if not isinstance(result, tuple) or len(result) not in {2, 5}:
        finish_listing_draft_action(
            draft_id, user_id=actor["id"], status="unknown",
            changes={"publish_status": "unknown", "publish_error": "Unexpected VK response"},
        )
        _edit_control_message(
            token, control,
            "VK вернул неожиданный ответ. Повтор заблокирован до ручной проверки.",
            [],
        )
        return True

    if len(result) == 2:
        post_url, error = result
        if error:
            finish_listing_draft_action(
                draft_id, user_id=actor["id"], status="draft",
                changes={"publish_status": "error", "publish_error": str(error)[:1000]},
            )
            _edit_control_message(
                token, control,
                f"VK не опубликовал пост.\n{str(error)[:1000]}\n\n"
                "Исправьте проблему и создайте новый предпросмотр.",
                _main_keyboard(draft_id),
            )
            return True
        finish_listing_draft_action(
            draft_id, user_id=actor["id"], status="unknown",
            changes={"publish_status": "unknown", "publish_error": "Empty VK result"},
        )
        _edit_control_message(token, control, "Результат VK неизвестен. Повтор заблокирован.", [])
        return True

    post_url, _unused, post_id, uploaded, failed = result
    saved = finish_listing_draft_action(
        draft_id, user_id=actor["id"], status="published",
        changes={
            "publish_status": "sent",
            "published_post_url": post_url,
            "published_post_id": str(post_id),
            "published_photo_count": int(uploaded),
            "failed_photo_count": int(failed),
            "published_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    if not saved:
        _edit_control_message(
            token, control,
            "VK сообщил об успешной публикации, но результат не удалось сохранить в PostgreSQL. "
            "Проверьте стену сообщества; повторную публикацию не запускайте.",
            [],
        )
        return True
    message = f"Пост опубликован в VK:\n{post_url}"
    if photos:
        message += f"\n\nЗагружено фото: {uploaded} из {len(photos)}; ошибок: {failed}."
    _edit_control_message(token, control, message, [])
    return True


def handle_listing_callback(
    callback_query: dict, actor: dict, token: str, *, connection=None,
    callback_acknowledged: bool = False, callback_timing: dict | None = None,
):
    data = callback_query.get("data")
    if not isinstance(data, str) or not data.startswith("listing|"):
        return None

    parts = data.split("|")
    if len(parts) not in {3, 4}:
        return None
    _, action, draft_id = parts[:3]
    field = parts[3] if len(parts) == 4 else None
    field = {"fa": "foreigners_allowed"}.get(field, field)
    if action == "photos_clear_confirm":
        action = "photos_clear_q"
    # Telegram limits callback_data to 64 UTF-8 bytes. Short aliases keep
    # mode, choice and district-page callbacks compact.
    action = {
        "er": "edit_replace", "ea": "edit_append", "ep": "edit_prepend",
        "pk": "pick", "dp": "district_page", "ds": "district_select",
        "fr": "foreigners_remove", "fk": "foreigners_keep",
    }.get(action, action)
    if action in {"du", "dr"}:
        if not field or len(field) != 12 or not all(char in "0123456789abcdef" for char in field.lower()):
            return None
        action = "duplicate_update" if action == "du" else "duplicate_reject"
    elif action == "pc":
        if not field or len(field) != 16 or not all(char in "0123456789abcdef" for char in field.lower()):
            return None
        action = "publish_confirm"
    if action == "field" and field not in EDITABLE_LISTING_FIELDS:
        return None
    if action in {"edit_replace", "edit_append", "edit_prepend"} and field not in EDITABLE_LISTING_FIELDS:
        return None
    if action == "pick" and field not in _FIELD_CHOICE_VALUES:
        return None
    if action in {"district_page", "district_select"}:
        if not field or not field.isdigit():
            return None
        district_index = int(field)
        if action == "district_page" and not 0 <= district_index < _DISTRICT_PAGE_COUNT:
            return None
        if action == "district_select" and not 0 <= district_index < len(_DISTRICT_OPTIONS):
            return None
    _callback_timing_local.state = callback_timing
    if callback_timing is not None:
        callback_timing["action"] = action
    if action == "photo_remove":
        try:
            photo_index = int(field)
        except (TypeError, ValueError):
            return None
        if photo_index < 0:
            return None
    elif action in {"duplicate_update", "duplicate_reject"}:
        if not field:
            return None
        photo_index = None
    else:
        photo_index = None

    callback_id = str(callback_query.get("id") or "")
    message = callback_query.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = str(chat.get("id") or "")
    message_id = str(message.get("message_id") or "")
    if (
        not callback_id or not chat_id or not message_id
        or not actor or not actor.get("telegram_user_id")
    ):
        return None

    # The webhook may already have scheduled this acknowledgement before
    # authorization/DB work. Direct callers retain the synchronous fallback.
    if not callback_acknowledged:
        _answer_callback(token, callback_id)
    claim_started = time.perf_counter()
    cached_claim = claim_cached_navigation(
        draft_id,
        user_id=None,  # Redis session resolves the internal owner after matching Telegram identity.
        telegram_user_id=actor["telegram_user_id"],
        callback_id=callback_id,
        action=action,
        chat_id=chat_id,
        message_id=message_id,
    )
    # A cached session carries the internal owner ID. The callback's Telegram
    # identity and control-message coordinates are checked atomically by Redis.
    # The cached owner ID is used only after those checks succeed.
    if cached_claim.get("status") == "claimed":
        claimed = dict(cached_claim)
        claimed["status"] = "draft"
        _logger.info(
            "LISTING_CALLBACK_REDIS_CLAIM action=%s duration_ms=%d",
            action, round((time.perf_counter() - claim_started) * 1000),
        )
    elif cached_claim.get("status") == "duplicate":
        _logger.info("LISTING_CALLBACK_REDIS_DUPLICATE action=%s", action)
        return None
    else:
        try:
            claimed = claim_listing_callback_for_telegram(
                draft_id,
                telegram_user_id=actor["telegram_user_id"],
                callback_id=callback_id,
                action=action,
                expected_chat_id=chat_id,
                expected_message_id=message_id,
                pending_field=None,
                connection=connection,
            )
        except Exception:
            _logger.exception("LISTING_CALLBACK_DB_CLAIM_FAILED action=%s", action)
            _telegram_post(
                _telegram_api(token, "sendMessage"),
                json={"chat_id": chat_id, "text": "Не удалось проверить черновик. Попробуйте ещё раз."},
                timeout=10,
            )
            return None
        _logger.info(
            "LISTING_CALLBACK_DB_CLAIM action=%s cache_status=%s duration_ms=%d",
            action, cached_claim.get("status"),
            round((time.perf_counter() - claim_started) * 1000),
        )
        if claimed and claimed.get("status") == "draft":
            refresh_listing_ui_session(
                draft_id, user_id=claimed["actor"]["id"],
                telegram_user_id=actor["telegram_user_id"],
                chat_id=chat_id, control_message_id=message_id,
                payload=claimed["payload"], role=claimed["actor"].get("role"),
                display_name=claimed["actor"].get("display_name"),
            )
    if claimed is None:
        return None
    if claimed.get("duplicate"):
        return None
    if claimed.get("status") != "draft":
        return None

    actor = claimed["actor"]
    payload = claimed["payload"]
    control = payload.get("telegram_control") or {}

    if action == "foreigners_remove":
        if payload.get("foreigners_allowed") is True:
            if not update_listing_draft(
                draft_id, user_id=actor["id"], changes={"foreigners_allowed": None},
                connection=connection,
            ):
                return None
            payload["foreigners_allowed"] = None
            update_listing_ui_session(draft_id, user_id=actor["id"], payload=payload)
            notice = "🗑 Отметка о разрешении для иностранных жильцов удалена."
        else:
            notice = "ℹ️ Отметка уже не установлена."
        _edit_control_message(
            token, control, _editor_text(payload, notice=notice),
            _editor_keyboard(draft_id),
        )
        return True

    if action == "foreigners_keep":
        _edit_control_message(
            token, control,
            _editor_text(payload, notice="✅ Оставил отметку без изменений."),
            _editor_keyboard(draft_id),
        )
        return True

    if action == "edit":
        _edit_control_message(token, control, _editor_text(payload), _editor_keyboard(draft_id))
        return True

    if action == "field":
        if field == "foreigners_allowed":
            current_value = "Можно" if payload.get(field) is True else "—"
        else:
            current_value = str(payload.get(field) or (payload.get("owner_phone") if field == "phone" else "") or "").strip()
        shown_value = current_value if current_value else "—"
        if len(shown_value) > 1800:
            shown_value = shown_value[:1800] + "…"

        if field == "district":
            prompt = (
                f"🗺 Выберите район. Сейчас: {shown_value}\n"
                f"Всего вариантов: {len(_DISTRICT_OPTIONS)}. "
                f"Страница 1 из {_DISTRICT_PAGE_COUNT}."
            )
            _edit_control_message(
                token, control, prompt, _district_picker_keyboard(draft_id, 0),
            )
            return True

        if field in {"deposit", "price"}:
            if not set_pending_listing_edit(
                draft_id, user_id=actor["id"], field=field,
                chat_id=chat_id, mode="replace",
            ):
                return None
            payload["pending_edit"] = field
            payload["pending_edit_mode"] = "replace"
            update_listing_ui_session(draft_id, user_id=actor["id"], payload=payload)
            prompt = (
                "🔑 Введите сумму залога одним сообщением."
                if field == "deposit"
                else "💰 Введите цену одним сообщением."
            )
            _edit_control_message(
                token, control,
                f"{prompt} Для отмены нажмите «Назад».",
                [[{"text": "⬅️ Назад", "callback_data": f"listing|edit|{draft_id}"}]],
            )
            return True

        if field == "phone":
            if current_value:
                _edit_control_message(
                    token, control,
                    f"📞 Уже указан телефон: {shown_value}. Изменить номер или оставить как есть?",
                    [[
                        {"text": "✏️ Изменить", "callback_data": f"listing|er|{draft_id}|phone"},
                        {"text": "Оставить как есть", "callback_data": f"listing|edit|{draft_id}"},
                    ]],
                )
                return True
            if not set_pending_listing_edit(
                draft_id, user_id=actor["id"], field="phone",
                chat_id=chat_id, mode="replace",
            ):
                return None
            payload["pending_edit"] = "phone"
            payload["pending_edit_mode"] = "replace"
            update_listing_ui_session(draft_id, user_id=actor["id"], payload=payload)
            _edit_control_message(
                token, control,
                "📞 Телефон не указан. Введите номер одним сообщением. Для отмены нажмите «Назад».",
                [[{"text": "⬅️ Назад", "callback_data": f"listing|edit|{draft_id}"}]],
            )
            return True

        if field == "foreigners_allowed":
            if payload.get("foreigners_allowed") is True:
                _edit_control_message(
                    token, control,
                    "🇦🇪 Разрешение для иностранных жильцов уже отмечено. Что сделать?",
                    [[
                        {"text": "🗑 Удалить отметку", "callback_data": f"listing|fr|{draft_id}"},
                        {"text": "Оставить как есть", "callback_data": f"listing|fk|{draft_id}"},
                    ]],
                )
                return True
            if not update_listing_draft(
                draft_id, user_id=actor["id"], changes={"foreigners_allowed": True},
                connection=connection,
            ):
                return None
            payload["foreigners_allowed"] = True
            update_listing_ui_session(draft_id, user_id=actor["id"], payload=payload)
            _edit_control_message(
                token, control,
                _editor_text(payload, notice="✅ 🇦🇪 Разрешение для иностранных жильцов отмечено."),
                _editor_keyboard(draft_id),
            )
            return True

        if field in {"utilities", "rooms"}:
            prompts = {
                "utilities": "💡 Коммунальные услуги. Выберите вариант:",
                "rooms": "🚪 Выберите тип объекта / комнат:",
            }
            _edit_control_message(
                token, control,
                f"{prompts[field]}\nСейчас: {shown_value}",
                _field_choice_keyboard(draft_id, field),
            )
            return True

        prompt = (
            f"📝 Поле: {_FIELD_LABELS[field]}\n\n"
            f"Сейчас:\n{shown_value}\n\nКак изменить значение?"
        )
        keyboard = [
            [{"text": "✏️ Заменить целиком", "callback_data": f"listing|er|{draft_id}|{field}"}],
            [{"text": "➕ Добавить в конец", "callback_data": f"listing|ea|{draft_id}|{field}"}],
            [{"text": "⬆️ Добавить в начало", "callback_data": f"listing|ep|{draft_id}|{field}"}],
            [{"text": "⬅️ Назад", "callback_data": f"listing|edit|{draft_id}"}],
        ]
        _edit_control_message(token, control, prompt, keyboard)
        return True

    if action == "district_page":
        page = int(field)
        prompt = (
            f"🗺 Выберите район (страница {page + 1} из {_DISTRICT_PAGE_COUNT}). "
            f"Всего вариантов: {len(_DISTRICT_OPTIONS)}."
        )
        _edit_control_message(
            token, control, prompt, _district_picker_keyboard(draft_id, page),
        )
        return True

    if action == "district_select":
        selected_district = _DISTRICT_OPTIONS[int(field)]
        previous_district = str(payload.get("district") or "").strip()
        if not update_listing_draft(
            draft_id, user_id=actor["id"], changes={"district": selected_district},
            connection=connection,
        ):
            return None
        payload["district"] = selected_district

        learning_notice = ""
        if selected_district != previous_district:
            try:
                learned = learn_district_rule(
                    str(payload.get("address") or ""), selected_district,
                    user_id=actor["id"], connection=connection,
                )
                learning_notice = {
                    "saved": "🧠 Для этого адреса добавлено новое правило района.",
                    "already_exists": "🧠 Такое правило района уже есть.",
                    "protected_house_rule": "ℹ️ Специальное правило «улица + дом» сохранено. Изменение применено только к этому объявлению.",
                    "protected_exact_rule": "ℹ️ Точное правило адреса сохранено. Изменение применено только к этому объявлению.",
                    "protected_street_rule": "ℹ️ Существующее правило улицы сохранено. Изменение применено только к этому объявлению.",
                    "existing_rule_conflict": "⚠️ Для этого адреса уже есть другое ручное правило. Оно не перезаписано.",
                    "invalid_address": "ℹ️ Не удалось выделить улицу и дом. Изменение применено только к этому объявлению.",
                }.get(learned.get("status"), "⚠️ Район сохранён в объявлении, но правило обучения не добавлено.")
            except Exception as exc:
                _logger.warning("DISTRICT_RULE_LEARN_FAILED error_type=%s", type(exc).__name__)
                learning_notice = "⚠️ Район сохранён в объявлении, но правило обучения не добавлено."
        else:
            learning_notice = "Район уже был выбран ранее."

        update_listing_ui_session(draft_id, user_id=actor["id"], payload=payload)
        _edit_control_message(
            token, control, _editor_text(payload, notice=f"✅ Район: {selected_district}. {learning_notice}"),
            _editor_keyboard(draft_id),
        )
        return True

    if action == "pick":
        target_field, selected_value = _FIELD_CHOICE_VALUES[field]
        if not update_listing_draft(
            draft_id, user_id=actor["id"], changes={target_field: selected_value},
            connection=connection,
        ):
            return None
        payload[target_field] = selected_value
        update_listing_ui_session(draft_id, user_id=actor["id"], payload=payload)
        label = {
            "utilities": "Коммунальные услуги",
            "rooms": "Тип объекта",
        }[target_field]
        shown_selected_value = selected_value
        _edit_control_message(
            token, control,
            _editor_text(payload, notice=f"✅ {label}: {shown_selected_value}."),
            _editor_keyboard(draft_id),
        )
        return True

    if action in {"edit_replace", "edit_append", "edit_prepend"}:
        mode = action.removeprefix("edit_")
        if not set_pending_listing_edit(
            draft_id, user_id=actor["id"], field=field, chat_id=chat_id, mode=mode,
        ):
            return None
        payload["pending_edit"] = field
        payload["pending_edit_mode"] = mode
        update_listing_ui_session(draft_id, user_id=actor["id"], payload=payload)
        mode_label = {"replace": "заменить", "append": "добавить в конец", "prepend": "добавить в начало"}[mode]
        current_value = str(payload.get(field) or "").strip()
        hint = ""
        if mode == "append" and current_value:
            hint = "\nСуществующий текст сохранится, новый фрагмент будет добавлен после него."
        elif mode == "prepend" and current_value:
            hint = "\nСуществующий текст сохранится, новый фрагмент будет добавлен перед ним."
        prompt = (
            f"📝 Поле «{_FIELD_LABELS[field]}»: режим — {mode_label}.\n"
            "Отправьте новое значение одним сообщением."
            f"{hint}\n\nДля отмены нажмите «Назад»."
        )
        _edit_control_message(
            token, control, prompt,
            [[{"text": "⬅️ Назад", "callback_data": f"listing|edit|{draft_id}"}]],
        )
        return True

    if action == "photos_add":
        _edit_control_message(
            token, control,
            "📷 Отправляйте фотографии сюда отдельными сообщениями или альбомом. "
            "Порядок сохранится. Максимум — 10 фото.",
            [[
                {"text": "✅ Готово", "callback_data": f"listing|photos_done|{draft_id}"},
                {"text": "⬅️ Назад", "callback_data": f"listing|back|{draft_id}"},
            ]],
        )
        return True

    if action == "photos_done":
        refreshed = get_listing_draft(draft_id, user_id=actor["id"]) or {}
        current_payload = refreshed.get("payload") or payload
        if len(current_payload.get("telegram_media_message_ids") or []) != len(
            current_payload.get("telegram_photo_file_ids") or []
        ):
            updated_payload, warning = _refresh_telegram_media_album(
                token, draft_id, actor["id"], current_payload,
            )
            if updated_payload is None:
                _edit_control_message(
                    token, control,
                    warning or "Не удалось обновить альбом.",
                    [[
                        {"text": "⬅️ Назад", "callback_data": f"listing|back|{draft_id}"},
                    ]],
                )
                return True
            current_payload = updated_payload
        update_listing_ui_session(
            draft_id, user_id=actor["id"], payload=current_payload,
        )
        new_control_id = str((current_payload.get("telegram_control") or {}).get("message_id") or "")
        if not new_control_id or new_control_id == str(control.get("message_id") or ""):
            _edit_control_message(
                token, control, _editor_text(current_payload),
                _editor_keyboard(draft_id),
            )
        return True

    if action == "photos_remove":
        photo_ids = payload.get("telegram_photo_file_ids") or []
        if not photo_ids:
            _edit_control_message(
                token, control, "📷 В черновике нет доступных фотографий для удаления.",
                _editor_keyboard(draft_id),
            )
            return True
        keyboard = [
            [{"text": f"🗑 Удалить фото {index + 1}", "callback_data": f"listing|photo_remove|{draft_id}|{index}"}]
            for index in range(len(photo_ids))
        ]
        keyboard.append([{"text": "⬅️ Назад", "callback_data": f"listing|back|{draft_id}"}])
        _edit_control_message(
            token, control, f"🗑 В черновике {len(photo_ids)} фото. Выберите, какое удалить:",
            keyboard,
        )
        return True

    if action == "photo_remove":
        removed = remove_listing_photo_file_id(
            draft_id, user_id=actor["id"], index=photo_index,
        )
        if removed is None:
            return None
        current_payload = removed["payload"]
        updated_payload, warning = _refresh_telegram_media_album(
            token, draft_id, actor["id"], current_payload,
        )
        if updated_payload is not None:
            current_payload = updated_payload
        update_listing_ui_session(
            draft_id, user_id=actor["id"], payload=current_payload,
        )
        new_control_id = str((current_payload.get("telegram_control") or {}).get("message_id") or "")
        if new_control_id and new_control_id != str(control.get("message_id") or ""):
            return True
        editor_text = _editor_text(current_payload)
        if warning:
            editor_text += "\n\n⚠️ " + warning
            keyboard = [[
                {"text": "⬅️ Назад", "callback_data": f"listing|back|{draft_id}"},
            ]]
        else:
            keyboard = _editor_keyboard(draft_id)
        _edit_control_message(token, control, editor_text, keyboard)
        return True

    if action == "photos_clear_q":
        _edit_control_message(
            token, control, "🧹 Удалить все фотографии из черновика? Это действие нельзя отменить.",
            [[
                {"text": "🗑 Да, очистить все фото", "callback_data": f"listing|photos_clear|{draft_id}"},
                {"text": "↩️ Отмена", "callback_data": f"listing|photos_clear_cancel|{draft_id}"},
            ]],
        )
        return True

    if action == "photos_clear":
        if not clear_listing_photo_file_ids(draft_id, user_id=actor["id"]):
            return None
        refreshed = get_listing_draft(draft_id, user_id=actor["id"]) or {}
        current_payload = refreshed.get("payload") or {}
        updated_payload, warning = _refresh_telegram_media_album(
            token, draft_id, actor["id"], current_payload,
        )
        if updated_payload is not None:
            current_payload = updated_payload
        update_listing_ui_session(
            draft_id, user_id=actor["id"], payload=current_payload,
        )
        new_control_id = str((current_payload.get("telegram_control") or {}).get("message_id") or "")
        if new_control_id and new_control_id != str(control.get("message_id") or ""):
            return True
        editor_text = _editor_text(current_payload)
        if warning:
            editor_text += "\n\n⚠️ " + warning
            keyboard = [[
                {"text": "⬅️ Назад", "callback_data": f"listing|back|{draft_id}"},
            ]]
        else:
            keyboard = _editor_keyboard(draft_id)
        _edit_control_message(token, control, editor_text, keyboard)
        return True

    if action == "photos_clear_cancel":
        _edit_control_message(
            token, control, _editor_text(payload), _editor_keyboard(draft_id),
        )
        return True

    if action == "back":
        _edit_control_message(
            token, control, "✅ Объявление обработано. Выберите действие:",
            _main_keyboard(draft_id),
        )
        return True

    result = _duplicate_result_payload(payload)

    if action == "publish":
        invalidate_listing_ui_session(draft_id, user_id=actor["id"])
        return _publish_preview(
            token, callback_id, control, draft_id, actor, payload, result,
        )

    if action == "publish_confirm":
        invalidate_listing_ui_session(draft_id, user_id=actor["id"])
        return _confirm_persistent_publish(
            token, callback_id, draft_id, actor, str(field), payload,
        )
    if action in {"add", "add_db"}:
        database_only = action == "add_db"
        rejected = payload.get("rejected_duplicate_property_ids") or []
        try:
            candidates = find_duplicate_candidates(
                draft=result, excluded_property_ids=rejected,
            )
        except Exception:
            _telegram_post(
                _telegram_api(token, "sendMessage"),
                json={
                    "chat_id": chat_id,
                    "text": "Не удалось проверить возможные дубли в PostgreSQL. "
                            "Новый объект не создавал.",
                },
                timeout=20,
            )
            return None
        if candidates:
            candidate = dict(candidates[0])
            candidate["last_seen_at"] = str(candidate.get("last_seen_at") or "")
            update_listing_draft(
                draft_id, user_id=actor["id"],
                changes={
                    "duplicate_candidate": candidate,
                    "catalog_add_mode": "database_only" if database_only else "with_vk",
                },
            )
            payload.update({
                "duplicate_candidate": candidate,
                "catalog_add_mode": "database_only" if database_only else "with_vk",
            })
            update_listing_ui_session(draft_id, user_id=actor["id"], payload=payload)
            _show_duplicate_candidate(token, control, draft_id, candidate)
            return True
        prepared = _prepare_property_catalog_add(
            token=token, chat_id=chat_id, draft_id=draft_id,
            actor=actor, payload=payload, result=result,
            send_to_vk=not database_only,
        )
        _schedule_catalog_vk_delivery_if_queued(prepared, actor)
        return prepared

    if action in {"duplicate_update", "duplicate_new"}:
        candidate = payload.get("duplicate_candidate") or {}
        target_id = None
        if action == "duplicate_update":
            target_id = candidate.get("property_id")
            if not target_id or str(target_id).replace("-", "")[:12] != str(field).lower():
                return None
        prepared = _prepare_property_catalog_add(
            token=token, chat_id=chat_id, draft_id=draft_id,
            actor=actor, payload=payload, result=result,
            target_property_id=target_id,
            send_to_vk=payload.get("catalog_add_mode") != "database_only",
        )
        _schedule_catalog_vk_delivery_if_queued(prepared, actor)
        return prepared

    if action == "duplicate_reject":
        candidate = payload.get("duplicate_candidate") or {}
        candidate_id = candidate.get("property_id")
        if not candidate_id or str(candidate_id).replace("-", "")[:12] != str(field).lower():
            return None
        rejected = list(payload.get("rejected_duplicate_property_ids") or [])
        if candidate_id not in rejected:
            rejected.append(candidate_id)
        update_listing_draft(
            draft_id, user_id=actor["id"],
            changes={
                "rejected_duplicate_property_ids": rejected,
                "duplicate_candidate": None,
            },
        )
        payload["rejected_duplicate_property_ids"] = rejected
        payload["duplicate_candidate"] = None
        update_listing_ui_session(draft_id, user_id=actor["id"], payload=payload)
        try:
            candidates = find_duplicate_candidates(
                draft=result, excluded_property_ids=rejected,
            )
        except Exception:
            _telegram_post(
                _telegram_api(token, "sendMessage"),
                json={
                    "chat_id": chat_id,
                    "text": "Кандидат отклонён, но следующий поиск не удался. "
                            "Новый объект не создавал.",
                },
                timeout=20,
            )
            return None
        if candidates:
            next_candidate = dict(candidates[0])
            next_candidate["last_seen_at"] = str(next_candidate.get("last_seen_at") or "")
            update_listing_draft(
                draft_id, user_id=actor["id"],
                changes={"duplicate_candidate": next_candidate},
            )
            payload["duplicate_candidate"] = next_candidate
            update_listing_ui_session(draft_id, user_id=actor["id"], payload=payload)
            _show_duplicate_candidate(token, control, draft_id, next_candidate)
            return True
        prepared = _prepare_property_catalog_add(
            token=token, chat_id=chat_id, draft_id=draft_id,
            actor=actor, payload=payload, result=result,
            send_to_vk=payload.get("catalog_add_mode") != "database_only",
        )
        _schedule_catalog_vk_delivery_if_queued(prepared, actor)
        return prepared
    return None


def _handle_pending_listing_message_impl(message: dict, actor: dict, token: str) -> bool:
    """Consume the next private text message for the owner's active field edit."""
    chat = message.get("chat") or {}
    chat_id = str(chat.get("id") or "")
    text_value = str(message.get("text") or "").strip()
    if not chat_id or not actor or not actor.get("id"):
        return False
    lookup_started = time.perf_counter()
    try:
        pending = get_pending_listing_edit(user_id=actor["id"], chat_id=chat_id)
    except Exception as exc:
        _logger.info(
            "LISTING_FIELD_LOOKUP duration_ms=%d outcome=error error_type=%s",
            round((time.perf_counter() - lookup_started) * 1000), type(exc).__name__,
        )
        logging.getLogger(__name__).exception(
            "Pending listing edit lookup failed (%s)", type(exc).__name__,
        )
        try:
            _telegram_post(
                _telegram_api(token, "sendMessage"),
                json={"chat_id": chat_id, "text": "Не удалось получить состояние редактора. Черновик не изменён; попробуйте ещё раз."},
                timeout=15,
            )
        except requests.RequestException:
            pass
        return True
    _logger.info(
        "LISTING_FIELD_LOOKUP duration_ms=%d outcome=%s",
        round((time.perf_counter() - lookup_started) * 1000),
        "found" if pending is not None else "miss",
    )
    if pending is None:
        return False
    payload = pending.get("payload") or {}
    control = payload.get("telegram_control") or {}
    if payload.get("pending_edit") == "photos_add":
        photo_sizes = message.get("photo") or []
        if not photo_sizes:
            _telegram_post(
                _telegram_api(token, "sendMessage"),
                json={"chat_id": chat_id, "text": "📷 Отправьте фотографию или нажмите «Готово»."},
                timeout=20,
            )
            return True
        largest = photo_sizes[-1] if isinstance(photo_sizes, list) else {}
        file_id = largest.get("file_id") if isinstance(largest, dict) else None
        if not file_id:
            return True
        added = add_listing_photo_file_id(
            pending["id"], user_id=actor["id"], chat_id=chat_id, file_id=file_id,
        )
        if not added:
            return True
        if added.get("limit_reached"):
            note = "Достигнут лимит в 10 фотографий. Нажмите «Готово»."
        elif added.get("duplicate"):
            note = f"Это фото уже добавлено. Сейчас фотографий: {added['count']}."
        else:
            note = f"Фото добавлено. Сейчас фотографий: {added['count']} из 10."
        latest = get_listing_draft(pending["id"], user_id=actor["id"]) or {}
        if latest.get("payload"):
            update_listing_ui_session(
                pending["id"], user_id=actor["id"], payload=latest["payload"],
            )
        _edit_control_message(
            token, control, note,
            [[
                {"text": "Готово", "callback_data": f"listing|photos_done|{pending['id']}"},
                {"text": "⬅️ Назад", "callback_data": f"listing|back|{pending['id']}"},
            ]],
        )
        return True
    if not text_value:
        return False
    save_started = time.perf_counter()
    try:
        updated = complete_pending_listing_edit(
            pending["id"], user_id=actor["id"], chat_id=chat_id,
            value=text_value,
        )
    except ValueError as exc:
        _logger.info(
            "LISTING_FIELD_SAVE duration_ms=%d outcome=validation_error",
            round((time.perf_counter() - save_started) * 1000),
        )
        _telegram_post(
            _telegram_api(token, "sendMessage"),
            json={"chat_id": chat_id, "text": str(exc)},
            timeout=15,
        )
        return True
    except Exception as exc:
        _logger.info(
            "LISTING_FIELD_SAVE duration_ms=%d outcome=error error_type=%s",
            round((time.perf_counter() - save_started) * 1000), type(exc).__name__,
        )
        logging.getLogger(__name__).exception(
            "Pending listing edit save failed (%s)", type(exc).__name__,
        )
        try:
            _telegram_post(
                _telegram_api(token, "sendMessage"),
                json={"chat_id": chat_id, "text": "Не удалось сохранить значение в базе. Черновик не подтверждён; попробуйте отправить значение ещё раз."},
                timeout=15,
            )
        except requests.RequestException:
            pass
        return True
    _logger.info(
        "LISTING_FIELD_SAVE duration_ms=%d outcome=%s",
        round((time.perf_counter() - save_started) * 1000),
        "saved" if updated is not None else "missing",
    )
    if updated is None:
        _telegram_post(
            _telegram_api(token, "sendMessage"),
            json={"chat_id": chat_id, "text": "Не нашёл активное поле для сохранения. Откройте редактор объявления и выберите поле ещё раз."},
            timeout=15,
        )
        return True
    payload = updated["payload"]
    update_listing_ui_session(
        pending["id"], user_id=actor["id"], payload=payload,
    )
    control = payload.get("telegram_control") or {}
    try:
        _edit_control_message(
            token, control, _editor_text(payload), _editor_keyboard(updated["id"]),
        )
    except Exception as exc:
        logging.getLogger(__name__).exception(
            "Listing field saved but editor refresh failed (%s)", type(exc).__name__,
        )
        # The value is already persisted; provide an explicit acknowledgement
        # even if Telegram refuses to edit the control message.
        try:
            _telegram_post(
                _telegram_api(token, "sendMessage"),
                json={"chat_id": chat_id, "text": f"✅ Сохранил значение поля «{_FIELD_LABELS.get(updated.get('field'), 'объявления')}». Откройте редактор повторно, чтобы увидеть обновлённую карточку."},
                timeout=15,
            )
        except requests.RequestException:
            pass
    return True

 
def handle_pending_listing_message(message: dict, actor: dict, token: str) -> bool:
    """Measure end-to-end pending-field message handling without logging user data."""
    started = time.perf_counter()
    try:
        handled = _handle_pending_listing_message_impl(message, actor, token)
    except Exception as exc:
        _logger.info(
            "LISTING_FIELD_MESSAGE duration_ms=%d outcome=error error_type=%s",
            round((time.perf_counter() - started) * 1000), type(exc).__name__,
        )
        raise
    _logger.info(
        "LISTING_FIELD_MESSAGE duration_ms=%d outcome=%s",
        round((time.perf_counter() - started) * 1000),
        "handled" if handled else "unhandled",
    )
    return handled
