# Task 016 — Render staging runtime audit

Date: 2026-12-10  
Scope: read-only audit of Render workspace, staging services, deploy history, application logs, GitHub Actions, and staging Worker configuration. No deploys, environment changes, webhook mutations, database writes, VK publication, or production actions were performed.

## GitHub validation

- PR #209 head: `59d2de55c16404eae2abbb720484eebca3673f68`.
- Both push and pull-request GitHub Actions runs for that head completed successfully:
  - https://github.com/KiraFox777/vk-to-telegram/actions/runs/48437310063
  - https://github.com/KiraFox777/vk-to-telegram/actions/runs/48437314375

## Render inventory

Workspace: `tea-d90iij68bjmc7398j0tg`.

The Render inventory returned four web services and no background-worker service or Render Workflow:

| Service | Region | Branch | Auto deploy | Latest observed live deploy |
|---|---|---|---|---|
| `kiraf-add-object-acceptance-fra` | Frankfurt | `test/add-object-atomic-enqueue-recovery` | off | `b4d2f5c5aadee5f848afcc584c5b94575b6b26aa` |
| `vk-to-telegram-test-fra` | Frankfurt | `feature/postgres-foundation` | off | `0cb88aaae0e19ebd0974a5ab4914cac2f8cfe65d` |
| `vk-to-telegram-test` | Oregon | `feature/postgres-foundation` | off | latest observed live deployment on that service; see Render Dashboard |
| `vk-to-telegram-1` | Oregon | `production-hotfix-base-20261205` | off | `414f530b3d2a5925b7c7fab67efeebf0562d9d5e` |

The staging Worker architecture is intentionally local Windows: `start_worker_staging.bat` selects `.env.staging`, the dedicated staging Cian CDP port is `127.0.0.1:9224`, and the documented Chrome profiles are isolated under `D:\\KiraF-Staging\\`. No second Render Worker should be created just because the Render inventory contains no background worker.

## Important database topology finding

The local staging example and `worker_config.py` require the staging Aiven PostgreSQL target:

- host: `proba-postgres-test-proba-project.g.aivencloud.com`
- port: `27922`
- database: `defaultdb`
- query: `sslmode=require`

Render also contains a separate database named `vk-to-telegram-staging-pg` in Oregon (free plan). Do not assume it is the active staging queue database or replace the Aiven target with it. The code's strict staging validator explicitly expects the Aiven host/port/database.

A read-only SQL inventory query against the Render PostgreSQL instance could not be completed because its external IP allowlist is empty. No allowlist change was made. This does not establish anything about the Aiven database schema.

## Observed staging runtime symptoms

### `vk-to-telegram-test-fra`

- Logs contain repeated PostgreSQL pool checkout failures: `connection timeout expired` and `STAGING_DB_POOL_CHECKOUT outcome=error` on 2026-12-09.
- This is consistent with the Frankfurt service having difficulty reaching its configured database at those times, but the exact network/root cause is not proven by logs alone.
- The service has Auto Deploy off and is on `feature/postgres-foundation`.

### `kiraf-add-object-acceptance-fra`

- Startup probes have reported PostgreSQL reachable, migrations up to date, and the staging bot identity matching `@KiraF_StagingBot`.
- Telegram webhook diagnostics have reported a previous `Read timeout expired`.
- Logs contain Gunicorn `WORKER TIMEOUT`, worker `SIGKILL`, and `Error handling request /telegram`.
- Logs also contain `LISTING_CALLBACK_DB_CLAIM_FAILED action=add_db`.
- These symptoms are not proof that CIAN parsing itself failed; they show that webhook/callback/database processing must be stabilized before an end-to-end pass can be claimed.

## Safe next steps

1. On the local Windows machine, run a preflight that checks the existence and non-secret shape of `.env.staging`, staging Render health, the isolated Chrome profile and CDP listener, duplicate staging Worker processes, and the staging-only configuration. Never print secret values.
2. Before starting the Worker, establish that the staging queue has no stale pending/processing jobs. The current Render connector cannot inspect the Aiven database; do not start a poller blindly if old jobs may be present.
3. Diagnose the Frankfurt database pool timeout and acceptance webhook/callback timeout from bounded logs and connection metrics.
4. Only then run one known staging CIAN listing through `@KiraF_StagingBot`, with VK actions disabled. CAPTCHA remains manual; no bypass is permitted.
5. Confirm the job reaches a terminal state and Telegram delivery is confirmed before declaring E2E success.

## Safety boundary

This audit was read-only. It did not:
- deploy or restart any Render service;
- alter environment variables, IP allowlists, webhooks, databases, or queue flags;
- start a local Worker or Chrome process;
- send a Telegram message or publish to VK;
- touch production credentials, profiles, databases, or bot.

The user's approval covers a controlled staging E2E test, but the preconditions above are not yet verified. Do not equate approval with permission to bypass those safety gates.


## Local one-command preflight helper

Added `scripts/staging_preflight.ps1` on the PR branch. It performs only read-only local checks, hides all secret values, verifies the approved staging Aiven endpoint and isolated profiles, probes Frankfurt `/health` and CDP 9224, checks for existing Worker processes, and runs focused tests. It deliberately does not start Chrome/Worker or claim any queued jobs.


