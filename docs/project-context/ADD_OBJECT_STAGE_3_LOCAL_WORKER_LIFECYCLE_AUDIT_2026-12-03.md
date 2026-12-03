# Add Object Stage 3 — local Worker lifecycle and capacity audit (2026-12-03)

Status: review checkpoint for Draft PR #173. This is a code/design audit only. No local Windows Worker was started, no local files were read or changed, no Cloud.ru calls were made, no migration/deployment/configuration was changed, and no PR was merged.

## Reviewed paths

- `local_media_spool.py`: atomic source-photo writes, atomic manifest updates, restart discovery, path/symlink validation, checksum metadata and restore-to-file.
- `local_media_uploader.py`: one-photo-per-cycle upload, server registration, presigned PUT, completion, retry/HEAD reuse, terminal failure fallback and verified restore.
- `avito_worker.py`: synchronous spool persistence before Render completion and independent uploader daemon thread.
- `media_repository.py`: PostgreSQL job claim, expired-lease recovery, direct-upload completion and Telegram fallback queue behavior.
- `tests/test_local_media_uploader.py`: success, lost-response recovery, retry/HEAD reuse, backoff, permanent failure, restore integrity, terminal-state recovery, URL validation and empty-spool cases.

## Findings

### 1. Crash/restart recovery is designed coherently

- The local manifest records `uploading` before the PUT begins. If the process dies during or immediately after PUT, a subsequent cycle treats that state as uncertain and asks the server to HEAD-check the deterministic object key before issuing another PUT.
- The server grants READY only after checking object metadata/size and committing the asset/job state in PostgreSQL.
- The restore path obtains a short-lived URL only for a READY asset, streams the response, checks Content-Length when present, then verifies exact byte count and SHA-256 before atomic replacement.
- If the local process loses the completion response, the authenticated worker-job lookup recovers the draft and asset IDs and checks source/version/photo metadata before attaching them to the local manifest.
- The local uploader is sequential (one photo per cycle), so it does not add browser/parser concurrency or an unbounded in-flight memory queue.

These are static code findings. They do not replace Windows/VPN runtime acceptance or live Cloud.ru verification.

### 2. Daemon-thread shutdown is abrupt but recoverable

The uploader thread is marked daemon and its stop event is private to the thread starter; the main Worker does not retain a shutdown handle. A normal process exit can therefore terminate an in-flight upload rather than waiting for a graceful uploader stop.

This is not currently a data-integrity defect because the manifest is durably marked before PUT, the PUT uses a deterministic key and the next process can reconcile with HEAD. It can, however, create an avoidable interrupted transfer and delay the next retry. Before enabling the uploader on the Windows machine, add a small lifecycle improvement: retain the thread/stop handle, signal it on Worker shutdown, and join for a bounded grace period. Do not block indefinitely on network I/O; after the grace period, process exit remains safe through the existing restart protocol.

No lifecycle code change is made in this checkpoint because the latest workflow jobs report `steps: null`, and the corresponding downloadable job-log blobs are unavailable. This proves that no test-step evidence is available, but it does not prove whether the underlying cause is runner allocation, workflow setup, or another GitHub Actions failure. Changing thread lifecycle without executable regression coverage would reduce confidence.

### 3. Worker flag combination can route a media manifest through the legacy endpoint

`process_job()` attaches `_local_media_manifest` when local spool and local upload flags are enabled, but this condition does not also require `TEAM_QUEUE_MODE`. The same function selects `/worker/complete` when team queue mode is disabled. Meanwhile, `main()` starts the uploader only when all three conditions are met (upload enabled, spool enabled, PostgreSQL team queue enabled), and otherwise only logs a warning.

Therefore, the combination `LOCAL_MEDIA_SPOOL_ENABLED=true`, `LOCAL_MEDIA_UPLOAD_ENABLED=true`, `TEAM_BOT_QUEUE_ENABLED=false` can persist local originals, attach the manifest to a legacy completion request, and leave the uploader stopped. The safe correction is to gate manifest attachment on all three flags (or reject this configuration at startup), while keeping local spool-only mode explicit if it is intended. Add a configuration matrix test covering all eight boolean combinations and assert both endpoint selection and whether a manifest is attached. Until that is fixed, keep the local media flags disabled.

This is a static control-flow finding; the legacy endpoint's runtime handling was not exercised.


Expected configuration contract for regression coverage (S = spool, U = upload, T = PostgreSQL team queue):

