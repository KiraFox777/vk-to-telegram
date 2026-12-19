# Add Object Stage 3 — Frankfurt media sync worker runbook (2026-12-03)

> **Актуализация 2026-12-11 — прежняя Render Background Worker схема superseded.** Этот runbook описывал отдельный optional Render Background Worker; он не является текущей staging-инструкцией и создавать такой сервис запрещено. Текущий staging-контур использует существующие Frankfurt Render Web Services; локальный staging Worker на ПК выключен. В PR #245 добавлен guarded opt-in daemon-thread entry для `media_sync_executor.py` внутри существующего acceptance Web Service: default OFF, не deployed/не запущен, старт только после bot identity и точного read-only `getWebhookInfo` owner URL плюс DB/Cloud.ru preflight. Free Web Service may sleep, so это не continuous-worker guarantee. Telegram `media_sync_jobs` пока не имеют активного consumer; Stage 3 runtime не завершён. Не создавай Background Worker, не добавляй service ID в allowlist и не запускай локальный Worker. В текущем коде local Worker routing дополнительно требует `TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID=acceptance` и точный acceptance `RENDER_SERVICE_URL`; placeholder в `.env.staging.example` не разрешает запуск. Текущая контрольная точка — [project-context README](README.md) и [RISKS_AND_TODO.md](RISKS_AND_TODO.md).

---

Status: **code integrated / runtime incomplete**. Media executor code is selectively integrated into cumulative PR #245 (Draft/Open/unmerged), but no approved process currently drains its queue. No Render resource has been created or changed. The historical Render service instructions below must not be executed.

## 1. Historical target topology (not current deployment guidance)

The following describes the superseded optional Render Background Worker design retained for engineering history only. It must not be provisioned under the current staging architecture:

- It only polls the PostgreSQL `media_sync_jobs` queue; it exposes no inbound HTTP endpoint.
- PostgreSQL remains the queue/source of truth. Do not add Redis/Key Value for this pipeline.
- Start with one worker instance and sequential job processing. The current executor claims one job at a time; do not scale horizontally until measured.
- Keep Youla/Telegram ingestion server-side. The Windows Worker and local spool are not dependencies for this service.
- Use only the Frankfurt staging Aiven database and the separate staging Telegram bot. Never use production credentials or services.
- Disable Auto Deploy and deploy manually only. The existing Frankfurt web service's Auto Deploy must remain OFF; this runbook does not change it.

Recommended start command:

```bash
python media_sync_executor.py --loop --limit 10 --poll-interval 2
```

The loop handles SIGTERM/SIGINT by stopping after the current job returns. Each job is claimed with a 300-second lease and renewed every 60 seconds during network work. Each process receives a unique worker-owner suffix so an overlapping old Render instance cannot complete a job after a replacement instance reclaims it. If a process is interrupted after a Cloud.ru PUT but before PostgreSQL completion, retry is safe because the object key is deterministic and the next attempt overwrites/verifies the same key.

## 2. Hard prerequisites — all must be satisfied

Current CI evidence and the exact tested code SHA are maintained in the Phase 0 report and PR #173. The PostgreSQL workflow applies migrations 001–011 to a disposable PostgreSQL 16 instance and exercises repository operations; it does not connect to Aiven staging.

1. Media code is integrated into cumulative PR #245; that PR must be accepted before any staging deployment. PR #173 remains open as the source-history PR and has not been merged into main.
2. Migration `011_media_ingestion.sql` applied to the staging Aiven database only, in a separately authorized guarded window. Do not run `database.py migrate` casually: it applies every pending migration, not just 009.
3. User provisions a **private, non-production** Cloud.ru bucket in `ru-central-1` and supplies/configures its access key on the worker service. No public ACL.
4. The staging Telegram bot token is configured on the new worker. Never reuse the production bot token.
5. The new Render worker service ID is known and explicitly allowlisted in `worker_config.py` before the process starts.
6. User approves the worker's Render plan/cost and the manual staging deployment.

If any prerequisite is missing, keep the worker stopped.

## 3. Important code-level service identity guard

`database.connect()` calls `worker_config.resolve_database_environment()`. On Render, this function fails closed unless `RENDER_SERVICE_ID` is in `STAGING_RENDER_SERVICE_IDS` or is the known production service ID.

The current staging allowlist contains the existing Frankfurt web service and the Oregon staging service; it does **not** contain the future media worker ID. Therefore, after creating the new worker resource but **before its first start**, add its exact Render service ID to `STAGING_RENDER_SERVICE_IDS` in a separate reviewed code commit. Do not weaken the guard with a broad environment override or permit unknown Render service IDs. Then rebuild/deploy manually with Auto Deploy still OFF.

