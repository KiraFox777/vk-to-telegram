from contextlib import nullcontext
from uuid import UUID

import pytest

import team_jobs


class FakeCursor:
    def __init__(self, row=None, rowcount=0, fetch_rows=None):
        self.row = row
        self.fetch_rows = list(fetch_rows) if fetch_rows is not None else None
        self.rowcount = rowcount
        self.query = ""
        self.params = None
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params=()):
        self.query = " ".join(query.split())
        self.params = params
        self.statements.append((self.query, params))

    def fetchone(self):
        if self.fetch_rows is not None:
            return self.fetch_rows.pop(0) if self.fetch_rows else None
        return self.row

    def fetchall(self):
        return getattr(self, "rows", [])


class FakeDatabase:
    def __init__(self, cursor):
        self._cursor = cursor
        self.transaction = nullcontext
        self.closed = False

    def cursor(self):
        return self._cursor

    def close(self):
        self.closed = True


def test_enqueue_validates_all_inputs_before_connecting():
    with pytest.raises(ValueError, match="positive numeric"):
        team_jobs.enqueue_job(
            user_id=1,
            source_platform="telegram",
            sender_platform_user_id=0,
            destination_platform="telegram",
            destination_peer_id=123,
            source_url="https://www.avito.ru/item/1",
        )

    with pytest.raises(ValueError, match="HTTP"):
        team_jobs.enqueue_job(
            user_id=1,
            source_platform="telegram",
            sender_platform_user_id=123,
            destination_platform="telegram",
            destination_peer_id=123,
            source_url="javascript:alert(1)",
        )


def test_enqueue_returns_new_job_id():
    expected = UUID("12345678-1234-5678-1234-567812345678")
    cursor = FakeCursor(row=(expected,))
    db = FakeDatabase(cursor)

    job_id = team_jobs.enqueue_job(
        user_id=5,
        source_platform="telegram",
        sender_platform_user_id=123456,
        destination_platform="telegram",
        destination_peer_id=123456,
        original_message_id=77,
        external_event_key="tg-update-77",
        source_url="https://www.avito.ru/item/1",
        source="avito",
        connection=db,
    )

    assert job_id == str(expected)
    assert cursor.query.startswith("INSERT INTO jobs")
    assert "ON CONFLICT (source_platform, external_event_key)" in cursor.query
    assert cursor.params[2:6] == ("telegram", "123456", "telegram", "123456")
    assert db.closed is False


def test_enqueue_duplicate_event_returns_existing_job_id():
    expected = UUID("12345678-1234-5678-1234-567812345678")

    class DuplicateCursor(FakeCursor):
        def __init__(self):
            super().__init__(row=None)
            self.calls = 0

        def execute(self, query, params=()):
            super().execute(query, params)
            self.calls += 1
            if self.calls == 2:
                self.row = (expected,)

    cursor = DuplicateCursor()
    job_id = team_jobs.enqueue_job(
        user_id=5,
        source_platform="vk",
        sender_platform_user_id=7654321,
        destination_platform="vk",
        destination_peer_id=7654321,
        external_event_key="vk-event-abc",
        source_url="https://www.cian.ru/rent/flat/1/",
        source="cian",
        connection=FakeDatabase(cursor),
    )

    assert job_id == str(expected)
    assert cursor.calls == 2
    assert cursor.query.startswith("SELECT id FROM jobs")


def test_claim_uses_atomic_skip_locked_and_assigns_worker_lease():
    expected = UUID("12345678-1234-5678-1234-567812345678")
    row = (
        expected, 5, "vk", "7654321", "vk", "7654321", "55",
        "vk-event-55", "https://www.cian.ru/rent/flat/1/", "cian",
        "processing", 1, None, "worker-a",
    )
    cursor = FakeCursor(fetch_rows=[None, row])
    job = team_jobs.claim_next_job(
        worker_id="worker-a",
        lease_seconds=240,
        connection=FakeDatabase(cursor),
    )

    assert "FOR UPDATE SKIP LOCKED" in cursor.query
    assert "lease_owner = %s" in cursor.query
    assert "attempts < %s" in cursor.query
    assert "attempts = job.attempts + 1" in cursor.query
    assert cursor.params == (3, 240, "worker-a")
    assert job["id"] == str(expected)
    assert job["destination_platform"] == "vk"
    assert job["lease_owner"] == "worker-a"


