# KiraF Staging — accelerated changeset consolidation

Date: 2026-12-01  
Workspace: `D:\БОТ\GITgabClone\KiraF-Staging\vk-to-telegram-staging`  
Branch: `feature/postgres-foundation`  
Starting HEAD: `fa2b05591b4e6c0bb0d5598a7cf120338798c7e4`  
Final HEAD: `38f6bf2858017d609d25c7908d10b969cce0a406`

## Result

The four requested logical checkpoints were committed locally, in order. All
four commits contain only their assigned files. The agreed staging/team/VK
unit suite passed, changed Python files compiled, and the committed diff passed
`git diff --check`.

There are no staged changes or modified tracked files after the commits. The
worktree is not fully clean because seven historical/unrelated-to-code
documentation reports remain untracked; they are listed below. This report is
also a new untracked deliverable and is intentionally not a fifth commit.

## Checkpoints

### 1. Environment, PostgreSQL, and Avito profile isolation

Commit: `7f35c1130fb5a4f225d57d52556fd4f4c6a4b606`  
Subject: `Harden staging environment and database isolation`

Files:

- `.env.staging.example`
- `avito_parser_playwright.py`
- `database.py`
- `tests/test_cian_chrome_launcher.py`
- `tests/test_database.py`
- `tests/test_worker_config.py`
- `worker_config.py`

Fail-closed environment identification and exact staging PostgreSQL target
validation are in place, including the required SSL mode. Staging connection
errors do not include connection credentials. Avito profile selection resolves
from the known environment and does not allow staging to select the production
profile. The example URL uses placeholders, not credentials.

### 2. Retry/claim limit

Commit: `c331164770524a42cc7ff01049a8dea3b9797db7`  
Subject: `Bound team job retries and expired leases`

Files:

- `team_jobs.py`
- `tests/test_team_jobs.py`

Claims remain atomic using `FOR UPDATE SKIP LOCKED`; attempts increment when a
job is claimed. Expired processing jobs at the configured limit move to
terminal `error`, while eligible retries remain claimable. Sending jobs with an
expired lease remain `unknown` to avoid resending a potentially delivered
message. No migration was needed: the existing schema already has `attempts`
and the terminal `error` state.

### 3. VK Worker delivery/auth protection

Commit: `1db5938c6c62669e53da1d2600623f6637123625`  
Subject: `Restrict VK Worker delivery to enabled production`

Files:

- `app.py`
- `team_worker_api.py`
- `tests/test_team_delivery.py`
- `tests/test_team_worker_api.py`
- `tests/test_worker_api.py`

The team delivery path fails closed for unknown/non-production environments;
the VK action flag blocks delivery when disabled. Worker secret comparison uses
`hmac.compare_digest`, and policy-blocked VK jobs are terminally handled rather
than silently retried. Telegram delivery tests remain in the suite.

### 4. VK wall-post preview/confirmation

Commit: `38f6bf2858017d609d25c7908d10b969cce0a406`  
Subject: `Require preview-bound VK publication confirmation`

Files:

- `tests/test_vk_workflow_confirmation.py`
- `vk_workflow.py`

Publication requires an accepted preview and a one-use confirmation token
bound to the draft content fingerprint. Draft edits invalidate the preview;
the transition to `publishing` is atomic; duplicate confirmation does not
start another request; and a `requests.RequestException` leaves the draft in
`publish_unknown` without automatic retry. Mocked concurrency tests cover
in-flight cancel, edit, and replay attempts.

## Validation

- Agreed 20-file local suite: **284 passed, 33 subtests passed, 0 failed**.
- The suite was invoked with
  `.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q` and these
  files:
  `test_worker_config.py`, `test_database.py`, `test_worker_env_file.py`,
  `test_start_worker_staging_launcher.py`, `test_cian_chrome_launcher.py`,
  `test_postgres_schema_contract.py`, `test_team_access.py`,
  `test_team_ingress.py`, `test_team_events.py`, `test_team_jobs.py`,
  `test_team_worker_api.py`, `test_team_delivery.py`,
  `test_app_team_auth.py`, `test_app_team_queue.py`,
  `test_team_commands_ingress.py`, `test_team_vk_adapter.py`,
  `test_worker_api.py`, `test_avito_queue.py`,
  `test_staging_schema_audit_import.py`, and
  `test_vk_workflow_confirmation.py`.
- `py_compile` passed for all changed Python modules and tests:
  `app.py`, `avito_parser_playwright.py`, `database.py`, `team_jobs.py`,
  `team_worker_api.py`, `worker_config.py`, `vk_workflow.py`,
  `tests/test_cian_chrome_launcher.py`, `tests/test_database.py`,
  `tests/test_team_delivery.py`, `tests/test_team_jobs.py`,
  `tests/test_team_worker_api.py`, `tests/test_worker_api.py`,
  `tests/test_worker_config.py`, and
  `tests/test_vk_workflow_confirmation.py`.
- `git diff --check` passed before committing; `git diff --check HEAD~4 HEAD`
  passed after committing.
- Each staged diff was checked before its commit; no unexpected files appeared
  in the four commits.

## Remaining limitations and risks

- This is not a staging E2E approval. Live database identity/connectivity,
  Render configuration, webhook behavior, credentials, and external services
  were intentionally not checked.
- No migration was run and no live or local PostgreSQL connection was opened.
  SQL behavior and concurrency are covered only by unit/fake-cursor contracts.
- `_publish_draft()` records post-response outcomes outside `_DRAFT_LOCK`.
  Current callback/message handlers reject mutation while `publishing`, and
  the controlled concurrency tests did not reproduce a harmful overwrite.
  This still depends on future mutation paths preserving that state-machine
  rule and should be revisited if new handlers are added.
- The historical audit documents below contain conclusions superseded by the
  committed implementation. They must not be presented as the current code
  state without reconciliation.

## Documents left outside commits

The following pre-existing untracked documents were intentionally not added to
any code checkpoint:

- `docs/project-context/FINAL_STAGING_READINESS_AUDIT_2026-11-30.md`
- `docs/project-context/STAGING_DATABASE_URL_GUARD_2026-11-30.md`
- `docs/project-context/STAGING_E2E_BLOCKERS_REMEDIATION_2026-11-30.md`
- `docs/project-context/STAGING_E2E_READINESS_AUDIT_2026-11-30.md`
- `docs/project-context/STAGING_MANUAL_VERIFICATION_2026-11-30.md`
- `docs/project-context/STAGING_WORKER_PREPARATION_AUDIT_2026-11-30.md`
- `docs/project-context/STAGING_CHANGESET_INVENTORY_2026-12-01.md`

This consolidation report is the eighth untracked documentation file after
creation. The first six documents listed above are historical audit material;
the inventory and this report are current deliverables.

## Git and scope

- Final branch: `feature/postgres-foundation`.
- Final HEAD: `38f6bf2858017d609d25c7908d10b969cce0a406`.
- No staged changes; no modified tracked files remain.
- Seven pre-existing historical/documentation files remain untracked, as listed
  above; this report is also untracked by design.
- No push, merge, deploy, release, migration, Worker loop, browser/parser run,
  live API call, Render operation, or database connection was performed.
- `.env.staging` and `.env` were not read or modified. The production checkout
  was not accessed.
