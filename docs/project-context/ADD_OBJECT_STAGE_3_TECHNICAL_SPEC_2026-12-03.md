# Stage 3 — Technical implementation specification (2026-12-03)

> **Current-state correction 2026-12-11:** this specification is historical design, not an instruction to provision infrastructure. Code is integrated selectively in PR #245 (Draft/Open/unmerged), with migration `011_media_ingestion.sql`. The Frankfurt Web Services are the active staging topology; the standalone media executor is not wired into their web process, the local staging Worker is OFF, and a Render Background Worker must not be created. No Cloud.ru bucket, runtime activation, migration apply, secret or webhook change is authorized.

Status: **design proposal for review; not implementation approval**.

This specification turns the Stage 3 media-ingestion audit into an implementable plan. It is intentionally performance-first: listing delivery must not wait for object-storage synchronization. It also avoids introducing a new broker or paid infrastructure before measurements justify either.

## 1. Goals and non-goals

### Goals

- Preserve fast user-visible listing intake and delivery.
- Make media recoverable across Render restarts, Worker shutdowns, VPN outages, Telegram/API failures, and temporary Cloud.ru outages.
- Use Cloud.ru Evolution Object Storage as the durable binary store, with a private bucket.
- Keep PostgreSQL as the source of truth for media metadata, job state, checksums, and relationships.
- Keep Avito/Cian local parsing on the Windows Worker; keep Youla parsing and Youla→Telegram delivery server-side.
- Support Telegram editor-added media without requiring the Windows machine to be online.
- Make retries idempotent and bounded; prevent concurrent workers from corrupting state.
- Measure performance before tuning concurrency or adding services.

### Non-goals

- Do not change the already-approved sequential VK photo publication order.
- Do not move Youla parsing to the local Worker.
- Do not make the Cloud.ru bucket public.
- Do not put S3 secret keys on the Windows Worker.
- Do not introduce Redis, RabbitMQ, Kafka, or another broker for media at this stage.
- Do not use Render ephemeral disk as the only copy of accepted media.
- Do not apply migrations, provision Cloud.ru resources, change Render configuration, or deploy as part of this design task.

## 2. Source-specific intake paths

### Youla → Telegram

Current optimization to preserve:
- Render parses the listing and supplies source CDN URLs to Telegram Bot API `sendPhoto`/`sendMediaGroup`.
- Telegram fetches those URLs; Render does not download and re-upload the images on this path.
- After Telegram accepts the media, the response contains `file_id` values. Persist those values and message IDs in the draft.

Proposed hardening:
1. Persist an intake/event record and source URL manifest before sending the Telegram album, including stable event/idempotency key and ordered source URLs.
2. Record Telegram delivery attempt state before the external call.
3. On success, persist returned `file_id` values and message IDs, then enqueue media-sync work in the same PostgreSQL transaction as the reference update.
4. If the process crashes after Telegram accepted the album but before IDs were committed, mark delivery outcome as ambiguous; do not blindly resend. Reconcile from known Telegram message/update context if possible. If Bot API provides no safe way to recover the response, preserve the event for manual/retry policy and use source URLs only while they remain valid.
5. Cloud sync runs asynchronously and never blocks the existing user-facing Telegram response.

Important limitation: Telegram and PostgreSQL cannot share an atomic transaction. Exactly-once external delivery cannot be promised. The system should provide idempotent intent recording, explicit ambiguous state, and reconciliation—not claim exactly once.

### Youla → VK

- This is a separate path from Youla→Telegram.
- Current code downloads up to 10 photos on Render, sequentially, then uploads them to VK.
- Benchmark bounded parallel photo download (initial concurrency 3) while preserving the original photo order.
- Keep VK upload/publication sequential as already agreed.
- Do not wait for Cloud.ru synchronization before publishing to VK.
- Cloud sync may reuse the durable media job/source manifest, but it must not make VK delivery dependent on a new storage service during rollout.

### Telegram editor

