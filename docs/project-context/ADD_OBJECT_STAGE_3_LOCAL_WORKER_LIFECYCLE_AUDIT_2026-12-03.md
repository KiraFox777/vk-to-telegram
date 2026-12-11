# Add Object Stage 3 — local Worker lifecycle and capacity audit (2026-12-03)

Status: historical review checkpoint for Draft PR #173. Update 2026-12-11: the reviewed media code has been selectively integrated into cumulative PR #245 (still Draft/Open/unmerged), with flags default-off. This remains a code/design audit only. Current owner-confirmed state (2026-12-11): the dedicated local staging Worker on the PC is OFF; existing Frankfurt Render Web Services are the staging infrastructure; no Render Background Worker is required or to be created. No local Windows Worker was started, no local files were read or changed, no Cloud.ru calls were made, no migration/deployment/configuration was changed, and no PR was merged.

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

### 2. Bounded uploader shutdown is implemented in the integration branch

The uploader now returns a LocalMediaUploaderHandle that owns its stop event and exposes stop() plus bounded join(timeout). The main Worker retains this handle, installs SIGINT/SIGTERM handlers, stops taking new jobs after a shutdown request, lets an already claimed job finish its normal completion/failure path, stops the lease heartbeat through the existing per-job finally, then signals the uploader and joins it for at most five seconds.

The main loop uses the shutdown event for idle and connection-backoff waits, so shutdown does not wait for a full polling interval. If the uploader is blocked in a network request beyond the grace period, the process does not wait indefinitely: the thread remains daemonized and the durable manifest plus deterministic object key/HEAD reconciliation preserve restart recovery.

Regression coverage was added for completing an already claimed job without claiming another, stopping and joining the uploader without waiting for its configured polling interval, and main-loop signal-handler restoration/uploader cleanup. CI on code-tested HEAD `d9566f70f6169282889a0a8a300a134eeee62da1` passed: Python suite 962 passed, 11 skipped, 38 subtests; py_compile passed; disposable PostgreSQL 16 migration chain 001–011 and media repository tests passed (2 tests). Staging acceptance connections and pool failure logs now suppress DSN-bearing exception text; the previously exposed credential still requires rotation. No local Worker was started and no runtime flags were enabled.

### 3. Worker flag combination can route a media manifest through the legacy endpoint

`process_job()` attaches `_local_media_manifest` when local spool and local upload flags are enabled, but this condition does not also require `TEAM_QUEUE_MODE`. The same function selects `/worker/complete` when team queue mode is disabled. Meanwhile, `main()` starts the uploader only when all three conditions are met (upload enabled, spool enabled, PostgreSQL team queue enabled), and otherwise only logs a warning.

Therefore, the combination `LOCAL_MEDIA_SPOOL_ENABLED=true`, `LOCAL_MEDIA_UPLOAD_ENABLED=true`, `TEAM_BOT_QUEUE_ENABLED=false` can persist local originals, attach the manifest to a legacy completion request, and leave the uploader stopped. The correction now gates manifest attachment and uploader startup through `local_media_upload_mode_enabled()`, which requires all three flags. Spool-only mode remains possible and does not attach a manifest. A parametrized test covers all eight boolean combinations. The integration-level flag matrix is covered by the successful CI run on `d9566f70f6169282889a0a8a300a134eeee62da1` (962 passed, 11 skipped, 38 subtests). The local media flags remain disabled pending runtime acceptance.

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

The invariant is that a local upload manifest is attached only when all three flags are enabled. Spool-only mode must never implicitly advertise cloud upload. The current regression test verifies the three-flag predicate for all eight combinations; endpoint/manifest integration behavior should remain part of the full Worker test suite.

### 4. Shutdown coordination is now covered by code and regression tests

The integration branch now implements the lifecycle contract: the main loop stops claiming after SIGINT/SIGTERM, completes a job already returned by claim, always stops that job's heartbeat, then signals the uploader and performs a five-second bounded join. The uploader stop event wakes its idle wait immediately. A blocked upload may outlive the grace period, but daemon-thread exit and the existing manifest/HEAD reconciliation keep restart recovery safe.

