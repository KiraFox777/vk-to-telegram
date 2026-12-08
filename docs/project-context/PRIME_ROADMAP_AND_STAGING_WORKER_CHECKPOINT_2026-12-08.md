# KiraF — Prime roadmap and staging runtime checkpoint

Date: 2026-12-08 (Europe/Berlin)
Repository: `KiraFox777/vk-to-telegram`
Documentation branch: `docs/prime-roadmap-and-worker-checkpoint-20261208`
Scope: project direction, current Add Object acceptance state, and local staging Worker observation after the keepalive/poll-logging changes.

## 1. Executive direction

The fastest path to a visible, demonstrable product result is to complete and accept one end-to-end vertical workflow before expanding the product surface:

**Avito / Cian / Youla source link → Telegram listing/editor → Add Object → PostgreSQL property + source listing → durable VK outbox → controlled VK delivery outcome → clear Telegram acknowledgement.**

The project should now shift from mostly infrastructure-building to evidence-based completion of this user-facing workflow. Do not start a parallel large feature (batch processing, new website, or a new messaging interface) before the single-item flow is accepted.

The accepted Telegram editor should not receive another cosmetic redesign unless a reproducible defect blocks the workflow.

## 2. Current state and evidence

### 2.1 Add Object / VK outbox

PR #205: https://github.com/KiraFox777/vk-to-telegram/pull/205

Current PR state at the time of this checkpoint:
- Open and unmerged.
- Not deployed.
- PR description records 3/3 GitHub Actions check-runs passed on its current head.
- Corrected opt-in real-PostgreSQL acceptance suite passed against the approved staging Aiven database: **5 passed in 77.63 seconds, exit code 0**.
- The suite used a random temporary schema and did not send Telegram or VK network publications.
- Full Telegram click-through and safe VK-boundary acceptance remain outstanding.

Implemented behavior documented in `ADD_OBJECT_CURRENT_STATUS_2026-12-07.md` includes:
- duplicate candidates require an explicit user decision;
- normalized source URL idempotency and transaction-scoped locking;
- property, source listing, and property event persistence in one PostgreSQL transaction;
- outbox insertion under a savepoint, preserving catalog save if enqueue fails;
- durable PostgreSQL outbox, lease ownership, bounded attempts, stale-worker fencing;
- atomic finalization of outbox and source-listing status;
- expired `sending` transitions to `unknown`, without automatic resend;
- production-only VK delivery guard remains enabled.

These are implementation and database acceptance facts, not proof of the complete Telegram-to-VK user journey.

### 2.2 Local staging Worker — keepalive and diagnostic logging

Relevant branches/commits:
- Keepalive patch branch: `fix/staging-worker-http-keepalive`
- Diagnostic logging branch: `diagnostics/staging-worker-poll-logging`
- Diagnostic commit: `a156fb8a35676451074894a2884d66311deaf9e6`
- Diagnostic file: `avito_worker.py`
- Local checkout: `vk-to-telegram-staging-sync`
- Staging API: `https://vk-to-telegram-test-fra.onrender.com`

The diagnostic version was fetched into the local staging checkout. `git diff --cached --check` and Python 3.12 `py_compile` completed without errors. Only `avito_worker.py` was modified in that checkout.

The user explicitly approved restarting only the staging Worker. The staging process was restarted at approximately **2026-12-08 20:46:50**. The separate main Worker was not to be touched.

### 2.3 Attached log evidence (2026-12-08)

Source: user-provided `render_transfer.log` filtered output, covering the relevant historical errors and successful diagnostic interval.

Before the diagnostic Worker restart, the log contained:
- 19:52:17 — `CATALOG_VK_QUEUE_POLL_FAILED error_type=ReadTimeout`
- 20:01:47 — `RENDER_CONNECTION_ERROR`
- 20:08:29 — `CATALOG_VK_QUEUE_POLL_FAILED error_type=ReadTimeout`
- 20:18:59 — `RENDER_CONNECTION_ERROR`