The helper now also performs a read-only PostgreSQL status count against the exact staging Aiven target. It refuses to give a clean preflight if pending, processing, or sending jobs exist, or if database access fails. It never prints connection details or job payloads.


## Environment-key and webhook ownership cross-check

A read-only key-name inventory (no values were retrieved) found:

- `kiraf-add-object-acceptance-fra` has the staging webhook-control keys `STAGING_TELEGRAM_WEBHOOK_SERVICE_ID`, `STAGING_TELEGRAM_WEBHOOK_URL`, `STAGING_TELEGRAM_WEBHOOK_SET_ON_START`, `STAGING_TELEGRAM_WEBHOOK_BOT_USERNAME`, and the staging bot/database/auth/queue keys.
- `vk-to-telegram-test-fra` has `DATABASE_URL`, `LOCAL_SERVER_SECRET`, `TEAM_BOT_AUTH_ENABLED`, `TEAM_BOT_QUEUE_ENABLED`, `TG_BOT_TOKEN`, and `TELEGRAM_WEBHOOK_SECRET`, but does not expose the same webhook-owner key set.
- This is consistent with the acceptance service owning webhook configuration while the Frankfurt test service is the documented Worker API target. The actual `DATABASE_URL` values were not read, so shared database identity is not proven. Do not start the local Worker until the preflight confirms its Aiven connection and an empty queue, and the active webhook/queue pairing is confirmed.

## Latest CI

After adding the queue safety check to the local preflight, the latest PR and push runs for commit `f4389d18e855fe2bc52fa93d29100ae4456115e1` both completed successfully:

- https://github.com/KiraFox777/vk-to-telegram/actions/runs/48438195400
- https://github.com/KiraFox777/vk-to-telegram/actions/runs/48438198422


## Follow-up verification — 2026-12-10, after local preflight

### Local staging state (read-only)

- The staging Aiven connection and strict staging configuration validation succeeded.
- Read-only queue counts returned `done=41`, `processing=1`; no `pending` or `sending` jobs were present in that snapshot.
- The processing row has not yet been inspected for lease owner/expiry. Do not reset, retry, or claim it until its lease metadata is reviewed.
- Local CIAN CDP `127.0.0.1:9224` was unavailable; port `9229` was reachable and associated with the documented Cian profile path. The strict staging validator still requires port 9224; do not silently change the .env or validator.
- Two `avito_worker.py` processes were visible from the separate `vk-to-telegram-main` clone (PIDs 32308 and 11000 at the time of inspection). Their process environment cannot be inferred from the command line alone. Neither process was stopped, and no additional Worker was started.

### Render follow-up

- The latest observed live acceptance deploy remains `b4d2f5c5aadee5f848afcc584c5b94575b6b26aa` on `test/add-object-atomic-enqueue-recovery`.
- The latest observed live Frankfurt Worker API deploy remains `0cb88aaae0e19ebd0974a5ab4914cac2f8cfe65d` on `feature/postgres-foundation`.
- Read-only environment-key inventory confirms the acceptance service has the staging webhook-owner keys, while the Frankfurt Worker API service has the queue/auth/database keys. Latest observed Telegram webhook diagnostics pointed to `kiraf-add-object-acceptance-fra.onrender.com/telegram` with one pending update. The two services both have a `DATABASE_URL` key, but values were not read; shared database identity is therefore not proven.
- The Worker API service logged PostgreSQL pool checkout timeouts earlier on 2026-12-09. Later logs show successful pool checkouts and a successful PostgreSQL dependency probe at 2026-12-10 00:20Z; no later database checkout errors were returned in the inspected window.
- Acceptance logs show repeated Gunicorn `WORKER TIMEOUT` events before the 19:41:58Z live deploy. The traceback enters `telegram_webhook -> authorize_telegram_update -> resolve_user -> database.connect -> import psycopg -> importlib._lock_unlock_module`. This is direct evidence of a request blocked during the PostgreSQL driver import path, not evidence of an OOM: the sampled memory usage remained far below the reported 512 MiB service limit.
- The 19:41:58Z live acceptance commit includes a synchronous `warmup_database_drivers()` call on the application import path. After that deploy, the inspected logs show successful callback/catalog saves and no further Gunicorn timeout or callback DB-claim failure in the returned window. This temporal association is encouraging, but the log sample does not prove the warmup was the sole cause.
- The most recent observed webhook diagnostic still reported `pending_update_count=1` and an old Telegram read-timeout timestamp. This is not a current failure by itself, but it should be rechecked before a live test.

### GitHub validation

- PR #209 remains open, draft, and mergeable. The prior code-bearing head `1058f4019c688397fc0336e359eee117d8e339aa` passed both CI workflows (run IDs `48438328595` and `48438335519`).
- This follow-up report is committed at `8cae635de03089087201e9a9c47e878b6da61747`; both push and pull-request CI runs for it passed (run IDs `48440836861` and `48440845933`).

### Current gate

Do not start a staging Worker or run the E2E test yet. First inspect the single `processing` job's ID, lease owner, lease expiry, attempt count, and age using a read-only query; confirm the staging Worker is not already its lease owner; confirm the webhook-owner and Worker API services use the same staging database; and make the dedicated CIAN CDP listener available on port 9224. No production process, browser profile, Render service, webhook, or database state was changed during this follow-up.
