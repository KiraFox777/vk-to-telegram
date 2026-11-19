# Session handoff — 19.11.2026, PR #61 integrated

## Confirmed GitHub state

- Repository: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- PR [#61 — Harden incoming Telegram/VK event sending state](https://github.com/KiraFox777/vk-to-telegram/pull/61) is **already merged** into `feature/postgres-foundation`.
- Merge commit: [49949bff9d21e035634055465d4f9286a22ec2c5](https://github.com/KiraFox777/vk-to-telegram/commit/49949bff9d21e035634055465d4f9286a22ec2c5).
- PR #61 head: `ea415c973fb89c69d2c790e18074fe110f9114bb`.
- CI run [#44437623040](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44437623040): **Success** (workflow run #638, Python tests).
- PR #61 base was `feature/postgres-foundation`; it was not merged into `main`.
- The feature branch is also the head branch of PR [#35](https://github.com/KiraFox777/vk-to-telegram/pull/35). Latest PR #35 metadata confirms its head now points to merge commit `49949bff9d21e035634055465d4f9286a22ec2c5`. PR #35 remains **OPEN, DRAFT, base main, mergeable=false**. Do not merge it.

## What PR #61 changed

- Incoming-event delivery state is hardened around `processing → sending → done/unknown`.
- Claim ownership is rechecked before Telegram/VK sends and VK photo upload steps.
- Heartbeat renews the lease while processing.
- Uncertain delivery outcomes are recorded as `unknown`; no automatic retry is attempted.
- Telegram delivery stage boundary moves only after a successful transition to `sending`.
- Regression coverage is included in the PR.

## Review and remaining limitations

- Independent review of the complete PR diff found no blocking correctness issue in state transitions, claim ownership checks, heartbeat ownership, or VK upload guards.
- A review COMMENT is recorded on PR #61 (review ID `5968237965`). GitHub did not permit a formal APPROVE because the review actor is the PR author; the comment is not an approval.
- Telegram and VK APIs do not accept the database claim token. There remains a narrow race between the final ownership check and the external network call; exactly-once delivery is not guaranteed.
- The staging Flask test harness has a known compatibility issue: its VK test stub does not accept the new `claim_check` keyword. Fix the test stub/mocks before running the staging Flask integration suite. This is a test-harness change, not a reason to alter production behavior.
- PR #61 CI was green, but that does not mean a new staging Flask integration run was performed after this merge.

## Immediate next task

Prepare a narrow Codex task to synchronize the staging Flask/VK test harness with the `claim_check` argument:
1. Inspect the relevant VK stub/mock and staging integration tests.
2. Update only test doubles and the minimum related assertions/signatures.
3. Keep external Telegram/VK calls mocked; do not invoke real parsers, workers, or external delivery.
4. Run the relevant unit tests and default test suite; report exact results.
5. Open a separate PR targeting `feature/postgres-foundation`; do not merge automatically.
6. ChatGPT will independently inspect the PR and CI after it appears in GitHub.

The task has not yet been executed by Codex. ChatGPT cannot send instructions directly into the user's local Codex application; the user must open the task in Codex and ask it to execute when ready.

## After the harness fix

- Review the resulting PR and rerun only the relevant staging integration checks when the harness is compatible.
- Keep staging-only DB and service boundaries. Do not touch production Render, production DB, production env, deploys, or migrations without a separate explicit decision.
- Once the incoming-event hardening and staging harness are settled, return to the product goal: verify and restore the complete Avito/Cian/Youla listing flow, Telegram/VK delivery, photos, deduplication, and no-loss/no-duplicate behavior.
- Before any real Avito test, first warn: **«⚠️ Перед запуском теста Avito — ВЫРУБИ VPN!»** and wait for the user's confirmation.
- Do not publish VK wall posts without separate confirmation.

## Protected work and operating rules

- Preserve the separate local Cian safety copy and its uncommitted changes; do not overwrite or clean it.
- No force-push, reset --hard, clean, mass staging, or destructive cleanup.
- Safe reversible GitHub checks, test-only branches, documentation updates, and mocked unit tests may proceed without repeatedly asking.
- No production changes, paid operations, destructive data actions, or real external sends without explicit approval.
- Keep secrets, tokens, connection strings, and private env values out of GitHub documentation.

## Where to resume

Start with this handoff, then verify live PR/branch/CI state in GitHub. The next concrete development item is the staging VK test-stub `claim_check` compatibility fix. Do not resume the broad PostgreSQL foundation merge into `main`; PR #35 remains a separate review/reconciliation effort.


## Ready-to-run Codex task

A scoped task file has been added: [docs/agent-tasks/inbox/004-staging-vk-claim-check-test-harness.md](../agent-tasks/inbox/004-staging-vk-claim-check-test-harness.md). It contains scope, required tests, safety constraints, and PR delivery requirements. It has not been executed.
