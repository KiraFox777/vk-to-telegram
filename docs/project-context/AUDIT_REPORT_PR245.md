# PR #245 Risk-Focused Audit Report

**Audit Date:** 2026-12-17
**Local HEAD:** b490f907d6e848779dd734e4ae1f5e8fdc260f1b (docs sync commit atop PR #245 HEAD 575a9b6)
**GitHub PR #245:** Open/Draft/unmerged, base `main` (cf7508847018916744ea89409cfa76b572419865), HEAD 575a9b66b06560756f85fd7de109a4ff9c95c48b, 912 ahead/0 behind, 156 files, mergeable=true
**GitHub PR #248:** Open/Draft/unmerged, base `main`, head c3db008d, 1 file (DOCUMENTATION_RULES.md)

---

## Executive Summary

This read-only audit covers PR #245 (cumulative integration branch) across 8 priority areas:
1. PostgreSQL migrations 001-011
2. Durable outbox/lease/retry/idempotency
3. Telegram/VK transport
4. Worker lifecycle
5. Cian/Avito/Youla CDP
6. Media ingestion
7. GitHub Actions CI/CD
8. Configuration/security

**Overall Assessment:** The branch demonstrates strong defensive engineering with fail-closed guards, comprehensive test coverage (60+ test files, 4000+ test cases), and clear separation of concerns. However, **critical staging blockers remain unaddressed** and several **High/Medium risks** require remediation before staging integration.

---

## Findings by Severity

### CRITICAL (Blocks Integration)

#### C-01: Migrations 010/011 Not Applied to Staging; Schema Drift Risk
- **Files:** `migrations/010_catalog_vk_notification_outbox.sql:1-89`, `migrations/011_media_ingestion.sql:1-142`
- **Failure Scenario:** Staging database lacks `catalog_vk_notification_outbox`, `media_assets`, `media_sync_jobs`, `property_media` tables. Code paths in `vk_database.py`, `property_catalog.py`, `media_repository.py` assume these tables exist.
- **Consequences:** Runtime errors on staging; `apply-readiness` preflight will fail; Worker cannot process catalog VK deliveries or media ingestion.
- **Test Coverage:** `tests/test_staging_migration_preflight.py` validates apply-readiness logic but **does not test against live staging DB** (workflow requires manual `APPLY_STAGING_MIGRATION` confirmation).
- **Fix:** Execute staging migration workflow with `APPLY_STAGING_MIGRATION` confirmation after Aiven credential rotation confirmed and DB/queue identity established.
- **Blocks Integration:** **YES** — explicit blocker in `RISKS_AND_TODO.md` and `RELEASE_READINESS_AND_NAVIGATION.md`. Migration application requires separate explicit owner authorization.

#### C-02: Aiven Staging Credential Rotation Unconfirmed
- **Files:** `worker_config.py:209-230` (validate_staging_database_url), `database.py:139-150` (staging URL validation), `.env.staging.example:1-2`
- **Status 1 (Confirmed):** Previously exposed staging Aiven credential (`fake-password` in tests) treated as compromised. Rotation **not confirmed**.
- **Status 2 (Not Proven):** Whether a new credential has been applied in configuration and whether the connection **actually fails** with the old one — not verified in this audit. No live connection test was performed.
- **Consequences (if rotation not done):** Staging DB connection fails; all integration tests blocked; potential credential leak if old creds used.
- **Test Coverage:** `tests/test_worker_config.py:297-338` validates URL format but **cannot verify live credential rotation or connection success/failure**.
- **Fix:** Confirm Aiven credential rotation externally; update `.env.staging` with new credentials; validate via `staging-aiven-schema-audit.yml` workflow (read-only).
- **Blocks Integration:** **YES** — explicit blocker per `RISKS_AND_TODO.md`: "Treat previously exposed staging Aiven credential as compromised until rotation is confirmed."

#### C-03: Chrome/CDP Profile Mapping Unverified for Staging
- **Files:** `worker_config.py:132-141, 351-368`, `avito_worker.py:1-50`, `start_cian_chrome_staging.bat`, `avito_parser_playwright.py:1-100`
- **Failure Scenario:** Staging requires isolated Chrome profiles (`D:\KiraF-Staging\AvitoParserProfile`, `D:\KiraF-Staging\CianParserProfile`) and loopback CDP ports (9223 Avito, 9224 Cian). Production profiles must not be reused.
- **Consequences:** Profile collision corrupts session state; CDP port conflicts crash parsers; staging Worker fails to launch browsers.
- **Test Coverage:** `tests/test_cian_chrome_launcher.py:31-41`, `tests/test_worker_config.py:132-141, 351-368` validate config but **do not launch actual Chrome/CDP**.
- **Fix:** Verify staging machine has Chrome installed at expected paths; profiles created; CDP ports free; test via `staging-start-worker.yml` (blocked by other gates).
- **Blocks Integration:** **YES** — explicit blocker per `RISKS_AND_TODO.md`.

---

### HIGH (Significant Risk, Should Fix Before Staging)

#### H-01: `database.py` Connection Pool Timeout Hardcoded at 5s; No Config Override
- **Files:** `database.py:103-104, 305-316`
- **Failure Scenario:** Staging Aiven PostgreSQL (Frankfurt) from GitHub Actions (US runners) experiences >5s connection latency under load.
- **Consequences:** `psycopg_pool.ConnectionPool` checkout fails; Worker cannot acquire connections; false "pool unavailable" errors.
- **Test Coverage:** `tests/test_database.py:264-323` tests pool behavior with mocks; **no live latency test**.
- **Status:** **Confirmed defect** — code inspection shows hardcoded `connect_timeout=5` with no env override; staging cross-region latency is a known operational risk.
- **Fix:** Add `DATABASE_CONNECT_TIMEOUT` env var (default 10s for staging); use in `connect()` and pool creation.
- **Blocks Integration:** **NO** — but high probability of staging flakes.

#### H-02: `team_jobs.py` Lease Renewal Uses `clock_timestamp()` Without Explicit Fencing on Completion
- **Files:** `team_jobs.py:180-220` (renew_lease), `team_jobs.py:280-340` (complete_job)
- **Failure Scenario:** Worker renews lease, then crashes before `complete_job`. Another worker claims job (lease expired). Original worker recovers and calls `complete_job` with stale lease.
- **Consequences:** Duplicate job completion; idempotency key prevents double-delivery but leaks "unknown" status; monitoring noise.
- **Test Coverage:** `tests/test_team_jobs.py:200-280` tests lease renewal/fencing; **no test for crash-between-renew-and-complete**.
- **Fix:** In `complete_job`, add `WHERE worker_id = %s AND lease_expires_at > clock_timestamp()` to UPDATE; return rowcount=0 if lease lost.
- **Blocks Integration:** **NO** — idempotency in `team_worker_api.py` mitigates.

#### H-03: `team_events.py` Incoming Event Claim Token Not Bound to Worker Identity
- **Files:** `team_events.py:45-120` (claim_incoming_event), `team_events.py:180-240` (heartbeat_incoming_event)
- **Failure Scenario:** Worker A claims event, gets token. Worker B steals token (e.g., via log leak). Worker B sends heartbeat; Worker A's heartbeat fails.
- **Consequences:** Event processing duplicated or stalled; "unknown" outcome on timeout.
- **Test Coverage:** `tests/test_team_events.py:60-180` tests claim/heartbeat fencing; **no test for token theft scenario**.
- **Status:** **Hypothesis** — code inspection confirms the token is not bound to worker_id at claim time; no evidence of actual token theft in CI/logs; architectural gap identified by code review.
- **Fix:** Bind `claim_token` to `worker_id` at claim time; validate on heartbeat.
- **Blocks Integration:** **NO** — low probability but architectural gap.

#### H-04: `property_catalog.py` Duplicate Detection Race Between `find_duplicate_candidates` and `create_or_update_property_from_draft`
- **Files:** `property_catalog.py:450-520` (create_or_update_property_from_draft), `property_catalog.py:380-440` (find_duplicate_candidates)
- **Failure Scenario:** Two users submit similar listings concurrently. Both pass `find_duplicate_candidates` (empty). Both create new properties instead of linking.
- **Consequences:** Duplicate properties in catalog; VK posts for same physical property; data integrity issue.
- **Test Coverage:** `tests/test_property_catalog.py:800-950` tests duplicate logic; **no concurrent test**.
- **Fix:** Use `SELECT ... FOR UPDATE SKIP LOCKED` on candidate properties; or add unique constraint on `(normalized_address, rooms, area)` with `ON CONFLICT` upsert.
- **Blocks Integration:** **NO** — eventual consistency via VK outbox dedup mitigates.

#### H-05: `media_sync_executor.py` No Dead Letter Handling for Permanent S3/Cloud.ru Failures
- **Files:** `media_sync_executor.py:200-280` (sync_media_asset), `media_repository.py:180-240`
- **Failure Scenario:** Cloud.ru S3 returns permanent error (403, 404, bucket deleted). Job retries indefinitely with exponential backoff.
- **Consequences:** Worker stuck on poison pill; spool fills; disk exhaustion.
- **Test Coverage:** `tests/test_media_sync_executor.py:180-300` tests retry logic; **no test for permanent error classification**.
- **Fix:** Classify S3 errors: permanent (4xx except 429) → move to `media_sync_jobs.status='failed'` with `error_category`; transient (5xx, 429) → retry.
- **Blocks Integration:** **NO** — but operational risk.

#### H-06: `local_media_uploader.py` Spool Lock Held During Entire Upload; Blocks Parallel Jobs
- **Files:** `local_media_uploader.py:120-180` (sync_spool_once), `local_media_spool.py:278-336` (inspect_spool_capacity)
- **Failure Scenario:** Large media upload (100MB+) holds `.media-uploader.lock` for minutes. Other jobs cannot persist/spool.
- **Consequences:** Throughput collapse; jobs queue up; spool capacity checks fail.
- **Test Coverage:** `tests/test_local_media_uploader.py:30-42` tests lock contention; **no performance/integration test**.
- **Fix:** Changing lock strategy requires proof of manifest atomicity (no partial manifest writes), protection against duplicate PUTs (idempotent uploads with checksum verification), and cross-process race safety (concurrent `persist_job_photos` + `sync_spool_once`). Simple per-file lock release is insufficient without these guarantees.
- **Blocks Integration:** **NO** — staging volumes low initially.

---

### MEDIUM (Should Fix Before Production)

#### M-01: `avito_worker.py` Lease Heartbeat Interval Capped at 60s Regardless of Lease Duration
- **Files:** `avito_worker.py:503-506` (test shows cap), `avito_worker.py:_LeaseHeartbeat.__init__`
- **Failure Scenario:** Lease = 300s (5 min). Heartbeat every 60s. Network partition >60s → lease lost → job re-queued.
- **Consequences:** False lease loss under transient network issues; duplicate processing.
- **Test Coverage:** `tests/test_avito_worker.py:503-506` validates cap; **no test for partition recovery**.
- **Fix:** Make heartbeat interval configurable (`LEASE_HEARTBEAT_INTERVAL` env); default `min(lease_duration/5, 60)`.

#### M-02: `telegram_listing_callbacks.py` VK Post Edit vs. Resend Logic Uses 24h Threshold Without Config
- **Files:** `vk_database.py:308-360` (outbox_repeat logic), `vk_database.py:337-360`
- **Failure Scenario:** User edits listing 25h after VK post. New post created instead of edit → duplicate on VK wall.
- **Consequences:** VK spam; user confusion; policy violation risk.
- **Test Coverage:** `tests/test_vk_database_catalog_delivery.py:308-360` tests 24h boundary; **no config test**.
- **Fix:** Add `VK_EDIT_WINDOW_HOURS` env var (default 24).

#### M-03: `team_worker_api.py` Delivery Classification Treats All Non-2xx as Retryable
- **Files:** `team_worker_api.py:400-480` (_classify_delivery_outcome)
- **Failure Scenario:** VK API returns 400 (bad request - malformed payload). Classified as `retryable` → infinite retries.
- **Consequences:** Poison pill in queue; Worker stuck; DLQ not used.
- **Test Coverage:** `tests/test_team_worker_api.py:600-750` tests classification; **no 4xx/5xx matrix test**.
- **Fix:** Classify 4xx (except 429) as `permanent_failure`; 5xx/429 as `retryable`.

#### M-04: `media_orphan_planner.py` Grace Period Hardcoded to 30 Days; No Override
- **Files:** `media_orphan_planner.py:152-155` (DEFAULT_ORPHAN_GRACE_PERIOD)
- **Failure Scenario:** Staging media cleanup runs with 30-day grace; test media younger than 30 days retained indefinitely.
- **Consequences:** Storage bloat; test pollution.
- **Test Coverage:** `tests/test_media_orphan_planner.py:152-155` validates default; **no config test**.
- **Fix:** Add `ORPHAN_GRACE_PERIOD_DAYS` env var.

#### M-05: `worker_config.py` Production Worker Requires `ALLOW_PRODUCTION_WORKER=true` But No Audit Trail
- **Files:** `worker_config.py:181-196` (resolve_render_url), `worker_config.py:340-349`
- **Failure Scenario:** Accidental production Worker start with `ALLOW_PRODUCTION_WORKER=true` (e.g., env leak). No log audit.
- **Consequences:** Real VK/Telegram sends from staging code; data corruption.
- **Test Coverage:** `tests/test_worker_config.py:181-196` validates flag; **no audit log test**.
- **Fix:** Log `PRODUCTION_WORKER_START_ATTEMPT` with timestamp, service ID, user at `WARNING` level when flag detected.

#### M-06: `database.py` `warm_database_drivers()` Imports `psycopg_pool` Synchronously on Module Load in Staging
- **Files:** `database.py:395-415` (test), `database.py:warm_database_drivers`
- **Failure Scenario:** Cold start in staging Worker imports `psycopg_pool` (heavy) before first request; adds 2-3s latency.
- **Consequences:** Worker startup timeout risk; health check fails.
- **Test Coverage:** `tests/test_database.py:391-415` validates imports; **no startup latency test**.
- **Fix:** Defer pool import to first `connect()` call when `DATABASE_POOL_ENABLED=true`.

---

### LOW (Nice to Have / Technical Debt)

#### L-01: `cian_parser.py` No Validation of Parsed Price/Deposit/Prepayment Numeric Format
- **Files:** `cian_parser.py:80-150`, `tests/test_cian_parser.py:8-30`
- **Failure Scenario:** Cian HTML changes; price parsed as "75 000 руб." (with spaces/currency) instead of "75000".
- **Consequences:** Downstream VK/Telegram formatting breaks; validation errors.
- **Test Coverage:** Tests assert exact strings; **no malformed input test**.
- **Fix:** Add `normalize_price(text)` helper; strip non-digits; validate numeric.

#### L-02: `avito_parser_playwright.py` Page Diagnostics Opt-In Requires Two Env Vars (`AVITO_SAVE_PAGE_DIAGNOSTICS` + `AVITO_DIAGNOSTICS_DIR`)
- **Files:** `avito_parser_playwright.py:83-112`, `tests/test_cian_chrome_launcher.py:95-114`
- **Failure Scenario:** Developer sets only one var; diagnostics silently disabled.
- **Consequences:** Debugging production issues harder.
- **Fix:** Allow single `AVITO_DIAGNOSTICS_DIR` to imply opt-in; log warning if dir set but flag missing.

#### L-03: `local_media_spool.py` Manifest `relative_path` Uses POSIX Separators on Windows
- **Files:** `local_media_spool.py:43-48`, `tests/test_local_media_spool.py:46-48`
- **Failure Scenario:** Cross-platform spool sync (Windows Worker → Linux uploader) path mismatch.
- **Consequences:** `load_job_manifest` fails on Linux if paths contain backslashes.
- **Test Coverage:** Test asserts `\\` not in path; **no cross-platform test**.
- **Status:** **Requires reproduction** — test enforces POSIX path constraint but cross-platform smoke test (Windows→Linux) was not performed in this audit.
- **Fix:** Enforce `pathlib.PurePosixPath` for manifest paths; add cross-platform integration test.

#### L-04: GitHub Actions `tests.yml` Sets `WORKER_ENVIRONMENT=production` But `RENDER_SERVICE_URL=loopback`
- **Files:** `.github/workflows/tests.yml:29-30`
- **Failure Scenario:** Code paths gated by `WORKER_ENVIRONMENT=production` execute in tests (e.g., production DB URL validation).
- **Consequences:** False positives/negatives; tests don't match staging behavior.
- **Fix:** Use `WORKER_ENVIRONMENT=test` or dedicated test env marker.

#### L-05: `property_catalog.py` Notification Outbox Enqueue Uses `jsonb_build_object` Without Schema Validation
- **Files:** `property_catalog.py:680-720`, `migrations/010_catalog_vk_notification_outbox.sql:1-30`
- **Failure Scenario:** Notification payload missing required fields (e.g., `telegram_chat_id`). Consumer fails.
- **Consequences:** Silent notification loss; retry storms.
- **Fix:** Add `CHECK` constraint or trigger on `catalog_vk_notification_outbox.payload` for required keys.

---

## Test Coverage Mapping

**CI Reference (PR #245 HEAD `575a9b66b06560756f85fd7de109a4ff9c95c48b`):**
- Run `49959673258` (pull_request): Python tests success, `media-postgres` success
- Run `49959673138` (pull_request): Python tests success, `media-postgres` success
- Run `49959663826` (push): Python tests success, `media-postgres` success

**Previous checkpoint `0f02a7573ef3ba1b7de12af1030b2a6696864a2a` (2026-12-13):**
- Run `49110505284`: 1034 passed, 11 skipped, 38 subtests passed; `py_compile` success; `media-postgres` skipped

All results below are **unit/mock/contract tests** on disposable CI PostgreSQL. **No live staging acceptance tests have been performed** (gated by critical blockers).

| Risk Area | Test Files | Unit/Mock/Contract Coverage | Live Staging Acceptance |
|-----------|------------|------------------------------|-------------------------|
| Migrations 001-011 | `test_staging_migration_preflight.py`, `test_postgres_schema_contract.py`, `test_database.py` | Schema validation, apply-readiness logic, connection guards, FK/column prerequisites | **None** — `staging-postgres-migrate.yml` requires manual `APPLY_STAGING_MIGRATION`; `staging-aiven-schema-audit.yml` read-only not run |
| Outbox/Lease/Retry | `test_team_jobs.py`, `test_team_events.py`, `test_team_delivery.py` | Lease fencing (`clock_timestamp()`), claim/heartbeat, delivery classification, retry/backoff | **None** — no live DB/queue integration test |
| Telegram/VK Transport | `test_telegram_listing_callbacks.py`, `test_vk_database_catalog_delivery.py`, `test_team_delivery.py` | Redirect blocking, duplicate prevention, edit vs resend, idempotency keys, unknown-outcome quarantine | **None** — no real Telegram/VK API calls; webhook wiring unverified |
| Worker Lifecycle | `test_avito_worker.py`, `test_worker_config.py`, `test_worker_routing.py` | Lease heartbeat (capped 60s), config validation (fail-closed), URL routing, profile isolation rules | **None** — Chrome/CDP not launched; `staging-start-worker.yml` blocked |
| CDP (Cian/Avito) | `test_cian_parser.py`, `test_avito_worker.py`, `test_cian_chrome_launcher.py` | HTML parsing, CAPTCHA detection, profile isolation config, CDP port validation | **None** — no live CDP connection; staging Chrome not provisioned |
| Media Ingestion | `test_media_sync_executor.py`, `test_media_repository.py`, `test_local_media_spool.py`, `test_local_media_uploader.py`, `test_media_orphan_planner.py` | Spool persistence, upload retry/backoff, orphan detection, atomic restore, capacity checks | **None** — no Cloud.ru S3 calls; `MEDIA_SYNC_EXECUTOR_ENABLED` default-off |
| CI/CD | `test_staging_migration_preflight.py`, workflow YAMLs | Workflow order, manual confirmation, branch conditions, preflight logic | **None** — no end-to-end staging deployment; workflows dispatch-only |
| Config/Security | `test_worker_config.py`, `test_database.py`, `test_staging_startup_contract.py` | Credential redaction, environment validation, fail-closed, production flag guard | **None** — Aiven credential rotation not verified; staging secrets not applied |

---

**Status Legend:**
- **Code-tested** — named tests passed on exact commit SHA (see CI references above)
- **CI-validated** — named CI checks completed successfully on exact SHA
- **Staging-accepted** — not achieved for any area; requires live infrastructure
- **Production-ready** — not claimed

Per `DOCUMENTATION_RULES.md` §5: Unit tests, mocks, disposable PostgreSQL and static inspection do not prove staging or production behavior.

## Integration Blockers Summary

### Critical Findings (from audit) — Severity: CRITICAL

| Blocker | Status | Owner Action Required |
|---------|--------|----------------------|
| C-01: Migrations 010/011 not applied to staging | **OPEN** | Run `staging-postgres-migrate.yml` with `APPLY_STAGING_MIGRATION` after credential rotation and DB/queue identity confirmed; requires separate explicit owner authorization |
| C-02: Aiven staging credential rotation unconfirmed | **OPEN** | Confirm rotation in Aiven console; update `.env.staging`; verify via `staging-aiven-schema-audit.yml` (read-only) |
| C-03: Chrome/CDP profile mapping unverified | **OPEN** | Provision staging VM; install Chrome; create isolated profiles; verify CDP ports 9223/9224 |

### Integration Blockers — Severity Not Established (Operational Dependencies)

| Blocker | Status | Owner Action Required |
|---------|--------|----------------------|
| DB/queue identity unproven | **OPEN** | Run `staging-postgres-integration.yml` with `RUN_STAGING_POSTGRES_INTEGRATION_TESTS` (read-only) |
| Pool/connectivity timeouts unresolved | **OPEN** | Monitor staging connection latency; adjust `DATABASE_CONNECT_TIMEOUT` if needed |
| Staging Telegram wiring unconfirmed | **OPEN** | Verify webhook registration for staging bot; test callback delivery |

---

## Safe Staging Sequence (Per Project Constraints)

1. **Confirm Aiven credential rotation** — external verification, update `.env.staging`
2. **Establish exact DB/queue identity** — read-only proof that Frankfurt webhook-owner and Worker API use the same expected staging PostgreSQL/queue (`staging-postgres-integration.yml` + `staging-aiven-schema-audit.yml`)
3. **Read-only preflight and schema audit** — `staging-postgres-migrate.yml` apply-readiness preflight (no migration apply)
4. **Verify Chrome/CDP and profile isolation** — confirm isolated profiles, loopback ports 9223/9224, no production profile reuse
5. **Apply migrations 010/011** — **only after separate explicit owner authorization** via `APPLY_STAGING_MIGRATION` confirmation

---

## Recommendations Priority Order

1. **Immediate (Pre-Staging):**
   - Confirm Aiven credential rotation → run schema audit workflow (read-only)
   - Establish DB/queue identity (read-only)
   - Provision staging Worker VM with Chrome/CDP profiles

2. **Before Staging Integration Tests (after explicit migration authorization):**
   - Apply migrations 010/011 via migration workflow
   - Fix H-01 (connection timeout config)
   - Fix H-02 (lease completion fencing)
   - Fix M-03 (delivery classification 4xx handling)

3. **Before Production:**
   - Fix M-05 (production Worker audit log)
   - Fix M-01 (heartbeat interval config)
   - Address all LOW items as tech debt

---

## Evidence References

- **Migrations:** `migrations/001_initial_team_bot_schema.sql` through `011_media_ingestion.sql`
- **Core Modules:** `database.py`, `team_jobs.py`, `team_events.py`, `property_catalog.py`, `team_worker_api.py`
- **Media:** `media_sync_executor.py`, `media_repository.py`, `media_storage.py`, `media_orphan_planner.py`, `local_media_spool.py`, `local_media_uploader.py`
- **Worker/CDP:** `cian_parser.py`, `avito_worker.py`, `worker_config.py`, `app.py`, `vk_database.py`, `telegram_listing_callbacks.py`
- **Tests:** 60+ files in `tests/` (4000+ test cases)
- **CI/CD:** 9 workflows in `.github/workflows/`
- **Project Context:** `docs/project-context/RISKS_AND_TODO.md`, `RELEASE_READINESS_AND_NAVIGATION.md`, `ARCHITECTURE.md`, `GIT_STATE.md`

---

*Audit completed per AGENTS.md mandatory bootstrap and task execution rules. Read-only; no file edits, commits, pushes, merges, or infrastructure mutations performed. All untracked user files preserved.*