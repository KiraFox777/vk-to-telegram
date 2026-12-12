# Instructions for coding agents

**Read this file before inspecting, planning, editing, testing, or calling tools.** These instructions apply to every task in this repository.

## Mandatory session bootstrap

Before doing any work:

1. Read this `AGENTS.md` completely.
2. Read [the project README](README.md).
3. Read [the current project handoff](docs/project-context/README.md).
4. Read [the documentation rules](docs/DOCUMENTATION_RULES.md).
5. Check the live GitHub PR/branch state and exact HEAD. Do not rely on a SHA copied from an old chat or document.
6. Check the working tree and existing diff before editing. Preserve all pre-existing and other-agent changes.
7. Identify the one canonical document for the subsystem/task and read it before changing that subsystem. Use the navigation map in the handoff.

If a required file cannot be accessed, say so and stop before making changes that depend on its contents. Do not claim the bootstrap was completed if it was not.

## Task execution rules

- Work on the explicitly requested task only. Prefer one bounded, reviewable change per cycle.
- Do not broaden scope, rewrite working subsystems, or start unrelated audits.
- Before edits, state the intended files and why each must change. Search for an existing document before creating a new one.
- Never overwrite, revert, force-push, or silently incorporate another contributor's changes.
- Re-check the branch HEAD immediately before publishing a commit. Use a compare-and-swap/expected-SHA update where available; if HEAD moved, stop and reconcile.
- Review the complete diff before committing. Keep unrelated files out.
- Tests and CI claims must name the exact tested commit. A docs-only commit does not inherit a code-test claim as a new validation.
- After implementation, update only the canonical docs that the change actually affects, plus the changelog when appropriate.
- Report exact commit SHA, changed files, validation performed/not performed, PR state, and any remaining blockers.

## Documentation rules

Follow [docs/DOCUMENTATION_RULES.md](docs/DOCUMENTATION_RULES.md). In particular:

- Do not create a new document when an existing canonical document can be updated.
- Do not duplicate facts across multiple documents; link to the owner/source of truth.
- Separate implemented, code-tested, staging-accepted, and production-ready states.
- Mark dated evidence and historical snapshots as historical; never present them as current state.
- Keep the handoff concise. Put detailed evidence in the existing report location and link to it.
- Do not update volatile HEAD, commit-count, CI-count, or runtime facts from memory; verify the authoritative live source.

## Project safety constraints

The current handoff and risk register define additional project-specific constraints. At minimum:

- PR #245 remains Draft and unmerged unless the owner explicitly authorizes otherwise.
- No merge, deploy/restart, Render mutation, secrets/configuration change, webhook mutation, migration apply, staging/production DB or queue write, Worker start, Cloud.ru write/delete, or real Telegram/VK send/publication without separate explicit authorization.
- Render workspace "Алексей's workspace" is read-only.
- Do not create a Render Background Worker.
- Do not start the local staging Worker before the documented DB/queue identity and Chrome/CDP isolation gates are proven.
- Treat the previously exposed staging Aiven credential as compromised until rotation is confirmed. Never print or copy secrets.
- Never bypass fail-closed gates to make a test or workflow pass.

## Required completion report

Include:

1. Bootstrap completed: list the instruction/context files actually read.
2. Repository, branch, exact starting HEAD and final HEAD.
3. Task scope and changed files.
4. Tests/CI run on the exact final code SHA, or explicitly state why they were not run.
5. PR state and whether any external/runtime action occurred.
6. Documentation updated and any remaining blockers.

**If you cannot read these instructions in the current environment, do not imply that you did.** Ask for the instructions or stop safely rather than guessing.
