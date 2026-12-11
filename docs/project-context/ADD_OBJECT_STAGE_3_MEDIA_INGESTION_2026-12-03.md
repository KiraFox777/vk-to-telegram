# Add Object — Stage 3: unified media ingestion and durable storage

> **Current-state correction 2026-12-11:** this is a historical design baseline, not a deployment runbook. The code is selectively integrated into PR #245 (Draft/Open/unmerged); migration is `011_media_ingestion.sql`. Frankfurt Render Web Services are the active staging infrastructure. `media_sync_executor.py` remains a standalone CLI and now also has a guarded opt-in daemon-thread entry inside the existing acceptance Web Service; it starts only after `@KiraF_StagingBot` identity verification and read-only `getWebhookInfo` confirms the exact acceptance URL, plus exact service/DB/Cloud.ru preflight. `MEDIA_SYNC_EXECUTOR_ENABLED` defaults OFF; this code was not deployed or started. The Frankfurt Free Web Service may sleep, so it is not a continuous-worker guarantee. The local staging Worker is OFF; do not create a Render Background Worker or start a local Worker. Cloud.ru provisioning, migration apply, secret changes, webhook changes and runtime activation remain unapproved.

Date: 2026-12-03  
Branch: `feature/add-object-stage3-media-ingestion-20261203`  
Base: `feature/postgres-foundation` at `b517c7ab6125019396d9981fff62f799af0d1ead` (PR #171 merge)  
Status: architecture and implementation contract; no runtime code, migration execution, bucket creation, or deployment in this stage.

## Why this stage exists

The catalog schema already contains `property_media`, but the application does not yet populate it with durable objects. Current photos travel through three different paths:

1. **Avito/Cian:** the Windows Worker downloads photos, reads them into memory, Base64-encodes them, and transfers them to Render. No durable local spool/manifest was found.
2. **Youla:** parsing and photo download remain synchronous on Render. Photos are downloaded into memory and sent to Telegram/VK; Youla must not be moved into the Avito/Cian local queue.
3. **Telegram editor / Add Object:** PostgreSQL draft payload stores Telegram `file_id` and media message IDs. The VK outbox restores photos from Telegram when processing the delivery. These IDs are recovery references, not the permanent media store.

The previous Stage 2 audit incorrectly said that the storage provider had not been selected. That statement is corrected: the project documents already select **Cloud.ru Evolution Object Storage** as the first provider. What is still absent is a configured account/bucket, credentials, SDK, storage adapter, ingestion queue, and verified end-to-end media lifecycle. No bucket or paid resource is to be created automatically.

## Non-negotiable invariants

- Keep Avito/Cian on the local Windows Worker and Youla parsing on Render.
- Do not make Telegram or VK delivery wait for Cloud.ru synchronization.
- PostgreSQL stores metadata, hashes, relationships, and job state only; no photo Base64/BLOB.
- Cloud.ru bucket stays private. No public object ACLs.
- Cloud credentials stay on Render. Do not copy S3 secret keys to Windows Worker or commit them.
- Use an S3-compatible adapter so business logic is not tied to Cloud.ru.
- Preserve photo order and at most the currently supported 10-photo limit unless separately changed.
- Use SHA-256 and deterministic object keys for deduplication/idempotency.
- Never delete the only local/source copy until Cloud object existence and stored checksum metadata have been verified.
- Keep the existing VK photo upload sequence unchanged. No parallel VK uploads in this stage.
- A failed photo sync must not undo a successfully parsed listing, Telegram delivery, PostgreSQL catalog save, or VK delivery.
- A restart must not lose pending media work; retries must be durable and bounded.

## Proposed source-specific ingestion contract

### A. Avito and Cian — local durable spool, Cloud.ru upload via short-lived presigned URL

1. After each photo is downloaded, the Worker writes it to a durable local spool before constructing the existing Render transfer payload.
2. Write to a temporary file, flush/close, compute SHA-256 and size, then atomically rename to a ready filename. A manifest records media ID, job/source ID, sequence, relative path, MIME, size, SHA-256, and sync state. Do not store absolute user paths or credentials in the manifest.
3. Existing Telegram/VK delivery continues from the available local bytes and is not blocked by Cloud.ru.
4. The Worker authenticates to Render using the existing worker authentication. Render creates the object key and returns a short-lived presigned PUT URL plus the exact signed headers. The Worker uploads bytes directly to Cloud.ru; the S3 secret never leaves Render.
5. The Worker calls a completion endpoint. Render verifies the object with HEAD and checks expected size and checksum metadata before marking the asset ready.
6. If Cloud.ru or network access fails, keep the spool file and retry later with bounded backoff. Do not re-download the source listing solely to recover photos.
7. Only after confirmed remote verification may local retention policy mark the spool item eligible for later cleanup. Initial implementation should retain files; automatic deletion is a separately reviewed policy.

### B. Youla and Telegram editor — server-originated durable media job

These images do not originate on the Windows Worker. Moving Youla parsing to the Worker would break the established architecture; writing them to Render's ephemeral filesystem would falsely imply durability.

Proposed path:
1. Keep Youla parsing on Render and Telegram editor intake native to Telegram. For the current Youla→Telegram flow, Telegram itself fetches the source CDN URLs supplied in `sendPhoto`/`sendMediaGroup`; Render does not first download those images on that path. The Youla→VK path has a separate Render-side photo download.
2. After Telegram has accepted the photo(s), `send_listing_control_card` extracts ordered `file_id` values from the Bot API response and persists them with the draft media metadata. Enqueue a durable media-sync job in the same PostgreSQL transaction as the reference update where possible. For editor-added photos, use the already-persisted draft file IDs. Note the current crash window: Telegram album delivery can succeed before draft creation / file-ID persistence; the incoming event is then marked `unknown` and is not blindly resent, but the file references may not have reached PostgreSQL.
3. A Render-side sync executor claims the job with a PostgreSQL lease, retrieves bytes through Telegram `getFile`, and uploads to private Cloud.ru using Render-held credentials.
4. If Cloud.ru is unavailable, the job remains retryable and Telegram file IDs remain the recovery source. The Render filesystem is only a bounded temporary buffer, never the source of truth.
5. Mark the media ready only after Cloud HEAD/metadata verification. Retain Telegram references as fallback until the object is verified and the retention policy is explicitly defined.

**Important architecture exception requiring approval before implementation:** the earlier requirement said to keep a local copy on the machine/contour where the image was obtained. That is implementable for Avito/Cian via the Windows spool. It is not durable for Youla/Telegram media that originate on Render/Telegram: Render's disk is ephemeral and there is no always-on user PC at that origin. The proposed safe substitute is a durable PostgreSQL job plus Telegram file reference as recovery source until Cloud.ru verification. If a physical local copy is required for every server-originated photo too, the product requirement must be clarified (for example, an explicit relay to the Windows Worker); do not silently pretend an ephemeral Render file satisfies it.

## Network performance: hypothesis, not an assumption

The Windows Worker is in Russia and Cloud.ru is in Russia; Frankfurt Render is outside that network path. Therefore it is **not established** that Render-side uploads will be faster. For Avito/Cian, the likely shortest path is already available: the Worker has the downloaded bytes and can upload directly to Cloud.ru using a Render-issued presigned URL. Sending those bytes through Render first would add an unnecessary hop and should not be implemented.

For Youla/Telegram, the bytes currently originate on Render or Telegram. A Render-side uploader is operationally simple and avoids relaying the files through the Windows PC, but its route from Frankfurt to Cloud.ru may have higher latency, lower throughput, or less predictable availability than a Russian Worker. Conversely, relaying every such image to the Worker introduces another transfer and requires that PC/Worker to be online. Neither option can be called faster without measurement.

**Decision rule:** keep source-local paths by default and benchmark alternatives before choosing a universal executor. Do not optimize only for raw upload speed: include total time-to-durable-copy, number of network hops, retry behavior, availability when the Windows PC is offline, and whether Telegram/VK delivery is blocked.

### Required benchmark before choosing the Youla/Telegram executor

Use the same representative image set (for example 10 photos across small/typical/large sizes), same Cloud.ru region/bucket, and at least 5 repeated runs from:
1. the actual Windows Worker host in Russia **with the VPN enabled exactly as it is during real Avito/Cian work** → Cloud.ru;
2. Frankfurt Render staging → Cloud.ru;
3. only if technically feasible, Render → Windows Worker (VPN on) → Cloud.ru relay.

**VPN state is part of the test environment, not an incidental detail.** Do not benchmark the Windows host with VPN disabled and extrapolate to production. Record VPN client/profile, whether full-tunnel or split-tunnel is in effect, observed public egress IP/country, DNS resolver, and whether the Cloud.ru route goes through the VPN tunnel or directly through the local ISP. Do not expose credentials or private VPN configuration. If VPN routing policy changes, repeat the benchmark.

Record per route: DNS/connect/TLS time, upload duration per file and total, throughput, p50/p95, failures/timeouts, retry count, and end-to-end time until HEAD + size + SHA-256 metadata verification. Run both cold and warm connections where relevant. Test at different times of day if routes are variable. Use synthetic/non-sensitive test images first.

**No performance claim or routing decision until the benchmark exists.** The likely default is direct Worker → Cloud.ru for Avito/Cian. For Youla/Telegram, choose Render direct versus Worker relay based on measured results plus Worker-online availability; keep Telegram file IDs and durable retry jobs either way. Never make user-facing Telegram/VK delivery wait for the benchmark or Cloud.ru sync.

## Data model direction

Migration 004 already defines `property_media` with `property_id`, optional `source_listing_id`, provider/key, MIME, size, SHA-256, order, and status. It is suitable for the final property-linked media registry, but it cannot represent a photo that is still attached only to a Telegram draft before the property is created.

Before writing migration 011, compare two alternatives:
- a separate `media_ingest_items` table keyed by stable media ID and draft/source job, later linked to `property_id` and materialized into `property_media`; or
- a backward-compatible extension of `property_media` to allow a pre-catalog draft association.

The design must support:
- stable media ID and idempotency key;
- source kind (local spool / Telegram file reference), source platform, draft/source listing association;
- optional property association until catalog save;
- original order and source message/file reference;
- MIME, byte size, SHA-256, private storage provider/key;
- status, attempts, next retry time, lease owner/expiry, last safe error class, created/updated/verified timestamps;
- uniqueness for the same object/checksum and protection from duplicate queue claims;
- explicit reconciliation when a user adds, removes, or replaces photos.

Do not create a second permanent copy of the same media metadata without a clear lifecycle. `property_media` remains the canonical property-linked record.

## API and storage adapter contract

- Add a provider-neutral interface for put/head/get/delete; Cloud.ru is the first S3-compatible implementation.
- Use the documented Cloud.ru S3 endpoint and region from the project storage notes. Keep endpoint, region, bucket, and credentials in Render environment metadata/configuration; never print secret values.
- Worker-facing upload-intent and completion endpoints must require worker authentication, validate job/media ownership, generate object keys server-side, enforce allowed MIME/size/count, and return short-lived presigned URLs only.
- Presigned URLs must be HTTPS, short-lived, scoped to one generated key and one operation. Sign required content headers; do not accept arbitrary client-supplied object keys.
- Completion must verify object existence, content length, and stored SHA-256 metadata. Do not rely on ETag being a SHA-256 checksum.
- Cloud download/restore must use authenticated server-side access or a short-lived presigned GET URL. Never make the bucket public.
- Avoid multipart upload until measured photo sizes show it is needed; current per-photo limits are small enough to start with single PUT, subject to provider verification.

## Job lifecycle and readiness

Suggested lifecycle: `pending` → `leased/uploading` → `verified/ready`; retryable failures return to `pending` with `next_retry_at`; exhausted/permanent failures become `error` and remain visible for operator recovery.

- Claim jobs atomically in PostgreSQL; every completion/failure update must be fenced by the current lease owner/token.
- Use bounded exponential backoff with jitter and a maximum attempt policy.
- Expired pre-upload leases are safe to reclaim. If an upload outcome is ambiguous, HEAD the deterministic object key before retrying PUT.
- `source_listings.media_status` becomes `ready` only when all expected photos for that source listing have been verified. No photos means `none`; partial/exhausted failures must not be represented as ready.
- Preserve current VK outbox recovery and sequential photo processing. Cloud media readiness must not block existing Telegram/VK user-facing delivery during rollout.

## Implementation sequence

| Step | Scope | Exit criteria |
|---|---|---|
| 0 | Architecture, source contract, and benchmark design | User approves the server-originated media policy; measured network benchmark determines the Youla/Telegram executor |
| 1 | Windows Worker spool + manifest for Avito/Cian | Atomic writes, restart recovery, checksum/order tests; existing transfer still works |
| 2 | Render S3 adapter + presigned upload-intent/completion API | Mock tests and Cloud.ru-compatible presign/HEAD contract tests; no secrets in Worker |
| 3 | PostgreSQL media ingest jobs + selected executor for Youla/Telegram | Executor selected from measured route performance and Worker availability; durable leases/retries/restart tests; Telegram file IDs retained as fallback |
| 4 | Migration 011 and linking verified assets to `property_media` | Read-only schema contract, migration tests, explicit guarded staging migration approval |
| 5 | Restore, reconciliation, metrics, and staging E2E | Upload/download/checksum/restart/offline scenarios pass; no production effects |

Do not combine all steps into a blind large rewrite. Each implementation step should have tests and a clear rollback boundary.

## Validation plan

Unit tests:
- atomic spool write and manifest recovery after simulated crash;
- duplicate photo checksum and stable ordering;
- invalid MIME, empty/oversize file, >10 photos, path traversal and symlink rejection;
- presigned intent authorization, expiry, key scoping and signed headers;
- HEAD verification and ambiguous PUT recovery;
- job lease fencing, retries, max attempts and process restart;
- source-specific Youla/Telegram path without invoking the local Worker;
- no change to sequential VK upload behavior.

Staging-only checks, after separate approvals:
- apply migration 011 to staging Aiven only through the guarded workflow;
- configure a user-created Cloud.ru bucket/credentials only after the user confirms account/bucket setup;
- deploy only to Frankfurt staging manually, with Auto Deploy still OFF;
- run synthetic media first, then a specifically approved real test;
- verify restore and checksums before any local spool retention/cleanup test.

## Current factual checkpoint

- PR #168 Stage 1 is merged into `feature/postgres-foundation`; it provides asynchronous durable VK outbox processing.
- PR #171 Stage 2 is merged; it improves duplicate matching and adds migration 008, but migration 008 has not been applied.
- Migration 004 defines `property_media`; current application code does not populate it with actual image objects.
- Current VK outbox still restores photos from Telegram file IDs and uploads them sequentially.
- No boto3/S3 adapter or object-storage configuration was found in the repository at this checkpoint.
- Cloud.ru Evolution Object Storage is already the selected provider in canonical project documents; no account/bucket was configured or created during this work.
- No database migration was executed, no Cloud.ru resource was created, no Render setting/deploy was changed, no Worker was launched, and no Telegram/VK write was performed.
- Production remains untouched; Frankfurt staging Auto Deploy remains OFF.


## Code-path audit and performance requirements (2026-12-03)

This section corrects the high-level source-path description above based on the current code on `feature/postgres-foundation`.

### Verified current paths

- **Youla → Telegram:** `app.py` parses the listing on Render. The Telegram path passes the original Youla photo URLs to Bot API `sendPhoto` or `sendMediaGroup`; Telegram fetches the CDN URLs. After a successful API response, `send_listing_control_card` in `team_worker_api.py` extracts each returned Telegram `file_id` and persists the ordered file IDs and message IDs in the listing draft. This avoids an unnecessary Render download/upload hop on the user-facing path.
- **Youla → VK:** `app.py::_send_youla_to_vk` calls `_download_youla_photos`, which downloads up to 10 images sequentially into Render memory, then uploads them to VK. This is a separate path from Youla → Telegram.
- **Avito/Cian:** `avito_worker.py` downloads images locally, Base64-encodes them, and transfers them to Render. The Cian path loops over source image URLs sequentially. The Avito path also processes its photo collection in a loop. A durable local spool/direct-to-Cloud.ru path does not yet exist.
- **Telegram editor:** photo edits persist Telegram `file_id` references in the PostgreSQL draft. VK delivery later restores one photo at a time from Telegram and uploads it sequentially. Keep that VK delivery sequence unchanged as previously agreed.
- **VK outbox:** PostgreSQL is the durable queue for VK delivery, but its bounded in-process executor is not automatically a durable always-on media-sync executor. Reuse its proven claim/lease patterns where appropriate; do not couple media sync to VK delivery or assume a daemon thread survives deploy/restart.

### Reliability gap to close

For Youla → Telegram, Telegram may accept the album before `send_listing_control_card` creates/updates the draft and persists the returned `file_id` values. If the process crashes in that interval, the source event may be quarantined as `unknown`; the system correctly avoids blindly resending an album with an ambiguous outcome, but PostgreSQL may not contain the new media references. The implementation must narrow this gap and provide an explicit reconciliation/recovery path. Do not claim exactly-once delivery across Telegram and PostgreSQL: Bot API calls and database transactions cannot share an atomic transaction.

### Speed is a first-class acceptance criterion

The design must minimize **time to user-visible result** and **time to verified durable media**, measured separately.

1. Never wait for Cloud.ru synchronization before returning the existing Telegram/VK user-facing result. Cloud sync is asynchronous.
2. Preserve the current Youla → Telegram optimization: pass source URLs to Telegram rather than downloading and re-uploading through Render unless a benchmark proves a better route.
3. For Avito/Cian, avoid the current unnecessary Base64 expansion + Worker→Render→Cloud round trip when a secure presigned direct Worker→Cloud.ru upload can be used. Keep the local spool as the retry source.
4. Evaluate bounded parallelism for independent source-photo downloads and Cloud uploads. Do not parallelize VK photo publication (explicitly deferred by the user). Start with a conservative per-listing concurrency limit and tune from measurements; do not create an unbounded thread/task per image.
5. Reuse HTTP connections, cap total in-flight bytes, apply per-host and per-listing limits, and stream large files rather than buffering multiple full albums in memory.
6. Keep listing parsing, database persistence, and Telegram acknowledgement off the photo-sync critical path. A media-sync backlog must not block accepting another listing.
7. For the Youla→VK path, benchmark bounded parallel photo download separately from sequential VK upload; the download phase may be parallelized without changing the user-approved VK upload order.
8. Do not add a heavyweight broker or a second queue technology just for media if PostgreSQL can safely handle the expected throughput. Measure queue lag and database contention first.

### Benchmark plan — include the real VPN state

Use the same non-sensitive representative photo set (10 files across small/typical/large sizes), same Cloud.ru bucket/region once the user provisions it, at least five repeated runs per route, and test cold and warm connections.

Compare:
- Windows Worker in Russia with VPN enabled exactly as used during real work → Cloud.ru direct;
- Frankfurt Render staging → Cloud.ru direct;
- Telegram-originated media: Telegram `file_id` → Frankfurt Render download → Cloud.ru;
- only if operationally justified, Render → Windows Worker (VPN on) → Cloud.ru relay.

Record DNS, TCP connect, TLS handshake, per-file and album total duration, throughput, p50/p95, timeouts, retry count, CPU/memory, and end-to-end time to Cloud.ru HEAD/size/checksum verification. Record VPN full-tunnel/split-tunnel behavior, observed egress country/IP (do not persist the IP in project docs), DNS resolver, and whether Cloud.ru traffic traverses the VPN. Never disable VPN to obtain a misleading benchmark.

### Decisions deliberately not made yet

- Exact executor for Telegram-originated media beyond the current Render retrieval path.
- Exact concurrency limit and whether parallel downloads materially improve the user-visible flow.
- Whether to introduce a separate always-on Render worker/cron service or have the existing local Worker poll media jobs when online. The choice must account for Youla continuing to work while the PC is off.
- Whether to store temporary source bytes outside Telegram before Cloud verification. Any such design must not rely on Render ephemeral disk.
- No migration, Cloud.ru bucket, credentials, Render resource, or deployment is authorized by this audit.


## Additional worker and latency audit (2026-12-03)

### Current Worker scheduling behavior

- In team queue mode, the Windows Worker polls `/team-worker/claim`; the idle poll interval is clamped to 1–3 seconds (default 2 seconds). Thus the queue's idle pickup delay is bounded by the poll interval plus network/DB latency; it is not the former 10-second default.
- The Worker processes one listing job synchronously in its main loop. It starts a lease heartbeat thread while processing, but does not currently run multiple listing parsers concurrently. Do not add concurrent listing jobs until browser/profile safety, memory, and rate limits have been evaluated.
- The Worker also polls the existing catalog VK outbox before claiming the next parser job. A slow VK outbox step or long listing parse can therefore delay the next local listing job. Preserve fairness and measure this interaction before splitting executors.
- The Worker downloads at most 10 photos per listing. Cian photo downloads are sequential HTTP requests; Avito photo objects are read and Base64-encoded sequentially. The result is posted as one JSON payload to Render.
- Base64 expands binary payload size by roughly one third before JSON/HTTP overhead. The current path also buffers photo bytes and encoded strings in memory. A durable spool plus presigned direct upload can remove the Worker→Render photo-byte transfer from the long-term storage path, but must not remove the bytes needed for immediate Telegram/VK delivery until the new delivery contract is tested.

### Current user-visible latency implications

- Avito/Cian latency includes queue pickup, browser/parser work, sequential image downloads, Base64 conversion, one Worker→Render request, and platform delivery.
- Youla→Telegram avoids a Render image download/upload hop: Telegram fetches the source URLs while processing the Bot API media request. This is a valuable existing optimization; do not replace it with a slower extra relay without measurements.
- Youla→VK separately downloads photos on Render sequentially, then uploads them to VK. Bounded parallel download is a candidate optimization, while VK publication order remains unchanged.
- Cloud.ru durability must be asynchronous and must not add latency to the current user-visible send path. The exact point at which the system can safely acknowledge media durability is a separate status from successful listing delivery.

### Performance experiments to prioritize

1. Capture per-stage timings already available and add missing structured timings around source-photo download, byte size, Base64 conversion, Worker→Render transfer, Telegram/VK delivery, and queue wait. Avoid logging full URLs, tokens, photo contents, or VPN IP addresses.
2. Benchmark Cian's sequential download against a bounded pool (initial test concurrency 3, then 4/6 if stable), preserving original photo order and per-host throttling. Apply the same controlled experiment to Avito only after confirming its parser/browser photo objects are safe for concurrent reads.
3. Benchmark Youla→VK bounded parallel downloads separately from VK uploads. Do not change the sequential VK upload/publish sequence.
4. Measure payload memory and transfer size for 1, 5, and 10 photos. Compare current Base64 JSON against direct-to-Cloud presigned transfer for the durability path; immediate platform delivery must remain independent.
5. Measure queue wait and worker utilization while VK outbox jobs are present. If the single main loop creates head-of-line blocking, consider a separate bounded executor for the VK outbox, not multiple browser parsers by default.
6. Keep polling at its current 1–3 second bound unless measurements show it is a bottleneck; reducing it further may increase DB/network chatter without meaningful user benefit.
7. For every optimization, compare p50/p95 end-to-end time, not just individual request speed, and include CPU, memory, network failures, and retry rates.

No concurrency, polling, delivery, or storage code was changed during this audit.


## Read-only Cloud.ru orphan planning (2026-12-11)

- `media_orphan_planner.py` is a read-only candidate planner only; it has no delete operation and is not wired into the executor or a scheduled service.
- The complete reference inventory is the union of non-empty `storage_key` values in `media_assets` (migration 011) and `property_media` (migration 004). The latter is the canonical property-linked record. No other project table currently stores Cloud.ru media object keys.
- The planner lists only the `media/` namespace with S3 `ListObjectsV2`, following every continuation token. ListBucket denial, malformed/truncated pagination, S3 failures, and PostgreSQL failures abort planning; none are interpreted as an empty inventory.
- Default grace period: 30 days. This is intentionally much longer than the 3,600-second maximum media lease, the eight-attempt bounded retry policy (retry delay capped at 900 seconds), and the S3 client's bounded request retries/timeouts. It also leaves a conservative buffer for delayed PUT completion and later reconciliation. The period is explicit and can be increased by the caller.
- Each candidate reports key, size, LastModified and a fixed reason. Fresh objects and every key referenced by either table are excluded. This is not authorization to delete: a separate future design would still need a stable inventory snapshot, race-safe recheck immediately before deletion, and explicit approval. No Cloud.ru calls, database writes, or object deletion were performed while implementing or testing this planner.