- Draft photo edits continue to persist ordered Telegram `file_id` references and Telegram message IDs in PostgreSQL.
- Enqueue or refresh the media-sync job whenever the ordered photo set changes.
- Use a media-set version/generation so a late upload from an older edit cannot mark the current set ready.
- Keep file IDs until every corresponding object has passed Cloud.ru verification and any required downstream delivery has completed.
- Telegram Bot API download limits and inaccessible/expired source cases must be explicit failure states; do not silently mark media ready.

### Avito / Cian

Current path:
- Windows Worker downloads images, Base64-encodes them, and posts a JSON payload to Render.
- The Worker currently handles one listing job at a time; it polls the team queue every 1–3 seconds (default 2).
- Cian image downloads and current Avito photo preparation are sequential.

Proposed path:
1. Download each image to a durable local spool before considering the local acquisition complete.
2. Write a manifest atomically (temporary file then rename) with job ID, source, ordered photo index, byte size, MIME, SHA-256, local relative path, and upload state.
3. Obtain a short-lived presigned PUT URL from an authenticated Render endpoint. The Worker authenticates using its existing worker credential; it never receives the Cloud.ru secret.
4. Upload directly from the local spool to Cloud.ru. Use bounded concurrency and preserve order in the manifest; the object key is deterministic and scoped to an opaque media ID.
5. Ask Render to verify/commit the uploaded object. Server-side verification checks expected size and checksum using Cloud.ru-supported metadata/HEAD behavior; do not trust a successful HTTP PUT alone.
6. Retain the local spool until the server confirms verification and PostgreSQL records the durable object. Only then may local cleanup policy remove the file.
7. If the machine is offline, the spool and manifest remain. On restart, the Worker resumes pending/expired uploads without re-downloading source photos where local files remain.

Compatibility transition:
- Keep the existing Base64 transfer path available behind a feature flag during rollout.
- Do not remove the bytes needed for immediate Telegram/VK delivery until the new delivery contract has been validated.
- Avoid sending both Base64 and direct-upload copies in normal operation; dual-write only in a controlled staging experiment to compare correctness and latency.

## 3. Storage and database model (proposal; no migration authored here)

Prefer a separate media-ingest/job model rather than overloading `property_media` before a property exists.

### `media_assets` (logical model)

- `id` UUID primary key.
- `source_kind`: `youla`, `telegram_editor`, `avito`, `cian`.
- `source_ref`: opaque source event/draft/job reference; avoid storing credentials or signed URLs.
- `source_file_ref`: Telegram `file_id` or opaque local-spool reference, nullable.
- `object_provider`: `cloudru_s3`.
- `object_key`: deterministic opaque key, unique.
- `mime_type`, `byte_size`, `sha256`, `photo_index`.
- `status`: `source_pending`, `upload_pending`, `uploading`, `verify_pending`, `ready`, `retry_wait`, `failed_permanent`, `source_unavailable`.
- `media_set_id` and `media_set_version` to group an ordered snapshot.
- `created_at`, `updated_at`, `verified_at`.

### `media_sync_jobs` (logical model)

- `id` UUID primary key; `media_asset_id` FK.
- `status`: `pending`, `leased`, `retry_wait`, `succeeded`, `dead_letter`.
- `attempt_count`, `next_attempt_at`, `last_error_code` (sanitized), `last_error_at`.
- `lease_owner`, `lease_until`, `heartbeat_at`.
- `created_at`, `updated_at`, `completed_at`.
- Unique constraint on the logical idempotency key (asset + operation/version).

### `property_media`

Keep this as the property-facing relationship/order table. Link verified `media_assets` to a property only when the property/catalog record exists. Do not require a property ID at initial media intake.

### Transaction and claim rules

- Persist listing/draft state and media job intent in one PostgreSQL transaction whenever both are available in the same application request.
- Claim jobs with a single atomic SQL update/CTE using `FOR UPDATE SKIP LOCKED` or an equivalent conditional update; never SELECT then UPDATE without a guard.
- Lease expiry permits retry only for operations known to be safe/idempotent. For an ambiguous external operation, move to reconciliation rather than blind replay.
- Every state transition checks expected prior state and media-set version.
- Use bounded exponential backoff with jitter; distinguish retryable network/5xx/429 failures from permanent invalid-source/unsupported-file failures.
- Dead-letter records remain inspectable and can be manually retried after correcting the cause.
- A media set becomes `ready` only when every required asset in the active version is verified. Partial sets remain explicitly partial, not ready.