This was a deliberate dependency in the historical design. It is not authorization to create a Render service; current staging must not add a Background Worker.

## 4. Environment configuration

Set these on the new worker only. Values must be entered by the user in Render; never copy secrets into Git or logs.

| Variable | Required value/source |
|---|---|
| `DATABASE_URL` | Existing staging Aiven `proba-postgres-test/defaultdb` connection string |
| `WORKER_ENVIRONMENT` | `staging` (cross-check; Render service ID remains authoritative) |
| `TG_BOT_TOKEN` | Separate staging Telegram bot token |
| `CLOUDRU_S3_ENDPOINT` | `https://s3.cloud.ru` |
| `CLOUDRU_S3_REGION` | `ru-central-1` |
| `CLOUDRU_S3_BUCKET` | User-provisioned private staging bucket |
| `CLOUDRU_S3_ACCESS_KEY_ID` | Cloud.ru key ID |
| `CLOUDRU_S3_SECRET_ACCESS_KEY` | Cloud.ru secret |
| `MEDIA_SYNC_WORKER_ID` | Logical prefix such as `render-media-sync-frankfurt`; the process appends a random instance suffix for lease fencing |

Keep `DATABASE_POOL_ENABLED` unset/false initially. No `REDIS_URL` is needed. The worker must not be given any production database, bot, VK, or Cloud.ru credentials.

Use the dedicated lightweight worker dependency file to avoid installing the parser/browser stack into this background worker:

```bash
pip install -r requirements-media-sync.txt
```

It contains only requests, Pillow, psycopg, psycopg-pool and boto3 required by the executor/database adapter. Keep its versions/ranges aligned with the corresponding entries in `requirements.txt`; CI should validate dependency parity before future changes.

## 5. First-run acceptance

Run only after all gates above are met, against test content and the staging bot:

1. Verify worker service identity is classified as `staging`; database connection succeeds.
2. Send one small test photo through the staging Telegram flow. Confirm user-visible delivery completes without waiting for Cloud.ru (T1).
3. Confirm the draft's Telegram file ID is queued once and a worker claims one `ingest_source` job.
4. Confirm Telegram download, Cloud.ru PUT + HEAD, and PostgreSQL READY stages appear in logs without bot token, file ID, presigned URL, or credentials.
5. Verify the object's private HEAD size and SHA-256 metadata match the asset row.
6. Save the draft to the property catalog and confirm exactly one `property_media` row appears after the asset is READY.
7. Replay/reconcile the same draft and confirm idempotency: no duplicate asset/job/property-media rows.
8. Record T1 and T2 separately; report p50/p95 only after at least five repetitions per test size.

Do not use a production Telegram chat, publish to VK, or use real customer listing media for this acceptance test.

## 6. Failure and shutdown behavior

- Missing configuration is validated before claiming a job. Runtime authentication/permission failures (Telegram 401/403, Cloud.ru access/signature errors or NoSuchBucket) release the lease and defer the job without consuming an attempt, so a bad secret/bucket configuration cannot dead-letter the whole media queue.
- Telegram downloads are capped at 20 MB and validated as JPEG/PNG/WebP; images above 40 megapixels are rejected before full decode.
- Cloud.ru SDK calls use bounded connect/read timeouts and a finite standard retry policy.
- Draft reconciliation runs at startup and then every 60 seconds, independently of the 2-second queue poll; its SQL lookup is indexed by source and draft.
- Cloud object success requires the S3 `X-Amz-Checksum-Sha256` payload checksum on PUT plus HEAD content length and SHA-256 metadata verification; ETag is not treated as SHA-256. Presigned PUT clients must send the signed checksum header.
- Invalid source references, unsupported/malformed images and non-retryable source 4xx responses are dead-lettered immediately. Network errors, 408/425/429, 5xx and Cloud.ru BadDigest use bounded exponential retries with jitter; the configured attempt limit moves repeated failures to dead-letter.
- Deterministic object keys make a retry safe if PUT succeeded but the process died before the PostgreSQL READY commit.
- SIGTERM/SIGINT stop further polling and let the current synchronous job return before process exit. Do not force-kill or restart the worker during a live upload unless the user accepts a retry.
- Inspect logs and queue status before any manual retry. Never edit/delete queue rows directly as a workaround.

## 7. Explicitly out of scope

- Applying migrations, creating the Cloud.ru bucket, creating a Render worker, configuring secrets, deploying, or running live Telegram/Cloud.ru tests.
- Production, Oregon staging, and the existing Frankfurt web service.
- Running the Windows Worker, enabling local spool/uploader flags, live Avito/Cian upload/restore tests and VPN benchmarking. The code contract is described separately below.
- Redis/Key Value, parallel worker instances, VK publishing, or changing the existing sequential VK photo-upload behavior.

