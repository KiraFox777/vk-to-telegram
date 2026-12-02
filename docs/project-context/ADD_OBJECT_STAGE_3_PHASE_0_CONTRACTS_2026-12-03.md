# Add Object Stage 3 — Phase 0 contracts (2026-12-03)

Status: **implementation work in an isolated feature branch; no live storage, DB, or deployment operations.**

## Scope completed

- Added `media_contracts.py`: pure lifecycle transition rules, opaque/version-scoped idempotency keys, retryable HTTP classification, bounded exponential retry ceiling, and explicit expired-lease recovery actions.
- Added `media_storage.py`: injectable S3-compatible presigned PUT/GET helpers and HEAD verification against object size plus SHA-256 user metadata. The helper deliberately does not create clients, read credentials, or perform implicit network calls.
- Added mocked/SDK-local tests using boto3 + botocore Stubber. Presigned URL signing is generated locally by the SDK; HEAD calls are intercepted by Stubber.
- Added `boto3>=1.35,<2` dependency for the selected S3-compatible SDK path.

## Important storage boundary retained

This phase does **not** implement or replace the durable local media spool. The agreed target remains:

1. Avito/Cian originals are written to a durable local spool on the Windows Worker machine before the acquisition is considered complete.
2. The spool has an atomic manifest (temporary write + rename), ordered file references, byte size, MIME type and SHA-256; it survives Worker/process restart and VPN/Cloud.ru outages.
3. Cloud.ru is a second durable copy. A local file is eligible for cleanup only after server-side object verification and PostgreSQL commit are confirmed.
4. Youla and Telegram-originated media remain independent of the Windows PC. Their server-side ingest/sync path must not wait for the local Worker.
5. PostgreSQL remains the metadata/job/source-of-truth database; image bytes do not go into PostgreSQL.
6. No Render ephemeral filesystem is treated as durable storage.

The tests include a local-spool lease-recovery contract, but do not yet create directories, manifests, files, cleanup jobs, or recovery loops. Those belong to the dedicated Worker spool implementation phase.

## Validation boundaries

- No live Cloud.ru bucket/account, credentials, PUT/GET/HEAD request, or storage resource was used.
- No PostgreSQL migration was authored or applied in this phase.
- No Render service/configuration/deploy was changed; Frankfurt Auto Deploy remains OFF.
- No Worker was run; no Telegram/VK API write occurred.
- Production and Oregon staging remain untouched.

## Pending Phase 0 work

- CI passed on exact branch HEAD `85df4ff9aab726e7be63dcdc13a6c7c3fa8463ab`: GitHub Actions run [46982217850](https://github.com/KiraFox777/vk-to-telegram/actions/runs/46982217850), **602 passed, 38 subtests passed**, compile step passed. An earlier intermediate run failed only because it preceded the boto3 requirements commit; the corrected full run above is green.
- Capture real T1/T2 baseline measurements from representative staging/local runs. No latency figures are invented in this report.
- Verify Cloud.ru-specific compatibility against a user-provisioned non-production bucket only after separate authorization. SDK-local signing tests do not prove the live provider's behavior.
- Add a dedicated, separately reviewed local spool design and tests for atomic manifest persistence, restart recovery, checksum revalidation, disk-full handling, and safe cleanup gating.

## Next gate

Review the contract tests and CI result. Only after that should Phase 0 baseline instrumentation be added. Schema, live bucket tests, Render changes, migrations and deployment remain separate approval gates.