def test_claim_returns_existing_active_job_after_lost_claim_response():
    expected = UUID("12345678-1234-5678-1234-567812345678")
    row = (
        expected, 5, "telegram", "123456", "telegram", "123456", "77",
        "tg-event-77", "https://www.avito.ru/item/1", "avito",
        "processing", 2, None, "worker-retry",
    )
    cursor = FakeCursor(row=row)

    job = team_jobs.claim_next_job(
        worker_id="worker-retry",
        lease_seconds=900,
        connection=FakeDatabase(cursor),
    )

    assert cursor.statements[0][0].startswith("SELECT pg_advisory_xact_lock")
    assert "status = 'processing'" in cursor.statements[1][0]
    assert "lease_until > clock_timestamp()" in cursor.statements[1][0]
    assert cursor.statements[1][1] == ("worker-retry",)
    assert len(cursor.statements) == 2
    assert job["id"] == str(expected)
    assert job["attempts"] == 2
    assert job["lease_owner"] == "worker-retry"


def test_claim_retries_an_expired_processing_lease_below_attempt_limit():
    expected = UUID("12345678-1234-5678-1234-567812345678")
    row = (
        expected, 5, "vk", "7654321", "vk", "7654321", "55",
        "vk-event-55", "https://www.cian.ru/rent/flat/1/", "cian",
        "processing", 2, None, "worker-b",
    )
    cursor = FakeCursor(fetch_rows=[None, row])
    team_jobs.claim_next_job(
        worker_id="worker-b",
        max_attempts=3,
        connection=FakeDatabase(cursor),
    )

    claim_query, params = cursor.statements[4]
    assert "status = 'processing' AND (lease_until IS NULL OR lease_until <= clock_timestamp())" in claim_query
    assert "attempts < %s" in claim_query
    assert "attempts = job.attempts + 1" in claim_query
    assert "FOR UPDATE SKIP LOCKED" in claim_query
    assert params == (3, 180, "worker-b")


def test_claim_treats_null_processing_lease_as_recoverable():
    cursor = FakeCursor(fetch_rows=[None, None])
    team_jobs.claim_next_job(
        worker_id="worker-null-lease",
        connection=FakeDatabase(cursor),
    )

    terminal_query = cursor.statements[3][0]
    claim_query = cursor.statements[4][0]
    assert "status = 'processing' AND (lease_until IS NULL OR lease_until <= clock_timestamp())" in terminal_query
    assert "status = 'processing' AND (lease_until IS NULL OR lease_until <= clock_timestamp())" in claim_query


def test_claim_quarantines_sending_rows_with_null_lease_as_unknown():
    cursor = FakeCursor(fetch_rows=[None, None])
    team_jobs.claim_next_job(
        worker_id="worker-null-send-lease",
        connection=FakeDatabase(cursor),
    )
    recovery_query = cursor.statements[2][0]
    assert "status = 'sending' AND (lease_until IS NULL OR lease_until <= clock_timestamp())" in recovery_query


def test_claim_moves_exhausted_jobs_to_terminal_error_before_selection():
    cursor = FakeCursor(fetch_rows=[None, None])
    team_jobs.claim_next_job(
        worker_id="worker-c",
        max_attempts=2,
        connection=FakeDatabase(cursor),
    )

    terminal_query, terminal_params = cursor.statements[3]
    claim_query, claim_params = cursor.statements[4]
    assert "SET status = 'error'" in terminal_query
    assert "attempts >= %s" in terminal_query
    assert "completed_at = NOW()" in terminal_query
    assert "lease_owner = NULL" in terminal_query
    assert terminal_params == (2, 2)
    assert "attempts < %s" in claim_query
    assert "status = 'processing' AND (lease_until IS NULL OR lease_until <= clock_timestamp())" in claim_query
    assert "FOR UPDATE SKIP LOCKED" in claim_query
    assert claim_params == (2, 180, "worker-c")


def test_claim_requires_worker_identity():
    with pytest.raises(ValueError, match="worker_id"):
        team_jobs.claim_next_job(worker_id="")


def test_sending_transition_requires_current_unexpired_lease():
    cursor = FakeCursor(row=(1,))
    assert team_jobs.mark_job_sending(
        "job-1", {"title": "Квартира"}, worker_id="worker-a",
        connection=FakeDatabase(cursor),
    )
    assert "lease_owner = %s AND lease_until > clock_timestamp()" in cursor.query
    assert cursor.params[0] == '{"title": "Квартира"}'
    assert cursor.params[-1] == "worker-a"


def test_completion_is_owned_by_the_worker_and_clears_lease():
    cursor = FakeCursor(row=(1,))
    assert team_jobs.complete_job(
        "job-1", worker_id="worker-a", connection=FakeDatabase(cursor)
    )
    assert "status = 'sending' AND lease_owner = %s" in cursor.query
    assert "lease_until > clock_timestamp()" in cursor.query
    assert "lease_owner = NULL" in cursor.query


def test_unknown_delivery_is_terminal_and_never_retried_automatically():
    cursor = FakeCursor(row=(1,))
    assert team_jobs.mark_job_unknown(
        "job-1", "timeout", worker_id="worker-a",
        connection=FakeDatabase(cursor),
    )
    assert "status = 'sending' AND lease_owner = %s" in cursor.query
    assert "status = 'unknown'" in cursor.statements[0][0]