The new process reported:
- 20:46:50 — `CATALOG_VK_POLLER_STARTED interval_seconds=10`
- 20:46:50 — `CATALOG_VK_POLL_OK duration_ms=500 scheduled=True`
- 20:46:50 — `TEAM_WORKER_CLAIM_OK duration_ms=563 job_available=False`

The attached log then continued to show both success markers at approximately one-minute intervals through:
- 21:55:34 — `TEAM_WORKER_CLAIM_OK duration_ms=125 job_available=False`
- 21:55:47 — `CATALOG_VK_POLL_OK duration_ms=125 scheduled=True`

Across the observed post-restart interval (approximately 68 minutes 57 seconds, from 20:46:50 to 21:55:47):
- both success marker families continued to appear regularly;
- no new `RENDER_CONNECTION_ERROR` or `CATALOG_VK_QUEUE_POLL_FAILED` appeared in the supplied filtered output;
- observed successful response durations ranged from approximately 108 ms to 500 ms;
- most catalog poll responses were approximately 109–141 ms;
- most claim responses were approximately 125–188 ms, with occasional slower samples (for example 469–500 ms).

**Important interpretation limits:**
- Success logging is rate-limited to one line per poll stream per 60 seconds. The log does not represent every underlying poll request and cannot be used to calculate the exact number of poll attempts.
- `CATALOG_VK_POLL_OK scheduled=True` confirms the catalog poll endpoint returned successfully and indicated scheduling; it does not prove that a VK message was actually delivered.
- `TEAM_WORKER_CLAIM_OK job_available=False` confirms a successful claim request with no job available at that moment; it is not an error and does not prove job execution.
- The supplied log is strong evidence of stable request/response behavior during this observation window, but not proof that the original root cause is known or permanently eliminated.
- No conclusion about real VK delivery, Telegram click-through, or production readiness follows from these poll logs.

**Operational conclusion:** the local staging Worker may continue running under observation. Do not restart it again merely to repeat this check. Do not change Render, production, webhook, database schema, or VK destination as part of this checkpoint.

## 3. Priority roadmap

### Phase 0 — finish runtime observation (in progress)

1. Leave the staging Worker running.
2. On the next planned review, inspect the log from the last checkpoint onward for both success markers and any failure markers.
3. Record the observation interval and exact latest timestamps.
4. If errors recur, capture the complete relevant traceback and correlate it with the request path; do not assume VPN, Render, or PostgreSQL is the cause without evidence.

Exit criteria: sustained successful polling with no new connection/read-timeout errors over an agreed observation interval. The current supplied evidence already covers approximately 69 minutes.

### Phase 1 — finish Add Object acceptance (highest product priority)

1. Re-read PR #205 head, diff, checks, and related test results before any integration decision.
2. Perform a full Telegram click-through in the isolated Frankfurt staging bot:
   - submit a supported source link;
   - receive and open the listing editor;
   - edit representative fields and photos;
   - press Add Object;
   - verify the property, source listing, event, outbox row, delivery ID/progress, final durable statuses, and Telegram acknowledgement.
3. Repeat callbacks/retries and prove no duplicate property/source/outbox delivery is created.
4. Test explicit duplicate-resolution choices: link existing property, reject candidate, create new property.
5. Test the enqueue-savepoint failure path and verify catalog persistence remains intact while VK is clearly reported as not queued.
6. Verify Telegram visible status changes only after successful outbox finalization.
7. Keep real VK delivery behind the production-only guard. Use mocks or a separately approved test destination for boundary acceptance.

Exit criteria: one complete, reproducible Telegram-to-PostgreSQL-to-outbox workflow, with consistent user-visible and durable statuses. The external VK boundary is separately evidenced without publishing test content to the real group.

### Phase 2 — recovery and operational safety

