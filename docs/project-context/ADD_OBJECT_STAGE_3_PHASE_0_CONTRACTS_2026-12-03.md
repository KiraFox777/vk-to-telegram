# Add Object Stage 3 — Phase 0: server media foundation (2026-12-03)

Status: **implementation on an isolated feature branch / Draft PR #173. No migration, live bucket, Render service or deployment has been run.**

## Implemented in code

### 1. Media lifecycle contracts

- `media_contracts.py`: legal asset/job transitions, version-scoped opaque idempotency keys, transient HTTP classification, bounded exponential retry, and safe expired-lease recovery policy.
- `media_repository.py`: PostgreSQL repository for asset registration, two-statement batch Telegram enqueue (up to 10 photos), scoped claims with `FOR UPDATE SKIP LOCKED`, lease renewal, verified completion, bounded retries/dead-letter, linking to properties, and draft reconciliation.
- Expired media leases become retryable or dead-lettered; associated asset state is updated. Object writes use deterministic keys and are verified before being marked ready.

### 2. Cloud.ru S3-compatible adapter

- `media_storage.py`: injectable presigned PUT/GET, SHA-256 metadata + HEAD verification, private-object upload, restore bytes, and explicit Cloud.ru client creation.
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

Migration `009_media_ingestion.sql` creates:
- `media_assets`: source references, draft/property/source-listing links, optional relative `local_spool_ref`, MIME/size/checksum, Cloud provider/key, lifecycle status and ordering.
- `media_sync_jobs`: durable idempotent jobs, attempts, retry time, leases, result and dead-letter state.

Image bytes are not stored in PostgreSQL. `property_media` remains the catalog-facing metadata/link table.

## Local storage boundary — explicitly deferred

This work does **not** implement local filesystem/spool operations. That is intentionally deferred until the server contracts are stable.

The required later Windows Worker integration remains:
1. Persist Avito/Cian originals to a durable local spool before considering acquisition complete.
2. Use atomic manifests (write temporary manifest, fsync where supported, then rename), stable relative spool references, original ordering, MIME, byte size and SHA-256.
3. Resume upload after Worker/process restart and VPN/Cloud.ru outage.
4. Ask the server for short-lived presigned upload/download URLs; never distribute Cloud.ru secret credentials to the local PC.
5. Keep local originals until Cloud.ru HEAD verification and PostgreSQL metadata commit both succeed.
6. Restore from Cloud.ru into a temporary local file, verify SHA-256, then atomically promote it.
7. Handle disk-full, partial writes, checksum mismatch, duplicate events and cleanup safely.

Youla and Telegram remain server-side and must continue to work when the Windows PC is off. The local spool must not become a dependency for them. Render ephemeral disk is not durable storage.

## Execution and deployment boundaries

- The server executor is ready as a batch/long-running process, but is not yet deployed as a Render background worker/cron. Recommended future Frankfurt-only worker command: `python media_sync_executor.py --loop --limit 10 --poll-interval 2`. Service creation/configuration and rollout require a later explicit staging-only step.
- Runtime configuration names are `DATABASE_URL`, `TG_BOT_TOKEN`, `CLOUDRU_S3_ENDPOINT`, `CLOUDRU_S3_REGION`, `CLOUDRU_S3_BUCKET`, `CLOUDRU_S3_ACCESS_KEY_ID`, and `CLOUDRU_S3_SECRET_ACCESS_KEY`. No values were read, requested, or tested here.
- Migration 009 is authored only. It has not been applied to Aiven or any other database.
- No Cloud.ru API calls, bucket creation, paid resources, Worker runs, Telegram/VK API writes, Render changes or deployments occurred.
- Frankfurt staging Auto Deploy remains OFF. Production and both Oregon services remain untouched.

## Validation

- Latest PR head `7fb15eb98f5e032fbffe83ad5dadc67d09c3dc0b` passed **641 tests + 38 subtests** and application/database compile (GitHub Actions run [46985362466](https://github.com/KiraFox777/vk-to-telegram/actions/runs/46985362466)). Listing UI/cache callback workflow also passed on the immediately preceding code head `0f058799453e182db6db8eaaa004dffe2bb5c09c` (run [46985234505](https://github.com/KiraFox777/vk-to-telegram/actions/runs/46985234505)).
- boto3/botocore tests perform local SigV4 signing and stubbed S3 responses. They do not prove live Cloud.ru compatibility.
- T1/T2 performance baselines are not claimed yet. They require a separate measured staging run; Windows→Cloud.ru tests must use the real operating condition with VPN enabled.

## Next steps

1. Finish exact-head CI and static review of migration/repository contracts.
2. Add focused PostgreSQL integration tests using an isolated disposable test database (no staging credentials).
3. Review server executor topology and add a Frankfurt-only background worker/cron plan without enabling auto-deploy.
4. After the user provisions a non-production Cloud.ru bucket and separately authorizes a live compatibility test, verify provider behavior and collect T1/T2 baselines.
5. Only then implement the local spool adapter and Worker integration against the stable API contract.
