"""Optional PostgreSQL worker API for the internal team queue."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import time
import threading
from uuid import uuid4
import requests
from flask import Blueprint, jsonify, request

from property_catalog import (
    claim_next_catalog_vk_delivery, finish_catalog_vk_delivery,
    claim_next_catalog_vk_notification, finish_catalog_vk_notification,
    recover_expired_catalog_vk_deliveries,
    mark_catalog_vk_delivery_sending, set_catalog_vk_delivery_source_status,
    renew_catalog_vk_delivery_lease, update_catalog_vk_delivery_progress,
)
from team_jobs import (
    claim_next_job, complete_job, fail_job, get_job, mark_job_sending,
    mark_job_unknown, renew_job_lease, retry_job,
)
from team_vk_adapter import (
    send_message as send_vk_message,
    upload_message_photos as upload_vk_message_photos,
)
from listing_history import record_successful_processing
from listing_drafts import (
    create_or_update_listing_draft, set_listing_draft_control_message,
    set_listing_draft_media_metadata, update_listing_draft,
)
from listing_ui_state import warm_listing_ui_session
from worker_config import resolve_database_environment
from vk_action_policy import vk_actions_enabled
from media_repository import (
    enqueue_media_assets, enqueue_media_asset, get_media_asset,
    enqueue_local_media_assets, get_local_media_assets_for_worker_job,
    complete_direct_media_upload, fail_direct_media_upload, MediaRepositoryError,
)

team_worker_api = Blueprint("team_worker_api", __name__)
logger = logging.getLogger(__name__)
_catalog_vk_executor_lock = threading.Lock()
_catalog_vk_pending_lock = threading.Lock()
_catalog_vk_pending = False


class _CatalogVKLeaseHeartbeat:
    """Keep a long-running VK send fenced by a renewable PostgreSQL lease."""

    def __init__(self, delivery_id: str, worker_id: str, *, interval_seconds: int = 45):
        self.delivery_id = delivery_id
        self.worker_id = worker_id
        self.interval_seconds = max(5, int(interval_seconds))
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run,
            name="catalog-vk-lease-heartbeat",
            daemon=True,
        )
        self.lease_lost = False

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=10)

    def _run(self):
        while not self._stop.wait(self.interval_seconds):
            try:
                renewed = renew_catalog_vk_delivery_lease(
                    self.delivery_id,
                    worker_id=self.worker_id,
                    lease_seconds=300,
                )
            except Exception as exc:
                logger.warning(
                    "CATALOG_VK_LEASE_RENEW_FAILED id=%s error_type=%s",
                    self.delivery_id, type(exc).__name__,
                )
                continue
            if not renewed:
                self.lease_lost = True
                logger.warning(
                    "CATALOG_VK_LEASE_LOST id=%s worker=%s",
                    self.delivery_id, self.worker_id,
                )
                return


def _log_telegram_delivery_stage(stage: str, started_at: float) -> None:
    logger.info(
        "TELEGRAM_DELIVERY_STAGE stage=%s duration_ms=%.1f",
        stage, (time.perf_counter() - started_at) * 1000,
    )


def _telegram_notice_accepted(response) -> bool:
    """Return true only for a confirmed successful Telegram Bot API response."""
    if response is None:
        return False
    status_code = getattr(response, "status_code", None)
    if not isinstance(status_code, int) or not 200 <= status_code < 300:
        return False
    try:
        body = response.json()
    except (ValueError, AttributeError, TypeError):
        return False
    return isinstance(body, dict) and body.get("ok") is True


def _warm_telegram_listing_ui_session(
    draft_id: str, *, user_id: int, chat_id: str | int,
    control_message_id: str | int, payload: dict,
) -> None:
    """Warm the Redis UI cache only after the control reference is durable."""
    cached_payload = dict(payload or {})
    cached_payload["telegram_control"] = {
        "chat_id": str(chat_id),
        "message_id": str(control_message_id),
    }
    warm_listing_ui_session(
        draft_id, user_id=user_id, telegram_user_id=chat_id,
        chat_id=chat_id, control_message_id=control_message_id,
        payload=cached_payload,
    )


def queue_enabled() -> bool:
    return os.getenv("TEAM_BOT_QUEUE_ENABLED", "false").strip().lower() in {
        "1", "true", "yes", "on",
    }


def _worker_identity() -> str:
    supplied = request.headers.get("X-Worker-ID", "").strip()
    if supplied and len(supplied) <= 128 and all(
        character.isalnum() or character in "-_." for character in supplied
    ):
        return supplied
    # A configured fallback is only a prefix, not a fencing identity.
    # Multiple web instances share environment variables; a per-schedule UUID
    # prevents a stale worker from matching a later lease owned by a peer.
    configured = os.getenv("TEAM_BOT_WORKER_ID", "local-listing-worker").strip()
    prefix = configured[:80] or "local-listing-worker"
    return f"{prefix}-{uuid4().hex}"


def _authorized() -> bool:
    expected = os.getenv("LOCAL_SERVER_SECRET", "").strip()
    supplied = request.headers.get("X-Local-Secret", "")
    return bool(expected and supplied) and hmac.compare_digest(
        expected.encode("utf-8"), supplied.encode("utf-8")
    )


def _format_listing(result: dict) -> str:
    if result.get("diagnostic_only"):
        reason = str(result.get("reason") or "Неизвестная ошибка").strip()
        access = str(result.get("access") or "не определён").strip()
        url = str(result.get("url") or "").strip()
        parts = [
            "⚠️ Не удалось получить данные объявления.",
            f"Причина: {reason}",
            f"Доступ: {access}",
        ]
        if url:
            parts.append(f"Ссылка: {url}")
        return "\n".join(parts)[:3900]

    parts = []
    title = str(result.get("title") or "").strip()
    if title:
        parts.append(title)
    foreigners_allowed = result.get("foreigners_allowed")
    if foreigners_allowed is True:
        parts.append("🇦🇪 Можно иностранцев")
    price = str(result.get("price") or "").strip()
    if price:
        parts.append(f"💰 Цена: {price} ₽")
    rooms = str(result.get("rooms") or "").strip()
    if rooms:
        parts.append(f"🏠 {rooms}")
    for key, label, icon in (
        ("address", "Адрес", "📍"), ("district", "Район", "🏘"),
        ("area", "Площадь", "📐"), ("floor", "Этаж", "🏢"),
        ("total_floors", "Этажность", "🏬"), ("deposit", "Залог", "💳"),
        ("prepayment", "Предоплата", "💵"), ("utilities", "Коммунальные услуги", "🧾"),
        ("phone", "Телефон", "📞"),
    ):
        value = str(result.get(key) or "").strip()
        if value:
            parts.append(f"{icon} {label}: {value}")
    description = str(result.get("description") or "").strip()
    if description:
        parts.append(description[:2500])
    url = str(result.get("url") or "").strip()
    if url:
        parts.append(f"🔗 {url}")
    return "\n".join(parts)[:3900] or "Объявление обработано, но данные не распознаны."


class _DeliveryOutcomeUnknown(RuntimeError):
    """The remote API may have accepted the message; automatic resend is unsafe."""


class _DeliveryRejected(RuntimeError):
    """The remote API explicitly rejected the message; retry is safe."""


class _DeliveryBlocked(RuntimeError):
    """A delivery is disallowed by the resolved runtime policy."""


def _require_production_vk_delivery() -> None:
    try:
        environment = resolve_database_environment()
    except ValueError:
        raise _DeliveryBlocked(
            "VK delivery requires a recognized production environment"
        ) from None
    if environment != "production":
        raise _DeliveryBlocked("VK delivery is disabled outside production")

    configured_flag = os.getenv("WORKER_VK_ACTIONS_ENABLED")
    if configured_flag is not None and configured_flag.strip().lower() not in {
        "1", "true", "yes", "on",
    }:
        raise _DeliveryBlocked("VK delivery is disabled by configuration")


def _telegram_post_state(endpoint: str, **kwargs):
    kwargs.setdefault("allow_redirects", False)
    try:
        response = requests.post(endpoint, **kwargs)
    except requests.exceptions.ConnectTimeout:
        return False, None
    except Exception:
        return None, None

    status_code = getattr(response, "status_code", None)
    if isinstance(status_code, int) and 300 <= status_code < 400:
        return None, response
    try:
        body = response.json()
    except (ValueError, AttributeError):
        return None, response
    if not isinstance(body, dict):
        return None, response
    if body.get("ok") is False:
        return False, response
    if body.get("ok") is True and response.ok:
        return True, response
    return None, response


def _enqueue_telegram_draft_media(draft_id: str, file_ids: list[str]) -> None:
    """Queue durable server-side copies after the Telegram album/control card is visible."""
    if not file_ids:
        return
    try:
        queued = enqueue_media_assets(
            [{"file_id": file_id, "sort_order": index} for index, file_id in enumerate(file_ids[:10])],
            draft_id=draft_id,
        )
        logger.info(
            "MEDIA_SYNC_ENQUEUED source=telegram count=%s queued=%s",
            len(queued), sum(1 for item in queued if item.get("queued")),
        )
    except Exception as exc:
        # Telegram file IDs are already persisted in listing_drafts. Do not
        # turn a successful user-visible delivery into an ambiguous delivery.
        logger.warning(
            "MEDIA_SYNC_ENQUEUE_FAILED draft_id=%s error_type=%s",
            str(draft_id)[:64], type(exc).__name__,
        )


def send_listing_control_card(job: dict, result: dict, delivery_response):
    """Attach the persistent unified control panel after a source-specific delivery."""
    token = os.getenv("TG_BOT_TOKEN", "").strip()
    if not token:
        raise _DeliveryRejected("Telegram bot token is not configured")
    if not job.get("user_id"):
        raise _DeliveryRejected("Telegram listing has no authorized owner")

    photos_count = min(len(result.get("photos") or []), 10)
    draft_payload = {
        key: value for key, value in result.items()
        if key not in {
            "photos", "photo_bytes", "photos_base64", "media_bytes",
            "_local_media_manifest",
        }
    }
    draft_payload["photos_count"] = photos_count
    draft_payload.setdefault("source_url", job.get("source_url"))

    draft_started = time.perf_counter()
    draft_id = create_or_update_listing_draft(
        user_id=job["user_id"], platform="telegram", job_id=None,
        payload=draft_payload,
    )
    _log_telegram_delivery_stage("draft_create", draft_started)
    body = delivery_response.json() if delivery_response is not None else {}
    delivered = body.get("result") if isinstance(body, dict) else None
    if isinstance(delivered, list):
        messages = [
            item for item in delivered
            if isinstance(item, dict) and item.get("message_id") is not None
        ]
    elif isinstance(delivered, dict) and delivered.get("message_id") is not None:
        messages = [delivered]
    else:
        messages = []

    message_ids = [item["message_id"] for item in messages]
    photo_file_ids = []
    for item in messages:
        sizes = item.get("photo") or []
        if isinstance(sizes, list) and sizes:
            largest = sizes[-1]
            if isinstance(largest, dict) and largest.get("file_id"):
                photo_file_ids.append(str(largest["file_id"]))

    if photos_count and len(photo_file_ids) == photos_count:
        metadata_started = time.perf_counter()
        if not set_listing_draft_media_metadata(
            draft_id, user_id=job["user_id"],
            message_ids=message_ids, file_ids=photo_file_ids,
        ):
            raise _DeliveryOutcomeUnknown(
                "Source album was delivered but Telegram media metadata was not persisted"
            )
        _log_telegram_delivery_stage("album_metadata_persist", metadata_started)
        draft_payload["telegram_photo_file_ids"] = photo_file_ids[:10]

    keyboard = {
        "inline_keyboard": [
            [{"text": "📤 Опубликовать", "callback_data": f"listing|publish|{draft_id}"}],
            [
                {"text": "✏️ Редактировать", "callback_data": f"listing|edit|{draft_id}"},
                {"text": "➕ Добавить объект", "callback_data": f"listing|add|{draft_id}"},
            ],
        ]
    }
    if not photos_count:
        if not messages:
            raise _DeliveryOutcomeUnknown(
                "Text listing was delivered but its Telegram message ID is unavailable"
            )
        control_message_id = messages[-1]["message_id"]
        control_send_started = time.perf_counter()
        control_state, _control_response = _telegram_post_state(
            f"https://api.telegram.org/bot{token}/editMessageReplyMarkup",
            json={
                "chat_id": job["destination_peer_id"],
                "message_id": control_message_id,
                "reply_markup": keyboard,
            },
            timeout=45,
        )
        _log_telegram_delivery_stage("control_panel_send", control_send_started)
        if control_state is not True:
            raise _DeliveryOutcomeUnknown(
                "Text listing was delivered but its control keyboard could not be confirmed"
            )
        control_persist_started = time.perf_counter()
        if not set_listing_draft_control_message(
            draft_id, user_id=job["user_id"],
            chat_id=job["destination_peer_id"], message_id=control_message_id,
        ):
            raise _DeliveryOutcomeUnknown(
                "Text listing keyboard was attached but its control reference was not persisted"
            )
        _log_telegram_delivery_stage("control_reference_persist", control_persist_started)
        _warm_telegram_listing_ui_session(
            draft_id, user_id=job["user_id"],
            chat_id=job["destination_peer_id"],
            control_message_id=control_message_id, payload=draft_payload,
        )
        return {
            "draft_id": draft_id,
            "media_message_ids": [],
            "control_message_id": control_message_id,
        }

    control_send_started = time.perf_counter()
    control_state, control_response = _telegram_post_state(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={
            "chat_id": job["destination_peer_id"],
            "text": "Объявление обработано. Выберите действие:",
            "reply_markup": keyboard,
        },
        timeout=45,
    )
    _log_telegram_delivery_stage("control_panel_send", control_send_started)
    if control_state is None:
        raise _DeliveryOutcomeUnknown(
            "Source listing delivered; management message outcome is unknown"
        )
    if control_state is False:
        raise _DeliveryOutcomeUnknown(
            "Source listing delivered but Telegram rejected its management message"
        )
    try:
        control_body = control_response.json()
        control_result = control_body.get("result") if isinstance(control_body, dict) else None
        control_message_id = (
            control_result.get("message_id")
            if isinstance(control_result, dict) else None
        )
        control_persist_started = time.perf_counter()
        if control_message_id is None or not set_listing_draft_control_message(
            draft_id, user_id=job["user_id"],
            chat_id=job["destination_peer_id"], message_id=control_message_id,
        ):
            raise RuntimeError("Could not persist control-message reference")
        _log_telegram_delivery_stage("control_reference_persist", control_persist_started)
        _warm_telegram_listing_ui_session(
            draft_id, user_id=job["user_id"],
            chat_id=job["destination_peer_id"],
            control_message_id=control_message_id, payload=draft_payload,
        )
    except Exception as exc:
        raise _DeliveryOutcomeUnknown(
            "Listing and control message were sent but control reference was not persisted"
        ) from exc

    if photos_count and len(photo_file_ids) == photos_count:
        _enqueue_telegram_draft_media(draft_id, photo_file_ids)

    return {
        "draft_id": draft_id,
        "media_message_ids": message_ids if photos_count and len(photo_file_ids) == photos_count else [],
        "control_message_id": control_message_id,
    }


def _deliver(job: dict, result: dict):
    text = _format_listing(result)
    destination = job["destination_platform"]
    peer_id = job["destination_peer_id"]
    photos = []
    for encoded in (result.get("photos") or [])[:10]:
        try:
            decoded = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError) as exc:
            raise ValueError("Worker returned an invalid base64 photo") from exc
        if decoded:
            photos.append(decoded)

    if destination == "telegram":
        token = os.getenv("TG_BOT_TOKEN", "").strip()
        if not token:
            raise RuntimeError("TG_BOT_TOKEN is not configured")
        api = f"https://api.telegram.org/bot{token}"

        # Persist the editable draft before the first external send. If the
        # database is unavailable, delivery has not started and retry is safe.
        if not job.get("user_id"):
            raise _DeliveryRejected("Telegram listing job has no authorized owner")
        draft_payload = {
            key: value for key, value in result.items()
            if key not in {
                "photos", "photo_bytes", "photos_base64", "media_bytes",
                "_local_media_manifest",
            }
        }
        draft_payload["photos_count"] = len(photos)
        draft_payload.setdefault("source_url", job.get("source_url"))
        draft_started = time.perf_counter()
        try:
            draft_id = create_or_update_listing_draft(
                user_id=job["user_id"],
                platform="telegram",
                job_id=job.get("id"),
                payload=draft_payload,
            )
        except Exception as exc:
            raise _DeliveryRejected(
                "Could not persist Telegram listing draft before delivery"
            ) from exc
        _log_telegram_delivery_stage("draft_create", draft_started)

        # Register local originals transactionally before the Telegram album is
        # visible. The later editor callback can then avoid queuing duplicate
        # Telegram-file ingestion for these same photo slots.
        local_media_registered = False
        local_media_assets = []
        local_manifest = result.get("_local_media_manifest")
        if media_local_upload_enabled() and isinstance(local_manifest, dict):
            try:
                if (
                    local_manifest.get("worker_job_id") == str(job.get("id") or "")
                    and local_manifest.get("source_platform") == result.get("source")
                    and isinstance(local_manifest.get("photos"), list)
                    and len(local_manifest["photos"]) == len(photos)
                ):
                    local_assets = enqueue_local_media_assets(
                        worker_job_id=str(job["id"]),
                        source_platform=str(result.get("source") or ""),
                        media_version=local_manifest.get("media_version", 1),
                        draft_id=draft_id,
                        photos=local_manifest["photos"],
                    )
                    local_media_registered = (
                        len(local_assets) == len(local_manifest["photos"])
                        and all(item.get("queued") or item.get("status") == "ready" for item in local_assets)
                    )
                    if local_media_registered:
                        local_media_assets = [
                            {
                                "photo_index": index,
                                "asset_id": item["asset_id"],
                                "asset_status": item["status"],
                            }
                            for index, item in enumerate(local_assets)
                        ]
            except Exception as exc:
                if isinstance(exc, MediaRepositoryError):
                    # An immutable idempotency collision means this worker job
                    # reference was reused for different photo bytes. Retire
                    # stale local intents so Telegram file IDs remain eligible.
                    try:
                        for stale_asset in get_local_media_assets_for_worker_job(str(job.get("id") or "")):
                            fail_direct_media_upload(
                                stale_asset["id"], error_category="local_metadata_conflict",
                            )
                    except Exception as fallback_exc:
                        logger.warning(
                            "LOCAL_MEDIA_CONFLICT_FALLBACK_FAILED job=%s error_type=%s",
                            str(job.get("id") or "")[:64], type(fallback_exc).__name__,
                        )
                logger.warning(
                    "LOCAL_MEDIA_INTENT_REGISTER_FAILED job=%s error_type=%s",
                    str(job.get("id") or "")[:64], type(exc).__name__,
                )

        keyboard = {
            "inline_keyboard": [
                [{"text": "📤 Опубликовать", "callback_data": f"listing|publish|{draft_id}"}],
                [
                    {"text": "✏️ Редактировать", "callback_data": f"listing|edit|{draft_id}"},
                    {"text": "➕ Добавить объект", "callback_data": f"listing|add|{draft_id}"},
                ],
            ]
        }

        if len(photos) == 1:
            endpoint = f"{api}/sendPhoto"
            send_kwargs = {
                "data": {"chat_id": peer_id, "caption": text[:1024]},
                "files": {"photo": ("listing.jpg", photos[0], "image/jpeg")},
                "timeout": 90,
            }
        elif len(photos) > 1:
            media = []
            files = []
            for index, photo in enumerate(photos):
                key = f"photo{index}"
                media.append({
                    "type": "photo",
                    "media": f"attach://{key}",
                    **({"caption": text[:1024]} if index == 0 else {}),
                })
                files.append((key, (f"listing_{index}.jpg", photo, "image/jpeg")))
            endpoint = f"{api}/sendMediaGroup"
            send_kwargs = {
                "data": {
                    "chat_id": peer_id,
                    "media": json.dumps(media, ensure_ascii=False),
                },
                "files": files,
                "timeout": 120,
            }
        else:
            endpoint = f"{api}/sendMessage"
            send_kwargs = {
                "json": {
                    "chat_id": peer_id,
                    "text": text,
                    "reply_markup": keyboard,
                },
                "timeout": 45,
            }

        media_sent = bool(photos)
        send_started = time.perf_counter()
        delivery_state, response = _telegram_post_state(endpoint, **send_kwargs)
        _log_telegram_delivery_stage(
            "album_send" if photos else "initial_message_send", send_started,
        )
        if photos and delivery_state is False:
            media_sent = False
            # The media request was explicitly rejected or never connected.
            # Only in this case is one text-only fallback safe.
            delivery_state, response = _telegram_post_state(
                f"{api}/sendMessage",
                json={
                    "chat_id": peer_id,
                    "text": text,
                    "reply_markup": keyboard,
                },
                timeout=45,
            )

        if delivery_state is None:
            raise _DeliveryOutcomeUnknown(
                "Telegram delivery result is unknown; automatic resend suppressed"
            )
        if delivery_state is False:
            raise _DeliveryRejected("Telegram explicitly rejected delivery")

        try:
            body = response.json() if response is not None else {}
            delivered = body.get("result") if isinstance(body, dict) else None
            if isinstance(delivered, list):
                media_ids = [
                    item.get("message_id") for item in delivered
                    if isinstance(item, dict) and item.get("message_id") is not None
                ]
            elif isinstance(delivered, dict) and delivered.get("message_id") is not None:
                media_ids = [delivered["message_id"]]
            else:
                media_ids = []
            if not media_ids:
                raise ValueError("Telegram success response omitted message IDs")
            photo_file_ids = []
            if photos and isinstance(delivered, list):
                for item in delivered:
                    sizes = item.get("photo") if isinstance(item, dict) else None
                    if isinstance(sizes, list) and sizes:
                        largest = sizes[-1]
                        if isinstance(largest, dict) and largest.get("file_id"):
                            photo_file_ids.append(str(largest["file_id"]))
            elif photos and isinstance(delivered, dict):
                sizes = delivered.get("photo")
                if isinstance(sizes, list) and sizes:
                    largest = sizes[-1]
                    if isinstance(largest, dict) and largest.get("file_id"):
                        photo_file_ids.append(str(largest["file_id"]))
            if media_sent and len(photo_file_ids) != len(photos):
                raise ValueError("Telegram response did not contain every uploaded photo reference")
            if media_sent:
                metadata_started = time.perf_counter()
                if not set_listing_draft_media_metadata(
                    draft_id, user_id=job["user_id"],
                    message_ids=media_ids, file_ids=photo_file_ids,
                ):
                    raise RuntimeError("Could not persist Telegram album metadata")
                _log_telegram_delivery_stage("album_metadata_persist", metadata_started)
                draft_payload["telegram_photo_file_ids"] = photo_file_ids[:10]
        except Exception as exc:
            raise _DeliveryOutcomeUnknown(
                "Telegram media was sent but its message references were not persisted"
            ) from exc

        if not media_sent:
            control_message_id = media_ids[-1]
            if not set_listing_draft_control_message(
                draft_id, user_id=job["user_id"], chat_id=peer_id,
                message_id=control_message_id,
            ):
                raise _DeliveryOutcomeUnknown(
                    "Telegram text card was sent but its control reference was not persisted"
                )
            _warm_telegram_listing_ui_session(
                draft_id, user_id=job["user_id"], chat_id=peer_id,
                control_message_id=control_message_id, payload=draft_payload,
            )
            return {
                "draft_id": draft_id,
                "media_message_ids": [],
                "control_message_id": control_message_id,
                "local_media_registered": local_media_registered,
                "local_media_assets": local_media_assets,
            }

        control_send_started = time.perf_counter()
        control_state, control_response = _telegram_post_state(
            f"{api}/sendMessage",
            json={
                "chat_id": peer_id,
                "text": "Объявление обработано. Выберите действие:",
                "reply_markup": keyboard,
            },
            timeout=45,
        )
        _log_telegram_delivery_stage("control_panel_send", control_send_started)
        if control_state is None:
            raise _DeliveryOutcomeUnknown(
                "Listing delivered; management message outcome is unknown"
            )
        if control_state is False:
            # The listing itself is already delivered. Do not retry the whole
            # job just because the separate control panel was rejected.
            raise _DeliveryOutcomeUnknown(
                "Listing delivered but Telegram rejected the management message"
            )
        control_persist_started = time.perf_counter()
        try:
            control_body = control_response.json()
            control_result = control_body.get("result") if isinstance(control_body, dict) else None
            control_message_id = (
                control_result.get("message_id")
                if isinstance(control_result, dict) else None
            )
            if control_message_id is None or not set_listing_draft_control_message(
                draft_id, user_id=job["user_id"], chat_id=peer_id,
                message_id=control_message_id,
            ):
                raise RuntimeError("Could not persist Telegram management message reference")
        except Exception as exc:
            raise _DeliveryOutcomeUnknown(
                "Listing and management message were sent but control reference was not persisted"
            ) from exc
        _log_telegram_delivery_stage("control_reference_persist", control_persist_started)
        _warm_telegram_listing_ui_session(
            draft_id, user_id=job["user_id"], chat_id=peer_id,
            control_message_id=control_message_id, payload=draft_payload,
        )
        return {
            "draft_id": draft_id,
            "media_message_ids": media_ids if media_sent else [],
            "control_message_id": control_message_id,
            "local_media_registered": local_media_registered,
            "local_media_assets": local_media_assets,
        }

    if destination == "vk":
        _require_production_vk_delivery()
        attachments = upload_vk_message_photos(peer_id, photos) if photos else []
        send_vk_message(peer_id, text, attachments=attachments)
        return
    raise ValueError("Unsupported destination platform")


def media_local_upload_enabled() -> bool:
    return os.getenv("MEDIA_LOCAL_UPLOAD_API_ENABLED", "false").strip().lower() in {
        "1", "true", "yes", "on",
    }


_LOCAL_MEDIA_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}
_LOCAL_MEDIA_MAX_BYTES = 20 * 1024 * 1024
_LOCAL_MEDIA_KEY_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")


def _media_api_enabled_and_authorized():
    if not queue_enabled() or not media_local_upload_enabled():
        return False, (jsonify({"status": "error", "message": "Media upload API is disabled"}), 404)
    if not _authorized():
        return False, (jsonify({"status": "error", "message": "Unauthorized"}), 401)
    return True, None


def _media_json_payload():
    if request.content_length is not None and request.content_length > 16_384:
        return None
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else None


def _media_object_key(asset: dict) -> str | None:
    extension = _LOCAL_MEDIA_TYPES.get(asset.get("mime_type"))
    asset_id = str(asset.get("id") or "")
    version = asset.get("media_version")
    if not extension or not re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        asset_id,
    ) or type(version) is not int or version < 1:
        return None
    return f"media/{asset_id}/v{version}/original.{extension}"


def _media_storage_config():
    from media_storage import create_cloudru_s3_client, cloudru_bucket_name
    return create_cloudru_s3_client(), cloudru_bucket_name()


@team_worker_api.post("/team-worker/media/register")
def team_worker_media_register():
    enabled, error = _media_api_enabled_and_authorized()
    if not enabled:
        return error
    payload = _media_json_payload()
    if payload is None:
        return jsonify({"status": "error", "message": "Invalid JSON payload"}), 400

    source = payload.get("source_platform")
    worker_job_id = payload.get("worker_job_id")
    photo_index = payload.get("photo_index")
    media_version = payload.get("media_version", 1)
    mime_type = payload.get("mime_type")
    size_bytes = payload.get("size_bytes")
    checksum = payload.get("checksum_sha256")
    sort_order = payload.get("sort_order", photo_index)
    draft_id = payload.get("draft_id")

    if source not in {"avito", "cian"}:
        return jsonify({"status": "error", "message": "Unsupported media source"}), 400
    if not isinstance(worker_job_id, str) or not _LOCAL_MEDIA_KEY_RE.fullmatch(worker_job_id):
        return jsonify({"status": "error", "message": "Invalid worker job reference"}), 400
    if type(photo_index) is not int or not 0 <= photo_index <= 9:
        return jsonify({"status": "error", "message": "Invalid photo index"}), 400
    if type(media_version) is not int or not 1 <= media_version <= 1_000_000:
        return jsonify({"status": "error", "message": "Invalid media version"}), 400
    if mime_type not in _LOCAL_MEDIA_TYPES:
        return jsonify({"status": "error", "message": "Unsupported image type"}), 400
    if type(size_bytes) is not int or not 1 <= size_bytes <= _LOCAL_MEDIA_MAX_BYTES:
        return jsonify({"status": "error", "message": "Invalid image size"}), 400
    if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
        return jsonify({"status": "error", "message": "Invalid image checksum"}), 400
    if type(sort_order) is not int or sort_order != photo_index:
        return jsonify({"status": "error", "message": "Invalid photo order"}), 400
    if draft_id is not None and (
        not isinstance(draft_id, str) or not _LOCAL_MEDIA_KEY_RE.fullmatch(draft_id)
    ):
        return jsonify({"status": "error", "message": "Invalid draft reference"}), 400

    source_ref_key = hashlib.sha256(
        f"kira-local-media-v1\\0{source}\\0{worker_job_id}\\0{photo_index}\\0{media_version}".encode("utf-8")
    ).hexdigest()
    try:
        registered = enqueue_media_asset(
            source_platform=source,
            source_ref_key=source_ref_key,
            source_reference={
                "kind": "local_worker_upload",
                "worker_job_id": worker_job_id,
                "photo_index": photo_index,
            },
            operation="upload_object",
            draft_id=draft_id,
            media_version=media_version,
            mime_type=mime_type,
            size_bytes=size_bytes,
            checksum_sha256=checksum,
            sort_order=sort_order,
        )
    except MediaRepositoryError:
        return jsonify({"status": "error", "message": "Media intent conflicts with an existing asset"}), 409
    except (ValueError, TypeError):
        return jsonify({"status": "error", "message": "Invalid media intent"}), 400
    except Exception as exc:
        logger.warning("MEDIA_WORKER_API stage=register error_type=%s", type(exc).__name__)
        return jsonify({"status": "error", "message": "Media registry unavailable"}), 503

    return jsonify({
        "status": "ok",
        "asset_id": registered["asset_id"],
        "asset_status": registered["status"],
        "queued": registered["queued"],
    })


@team_worker_api.get("/team-worker/media/job/<worker_job_id>")
def team_worker_media_job_status(worker_job_id):
    enabled, error = _media_api_enabled_and_authorized()
    if not enabled:
        return error
    if not isinstance(worker_job_id, str) or not _LOCAL_MEDIA_KEY_RE.fullmatch(worker_job_id):
        return jsonify({"status": "error", "message": "Invalid worker job reference"}), 400
    try:
        job = get_job(worker_job_id)
        if not job:
            return jsonify({"status": "error", "message": "Worker job not found"}), 404
        # Do not let the background uploader compete with Telegram delivery.
        # Assets are recoverable only after the user-visible send has committed.
        if job.get("status") != "done":
            return jsonify({
                "status": "ok",
                "delivery_status": job.get("status"),
                "draft_id": None,
                "photos": [],
            })
        assets = get_local_media_assets_for_worker_job(worker_job_id)
    except Exception as exc:
        logger.warning("MEDIA_WORKER_API stage=job_status error_type=%s", type(exc).__name__)
        return jsonify({"status": "error", "message": "Media registry unavailable"}), 503
    drafts = {str(item["draft_id"]) for item in assets if item.get("draft_id")}
    if len(drafts) > 1:
        return jsonify({"status": "error", "message": "Worker job is linked to conflicting drafts"}), 409
    return jsonify({
        "status": "ok",
        "delivery_status": "done",
        "draft_id": next(iter(drafts), None),
        "photos": [
            {
                "asset_id": item["id"],
                "photo_index": item["photo_index"],
                "media_version": item["media_version"],
                "mime_type": item["mime_type"],
                "size_bytes": item["size_bytes"],
                "checksum_sha256": item["checksum_sha256"],
                "sort_order": item["sort_order"],
                "asset_status": item["status"],
            }
            for item in assets
        ],
    })


@team_worker_api.post("/team-worker/media/<asset_id>/presign")
def team_worker_media_presign(asset_id):
    enabled, error = _media_api_enabled_and_authorized()
    if not enabled:
        return error
    payload = _media_json_payload()
    reuse_existing = payload.get("reuse_existing", False) if payload else False
    if type(reuse_existing) is not bool:
        return jsonify({"status": "error", "message": "Invalid reuse-existing flag"}), 400
    try:
        asset = get_media_asset(asset_id)
    except ValueError:
        return jsonify({"status": "error", "message": "Invalid asset ID"}), 400
    except Exception as exc:
        logger.warning("MEDIA_WORKER_API stage=presign_lookup error_type=%s", type(exc).__name__)
        return jsonify({"status": "error", "message": "Media registry unavailable"}), 503
    if not asset:
        return jsonify({"status": "error", "message": "Media asset not found"}), 404
    if asset.get("source_platform") not in {"avito", "cian"}:
        return jsonify({"status": "error", "message": "Media asset is not eligible for local upload"}), 403
    if asset.get("status") == "ready":
        return jsonify({"status": "error", "message": "Media asset is already ready"}), 409
    key = _media_object_key(asset)
    if (
        not key or asset.get("status") not in {"upload_pending", "uploading", "retry_wait"}
        or type(asset.get("size_bytes")) is not int
        or not isinstance(asset.get("checksum_sha256"), str)
    ):
        return jsonify({"status": "error", "message": "Media asset is not ready for upload"}), 409
    try:
        from media_storage import head_object_matches_or_missing, presign_put
        client, bucket = _media_storage_config()
        if reuse_existing and head_object_matches_or_missing(
            client, bucket=bucket, key=key,
            expected_size=asset["size_bytes"],
            expected_sha256=asset["checksum_sha256"],
        ):
            completed = complete_direct_media_upload(
                asset_id,
                storage_provider="cloudru",
                storage_key=key,
                size_bytes=asset["size_bytes"],
                checksum_sha256=asset["checksum_sha256"],
                mime_type=asset["mime_type"],
            )
            if not completed:
                return jsonify({"status": "error", "message": "Existing object could not be committed"}), 409
            return jsonify({
                "status": "ok",
                "asset_id": asset_id,
                "asset_status": "ready",
                "already_uploaded": True,
            })
        url = presign_put(
            client, bucket=bucket, key=key,
            content_type=asset["mime_type"],
            sha256=asset["checksum_sha256"],
            expires_in=300,
        )
        checksum_header = base64.b64encode(
            bytes.fromhex(asset["checksum_sha256"])
        ).decode("ascii")
    except Exception as exc:
        logger.warning("MEDIA_WORKER_API stage=presign_sign error_type=%s", type(exc).__name__)
        return jsonify({"status": "error", "message": "Object storage is unavailable"}), 503
    return jsonify({
        "status": "ok",
        "put_url": url,
        "required_headers": {
            "Content-Type": asset["mime_type"],
            "x-amz-checksum-sha256": checksum_header,
            "x-amz-meta-sha256": asset["checksum_sha256"],
        },
        "expires_in": 300,
    })


@team_worker_api.post("/team-worker/media/<asset_id>/fail")
def team_worker_media_fail(asset_id):
    enabled, error = _media_api_enabled_and_authorized()
    if not enabled:
        return error
    payload = _media_json_payload()
    category = payload.get("error_category") if payload else None
    if not isinstance(category, str) or not re.fullmatch(r"[a-z0-9_.-]{1,64}", category):
        return jsonify({"status": "error", "message": "Invalid error category"}), 400
    try:
        failed = fail_direct_media_upload(asset_id, error_category=category)
    except ValueError:
        return jsonify({"status": "error", "message": "Invalid media asset"}), 400
    except Exception as exc:
        logger.warning("MEDIA_WORKER_API stage=fail error_type=%s", type(exc).__name__)
        return jsonify({"status": "error", "message": "Media registry unavailable"}), 503
    if not failed:
        try:
            asset = get_media_asset(asset_id)
        except Exception as exc:
            logger.warning("MEDIA_WORKER_API stage=fail_lookup error_type=%s", type(exc).__name__)
            return jsonify({"status": "error", "message": "Media registry unavailable"}), 503
        if not asset:
            return jsonify({"status": "error", "message": "Media asset not found"}), 404
        return jsonify({"status": "error", "message": "Media asset cannot be failed"}), 409
    return jsonify({"status": "ok", "asset_id": asset_id, "asset_status": "failed_permanent"})


@team_worker_api.post("/team-worker/media/<asset_id>/complete")
def team_worker_media_complete(asset_id):
    enabled, error = _media_api_enabled_and_authorized()
    if not enabled:
        return error
    try:
        asset = get_media_asset(asset_id)
    except ValueError:
        return jsonify({"status": "error", "message": "Invalid asset ID"}), 400
    except Exception as exc:
        logger.warning("MEDIA_WORKER_API stage=complete_lookup error_type=%s", type(exc).__name__)
        return jsonify({"status": "error", "message": "Media registry unavailable"}), 503
    if not asset:
        return jsonify({"status": "error", "message": "Media asset not found"}), 404
    if asset.get("source_platform") not in {"avito", "cian"}:
        return jsonify({"status": "error", "message": "Media asset is not eligible for local upload"}), 403
    key = _media_object_key(asset)
    if not key or not asset.get("size_bytes") or not asset.get("checksum_sha256"):
        return jsonify({"status": "error", "message": "Media asset has no valid upload intent"}), 409
    try:
        from media_storage import verify_head_object
        client, bucket = _media_storage_config()
        verified = verify_head_object(
            client, bucket=bucket, key=key,
            expected_size=asset["size_bytes"],
            expected_sha256=asset["checksum_sha256"],
        )
    except Exception as exc:
        logger.warning("MEDIA_WORKER_API stage=complete_head error_type=%s", type(exc).__name__)
        return jsonify({"status": "error", "message": "Object verification unavailable"}), 503
    if not verified:
        return jsonify({"status": "error", "message": "Uploaded object is not verified"}), 409
    try:
        completed = complete_direct_media_upload(
            asset_id, storage_provider="cloudru", storage_key=key,
            size_bytes=asset["size_bytes"],
            checksum_sha256=asset["checksum_sha256"],
            mime_type=asset["mime_type"],
        )
    except Exception as exc:
        logger.warning("MEDIA_WORKER_API stage=complete_commit error_type=%s", type(exc).__name__)
        return jsonify({"status": "error", "message": "Media completion could not be committed"}), 503
    if not completed:
        return jsonify({"status": "error", "message": "Media completion conflicts with the registered intent"}), 409
    return jsonify({"status": "ok", "asset_id": asset_id, "asset_status": "ready"})


@team_worker_api.get("/team-worker/media/<asset_id>")
def team_worker_media_status(asset_id):
    enabled, error = _media_api_enabled_and_authorized()
    if not enabled:
        return error
    try:
        asset = get_media_asset(asset_id)
    except ValueError:
        return jsonify({"status": "error", "message": "Invalid asset ID"}), 400
    except Exception as exc:
        logger.warning("MEDIA_WORKER_API stage=status error_type=%s", type(exc).__name__)
        return jsonify({"status": "error", "message": "Media registry unavailable"}), 503
    if not asset:
        return jsonify({"status": "error", "message": "Media asset not found"}), 404
    if asset.get("source_platform") not in {"avito", "cian"}:
        return jsonify({"status": "error", "message": "Media asset is not eligible for local Worker access"}), 403
    return jsonify({
        "status": "ok",
        "asset": {
            "id": asset["id"],
            "source_platform": asset["source_platform"],
            "media_version": asset["media_version"],
            "mime_type": asset["mime_type"],
            "size_bytes": asset["size_bytes"],
            "checksum_sha256": asset["checksum_sha256"],
            "sort_order": asset["sort_order"],
            "asset_status": asset["status"],
            "created_at": asset["created_at"].isoformat() if asset.get("created_at") else None,
            "updated_at": asset["updated_at"].isoformat() if asset.get("updated_at") else None,
            "ready_at": asset["ready_at"].isoformat() if asset.get("ready_at") else None,
        },
    })


@team_worker_api.post("/team-worker/media/<asset_id>/restore-url")
def team_worker_media_restore_url(asset_id):
    enabled, error = _media_api_enabled_and_authorized()
    if not enabled:
        return error
    try:
        asset = get_media_asset(asset_id)
    except ValueError:
        return jsonify({"status": "error", "message": "Invalid asset ID"}), 400
    except Exception as exc:
        logger.warning("MEDIA_WORKER_API stage=restore_lookup error_type=%s", type(exc).__name__)
        return jsonify({"status": "error", "message": "Media registry unavailable"}), 503
    if not asset:
        return jsonify({"status": "error", "message": "Media asset not found"}), 404
    if asset.get("source_platform") not in {"avito", "cian"}:
        return jsonify({"status": "error", "message": "Media asset is not eligible for local Worker access"}), 403
    key = _media_object_key(asset)
    if asset.get("status") != "ready" or asset.get("storage_provider") != "cloudru" or asset.get("storage_key") != key:
        return jsonify({"status": "error", "message": "Media asset is not ready for restore"}), 409
    try:
        from media_storage import presign_get, verify_head_object
        client, bucket = _media_storage_config()
        if not verify_head_object(
            client, bucket=bucket, key=key,
            expected_size=asset["size_bytes"],
            expected_sha256=asset["checksum_sha256"],
        ):
            return jsonify({"status": "error", "message": "Stored object verification failed"}), 409
        url = presign_get(client, bucket=bucket, key=key, expires_in=300)
    except Exception as exc:
        logger.warning("MEDIA_WORKER_API stage=restore_sign error_type=%s", type(exc).__name__)
        return jsonify({"status": "error", "message": "Object storage is unavailable"}), 503
    return jsonify({
        "status": "ok",
        "get_url": url,
        "size_bytes": asset["size_bytes"],
        "checksum_sha256": asset["checksum_sha256"],
        "expires_in": 300,
    })


@team_worker_api.post("/team-worker/claim")
def team_worker_claim():
    if not queue_enabled():
        return jsonify({"status": "error", "message": "Team queue is disabled"}), 404
    if not _authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    try:
        job = claim_next_job(worker_id=_worker_identity(), lease_seconds=900)
        if job:
            job["url"] = job["source_url"]
        return jsonify({"status": "ok", "job": job})
    except Exception:
        return jsonify({"status": "error", "message": "Queue unavailable"}), 503


@team_worker_api.post("/team-worker/renew/<job_id>")
def team_worker_renew(job_id):
    if not queue_enabled():
        return jsonify({"status": "error", "message": "Team queue is disabled"}), 404
    if not _authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    try:
        renewed = renew_job_lease(
            job_id, worker_id=_worker_identity(), lease_seconds=900
        )
    except Exception:
        return jsonify({"status": "error", "message": "Queue unavailable"}), 503
    if not renewed:
        return jsonify({"status": "error", "message": "Lease is no longer owned by this worker"}), 409
    return jsonify({"status": "ok", "renewed": True})


@team_worker_api.post("/team-worker/complete/<job_id>")
def team_worker_complete(job_id):
    if not queue_enabled():
        return jsonify({"status": "error", "message": "Team queue is disabled"}), 404
    if not _authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    worker = _worker_identity()
    job = get_job(job_id)
    if not job:
        return jsonify({"status": "error", "message": "Not found"}), 404
    payload = request.get_json(silent=True) or {}
    result = payload.get("result")
    if not isinstance(result, dict):
        return jsonify({"status": "error", "message": "Invalid result"}), 400
    if not mark_job_sending(job_id, result, worker_id=worker):
        current = get_job(job_id)
        if current and current.get("status") == "done":
            return jsonify({"status": "ok", "duplicate": True})
        return jsonify({"status": "error", "message": "Job is not owned by this worker"}), 409
    try:
        delivery_result = _deliver(job, result)
    except _DeliveryBlocked as exc:
        failed = fail_job(
            job_id, str(exc), worker_id=worker, delivery_rejected=True,
        )
        if not failed:
            return jsonify({
                "status": "error",
                "message": "Delivery was blocked but the job lease was lost",
            }), 409
        return jsonify({
            "status": "ok",
            "job_status": "error",
            "delivery_state": "blocked",
        })
    except _DeliveryRejected as exc:
        # A definitive rejection is safe to retry. Move from sending to pending
        # here; the generic worker fail endpoint only handles parser-stage jobs.
        status = retry_job(
            job_id, str(exc)[:1000], worker_id=worker,
            max_attempts=3, delivery_rejected=True,
        )
        if status is None:
            return jsonify({
                "status": "error",
                "message": "Telegram rejected delivery but job lease was lost; reconcile manually",
            }), 409
        return jsonify({
            "status": "ok",
            "job_status": status,
            "delivery_rejected": True,
        })
    except Exception as exc:
        # A timeout or lost API response may occur after the remote side accepted
        # the message. Never automatically resend an ambiguous external delivery.
        mark_job_unknown(job_id, str(exc)[:1000], worker_id=worker)
        return jsonify({
            "status": "unknown",
            "delivery_state": "unknown",
            "message": "Delivery outcome unknown; no automatic resend",
        }), 200
    if not result.get("diagnostic_only"):
        try:
            record_successful_processing(job["source_url"], job_id)
        except Exception:
            # Delivery is already confirmed; history failure must not cause a resend.
            pass
    if not complete_job(job_id, worker_id=worker):
        return jsonify({"status": "error", "message": "Delivery accepted; completion state needs reconciliation"}), 503
    response_body = {"status": "ok"}
    if isinstance(delivery_result, dict):
        if delivery_result.get("draft_id"):
            response_body["draft_id"] = delivery_result["draft_id"]
        response_body["local_media_registered"] = bool(
            delivery_result.get("local_media_registered")
        )
        if delivery_result.get("local_media_registered"):
            response_body["local_media_assets"] = delivery_result.get("local_media_assets") or []
    return jsonify(response_body)


@team_worker_api.post("/team-worker/fail/<job_id>")
def team_worker_fail(job_id):
    if not queue_enabled():
        return jsonify({"status": "error", "message": "Team queue is disabled"}), 404
    if not _authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    status = retry_job(
        job_id, str(payload.get("error") or "Worker error"),
        worker_id=_worker_identity(), max_attempts=3,
    )
    if status is None:
        return jsonify({"status": "error", "message": "Job is not owned by this worker"}), 409
    return jsonify({"status": "ok", "job_status": status})


def enqueue_for_user(
    *, user: dict, platform: str, sender_id: str | int, peer_id: str | int,
    source_url: str, event_key: str, message_id: str | int | None = None,
    return_created: bool = False,
) -> str | tuple[str, bool]:
    """Queue an authorized user's listing and route its result to that same DM."""
    from team_jobs import enqueue_job

    if not queue_enabled():
        raise RuntimeError("TEAM_BOT_QUEUE_ENABLED is not enabled")
    if not user or not user.get("id") or not user.get("is_active"):
        raise PermissionError("An active authorized user is required")
    return enqueue_job(
        user_id=int(user["id"]), source_platform=platform,
        sender_platform_user_id=sender_id, destination_platform=platform,
        destination_peer_id=peer_id, source_url=source_url,
        external_event_key=event_key, original_message_id=message_id,
        return_created=return_created,
    )