def test_retry_is_limited_to_processing_jobs_owned_by_worker():
    cursor = FakeCursor(row=("pending",))
    status = team_jobs.retry_job(
        "job-1", "browser crashed", worker_id="worker-a",
        max_attempts=3, connection=FakeDatabase(cursor),
    )
    assert status == "pending"
    assert "status = %s AND lease_owner = %s" in cursor.query
    assert cursor.params[-2:] == ("processing", "worker-a")
    assert "status = CASE WHEN attempts >= %s" in cursor.query


def test_fail_sending_requires_confirmed_delivery_rejection():
    cursor = FakeCursor(row=None)
    team_jobs.fail_job(
        "job-1", "VK explicitly rejected", worker_id="worker-a",
        delivery_rejected=True, connection=FakeDatabase(cursor),
    )
    assert "status IN ('processing', 'sending')" in cursor.query
    assert "lease_until > clock_timestamp()" in cursor.query

    team_jobs.fail_job(
        "job-2", "parser failed", worker_id="worker-a",
        connection=FakeDatabase(cursor),
    )
    assert "status IN ('processing')" in cursor.query



def test_claim_marks_expired_sending_jobs_unknown_before_claiming():
    expected = UUID("12345678-1234-5678-1234-567812345678")
    row = (
        expected, 5, "telegram", "123456", "telegram", "123456", "77",
        "tg-event-77", "https://www.avito.ru/item/1", "avito",
        "processing", 2, None, "worker-b",
    )
    cursor = FakeCursor(fetch_rows=[None, row])
    team_jobs.claim_next_job(
        worker_id="worker-b",
        connection=FakeDatabase(cursor),
    )
    assert "status = 'unknown'" in cursor.statements[2][0]
    assert "status = 'sending' AND (lease_until IS NULL OR lease_until <= clock_timestamp())" in cursor.statements[2][0]
    assert "FOR UPDATE SKIP LOCKED" in cursor.statements[4][0]


def test_get_job_returns_normalized_job_snapshot():
    expected = UUID("12345678-1234-5678-1234-567812345678")
    row = (
        expected, 5, "vk", "7654321", "vk", "7654321", "55", "event-55",
        "https://www.cian.ru/rent/flat/1/", "cian", "pending", 0,
        None, None, None, None, None, None, None,
    )
    cursor = FakeCursor(row=row)
    result = team_jobs.get_job("job-id", connection=FakeDatabase(cursor))
    assert result["id"] == str(expected)
    assert result["source_platform"] == "vk"
    assert result["destination_peer_id"] == "7654321"



def test_enqueue_rejects_untrusted_url_hosts():
    with pytest.raises(ValueError):
        team_jobs.enqueue_job(
            user_id=1,
            source_platform="telegram",
            sender_platform_user_id=123,
            destination_platform="telegram",
            destination_peer_id=123,
            source_url="http://127.0.0.1:5000/admin",
        )



def test_expired_sending_cleanup_marks_unknown_without_retry():
    cursor = FakeCursor(rowcount=2)
    changed = team_jobs.mark_expired_sending_unknown(
        connection=FakeDatabase(cursor)
    )
    assert changed == 2
    assert "status = 'unknown'" in cursor.statements[0][0]
    assert "status = 'sending' AND (lease_until IS NULL OR lease_until <= clock_timestamp())" in cursor.query
    assert "completed_at = NOW()" in cursor.query


def test_lease_renewal_is_restricted_to_owning_worker():
    cursor = FakeCursor(row=(1,))
    assert team_jobs.renew_job_lease(
        "job-1", worker_id="worker-a", connection=FakeDatabase(cursor)
    )
    assert "status IN ('processing', 'sending') AND lease_owner = %s" in cursor.query
    assert "lease_until > clock_timestamp()" in cursor.query
    assert cursor.params[-1] == "worker-a"



@pytest.mark.parametrize(
    "url",
    [
        "http://www.avito.ru/item/1",
        "https://www.avito.ru:8443/item/1",
        "https://www.avito.ru:notaport/item/1",
    ],
)
def test_enqueue_requires_https_and_standard_port(url):
    with pytest.raises(ValueError):
        team_jobs.enqueue_job(
            user_id=1,
            source_platform="telegram",
            sender_platform_user_id=123,
            destination_platform="telegram",
            destination_peer_id=123,
            source_url=url,
        )



def test_sending_transition_does_not_persist_photo_bytes():
    cursor = FakeCursor(row=(1,))
    team_jobs.mark_job_sending(
        "job-1",
        {"title": "Квартира", "photos": ["c2VjcmV0LWJ5dGVz", "bW9yZS1ieXRlcw=="]},
        worker_id="worker-a",
        connection=FakeDatabase(cursor),
    )
    persisted = cursor.params[0]
    assert "c2VjcmV0LWJ5dGVz" not in persisted
    assert "bW9yZS1ieXRlcw==" not in persisted
    assert '"photos_count": 2' in persisted

