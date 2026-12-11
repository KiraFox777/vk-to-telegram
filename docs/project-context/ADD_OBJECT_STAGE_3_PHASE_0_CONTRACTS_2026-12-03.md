# Add Object Stage 3 — Phase 0: server media foundation (2026-12-03)

Status: **media implementation selectively integrated into cumulative PR #245 (Draft/Open/unmerged). No migration, live bucket, Render service or deployment has been run.** Integrated code HEAD `3ab156cbf0ada6549cd9796aa139d604d7e786c5` passed 952 tests, 11 skipped, 38 subtests and compile (run [48811048542](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48811048542)). Full migrations 001–011 and media repository operations passed on disposable PostgreSQL 16 (2 passed, run [48811048660](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48811048660)).

## Implemented in code

### 1. Media lifecycle contracts

- `media_contracts.py`: legal asset/job transitions, version-scoped opaque idempotency keys, transient HTTP classification, bounded exponential retry, and safe expired-lease recovery policy.
- `media_repository.py`: PostgreSQL repository for asset registration, two-statement batch Telegram enqueue (up to 10 photos), scoped claims with `FOR UPDATE SKIP LOCKED`, lease renewal, verified completion, bounded retries/dead-letter, credential/configuration deferral without consuming attempts, linking to properties, and draft reconciliation.
- Expired media leases become retryable or dead-lettered; associated asset state is updated. Object writes use deterministic keys and are verified before being marked ready.

### 2. Cloud.ru S3-compatible adapter

- `media_storage.py`: injectable presigned PUT/GET, server-validated S3 SHA-256 upload checksum + SHA-256 metadata/HEAD verification, private-object upload, bounded restore download, and explicit Cloud.ru client creation. The checksum is sent as the S3 `x-amz-checksum-sha256` header; presigned PUT URLs require that checksum header to be signed.
- Client creation is lazy and only reads the `CLOUDRU_S3_*` environment variables when invoked. Endpoint is restricted to HTTPS `s3.cloud.ru`; SigV4 and path-style addressing are configured.
- Upload success requires a matching HEAD content length and SHA-256 metadata. ETag is never treated as a checksum.
- No public ACL is set. No bucket or credentials are provisioned by this work.

### 3. Server-side Telegram media path

- After a Telegram album/control card is delivered and Telegram file IDs are durably written to the draft, the server queues media references for background ingestion.
- When a user saves the draft to the property catalog, its media assets are linked to `property_id` and `source_listing_id`. If an asset finishes later, verified completion automatically inserts it into `property_media`.
- A reconciliation pass scans persisted Telegram draft file IDs and repairs a missed enqueue/link. This closes the crash window between draft metadata persistence and queue insertion.
- `media_sync_executor.py` processes only Telegram-originated `ingest_source` jobs: Telegram `getFile` → bounded download (20 MB cap) → JPEG/PNG/WebP validation → Cloud.ru upload → HEAD/SHA-256 verification → PostgreSQL READY. It supports both a one-shot batch and graceful long-running mode: `python media_sync_executor.py --loop --limit 10 --poll-interval 2`. Configuration is validated before a job is claimed, so missing credentials do not consume retries. It emits secret-free stage timings for Telegram download, Cloud.ru PUT+HEAD verification, PostgreSQL READY commit, and total job duration. The Windows Worker is not involved.
- Telegram token-bearing request URLs and raw request exception text are suppressed from logs and persisted error messages.

### 4. PostgreSQL schema

Migration `011_media_ingestion.sql` creates:
- `media_assets`: source references, draft/property/source-listing links, optional relative `local_spool_ref`, MIME/size/checksum, Cloud provider/key, lifecycle status and ordering.
- `media_sync_jobs`: durable idempotent jobs, attempts, retry time, leases, result and dead-letter state.

Image bytes are not stored in PostgreSQL. `property_media` remains the catalog-facing metadata/link table.

### Restore download guard

- The shared S3 restore helper reads the response body in 64 KiB chunks instead of calling an unbounded `read()`.
- Default maximum restored object size is 50 MiB; callers may set a stricter per-flow cap.
- If the provider returns `ContentLength`, the helper checks it against the configured cap and verifies the actual number of bytes read, rejecting truncated responses.
- Callers can pass the expected size and SHA-256 from `media_assets`; both are checked against the actual restored bytes. The response stream is closed on success and on every failure path.
- This primitive is now used by the local Worker uploader in cumulative PR #245 (original source PR #173): it requests a restore URL only for a READY asset, streams the private object to a temporary file, verifies exact size/SHA-256, then atomically replaces the local photo. This code has not been run on the Windows machine or against a live Cloud.ru bucket.

