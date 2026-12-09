# Add Object — current implementation and acceptance status

Date: 2026-12-08  
Repository: `KiraFox777/vk-to-telegram`  
Staging branch: `feature/postgres-foundation`  
Current foundation base for PR #205: `c0b8c71a669970160ae43ab4e4bb8bd97dfdd6c7`  
Frankfurt staging service: `vk-to-telegram-test-fra` (`srv-dc7loojm8hqs738499bg`)  
Observed staging runtime commit: `0cb88aa`  
Frankfurt Auto Deploy: OFF

## Executive status

**The Add Object implementation is present in the staging foundation and its schema is installed, but end-to-end staging acceptance is not complete.** The Telegram editor UX was accepted by the user on 2026-12-02. The remaining work is reliability acceptance of the combined PostgreSQL catalog + VK «Домики 3.0» operation, plus permanent media storage.

Do not describe the feature as production-ready or fully accepted. Do not infer a successful end-to-end publication from unit tests, a healthy Render service, or a successful schema audit.

## Implemented

### Telegram callback and catalog persistence

- The Add Object callback checks for likely duplicates before creating/linking a catalog object.
- Duplicate candidates are suggestions only. The user explicitly chooses to link to an existing property, reject a candidate, or create a new property.
- Source listing URLs are normalized and serialized using a transaction-scoped PostgreSQL advisory lock; the source listing row is also selected `FOR UPDATE`.
- Property, source listing, and property event are written in one PostgreSQL transaction.
- Repeating the same normalized source URL reuses the existing source listing rather than creating another source record.
- When VK delivery is requested, outbox insertion is attempted inside that same transaction under a savepoint. If the outbox insert fails, the savepoint is rolled back while the catalog save is retained; the callback reports that VK was not queued.
- Outbox uniqueness is enforced by one row per source listing. A previous retryable `error` row can be explicitly reset to `pending`; active or terminal states are returned without creating a second delivery row.

### VK outbox and worker

- PostgreSQL `catalog_vk_outbox` is the durable queue; the in-process background thread is only an executor.
- Claims use `FOR UPDATE SKIP LOCKED`, lease ownership, and bounded attempts.
- Final status writes, photo-progress updates, and transition to `sending` require both the same lease owner and an unexpired lease evaluated with PostgreSQL `clock_timestamp()` (wall clock), not transaction-stable `NOW()`; this avoids accepting a lease that expired while a statement waited on a row lock.
- The Telegram draft status is updated only after the outbox finalization succeeds, so a stale worker cannot overwrite the user's visible status after losing its lease.
- The outbox finalization now updates `catalog_vk_outbox` and `source_listings.vk_status` in the same PostgreSQL transaction, under the live lease-owner predicate. `partial` maps to source-listing `sent` with a diagnostic error string, because the source-listing status enum has no `partial` value.
- The outbox-managed VK sender no longer writes or re-reads `source_listings.vk_status` as its own authority; it returns the remote outcome to the outbox, which commits the durable statuses together.
- The transition from outbox `processing` to `sending` now also changes the linked `source_listings.vk_status` from `pending`/`error` to `sending` in the same transaction. If the source row cannot make that transition, the outbox transition rolls back.
- Expired `sending` recovery marks both outbox and source listing `unknown` in one transaction, including legacy rows whose source status was still `pending`. Lease creation and expiry checks use PostgreSQL `clock_timestamp()` rather than transaction-start `NOW()`.
- If recovery wins the row lock, a late sender's finalization affects zero rows and cannot overwrite `unknown`.
- Expired `processing` leases are retryable; expired `sending` leases become `unknown` and are not automatically resent.
- Expired `processing` recovery and pre-send `error` finalization increment the attempt counter only when persisted photo progress shows that the attempt was not already counted at claim time; this avoids charging the same no-photo/final-send attempt twice.
- Photos are restored from Telegram one at a time, uploaded to VK, and progress/attachment IDs are persisted before the final text send.
- A photo failure is recorded and the text send may continue, producing `partial` if text succeeds.
- An unexpected failure after entering the VK sender becomes `unknown`, because remote acceptance may already have occurred.
- A property-level guard prevents a second source listing from publishing while another source for that property is `sent`, `sending`, or `unknown`.
- The production-only VK delivery guard remains in place. It has not been bypassed for staging.

