# Task 004 — Synchronize staging VK test harness with claim_check

## Goal

Fix the known staging Flask integration test harness incompatibility introduced by incoming-event claim ownership checks: the VK test stub/mock must accept the `claim_check` keyword and preserve the intended ownership-check behavior in tests.

## Scope

- Work from the latest `feature/postgres-foundation` head.
- Create a dedicated branch from that head.
- Inspect the staging Flask/VK test stub and the tests that call it.
- Change only test doubles, mock signatures, and directly related test assertions/fixtures.
- Keep Telegram and VK network calls mocked.
- Preserve production code behavior unless a concrete test-only contract defect is demonstrated; if production code appears to need modification, stop and report before broadening scope.

## Required checks

1. Run the focused staging Flask/VK integration test module(s) in the supported local test mode.
2. Run the default pytest suite.
3. Run `git diff --check` and relevant `py_compile` checks.
4. Report exact commands and results, including skipped tests and why.

## Safety constraints

- Do not run real Avito, Cian, or Youla parsers.
- Do not start a worker that can reach real Telegram/VK APIs.
- Do not send messages, upload photos, or publish VK posts.
- Do not deploy to Render.
- Do not run migrations or modify either database.
- Do not read, print, commit, or modify secrets or `.env` files.
- Do not touch the protected local Cian safety copy.
- No force-push, reset, clean, or destructive cleanup.

## Delivery

- Open a separate PR targeting `feature/postgres-foundation`.
- Keep the PR draft until reviewed.
- Include a concise report of files changed, test commands/results, and any remaining limitation.
- Do not merge the PR automatically.

## Context

PR [#61](https://github.com/KiraFox777/vk-to-telegram/pull/61) is merged in `feature/postgres-foundation` at `49949bff9d21e035634055465d4f9286a22ec2c5`. Its CI was green (233 passed, 20 subtests). The remaining known test harness mismatch is that the staging VK stub does not accept `claim_check`. See [the current project status](../project-context/PROJECT_STATUS_2026-11-19_CURRENT.md) and [session handoff](../project-context/SESSION_HANDOFF_2026-11-19_PR61_MERGED.md).

This task is not yet executed. Codex should first confirm the current branch/head and inspect the exact call sites before editing.