def _process_catalog_vk_notification_one_step(worker: str) -> bool:
    """Deliver one durable owner notice without ever retrying an ambiguous send."""
    token = os.getenv("TG_BOT_TOKEN", "").strip()
    if not token:
        return False
    try:
        notice = claim_next_catalog_vk_notification(worker_id=worker)
    except Exception as exc:
        logger.warning(
            "CATALOG_VK_NOTICE_CLAIM_FAILED error_type=%s", type(exc).__name__,
        )
        return False
    if notice is None:
        return False

    try:
        from vk_database import _telegram_send
        response = _telegram_send(
            token, notice["telegram_chat_id"], notice["message_text"],
            allow_redirects=False,
        )
    except requests.exceptions.ConnectTimeout as exc:
        # A connect timeout means no HTTP connection was established.
        status = "error" if int(notice.get("attempts") or 0) < 5 else "failed"
        error = "Telegram connection timed out before request delivery"
        retry_after = min(3600, 30 * (2 ** max(0, int(notice.get("attempts") or 1) - 1)))
    except Exception as exc:
        # The request may have reached Telegram; do not resend automatically.
        status = "unknown"
        error = f"Telegram request outcome unknown ({type(exc).__name__})"
        retry_after = 30
    else:
        status = None
        error = None
        retry_after = 30

    if status is not None:
        try:
            saved = finish_catalog_vk_notification(
                notice["id"], worker_id=worker, status=status,
                error=error, retry_after_seconds=retry_after,
            )
        except Exception as exc:
            logger.warning(
                "CATALOG_VK_NOTICE_FINISH_FAILED id=%s error_type=%s",
                notice["id"], type(exc).__name__,
            )
            return True
        if not saved:
            logger.warning("CATALOG_VK_NOTICE_FINISH_CONFLICT id=%s", notice["id"])
        return True

    try:
        body = response.json()
    except (ValueError, AttributeError, TypeError):
        body = None
    status_code = getattr(response, "status_code", None)
    if (
        isinstance(status_code, int) and 200 <= status_code < 300
        and isinstance(body, dict) and body.get("ok") is True
    ):
        final_status = "sent"
        error = None
    elif (
        isinstance(status_code, int) and 400 <= status_code < 500
        and isinstance(body, dict) and body.get("ok") is False
    ):
        # Telegram 4xx with its Bot API error envelope explicitly rejected this notice.
        final_status = "error" if int(notice.get("attempts") or 0) < 5 else "failed"
        error = f"Telegram Bot API rejected notice (HTTP {status_code})"
    else:
        # Redirects, malformed payloads and transport/proxy anomalies are ambiguous.
        final_status = "unknown"
        error = f"Telegram notice outcome is unconfirmed (HTTP {status_code})"

    attempts = max(1, int(notice.get("attempts") or 1))
    retry_after = min(3600, 30 * (2 ** (attempts - 1)))
    if final_status == "error" and isinstance(body, dict):
        parameters = body.get("parameters")
        server_retry_after = (
            parameters.get("retry_after") if isinstance(parameters, dict) else None
        )
        if (
            isinstance(server_retry_after, int)
            and not isinstance(server_retry_after, bool)
            and server_retry_after > 0
        ):
            # Telegram's 429 retry_after is a minimum wait, not a suggestion.
            retry_after = max(retry_after, server_retry_after)
    try:
        saved = finish_catalog_vk_notification(
            notice["id"], worker_id=worker, status=final_status,
            error=error, retry_after_seconds=retry_after,
        )
    except Exception as exc:
        logger.warning(
            "CATALOG_VK_NOTICE_FINISH_FAILED id=%s error_type=%s",
            notice["id"], type(exc).__name__,
        )
        return True
    if not saved:
        logger.warning("CATALOG_VK_NOTICE_FINISH_CONFLICT id=%s", notice["id"])
    elif final_status != "sent":
        logger.warning(
            "CATALOG_VK_NOTICE_NOT_SENT id=%s status=%s error=%s",
            notice["id"], final_status, error,
        )
    return True