The remaining acceptance item is runtime verification on the actual Windows/VPN Worker after the local media feature is explicitly approved for activation. This code change does not enable any media flags or start a Worker.

### 5. Spool capacity guard is implemented; retention remains deliberately manual

The Worker now records total spool bytes, pending bytes, valid manifest count, oldest pending age, free disk bytes and estimated incoming bytes. Before writing another local copy it checks a configurable high-water limit and minimum-free-disk reserve. Defaults are 10 GiB maximum spool usage and 2 GiB reserved free space; setting either value to zero disables only that threshold.

When either threshold would be crossed, the Worker skips the optional local copy and logs the reason. The existing Base64 completion/Telegram delivery continues unchanged. A failure to inspect disk or spool usage also fails open for the local copy and preserves the existing delivery path.

No automatic deletion or retention cleanup is implemented. READY objects remain on disk until an explicit, verified retention policy exists; pending, retry_wait, failed_permanent, corrupt and unknown entries are never removed by this code. The remaining operational decision is to define an operator-reviewed retention/cleanup process before local media spool activation on the real Windows Worker.

### 6. T1 performance trade-off remains explicit

Spool persistence happens synchronously before the Render completion request. This gives a durable local original before user-visible delivery but adds disk write + image validation + SHA-256 work to T1. Uploading to Cloud.ru is separate and does not block delivery.

Do not move spool persistence into an untracked fire-and-forget thread: that would create a crash window where the listing is delivered but the source original was never durably spooled. Measure the synchronous cost on the actual Windows disk using representative 1/5/10-photo jobs before deciding whether a safer staged acquisition design is justified.

### 7. Queue lease recovery is fenced and bounded

The PostgreSQL claim transaction reclaims expired leases, moves exhausted jobs to dead-letter, makes retryable jobs eligible again, and claims one job with `FOR UPDATE SKIP LOCKED`. Completion and retry paths verify the lease owner and active lease before mutating the job. Direct local upload completion is a separate transaction and does not invent a background lease.

Static review did not identify a new queue correctness defect in the reviewed paths. The current integration head also passed the disposable PostgreSQL 16 workflow applying migrations 001–011 and running media repository tests (2 passed). This is not a substitute for staging/Cloud.ru acceptance.

## Next safe actions

1. Keep the local staging Worker and local media flags OFF until the staging Aiven credential exposure recorded in PR #205 is safely rotated and the exact database/queue identity used by the Frankfurt webhook-owner and Worker API is proven read-only.
2. Define an operator-reviewed spool retention policy. The capacity guard is implemented, but no automatic deletion is allowed; do not remove READY originals until remote verification, grace period and recovery rules are agreed.
3. Recheck the intended staging database migration ledger read-only after credential rotation. Disposable PostgreSQL CI does not prove the live staging migration state.
4. **Do not provision a Render Background Worker.** The current staging topology is the existing Frankfurt Render Web Services plus the dedicated local staging Worker on the user's PC (currently OFF). After credential rotation, DB/queue and Chrome/CDP isolation gates are satisfied and separately approved, configure `TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID` as the acceptance service ID and `RENDER_SERVICE_URL` as the exact acceptance URL; `worker_config.py` rejects missing/mismatched/test-FRA/Oregon targets. The repository example has a placeholder; do not edit the user's local `.env` or start the Worker. Use only the staging launcher and dedicated staging profiles; never reuse production Chrome profiles or production Worker configuration.
5. After those gates, schedule separately approved Windows/VPN/CDP/Cloud.ru acceptance. CAPTCHA remains manual. No production or staging mutations are authorized by this code work.

## Guardrails unchanged

Source PR #173 remains Draft/open as history; its code is selectively integrated into cumulative PR #245. Migration 011 remains unapplied. No Frankfurt/Oregon/production Render service, Aiven database, Cloud.ru resource, local Windows Worker, Telegram/VK API, or secret was touched.


