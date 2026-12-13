# Instructions for coding agents

**Read this file before inspecting, planning, editing, testing, or calling tools.** These instructions apply to every task in this repository.

## Mandatory session bootstrap

Before engineering work:

1. Read this file completely.
2. Read [README.md](README.md).
3. Read the [current project handoff](docs/project-context/README.md).
4. Read [documentation rules](docs/DOCUMENTATION_RULES.md).
5. Check live GitHub branch/PR state, exact HEADs, base/head relationships, changed files, and checks. Never rely on old chat/document SHAs.
6. Check the working tree and staged, unstaged, and untracked changes. Preserve all pre-existing and other-agent work.
7. Identify and read the canonical document for the requested subsystem before changing it.

If a required source is unavailable, state the blocker and stop before dependent changes. Never claim bootstrap completion when a step was skipped.

## Task execution rules

- Work only on the requested scope; prefer one bounded, reviewable change.
- Before editing, list intended files and why each must change. Search for an existing canonical document before creating one.
- Never overwrite, revert, discard, stash-drop, clean, or silently incorporate pre-existing changes.
- Do not switch a branch/worktree containing user changes without explicit approval. Prefer an isolated worktree or a new branch from a verified base.
- Never force-push or rewrite another contributor's branch.
- Re-check target HEAD immediately before publishing; use expected-SHA/compare-and-swap where available. If HEAD moved, stop and reconcile.
- Review the complete diff before commit/PR. Keep unrelated files out.
- Tests/CI claims must name the exact tested SHA and environment. Docs-only commits do not inherit code-test claims.
- Update only canonical documents actually affected, plus the changelog for meaningful changes.
- Report starting/final SHAs, changed files, checks, PR state, external actions, and blockers.

## Documentation

Follow [docs/DOCUMENTATION_RULES.md](docs/DOCUMENTATION_RULES.md). Keep one canonical owner per fact, avoid duplicate handoffs, distinguish implementation/code tests/CI/staging acceptance/production readiness, and label dated evidence as historical. Verify volatile HEAD, counts, CI, deployment, and runtime facts live.

## Project safety

The current handoff and risk register are authoritative for project-specific gates. Without separate explicit authorization for the particular action, do not merge/close PRs; deploy/restart or mutate infrastructure; change secrets, env, webhooks, or service configuration; apply migrations or write staging/production DB/queues; start workers/parsers/browser automation against live resources; perform Cloud.ru writes/deletes; or send real Telegram/VK messages or publish content.

Never print or commit credentials, tokens, private keys, full DSNs, or secret values. Never bypass fail-closed checks.

### KiraF-specific constraints (PR #245)

- PR #245 remains Draft and unmerged unless the owner explicitly authorizes otherwise.
- No merge, deploy/restart, Render mutation, secrets/configuration change, webhook mutation, migration apply, staging/production DB or queue write, Worker start, Cloud.ru write/delete, or real Telegram/VK send/publication without separate explicit authorization.
- Render workspace "Алексей's workspace" is read-only.
- Do not create a Render Background Worker.
- Do not start the local staging Worker before the documented DB/queue identity and Chrome/CDP isolation gates are proven.
- Treat the previously exposed staging Aiven credential as compromised until rotation is confirmed. Never print or copy secrets.
- Never bypass fail-closed gates to make a test or workflow pass.
- Preserve all staged, unstaged, and untracked changes. Destructive Git commands (reset, clean, stash drop, checkout, switch, force push) are forbidden without explicit user approval.

## Required completion report

List: (1) bootstrap files actually read; (2) repository, branch, starting/final HEAD; (3) scope and changed files; (4) tests/CI on exact final code SHA or why not run; (5) PR state and external actions; (6) documentation updated and remaining blockers.

**If these instructions cannot be read, do not imply that they were. Stop safely.**