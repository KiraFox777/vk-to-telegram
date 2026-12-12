# Архивный снимок: risks and TODO

> Сохранён без смысловой переработки из состояния PR #245 на 2026-12-11, до реорганизации документации. Содержимое может включать устаревшие SHA, CI, статусы и runtime-наблюдения. **Не использовать как текущий источник истины.** Для актуального состояния читать [корневой README](../../../README.md), [единый handoff](../README.md), [Git state](../GIT_STATE.md) и [риски](../RISKS_AND_TODO.md). Исторические утверждения имеют силу только на дату исходной записи.

---

## 2026-12-11 — current Cloud.ru Stage 3 and second-bot checkpoint

- Latest code-and-test SHA: `540030f152bbb265c9a86290f73e6d716e09b415`. Python CI **988 passed, 11 skipped, 38 subtests**, py_compile passed ([48843923312](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48843923312)); disposable PostgreSQL 16 migrations 001–011/media integration **2 passed** on preceding SHA `bd63ea32c808a25e6844f369d33dbd5b2bafe199` ([48840495067](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48840495067)). The latest change is code/tests/config-example only; no migration changed. Check live PR metadata for the exact current HEAD.
- Fixed Telegram media download redirect exposure: `getFile` and file-download GETs use `allow_redirects=False`, reject 3xx, and close response objects. Tests cover both redirect points and closure.
- Fixed staging bot identity observability: read-only `getMe` now requires `is_bot=true` plus username `KiraF_StagingBot` on both Frankfurt service IDs, without imposing that identity on production/Oregon. Fresh Render logs show acceptance was the observed webhook owner at 16:44 UTC; the static setter is now pinned to that exact service and URL, while test-FRA is denied. Legacy target/username overrides remain ignored; `STAGING_TELEGRAM_WEBHOOK_DIAGNOSTICS_ONLY=true` blocks all setter calls. No live webhook was changed.
- **Cloud.ru media lease correctness:** media queue lease expiry/reclaim, lease creation/renewal, owner checks and retry/defer scheduling now use `clock_timestamp()` rather than transaction-stable `NOW()`; regression coverage includes claim, renew, complete, retry and defer. This is code-level correctness only, not runtime acceptance.
- **Cloud.ru runtime blocker:** `app.py` now contains an optional embedded media executor path in the existing acceptance Web Service, but it is default-off (`MEDIA_SYNC_EXECUTOR_ENABLED`), not deployed, and not active. It starts only after staging bot identity verification, read-only `getWebhookInfo` confirms the exact acceptance URL, and exact service/DB/Cloud.ru preflight. The Frankfurt Free Web Service may sleep, so this is not a continuous-worker guarantee. Local staging Worker remains OFF; no Render Background Worker is permitted. Keep Stage 3 runtime status incomplete until credential rotation, exact DB/queue identity, migrations 010/011, Cloud.ru bucket/credentials and explicit owner approval to enable/deploy are complete.
- **Cloud.ru external prerequisites:** no private bucket or Cloud.ru credentials provisioned; no live Cloud.ru PUT/HEAD test. Staging Aiven credential disclosed in PR #205 remains compromised until rotation is confirmed. Exact shared DB/queue identity is unproven. Migrations 010/011 are not confirmed applied to staging. Do not connect with the exposed credential, read secret values, or run migrations.
- **Second bot wiring:** one app process reads one `TG_BOT_TOKEN` and one `TELEGRAM_WEBHOOK_SECRET`; the second bot must remain isolated in the intended Frankfurt service environment. Fresh read-only logs show acceptance `srv-dcc5cr6q1p3s738efk3g` running `gunicorn app:app`, verifying `@KiraF_StagingBot`, setting the webhook to its own host and reporting pending=0 at 16:44 UTC; it received SIGTERM at 17:10:15 UTC (cause not established). Test-FRA had no logs in the same window. Acceptance env exposes legacy webhook override variable names (names only; values not read), while current PR code ignores them and pins the setter to acceptance only. The read-only identity probe now covers both Frankfurt services, but does not resolve webhook ownership. Local staging team Worker now requires `TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID` to equal the acceptance service ID and `RENDER_SERVICE_URL` to match the static acceptance URL exactly; test-FRA, Oregon, missing ID and mismatch fail closed. `.env.staging.example` contains a placeholder; the user's local `.env` was not touched. The owner must still confirm/configure the pair before the local Worker is started. PR #245 is not deployed; code tests do not prove current env values, DB identity, or restart recovery.
- **No runtime actions performed:** no Worker started, no Render changes/deploy/restart, no secret or webhook changes, no DB/queue mutations/migrations, no Cloud.ru operations, no Telegram/VK sends, no production changes.
- **Owner approval required before runtime acceptance:** credential rotation and dependent secret updates; read-only proof of the staging DB/queue target; staging migration 010/011 preflight and separately authorized apply; private Cloud.ru bucket and credentials; a permitted executor scheduling/dispatch method without creating a Background Worker; second-bot service env/webhook verification; controlled end-to-end media and restart-recovery test.

---

## Historical checkpoint — 2026-12-11 before media redirect and bot identity fixes

- Snapshot at that earlier point: PR #245 was Draft/Open/unmerged and had 143 changed files; code-tested SHA was `14bbd4f6f3a8611e867645fabefc77773e19a655`. This paragraph is retained as history; the current branch HEAD, 144-file count and latest tested SHA are recorded in the current checkpoint at the top of this file.
- CI on latest validated HEAD: **967 passed, 11 skipped, 38 subtests; py_compile passed** (Python run [48826811337](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48826811337)). Disposable PostgreSQL 16 applied migrations 001–011 and media integration: **2 passed** on functional commit `36c3c7b67dd29af29242fee5c8e00c3767411510` (run [48825875218](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48825875218)). These are code checks, not staging acceptance. Latest code fix closes Cloud.ru PUT responses on success and failure; regression asserts successful response closure. Prior fixes in this checkpoint include largest-valid-VK-photo selection, local media API redirect protection, staging DSN redaction for acceptance/pool errors, and exception redaction in the manual read-only admin workflow. The workflow was not dispatched; the main-branch copy remains unchanged until approved merge/backport.
- PR #204's literal assertion was stale; its test intent is adapted to the current progress-aware attempt guard. PR #205's core atomic outbox/source-listing behavior, lease fencing, sender handoff and Cian recovery are represented in #245. Migration-on-start and configurable webhook-target overrides remain intentionally excluded; do not merge the diverged branch wholesale. PR #211 is docs-only; its current safety facts are selectively carried into this handoff.
- Stage 3 media from #172/#173 is integrated in #245. Local Worker graceful shutdown and spool high-water/free-space guards are implemented; default thresholds are 10 GiB total / 2 GiB free. No automatic spool deletion is implemented. Media flags remain disabled.
- **Security blocker:** PR #205 records that a staging Aiven DATABASE_URL credential was exposed in pytest output. Treat the affected credential as compromised until rotation is confirmed. New code now suppresses DSN-bearing driver errors in the acceptance fixture and staging pool logs, but this does not revoke the exposed credential. No rotation is recorded here; do not use it for staging work until the credential has been safely rotated and dependent secret stores updated.
- **Staging blockers:** Frankfurt Render Web Services are the active staging application environment; the local Worker on the user's PC is currently switched off. No Render Background Worker is expected for this topology. The remaining gates are proving webhook-owner/Worker API DB identity, rotating the exposed Aiven credential, and verifying isolated Chrome/CDP ownership before enabling the local staging Worker. Aiven staging and Render Free PostgreSQL are separate resources. Last known staging queue preflight was BLOCKED; do not start the local Worker until the gates are cleared.
- Aiven ledger 001–009 was last confirmed on 2026-12-09. Migrations 010/011 are not confirmed applied; treat as pending until a new read-only preflight. No staging migration, Render mutation, live Telegram/VK send, or Worker start occurred in this work.


### Render topology and runtime verification — live read-only snapshot 2026-12-11

