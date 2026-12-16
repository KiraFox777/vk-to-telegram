# Documentation rules

These rules keep project knowledge navigable and prevent contradictory handoffs. They apply to all contributors and coding agents.

## 1. Canonical ownership

| Information | Canonical location |
|---|---|
| Agent instructions/bootstrap | `/AGENTS.md` |
| Documentation policy | `docs/DOCUMENTATION_RULES.md` |
| Current state, blockers, safe next steps | `docs/project-context/README.md` |
| Architecture/data flow | `docs/project-context/ARCHITECTURE.md` |
| Active risks, approvals, stop conditions | `docs/project-context/RISKS_AND_TODO.md` |
| Git, branches, PR workflow | `docs/project-context/GIT_STATE.md` |
| Readiness and navigation | `docs/project-context/RELEASE_READINESS_AND_NAVIGATION.md` |
| Subsystem behavior/procedures | Existing subsystem runbooks in `docs/project-context/` |
| Detailed task evidence | Existing `docs/agent-tasks/reports/` location |
| Chronological changes | `docs/project-context/CHANGELOG.md` |

If ownership is unclear, update the closest canonical document and link to it. Do not create competing sources of truth.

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
- After FULL task, return to FAST for subsequent ordinary tasks unless grounds persist

### Blocking condition

If local state or a mandatory document is unavailable, explicitly state the blocker and stop. Do not claim bootstrap completed when a required check was skipped.

## 3. Before editing

1. Complete bootstrap in root `AGENTS.md` (FAST or FULL as selected).
2. Search for the topic, terminology, and existing document.
3. Choose the single canonical owner.
4. Prefer updating it over creating a new file.
5. Create a new document only for a distinct durable purpose with no existing owner, and link it from navigation.
6. State intended paths and reasons before editing.

Do not create duplicate handoffs, parallel TODO lists, or date-stamped reports for ordinary updates.

## 4. Document roles

- Root README: short entry point and links; no operational narrative.
- Handoff: concise current state, evidence pointers, blockers, safety constraints, next steps.
- Subsystem runbook: canonical behavior, contracts, configuration, failure modes, procedures.
- Risk register: unresolved risks, dependencies, owner decisions, stop conditions.
- Reports: detailed evidence linked from canonical documents.
- Changelog: brief meaningful change history, not a second handoff.
- History: preserved superseded snapshots, clearly marked historical.

## 5. Evidence and status

Distinguish:
- **Implemented** — code/configuration exists in the inspected revision.
- **Code-tested** — named tests passed on an exact SHA.
- **CI-validated** — named CI checks passed on an exact SHA.
- **Staging-accepted** — relevant staging E2E was performed and evidence recorded.
- **Production-ready** — review, migration/rollback, operational acceptance, and owner approval are complete.

Never infer a stronger status from a weaker one. Mocks, unit tests, disposable databases, and static inspection do not prove staging/production behavior. Important validation claims must include exact SHA, command/suite/run, result/skips, environment, and limitations. Do not attach old test results to a later code SHA; docs-only commits must say tests were not rerun.

## 6. Volatile facts and drift

- Verify branch, PR, HEAD, checks, deployment, and migration state from live authoritative sources before acting.
- README, changelog, reports, chat, and old SHAs are not live GitHub/runtime truth.
- Avoid volatile counts, timestamps, CI totals, and deployment facts in evergreen docs. Date and label any necessary snapshot.
- State each fact once in its canonical owner; elsewhere link to it.
- When documents conflict, verify evidence and correct the canonical owner. Preserve useful history; do not silently discard it.

## 7. Updating after engineering work

Update a subsystem document only if its contract/behavior changed; update handoff only if state/blockers/next step changed; update risk register only if a risk/dependency/approval/stop condition changed; add a concise changelog entry for a meaningful milestone; update navigation when documents or roles change. Check relative links, terminology, status labels, duplication, secrets, and the complete diff.

## 8. Writing and review checklist

Use concise factual language, descriptive headings, and absolute dates (YYYY-MM-DD). Label assumptions and unverified claims. Never include credentials, tokens, private keys, full DSNs, or secret values.

Before committing:
- [ ] Existing canonical documents were searched.
- [ ] Every fact has one source-of-truth owner.
- [ ] No unnecessary document or duplicate handoff was created.
- [ ] Implemented/tested/staging/production states are distinct.
- [ ] Validation claims include exact SHA, environment, and limitations.
- [ ] Historical snapshots are labeled.
- [ ] Relative links are valid.
- [ ] No secrets or unrelated edits are present.

## 9. Safety gates (unchanged — never weaken)

FAST mode does not bypass any safety requirement. The following remain in full force:

- No loss of other contributors' or user changes
- No force-push or rewrite of another's branch
- No unexpected merge, deploy, restart, or infrastructure mutation
- Separate explicit authorization for production/staging, DB, queues, secrets, webhooks, external sends
- Exact HEAD verification before publish
- Full diff review before commit/PR
- Exact SHA, changed files, and check results in completion report
