# Strict read-only staging Aiven schema audit — 2026-11-20

## Final status

<badge>PASS</badge> The strict schema contract audit completed successfully against the real staging Aiven PostgreSQL database.

- Workflow run: [#44650719051](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44650719051) — success.
- Workflow: `Strict read-only staging Aiven schema audit`, manual `workflow_dispatch`.
- Branch: `main`.
- Exact checked commit: `a93c4c6de166a20ef6263e92941a2673a256922d` (merge commit for PR #113).
- Job: `schema-audit`, success.
- The endpoint guard accepted only the approved staging Aiven `defaultdb`; credentials were suppressed in logs.
- The checker connected successfully and reported target context `defaultdb / public / READ ONLY`.

## Audited schema results

| Area | Result |
|---|---:|
| Tables inspected | 8: users, user_identities, jobs, incoming_events, listing_drafts, processed_listings, audit_log, schema_migrations |
| Columns inspected | 6 + 5 + 19 + 7 + 8 + 6 + 6 + 3 = 60 |
| Constraints found | 68 |
| Required missing constraints | 0 |
| Constraint definition mismatches | 0 |
| Indexes found | 20 |
| Required missing indexes | 0 |
| Index definition mismatches | 0 |
| Migration ledger entries | 2 |
| Pending / unknown migrations | 0 / 0 |
| Migration checksum mismatches | 0 |

Checker result: `PASS: staging schema matches the repository contract`.

This establishes that the inspected staging schema and migration ledger conform to the repository's current declared contract, subject to the known expression-comparison limitation below.

## Failure encountered and correction

The first strict audit attempt, [#44649654963](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44649654963), stopped before connecting to PostgreSQL because direct script execution could not import the repository-root `database` module (`ModuleNotFoundError`). The target guard had passed, but no DB connection or SQL query occurred in that failed attempt.

PR [#113](https://github.com/KiraFox777/vk-to-telegram/pull/113) fixed the standalone script import path and added a regression test for importing the entry point from outside the repository working directory.

- PR #113 head: `0fc3f044821b7316f7581ca5e998f53f6d988dde`.
- CI [#44649920955](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44649920955): success (tests and compile).
- PR #113 merged to main; merge commit: `a93c4c6de166a20ef6263e92941a2673a256922d`.
- The successful strict audit then checked that exact main commit.

No Aiven credentials were changed; the original failure was a Python import-path defect, not an authentication failure.

## Checker coverage and limitation

The checker compares expected public tables and columns, types and nullability, required PK/FK/UNIQUE/CHECK constraints, key column order, FK targets/delete actions, required indexes and index health, and migration ledger versions/checksums. It fails for missing or extra public tables/columns, required object mismatches, invalid objects, pending/unknown migrations, and checksum drift.

Known limitation: CHECK-constraint and index definitions are compared using normalized required semantic fragments, not a full PostgreSQL SQL AST or formal equivalence proof. A passing result is a strict structural contract check within that limitation, not a proof of Boolean equivalence for every SQL expression.

## Safety boundaries

- The successful run connected only to the approved staging Aiven `defaultdb`.
- The checker ran in a transaction marked `READ ONLY`; it performed inspection queries only.
- No DDL, DML, migrations, schema repair, or data changes were performed.
- No production database, Render deployment/configuration, live parsers, Chrome, local Worker loop, Telegram/VK API calls, or public VK wall posts were involved.
- `TEAM_BOT_QUEUE_ENABLED` and `TEAM_BOT_AUTH_ENABLED` remain disabled.
- This audit does not authorize enabling either feature flag or rolling out the PostgreSQL queue/auth path.

## Related records

- Audit implementation PR [#112](https://github.com/KiraFox777/vk-to-telegram/pull/112), merged to main.
- Import-path fix PR [#113](https://github.com/KiraFox777/vk-to-telegram/pull/113), merged to main.
- Earlier staging integration test run [#44645933286](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44645933286): 10 tests passed; this was a separate test suite, not the schema audit.
- Earlier basic read-only inventory [#44647071125](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44647071125): separate preliminary inventory, not a substitute for this strict audit.