Exercise and document:
- restart before claim;
- restart during `processing` and lease expiry/reclaim;
- restart after transition to `sending`;
- late/stale worker finalization after lease loss;
- ambiguous remote result becoming `unknown`;
- manual reconciliation of `unknown` without blind automatic resend;
- bounded attempts and accurate attempt accounting.

Exit criteria: no lost catalog object, no stale status overwrite, and no unsafe duplicate VK publication in the tested failure cases.

### Phase 3 — permanent media storage

1. Decide and approve an object-storage provider based on durability, Frankfurt connectivity, exportability, backups, and predictable cost.
2. Implement checksum-based idempotent ingestion.
3. Persist storage metadata and object references through the existing `property_media` model.
4. Verify original files, ordering, replacement/deletion semantics, and retry behavior.
5. Prove images survive Worker and Render restarts and are available to all relevant workflows.

Telegram file IDs and Render ephemeral filesystem must not be treated as the permanent media archive.

### Phase 4 — source ingestion acceptance (Avito / Cian / Youla)

- Avito: repeatable staging extraction, field completeness, photo transfer, retry behavior.
- Cian: validate the complete CDP/Chrome profile lifecycle over sequential jobs, with manual CAPTCHA handling where needed.
- Youla: validate the Render-side path and consistent result/photo delivery.
- Preserve working parsers; fix only reproducible defects.

Exit criteria: repeatable staging runs for each supported source, with no silent data/photo loss.

### Phase 5 — product workflow polish

After the single-item workflow is accepted:
- consistent processing and delivery statuses;
- clear actionable errors;
- safe retry controls;
- stale callback protection;
- clean Telegram conversation behavior;
- reliable photo management.

Do not redesign the already accepted editor without a blocking defect.

### Phase 6 — batch processing

Only after single-item acceptance:
- accept multiple links;
- acknowledge each link independently;
- review/remove entries;
- start the batch;
- expose progress and per-item outcomes;
- produce a final summary.

### Phase 7 — production readiness and Prime rollout

Separate release gate:
- reconcile branch and PR state; verify exact commit ancestry;
- review migrations and schema parity;
- review Telegram webhook authentication and user authorization;
- rotate any staging credential previously exposed in test output, coordinated to avoid interrupting the running Worker;
- verify secret hygiene without copying secrets into chat/docs;
- verify backups and restore procedure;
- rehearse rollback;
- complete staging sign-off;
- verify VK idempotency and the manual `unknown` reconciliation process;
- obtain explicit authorization for production migration/deploy and live VK publication.

Frankfurt Auto Deploy remains OFF until a separately approved rollout plan. No production action is authorized by this roadmap.

## 4. Workstream boundaries

Keep these workstreams separate and integrate deliberately:

A. **Local Worker reliability** — keepalive/session reuse, route-specific timeouts, catalog polling thread, success/failure logging. The diagnostic patch is not automatically part of PR #205 and has not been deployed to Render.

B. **Add Object / PostgreSQL / VK outbox** — PR #205. Complete acceptance and review before merge/promotion.

C. **Product expansion** — permanent media, source-ingestion hardening, batch workflow, and later interfaces. Avoid allowing these to destabilize the Add Object acceptance path.

Do not merge branches or copy changes between worktrees based only on similar names. Verify exact base/head commits and diffs first.

## 5. Explicitly deferred

Until the acceptance gates above are met, do not prioritize:
- another cosmetic Telegram editor redesign;
- a parser rewrite without a reproducible defect;
- replacing PostgreSQL queueing with Redis;
- a new website;
- a separate VK DM product interface;
- batch processing before single-item acceptance;
- CAPTCHA automation;
- Render scaling without measured demand.

## 6. Safety and operating rules

- No production deploy, production migration, production Worker action, or real VK publication without explicit approval.
- Do not weaken the production-only VK guard.
- Do not expose credentials, connection strings, bot tokens, or environment file contents.
- Coordinate any staging credential rotation so the currently running staging Worker is not interrupted unexpectedly.
- Keep changes in reviewed branches/PRs; avoid editing unrelated local checkouts.
- Do not declare the system production-ready based only on passing unit tests, PostgreSQL acceptance tests, healthy Render status, or successful polling markers.

