# Add Object Stage 3 — pre-local integration audit (2026-12-03)

Status: **implementation and audit checkpoint**. Code is selectively integrated into cumulative PR #245 (still Draft/Open/unmerged), default-off, and not operational; this document does not authorize migration, resource provisioning, deployment, or local runtime changes. This document does not authorize applying migration 011, configuring Render, provisioning Cloud.ru, changing the Windows Worker, or replacing the current Base64 delivery path.

## Executive result

The Phase 0 server-side media foundation, guarded local Worker API, local spool, and a first background uploader are now implemented in code on cumulative PR #245; originally developed on Draft PR #173. They are **not deployed, enabled, or end-to-end operational**. No live Cloud.ru bucket test or Windows runtime test has been performed.

Implemented:
- media_assets / media_sync_jobs schema migration 011 (authored, not applied);
- PostgreSQL asset registration, queue, lease, retry, completion, Telegram-draft reconciliation and property linking;
- Cloud.ru S3-compatible private storage helpers, short-lived presigned PUT/GET generation, SHA-256-bound PUT, HEAD verification and bounded restore reads;
- Frankfurt executor for Telegram-originated media only;
- authenticated local Worker register, presign, complete, status, restore-URL and worker-job recovery endpoints under /team-worker/media;
- atomic direct-upload completion transaction, with source/version/size/SHA/key verification and property_media attachment;
- local spool and one-at-a-time background uploader with persistent retry backoff and restart recovery;
- local originals are registered against the Telegram draft before the album is shown; Telegram ingestion skips photo slots already covered by active local assets. Failed local slots remain eligible for Telegram fallback during reconciliation.

The API kill switch `MEDIA_LOCAL_UPLOAD_API_ENABLED`, Worker spool flag `LOCAL_MEDIA_SPOOL_ENABLED`, and Worker uploader flag `LOCAL_MEDIA_UPLOAD_ENABLED` all default to false. The uploader additionally requires PostgreSQL team queue mode. No Render or Worker flags have been enabled.

Still not operational:
- a live Cloud.ru bucket compatibility test and VPN-on throughput benchmark;
- Windows runtime/restart/long-offline acceptance;
- Frankfurt Render media-worker configuration/deployment for the separate Telegram-originated queue.

The existing /team-worker/complete/<job_id> Base64 photo delivery path remains unchanged and must remain available until a separately tested feature-flagged cutover exists. The local uploader runs in a separate daemon thread and never blocks the normal listing delivery request while Cloud.ru PUT/HEAD/GET is in progress. Spool persistence itself is synchronous before the Render completion request so local durability exists before delivery; it can add local disk-write latency to T1 and must be measured on the Windows machine. If local spool persistence or local intent registration fails, the existing Telegram path remains the fallback.

## Local spool and uploader — Phases 1–2 in code

The new modules are `local_media_spool.py` and `local_media_uploader.py`; Worker integration is behind explicit flags in `avito_worker.py`.

Implemented:
- per-user durable default spool directory (`%LOCALAPPDATA%\\KiraF\\media-spool` on Windows), overridable with an absolute `LOCAL_MEDIA_SPOOL_DIR`; no dotenv files are read;
- opaque job directory names derived from SHA-256 of the queue job ID; manifests contain relative POSIX file paths only;
- JPEG/PNG/WebP validation, 20 MiB per-photo cap, 40 MP guard, SHA-256 and exact byte-size metadata;
- atomic photo writes and atomic manifest replacement with file fsync and directory fsync where supported;
- serialized in-process manifest mutations, idempotent repeat persistence, retry counters and persisted bounded exponential backoff;
- path checks reject traversal, absolute/drive paths, symlink traversal, cross-job references and manifest-file restore targets;
- restart discovery and automatic restore of missing/corrupt local originals from READY Cloud.ru objects using the authenticated restore-URL endpoint; download is streamed and atomic replacement verifies exact size/SHA-256; no automatic deletion/cleanup;
- server creates the Telegram draft and registers local upload intents before the album is visible. Only metadata (not local paths or photo bytes) is added to the existing completion request;
- local originals use stable worker-job/photo-index/version idempotency. The same source/version is immutable; changed photos require a new worker job ID;
- uploader uses the existing worker secret only for Render API calls, then sends each photo directly to Cloud.ru with a 300-second signed URL. Cloud credentials never leave Render;
- one photo is processed per uploader cycle (one in-flight PUT or restore), with a separate daemon thread, 5–120 second poll interval, bounded network timeouts, persisted exponential upload retry, and no effect on parser/browser concurrency;
- after successful Cloud.ru PUT the server verifies HEAD size/SHA-256 before marking the asset READY; on retries after an uncertain PUT, the server first HEAD-checks the deterministic object key and commits an already-matching object READY without a repeat PUT (no extra HEAD on the first attempt);
- if the Worker loses the completion response or restarts before saving the draft ID/asset IDs, the authenticated worker-job endpoint recovers both, but exposes them only after the queue job is `done`; while Telegram delivery is `sending` the uploader cannot start Cloud.ru PUT and compete with T1;
- Telegram photo-file ingestion skips slots with a non-terminal local asset. A permanent local failure is marked in PostgreSQL and the same transaction queues Telegram file_id fallback and links it to an already-saved property where applicable.

