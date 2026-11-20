# Strict read-only staging Aiven schema audit — 2026-11-20

## Status

- PR #112: [ci: add strict read-only staging Aiven schema audit](https://github.com/KiraFox777/vk-to-telegram/pull/112), OPEN / DRAFT; not merged.
- Branch: `audit/staging-aiven-schema-contract-20261120`.
- Кодовый checkpoint до финальной сверки документации: `a716cb83c331b5ced2a0e72ad47540a45fec6857`.
- Base: `main` at `f15e306eef8a7e2cc401771e4ea62934df5d6424`.
- CI run [#44648051829](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44648051829), run 1039: **success** на кодовом checkpoint выше; pytest и compile прошли.
- Последующий PR snapshot `98d8a7df77ddb980bead43551541f57da7da79ed` прошёл оба CI на точном SHA: [#44648700477](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44648700477) и [#44648703118](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44648703118), оба **success**.

## What the PR adds

- A manual-only `.github/workflows/staging-aiven-schema-audit.yml` workflow, guarded to run only from `main` and only with exact confirmation `RUN_STRICT_STAGING_AIVEN_SCHEMA_AUDIT`.
- An explicit endpoint guard for the approved staging Aiven `defaultdb`; credentials are masked and not printed.
- A Python read-only contract auditor covering expected public tables and columns (data type and nullability), required PK/FK/UNIQUE/CHECK constraints, key column order and FK target/delete action, required indexes and index health, and migration ledger versions/checksums.
- Unexpected public tables and columns, missing objects, invalid/unvalidated objects, unknown/pending migrations and checksum drift are reported as failures.
- The auditor starts a transaction and executes `SET TRANSACTION READ ONLY`; it does not apply migrations or issue DDL/DML.
- The regular Python CI compiles the audit script. CI does not connect to Aiven.

## Review correction

Code review found that PostgreSQL's array subquery for `confkey` could yield an empty array for non-FK constraints, which would be confused with a missing FK target in signature comparison. The query now explicitly returns SQL NULL when `confrelid = 0`. The correction is included in the latest head and CI run #1039 passed afterward.

## Known limitation

CHECK-constraint and index definitions are compared using normalized required semantic fragments rather than a full parsed PostgreSQL expression tree. This catches missing required fragments and common drift, but is not a proof of full Boolean equivalence or exact index expression/order. Treat this as a strict structural contract audit with this documented limitation, not a formal SQL equivalence verifier.

## Approval gates and safety

- PR #112 has **not** been merged; merge requires the user's separate explicit approval.
- The strict staging audit workflow has **not** been dispatched. A separate explicit approval is required before it connects to staging Aiven, even though the transaction is read-only.
- No database changes, migrations, Render deploy, production DB access, parsers, Chrome, Worker loop, live Telegram/VK APIs, or feature-flag changes were performed during PR/CI work.
- `TEAM_BOT_QUEUE_ENABLED` and `TEAM_BOT_AUTH_ENABLED` remain disabled.
- The earlier staging integration test run #44645933286 (10 passed) and earlier basic read-only schema inventory #44647071125 are separate checks; neither is the strict audit introduced here.