| S | U | T | Expected behavior |
|---:|---:|---:|---|
| 0 | 0 | 0 | Legacy queue; no spool, no manifest, no uploader |
| 0 | 0 | 1 | PostgreSQL queue; no spool, no manifest, no uploader |
| 0 | 1 | 0 | Invalid upload configuration; no manifest, no uploader, explicit warning |
| 0 | 1 | 1 | Invalid upload configuration; no manifest, no uploader, explicit warning |
| 1 | 0 | 0 | Explicit spool-only mode; save local originals, no manifest, no uploader |
| 1 | 0 | 1 | Explicit spool-only mode; save local originals, no manifest, no uploader |
| 1 | 1 | 0 | Invalid combination; do not attach manifest to legacy endpoint; explicit startup warning |
| 1 | 1 | 1 | Full local-media mode; save originals, attach manifest to team endpoint, start uploader |

The invariant is that a local upload manifest is attached only when all three flags are enabled. Spool-only mode must never implicitly advertise cloud upload. The test should assert the selected completion endpoint, manifest presence, and uploader-start decision for every row.

### 4. Shutdown requires coordination at both Worker and uploader levels

`main()` currently runs an unconditional `while True` loop and does not install a process-stop event/signal path. The uploader starter returns a `Thread`, but the stop event remains private inside `start_uploader_thread()`. A complete graceful-stop change must therefore: expose a bounded stop method/handle from the uploader, let the main loop stop claiming new jobs, finish or safely abandon the current leased job, stop its heartbeat, signal the uploader, and join it for a bounded grace period. Do not join indefinitely while a network request is blocked; existing spool state and server reconciliation remain the crash-recovery fallback.

### 5. Spool capacity/retention is the main operational gap

The spool intentionally performs no automatic deletion. That protects originals from premature removal, but manifests and source photos accumulate indefinitely. On a continuously running Windows machine, disk exhaustion is a realistic operational risk even if Cloud uploads succeed.

Before enabling `LOCAL_MEDIA_SPOOL_ENABLED` on a real Worker, add and test:
- a configurable spool high-water mark / minimum free-disk threshold;
- a clear warning/metric for total spool bytes, pending bytes, oldest pending age and free disk;
- fail-open behavior when the threshold is reached: skip adding a new local copy and preserve the existing Base64/Telegram delivery path;
- an explicit retention/cleanup policy that only considers assets whose server status is READY and whose object has been verified, with a grace period and a recoverability rule;
- no cleanup of pending, retry_wait, failed_permanent, corrupt, or server-unknown entries without a separately defined operator workflow.

Do not implement automatic deletion until the policy is agreed and tested. A permanent-failure Telegram fallback does not itself prove that the local original is safe to delete.

### 6. T1 performance trade-off remains explicit

Spool persistence happens synchronously before the Render completion request. This gives a durable local original before user-visible delivery but adds disk write + image validation + SHA-256 work to T1. Uploading to Cloud.ru is separate and does not block delivery.

Do not move spool persistence into an untracked fire-and-forget thread: that would create a crash window where the listing is delivered but the source original was never durably spooled. Measure the synchronous cost on the actual Windows disk using representative 1/5/10-photo jobs before deciding whether a safer staged acquisition design is justified.

### 7. Queue lease recovery is fenced and bounded

The PostgreSQL claim transaction reclaims expired leases, moves exhausted jobs to dead-letter, makes retryable jobs eligible again, and claims one job with `FOR UPDATE SKIP LOCKED`. Completion and retry paths verify the lease owner and active lease before mutating the job. Direct local upload completion is a separate transaction and does not invent a background lease.

Static review did not identify a new queue correctness defect in the reviewed paths. This conclusion is not a substitute for the PostgreSQL integration workflow running on the current code head.

## Next safe actions

1. Diagnose the GitHub Actions job-start failure from available workflow metadata/settings, then obtain real Python, PostgreSQL and UI/cache results on the current PR head. Do not label it a runner-allocation failure without evidence.
2. Fix the local media flag matrix so a manifest can never be sent to the legacy `/worker/complete` path; add all-eight-combinations regression tests.
3. Add coordinated, bounded shutdown for the main Worker, lease heartbeat and uploader with tests.
4. Design spool capacity monitoring and retention rules; do not delete any data automatically until acceptance criteria are agreed.
5. Only after CI and code review, plan Windows/VPN and T1/T2 acceptance. Keep all local flags disabled until then.

## Guardrails unchanged

PR #173 remains Draft and unmerged. Migration 009 remains unapplied. No Frankfurt/Oregon/production Render service, Aiven database, Cloud.ru resource, local Windows Worker, Telegram/VK API, or secret was touched.