## 7. Immediate next action

After the current Worker observation is considered sufficient, the next engineering task is a **read-only audit of PR #205 and preparation of the exact Telegram staging click-through checklist**. No code change, merge, deployment, database mutation, Worker restart, or VK publication is required for that audit.

## 8. Related project documents

- `docs/project-context/ADD_OBJECT_CURRENT_STATUS_2026-12-07.md`
- `docs/project-context/TEAM_BOT_EXPANSION_PLAN.md`
- `docs/project-context/TELEGRAM_UX_AND_PROCESSING_REDESIGN.md`
- `docs/project-context/PROPERTY_DATABASE_PLAN.md`
- `docs/project-context/AVITO_CIAN.md`
- `docs/project-context/CIAN_CDP_ARCHITECTURE.md`
- `docs/project-context/RISKS_AND_TODO.md`

This checkpoint supplements the existing project documents; it does not silently replace their historical records or authorize any deployment.


## 9. PR #205 read-only audit — 2026-12-08

Audited the live GitHub PR metadata, changed-file list, current head, workflow runs, review threads, and the main outbox/callback code paths.

### Exact GitHub state

- PR: `#205`, title: `fix: make Add Object VK outbox status lease-atomic`.
- State: open, not merged; GitHub reports mergeable.
- Base: `feature/postgres-foundation` at `c0b8c71a669970160ae43ab4e4bb8bd97dfdd6c7`.
- Head: `test/add-object-atomic-enqueue-recovery` at `4f7cfce38f66490db4f8e21cf1aa27f2af07a33c`.
- 57 commits; 10 changed files.
- No submitted PR reviews, conversation comments, or inline review threads were returned by GitHub at audit time.
- Exact-head GitHub Actions runs were fetched for commit `4f7cfce38f66490db4f8e21cf1aa27f2af07a33c`: pull-request event `Python tests` run `48094982190` passed; pull-request event `Listing UI cache tests` run `48094982202` passed; push event `Python tests` run `48094967418` passed. Each run's job and all listed steps completed successfully. This confirms 3/3 workflow runs on the exact current head; it does not mean Telegram/VK E2E was exercised.

### Code paths reviewed

- `property_catalog.py`: source URL normalization, source-listing advisory lock and row lock, property/source/event transaction, outbox savepoint, idempotent outbox insertion, lease claim/recovery, progress ownership, sending transition, and atomic outbox/source finalization.
- `team_worker_api.py`: bounded photo-by-photo outbox execution, production VK delivery guard, final status handling, Telegram acknowledgement, expired-sending recovery notice, and background scheduling.
- `vk_database.py`: outbox-managed sender handoff and suppression of independent source-status writes.
- `telegram_listing_callbacks.py`: Add Object save, outbox enqueue, initial Telegram status and scheduling trigger.
- `tests/test_catalog_vk_postgres_acceptance.py`: isolated random-schema setup/teardown and real PostgreSQL claim/lease/recovery/fencing assertions.

The reviewed code matches the intended safety model in the PR description: the outbox is durable; the worker must own a live lease; source and outbox statuses finalize together; an expired `sending` lease becomes `unknown`; unknown outcomes are not automatically resent; and the production-only VK guard is retained.

### One user-facing wording defect to fix before calling the UX fully accepted

In `telegram_listing_callbacks.py::_prepare_property_catalog_add`, when the catalog save succeeds but outbox enqueue fails (or no delivery row is returned), the callback reports status `error` without a `delivery_id`. The same status text currently says the task “will be retried automatically”. However, the scheduler only wakes the outbox when a delivery ID exists, so this enqueue-failure path has no outbox row to retry. Also, an existing outbox `error` row is automatically claimable only while its attempt count remains below the configured maximum. The message should distinguish “queue row created and retryable” from “queue row was not created; user action is required”. This is a wording/UX defect, not evidence of data loss. It was subsequently fixed on the PR #205 head branch; details and validation are recorded below.