### Database and staging foundation

- Migrations 001–008 were recorded as applied in the Frankfurt staging migration audit: 8 applied, 0 pending, 0 unknown, 0 checksum mismatches; strict schema audit passed.
- This is staging-only. It is not evidence that production has these migrations.
- Frankfurt staging runtime was observed on commit `0cb88aa`; Auto Deploy remains OFF.
- No live VK publication was performed as part of this audit.

## Validation already present in repository

Unit/regression coverage includes:
- normalized source URL and source-listing idempotency;
- advisory-lock/row-lock query contract;
- same-transaction catalog + outbox insertion;
- outbox uniqueness and retry initialization;
- claim/lease/recovery and stale-worker fencing;
- photo progress persistence and partial photo failure;
- unknown outcome after sender entry;
- duplicate candidate filtering and explicit user resolution;
- production-only VK delivery guard;
- callback duplicate fencing and Add Object routing.

These are primarily unit/mock/query-contract tests. They do **not** replace a real PostgreSQL concurrency/restart acceptance test or a complete Telegram-to-outbox staging click-through.

An opt-in real-PostgreSQL acceptance suite exists at `tests/test_catalog_vk_postgres_acceptance.py`. It creates a unique temporary schema, applies migrations 001–008 inside that schema, exercises independent connections, lease recovery, stale-worker fencing, and transaction rollback, then drops the schema. It is skipped by default and requires both `KIRAF_RUN_STAGING_PG_ACCEPTANCE=1` and `KIRAF_STAGING_ACCEPTANCE_DATABASE_URL`; the URL is validated against the exact approved staging host/database before any connection.

**First real Aiven staging run (2026-12-08):**
- The test that uses two independent PostgreSQL connections and verifies `FOR UPDATE SKIP LOCKED` passed.
- Four other tests failed during fixture seeding, before reaching their intended lease/recovery assertions. All four seeded the same hard-coded normalized Avito URL, violating the real database unique constraint `source_listings_platform_normalized_url_key`. This was a test-fixture collision, not evidence that the lease/recovery implementation failed.
- The isolated schema and migrations were successfully created; fixture teardown is designed to drop the schema. No VK or Telegram network publication was performed.
- PR #205 then received two targeted test-only commits: `8ed077d` makes seeded source URLs unique per listing, and `28d71e6` removes the database URL from the yielded pytest fixture object so assertion/fixture tracebacks do not render the credential.
- The corrected suite was rerun against the approved Aiven staging database from the isolated local worktree on 2026-12-08: **5 passed in 77.63s, exit code 0**. All five real-PostgreSQL acceptance tests passed. No VK or Telegram network publication was performed.

The first run's traceback exposed the staging database connection URL in the conversation output. The credential must be treated as disclosed. No password rotation has been performed, and no Aiven, Render, environment-file, or Worker setting has been changed. Coordinate any credential rotation separately so the running staging Worker is not interrupted. Never paste the URL or password into chat or documentation.

The local isolated verification worktree is `D:\\БОТ\\GITgabClone\\KiraF-Staging\\vk-to-telegram-pr205`, branch `verify/pr205-postgres`. After the successful acceptance rerun, the user fast-forwarded it from `a47fe57` to documentation-only commit `ceee0de9412b1794688a4d3e1d21a84c836b994b`. This is separate from the running staging Worker checkout. GitHub Actions for the exact `ceee0de` head show **3/3 check-runs completed successfully**: two `tests` checks and `test-listing-ui-cache`.

Run the suite only from the isolated worktree and only after the staging database owner has approved the temporary-schema test. Set the two opt-in environment variables in the local PowerShell session without echoing their values, run only this test module, then remove both variables. Do not print, log, or paste the connection URL.

## Open work / acceptance gates