## Local storage boundary — implemented in code, operational test deferred

The original Phase 0 implementation deferred local filesystem operations. Subsequent Phase 1/2 commits in cumulative PR #245 (original source PR #173) now implement the local spool and uploader described below. The implementation is default-off and has not been run on the user's Windows machine.

Implemented in code:
- atomic local photo/manifest writes, relative paths, SHA-256, size/MIME/pixel validation and restart discovery;
- local Worker spool integration behind `LOCAL_MEDIA_SPOOL_ENABLED`, with fail-open behavior so disk errors do not stop the existing delivery path;
- server-side registration of upload intents against the Telegram draft before the album is shown; the normal Base64 completion path remains unchanged;
- separate one-at-a-time local uploader thread behind `LOCAL_MEDIA_UPLOAD_ENABLED`, presigned PUT/complete/HEAD verification, persistent exponential retry and recovery of draft/asset IDs after a lost response;
- automatic restore of missing/corrupt local originals from READY objects through the verified restore URL and atomic local replace;
- permanent upload failure is recorded in PostgreSQL and queues Telegram file_id fallback atomically; Telegram ingestion skips active local photo slots to avoid duplicate cloud objects.

The required later Windows Worker acceptance remains:
1. Verify on Windows that Avito/Cian originals are durably spooled before the Worker submits the normal completion request.
2. Verify atomic manifests (temporary file, fsync where supported, then rename), stable relative spool references, original ordering, MIME, byte size and SHA-256 under real filesystem/antivirus behavior.
3. Run restart/long-offline recovery tests with VPN enabled; verify persisted backoff and recovery of server draft/asset IDs.
4. Validate the short-lived presigned PUT/GET contract against a real private Cloud.ru bucket; never distribute Cloud.ru secret credentials to the local PC.
5. Confirm local originals are retained after Cloud.ru HEAD verification and PostgreSQL READY commit; no cleanup/deletion is implemented.
6. Run missing/corrupt local-file restore tests and verify atomic replacement and SHA-256.
7. Measure local spool write overhead and Worker→Cloud.ru throughput before considering concurrency above one in-flight photo.

Youla and Telegram remain server-side and must continue to work when the Windows PC is off. The local spool must not become a dependency for them. Render ephemeral disk is not durable storage.

## Execution and deployment boundaries

- The server executor is ready as a batch/long-running process, but is not yet deployed as a Render background worker/cron. Recommended future Frankfurt-only worker command: `python media_sync_executor.py --loop --limit 10 --poll-interval 2`; use the dedicated lightweight `requirements-media-sync.txt` dependency set instead of installing the parser/browser stack. Service creation/configuration and rollout require a later explicit staging-only step.
- Runtime configuration names are `DATABASE_URL`, `TG_BOT_TOKEN`, `CLOUDRU_S3_ENDPOINT`, `CLOUDRU_S3_REGION`, `CLOUDRU_S3_BUCKET`, `CLOUDRU_S3_ACCESS_KEY_ID`, and `CLOUDRU_S3_SECRET_ACCESS_KEY`. No values were read, requested, or tested here.
- Migration 011 is authored only. It has not been applied to Aiven or any other database.
- No Cloud.ru API calls, bucket creation, paid resources, Worker runs, Telegram/VK API writes, Render changes or deployments occurred. The future Render worker ID must be added explicitly to the staging service-ID allowlist in `worker_config.py` before first start; see the worker runbook.
- Frankfurt staging Auto Deploy remains OFF. Production and both Oregon services remain untouched.

## Дополнительный независимый review и улучшения

Повторная проверка выявила несколько проблем, которые обычный зелёный unit CI не показывал; они исправлены до merge:

- **Reconciliation transaction:** первоначальный SELECT открывал implicit psycopg transaction, а вложенные enqueue/link использовали только savepoints. При закрытии собственного соединения PostgreSQL мог откатить всю recovery-процедуру. Теперь сканирование и вложенные операции находятся внутри одной явной outer transaction; добавлен disposable PostgreSQL test, который закрывает owned connection и проверяет результат из отдельного соединения.
- **Worker fencing:** логический `MEDIA_SYNC_WORKER_ID` теперь дополняется случайным process suffix. Перекрывающиеся процессы при Render restart/deploy не могут завершить job, повторно захваченную новым процессом, используя одинаковый lease owner.
- **Lease heartbeat:** активное задание продлевает 300-секундную аренду каждые 60 секунд во время сетевых операций; завершение остаётся fenced по владельцу и сроку lease.
- **Source-scoped recovery:** Telegram worker больше не изменяет просроченные Avito/Cian jobs при своём claim. Expired-lease recovery ограничен теми же source/operation фильтрами, что и claim.
- **Lifecycle consistency:** claim для `ingest_source` переводит asset из `source_pending` в `uploading`; successful verified completion — в `ready`. Contract transitions теперь совпадают с фактическим атомарным source-ingest path, а retry/defer возвращает asset в `retry_wait`.
- **Image resource guard:** помимо лимита 20 MB добавлен лимит 40 мегапикселей, чтобы ограничить decompression/memory abuse.
- **Cloud.ru SDK:** заданы bounded connect/read timeouts и конечное число стандартных retries. Повторно сверил текущую документацию Cloud.ru: PutObject явно поддерживает `X-Amz-Checksum-Sha256`; теперь фактические PUT и presigned PUT подписывают SHA-256 payload checksum, а не только пользовательскую metadata.
- **Crash-after-PUT recovery:** начиная со второй попытки executor делает HEAD по детерминированному key до PUT. При совпадении ContentLength + SHA-256 metadata использует уже загруженный объект и пропускает повторный PUT; первая попытка остаётся без дополнительного запроса. NoSuchKey ведёт к обычному PUT+HEAD; NoSuchBucket/auth и иные ошибки не интерпретируются как отсутствие объекта; несовпадение перезаписывается и снова проверяется. Это снижает стоимость восстановления после сбоя, не добавляя latency обычной загрузке.
- **Retry classification:** malformed/unsupported image, invalid source reference и non-retryable source 4xx больше не расходуют все восемь попыток — они сразу уходят в dead-letter. Сетевые ошибки, 408/425/429, 5xx и Cloud.ru BadDigest остаются retryable; exponential backoff получил bounded jitter. Ошибки credentials/permissions и NoSuchBucket (Telegram 401/403, Cloud.ru AccessDenied/SignatureDoesNotMatch/NoSuchBucket) освобождают lease и откладывают задание без расходования attempts — неверная конфигурация не уничтожит очередь.
- **Reconciliation efficiency:** recovery scan выполняется при старте и далее раз в 60 секунд, а не на каждом 2-секундном poll; добавлен partial index по `(source_platform, draft_id)`.
- **Documentation integrity:** полная историческая версия `CHANGELOG.md` восстановлена из base branch; Phase 0 добавлена отдельной верхней записью без удаления истории.

## Validation