def test_enqueue_rejects_youla_because_it_is_not_a_local_worker_job():
    with pytest.raises(ValueError, match="not a supported listing platform"):
        team_jobs.enqueue_job(
            user_id=1,
            source_platform="telegram",
            sender_platform_user_id=123,
            destination_platform="telegram",
            destination_peer_id=123,
            source_url="https://youla.ru/item/42",
        )



def test_expired_processing_lease_cannot_be_retried_or_failed_by_old_worker():
    retry_cursor = FakeCursor(row=None)
    status = team_jobs.retry_job(
        "job-expired", "late parser failure", worker_id="worker-old",
        connection=FakeDatabase(retry_cursor),
    )
    assert status is None
    assert "lease_until > clock_timestamp()" in retry_cursor.query

    fail_cursor = FakeCursor(row=None)
    failed = team_jobs.fail_job(
        "job-expired", "late parser failure", worker_id="worker-old",
        connection=FakeDatabase(fail_cursor),
    )
    assert failed is False
    assert "lease_until > clock_timestamp()" in fail_cursor.query


def test_list_unknown_jobs_returns_only_unknown_rows_with_limit():
    from datetime import datetime, timezone
    job_id = UUID("12345678-1234-5678-1234-123456789abc")
    cursor = FakeCursor()
    cursor.rows = [(
        job_id, 5, "telegram", "123", "telegram", "123",
        "https://www.avito.ru/item/1", "timeout",
        datetime.now(timezone.utc), datetime.now(timezone.utc),
    )]
    jobs = team_jobs.list_unknown_jobs(limit=4, connection=FakeDatabase(cursor))
    assert len(jobs) == 1
    assert jobs[0]["id"] == str(job_id)
    assert "WHERE status = 'unknown'" in cursor.query
    assert cursor.params == (4,)


def test_resolve_unknown_job_marks_delivered_and_audits_actor(monkeypatch):
    job_id = "12345678-1234-5678-1234-123456789abc"
    cursor = FakeCursor(row=(5, "telegram", "telegram"))
    monkeypatch.setattr(team_jobs, "require_privileged", lambda actor, cursor: {"id": actor})
    resolved = team_jobs.resolve_unknown_job(
        job_id, decision="delivered", actor_user_id=2,
        connection=FakeDatabase(cursor),
    )
    assert resolved is True
    assert "status = 'unknown'" in cursor.statements[0][0]
    assert cursor.statements[0][1][0] == "done"
    assert cursor.statements[1][0].startswith("INSERT INTO audit_log")
    assert cursor.statements[1][1] == (2, 5, job_id, "delivered", "telegram", "telegram")


def test_resolve_unknown_job_not_delivered_is_terminal_error(monkeypatch):
    job_id = "12345678-1234-5678-1234-123456789abc"
    cursor = FakeCursor(row=(5, "vk", "vk"))
    monkeypatch.setattr(team_jobs, "require_privileged", lambda actor, cursor: {"id": actor})
    resolved = team_jobs.resolve_unknown_job(
        job_id, decision="not_delivered", actor_user_id=2,
        connection=FakeDatabase(cursor),
    )
    assert resolved is True
    assert cursor.statements[0][1][0] == "error"
    assert "not_delivered" in cursor.statements[1][1]


def test_resolve_unknown_job_rejects_invalid_decision_and_uuid():
    with pytest.raises(ValueError, match="decision"):
        team_jobs.resolve_unknown_job(
            "12345678-1234-5678-1234-123456789abc",
            decision="retry", actor_user_id=2,
        )
    with pytest.raises(ValueError, match="UUID"):
        team_jobs.resolve_unknown_job(
            "not-a-uuid", decision="delivered", actor_user_id=2,
        )


def test_confirmed_delivery_rejection_can_retry_sending_job():
    cursor = FakeCursor(row=("pending",))
    status = team_jobs.retry_job(
        "job-1", "Telegram explicitly rejected the message",
        worker_id="worker-a", delivery_rejected=True,
        connection=FakeDatabase(cursor),
    )
    assert status == "pending"
    assert "status = %s" in cursor.query
    assert cursor.params[-2:] == ("sending", "worker-a")


def test_ordinary_retry_cannot_retry_sending_job():
    cursor = FakeCursor(row=None)
    status = team_jobs.retry_job(
        "job-1", "ambiguous delivery",
        worker_id="worker-a",
        connection=FakeDatabase(cursor),
    )
    assert status is None
    assert cursor.params[-2:] == ("processing", "worker-a")
