"""Pure contracts for durable media ingestion.

This module deliberately has no database, filesystem, network, or cloud side effects.
It is the shared policy layer for the later PostgreSQL queue and local spool work.
"""
from __future__ import annotations

import hashlib
from typing import Optional


ASSET_STATES = frozenset({
    "source_pending",
    "upload_pending",
    "uploading",
    "verify_pending",
    "ready",
    "retry_wait",
    "failed_permanent",
    "source_unavailable",
})

ASSET_TRANSITIONS = {
    "source_pending": frozenset({"upload_pending", "uploading", "retry_wait", "source_unavailable", "failed_permanent"}),
    "upload_pending": frozenset({"uploading", "retry_wait", "failed_permanent", "source_unavailable"}),
    "uploading": frozenset({"verify_pending", "ready", "retry_wait", "failed_permanent"}),
    "verify_pending": frozenset({"ready", "retry_wait", "failed_permanent"}),
    "retry_wait": frozenset({"upload_pending", "uploading", "verify_pending", "failed_permanent", "source_unavailable"}),
    "ready": frozenset(),
    "failed_permanent": frozenset(),
    "source_unavailable": frozenset(),
}

JOB_STATES = frozenset({"pending", "leased", "retry_wait", "succeeded", "dead_letter"})
JOB_TRANSITIONS = {
    "pending": frozenset({"leased", "dead_letter"}),
    "leased": frozenset({"succeeded", "retry_wait", "dead_letter"}),
    "retry_wait": frozenset({"leased", "dead_letter"}),
    "succeeded": frozenset(),
    "dead_letter": frozenset({"pending"}),
}


def validate_transition(current: str, target: str, *, job: bool = False) -> None:
    """Raise ValueError for unknown states or an illegal lifecycle transition."""
    states = JOB_STATES if job else ASSET_STATES
    transitions = JOB_TRANSITIONS if job else ASSET_TRANSITIONS
    if current not in states:
        raise ValueError(f"unknown current state: {current}")
    if target not in states:
        raise ValueError(f"unknown target state: {target}")
    if target not in transitions[current]:
        raise ValueError(f"illegal transition: {current} -> {target}")


def media_job_idempotency_key(asset_id: str, operation: str, version: int) -> str:
    """Return a stable opaque key; never include source URLs or personal data."""
    if not asset_id or not operation or version < 1:
        raise ValueError("asset_id, operation and positive version are required")
    raw = f"{asset_id.strip()}\0{operation.strip()}\0{version}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def retryable_http_status(status_code: int) -> bool:
    """Classify transient HTTP responses; callers separately classify network errors."""
    return status_code in {408, 425, 429} or 500 <= status_code <= 599


def retry_delay_seconds(attempt: int, *, base: float = 2.0, cap: float = 900.0) -> float:
    """Deterministic exponential ceiling; production adds bounded random jitter."""
    if attempt < 1 or base <= 0 or cap <= 0:
        raise ValueError("attempt, base and cap must be positive")
    return min(cap, base * (2 ** min(attempt - 1, 30)))


def expired_lease_action(operation_state: str) -> str:
    """Never replay an ambiguous external send; safe object PUTs can be verified."""
    if operation_state in {"put_in_progress", "verify_pending"}:
        return "verify_object_then_retry_if_missing"
    if operation_state in {"telegram_send_in_progress", "vk_send_in_progress"}:
        return "reconcile_ambiguous_external_result"
    if operation_state == "local_spool_upload_pending":
        return "resume_from_local_spool"
    raise ValueError(f"unknown operation state: {operation_state}")