Operational requirements:
- server: `TEAM_BOT_QUEUE_ENABLED=true` and `MEDIA_LOCAL_UPLOAD_API_ENABLED=true`;
- local Worker: `TEAM_BOT_QUEUE_ENABLED=true`, `LOCAL_MEDIA_SPOOL_ENABLED=true`, `LOCAL_MEDIA_UPLOAD_ENABLED=true`, and the existing Worker URL/secret configuration;
- optional `LOCAL_MEDIA_SPOOL_DIR` must be an absolute durable path; `LOCAL_MEDIA_UPLOAD_POLL_SECONDS` defaults to 15 and is bounded to 5–120;
- provision the private Cloud.ru bucket and configure its credentials on the server before enabling the flow. Do not put Cloud.ru credentials on the Windows Worker.

The flags remain disabled. No local Windows files were read or written and the Worker was not run. Windows runtime/restart/long-offline tests and VPN-on performance benchmarks remain deferred. Current GitHub Actions attempts ended before runner allocation (runner ID 0, zero steps); they are infrastructure/startup failures, not test results. The last confirmed green baseline is the earlier server-side code head `3148eb4...`; it does not validate the subsequent local spool/uploader changes.

## Follow-up code review — 2026-12-03

A focused review of the newly connected local uploader and fallback paths found and fixed several defects before any live enablement:

1. **Local intent registration had an unbound variable.** `enqueue_local_media_assets()` built its result list by iterating an undefined `selected` name. That would have raised `NameError` inside the transaction, causing the server to fall back to Telegram and never register local uploads. Fixed to iterate the normalized local asset set; the existing repository unit test exercises the batch path.
2. **Partial Telegram fallback could raise `KeyError`.** `enqueue_media_assets()` correctly filtered Telegram file IDs for photo slots already covered by active local assets, but then built results using the unfiltered list. With mixed local-success/local-failure slots, it could look up filtered-out keys. Fixed to return and enqueue only the selected fallback slots; added a regression test for a partially covered album.
3. **Restart after terminal failure could retry forever.** If PostgreSQL had already marked an asset `failed_permanent` but the Worker crashed before saving that state locally, the uploader would try to presign again on every cycle. It now mirrors the server terminal state immediately; added a restart regression test.
4. **Uploader accepted a symlinked spool root.** The spool writer rejected a symlink root, but the uploader resolved it before checking. It now rejects the symlink before resolution; added a regression test.
5. **Recovery could mix media versions.** The worker-job recovery endpoint can return several immutable versions for a job reference. Recovery now filters to the manifest's version before matching photo indexes; added a mixed-version fixture.
6. **Retry metadata edge and Cloud HEAD contract.** Retry counters now saturate at the manifest validation limit. Clarified that HEAD helper returns false for missing *or mismatched* objects while propagating auth, missing-bucket, and network errors; added a mismatch test.

These are code-level fixes only. GitHub Actions for the latest branch commits still terminate before runner allocation (runner ID 0, no steps), so none of these new regression tests can yet be claimed as executed. No database, Render, Cloud.ru, Telegram/VK, or Windows runtime operation was performed.