- Render workspace: four Web Services, no `background_worker`; all four services have `autoDeploy=no`. No service, deploy, configuration, secret, webhook or database setting was changed.
- Production `vk-to-telegram-1` (`srv-d90ja4btqb8s73ft58a0`) is Free/Oregon on `production-hotfix-base-20261205`; latest live deploy `414f530b3d2a5925b7c7fab67efeebf0562d9d5e` (2026-12-09).
- Frankfurt `vk-to-telegram-test-fra` (`srv-dc7loojm8hqs738499bg`) is Free on `feature/postgres-foundation`; latest live deploy `0cb88aaae0e19ebd0974a5ab4914cac2f8cfe65d` (2026-12-07).
- Frankfurt `kiraf-add-object-acceptance-fra` (`srv-dcc5cr6q1p3s738efk3g`) is Free on `test/add-object-atomic-enqueue-recovery`; latest live deploy `b4d2f5c5aadee5f848afcc584c5b94575b6b26aa` (2026-12-09). Neither Frankfurt service runs the current PR #245 branch.
- Runtime logs explicitly queried for 2026-12-10 through 2026-12-11 16:45 UTC. On 2026-12-11, acceptance startup reported PostgreSQL probe `ok`, migrations `up_to_date=true`, Telegram bot identity matching the expected staging bot, successful `setWebhook`, and webhook info `configured=true`, `pending=0`, `last_error_message=[none]`. The test-FRA service separately reported DB pool checkout `ok` and PostgreSQL probe `ok`; its webhook-info log also pointed to the acceptance service host. These logs show the services could reach their configured DB at startup, but do not identify that DB as the intended Aiven instance or the Render Free PostgreSQL resource.
- Both Frankfurt instances later emitted clean Gunicorn `SIGTERM` shutdowns: test-FRA at 15:37 UTC and acceptance at 15:41 UTC, roughly 15 minutes after their respective starts. This is consistent with idle spin-down of Free Web Services; it is not evidence of a current application crash, but neither service is a continuously running Worker.
- Historical 2026-12-09 errors remain relevant: test-FRA had repeated pool connection timeouts; acceptance had `LISTING_CALLBACK_DB_CLAIM_FAILED action=add_db`, `/telegram` handler errors and one Gunicorn worker SIGKILL/OOM warning. The later successful startup probes do not erase those historical signals.
- Separate Render Free PostgreSQL `vk-to-telegram-staging-pg` (`dpg-dbvhmcou01pc73ds7000-a`) is in Oregon, status `available`, expiration 2026-12-19. Direct read-only MCP SQL inspection was blocked because its external IP allowlist is empty. The allowlist was not changed; therefore its schema/migration ledger and relationship to either Frankfurt app remain unverified.
- No secrets or environment-variable values were read. The exact DB identity used by the Telegram webhook owner remains unproven. Do not start a Worker or run migrations until the exposed Aiven credential is rotated and DB identity/CDP profile ownership are verified.


### Live residual PR comparison — 2026-12-11

- PR #204 is still open; its only residual file is `tests/test_property_catalog.py`. The five-line assertion on that branch uses an older SQL literal. The cumulative branch already has the adapted progress-aware assertion for `status='processing'`, `next_photo_index`, and `photo_count`; no separate runtime code change was identified in #204.
- PR #205 remains open on a diverged 119-commit / 26-file branch. File-by-file comparison confirms the cumulative branch has the atomic outbox/source-listing `sending` transition, lease fencing, sender claim handoff, repeat/edit publication behavior, conditional draft updates, Cian navigation recovery, exact Render service identity checks, migration 009 and expanded PostgreSQL acceptance coverage. A unique user-facing gap was fixed in #245: retry messages now respect the three-attempt budget and no-row enqueue failures are marked manual-review/no-auto-retry. Saved-draft repeat-add and outbox-managed no-stale-status-reread regressions were ported. Startup migrations and configurable webhook-target/diagnostics overrides remain intentionally excluded; `include_add=False` keyboard hiding and generic TEAM_AUTH_LOOKUP timing are UX/observability-only deltas not ported. Do not merge #205 wholesale. Aiven credential rotation remains unconfirmed; its historical 5-test acceptance pass is not current staging proof.

### PR #205 residual line-by-line reconciliation — 2026-12-11

- Rechecked focused PR #205 patches against #245 at `87e63bc568092cd06f7e4eb2c409ad0a62f8fb89`, including `app.py`, `team_ingress.py`, `avito_parser_playwright.py`, `worker_config.py`, `team_worker_api.py`, `telegram_listing_callbacks.py` and their regression suites.
- Cian manual challenge recovery in another tab and navigation-commit timeout handling are present in #245; current `tests/test_cian_page_ready.py` explicitly covers reload of the original tab after a challenge is solved elsewhere and continues polling after a navigation commit timeout. #245 also adds stronger sanitized document snapshots and main-frame response tracking.
- Acceptance-service identity mapping is present in #245: `worker_config.py` maps the exact acceptance Render service ID to its exact approved URL, and tests reject service/URL cross-pairing.
- PR #205 Telegram Avito duplicate-event protection is superseded by #245's broader durable Telegram event-key implementation: stable update IDs, chat-scoped fallback keys, duplicate suppression, claim-to-sending fencing, and retryable 503 for pre-enqueue failures. Current `tests/test_app_team_queue.py` covers these boundaries; #245's newer event handling also covers Youla/Cian/VK paths beyond #205's narrower Avito case.
- PR #205's saved-draft repeat-add intent is already represented by `test_saved_listing_add_runs_upsert_and_new_publication_intent`; the later #245 fix adds truthful outbox retry-state handling for exhausted/missing delivery rows. Outbox-managed sender and finish logic in #245 retains the durable outbox as the source of truth and avoids stale source-status rereads.
- PR #205's `include_add=False` keyboard change remains intentionally unported: #245 retains the explicit Add action after save because the supported workflow allows an intentional repeat publication; the repeat-add regression protects that behavior. This is a product/UX policy choice, not a missing reliability guarantee.
- PR #205's `TEAM_AUTH_LOOKUP_START/DONE` timing in `team_ingress.py` remains observability-only and is not required for correctness. #245 already records the outer Telegram authorization gate duration and has broader callback/queue timing; no sensitive identity values are needed for those logs.
- PR #205's migration-on-start flag and configurable webhook service/URL/bot overrides remain intentionally excluded. They expand runtime mutation/configuration surface and are not needed to preserve atomic outbox behavior; no migrations or webhook changes were performed.
- The only PR #205 unique document remains the stale 2026-12-07 Add Object checkpoint; it is retained as historical evidence only, not copied over current migration/credential state.
- Fresh CI for current HEAD `87e63bc568092cd06f7e4eb2c409ad0a62f8fb89`: Python tests **967 passed, 11 skipped, 38 subtests**, `py_compile` passed (run [48829651228](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48829651228)); disposable PostgreSQL 16 migration/media integration **2 passed** (run [48829651408](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48829651408)). These runs validate CI only, not Frankfurt staging/Aiven runtime.
- PR #211 remains an old docs-only Draft based on a stale `main` SHA and diverges from the current cumulative branch. Current safety/handoff facts are selectively carried into the maintained project-context docs; do not merge the old docs branch wholesale.


---

## 2026-12-11 — preserve legacy VK message-ID evidence

- Migration 009 intentionally does not backfill vk_sent_at from generic updated_at values. For legacy source listings whose vk_sent_at remains NULL, non-empty vk_message_ids are now treated as durable publication evidence in get_property_vk_publications(), claim_source_listing_vk_delivery(), claim_next_catalog_vk_delivery() and the source-relink guard.
- This closes the case where a historical sent source later enters error after an explicit repeat attempt: status alone is no longer the only duplicate signal. Same-source repeat remains allowed; a different source URL for the same property is blocked.
- Regression test covers vk_sent_at=NULL, vk_status=error, outbox error and non-empty vk_message_ids. CI HEAD 30fef771685f8cd3ef9911a0855595b0df578c10: 761 passed, 10 skipped, 38 subtests; py_compile passed (push 48790309858).

---

## 2026-12-11 — serialize source relinking against VK outbox

- create_or_update_property_from_draft() now locks the latest catalog_vk_outbox row before locking an existing source row when a target property link is requested, even when the callback does not request a new VK send. The outbox lock selects the latest intent deterministically.
- Relinking is rejected when an active/ambiguous outbox state exists (pending/processing/sending/unknown), when source vk_status is sent/partial/sending/unknown, or when vk_sent_at proves a historical publication. This avoids stale outbox.property_id and prevents moving a source listing after a confirmed VK post.
- Relinking remains allowed for unpublished terminal error/blocked records; same-property saves and same-source repeat publication remain available.
- Regression tests cover active outbox, historical timestamp and legacy sent status. CI HEAD b984cc783b7eddf8fde9d0f698f45c81b23a9564: 760 passed, 10 skipped, 38 subtests; py_compile passed (push 48789608548; PR 48789619624 and 48789616519 success).

---

## 2026-12-11 — Telegram webhook authorization timing diagnostics

- The auth gate now logs TELEGRAM_AUTH_START and TELEGRAM_AUTH_DONE duration_ms on success, and logs only exception type for authorization-unavailable errors. No token, user ID, or update payload is emitted.
- CI HEAD 29413f5c70205f6ce9eca0dacddf30322707e122: 757 passed, 10 skipped, 38 subtests; py_compile passed (push 48788163477; PR 48788172024 and 48788169068 success).