### Staging acceptance boundary

The current Frankfurt Render runtime was previously observed on `0cb88aa`; PR #205 head `4f7cfce` is not deployed there, and Auto Deploy remains OFF. Therefore, a click-through against the currently deployed Frankfurt bot would not validate this PR's exact code. Do not deploy the PR merely to run the test without a separate explicit staging-deploy approval.

### Exact manual acceptance checklist for an isolated run of the PR head

1. Start only an isolated staging app instance from exact PR head `4f7cfce38f66490db4f8e21cf1aa27f2af07a33c`, with staging-only configuration and no production credentials/destinations. Do not replace or restart the currently running Worker.
2. In the staging Telegram bot connected to that isolated instance, open a listing with a valid Avito/Cian source URL and confirm all selected Telegram photo file IDs are present. Do not use a production listing.
3. Press **Add Object** and choose the intended duplicate resolution explicitly (link existing property, reject candidate, or create new property).
4. Confirm Telegram reports PostgreSQL save and a queued VK delivery ID. If enqueue fails, record that the catalog save succeeded but no delivery ID was issued; do not treat it as an automatically retryable task.
5. Let the outbox executor process the row. In staging, the production-only VK guard must remain enabled; expected safe boundary is a durable `blocked` result, not a live VK post. Verify the bot receives the final status acknowledgement.
6. Verify in the staging database, using read-only queries, that exactly one property/source-listing/outbox row is associated with the source URL; outbox and source-listing statuses agree; the outbox result contains the expected photo progress; and the final Telegram draft status agrees with the durable result.
7. Repeat the same Add Object callback or safe retry once. Verify no second source-listing or outbox row is created for the normalized source URL.
8. Do not change the production VK guard, send a real VK post, restart the existing Worker, or modify Render/Aiven settings as part of this test.

The manual Telegram click-through remains unperformed because it requires a running isolated app/bot session and a user-controlled Telegram interaction. The code review and CI audit above are read-only; no merge, deployment, migration, Worker action, credential change, or VK publication was performed.


## 10. Follow-up implementation — VK retryability messages

Implemented on PR #205 head branch `test/add-object-atomic-enqueue-recovery`.

- Commit `01efdd87e6e72ceb59320fddea26e6502c3412da`: distinguish outbox rows eligible for automatic retry from enqueue failures and exhausted attempts.
- Commit `63ae5ba6b456f6054268ea0479e2b27ed311bcc2`: add three parametrized regression cases covering missing outbox row, retryable error, and exhausted attempt limit.
- Commit `7989f8398758a0f7270ae6356a953e4c2c6a83e8`: preserve the existing return shape for non-error statuses; expose the retryability flag only for `error`.
- Current PR #205 head at this follow-up: `7989f8398758a0f7270ae6356a953e4c2c6a83e8`.
- GitHub Actions on that exact head: Python tests passed (624 passed, 6 skipped, 38 subtests passed); application/database `py_compile` passed; Listing UI cache and callback tests passed.
- The first CI run caught an extra response field on non-error states. That compatibility issue was corrected in the final commit above, and the full CI was rerun successfully on the final head.
- No outbox retry algorithm, VK send behavior, database schema, deployment, Render service, or Worker process was changed by this fix.


## 11. Isolated Telegram acceptance environment — 2026-12-08

### Code and CI