Current status is tracked in [ADD_OBJECT_STAGE_3_PHASE_0_CONTRACTS_2026-12-03.md](ADD_OBJECT_STAGE_3_PHASE_0_CONTRACTS_2026-12-03.md), [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245), and the source-history [PR #173](https://github.com/KiraFox777/vk-to-telegram/pull/173).


## 8. Current web API and local Worker uploader (the applicable staging direction)

Cumulative PR #245 now contains the integrated implementation (originally developed in Draft PR #173) of the guarded local Avito/Cian path. The current staging topology is:
- existing Frankfurt Render Web Services own the staging Telegram/webhook/API paths;
- a dedicated local Windows staging Worker (currently OFF) handles Avito/Cian jobs after its DB/queue identity and Chrome/CDP isolation are verified; when explicitly enabled, its uploader stores originals locally and uploads them in its own bounded thread directly to Cloud.ru;
- Youla/Telegram ingestion remains server-side and must not depend on the Windows machine.

Implemented in code, not deployed or runtime-tested:
- routes under `/team-worker/media`: register, presign PUT, complete, safe asset status, worker-job recovery, permanent-failure report, and restore URL;
- server registers local upload intents against the Telegram draft before the album is shown. The existing Base64 completion payload remains the user-visible delivery path. The Worker recovery endpoint withholds asset IDs until the team job is `done`, so a background PUT cannot compete with the Telegram album send;
- Telegram file-ID ingestion skips photo slots already covered by active local assets. A permanent local failure is marked in PostgreSQL and queues the Telegram fallback atomically; already-saved property links are preserved;
- `local_media_spool.py`: atomic local photo/manifest writes, relative paths, SHA-256, restart discovery, serialized manifest mutation, retry metadata, and atomic restore;
- `local_media_uploader.py`: one photo per cycle, short-lived presigned PUT/GET URLs, bounded network timeouts, persisted exponential upload retry, server job-link recovery after a lost response, retry-only HEAD reuse after an uncertain PUT, and checksum-verified atomic restore of missing/corrupt local originals;
- the Worker uploader runs in a separate daemon thread and does not wait on Cloud.ru PUT/HEAD/GET before normal listing delivery. Local spool persistence itself is synchronous before the Render completion request and may add local disk-write latency to T1; benchmark it on the actual Windows machine;
- the local Worker receives no Cloud.ru access key or secret. Only the Render service holds Cloud.ru credentials; the Worker receives short-lived signed URLs.

Required flags remain disabled by default:
- Frankfurt web service: `TEAM_BOT_QUEUE_ENABLED=true` and `MEDIA_LOCAL_UPLOAD_API_ENABLED=true`;
- local Worker: `TEAM_BOT_QUEUE_ENABLED=true`, `LOCAL_MEDIA_SPOOL_ENABLED=true`, `LOCAL_MEDIA_UPLOAD_ENABLED=true`;
- optional `LOCAL_MEDIA_SPOOL_DIR` must be an absolute durable path; `LOCAL_MEDIA_UPLOAD_POLL_SECONDS` defaults to 15 and is bounded to 5–120.

Do not enable these flags until migration 011 is applied to the intended staging database in a separately authorized window, the private Cloud.ru bucket is provisioned/configured on the server, and the local contract has been reviewed. The flags have not been changed and no Render resources/configuration have been changed.

Still required before activation:
- live Cloud.ru PUT/HEAD/GET compatibility test with a private bucket;
- Windows runtime test with VPN enabled, including restart after a partially completed upload, long-offline retry, missing/corrupt-file restore, and checksum verification;
- T1/T2 benchmarks: local spool write overhead, Worker→Cloud.ru transfer p50/p95, and end-to-end READY latency;
- acceptance that the initial uploader is sequential (one in-flight photo); concurrency 2/3 is considered only after measurement.

This local Avito/Cian uploader does not require a Render Background Worker. Separately, the Telegram-originated `media_sync_executor.py` is present as a standalone CLI and has a guarded opt-in daemon-thread entry inside the existing acceptance Web Service. The entry is default-off, not deployed, and not active; it requires verified staging bot identity, exact acceptance `getWebhookInfo` URL, staging DB and Cloud.ru preflight. The Free Web Service may sleep, so it is not a continuous-worker guarantee. Telegram media-sync jobs can still remain queued until the owner approves enabling/deploying the path after external prerequisites. This is a known runtime blocker, not a reason to create a Background Worker. See [pre-local audit](ADD_OBJECT_STAGE_3_PRE_LOCAL_AUDIT_2026-12-03.md) for the detailed contract, security boundaries and recovery semantics.
