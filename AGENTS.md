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

## Execution rules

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

The user's current task and explicit permissions from earlier turns define authorized scope. Continue reversible engineering work, checks, commits, pushes, and task-required operational steps within that scope without asking for the same permission again. A broad authorization remains valid across turns and model changes.

Ask only when the proposed action materially expands the agreed scope, creates an unapproved recurring cost, risks irreversible data loss without a verified recovery path, or requires a confirmation imposed by the execution platform. Describe the concrete action and consequence. These instructions do not override platform safeguards.

Preserve unrelated work and verify target identity before operational actions. For database migrations, review exact SQL and pending versions, verify an appropriate backup and restoration path, and use the agreed database. For deploys, verify the exact tested revision and recovery version. Routine prerequisites within an authorized task do not require new permission.

Never print or commit credentials, tokens, private keys, full DSNs, or secret values. Never bypass fail-closed checks. Treat the previously exposed staging Aiven credential as compromised until rotation is confirmed.

### KiraF execution boundaries

- Preserve staged, unstaged, and untracked changes owned by others.
- Keep production, Frankfurt acceptance, and the local Worker distinct. Before starting a staging Worker, verify database/queue identity and Chrome/CDP isolation.
- PR #245 remains Draft and unmerged until merging is part of the owner's authorized task.
- Changes to Render, webhooks, migrations, secrets, or workers are permitted when covered by the owner's task or earlier explicit authorization. Do not reinterpret a historical read-only audit as a permanent ban on later authorized work.
- External Telegram/VK messages and publications must be covered by the owner's intended recipients and action. Testing code does not itself authorize a public publication.
- Creating paid resources, changing architecture, or enabling recurring costs requires agreement on scope and budget.

## Required completion report

List: (1) bootstrap files actually read; (2) repository, branch, starting/final HEAD; (3) scope and changed files; (4) tests/CI on exact final code SHA or why not run; (5) PR state and external actions; (6) documentation updated and remaining blockers.

**If these instructions cannot be read, do not imply that they were. Stop safely.**
