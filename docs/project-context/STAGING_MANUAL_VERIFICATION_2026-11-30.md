# Staging Manual Verification — 2026-12-01

## Scope
Final scoped concurrency review in the staging clone. This follow-up made no
source-code changes; it added mock-based concurrency regression tests in
`tests/test_vk_workflow_confirmation.py` and updated this report. No production,
Render, database, webhook, Worker, browser, or external API actions were
performed.

## Concurrent publication analysis

`handle_vk_callback()` validates the draft identity, preview state, one-use token,
and content fingerprint while holding `_DRAFT_LOCK`. It consumes the token and
changes the state to `publishing` in that same critical section before calling
`_publish_draft()` and `_publish_to_vk()`.

While the mock VK request is in flight, the other existing handlers cannot
cancel or remove the draft (`cancel` rejects `publishing`), edit it (`open` and
message edits require an editable state), or start another publication (a
confirmation requires `preview_ready` and the consumed token is gone). Thus no
conflicting handler write was found during the network operation.

After the response, `_publish_draft()` records one outcome: `published`,
`publish_unknown`, or `editing` for a definitive failure. Those terminal
assignments currently occur outside `_DRAFT_LOCK`. Under the current state
machine they do not overwrite a newer draft state: while the request is in
flight all mutation paths reject, and after a definitive failure changes the
state to `editing`, `_publish_draft()` performs no further draft-state writes.
The successful path writes `post_id` immediately after `published`; no current
handler reads or acts on `post_id` in that interval.

No harmful race was reproduced, so `vk_workflow.py` was not changed in this
follow-up, as requested. The remaining lock-discipline note is that these
post-response writes are not literally protected by `_DRAFT_LOCK`; future
handlers that mutate drafts without respecting the `publishing` state would
require revisiting this conclusion.

## Regression tests

Added mock-based coverage that blocks the VK request while concurrent cancel,
edit, and duplicate-confirmation callbacks are attempted; verifies only one
publication occurs; and confirms a `requests.RequestException` leaves the draft
in `publish_unknown` and does not trigger a retry. Existing preview,
content-fingerprint, one-time confirmation, stale-edit, and edit/confirmation
race tests remain in the file. The mocked Telegram send asserts it runs outside
`_DRAFT_LOCK`.

## Validation results

- Agreed 20-file staging/team/VK unit suite: **284 passed, 33 subtests passed,
  0 failed**.
- `py_compile` for `vk_workflow.py` and `tests/test_vk_workflow_confirmation.py`:
  **PASS**.
- `git diff --check` and staged diff check: **PASS**.
- Current branch: `feature/postgres-foundation`; HEAD:
  `fa2b05591b4e6c0bb0d5598a7cf120338798c7e4`. No staged changes.

## Verified publication invariants

- Publication still requires an accepted preview and a separate one-use
  confirmation token.
- The token is bound to the specific draft and a fingerprint of its content.
- A content change invalidates the confirmation; the state check and transition
  to `publishing` are atomic under `_DRAFT_LOCK`.
- Repeated confirmation does not start another publication.
- An uncertain VK response remains `publish_unknown`; no automatic retry is
  introduced.
- Mocked in-flight checks confirmed cancel, edit, and replay callbacks cannot
  mutate the draft or start another request while the state is `publishing`.
- Mock instrumentation verifies the Telegram response in the tested pending
  edit paths is sent without holding `_DRAFT_LOCK`.

## Remaining risks and actions not performed

- Unit tests do not verify deployment configuration, live credentials, database
  connectivity/schema, or external-service behavior.
- No live VK/Telegram request was made; successful-preview and publication
  paths use mocked responses.
- Post-response state writes in `_publish_draft()` are currently outside the
  lock. No conflicting handler path was found in the current state machine, but
  this relies on handlers continuing to reject mutations while `publishing`.
- PostgreSQL, Worker, Chrome, parsers, Render, webhook, and E2E were not run.
- No commit, push, merge, or deploy was performed.

## Status

**NOT READY FOR STAGING E2E.** The scoped code and unit checks pass, but
infrastructure/runtime configuration and all live integrations remain
intentionally unverified and require a separately controlled review.