def _process_catalog_vk_delivery_one_step(worker: str) -> bool:
    """Process one bounded durable outbox step outside the HTTP request thread."""

    try:
        recovered = recover_expired_catalog_vk_deliveries()
    except Exception as exc:
        logger.warning(
            "CATALOG_VK_OUTBOX_RECOVERY_FAILED error_type=%s",
            type(exc).__name__,
        )
        return False

    for expired in recovered:
        recovered_status = str(expired.get("status") or "unknown")
        try:
            update_listing_draft(
                expired["draft_id"], user_id=expired["user_id"],
                changes={"vk_status": recovered_status},
            )
        except Exception as exc:
            logger.warning(
                "CATALOG_VK_RECOVERY_DRAFT_UPDATE_FAILED id=%s error_type=%s",
                expired["id"], type(exc).__name__,
            )
    if _process_catalog_vk_notification_one_step(worker):
        return True

    try:
        delivery = claim_next_catalog_vk_delivery(
            worker_id=worker, lease_seconds=300, max_attempts=3,
        )
    except Exception as exc:
        logger.warning("CATALOG_VK_OUTBOX_CLAIM_FAILED error_type=%s", type(exc).__name__)
        return False

    if delivery is None:
        # A concurrent property-level duplicate block may have created a
        # durable owner notice inside claim_next_catalog_vk_delivery().
        return _process_catalog_vk_notification_one_step(worker)

    delivery_id = delivery["id"]
    source_listing_id = delivery["source_listing_id"]
    payload = delivery.get("payload") or {}
    listing = payload.get("listing") if isinstance(payload, dict) else None
    photo_file_ids = payload.get("telegram_photo_file_ids") if isinstance(payload, dict) else None
    photo_file_ids = photo_file_ids if isinstance(photo_file_ids, list) else []
    progress = delivery.get("result") or {}
    photo_count = int(progress.get("photo_count", len(photo_file_ids)))
    next_photo_index = int(progress.get("next_photo_index") or 0)
    attachments = list(progress.get("vk_attachments") or [])
    photo_stats = dict(progress.get("photo_stats") or {
        "expected": photo_count, "uploaded": 0, "failed": 0,
    })
    token = os.getenv("TG_BOT_TOKEN", "").strip()

    def finish(status, *, error=None, result=None):
        saved = finish_catalog_vk_delivery(
            delivery_id, worker_id=worker, status=status,
            error=error, result=result or {},
        )
        if not saved:
            logger.warning(
                "CATALOG_VK_OUTBOX_FINISH_CONFLICT id=%s status=%s",
                delivery_id, status,
            )
        if saved:
            try:
                update_listing_draft(
                    delivery["draft_id"], user_id=delivery["user_id"],
                    changes={"vk_status": status},
                )
            except Exception as exc:
                logger.warning(
                    "CATALOG_VK_DRAFT_STATUS_UPDATE_FAILED id=%s error_type=%s",
                    delivery_id, type(exc).__name__,
                )
        if saved:
            _process_catalog_vk_notification_one_step(worker)
        return saved

    if not isinstance(listing, dict):
        finish("error", error="Outbox payload does not contain a listing object")
        return True

    if photo_count != len(photo_file_ids) or next_photo_index > photo_count:
        set_catalog_vk_delivery_source_status(
            delivery_id, worker, source_listing_id, status="error",
            error="Catalog VK outbox photo progress does not match the stored Telegram file references",
            expected_outbox_statuses=["processing"],
        )
        finish("error", error="Invalid persisted photo progress", result=progress)
        return True

    if not token:
        set_catalog_vk_delivery_source_status(
            delivery_id, worker, source_listing_id, status="error",
            error="Telegram bot token is not configured for photo restore",
            expected_outbox_statuses=["processing"],
        )
        finish("error", error="Telegram bot token is not configured", result=progress)
        return True

    if not vk_actions_enabled():
        set_catalog_vk_delivery_source_status(
            delivery_id, worker, source_listing_id, status="blocked",
            error="VK writes are disabled by runtime policy",
            expected_outbox_statuses=["processing"],
        )
        finish("blocked", error="VK writes are disabled by runtime policy")
        return True

    try:
        _require_production_vk_delivery()
    except _DeliveryBlocked as exc:
        set_catalog_vk_delivery_source_status(
            delivery_id, worker, source_listing_id, status="blocked", error=str(exc),
            expected_outbox_statuses=["processing"],
        )
        finish("blocked", error=str(exc))
        return True

    from vk_database import _token as get_vk_token
    vk_token = get_vk_token()
    if not vk_token:
        set_catalog_vk_delivery_source_status(
            delivery_id, worker, source_listing_id, status="error", error="VK token is not configured",
            expected_outbox_statuses=["processing"],
        )
        finish("error", error="VK token is not configured", result=progress)
        return True

    if next_photo_index < photo_count:
        heartbeat = _CatalogVKLeaseHeartbeat(delivery_id, worker)
        heartbeat.start()
        try:
            try:
                from telegram_listing_callbacks import _load_draft_photos
                photos, photo_error = _load_draft_photos(
                    {
                        "telegram_photo_file_ids": [photo_file_ids[next_photo_index]],
                        "photos_count": 1,
                    },
                    token,
                )
            except Exception as exc:
                photos, photo_error = None, f"Photo restore failed: {type(exc).__name__}"

            photo_number = next_photo_index + 1
            if photo_error or not photos:
                photo_stats["failed"] = int(photo_stats.get("failed") or 0) + 1
                logger.warning(
                    "CATALOG_VK_PHOTO_RESTORE_FAILED id=%s photo=%s",
                    delivery_id, photo_number,
                )
            else:
                try:
                    from vk_database import _upload_message_photo
                    attachment = _upload_message_photo(vk_token, photos[0], photo_number)
                    attachments.append(attachment)
                    photo_stats["uploaded"] = int(photo_stats.get("uploaded") or 0) + 1
                except Exception as exc:
                    # A failed photo upload cannot publish a duplicate listing.
                    # Continue with remaining photos and report a partial result.
                    photo_stats["failed"] = int(photo_stats.get("failed") or 0) + 1
                    logger.warning(
                        "CATALOG_VK_PHOTO_UPLOAD_FAILED id=%s photo=%s error_type=%s",
                        delivery_id, photo_number, type(exc).__name__,
                    )
        finally:
            # Progress persistence releases the processing lease; stop first.
            heartbeat.stop()

        progress.update({
            "photo_count": photo_count,
            "next_photo_index": photo_number,
            "vk_attachments": attachments,
            "photo_stats": photo_stats,
        })
        if not update_catalog_vk_delivery_progress(
            delivery_id, worker_id=worker, result=progress,
        ):
            return False
        return True

    if not mark_catalog_vk_delivery_sending(
        delivery_id, worker_id=worker, lease_seconds=300,
    ):
        # No VK request has started. If the source state or lease fence rejects
        # the transition, terminalize this attempt as unknown rather than leave
        # a processing row to be reclaimed repeatedly against an incompatible
        # source-listing state.
        finish(
            "unknown",
            error="Could not enter sending under the current outbox lease and source-listing state",
            result={
                "vk_status": "unknown",
                "vk_message_ids": [],
                "photo_count": photo_count,
                "next_photo_index": photo_count,
                "vk_attachments": attachments,
                "photo_stats": photo_stats,
                "publication_mode": "send",
            },
        )
        return True

    listing.update({
        "property_id": delivery["property_id"],
        "property_source_listing_id": source_listing_id,
        "catalog_user_id": delivery["user_id"],
        "url": listing.get("url") or listing.get("source_url"),
        "photos": [],
        "photos_count": photo_count,
        "_vk_preuploaded_attachments": attachments,
        "_vk_photo_stats": photo_stats,
        "status": "editing",
        "_catalog_vk_delivery_id": delivery_id,
        "_catalog_vk_worker_id": worker,
        "_catalog_vk_outbox_managed": True,
    })
    heartbeat = _CatalogVKLeaseHeartbeat(delivery_id, worker)
    heartbeat.start()
    try:
        from vk_database import send_catalog_listing_to_vk
        try:
            outcome = send_catalog_listing_to_vk(listing)
        finally:
            # Stop renewal before terminal finalization changes the outbox state.
            heartbeat.stop()
        source_status = str(outcome.get("status") or "unknown").lower()
        if source_status not in {"sent", "error", "unknown", "blocked"}:
            source_status = "unknown"
        final_photo_stats = outcome.get("photo_stats") or photo_stats
        failed_photos = int(final_photo_stats.get("failed") or 0)
        final_status = "partial" if source_status == "sent" and failed_photos else source_status
        finish(
            final_status,
            error=outcome.get("vk_error"),
            result={
                "vk_status": source_status,
                "vk_message_ids": outcome.get("vk_message_ids") or [],
                "publication_mode": outcome.get("publication_mode") or "send",
                "photo_count": photo_count,
                "next_photo_index": photo_count,
                "vk_attachments": attachments,
                "photo_stats": final_photo_stats,
            },
        )
        return True
    except Exception as exc:
        # Once the sender is entered, an unexpected failure may follow a remote
        # acceptance. Persist unknown and never automatically repeat it.
        safe_error = type(exc).__name__
        try:
            set_catalog_vk_delivery_source_status(
                delivery_id, worker, source_listing_id, status="unknown",
                error=f"Unexpected sender failure: {safe_error}",
                expected_outbox_statuses=["sending"],
            )
        except Exception:
            pass
        finish(
            "unknown", error=f"Unexpected sender failure: {safe_error}",
            result={
                "photo_count": photo_count,
                "next_photo_index": photo_count,
                "vk_attachments": attachments,
                "photo_stats": photo_stats,
            },
        )
        logger.warning(
            "CATALOG_VK_OUTBOX_SEND_UNKNOWN id=%s error_type=%s",
            delivery_id, safe_error,
        )
        return True
    finally:
        heartbeat.stop()


