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
