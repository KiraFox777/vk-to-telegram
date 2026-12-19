# Documentation rules

These rules keep project knowledge navigable and prevent contradictory handoffs. They apply to all contributors and coding agents.

## 1. Source-of-truth ownership

Each kind of information has one canonical owner:

| Information | Canonical location |
|---|---|
| Agent entry instructions and mandatory bootstrap | `/AGENTS.md` |
| Documentation structure and editing policy | `docs/DOCUMENTATION_RULES.md` |
| Current project state, blockers, safe next steps | `docs/project-context/README.md` |
| Architecture and data flow | `docs/project-context/ARCHITECTURE.md` |
| Active risks, approvals and stop conditions | `docs/project-context/RISKS_AND_TODO.md` |
| Git, branches, PR workflow | `docs/project-context/GIT_STATE.md` |
| Readiness and document navigation | `docs/project-context/RELEASE_READINESS_AND_NAVIGATION.md` |
| Subsystem behavior and operational procedures | Existing subsystem runbooks in `docs/project-context/` |
| Detailed task evidence and long audit output | Existing `docs/agent-tasks/reports/` location |
| Chronological change summaries | `docs/project-context/CHANGELOG.md` |
| Superseded snapshots | `docs/project-context/history/` |

If ownership is unclear, update the closest existing canonical document and link to it. Do not create another competing source of truth.

## 2. Work modes and bootstrap

### FAST — default mode for most tasks

1. **Quick preflight (10s)**: `git status --short --branch`, `git log -1 --oneline`, live PR check if task involves PR
2. **Version-aware reading**:
   - `AGENTS.md` — read fully on first run in a worktree, then only when its Blob SHA changes
   - `README.md`, `docs/project-context/README.md`, `DOCUMENTATION_RULES.md` — check Blob SHA at task start; re-read fully only if changed
   - Subsystem canonical document — read only the one for the current task (see table in §1)
3. Targeted code analysis → execute task → targeted tests → concise report

### FULL — architectural changes, migrations, security, contract changes, doc conflicts, release prep, wide blast radius

- Complete bootstrap per `AGENTS.md` (all steps)
- Full repository scan, line-level PR review, comprehensive CI verification
- Agent self-selects FULL when objective grounds exist; FAST is default
- After FUL task, return to FAST for subsequent ordinary tasks unless grounds persist

### Blocking condition

If local state or a mandatory document is unavailable, explicitly state the blocker and stop. Do not claim bootstrap completed when a required check was skipped.

## 3. Before creating or changing documentation

1. Complete the mandatory bootstrap in root `AGENTS.md` (FAST or FULL as selected).
2. Search the repository for the topic, terminology and existing document.
3. Decide which single document owns the fact or procedure.
4. Prefer editing that document over creating a new one.
5. Add a new document only when it has a distinct durable purpose, no existing owner fits, and the navigation/handoff can link to it.
6. Before editing, list the intended paths and explain why each is necessary.

Do not create date-stamped documents for ordinary task updates, duplicate handoffs, parallel TODO lists, or a new report for a small fix.

## 4. Keep documents in their proper roles

- Root README: short entry point, reading order and links. No long operational narrative or copied audit results.
- Current handoff: concise state, evidence pointers, active blockers, safety constraints and next safe steps.
- Subsystem runbook: canonical technical behavior, contracts, configuration, failure modes and procedures for that subsystem.
- Risk register: unresolved risks, dependencies, owner decisions and explicit stop conditions.
- Reports: detailed evidence for a specific investigation or task; link from the canonical document.
- Changelog: brief chronological record of meaningful changes, not a second handoff.
- History: immutable/superseded snapshots retained for traceability. Clearly mark them historical and point to the current source.

## 5. Evidence and status language

Use precise status labels and distinguish:

- **Implemented** — code/configuration exists in the inspected revision.
- **Code-tested** — named tests passed on an exact commit SHA.
- **CI-validated** — named CI checks completed successfully on an exact SHA.
- **Staging-accepted** — the relevant staging E2E was actually performed and evidence is recorded.
- **Production-ready** — review, migration/rollback, operational acceptance and owner approval are complete.

Never infer a stronger status from a weaker one. Unit tests, mocks, disposable PostgreSQL and static inspection do not prove staging or production behavior.

