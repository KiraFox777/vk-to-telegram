# Аудит интеграции main → feature — 2026-11-20

## Область и контрольные refs

- Репозиторий: `KiraFox777/vk-to-telegram`.
- Общая база сравнения: `fe2cdb9b8991ed04965bd6ccac73cd6db5ff27e2`.
- `main`: `980e07fceb0a522202394a6719e122a40a41d4d5`.
- `feature/postgres-foundation`: `e2b261435f3b2a0090d7c8b97f045cc0976443db`.
- Compare `feature/postgres-foundation...main`: diverged; main ahead by 52 commits, feature ahead by 229 commits.
- PR #79 is still open/Draft, targets the stale `test/staging-main-integration-20261119` snapshot (`80de101d1ec333c4bac2e9866914c08b29a9bc14`), and GitHub reports it non-mergeable. It is an audit artifact, not a merge candidate.

## Итог по коду PR #79

### `app.py`

Main's 52-commit delivery work is already represented in the feature implementation. The core Telegram delivery classification and worker completion paths were previously verified byte-identical between main and feature. The feature webhook is intentionally more advanced: it includes optional team authorization/queue routing, durable incoming-event claims and fencing, while preserving the Youla server-side path.

Do not replace feature's `telegram_webhook()` with main's older handler. No app.py cherry-pick from PR #79 is recommended.

### `avito_worker.py` and `tests/test_avito_worker.py`

Feature retains the legacy Worker path and adds the optional PostgreSQL team-queue path, per-instance Worker identity, lease heartbeat/ownership checks, and typed Cian diagnostic handling. Main's small logging-argument adjustment is supported by the feature Worker implementation and does not justify replacing it. Feature's tests contain additional team-queue and Cian regressions.

Do not downgrade these files to the PR #79 versions.

### `staging-postgres-integration.yml`

Feature targets `test/staging-app-event-integration` and includes the PostgreSQL job lifecycle, incoming-event fencing, Python heartbeat, and Flask webhook integration tests with external effects stubbed. PR #79's version targets the older `test/staging-incoming-event-fencing` branch and omits the heartbeat and Flask webhook integration stages.

Keep the feature version. Copying PR #79's workflow would regress staging coverage and point at an obsolete test branch.

### Task reports 010–013 and staging bootstrap

The four detailed Task 010–013 reports are already present in `feature/postgres-foundation`; no duplicate transfer is needed. The guarded initial-admin bootstrap workflow exists only on main, but bootstrap has already been completed and this workflow is not missing runtime application functionality. Keep it as a controlled main-side administrative workflow unless a future documented need requires otherwise.

## Technical debt retained intentionally

- Legacy VK public-wall delivery deduplication uses process-local state; it is not durable across restarts. The Task 012 report already documents the in-memory uncertainty guard and its limitation. Durable reconciliation for this separate public-wall path remains follow-up work.
- The duplicate `_is_youla_host()` declaration and verbose Telegram webhook update logging were identified in the earlier feature audit. They are separate cleanup/privacy tasks, not reasons to import main's older webhook.
- No exactly-once guarantee should be claimed for legacy in-memory delivery paths.

## PR #107 status at this audit

- PR #107 targets `feature/postgres-foundation`; branch is 10 commits ahead, 0 behind at the checked refs.
- Current PR scope includes Task 014 documentation and a focused Youla post-delivery resilience change: VK preparation and database preparation failures are isolated, while incoming-event claim loss is still propagated.
- GitHub Actions run #932 completed successfully: tests and compile step passed.
- This is CI/mock verification only. No live parser, Chrome, Worker loop, Telegram/VK API, database, Render deployment, migration, production change, or queue/auth flag activation was performed.

## Decision

No code from PR #79 should be cherry-picked into `feature/postgres-foundation` based on this audit. Preserve PR #79 as historical/stale integration evidence; do not merge it. Continue review on PR #107, then separately decide whether to merge that PR into feature. Any later merge of the feature foundation into main and any deployment remain separate approval gates.
