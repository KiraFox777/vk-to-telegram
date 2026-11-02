# FomBot delivery V2 — isolated test foundation

**Status: foundation only. Not connected to production.**

This package is independent from `app.py`, the live Render service, the local FomBot server, and the Avito Worker. Existing VK → Telegram behavior remains unchanged.

## Included files

- `schema.sql` — SQLite / Cloudflare D1-compatible tables for callback idempotency, jobs, per-destination deliveries, attempt history, and listing aliases.
- `states.py` — pure state-transition rules; no I/O.
- `telegram_result.py` — conservative Telegram response classifier.
- `tests/test_core.py` — offline unit tests for state transitions and Telegram outcomes.

## Provider decision remains open

Cloudflare D1 is only a candidate. Do not create a production database, Cloudflare Worker, bindings, secrets, or paid resources until the provider is approved and connectivity is checked independently from Render and the user's PC. Local SQLite can support isolated tests but is not shared durable storage for Render.

## Callback contract for the future integration

1. Validate the VK callback secret without logging it.
2. Extract minimal event fields and sanitize before persistence. Never persist or log VK `secret`, attachment `access_key`, `web_view_token`, bot tokens, or credentials.
3. Persist callback event and job before acknowledging VK.
4. Use `(group_id, event_id)` for event idempotency when VK supplies `event_id`.
5. Use `vkpost:<group_id>:<owner_id>:<post_id>` as the post job key. The database unique constraint is the concurrency-safe guard; an in-memory set is insufficient.
6. If durable storage is unavailable or insertion fails, do not acknowledge a new event as successful. Return a retryable non-2xx response, after verifying VK's retry behavior before release.
7. A repeated event or known post is acknowledged without creating a second job.

## Delivery contract

- Each destination (for example Telegram and MAX) gets an independent delivery row. Failure in one destination must not block another.
- Commit `SENDING` and an attempt record before the external Telegram request.
- Mark `SENT` only after valid Telegram JSON with `ok: true` and all expected `message_id` values. For `sendMediaGroup`, store every message ID.
- A valid Telegram `ok: false` is a known rejection (`FAILED`). Honor `parameters.retry_after` for 429. Retry policy for other explicit errors must be deliberately configured.
- Timeout, connection loss after request start, invalid JSON, or incomplete success response is `UNKNOWN`, never an automatic retry. Telegram send methods do not provide a general idempotency key; exactly-once delivery cannot be promised.
- An expired job-processing lease can return to `PENDING` only if no delivery entered `SENDING`. An expired `SENDING` lease becomes `UNKNOWN`, never automatically `PENDING`.
- Retrying `FAILED` or resolving `UNKNOWN` requires an explicit, audited operator action. A manual resend from `UNKNOWN` can duplicate a message and must show that warning.

## Atomic claim

Use a conditional update / compare-and-set, not a read-then-write claim. Example job claim:

```sql
UPDATE jobs
SET status = 'PROCESSING',
    lease_owner = :worker_id,
    lease_until = unixepoch() + :lease_seconds,
    attempt_count = attempt_count + 1,
    updated_at = unixepoch()
WHERE job_id = (
    SELECT job_id FROM jobs
    WHERE status = 'PENDING' AND available_at <= unixepoch()
    ORDER BY created_at
    LIMIT 1
)
AND status = 'PENDING'
RETURNING *;
```

Verify the actual D1 transaction/batch semantics for the chosen API before implementation. Delivery `SENDING` and its attempt row must be persisted atomically before network I/O.

## Local server role — planned, not modified

The home server at `127.0.0.1:5050` remains a real part of the future design, but is not a required hop for cloud VK intake:

- Render must accept and durably enqueue VK callbacks while the PC is off.
- The local server will later provide the operator panel, queue/attempt visibility, manual retry and `UNKNOWN` resolution, local Worker supervision, and synchronization with central storage.
- Local-only work must remain recoverable during internet/VPN or provider outages; reconciliation rules need their own design and tests.
- The local server must not be the only store for cloud VK callbacks, and Render must not depend on the PC VPN.
- This branch does not alter `local_server.py`, desktop UI, process supervision, or Avito Worker.

## Release gates

1. Approve the storage provider and verify free-tier limits and network access from Render and the PC.
2. Provision a dedicated test database and non-production credentials; never commit secrets.
3. Implement a storage adapter and callback integration behind a disabled feature flag.
4. Implement Render delivery worker and local-server API/panel integration independently.
5. Test duplicate event IDs, duplicate post IDs with different event IDs, concurrent callbacks, DB outage, crashes before/after send, Telegram 429/4xx/5xx, ambiguous timeouts, all media message IDs, and independent destinations.
6. Review sanitized logs and secret handling. Rotate any VK callback secret previously exposed and update Render only with the user's participation.
7. Staging tests must use a test destination. Production cutover, Render deploy/restart, VK callback changes, and real channel sends require separate explicit approval.

## Offline tests

From repository root:

```sh
python -m unittest discover -s delivery_v2/tests -v
```

Tests have been authored but have **not** been executed in this remote GitHub-only work session. No local machine was accessed.