For every important validation claim, record:
- exact commit SHA;
- command, test suite or CI run;
- result and skipped/not-run items;
- environment used (mock, local, disposable CI database, staging, production);
- limitations and what the result does not prove.

Do not attach old test results to a later code SHA. A docs-only commit may refer to the latest code-tested SHA, but must say that tests were not rerun on the docs-only SHA.

## 6. Volatile facts and current state

- Verify current branch, PR state, HEAD, checks, deployment and migration state from their authoritative live sources before acting.
- Do not treat a README, changelog, report, chat transcript or old commit SHA as live GitHub/runtime truth.
- Avoid hardcoding volatile commit counts, changed-file counts, timestamps, CI totals and deployment state in evergreen documents.
- If a snapshot is necessary, date it and label it as a snapshot with its evidence source.
- Never infer a live deployment from merged code, or staging acceptance from CI.

## 7. Avoid duplication and documentation drift

- State a fact once in its canonical document.
- Elsewhere, use a short summary and a relative link to the canonical owner.
- Do not copy entire risk lists, architecture descriptions or subsystem procedures into multiple files.
- If two documents conflict, verify the live evidence, correct the canonical owner, and remove or mark the stale copy as superseded. Do not silently choose whichever version looks newer.
- Preserve useful history; do not delete evidence merely to make current docs shorter.

## 8. Updating docs after engineering work

For each completed task:

1. Identify which documented behavior, contract, risk, configuration or operational step actually changed.
2. Update the owning subsystem document only if its content is now inaccurate or incomplete.
3. Update the current handoff only when project status, blocker state or next safe step changed.
4. Update the risk register only when a risk, dependency, approval or stop condition changed.
5. Add a concise changelog entry for a meaningful milestone or behavior change.
6. Add/update a report only when detailed evidence is useful and not already recorded.
7. Update navigation only when a document is added, removed, renamed or its role changes.
8. Check relative links, terminology, status labels and cross-document consistency.
9. Review the complete diff for accidental duplication, stale claims, secrets and unrelated edits.

Do not touch every document after every task. Do not create a changelog entry for trivial wording/formatting edits.

## 9. Historical material

- Move superseded long snapshots to `docs/project-context/history/` only when there is a clear reason.
- Keep the original date and meaning; add a visible warning that it is historical and not current operational guidance.
- Do not rewrite historical test evidence to look like a current result.
- Current documents must link to the relevant historical source only when it adds traceability.

## 10. Writing standards

- Prefer concise, factual language and descriptive headings.
- Use absolute dates (YYYY-MM-DD) for dated evidence.
- Use exact names for services, branches, flags, migrations and API paths.
- Label assumptions and unverified claims explicitly.
- Avoid vague statements such as "everything works", "fully ready" or "tested" without scope and evidence.
- Never include credentials, tokens, private keys, full DSNs, or secret values. Refer to secret names only when necessary.

## 11. Additional requirements for this project

- Verify actual deployment state, migration ledger, and queue status from live sources before recording them.
- Indicate the exact SHA of CI checks when referencing test results.
- Do not create parallel sources of truth for handoff, risks, or Git state.

## 12. Documentation change checklist

Before committing documentation changes, confirm:

- [ ] Existing canonical documents were searched first.
- [ ] Each fact has one clear source-of-truth owner.
- [ ] No unnecessary document or duplicate handoff was created.
- [ ] Implemented/tested/staging-accepted/production-ready states are distinct.
- [ ] Test claims include exact SHA, environment and limitations.
- [ ] Historical snapshots are clearly labeled.
- [ ] Relative links and navigation are valid.
- [ ] No secrets or sensitive runtime values are present.
- [ ] The complete diff contains only intended changes.
- [ ] The handoff/risk register/changelog were updated only where justified.

## 13. Safety gates (unchanged — never weaken)

FAST mode does not bypass any safety requirement. The following remain in full force:

- No loss of other contributors' or user changes
- No force-push or rewrite of another's branch
- No unexpected merge, deploy, restart, or infrastructure mutation
- Separate explicit authorization for production/staging, DB, queues, secrets, webhooks, external sends
- Exact HEAD verification before publish
- Full diff review before commit/PR
- Exact SHA, changed files, and check results in completion report