## 4. Cloud.ru access and object integrity

- Cloud credentials live only in Render secret configuration after the user provisions them.
- Use S3-compatible endpoint `https://s3.cloud.ru`, region `ru-central-1`, SigV4, private bucket.
- Render issues short-lived presigned PUT/GET URLs scoped to one object key, method, content type, and short expiry. Do not expose long-lived access keys to Worker.
- Validate object key scope server-side; never accept arbitrary bucket/key from the client.
- Use a random/opaque asset ID in object keys; do not put phone numbers, addresses, listing text, or Telegram IDs in keys.
- Verify byte size and SHA-256. S3 ETag is not universally a content MD5, especially with multipart upload; do not treat ETag as SHA-256.
- Start with single PUT for ordinary listing images. Multipart is a later optimization for genuinely large objects; do not add it to the first implementation without measured need.
- Private downloads use short-lived presigned GET URLs or server-mediated retrieval; never public ACLs.
- Cloud lifecycle/retention policy must not delete assets still referenced by active properties/drafts.

## 5. Queue execution and service topology

Initial preference: PostgreSQL-backed durable jobs, reusing existing repository claim/lease patterns.

Candidate executors:
- Render-side executor for Youla and Telegram-originated assets. It must not depend on the Windows PC.
- Existing Windows Worker for Avito/Cian local spool uploads when the PC is online.
- A Render cron/worker service is not automatically required. First establish whether a bounded executor in the existing Frankfurt service can reliably drain server-originated media jobs without blocking web requests. If process lifecycle/restarts or queue lag make this unsafe, evaluate a separate always-on Render background worker in a later decision.

Do not use the local Worker as the sole executor for Youla/Telegram media: the PC may be off. Do not make Avito/Cian acceptance wait for the local Worker to upload to Cloud.ru if the current delivery path can proceed from the local spool/Render transfer.

Keep media sync isolated from VK outbox delivery so a slow object-store request cannot starve VK or listing parsing.

## 6. Performance design and acceptance criteria

Measure two separate user outcomes:
- **T1 — user-visible acceptance/delivery:** from incoming link/callback to Telegram/VK result.
- **T2 — durable media completion:** from photo acquisition to verified Cloud.ru object and PostgreSQL `ready` state.

Cloud synchronization must not increase T1 in the normal path.

### Initial bounded concurrency candidates (benchmark values, not production defaults)

- Cian photo download: 3 concurrent requests per listing; compare 1, 3, 4, 6.
- Youla→VK photo download: 3 concurrent requests; preserve index order for sequential VK upload.
- Cloud.ru uploads: 3 concurrent objects per job initially; cap total in-flight bytes as well as request count.
- Avito: first profile read/serialization and browser object safety; then benchmark download/serialization concurrency. Do not assume parser photo objects are thread-safe.
- Local Worker listing jobs: remain single-flight initially because browser profile and source rate-limit safety are not established. Consider splitting VK outbox polling from parser work if measurements prove head-of-line blocking.

These values are experimental starting points only. Choose final values from p50/p95 latency, throughput, memory, CPU, retries, rate limits, and failure rates.

### Benchmark matrix

Use identical representative files (10 photos with small/typical/large sizes), at least five runs per route, cold and warm connection pools:
- Windows Worker in Russia with VPN enabled → Cloud.ru direct.
- Frankfurt Render staging → Cloud.ru direct.
- Telegram `file_id` → Frankfurt Render download → Cloud.ru.
- Optional Render→Worker relay only if direct routes fail or benchmark materially worse.

Record:
- queue wait and each processing-stage duration;
- DNS/TCP/TLS setup and reused-connection timings;
- per-photo and whole-set wall-clock time, throughput, p50/p95;
- payload bytes and Base64 overhead;
- peak memory/CPU, in-flight bytes;
- 429/5xx/timeouts, retries, and final verification latency;
- VPN full/split tunnel behavior and whether Cloud.ru traffic traverses the VPN. Never disable VPN for the test. Do not persist the actual egress IP in docs/logs.