---

## 2026-12-11 — preserve VK duplicate protection after repeat failure

- Cross-source duplicate guards now consider source_listings.vk_sent_at IS NOT NULL in get_property_vk_publications(), claim_source_listing_vk_delivery() and claim_next_catalog_vk_delivery(). If a property was successfully published once, a later failed repeat on that source may set vk_status='error', but must not erase the historical publication fact and allow another source URL for the same property to create a duplicate VK post.
- Same-source explicit repeat publications remain allowed; this guard only blocks a different source listing linked to the same property.
- Regression SQL tests cover a historical publication whose current source/outbox statuses are error. CI HEAD 3a044903eddb7778994ee4b7181499a3e532d311: 757 passed, 10 skipped, 38 subtests; py_compile passed (push 48787775862; PR 48787788956 and 48787785518 success).

---

## 2026-12-11 — wall-clock lease fencing for webhook and Worker jobs

- team_jobs.py now uses clock_timestamp() for all lease_until creation, renewal, expiry and ownership predicates. team_events.py uses clock_timestamp() for received_at lease timestamps and expiry/ownership checks. This avoids transaction-start NOW() becoming stale while waiting on locks. property_catalog.py already used clock_timestamp() for its outbox leases.
- app.py warms PostgreSQL drivers on its synchronous startup import path before request dispatch. This imports modules only; no database connection or migration is opened.
- Tests assert the wall-clock SQL predicates. CI HEAD 61934fe10e406d59f4dc176fcd0ad282b9c94f6c: 757 passed, 10 skipped, 38 subtests; py_compile passed (push 48787162099; PR 48787175602 and 48787169687 success).

---

## 2026-12-11 — Cian external-tab challenge recovery and acceptance service identity

- Cian polling now observes other Cian tabs in the same CDP browser context. It records only tabs where a challenge marker was actually seen; after that tab becomes ready, it reloads the original listing once to reuse the browser session. No CAPTCHA solving/bypass is performed.
- Worker config now recognizes the Frankfurt acceptance Render service only when its exact service ID maps to the exact approved Render URL. Staging service ID/URL cross-pairing fails closed. No Render mutation or deployment occurred.
- Regression tests cover the external-tab reload and exact acceptance service identity. CI HEAD f3a44d7c383f4a676770f1ee83a1ab3ee16806d9: 756 passed, 10 skipped, 38 subtests; py_compile passed (push 48786260620; PR 48786271034 and 48786268490 success).

---

# Current risks and next steps — 2026-12-11