def _run_catalog_vk_delivery_worker(worker: str) -> None:
    global _catalog_vk_pending
    try:
        # Drain the currently visible queue, including multi-photo deliveries.
        # A concurrent schedule request sets _catalog_vk_pending so work added
        # during the final idle check cannot be stranded behind the single-flight
        # process-local lock.
        while True:
            did_work = False
            try:
                for _step in range(12):
                    if not _process_catalog_vk_delivery_one_step(worker):
                        break
                    did_work = True
            except Exception as exc:
                logger.warning(
                    "CATALOG_VK_BACKGROUND_STEP_FAILED error_type=%s",
                    type(exc).__name__,
                )
                break

            if did_work:
                continue

            with _catalog_vk_pending_lock:
                if _catalog_vk_pending:
                    _catalog_vk_pending = False
                    continue
            break
    finally:
        # Release and inspect the pending flag under the same lock used by
        # schedule_catalog_vk_delivery(), closing the idle-check/release race.
        with _catalog_vk_pending_lock:
            _catalog_vk_executor_lock.release()
            restart = _catalog_vk_pending
            _catalog_vk_pending = False
        if restart:
            schedule_catalog_vk_delivery(worker)


def schedule_catalog_vk_delivery(worker: str) -> bool:
    """Start or signal the single-flight durable outbox drainer."""
    global _catalog_vk_pending
    with _catalog_vk_pending_lock:
        if not _catalog_vk_executor_lock.acquire(blocking=False):
            _catalog_vk_pending = True
            return False
    try:
        thread = threading.Thread(
            target=_run_catalog_vk_delivery_worker,
            args=(worker,),
            name="catalog-vk-outbox",
            daemon=True,
        )
        thread.start()
        return True
    except Exception as exc:
        with _catalog_vk_pending_lock:
            _catalog_vk_executor_lock.release()
            _catalog_vk_pending = False
        logger.warning(
            "CATALOG_VK_BACKGROUND_START_FAILED error_type=%s",
            type(exc).__name__,
        )
        return False


@team_worker_api.post("/catalog-vk/process-next")
def catalog_vk_process_next():
    """Schedule one durable outbox step without blocking Telegram webhook requests."""
    if not queue_enabled():
        return jsonify({"status": "error", "message": "Team queue is disabled"}), 404
    if not _authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    scheduled = schedule_catalog_vk_delivery(_worker_identity())
    return jsonify({
        "status": "ok",
        "scheduled": scheduled,
        "busy": not scheduled,
    })