## Code audit findings and constraints

### Existing worker authentication

team_worker_api.py already authenticates internal Worker requests through X-Local-Secret using constant-time comparison. X-Worker-ID is an attribution/lease identity, not a substitute for the shared secret. New media routes must use the same authorization guard and must not echo or log either header.

New media routes must:
- require POST for mutations;
- accept JSON objects only, reject malformed/oversized requests;
- return generic error messages without exception text, URLs, object keys containing private data, or credentials;
- cap every list and string field;
- never accept a bucket name, storage provider, object key, arbitrary URL, ACL, or public-access option from the Worker;
- derive the storage key on the server from the UUID asset ID and media version;
- verify source platform is exactly avito or cian for the local upload route;
- avoid returning source_reference or private DB metadata to the Worker.

### Registration must reject idempotency collisions

enqueue_media_asset() is idempotent by (source_platform, source_ref_key, media_version). This audit identified that its original conflict path could silently return an existing asset for a different payload. The helper has now been hardened: a retry fills previously missing MIME/size/checksum metadata, accepts matching immutable metadata, and raises MediaRepositoryError when non-null MIME, size, or SHA-256 values conflict. The conflicting request does not enqueue a second job. A regression test covers the conflict branch. The future API must preserve this behavior and map the repository conflict to HTTP 409.

The API derives source_ref_key itself as a namespaced SHA-256 over (source_platform, worker_job_id, photo_index, media_version). The Worker does not supply an arbitrary source key. Never use the file checksum alone as the unique source key: two distinct listing photos may have identical bytes but distinct order/ownership.

### Direct-upload completion has its own transaction

The current complete_media_sync_job() is lease-fenced for background workers. A local Worker uploading directly to Cloud.ru does not own a Render queue lease, so the API does not call that function with a fabricated worker ID.

The new complete_direct_media_upload() repository transaction:
1. lock the media_assets row and its upload_object job;
2. verify source platform, media version, expected size, SHA-256, current status, and deterministic storage key;
3. accept an identical already-READY completion as an idempotent duplicate;
4. reject a different checksum, size, version, or key without changing state;
5. set asset storage metadata/status/ready timestamp and mark only its matching pending/retry upload job succeeded in the same transaction;
6. attach to property_media only if a property is already linked, preserving sort order and existing uniqueness rules;
7. return a minimal result, never a presigned URL.

If Cloud.ru HEAD succeeds but PostgreSQL commit fails, the object remains private and deterministic. The Worker retries the completion call; the server repeats HEAD and commits. Do not delete the object on a transient database failure.

## Implemented local Worker API v1 contract (disabled by default)

The endpoints are implemented under the existing /team-worker blueprint and require the existing shared-secret authentication. They additionally require TEAM_BOT_QUEUE_ENABLED and MEDIA_LOCAL_UPLOAD_API_ENABLED=true. The latter defaults to false in code. No Render environment values were read or changed in this work. The server derives the opaque source key from source platform + worker job ID + photo index + version; the Worker cannot choose the database idempotency namespace.

### 1. Register an upload intent

POST /team-worker/media/register

Request fields:
- source_platform: avito or cian;
- worker_job_id: opaque stable job reference, bounded and non-URL;
- photo_index: integer 0–9;
- media_version: positive integer, default 1;
- mime_type: allowlist image/jpeg, image/png, image/webp;
- size_bytes: positive integer within the configured per-photo limit;
- checksum_sha256: 64 lowercase hexadecimal characters;
- sort_order: integer 0–9;
- optional draft_id: bounded opaque identifier.

Do not send absolute local paths, Windows drive letters, file bytes, source URLs, Cloud.ru credentials, or object keys.

Response: asset_id, asset_status, and queued. Repeated identical registration returns the same asset ID through repository idempotency. A conflicting MIME/size/SHA for the same source key/version returns HTTP 409. No Cloud.ru URL is issued by registration.

### 2. Issue or renew a direct PUT URL

POST /team-worker/media/<asset_id>/presign

The server loads the asset and validates it is a local Avito/Cian asset in an upload-eligible state. The object key is derived server-side:

media/<asset_uuid>/v<media_version>/original.<validated_extension>

The server signs exactly:
- HTTP method PUT;
- fixed private bucket and derived key;
- allowlisted Content-Type;
- x-amz-checksum-sha256 for the registered SHA-256;
- x-amz-meta-sha256 for the same digest.

Return the URL, exact required headers, and expiry. Recommended application expiry: **300 seconds**. The URL is a bearer capability: never log it, persist it, put it in Telegram, or include it in exceptions. A renewed URL must have the same immutable object key, content type, and checksum.

### 3. Confirm an upload

POST /team-worker/media/<asset_id>/complete

The server performs HEAD against its configured private bucket and derived key. It checks content length and SHA-256 metadata against the immutable registered intent. Only then does it call complete_direct_media_upload(), which atomically completes the pending upload_object job and marks the asset READY. Identical repeated completion is accepted.

The endpoint must not trust a Worker claim that PUT succeeded. A missing object returns a retryable conflict/not-ready response; a mismatched object is not marked READY and is surfaced for controlled retry/investigation.

### 4. Read status

GET /team-worker/media/<asset_id>

Return only: asset ID, source platform, version, status, size, checksum, sort order, timestamps, and a safe error category. Do not expose source references, internal job IDs, SQL errors, object key, or credentials.

### 5. Restore access

POST /team-worker/media/<asset_id>/restore-url

Issue a short-lived GET URL only for a READY asset after checking the caller is authorized and the object key/provider are server-owned. Prefer 300 seconds or less. The endpoint issues a short-lived GET URL after checking READY state and HEAD integrity. The implemented local Worker uploader downloads to a temporary file in the spool directory, verifies exact size and SHA-256, fsyncs, and atomically renames to the final relative path. The file is not considered restored before verification succeeds.

### 6. Recover a job after a lost Worker response

GET /team-worker/media/job/<worker_job_id>

Returns the draft ID and safe per-photo asset metadata (asset ID, index, version, MIME, size, SHA-256, order, and status). It never returns storage keys or source references. The Worker uses this endpoint after restart if it lost the successful /team-worker/complete response before persisting draft/asset IDs locally.

### 7. Report a permanent local upload failure

POST /team-worker/media/<asset_id>/fail

Accepts only a bounded safe `error_category` slug. The server marks the local upload asset failed_permanent and its upload_object job dead_letter. In the same PostgreSQL transaction it enqueues Telegram file_id fallback for the failed draft photo slot and links the fallback asset to an already-saved property when applicable. Transient errors must not use this endpoint; they remain local retry_wait with persisted exponential backoff.

## Presigned URL threat model

Cloud.ru documents support for x-amz-checksum-sha256 on PutObject. The existing adapter signs the checksum and content type and uses HTTPS/SigV4. AWS S3 presigned-URL documentation highlights two important properties that must be treated as applicable design risks unless Cloud.ru testing proves otherwise:
- a presigned URL is a bearer credential and can be reused until expiry;
- a PUT to an existing key replaces the object at that key.

Mitigations:
- URLs are short-lived and never logged or stored;
- the signed SHA-256 and content type bind a URL to the exact registered payload;
- keys are immutable per asset UUID and media version;
- a changed image requires a new media version and therefore a new key;
- no user-supplied object key or bucket is accepted;
- the bucket remains private; no ACL/public-read headers are signed;
- READY is granted only after server-side HEAD verification and PostgreSQL commit;
- no object deletion is performed as part of retry or completion.

Official references checked on 2026-12-03:
- Cloud.ru request headers / PutObject checksum support: https://cloud.ru/docs/s3e/ug/topics/api__headers-request
- Cloud.ru SigV4 and presigned URL format: https://cloud.ru/docs/s3e/ug/topics/api__aws-sig-v4
- AWS presigned URL behavior and expiration: https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html
- AWS presigned upload behavior and replacement semantics: https://docs.aws.amazon.com/AmazonS3/latest/userguide/PresignedUrlUploadObject.html

The AWS references are used for protocol threat-model guidance, not as proof that Cloud.ru has identical edge behavior. Cloud.ru live validation remains mandatory before enabling this path.

