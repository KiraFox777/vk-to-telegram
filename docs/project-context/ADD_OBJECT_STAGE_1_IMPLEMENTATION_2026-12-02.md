# Add Object — Stage 1 implementation record

Date: 2026-12-02  
Branch: `feature/add-object-stage1-reliable-vk-claim-20261202`  
PR: #168  
Status as of 2026-12-07: implementation merged into `feature/postgres-foundation`; migrations 007–008 are recorded in Frankfurt staging (8 migrations total, strict schema audit passed); staging runtime deployed at commit `0cb88aa`. Product acceptance is still pending.

## What changed

### Fast Telegram callback

The Add Object callback no longer downloads Telegram photos or calls VK. It:
1. validates the callback and duplicate-resolution choice;
2. saves/updates the property, source listing, and property event;
3. inserts the catalog VK outbox row in the same PostgreSQL transaction;
4. updates the Telegram draft with the delivery ID and queued status;
5. returns a short acknowledgement.

The outbox insert is isolated with a PostgreSQL savepoint. If queue insertion fails, the savepoint is rolled back while the catalog save is retained; the callback reports that VK was not queued. This preserves the product rule that a VK outage must not erase a saved catalog object.

### Durable catalog VK outbox

New migration: `migrations/007_catalog_vk_outbox.sql`.

The table stores:
- one unique delivery per source listing;
- property/user/chat/draft references;
- sanitized listing data and Telegram photo file IDs;
- delivery status, attempts, lease owner/expiry, result, error and timestamps;
- photo-step progress and uploaded VK attachment IDs in the JSON result.

Statuses: `pending`, `processing`, `sending`, `sent`, `partial`, `error`, `unknown`, `blocked`.

Claims use PostgreSQL `FOR UPDATE SKIP LOCKED` and an expiring lease. An expired pre-send `processing` lease can return to the queue. An expired `sending` lease becomes `unknown` and is never automatically resent.

### Bounded worker steps

No new Render service, paid resource, or second worker process was added. After the Telegram callback has displayed the queued state, it wakes the same in-process executor. The existing Windows Worker also polls `/catalog-vk/process-next` in its normal team-queue loop as a recovery/wakeup path. The endpoint schedules a bounded in-process background run and returns immediately, so the single Gunicorn request worker is free to handle Telegram callbacks. The PostgreSQL outbox—not the thread—is the durable queue.

Each processing step handles one bounded unit:
- restore one Telegram photo and upload it to VK, then persist progress; or
- after all photo steps, publish the text with the already-uploaded attachments.

This avoids keeping a Gunicorn request open during photo downloads or VK uploads. A process-local single-flight lock prevents unbounded concurrent outbox threads; one run is capped at 12 steps, enough for a ten-photo album and its final text post. If the Render process restarts, an expired pre-send lease is returned to the queue; an expired sending lease becomes `unknown` and is not resent. The Windows Worker continues to service the existing Avito/Cian queue while the bounded background step runs. If catalog polling fails, the parser queue is not starved.

A failed photo is recorded as a partial-photo outcome and does not prevent the listing text from being sent. The final outbox status becomes `partial` when the text is sent but one or more photos failed. Pre-uploaded attachments are passed to the existing sender so they are not uploaded a second time.

### Duplicate and safety protection

- A conditional PostgreSQL update claims the source listing only from retryable states.
- A transaction-scoped advisory lock serializes VK claims for different source listings linked to the same property.
- Existing `sent`, `sending`, and `unknown` deliveries block another publication for that property.
- The worker route checks both the runtime VK feature policy and the existing production-only VK delivery guard. The guard was not weakened.
- Unexpected failures after entering the sender are recorded as `unknown`, not retried blindly.

## Validation added

- Outbox enqueue/idempotency/retry initialization tests.
- Atomic source claim and per-property serialization tests.
- Outbox lease, progress, and terminal/retryable state tests.
- API tests for one-photo processing, partial photo failure, final send, unknown outcome, and production guard.
- Existing local-worker polling tests.
- Callback tests verify Add Object queues without photo downloads and that catalog/outbox persistence is requested together.
- Sender test verifies already-uploaded VK attachments are not uploaded again.
- Migration ordering and read-only schema-audit contract updated for migration 007.

These are repository/unit tests. They do not replace a real PostgreSQL concurrency/restart test against the staging database.

## Deliberate limits

- Telegram file IDs are retained in the outbox; permanent object-storage media ingestion and `property_media` population are not implemented in this block.
- No automatic resend is allowed for `unknown`.
- No real VK API call was made during implementation.
- No staging database migration was applied.
- No Render service, environment variable, webhook, or deployment was changed. The background executor is code only and has not been started in a live environment.
- Production was not touched. Frankfurt staging Auto Deploy remains OFF.

## Next controlled validation

After PR review/merge approval, the migration must be applied only through the guarded staging migration workflow with explicit user approval. Then a manual Frankfurt staging deploy can be separately approved. The production-only VK guard remains in force, so staging validation must use mocks/dry-run or an explicitly designed test destination; it must not be bypassed.

Measure callback p50/p95/p99 and queue lag after staging deployment. Also run a real PostgreSQL two-worker claim/restart test before treating concurrency and recovery as production-ready. Permanent media storage and broader duplicate-matching improvements remain later stages.


## Status update — 2026-12-07

- Stage 1 implementation is present in the current staging foundation branch; the earlier “not merged/migrated/deployed” status above is historical and superseded by this update.
- PR #168 and subsequent foundation work brought the implementation into `feature/postgres-foundation`.
- Frankfurt staging migration audit previously reported 8 applied/recorded migrations, 0 pending, 0 unknown, and 0 checksum mismatches; strict schema audit passed. This is a staging-only result, not a production migration.
- Frankfurt staging service `vk-to-telegram-test-fra` was observed running commit `0cb88aa`; Auto Deploy remains OFF.
- The repository has unit/regression coverage for callback routing, duplicate resolution, source URL idempotency, outbox enqueue, lease recovery, photo progress, unknown send outcomes, and the production-only delivery guard.
- A further regression test is being added for the savepoint guarantee when the VK outbox INSERT itself fails. It must pass CI before being treated as completed.
- **Not yet accepted:** real PostgreSQL concurrent-claim/restart/lease-expiry tests, full staging click-through from Telegram button to durable queue completion, durable permanent media ingestion, and a safe external VK E2E destination.
- No production VK publication is authorized by this status note. Do not weaken `_require_production_vk_delivery()` for staging.