1. **Atomic enqueue failure regression:** a test now proves a simulated outbox INSERT failure rolls back only to the savepoint and retains the catalog transaction. The initial CI run passed; the expanded current PR head is being checked.
2. **Real PostgreSQL concurrency and status consistency:** the opt-in isolated-schema acceptance suite passed against staging on 2026-12-08 (`5 passed in 77.63s`). It verifies independent-connection `SKIP LOCKED` claims, expired processing recovery without double-counting, expired sending recovery to `unknown`, stale-worker fencing, and atomic rollback when source-listing finalization fails.
3. **Restart recovery:** test restart before claim, during `processing`, and during `sending`; verify processing is reclaimed and sending becomes `unknown` without resend.
4. **Full Telegram click-through:** in the isolated Frankfurt staging bot, press Add Object and verify saved property/source listing, outbox row, delivery ID, progress, final status, and Telegram acknowledgement all agree. Verify duplicate callback/retry does not create another source/outbox row.
5. **Safe VK boundary:** keep the production-only delivery guard enabled. For acceptance, use mocked sender behavior or a separately approved test destination. Never publish test listings to the real «Домики 3.0» group without explicit approval.
6. **Permanent media:** choose and approve a storage provider, then implement idempotent checksum-based ingestion into the existing `property_media` table. Telegram file IDs and Render ephemeral filesystem are not permanent storage.
7. **Operational recovery:** decide how `unknown` deliveries are manually reconciled and audited; do not automatically resend them.

## Recent reliability review

- PR #204 originally attempted to count send-stage errors a second time. Documentation and code review showed that the final send attempt is already counted when the outbox row is claimed. That behavioral change was reverted; PR #204 is now a test/documentation-only clarification and remains open pending review. It is not merged or deployed.
- PR #205 adds the savepoint-failure regression and lease/status reliability fixes: wall-clock lease fencing, atomic outbox/source-listing finalization, source-listing transition to `sending`, recovery of both records to `unknown`, and correction of expired-processing/pre-send attempt accounting. It also adds the opt-in isolated-schema PostgreSQL acceptance suite.
- PR #205's code/test head used for the successful PostgreSQL acceptance run is `a47fe574c3ab88cc2054ba054dce3f80e26292cb` (short SHA `a47fe57`). The user then fast-forwarded the local worktree to documentation-only head `ceee0de9412b1794688a4d3e1d21a84c836b994b`. GitHub Actions for exact commit `ceee0de` completed with **3/3 check-runs successful**: `tests` (two check-runs) and `test-listing-ui-cache`.
- The local verification worktree is on branch `verify/pr205-postgres`, fast-forwarded by the user to `ceee0de`. No local Git operations were performed by the assistant.
- PR #205 remains open, unmerged, and undeployed. Frankfurt Auto Deploy remains OFF.
- The staging Worker in `vk-to-telegram-staging-sync` was not stopped, restarted, or modified. The other local staging checkout was not modified by this acceptance run.
- No production process, production database, production Render service, or live VK publication was touched.

## Safety and rollout rules

- Frankfurt Auto Deploy stays OFF. A code merge does not itself authorize a staging deploy.
- No production deployment, production migration, production Worker action, or real VK publication is authorized by this document.
- Do not weaken the production-only VK guard.
- Do not expose secrets, connection strings, bot tokens, or environment file contents.
- Keep code changes in reviewed PRs; run staging DB tests only against the isolated staging database with explicit approval.

## Current phase

**Phase: implementation changes are isolated in PR #205; the opt-in real PostgreSQL acceptance suite has passed against staging.**

The first Aiven acceptance run confirmed DB connectivity and `SKIP LOCKED`, while four tests exposed a fixture URL collision. The fixture was corrected in `8ed077d`; fixture credential redaction was added in `28d71e6`; per-test schema isolation and claim-identity assertions were added in `cf85ccc` and `a47fe57`. The corrected suite passed all five tests on 2026-12-08 (`5 passed in 77.63s`, exit code `0`). GitHub Actions for the subsequent documentation-only head `ceee0de` passed all three check-runs. Next acceptance step is the isolated Telegram Add Object click-through, followed by separately approved restart/recovery and VK-boundary tests. Permanent media storage remains unfinished.

**Immediate working rule:** keep changes confined to PR #205 and its existing isolated worktree. Do not create another branch/worktree or edit other local checkouts. Do not change credentials, Render settings, or Worker processes as part of the test-fixture correction.