## Local spool contract — still deferred

The future Worker implementation must:
- write the source photo to a durable spool before acknowledging local acquisition;
- write a manifest through manifest.tmp + fsync + atomic rename;
- store only relative paths inside the manifest;
- include opaque job/asset IDs, source, photo index/order, size, MIME, SHA-256, media version, and upload state;
- resume incomplete entries after restart and regenerate expired presigned URLs;
- keep the local copy until the server confirms READY and HEAD verification is complete;
- never delete on a timeout, lost response, or merely successful PUT;
- use VPN-aware bounded retries without persisting or logging egress IP;
- use bounded concurrency (start at 1, benchmark 2 and 3) with a total in-flight byte budget, not only a task-count limit;
- keep Youla server-side and independent of the local Worker;
- preserve the existing Base64 path behind an explicit feature flag until acceptance is complete.

Restore must reject absolute paths, .., drive-letter paths, symlink escapes, and destination paths outside the configured spool root. Restore writes must use a temporary file in the destination directory and atomic replacement only after size/hash verification.

## Acceptance test matrix before cutover

### API and authorization
- missing/wrong secret → 401; no database or Cloud.ru access;
- malformed JSON, unknown fields, oversized values, unsupported MIME → 400;
- unknown asset, Telegram/Youla asset, or wrong version → no presign/restore URL;
- duplicate identical register → same asset ID, no duplicate job;
- same source key with different size/hash/MIME → 409, no mutation;
- repeated completion after READY → idempotent success;
- foreign asset ID and invalid worker identity do not leak asset metadata.

### Cloud.ru contract
- correct signed PUT succeeds with required headers;
- omitted or altered checksum/content type fails;
- URL expires and can be renewed without changing key/checksum;
- repeated PUT with same signed payload is harmless;
- HEAD missing object is not READY;
- wrong size or checksum metadata is not READY;
- auth/bucket errors are not mistaken for missing object;
- GET restore rejects oversized, truncated, or checksum-mismatched streams.

### Crash and recovery
- crash after spool write but before manifest rename;
- crash after manifest rename but before register;
- crash after register but before PUT;
- crash during PUT;
- crash after PUT but before completion request;
- PostgreSQL unavailable after successful HEAD;
- expired presigned URL and VPN interruption;
- Worker restart with multiple pending manifests;
- concurrent duplicate completion requests.

### Performance
Benchmark Worker→Cloud.ru with VPN enabled on the actual local machine, using the same representative image set and at least five repetitions per configuration. Compare concurrency 1/2/3 with a total in-flight byte cap. Record p50/p95 upload and verified-completion latency, throughput, retries, CPU, and peak memory. Do not record egress IP. Do not optimize the Telegram user-visible path (T1) by delaying it for Cloud sync; Cloud sync is T2.

## Current gates — unchanged

- Migration 011 is authored only and has not been applied.
- MEDIA_LOCAL_UPLOAD_API_ENABLED defaults to false in code; no Render environment values were read or changed in this work.
- Cloud.ru bucket and credentials have not been provisioned or tested live.
- No Render service, cron, or worker has been created or deployed.
- No Windows Worker or local file has been read or changed.
- No Telegram/VK API write has been performed by this phase.
- Frankfurt staging Auto Deploy remains OFF.
- Production and Oregon staging remain untouched.
- PR #173 remains open/Draft as source history; its code has been selectively integrated into PR #245. PR #172 remains open as the design/documentation source.

## 2026-12-03 follow-up audit after local uploader implementation

- Review found one deterministic test defect: `tests/test_local_media_spool.py` wrote the UUID `11111111-1111-4111-8111-111111111111` into the manifest but asserted `asset-123`. Corrected in commit `1378ff0e73ff14aa2a0b602e6443e002558d54b9`.
- Actions were triggered for the fix commit. Python, PostgreSQL integration and UI/cache jobs all terminated before any runner steps were exposed; treat validation as blocked, not passed and not a test-level failure.
- The current implementation remains default-off. No local Worker was run, no local files were accessed, no live Cloud.ru call was made, no migration was applied, and no Render service/config was changed.