- Generalized the one-shot staging webhook setup in `app.py` so an isolated Render service can configure its own dedicated bot without reusing the existing Frankfurt bot.
- The operation remains opt-in via `STAGING_TELEGRAM_WEBHOOK_SET_ON_START`.
- It requires `RENDER_SERVICE_ID` to equal the explicit `STAGING_TELEGRAM_WEBHOOK_SERVICE_ID`; validates the target as HTTPS on a Render `.onrender.com` host with exactly the `/telegram` path; and verifies the Telegram `getMe` username against `STAGING_TELEGRAM_WEBHOOK_BOT_USERNAME` before calling `setWebhook`.
- Defaults retain the previous dedicated Frankfurt staging service ID, bot username, and URL.
- Commit `deb0a7007d3d287ec316b07f583261466d21ba1d` contains the code change.
- Commit `8a05727fbd1f1ae786c363e5ff186bc4747b8fc5` adds wrong-target and exact-service-ID tests.
- Commit `0c88e2c6be66911bc2b6b4defba90e3bda3ed1fc` adds a positive test proving the isolated service ID, bot username, and URL overrides are honored.
- On commit `8a05727fbd1f1ae786c363e5ff186bc4747b8fc5`, GitHub Actions passed: Python tests **626 passed, 6 skipped, 38 subtests passed**, application/database compilation passed, and Listing UI cache/callback tests passed. The two additional tests on `0c88e2c6be66911bc2b6b4defba90e3bda3ed1fc` subsequently passed: exact-head GitHub Actions completed **3/3 successfully** (Python tests: **627 passed, 6 skipped, 38 subtests passed**; compilation passed; Listing UI cache/callback tests passed).

### New isolated Render service

- Created Free Frankfurt web service `kiraf-add-object-acceptance-fra`, ID `srv-dcc5cr6q1p3s738efk3g`, URL `https://kiraf-add-object-acceptance-fra.onrender.com`.
- Repository branch: `test/add-object-atomic-enqueue-recovery`; Auto Deploy OFF.
- Initial deploy `dep-dcc5cs6q1p3s738efm20` is live on exact commit `8a05727fbd1f1ae786c363e5ff186bc4747b8fc5`.
- Non-secret safety settings were added without triggering another deploy: `TEAM_BOT_QUEUE_ENABLED=true`, `TEAM_BOT_AUTH_ENABLED=true`, `WORKER_VK_ACTIONS_ENABLED=false`, `STAGING_TELEGRAM_WEBHOOK_SET_ON_START=false`, exact service ID and URL overrides, and `LISTING_UI_REDIS_ENABLED=false`.
- No Telegram token, database URL, webhook secret, local worker secret, bot username, or webhook was configured. No database migration or live VK operation occurred.
- Existing Frankfurt staging service `vk-to-telegram-test-fra`, the local staging Worker, and production were not restarted or modified.

### Remaining prerequisites — do not bypass

1. A separate Telegram bot is required. Reusing `@KiraF_StagingBot` would move its single webhook away from the currently running Frankfurt staging service. Create a new dedicated test bot; put its token only into the isolated Render service's environment, never chat or Git. Configure its exact username as `STAGING_TELEGRAM_WEBHOOK_BOT_USERNAME`.
2. The previously used staging Aiven database URL was exposed in test output and must be treated as disclosed. Do not copy the old credential into the new service. Rotate it in a coordinated window or provision a separate staging DB. Because the current local staging Worker uses the existing DB configuration, coordinate its credential update and any required Worker restart explicitly; do not interrupt it silently.
3. The application does not apply database migrations automatically. Before Telegram acceptance, confirm that the selected staging database has migrations 001–008 and is the intended non-production target. No migration was run by this work.
4. Only after the dedicated bot, DB URL, webhook secret, and local worker secret are configured in Render Dashboard should the isolated service be deployed again with `STAGING_TELEGRAM_WEBHOOK_SET_ON_START=true`. Keep `WORKER_VK_ACTIONS_ENABLED=false`; expected VK boundary is `blocked`, not a live publication.
5. The manual Add Object click-through still requires a user-controlled Telegram interaction with the new bot and a staging user allowlist entry. No click-through has yet occurred.

No production resources, current Frankfurt staging service, local Worker process, database contents, or VK destination were changed while creating the isolated service.