Каноническая контрольная точка и полный список release blockers находятся в [project-context README](README.md#актуальная-контрольная-точка-kiraf--2026-12-11-единый-handoff-для-следующей-сессии). Рабочая интеграционная ветка — `fix/telegram-legacy-callback-idempotency`, PR [#245](https://github.com/KiraFox777/vk-to-telegram/pull/245), Draft / unmerged. Сначала сверять live PR HEAD и CI. Не считать зелёный CI подтверждением staging/production readiness.

Этот файл ниже сохраняет детальный инженерный журнал рисков и устранённых проблем. Более старые runtime наблюдения необходимо трактовать с учётом дат и последующих уточнений.

## 2026-12-11 — Telegram redirect hardening

- app._telegram_post_state() and team_worker_api._telegram_post_state() now default to allow_redirects=False; a 3xx response is treated as unknown, suppressing automatic resend. A confirmed Bot API JSON rejection remains a rejection even when the HTTP status is 4xx/5xx.
- vk_database._telegram_send() defaults to redirects disabled for draft/callback messages.
- Regression coverage includes 307 in webhook and Worker send wrappers plus VK-draft helper defaults. All discovered Telegram API POST call sites in app.py, vk_workflow.py and vk_database.py now disable redirects, including callback acknowledgements and staging setWebhook. CI HEAD 7e4ed82efb0de04652e0abc457be526b4eb542ea: 754 passed, 10 skipped, 38 subtests; py_compile passed (push 48785258761; PR 48785268259 and 48785265468 success). A dedicated regression verifies that a 307 media response does not trigger a Telegram text fallback.
- Follow-up closed: all discovered direct Telegram API POST call sites in app.py, vk_workflow.py and vk_database.py were changed to allow_redirects=False. Durable listing delivery treats 3xx as unknown and suppresses text fallback. No remaining Telegram POST call sites were found in the additional production modules inspected.

---

## 2026-12-11 — VK outbox integration follow-up

- The cumulative integration branch now includes the critical PR #205 source/outbox atomic send transition: under the same live outbox lease, catalog_vk_outbox moves from processing to sending and its source_listings row moves from pending/error/sent to sending in one transaction. A source-state conflict rolls the outbox transition back.
- The Worker now passes its durable delivery ID/owner context into the VK sender. An outbox-managed send reuses the already acquired and fenced claim; it skips the legacy source-listing claim and the redundant property-publication precheck, which otherwise rejected a row already moved to sending. Regression tests assert both the worker metadata and no second claim.
- The staging Worker config expects the dedicated staging Cian user-data directory and CDP loopback port 9224. A prior browser audit associated 9224 with the primary profile in one test session and used 9231 as an isolated test profile; the current live process-to-profile mapping was not verified. Do not start the staging Worker until the CDP endpoint is confirmed to belong to the staging profile (or the configured port is corrected). No Chrome profile was opened, closed, redirected, or modified during this work.
- The catalog VK drainer now continues beyond one 12-step batch until the visible queue is idle and records a pending wake-up when a new schedule request arrives while busy. The local Worker polls the Render /catalog-vk/process-next endpoint in PostgreSQL queue mode; callback wake-ups and fallback web worker identities are unique per run, avoiding same-owner lease collisions across instances. Render has no separate background Worker resource in the inspected workspace. The staging local Worker with isolated browser profiles still needs a separate runtime confirmation.
- Catalog VK outbox recovery now treats a missing lease timestamp as expired: processing is reclaimable, while sending is quarantined as unknown. Notification rows in sending with a NULL lease are also quarantined as unknown; no uncertain external send is automatically repeated.
- The staging migration workflow is manual-only (no marker-file push trigger), requires the exact typed confirmation, validates the exact staging Aiven host/port/database/SSL mode, and can be dispatched from main after integration as well as the legacy foundation branch. No migration was applied during this work.
- Migration 009's source_listings.vk_sent_at is now used by the sender. A deliberate repeat within 24 hours edits the existing VK message(s) in place only when the text-part count is unchanged and photo preparation succeeded. If the count differs or photo restoration is partial, the existing post is left unchanged and the delivery is blocked for manual reconciliation. After 24 hours, a new publication is created and its timestamp/message IDs replace the previous current publication metadata. An uncertain edit is quarantined; it never falls back to a new send.
- If the previous VK publication state cannot be read, the sender fails closed before any external VK action. An edit does not reset vk_sent_at; a new send does.
- Added opt-in isolated PostgreSQL acceptance tests for NULL-lease recovery and rollback of a conflicting source-listing transition. They are skipped by ordinary CI unless a separately approved acceptance DB is provided; they were not run against the live staging database in this session.
- The PR #205 branch is not merged wholesale. Its remaining branch-only changes still require targeted reconciliation; this follow-up ports the relevant atomic transition and acceptance coverage, not the entire branch.
- CI on the current integration head must pass before these code changes can be treated as validated. No staging/production migration, DB write, Worker start, VK/Telegram send, deployment, or Render mutation was performed.

## 2026-12-10 — Durable Telegram owner-notification outbox

- New migration `010_catalog_vk_notification_outbox.sql` creates a separate notification queue linked one-to-one with each VK outbox delivery. It is an explicit migration; do not deploy the code until migration 010 has been applied to the intended production PostgreSQL database through the approved migration procedure.
- Normal VK finalization inserts the owner notice in the same PostgreSQL transaction as the lease-fenced outbox, source-listing, and persistent Telegram-draft status updates. Expired VK lease recovery inserts its notice in the same transaction as recovery status reconciliation. Unique `delivery_id` plus `ON CONFLICT DO NOTHING` makes enqueue idempotent.
- Notification sending has its own short lease and attempts counter. Only a confirmed Telegram Bot API `ok: true` is marked `sent`. An explicit Telegram HTTP 4xx response carrying Bot API `ok: false` is safe to retry with exponential delay, capped at five attempts. HTTP 5xx and redirects are ambiguous and become `unknown`. A connect timeout before HTTP connection can be retried. Read timeout, malformed response, redirect, lost acknowledgement, or expired notification lease becomes terminal `unknown`; it is never resent automatically because Telegram may already have accepted it.
- The notification-to-delivery foreign key uses `ON DELETE RESTRICT`, not cascade: a future retention/cleanup task cannot silently erase an unsent or ambiguous owner notice by deleting its VK delivery row. Any archival policy must explicitly account for notification state first.
- Lease-fenced source-status updates must preserve previously checkpointed `vk_message_ids` when a caller supplies no new IDs. Empty status-only writes now retain the durable IDs so an ambiguous sender failure cannot erase evidence needed for manual reconciliation.\n- Main VK outbox claim now serializes claims per `property_id` with a transaction-scoped advisory lock and checks other source listings plus their outbox states (`processing`, `sending`, `sent`, `partial`, `unknown`). A duplicate/unresolved publication blocks the newly claimed delivery atomically, synchronizes its source listing and Telegram draft, and enqueues an owner notice. This closes the gap where distinct source URLs linked to one property could both be published by the main Worker. Regression test: `test_claim_next_catalog_vk_delivery_blocks_existing_publication_for_same_property`.
- The catalog-save transaction also links the persistent Telegram draft to the newly enqueued VK delivery. The callback must not write its initially observed `pending` status a second time: a polling Worker can finalize the delivery between transaction commit and callback completion. That stale-write race is covered by `test_catalog_add_does_not_overwrite_atomic_vk_delivery_status`.\n- Notification retries and terminal states are isolated from VK delivery state. A notification failure cannot enqueue or repeat a VK publication. Stale notification workers are lease-fenced.
- Worker processes one notification step before claiming another VK delivery and immediately attempts the notice after a successful durable VK finalization. Pending retryable notices are picked up on subsequent Worker steps; a missing Telegram token leaves them pending.
- Regression coverage checks transactional enqueue, idempotency, lease fencing, confirmed success, explicit rejection retry, ambiguous outcomes, and recovery enqueue. No live Telegram/VK delivery, database/queue writes, webhook changes, or Render operations.
- Catalog-to-draft atomicity: `create_or_update_property_from_draft()` now links `listing_drafts` identifiers and initial VK state in the same PostgreSQL transaction as catalog persistence/outbox enqueue. A missing or mismatched draft aborts the catalog transaction; the callback no longer performs a second post-commit link write.
- Notification HTTP requests explicitly disable redirect following. A 3xx response therefore remains visible to the notifier and is recorded as `unknown` rather than silently following a redirect and potentially misclassifying the remote outcome.
- **Operational prerequisite:** migration 010 must be applied before this branch is deployed. The migration has not been run, and no deployment or runtime operation is authorized/performed. Existing PR #222 remains a parent Draft PR and must be considered when integrating this stacked branch.
---

- Stacked-branch integration blocker (2026-12-10): PR #227 (`fix/staging-driver-warmup-stacked-227`) is based on an older PR #225 parent commit `b87ac707`; comparing current PR #225 head `6a961bc6` with #227 reports `diverged` (11 commits ahead, 22 behind) and GitHub reports #227 `mergeable=false`. PR #228 is stacked on #227 and must be treated as transitively stale. Do not merge either child PR until their changes are deliberately rebased/reapplied onto the current parent and both CI workflows pass. No force-push or branch rewrite was performed.

## 2026-12-10 — актуальные rollout blockers

- PR #208 → #209 → #210 остаются открытыми Draft; кодовый CI для bounded Worker claim/API backoff завершился success (run [48444913284](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48444913284)). Последующий HEAD содержит только документационные обновления; отдельный CI для него был запущен.
- CIAN: удалён глобальный заголовок, вызвавший подтверждённую CORS preflight ошибку; захватывается реальный main-document response после ручного Chrome refresh. Первоначальный ServicePipe challenge/blank page всё ещё не имеет доказанной первопричины.
- Worker: heartbeat retry и idempotent claim добавлены в PR #210. Новый backoff уменьшает частоту повторных claim после ошибок API, но не устраняет доказанную отдельно проблему Aiven PostgreSQL pool/connect timeout.
- Последний read-only staging preflight: Aiven DB подключается; queue: 41 `done`, 1 просроченная `processing`, queue gate BLOCKED. Не подтверждены остановка владельца `local-listing-worker-staging-42ce820cd4be` и исход Telegram-доставки. Не сбрасывать запись и не запускать Worker до сверки.
- Не доказано, что webhook-owner и Frankfurt Worker API смотрят в один и тот же Aiven database. Последний аудит также обнаружил два локальных MAIN Worker процесса и недоступный CDP 9224; перед E2E нужны read-only подтверждения актуального процесса, DB identity и CDP endpoint.
- Второй staging Telegram bot и Frankfurt staging services уже существуют; старый пункт ниже о том, что второй бот ещё не создан, исторический и более не является актуальным blocker.
- Запрещены merge/deploy/runtime mutations, queue/DB writes, webhook changes и внешняя доставка без отдельного согласования.

Подробные доказательства: [Task 015](../agent-tasks/reports/015-cian-cdp-live-tests-and-cors-header-2026-12-10.md), [Task 016](../agent-tasks/reports/016-render-staging-runtime-audit-2026-12-10.md), [Task 017](../agent-tasks/reports/017-worker-lease-retry-and-cian-stability-2026-12-10.md).

---

## 2026-12-10 — Cian initial challenge remains under investigation

- Confirmed: page-wide `Upgrade-Insecure-Requests: 1` caused a Cian telemetry CORS preflight rejection; removed in PR #209 and covered by a focused regression assertion.
- Not confirmed: the root cause of initial blank documents / ServicePipe challenge failures. The Chromium feature flag did not consistently prevent them; after manual browser refresh and user CAPTCHA resolution, listing fetches succeeded quickly.
- Keep CAPTCHA manual and keep production Chrome/Worker/Render/database untouched. Do not treat the header fix as a complete challenge fix.
- Full evidence and remaining diagnostic steps: [Task 015 — Cian live diagnostics and CORS header](../agent-tasks/reports/015-cian-cdp-live-tests-and-cors-header-2026-12-10.md).

---

## 2026-11-30 — актуальное сетевое правило Avito/Cian

VPN всегда должен оставаться включённым при проверках Avito и Cian. Это правило имеет приоритет над любыми более старыми историческими инструкциями ниже. Реальные E2E — только в отдельно согласованное окно; CAPTCHA решается вручную, обход антибот-защиты не автоматизируется.

---

## Историческая запись 2026-11-20 — план изолированного staging на втором Telegram-боте (реализован позднее)

- На дату 2026-11-20 существовал **один Telegram-бот**, обслуживавший прежние функции через `vk-to-telegram-1`. Это историческое состояние; второй staging bot `@KiraF_StagingBot` был создан позднее, см. актуальный checkpoint в начале этого файла.
- Согласован безопасный план: создать **второго Telegram-бота** (итого два), использовать существующий `vk-to-telegram-test` и существующую staging Aiven `defaultdb`. Не создавать третий бот, новый Render service или новую БД.
- `vk-to-telegram-1`, его текущий бот/webhook, env и прежняя функциональность остаются нетронутыми. Не перенаправлять основной webhook на staging.
- Для тестового бота нужны отдельные bot token и `TELEGRAM_WEBHOOK_SECRET`; Telegram user ID администратора не меняется. Не копировать production token/secret в staging.
- Отдельный локальный Worker staging profile/config обязателен к проектированию; точные env vars, URL/secret и фактическая зависимость Worker от Telegram credentials должны быть сначала проверены в коде. Существующий production launcher/config не переписывать. Для Cian не использовать защищённый production Chrome profile; предусмотреть отдельный профиль.
- **Исторический стоп-пункт на 2026-11-20:** второй бот ещё не был создан; это больше не текущее состояние. Текущие блокеры — live verification отдельной Frankfurt service env/webhook/DB wiring и разрешённый runtime E2E; см. актуальный checkpoint в начале файла. Никаких Render env/webhook mutations, deploy, DB writes/migrations, включения flags, запуска Worker или реальных парсеров без отдельного явного согласования.
- Порядок: архитектурный/config audit → staging Worker isolation design → создание второго бота пользователем через BotFather → настройка только тестового Render service → mock/readiness → отдельно согласованные staging E2E → план переноса с rollback на `vk-to-telegram-1`.

---

## 2026-11-20 — rollout blocker: Telegram webhook origin authentication

- **BLOCKER:** Before the webhook-secret guard, `/telegram` trusted the sender ID from request JSON and did not verify Telegram's `X-Telegram-Bot-Api-Secret-Token`. This could allow forged updates to impersonate an allowlisted Telegram account if the public endpoint is reachable.
- Fix prepared in PR [#115](https://github.com/KiraFox777/vk-to-telegram/pull/115): validate `TELEGRAM_WEBHOOK_SECRET` (Telegram's 1–256 character allowlist), constant-time header comparison, reject missing/wrong header, and fail closed if team auth/queue is enabled without a valid configured secret. Final tested HEAD `b5aa42a02aeec74c8c310d7b5342191d75b3472f`; CI [#44653076054](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44653076054) and [#44653080023](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44653080023) passed: 291 tests + 20 subtests and py_compile. Do not enable flags until PR is merged, a dedicated staging Render service and separate staging Telegram bot are confirmed, and that bot's `setWebhook.secret_token` matches the staging Render secret. Never repoint the production bot to staging.
- When no webhook secret is configured and both team flags are off, legacy behavior remains unchanged. If the secret is configured, all Telegram webhook requests must carry it.
- No secret value is stored in source or docs. No Telegram API call, Render config change, deploy, staging DB write, migration, parser, Chrome or Worker loop was performed.
- Official reference: https://core.telegram.org/bots/api#setwebhook
- Full review and rollout gates: [TEAM_BOT_STAGING_READINESS_REVIEW_2026-11-20.md](TEAM_BOT_STAGING_READINESS_REVIEW_2026-11-20.md).

---

## 2026-11-20 — актуальный результат строгого read-only аудита staging Aiven

- Строгий аудит [workflow run #44650719051](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44650719051) прошёл на `main` SHA `a93c4c6de166a20ef6263e92941a2673a256922d`; target guard и подключение к staging Aiven `defaultdb` успешны, транзакция `READ ONLY`.
- Проверены 8 таблиц / 60 колонок, 68 constraints, 20 indexes; отсутствующие или mismatched обязательные constraints/indexes: 0; migration ledger: 2, pending/unknown: 0, checksum mismatch: 0. Checker завершился `PASS: staging schema matches the repository contract`.
- Предыдущий запуск [#44649654963](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44649654963) завершился до DB connection из-за standalone Python import path. Исправление вошло через PR [#113](https://github.com/KiraFox777/vk-to-telegram/pull/113), merge SHA `a93c4c6de166a20ef6263e92941a2673a256922d`; CI [#44649920955](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44649920955) passed. Секреты Aiven не менялись.
- Известное ограничение: CHECK/index definitions сравниваются по нормализованным semantic fragments, не по полному PostgreSQL SQL AST; полная Boolean equivalence не доказана.
- Отчёт: [STRICT_STAGING_AIVEN_SCHEMA_AUDIT_2026-11-20.md](STRICT_STAGING_AIVEN_SCHEMA_AUDIT_2026-11-20.md). Документальная синхронизация PR [#114](https://github.com/KiraFox777/vk-to-telegram/pull/114); финальный PR head `ca5d95c77c32dff51d3364b9905fd4bb48a38586`, CI success: [#44651464697](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44651464697), [#44651470723](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44651470723). PR #114 merged; merge SHA `e0b1641f86e55ef50ffd04dbaf6a36522ea005d4`.
- Аудит не менял схему или данные: DDL/DML/migrations не выполнялись. Production DB, Render, парсеры, Chrome, Worker loop, реальные Telegram/VK API и wall posts не затрагивались.
- **Следующий безопасный этап:** устранить Telegram webhook-origin blocker через PR #115, затем отдельно согласовать конфигурацию `TELEGRAM_WEBHOOK_SECRET` в Render и Telegram `setWebhook.secret_token` и провести approved staging verification. Queue/auth flags не включать до прохождения этих gates.
- VPN для Avito/Cian должен оставаться включённым.

---


# Актуальное состояние после staging Aiven integration — 2026-11-20

- `main` HEAD: `63e9e8bff509c853ed9226d4dda9875295dea40b` (PR #110 merged).
- Staging integration workflow [#44645933286](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44645933286): оба jobs success; target guard и PostgreSQL connectivity прошли.
- Реальные staging PostgreSQL tests: **10 passed** — job lifecycle 4, incoming-event fencing 3, Python heartbeat 1, Flask webhook 2 (Telegram/VK внешние эффекты stubbed).
- Tests использовали transaction rollback или explicit cleanup; workflow не запускал migrations. Это не live external delivery и не production verification.
- `TEAM_BOT_QUEUE_ENABLED` и `TEAM_BOT_AUTH_ENABLED` остаются выключенными; не включать без отдельного решения после полного staging review.
- Не выполнялись Render deploy, production DB операции, live Telegram/VK API, парсеры, Chrome или Worker loop.
- Публичный VK wall-post dedup переведён на durable `incoming_events` в Draft PR #242; до merge/deploy production всё ещё использует текущую версию с process-local `PROCESSED_POSTS` / `UNCERTAIN_POSTS`.
- Следующий приоритет: разобрать staging результаты и проверить схему/миграции read-only; затем отдельно согласовать дальнейшую staging rollout-последовательность. Flags не включать автоматически.
- VPN для Avito/Cian всегда оставлять включённым.
- Полный отчёт: [STAGING_AIVEN_INTEGRATION_2026-11-20.md](STAGING_AIVEN_INTEGRATION_2026-11-20.md).
---

# Актуальное дополнение — 2026-11-20: интеграционная ветка PR #108

- Integration branch HEAD на момент проверки: ce0e591f694564a381ff046298a39da9da41a9da; base main SHA 980e07fceb0a522202394a6719e122a40a41d4d5.
- Draft PR #108: mergeable=true; 265 commits, 66 files, +9,405 / -283.
- CI #985 success: pytest + py_compile. Privacy regression test также прошёл в CI #961.
- Относительно feature изменены только 9 путей; уникальный main-only staging initial-admin bootstrap workflow сохранён.
- Удалено логирование полного Telegram webhook payload; regression test проверяет отсутствие message text, update_id и sender ID в логах.
- Следующий этап — завершить review PR #108. Не сливать в main без отдельного подтверждения.
- Миграции, staging workflow dispatch, Render deploy, live parsers/Chrome/Worker loop и реальные Telegram/VK API не запускались. TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED выключены.
- VPN для Avito/Cian должен оставаться включённым.
- Подробный отчёт: [MAIN_INTEGRATION_READINESS_2026-11-20.md](MAIN_INTEGRATION_READINESS_2026-11-20.md).

---

# Актуальное дополнение — 2026-11-20: интеграционная ветка PR #108

- Integration branch HEAD: f00ec4922d3fdb48086ce6e0aaa321701a94cd1d; base main SHA 980e07fceb0a522202394a6719e122a40a41d4d5.
- Draft PR #108: mergeable=true; 260 commits, 66 files, +9,389 / -283.
- CI #978 success: pytest + py_compile на текущем HEAD. Privacy regression test также прошёл в CI #961.
- Относительно feature изменены только 9 путей; уникальный main-only staging initial-admin bootstrap workflow сохранён.
- Удалено логирование полного Telegram webhook payload; regression test проверяет отсутствие message text, update_id и sender ID в логах.
- Следующий этап — завершить review PR #108. Не сливать в main без отдельного подтверждения.
- Миграции, staging workflow dispatch, Render deploy, live parsers/Chrome/Worker loop и реальные Telegram/VK API не запускались. TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED выключены.
- VPN для Avito/Cian должен оставаться включённым.
- Подробный отчёт: [MAIN_INTEGRATION_READINESS_2026-11-20.md](MAIN_INTEGRATION_READINESS_2026-11-20.md).

---

# Актуальное дополнение — 2026-11-20: интеграционная ветка PR #108

- Integration branch HEAD: 06af29346fa42784e88303b6379f5445d274a32d; base main SHA 980e07fceb0a522202394a6719e122a40a41d4d5.
- Draft PR #108: mergeable=true; 255 commits, 66 files, +9,378 / -283.
- CI #970 success: pytest + py_compile на текущем HEAD. Privacy regression test также прошёл в CI #961.
- Уникальный main-only staging initial-admin bootstrap workflow сохранён; PR #35 остаётся Draft/mergeable=false.
- Удалено логирование полного Telegram webhook payload; regression test проверяет отсутствие message text, update_id и sender ID в логах.
- Следующий этап — завершить review PR #108. Не сливать в main без отдельного подтверждения.
- Миграции, staging workflow dispatch, Render deploy, live parsers/Chrome/Worker loop и реальные Telegram/VK API не запускались. TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED выключены.
- VPN для Avito/Cian должен оставаться включённым.
- Подробный отчёт: [MAIN_INTEGRATION_READINESS_2026-11-20.md](MAIN_INTEGRATION_READINESS_2026-11-20.md).

---

# Актуальное дополнение — 2026-11-20: интеграционная ветка PR #108

- Подготовлена integration/main-preserving-20261120 от main SHA 980e07fceb0a522202394a6719e122a40a41d4d5.
- Merge commit имеет двух родителей: main и feature/postgres-foundation. Уникальный main-only staging bootstrap workflow сохранён.
- Draft PR #108: mergeable=true; CI #952 success (pytest + py_compile). Это не live staging, DB, API или production verification.
- PR #35 остаётся Draft/mergeable=false и не является кандидатом на merge.
- В app.py удалено логирование полного Telegram webhook JSON и устранён дублирующий helper _is_youla_host.
- Следующий этап — review PR #108; main не менять и не сливать без отдельного подтверждения.
- Миграции, staging workflow dispatch, Render deploy, live parsers/Chrome/Worker loop и реальные Telegram/VK API не запускались. TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED выключены.
- VPN для Avito/Cian должен оставаться включённым.
- Подробный отчёт: [MAIN_INTEGRATION_READINESS_2026-11-20.md](MAIN_INTEGRATION_READINESS_2026-11-20.md).

---

# Исторические контрольные точки подготовки PR #108 (устарели; текущий статус указан выше)

> Разделы ниже сохранены для истории промежуточной работы. При расхождении использовать актуальный верхний блок и PR #108.

# Актуальное дополнение — 2026-11-20: интеграция feature → main

- PR #107 слит в feature/postgres-foundation; merge commit 9218c8f54baf09e0e340a3ceffc23072b0a61488; актуальный feature HEAD после документационных обновлений e536066f4d4b791707fe3c2fe0cb7079b6c5569e.
- Сравнение main и feature: 235 commits ahead / 52 behind, 77 changed files, merge base fe2cdb9b8991ed04965bd6ccac73cd6db5ff27e2.
- PR #35 остаётся Draft, mergeable=false. Это блокер для слияния: требуется конкретный conflict report и ручное разрешение конфликтов с сохранением поведения обеих веток.
- Следующий приоритет — безопасный GitHub-only integration review и mock CI. Не менять main и не сливать PR #35 до отдельного подтверждения.
- Не запускать staging workflows, миграции, Render deploy, live parsers/Chrome/Worker loop, реальные Telegram/VK API. TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED выключены.
- VPN для Avito/Cian должен оставаться включённым.
- Подробный план: [MAIN_INTEGRATION_READINESS_2026-11-20.md](MAIN_INTEGRATION_READINESS_2026-11-20.md).

---

# Актуальное дополнение — 19.11.2026

**Главная текущая задача — heartbeat/fencing входящих Telegram/VK событий**, а не E2E Avito/Cian. Перед следующей работой обязательно открыть [PROJECT_STATUS_2026-11-19.md](PROJECT_STATUS_2026-11-19.md): там указаны актуальные ветки, PR, staging schema и последовательность rollout.

- PR #35 остаётся OPEN/DRAFT и не слит в main.
- PR #39 и #40 слиты только в `feature/postgres-foundation`; это не означает, что PostgreSQL app code находится в main.
- PR #37, #38 и #41 слиты в main; они касаются тестовых ожиданий и guarded GitHub Actions workflows.
- Staging Aiven содержит миграцию 001; миграция 002 для incoming event claim tokens ещё не применялась.
- Ветка `fix/incoming-event-heartbeat` содержит код heartbeat/token fencing, migration 002, unit/static tests и документацию. CI для PR #42 успешно завершился: 204 passed, 20 subtests passed; py_compile прошёл. Live staging tests для incoming_events ещё не выполнялись.
- Не запускать migration 002, не включать feature flags, не деплоить и не запускать реальные парсеры до отдельных согласований.
- До применения migration 002 новый `team_events.py` нельзя включать на окружении, где нет `incoming_events.claim_token`.

---

# Риски, известные ограничения и следующие шаги

Дата актуализации: **2026-11-17**.

## Текущая точка

- После миграции локальная папка и GitHub `main` были синхронизированы на `7482585ecebcf901d05e243ee283d887b2756bcd`. Затем документация обновлена напрямую в GitHub отдельными commits, поэтому локальный clone нужно fast-forward обновить до следующей разработки.
- Новая локальная папка: `D:\БОТ\GITgabClone\vk-to-telegram-main`; ветка `main`, последнее подтверждённое рабочее дерево чистое.
- Старый каталог `D:\БОТ\GITgabClone\vk-to-telegram` оставлен резервной копией.
- В GitHub опубликованы desktop panel, local server, Throne CLI files/specs, start/stop BAT-файлы, обновлённый .gitignore и fallback телефона собственника в VK database editor.
- EXE `dist_migration\VKTelegramPanel\VKTelegramPanel.exe` собран и проверен; GUI запускает локальный сервер и Worker.
- Новое Python-окружение: Python 3.14.6; `pip check` без ошибок; тесты: **56 passed, 20 subtests passed**.
- Render после commit 7482585 отдельно не развёртывался. Последний документально подтверждённый deploy — commit 59df5d5; перед будущим deploy проверить auto-deploy и согласовать действие с пользователем.
- Avito Chrome startup: один неудачный запуск с `about:blank`, затем две успешные проверки; парсер и профиль не менялись. Пока считать единичным transient startup/navigation issue.

## Актуальное наблюдение Cian / ServicePipe (2026-11-14—2026-11-17)

- В отдельных попытках Cian выдавал challenge ServicePipe; в Chrome наблюдались ошибки CORS preflight/`net::ERR_FAILED` для challenge-ресурсов, а Playwright получал пустую страницу.
- Отдельно Worker завершился с `ECONNREFUSED 127.0.0.1:9223`. Это означает, что CDP listener не был доступен на localhost; ошибка возникает до загрузки Cian и не должна трактоваться как блокировка сайта.
- В обычном Chrome главная страница Cian открылась, а одна конкретная карточка после challenge показала 404. Общая недоступность Cian не доказана.
- `servicepipe-solver` 0.1.0 обнаружен в локальном venv, но лог приложения одновременно сообщал `servicepipe_solver_not_installed`; причина расхождения не установлена. Solver не запускать и не использовать для обхода антибот-защиты.
- Пользователь подтвердил, что Avito в итоге работает; прежняя тревога была ложной. Не считать Avito сломанным без новых воспроизводимых данных.
- Полная хронология, ограничения выводов и безопасные read-only шаги: [CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md](CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md).

## Приоритетные следующие шаги

1. Проверить полный сценарий Avito через новую desktop-инфраструктуру: ссылка → worker → Chrome → поля объявления → фотографии → Telegram → VK actions. Перед реальным Avito/Cian тестом VPN должен оставаться включённым; запускать проверку только в отдельно согласованное тестовое окно.
2. Проверить полный сценарий Cian в той же инфраструктуре, включая фото и корректное определение студии.
3. Проверить Youla, убедившись, что миграция и запуск панели не затронули существующий Youla handler/parser.
4. Отдельно проверить обе VK-панели: подготовка/редактирование поста на стену и добавление объявления в VK database. Не публиковать пост на стене без отдельного явного подтверждения.
5. Проверить порядок и количество фото, особенно различие между найденными URL, загруженными файлами и фактически отправленными фото.
6. Если Chrome снова не откроет карточку, сохранить полный лог конкретной попытки и проверить startup/navigation/profile; не менять парсер по одному случайному сбою.
7. Не тратить время на Qt stop warning (ProcessError.Crashed / 62097), пока остановка реально работает и не мешает процессу.
8. После дальнейших изменений обновлять CHANGELOG и session handoff; README/GIT_STATE/LOCAL_SETUP обновлять при изменении контрольной точки или локальной архитектуры.

## Архитектурные риски

### In-memory queue
- Queue хранится в памяти Render процесса; рестарт Render может очистить незавершённые jobs.
- Worker crash после claim может оставить job в processing.
- Не внедрять Redis/DB/retry без отдельного проекта и решения пользователя.

### Неоднозначная внешняя доставка
- При timeout неизвестно, принял ли Telegram запрос.
- Не снимать sending reservation автоматически при неоднозначном timeout: это может привести к дублю.
- Диагностировать конкретный job и внешний результат до ручного повтора.

### Chrome profile / CAPTCHA
- Для Avito используется `D:\БОТ\AvitoParserProfile`; отдельный профиль Cian `D:\БОТ\CianParserProfile` уже добавлен в `main` через PR #33. Постоянный CDP lifecycle Cian ещё требует отдельной реализации и проверки.
- Не запускать второй worker с тем же профилем.
- CAPTCHA решать только вручную; автоматический обход запрещён.
- VPN должен оставаться включённым при любых проверках Avito и Cian; старое указание отключать VPN устарело и не применяется.

### Парсинг
- Сайт может менять HTML/JSON-LD и названия полей.
- Наличие HTTP 200 не гарантирует карточку объявления.
- Найденные image URLs и успешно скачанные/отправленные фото — разные счётчики.
- Cian studio/room normalization пока требует проверки.

### VK workflows
- Две панели независимы; ошибка одной не должна скрывать другую.
- Отправка данных в VK database workflow не означает публикацию поста на стене.
- Не включать автоматическую публикацию.

## Безопасность

- Не выводить .env, токены, LOCAL_SERVER_SECRET, VK/TG credentials.
- Не делать массовый staging, reset/clean, force push или удаление backups.
- Не запускать два worker на одном Chrome profile.
- Не менять Youla в рамках Avito/Cian задач.
- Не делать production deploy без явного разрешения пользователя.

## Актуальное дополнение — 19.11.2026, после PR #43

- PR #43 слит в `feature/postgres-foundation` (commit `57c917173417a464c7edc0082c1246da743671af`).
- Staging run #44417202569: 6/6 tests passed. Два incoming-event fencing теста проверяют SQL-предикаты на реальной staging schema с rollback; это не проверка Python thread timing.
- Миграции 001 и 002 применены только к staging Aiven. Production DB, Render и production code не менялись.
- Unit tests Python heartbeat loop и thread startup слиты через PR #47 в `feature/postgres-foundation` (commit `690d72cbd71dba3b1b54313e1f7d404d9d1dda5e`); CI run #44417830149: 208 passed, 20 subtests passed, py_compile success.
- Тесты используют fake Thread и не проверяют реальное 60-секундное wall-clock timing. Следующий шаг — дополнительный review race conditions и проектирование интеграционной проверки длительного claim. Не запускать live handlers, парсеры, внешнюю доставку или deploy в рамках этих тестов.
- Актуальная контрольная точка: [PROJECT_STATUS_2026-11-19_CURRENT.md](PROJECT_STATUS_2026-11-19_CURRENT.md).

## Дополнение — 19.11.2026: heartbeat cleanup

- Локальное состояние claim теперь очищается сразу, если renew подтверждает потерю владения или finish обновил 0 строк; ошибка старта daemon thread также очищает local state.
- CI run #44418266239 успешен: 212 passed, 20 subtests passed; включает тест настоящего Python thread с mocked renew и ускоренным интервалом.
- Ограничение: это не проверка PostgreSQL under load и не измерение реального 60-second cadence. Следующий этап — изолированный staging-only test длительной обработки/renew без реальных парсеров и внешней доставки.

## Актуальное дополнение — staging Python heartbeat

- PR #49 и #50 слиты в `feature/postgres-foundation`; CI feature branch после PR #50 успешен: 212 passed, 20 subtests passed, py_compile success.
- Подготовлен `tests/staging_incoming_event_heartbeat.py`, который использует реальные Python event claim/heartbeat functions и staging PostgreSQL. Он создаёт уникальную строку и удаляет её в `finally`; если workflow будет принудительно прерван до cleanup, одна строка с UUID может остаться.
- Staging test ещё не запускался. Следующий шаг: вручную dispatch `Staging PostgreSQL integration tests` на `test/staging-python-heartbeat` с точным confirmation `RUN_STAGING_POSTGRES_INTEGRATION_TESTS`, затем проверить jobs/logs и убедиться, что test завершился с 1 passed.
- Production, Render, parsers и external messaging не включать.

## Обновление — 19.11.2026: staging Python heartbeat подтверждён

- Workflow #44418962564 успешно завершён: staging Aiven target guard и DB connection OK; базовые PostgreSQL tests 4/4, fencing SQL tests 2/2, реальный Python heartbeat PostgreSQL test 1/1 (6.71s).
- Подтверждено обновление claim heartbeat реальным Python daemon thread против staging PostgreSQL, защита от stale takeover и успешное завершение.
- Ограничение остаётся: короткий тестовый интервал, без длительного нагрузочного теста и без проверки live application rollout/60-second cadence под нагрузкой.
- Следующий шаг: спланировать отдельный staging app integration test без парсеров и внешней доставки; production/Render/live messaging не включать.


## Дополнение — staging Render preflight (19.11.2026)

- Staging service `vk-to-telegram-test` read-only проверен: branch `feature/postgres-foundation`, Auto Deploy OFF, Free Oregon, Start Command прежний `gunicorn app:app --timeout 240`; live deploy пока на старом commit `8a7f9a7c734a31d4955f9a4907691acca8656430`.
- Error logs на момент проверки пусты. HTTP readiness не подтверждена; health check path не настроен. Наличие/значение `DATABASE_URL` не проверялось, секреты не читались.
- До staging deploy обязательно подтвердить, что `DATABASE_URL` в test service указывает только на Aiven staging `defaultdb`, что схема 001/002 актуальна, и что test service не содержит production credentials. Не запускать миграции из приложения: `database.py` явно не мигрирует автоматически.
- Auto Deploy выключен, поэтому Git push сам по себе не обновляет сервис. Следующий deploy должен быть отдельным ручным deploy точного feature commit после review diff и отдельного подтверждения пользователя. Production service не трогать.
- Не включать реальные webhook deliveries, парсеры или Telegram/VK отправку в smoke test; использовать только read-only readiness check либо отдельный безопасный тестовый путь с заглушенными внешними эффектами.


## 2026-11-30 — подготовка изоляции второго бота

- PR #117 слит в main (merge SHA 257fe128673ebaf2630f15360bd476cf0886ef56); CI #46419425803 завершился PASS: 307 tests + 22 subtests, compile passed. Кодовый staging Worker launcher и fail-closed env selection теперь присутствуют в main. Инфраструктурные настройки не менялись.
- На момент записи эта строка описывала старое состояние до PR #119; актуальный статус branch sync см. в контрольной точке 2026-11-30 ниже.
- Read-only Render metadata не раскрывает имена/значения env; нельзя подтвердить, что DATABASE_URL тестового сервиса указывает на Aiven staging, и нельзя подтвердить, что в сервисе отсутствует production bot token. Не выводить/не запрашивать секретные значения.
- Staging Aiven schema audit #44650719051 и integration run #44645933286 относятся к GitHub Actions staging secrets, не доказывают DB target текущего Render test service.
- PR #79 остаётся открытым Draft и обновляет отдельную ветку test/staging-main-integration-20261119, а не Render target branch feature/postgres-foundation. PR #98 содержит отдельные результаты Cian runtime; сохранить и сверить его уникальные документы, не закрывать/сливать вслепую.
- Следующий инфраструктурный gate: привести только vk-to-telegram-test к reviewed main SHA; подтвердить staging Aiven target и безопасное отсутствие production credentials; настроить второй bot token/webhook secret; выставить staging WORKER_VK_ACTIONS_ENABLED=false; включать auth/queue только в согласованном E2E окне. Production vk-to-telegram-1 не трогать.


## Контрольная точка 2026-11-30 — staging branch синхронизирована с main

- PR #119 успешно слит в feature/postgres-foundation; merge commit 2f83177f9328c0c35cf3aa9a585e15a11ce4f434.
- GitHub compare: main c59103320f330ba09644adf0095a30b4a0d571b0 vs feature/postgres-foundation: ahead 1 / behind 0, changed files 0. Единственный дополнительный commit — merge commit PR #119; дерево исходников совпадает с main.
- Render vk-to-telegram-test уже отслеживает feature/postgres-foundation; Auto Deploy OFF. Поэтому push/merge ветки не вызвал deploy.
- Последний live deploy остаётся d06ef5e822c1b8a4b915c64fde4c42b93812cd17 от 2026-11-19. Сервис не перезапускался и всё ещё работает на прежнем артефакте.
- Открытые PR #98, #64, #63, #62, #60, #59 и #58, использующие feature/postgres-foundation как base, сохранены; часть теперь имеет mergeable=false. Их head branches и commits не удалялись. PR #98 не сливать вслепую: в нём устаревшие утверждения о Cian launcher; полезные Task 014 runtime findings уже отражены в main docs.
- Следующий gate: безопасно подтвердить Render DATABASE_URL target (Aiven staging defaultdb) и отсутствие production Telegram credentials на test service; настроить только staging flags/secrets, затем создать/подключить второй Telegram-бот. До этого не запускать deploy, webhook mutation, migrations, Worker или реальные парсеры.


## Контрольная точка 2026-11-30 — второй бот создан, staging branch синхронизирована

- Пользователь создал второго Telegram-бота через BotFather: @KiraF_StagingBot. Токен сохранён пользователем вне чата; значение не запрашивалось и не раскрывалось.
- PR #122 синхронизации main → feature/postgres-foundation слит, merge commit 8baa99e7517790e6010f196e4a90abe54018c14b. Сравнение main → feature после merge: ahead 2 / behind 0 / changed files 0; два дополнительных commit в feature сохраняют историю merge и staging checkpoint. Дерево файлов совпадает с main.
- Render vk-to-telegram-test по-прежнему отслеживает feature/postgres-foundation, Auto Deploy OFF. Последний live deploy остаётся d06ef5e822c1b8a4b915c64fde4c42b93812cd17 от 2026-11-19; PR #122 не запускал deploy.
- Пользователь подтвердил, что в staging Render Environment есть только DATABASE_URL. Значение не читалось; соответствие staging Aiven defaultdb не подтверждено. Также не проводилась проверка наличия/отсутствия иных credentials средствами Render API.
- TG_BOT_TOKEN, TELEGRAM_WEBHOOK_SECRET, LOCAL_SERVER_SECRET и flags в Render не добавлялись; webhook не устанавливался; Aiven и production не менялись; Worker, Chrome и парсеры не запускались.
- Кодовые требования: staging Render должен иметь отдельный TG_BOT_TOKEN и TELEGRAM_WEBHOOK_SECRET; WORKER_VK_ACTIONS_ENABLED=false; TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED включать только после подтверждения DB target и полного preflight. Локальный .env.staging требует отдельный LOCAL_SERVER_SECRET, TEAM_BOT_QUEUE_ENABLED=true, WORKER_ENVIRONMENT=staging и отдельные Chrome profiles; TG_BOT_TOKEN локальному Worker не нужен.
- Следующий стоп-гейт: безопасно подтвердить DATABASE_URL target и отсутствие production credentials на test service, затем настроить только staging secrets, установить webhook только второго бота и выполнить read-only smoke test. Если для секретов нужен пользовательский ввод, просить только одно минимальное действие в Render Dashboard; никогда не просить присылать токен в чат.


---

## Контрольная точка 2026-12-02 — редактор и Render cleanup

- Telegram editor milestone is complete and user-accepted; final UI/logic and staging runtime are recorded in [EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md](EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md).
- Frankfurt staging is LIVE at commit `715f0bf8357a3bff0c3633c1a0560cd047a25d6f`; Auto Deploy remains OFF.
- Oregon test service, Oregon Key Value and Oregon Render Postgres are not approved for deletion yet. Verify webhook/Worker/env dependencies and export any needed data first. No resources were deleted.
- Next priority: staging acceptance of the unified PostgreSQL catalog + VK «Домики 3.0» Add Object action; then Cloud.ru Evolution Object Storage/local media sync. Keep production untouched.


## 2026-12-10 — Cian response status must not be inferred

- Fixed `fetch_cian_page()`: a ready DOM after a timed-out `page.goto()` is not proof that the main-document HTTP response was captured. Missing response is represented as status `0`, which becomes `access=http_error` in `parse_cian_html()`.
- Regression assertion added to the navigation-commit-timeout test. Await current-head CI before treating the hardening as validated.
- This does not fix or explain the initial blank page / ServicePipe challenge.

## 2026-12-10 — VK catalog outbox lease and retry hardening

- PR #215 fixes the enqueue conflict target to match migration 009's partial unique index for active/ambiguous outbox states.
- PR #216 prevents a stale sender from overwriting a recovered Telegram draft state and adds conditional source-listing status updates.
- PR #217 adds a source-status writer fenced by the exact outbox row, worker owner, active wall-clock lease, and expected outbox phase. It locks the outbox row before changing `source_listings`, so lease recovery and stale status writes serialize. Finalization also requires an unexpired lease; expired `sending` recovery reconciles the linked source listing to `unknown`.
- PR #218 corrects retry accounting: an attempt already counted when all photo preparation is complete is not counted again when a processing lease expires or a pre-send error is finalized.
- CI on PR #217: 637 passed, 38 subtests passed; compile passed. CI on PR #218: 637 passed, 38 subtests passed; compile passed. Both remain Draft and unmerged.
- The separate PR #205 branch contains a broader atomic outbox/source-listing implementation, but it is based on `feature/postgres-foundation` and is substantially diverged from the #210 → #215 → #216 stack (119 commits ahead / 76 behind at comparison). Do not merge or retarget it blindly; reconcile the targeted outbox changes deliberately.
- The VK sender stage receives a bounded 300-second lease. PR #219 renews it every 45 seconds during photo preparation (`processing`) and the external VK send (`sending`), only while the same worker still owns an unexpired lease. Transient renewal errors are retried on the next heartbeat; confirmed lease loss is fail-closed. If the lease expires while the external outcome is uncertain, recovery marks the delivery `unknown`; automatic resend remains prohibited to avoid duplicate publication. This is a lease-liveness safeguard, not remote-outcome reconciliation.
- No database writes, queue claims, VK/Telegram publication, webhook changes, Render changes, deployments, or production/staging runtime operations were performed during this code audit.


- PR #219 adds the catalog VK sending lease heartbeat. CI run `48541296435` (processing and sending heartbeat): 641 passed, 38 subtests passed; `py_compile` passed. Draft, unmerged. No live operations were performed.

- PR #220 reconciles exhausted expired `processing` rows as terminal `error` in the outbox and linked source listing, and updates the Telegram draft/owner notice with the same status. Expired `sending` remains `unknown`; non-exhausted processing leases remain retryable. CI run `48541994469`: 643 passed, 38 subtests passed; `py_compile` passed. Draft, unmerged; no live operations.

- VK outbox finalization follow-up: `finish_catalog_vk_delivery()` now updates the linked `source_listings` row in the same PostgreSQL transaction as the outbox terminal/retryable status. `partial` maps to source `sent`; durable VK message IDs are copied when present and existing IDs are preserved when the final result has none. This closes the normal-return path where the sender could report `unknown` after a failed source-status write while the outbox became `unknown`, leaving the source row stuck at `sending`. Regression coverage checks all final statuses and the partial mapping. Still fail-closed: if VK accepted a post but the database itself is unavailable before the message ID checkpoint, the result remains `unknown` and manual reconciliation is required; no exactly-once guarantee is claimed.
- Restart recovery follow-up: expired VK `sending` / exhausted pre-send `processing` recovery now updates the persistent `listing_drafts.payload.vk_status` in the same PostgreSQL transaction as the outbox and source-listing reconciliation. This removes the prior one-shot gap where recovery could terminalize the outbox, then fail to update the draft; the next pass would no longer select that terminal row. The worker's follow-up draft update remains best-effort but is now an idempotent UI refresh, not the only durable status write. Recovery regression tests assert the draft update is part of the same transaction. No live DB or Telegram operations were run.
- VK message-ID durability follow-up: after each successful `wall.post` response, the sender now checkpoints the accumulated message IDs to the lease-fenced source listing before attempting the next text chunk. If that checkpoint fails, it stops immediately and reports `unknown`; it does not continue to later chunks or retry the accepted chunk. The persistent worker result keeps the in-memory IDs when a subsequent status read returns no IDs. This narrows the process-crash window between multiple VK chunks, but cannot eliminate the fundamental uncertainty if VK accepts a post and PostgreSQL is unavailable before the first ID checkpoint.
- Concurrent claim/recovery audit: `claim_next_catalog_vk_delivery()` previously had its own exhausted-processing cleanup SQL. Under concurrent workers or recovery batches beyond the recovery limit, that path could terminalize an expired row as `error` before `recover_expired_catalog_vk_deliveries()` synchronized source listing and persistent Telegram draft. Claim now only requeues expired processing rows whose next attempt remains below the limit; exhausted rows remain expired/processing until the transactional recovery routine marks outbox, source listing, and draft together. The second inline exhausted-row cleanup was removed. Regression test asserts the claim query cannot set terminal `error` and excludes rows whose progress-aware attempt count reaches the limit.
- Lease-race regression: finalization remains fenced by current worker ID and unexpired lease; if a stale worker loses the outbox update, `finish_catalog_vk_delivery()` returns false before touching the source listing. A regression test asserts no source update is issued after that conflict. The worker only updates the persistent Telegram draft and sends a completion notice when finalization returned true.
- Normal-completion Telegram draft durability: the final outbox transaction now also writes `listing_drafts.payload.vk_status` (including `partial`) after the lease-fenced outbox update, alongside the source-listing status. The worker's subsequent Telegram draft persistence is therefore only a best-effort refresh; a transient failure there no longer leaves the durable draft stale. If the lease fence fails, neither source listing nor draft is changed. Regression coverage asserts the third transactional write and the stale-owner early return.

- Lock-order follow-up: the legacy `claim_source_listing_vk_delivery()` path now reads the property key without a row lock, acquires the per-property advisory lock, then locks/revalidates the source row. This matches the main outbox claimer's advisory-before-source-row order and removes the prior source-row → advisory versus advisory → source-row deadlock cycle. If the property was relinked between the initial read and row lock, the legacy claimant fails closed and returns no claim; caller may retry.