### Flag-matrix code fix — 2026-12-03
- Added `local_media_upload_mode_enabled()` and applied it both when attaching `_local_media_manifest` and when starting the uploader. The predicate requires spool + upload + PostgreSQL team queue; spool-only mode remains available without advertising an upload manifest.
- Added parametrized regression coverage for all eight boolean combinations.
- Commits: `d8a9c74fdc8faa5caf0573782d4cb0e97f195b99` (Worker fix), `e4150510dcc56d735004738c66fbbcb2a845c0fb` (tests).
- Push-triggered Python workflow `47170361312` completed failure with job `steps: null`; no test-step evidence or downloadable logs are available. This is not a test assertion result. UI/cache and PostgreSQL workflows have not yet been observed for this exact head.
- No local Worker, deployment, migration, database, Cloud.ru, Telegram/VK API, or secret was touched.


### Integration-level flag routing regression — 2026-12-03

- Added test_process_job_flag_matrix_routes_endpoint_and_manifest for all eight combinations of spool, upload, and PostgreSQL team-queue flags.
- Unlike the existing predicate-only test, this drives process_job() with parser/network boundaries stubbed and asserts the actual completion endpoint, whether _local_media_manifest is attached, and whether local persistence is attempted.
- Expected invariant: the endpoint is selected solely by TEAM_QUEUE_MODE; the manifest is attached only when all three flags are true; spool persistence occurs whenever spool is explicitly enabled, including spool-only mode.
- Test commit: 9d0ff5a50d4872859696f1857662eb645daceb7f.
- This is authored regression coverage only. No local pytest execution has been performed; CI must execute it before claiming validation.
- Latest observed Actions runs for the prior head (0dc211c...) each ended with a failed job whose metadata had steps: null: Python 47170441221, UI/cache 47170441234, PostgreSQL 47170441293. No test-step execution is evidenced, and the root cause remains undetermined.
- No workflow YAML, Render resource, database, migration, Cloud.ru bucket, Windows Worker, local file, Telegram/VK API, or secret was changed or accessed.


### CI startup investigation — 2026-12-03
- Compared the failed PR checks against the last known successful Python run `46995781370` (job `143874672197`). The successful run has 9 recorded steps and downloadable runner logs, beginning with runner version/image provisioning and checkout.
- On the failing head `9d0ff5a50d4872859696f1857662eb645daceb7f`, Python `47171451035` (job `144485617488`), UI/cache `47171451036`, and PostgreSQL `47171451037` all failed within approximately 3–4 seconds, each with `steps: null`; Python retry attempt 2 (job `144487277463`) repeated the same pattern in approximately 3 seconds.
- Job-log downloads for both Python attempts return `BlobNotFound`; no runner log stream is available. The GitHub check metadata contains one annotation per failed job but no output summary/text through the available check-run response.
- Workflow YAML was inspected: all three jobs use `ubuntu-latest`; Python workflow is a simple checkout/setup-python/pip/pytest sequence, UI/cache similarly uses checkout/setup-python/pip/pytest, and PostgreSQL uses a standard postgres:16 service plus checkout/setup-python/pip/pytest. No custom self-hosted runner, environment approval, concurrency lock, or code-level preflight appears in these job definitions.
- The evidence localizes failure before any workflow step executes, consistent with a GitHub Actions job scheduling/hosted-runner provisioning or job initialization failure. It does NOT identify which GitHub-side subsystem failed; do not state a confirmed root cause and do not attribute it to application code or a specific runner outage.
- The retry was limited to the failed Python job; it reproduced the same no-steps/no-logs outcome. No workflow YAML was changed.
- Next diagnostic gate: wait for a normal GitHub-hosted runner allocation and rerun the same Python job; if repeated, capture the check annotation through GitHub UI/support because the available API/log endpoint does not expose it. Do not modify test code or workflows based only on this infrastructure-level symptom.
- No production/staging service, Render, database, migration, Cloud.ru, local Worker/files, Telegram/VK API, or secret was touched.
