import pytest

from media_contracts import (
    expired_lease_action,
    media_job_idempotency_key,
    retry_delay_seconds,
    retryable_http_status,
    validate_transition,
)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        ("source_pending", "upload_pending"),
        ("source_pending", "uploading"),
        ("source_pending", "retry_wait"),
        ("upload_pending", "uploading"),
        ("uploading", "verify_pending"),
        ("uploading", "ready"),
        ("verify_pending", "ready"),
        ("retry_wait", "upload_pending"),
    ],
)
def test_media_asset_happy_path_transitions(current, target):
    validate_transition(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        ("ready", "uploading"),
        ("failed_permanent", "retry_wait"),
        ("source_unavailable", "upload_pending"),
        ("uploading", "ready"),
    ],
)
def test_media_asset_rejects_unsafe_transition(current, target):
    with pytest.raises(ValueError, match="transition"):
        validate_transition(current, target)


def test_job_transition_supports_explicit_dead_letter_requeue_only():
    validate_transition("pending", "leased", job=True)
    validate_transition("dead_letter", "pending", job=True)
    with pytest.raises(ValueError):
        validate_transition("succeeded", "pending", job=True)


def test_idempotency_key_is_stable_opaque_and_version_scoped():
    first = media_job_idempotency_key("asset-123", "cloud-upload", 1)
    assert first == media_job_idempotency_key("asset-123", "cloud-upload", 1)
    assert first != media_job_idempotency_key("asset-123", "cloud-upload", 2)
    assert len(first) == 64
    assert "asset-123" not in first


@pytest.mark.parametrize("status", [408, 425, 429, 500, 502, 503, 599])
def test_transient_http_statuses_are_retryable(status):
    assert retryable_http_status(status)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 413, 422])
def test_client_errors_are_not_retryable(status):
    assert not retryable_http_status(status)


def test_retry_delay_is_exponential_and_bounded():
    assert [retry_delay_seconds(i) for i in range(1, 5)] == [2, 4, 8, 16]
    assert retry_delay_seconds(99) == 900
    with pytest.raises(ValueError):
        retry_delay_seconds(0)


def test_expired_put_lease_verifies_deterministic_object_before_retry():
    assert expired_lease_action("put_in_progress") == "verify_object_then_retry_if_missing"


def test_expired_external_send_lease_requires_reconciliation_not_replay():
    assert expired_lease_action("telegram_send_in_progress") == "reconcile_ambiguous_external_result"
    assert expired_lease_action("vk_send_in_progress") == "reconcile_ambiguous_external_result"


def test_local_spool_is_resumable_after_worker_restart():
    assert expired_lease_action("local_spool_upload_pending") == "resume_from_local_spool"
