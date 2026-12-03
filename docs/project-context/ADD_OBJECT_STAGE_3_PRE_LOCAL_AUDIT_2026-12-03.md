# Add Object Stage 3 — pre-local integration audit (2026-12-03)

Status: **design/audit checkpoint only**. This document does not authorize applying migration 009, configuring Render, provisioning Cloud.ru, changing the Windows Worker, or replacing the current Base64 delivery path.

## Executive result

The Phase 0 server-side media foundation and a guarded local Worker HTTP contract are now implemented in code, but local Worker upload is **not yet end-to-end operational**. The API is disabled by default and has not been deployed or tested against a live bucket.

Implemented:
- media_assets / media_sync_jobs schema migration 009 (authored, not applied);
- PostgreSQL asset registration, queue, lease, retry, completion, and Telegram-draft reconciliation helpers;
- Cloud.ru S3-compatible private storage helpers, including short-lived presigned PUT/GET generation, SHA-256-bound PUT, HEAD verification, and bounded checksum-verified restore reads;
- a Frankfurt-compatible background executor for Telegram-originated media only;
- tests for repository state transitions, queue behavior, Cloud.ru SDK signing contracts, upload verification, and bounded restore reads.

Implemented in code after this audit:
- authenticated local Worker register, presign, complete, status, and restore-URL endpoints under /team-worker/media;
- a dedicated atomic repository transaction that verifies source/version/size/SHA/key, marks a direct upload READY, completes its upload_object job without fabricating a queue lease, and attaches property_media when linked;
- the MEDIA_LOCAL_UPLOAD_API_ENABLED kill switch, default false;
- route tests for authentication/feature gating, request validation, signed PUT headers, HEAD-before-commit, safe status output, and restore URL issuance.

Still not implemented or operational:
- background local Worker uploader/retry loop (register → presign → PUT → complete);
- integration of verified restore into the running Worker;
- a live Cloud.ru bucket compatibility test;
- Render media-worker configuration/deployment.

The existing /team-worker/complete/<job_id> path still accepts Base64 photo payloads and delivers them to Telegram. It must remain available until a separately tested feature-flagged cutover exists. Do not remove it as part of the API foundation.

## Local spool foundation — Phase 1 started

A new isolated module `local_media_spool.py` and tests `tests/test_local_media_spool.py` have been added to the PR branch. The primitives are now wired into `avito_worker.py` behind `LOCAL_MEDIA_SPOOL_ENABLED` (default false). When explicitly enabled, Worker persists local photo copies and the manifest before sending the unchanged Base64 payload to Render. It does not upload to Cloud.ru, and the active/default Base64 delivery path remains unchanged.

Implemented in this first slice:
- per-user durable default spool directory, overridable with an absolute `LOCAL_MEDIA_SPOOL_DIR`; no dotenv files are read by the module;
- opaque job directory names derived from SHA-256 of the queue job ID; manifests retain the job ID but contain only relative POSIX file paths;
- strict image validation (JPEG/PNG/WebP, 20 MiB per photo, 40 MP), SHA-256 and byte-size metadata;
- atomic photo writes and atomic JSON manifest replacement with file fsync and directory fsync where supported;
- idempotent repeat persistence; changed photo bytes/count/source require a new media version rather than silently overwriting a previous asset;
- restart discovery by scanning manifests; corrupt entries are left untouched for diagnosis;
- manifest path checks reject traversal, absolute/drive paths, symlink escapes, and references into another job's directory;
- atomic restore helper writes a temporary file, verifies exact size/SHA-256, then replaces the destination; failed restores preserve an existing destination;
- no automatic cleanup/deletion is implemented; retention policy and cleanup remain a separate guarded task.

Not yet done:
- add the background upload client (register → presign → PUT → complete) and restart retry scheduling;
- integrate verified restore into the Worker;
- Windows-specific runtime tests and VPN-on throughput tests.

The code is intentionally not activated: `LOCAL_MEDIA_SPOOL_ENABLED` defaults to false. No local Windows files were read or written and the Worker was not run. CI status for this spool slice must be recorded only after a runner actually executes the jobs; GitHub Actions returned immediate runner-less failures (runner ID 0, no steps), so those failures are infrastructure/startup results, not test results.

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

Issue a short-lived GET URL only for a READY asset after checking the caller is authorized and the object key/provider are server-owned. Prefer 300 seconds or less. The endpoint currently issues a short-lived GET URL after checking READY state and HEAD integrity. The future Worker must download to a temporary file in the spool directory, verify exact size and SHA-256, fsync, and atomically rename to the final relative path. The file is not considered restored before verification succeeds.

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

- Migration 009 is authored only and has not been applied.
- MEDIA_LOCAL_UPLOAD_API_ENABLED defaults to false in code; no Render environment values were read or changed in this work.
- Cloud.ru bucket and credentials have not been provisioned or tested live.
- No Render service, cron, or worker has been created or deployed.
- No Windows Worker or local file has been read or changed.
- No Telegram/VK API write has been performed by this phase.
- Frankfurt staging Auto Deploy remains OFF.
- Production and Oregon staging remain untouched.
- PR #173 remains Draft and unmerged; PR #172 remains separate and unmerged.