Acceptance:
- no Cloud.ru wait on the user-visible path;
- no media marked ready before checksum/size verification;
- no loss of local Avito/Cian source copy before verified commit;
- Youla remains addable while the Windows PC is off;
- bounded memory and concurrency; no unbounded task fan-out;
- retries/restarts do not create duplicate media rows or mix media-set versions;
- performance changes must improve or preserve T1 p95 and must not destabilize parser/platform rate limits.

No numeric latency SLA is invented here; establish baseline first, then agree targets from measured data.

## 7. Failure and recovery matrix

| Failure | Expected behavior | Recovery |
|---|---|---|
| Windows PC off | Avito/Cian local jobs wait; Youla/Telegram server paths continue | Resume spool/queue when Worker starts |
| VPN outage | Direct upload pauses; local spool remains | Retry with backoff; resume after VPN recovers |
| Render restart | No reliance on ephemeral files for committed media | PostgreSQL job lease expires; source refs/local spool allow retry |
| Cloud.ru outage | User-facing listing delivery continues | Durable retry queue; local files retained |
| Telegram API failure | Preserve source URL or existing file refs and explicit attempt state | Retry only when outcome is known; ambiguous delivery reconciled |
| Crash after Telegram accepts album before DB commit | Do not blindly resend | Reconcile event/message context; keep explicit ambiguous state |
| Worker crash during PUT | Local spool remains; object may or may not exist | HEAD/checksum verify deterministic key, then retry idempotently |
| Expired presigned URL | No credential exposure | Request a fresh URL; reuse same asset/object key |
| Old media upload finishes after editor changes photos | Do not mark new set ready | Compare media-set version; old asset remains detached/orphan candidate |
| Telegram source unavailable / file too large | Do not silently drop | Explicit `source_unavailable` / permanent failure and operator-visible diagnostics |
| DB temporarily unavailable | Do not acknowledge durable commit without DB | Retry transaction; never delete source copy |

## 8. Implementation phases and gates

### Phase 0 — baseline and contract tests
- Capture current T1/T2-like timings for Youla, Avito, Cian, and Telegram editor.
- Add unit/contract tests for media state machine, idempotency key, lease expiry, version mismatch, retry classification, and Cloud.ru presigned URL generation using mocked S3 client.
- Confirm exact Cloud.ru SDK behavior for presigned PUT, signed content-type, HEAD, metadata/checksum, and private GET using official docs and a non-production test bucket only after the user provisions it.
- No migration or resource creation.

### Phase 1 — schema and server-side intake
- Author migration for media assets/jobs and schema contract tests.
- Add transactional enqueue from Youla and Telegram editor flows.
- Implement bounded Render-side executor for server-originated media; no user-visible wait.
- Add observability and reconciliation for ambiguous Telegram send outcomes.
- Migration application and staging validation require separate explicit approval.

### Phase 2 — Worker spool and direct upload
- Implement durable local spool/manifest with atomic writes and restart recovery.
- Add authenticated presign/commit API.
- Add direct Cloud.ru upload with bounded concurrency, verification, and safe cleanup.
- Keep legacy Base64 delivery behind a compatibility flag until staging parity is proven.

### Phase 3 — measured optimization and rollout
- Benchmark bounded parallel downloads and Cloud uploads under real VPN conditions.
- Tune concurrency and connection pools from p50/p95, memory, CPU, and retry data.
- Evaluate executor isolation only if queue lag or head-of-line blocking is observed.
- Stage deploy and migrations only after explicit approval; production rollout is a separate explicit decision.

## 9. Explicit decision gates

Before implementation begins, confirm:
1. The proposed logical split between `media_assets`, `media_sync_jobs`, and `property_media`.
2. Whether Youla/Telegram server-originated media may be synchronized by a Render-side executor (independent of the local PC).
3. Whether a separate Render background worker is acceptable if measurements show the web process is not a reliable executor.
4. Cloud.ru bucket/account provisioning and budget limits remain user-controlled and are not part of this PR.

This document is a technical proposal. It does not authorize code changes, migrations, Cloud.ru provisioning, Render resource creation/configuration, deployments, or production changes.
