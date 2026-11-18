"""Optional PostgreSQL-backed worker API for the internal team queue.

Enabled only with TEAM_BOT_QUEUE_ENABLED=true. Legacy Avito queue endpoints remain
untouched and active until an operator explicitly enables the new queue.
"""
from __future__ import annotations

import html
import os
import re
from urllib.parse import urlparse

import requests
from flask import Blueprint, jsonify, request

from team_jobs import (
    claim_next_job,
    complete_job,
    enqueue_job,
    fail_job,
    get_job,
    mark_job_sending,
    mark_job_unknown,
    retry_job,
)
from team_vk_adapter import send_message as send_vk_message


team_worker_api = Blueprint("team_worker_api", __name__)


def queue_enabled() -> bool:
    return os.getenv("TEAM_BOT_QUEUE_ENABLED", "false").strip().lower() in {
        "1", "true", "yes", "on",
    }


def _worker_identity() -> str:
    return os.getenv("TEAM_BOT_WORKER_ID", "local-listing-worker").strip()


def _authorized() -> bool:
    expected = os.getenv("LOCAL_SERVER_SECRET", "").strip()
    supplied = request.headers.get("X-Local-Secret", "")
    return bool(expected and supplied and supplied == expected)


def _format_listing(result: dict) -> str:
    parts = []
    title = str(result.get("title") or "").strip()
    if title:
        parts.append(title)
    price = str(result.get("price") or "").strip()
    if price:
        parts.append(f"💰 Цена: {price} ₽")
    rooms = str(result.get("rooms") or "").strip()
    if rooms:
        parts.append(f"🏠 {rooms}")
    for key, label, icon in (
        ("address", "Адрес", "📍"),
        ("district", "Район", "🏘"),
        ("area", "Площадь", "📐"),
        ("floor", "Этаж", "🏢"),
        ("total_floors", "Этажность", "🏬"),
        ("deposit", "Залог", "💳"),
        ("prepayment", "Предоплата", "💵"),
        ("utilities", "Коммунальные услуги", "🧾"),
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


def _deliver(job: dict, result: dict):
    text = _format_listing(result)
    destination = job["destination_platform"]
    peer_id = job["destination_peer_id"]
    if destination == "telegram":
        token = os.getenv("TG_BOT_TOKEN", "").strip()
        if not token:
            raise RuntimeError("TG_BOT_TOKEN is not configured")
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": peer_id, "text": text, "disable_web_page_preview": False},
            timeout=45,
        )
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not response.ok or not body.get("ok"):
            raise RuntimeError(f"Telegram rejected delivery: HTTP {response.status_code}")
        return
    if destination == "vk":
        send_vk_message(peer_id, text)
        return
    raise ValueError("Unsupported destination platform")


@team_worker_api.post("/team-worker/claim")
def team_worker_claim():
    if not queue_enabled():
        return jsonify({"status": "error", "message": "Team queue is disabled"}), 404
    if not _authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    try:
        job = claim_next_job(worker_id=_worker_identity())
        if job:
            job["url"] = job["source_url"]
        return jsonify({"status": "ok", "job": job})
    except Exception:
        return jsonify({"status": "error", "message": "Queue unavailable"}), 503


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
        # A repeated completion request after a confirmed delivery is idempotent.
        if current and current.get("status") == "done":
            return jsonify({"status": "ok", "duplicate": True})
        return jsonify({"status": "error", "message": "Job is not owned by this worker"}), 409

    try:
        _deliver(job, result)
    except requests.RequestException:
        mark_job_unknown(job_id, "Delivery outcome is ambiguous after network failure", worker_id=worker)
        return jsonify({"status": "error", "message": "Delivery outcome unknown; will not auto-resend"}), 502
    except Exception as exc:
        # API-level rejections are definitive only when the adapter returned an
        # explicit error; generic failures may have happened after acceptance.
        mark_job_unknown(job_id, str(exc)[:1000], worker_id=worker)
        return jsonify({"status": "error", "message": "Delivery outcome unknown; will not auto-resend"}), 502

    if not complete_job(job_id, worker_id=worker):
        return jsonify({"status": "error", "message": "Delivery accepted but completion state could not be saved"}), 503
    return jsonify({"status": "ok"})


@team_worker_api.post("/team-worker/fail/<job_id>")
def team_worker_fail(job_id):
    if not queue_enabled():
        return jsonify({"status": "error", "message": "Team queue is disabled"}), 404
    if not _authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    status = retry_job(
        job_id,
        str(payload.get("error") or "Worker error"),
        worker_id=_worker_identity(),
        max_attempts=3,
    )
    if status is None:
        return jsonify({"status": "error", "message": "Job is not owned by this worker"}), 409
    return jsonify({"status": "ok", "job_status": status})


def enqueue_for_user(
    *,
    user: dict,
    platform: str,
    sender_id: str | int,
    peer_id: str | int,
    source_url: str,
    event_key: str,
    message_id: str | int | None = None,
) -> str:
    """Queue an authorized user's listing and route its result to the same DM."""
    if not queue_enabled():
        raise RuntimeError("TEAM_BOT_QUEUE_ENABLED is not enabled")
    if not user or not user.get("id") or not user.get("is_active"):
        raise PermissionError("An active authorized user is required")
    return enqueue_job(
        user_id=int(user["id"]),
        source_platform=platform,
        sender_platform_user_id=sender_id,
        destination_platform=platform,
        destination_peer_id=peer_id,
        source_url=source_url,
        external_event_key=event_key,
        original_message_id=message_id,
    )
