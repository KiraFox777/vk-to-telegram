"""Opt-in PostgreSQL integration tests for the staging database.

Every test uses one outer transaction and rolls it back during fixture teardown.
No migrations, parsers, external delivery APIs, or production services are invoked.
"""
import pytest

import database
import team_jobs


@pytest.fixture
def staging_db():
    connection = database.connect()
    try:
        # Start an outer transaction. Repository functions then use savepoints,
        # so their writes remain uncommitted and can be rolled back at teardown.
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
            cursor.execute(
                """
                SELECT COUNT(*) FROM jobs
                WHERE status = 'pending'
                   OR (status = 'processing' AND lease_until <= NOW())
                   OR (status = 'sending' AND lease_until <= NOW())
                """
            )
            claimable_or_expired = cursor.fetchone()[0]
            if claimable_or_expired:
                raise RuntimeError(
                    "Staging queue is not empty of claimable/expired jobs; refusing integration tests"
                )
            cursor.execute(
                "INSERT INTO users (role, display_name) VALUES ('user', 'integration-test') RETURNING id"
            )
            user_id = cursor.fetchone()[0]

        yield connection, user_id
    finally:
        connection.rollback()
        connection.close()


def _enqueue(connection, user_id, event_key):
    return team_jobs.enqueue_job(
        user_id=user_id,
        source_platform="telegram",
        sender_platform_user_id="900000001",
        destination_platform="vk",
        destination_peer_id="900000002",
        source_url="https://www.avito.ru/moskva/kvartiry/123",
        source="avito",
        original_message_id="integration-test",
        external_event_key=event_key,
        connection=connection,
    )


def test_real_postgres_duplicate_event_returns_same_job(staging_db):
    connection, user_id = staging_db

    first_id = _enqueue(connection, user_id, "integration-duplicate-event")
    second_id = _enqueue(connection, user_id, "integration-duplicate-event")

    assert first_id == second_id
    job = team_jobs.get_job(first_id, connection=connection)
    assert job["status"] == "pending"
    assert job["user_id"] == user_id


def test_real_postgres_job_lifecycle_and_worker_ownership(staging_db):
    connection, user_id = staging_db
    job_id = _enqueue(connection, user_id, "integration-lifecycle")

    claimed = team_jobs.claim_next_job(worker_id="integration-worker-a", connection=connection)
    assert claimed is not None
    assert claimed["id"] == job_id
    assert claimed["attempts"] == 1
    assert claimed["lease_owner"] == "integration-worker-a"

    assert not team_jobs.renew_job_lease(
        job_id, worker_id="integration-worker-b", connection=connection
    )
    assert team_jobs.renew_job_lease(
        job_id, worker_id="integration-worker-a", connection=connection
    )
    assert team_jobs.mark_job_sending(
        job_id, {"title": "Integration test"}, worker_id="integration-worker-a",
        connection=connection,
    )
    assert team_jobs.complete_job(
        job_id, worker_id="integration-worker-a", connection=connection
    )

    job = team_jobs.get_job(job_id, connection=connection)
    assert job["status"] == "done"
    assert job["lease_owner"] is None
    assert job["lease_until"] is None


def test_real_postgres_retry_requeues_only_processing_jobs(staging_db):
    connection, user_id = staging_db
    job_id = _enqueue(connection, user_id, "integration-retry")

    first = team_jobs.claim_next_job(worker_id="integration-worker-a", connection=connection)
    assert first["id"] == job_id
    assert team_jobs.retry_job(
        job_id, "temporary parser error", worker_id="integration-worker-a",
        connection=connection,
    ) == "pending"

    second = team_jobs.claim_next_job(worker_id="integration-worker-b", connection=connection)
    assert second["id"] == job_id
    assert second["attempts"] == 2
    assert second["lease_owner"] == "integration-worker-b"


def test_real_postgres_expired_sending_becomes_unknown_not_pending(staging_db):
    connection, user_id = staging_db
    job_id = _enqueue(connection, user_id, "integration-ambiguous-send")

    claimed = team_jobs.claim_next_job(worker_id="integration-worker-a", connection=connection)
    assert claimed["id"] == job_id
    assert team_jobs.mark_job_sending(
        job_id, {"title": "Potentially delivered"}, worker_id="integration-worker-a",
        connection=connection,
    )

    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE jobs SET lease_until = NOW() - INTERVAL '1 second' WHERE id = %s",
            (job_id,),
        )

    # claim_next_job first quarantines expired sends; it must not auto-resend them.
    assert team_jobs.claim_next_job(
        worker_id="integration-worker-b", connection=connection
    ) is None
    job = team_jobs.get_job(job_id, connection=connection)
    assert job["status"] == "unknown"
    assert job["lease_owner"] is None