- Baseline server-media implementation head `9d8bb19052ee96f337a57f86c9bb2582c79a37d8` passed Python (662 passed, 1 skipped, 38 subtests), UI/cache, and disposable PostgreSQL integration (2 passed). After this baseline, the polling-only change was tested on code head `ac03efc481db112e9dd41b245aaf2d573ff5be7f`: Python tests + compile **663 passed, 1 skipped, 38 subtests** ([run 46992773101](https://github.com/KiraFox777/vk-to-telegram/actions/runs/46992773101)); listing UI/cache success ([run 46992773242](https://github.com/KiraFox777/vk-to-telegram/actions/runs/46992773242)). PostgreSQL integration workflow was cancelled by subsequent PR updates; no DB/repository/migration code changed in the polling-only commits, and the last completed PostgreSQL 16 integration remains **2 passed** ([run 46991642128](https://github.com/KiraFox777/vk-to-telegram/actions/runs/46991642128)).
- PostgreSQL integration applies migrations 001–009 to clean PostgreSQL 16 and exercises repository enqueue/idempotency, filtered claim, asset `source_pending → uploading → ready`, verified completion/property-media link, dead-letter retry, expired-lease recovery scoped by source, credential deferral without attempt consumption, and Telegram draft reconciliation with an owned connection closed before verification from another connection.
- Python tests cover worker process identity fencing, lease heartbeat loss, 40 MP image dimension rejection, SQL array filter binding, bounded Telegram and Cloud restore downloads, restored-object size/SHA-256 checks and truncated-stream rejection, Cloud.ru SigV4 presigned SHA-256 header/PUT checksum, permanent/transient/auth error classification, and immediate dead-letter for malformed image input.
- boto3/botocore tests perform local SigV4 signing and stubbed S3 responses. They do not prove live Cloud.ru compatibility.
- PostgreSQL integration testing previously exposed and fixed a real adapter bug: Python tuples were being bound to `text[]` filters as PostgreSQL records. Queue filters are now normalized to lists; a unit regression test asserts array binding.
- Read-only source review cross-checked migration 011 against base migrations 001 and 004. The CI PostgreSQL instance is disposable; no test was run against the user's Aiven database.
- T1/T2 performance baselines are not claimed yet. They require a separate measured staging run; Windows→Cloud.ru tests must use the real operating condition with VPN enabled.
### Latest validation after restore hardening

- Code head `1bec1ed5be19b2569315aae7ba7fa47aa8dac6f1`: Python tests + compile **671 passed, 1 skipped, 38 subtests passed** ([run 46994180640](https://github.com/KiraFox777/vk-to-telegram/actions/runs/46994180640)).
- Listing UI/cache: success ([run 46994180498](https://github.com/KiraFox777/vk-to-telegram/actions/runs/46994180498)).
- PostgreSQL 16 migration/repository integration: **2 passed** on the same code head ([run 46994180500](https://github.com/KiraFox777/vk-to-telegram/actions/runs/46994180500)).
- These tests use disposable CI PostgreSQL and stubbed/local S3 SDK contracts. They do not prove live Cloud.ru compatibility or exercise Aiven, Render, Telegram, or the Windows Worker.

## Next steps

1. After the user provisions a non-production Cloud.ru bucket and separately authorizes a live compatibility test, verify provider behavior and collect T1/T2 baselines.
2. After explicit staging-only approval, apply migration 011 to Aiven, create the Frankfurt worker, add its exact Render service ID to the staging allowlist, and perform the runbook acceptance sequence.
3. Only after the server-side flow is stable, implement the local spool adapter and Windows Worker integration against the tested API contract.


## 8. Guarded local Worker HTTP API (implemented, disabled by default)

The implementation is part of cumulative PR #245 (original source PR #173). Server and Worker code are integrated behind default-off flags; this does not mean the endpoints are deployed or that the Windows Worker has been run.

- Blueprint routes: `POST /team-worker/media/register`, `POST /team-worker/media/{asset_id}/presign`, `POST /team-worker/media/{asset_id}/complete`, `POST /team-worker/media/{asset_id}/fail`, `GET /team-worker/media/{asset_id}`, `GET /team-worker/media/job/{worker_job_id}`, and `POST /team-worker/media/{asset_id}/restore-url`.
- Routes use the existing `X-Local-Secret` authentication and are guarded by `MEDIA_LOCAL_UPLOAD_API_ENABLED`, default false, as well as the existing team-worker enablement guard.
- Registration accepts source platform, opaque Worker job ID, photo index/version, MIME, byte size and SHA-256. The server derives the source idempotency key; the Worker cannot choose a database namespace or storage key.
- Presigned PUT is short-lived (300 seconds) and scoped to the deterministic asset/version key. The required content type and SHA-256 metadata headers are returned to the Worker. Cloud credentials remain server-side.
- Completion performs server-side HEAD verification of size and SHA-256 metadata before a dedicated PostgreSQL transaction atomically marks the direct-upload job succeeded and the asset READY. It does not fabricate a background-worker lease. Property linkage preserves `sort_order`.
- Status responses omit internal storage keys and source-reference payloads. Restore URL issuance requires READY state and successful HEAD verification, and returns a short-lived GET URL.
- API tests cover disabled-by-default behavior, authentication, validation, idempotency inputs, signed PUT headers, HEAD-before-commit, safe status projection and restore URL issuance. Disposable PostgreSQL integration covers direct completion, READY, property_media linkage/order and idempotent repeat completion.

Not yet completed: Windows runtime/restart/long-offline acceptance, VPN-on performance benchmark, live Cloud.ru PUT/HEAD/GET compatibility, and any guarded staging rollout. The local flags and server API flag remain false; no Render environment values were read or changed, no migration was applied, and no live feature flag was enabled. See [pre-local audit](ADD_OBJECT_STAGE_3_PRE_LOCAL_AUDIT_2026-12-03.md) for the canonical endpoint contract and acceptance checklist.
