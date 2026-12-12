# Staging runtime checkpoint — 2026-12-07

> **Current-state correction (2026-12-11):** this document records a historical 2026-12-07 runtime window only. Its statement that the local staging Worker remained running is no longer current. The owner has confirmed that the local staging Worker on the PC is now OFF. Existing Frankfurt Render Web Services remain the staging infrastructure; do not create a Render Background Worker. Do not treat the old process observations below as present runtime state.

Repository: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram)  
Base: `feature/postgres-foundation` at `345812fbff376564bf64a4e7e228ef891a1be01f`.

## Scope and safety

This checkpoint records the staging-only runtime work performed on 2026-12-07. Production services, production Worker processes, production Chrome profiles, and production configuration were not intentionally changed. No Render deploy was initiated during this work. The staging Worker restart was explicitly approved by the user.

The local staging checkout contains an uncommitted extension to `avito_parser_playwright.py` for Cian network/JavaScript/console diagnostics. It remains local and must not be overwritten by syncing GitHub files. A local `.env.staging` backup was created; neither the backup nor the actual `.env.staging` file belongs in Git.

## Staging routing and Worker

- The staging Worker was configured to use Frankfurt Render service `https://vk-to-telegram-test-fra.onrender.com`.
- The local staging launcher reported PostgreSQL team queue mode and a 3-second polling interval.
- Historical observation on 2026-12-07: the staging Worker was restarted by the user and a new process was observed. This historical state was superseded on 2026-12-11 when the owner confirmed the local staging Worker is OFF.
- The user confirmed that an Avito listing was processed successfully after the Frankfurt Worker restart.
- Render read-only inspection found the Frankfurt service active, latest deploy live, Telegram webhook configured, queue/auth enabled, PostgreSQL healthy, and no recent Render error-level logs in the inspected window.
- These checks establish that the Frankfurt service was responsive at inspection time; they do not prove every catalog/VK delivery path is healthy.

## End-to-end tests observed

The following local Worker log events and user confirmations were observed:

| Source | Job ID | Evidence |
|---|---|---|
| Cian | `814aaa89...` | Started 20:46:33, parsed 20:46:38, completion confirmed 20:47:23 |
| Cian | `a2b85eff...` | Started 20:49:10, parsed 20:49:14, completion confirmed 20:49:24 |
| Avito | `443e5851-6a54-4cce-89a3-0b79b152ce28` | Started 20:54:03, parsed 20:54:14, completion confirmed 20:54:30 |
| Avito | `7cd46406-4c4a-46a0-8111-1578d91e43f5` | Started 20:55:37, parsed 20:55:44, completion confirmed 20:55:51 |

The user also confirmed a further Avito listing was processed after the Frankfurt Worker restart. Earlier Cian test output included nine photos. These are staging E2E observations, not a claim that every queue lane or VK side effect passed.

## Catalog VK polling warning — unresolved

The local Worker repeatedly logged:

`CATALOG_VK_QUEUE_POLL_FAILED error_type=HTTPError; continuing normal worker queue`

The warning recurred roughly every 5–6 seconds in the inspected log window. Some separate `ReadTimeout` events were also present. The exception handler catches the catalog poll failure and allows the normal parser queue to continue; successful Avito processing confirms that this warning did not stop that path.

The exact HTTP status and response body were not logged, so the cause is **not yet established**. Do not assume it is an authorization failure, a queue/database failure, or a Frankfurt/Oregon mismatch without evidence. The next code-level diagnostic should log a safe HTTP status code (and a bounded, redacted response summary if appropriate) for the `/catalog-vk/process-next` request, without logging secrets or request headers. Then inspect the route's actual response and staging configuration before changing behavior.

## Chrome profile isolation and Cian diagnostics

- Staging Avito and Cian use separate Chrome user-data directories.
- Staging Cian attaches through CDP on loopback port 9224; the loader attaches to the already-running Chrome and does not launch a profile itself.
- Cian's real staging tests completed successfully in the observed window.
- A local, uncommitted change adds bounded Cian response/request-failure, page-error, and console-error diagnostics. It sanitizes URLs before logging and does not intentionally collect cookies or authorization headers.
- This local change was saved and restored through Git stash during the attempted branch synchronization. It currently remains an unstaged local modification to `avito_parser_playwright.py`. Review and port it separately; do not discard it or replace the local file wholesale.

## Git synchronization status

- Current GitHub integration base at the time of this checkpoint: `feature/postgres-foundation`, commit `345812fbff376564bf64a4e7e228ef891a1be01f` (includes merged Cian diagnostics PR #199).
- The Avito diagnostics branch diverged from that base: 11 commits ahead and 16 behind. Its changes overlap with code/tests already merged into the base; a blind rebase produced conflicts in `avito_parser_playwright.py` and `tests/test_cian_chrome_launcher.py`.
- The local rebase was aborted. The staging checkout was restored to branch `feature/cian-blank-page-diagnostics` at `530d43a`; local Cian diagnostics are present again. A safety branch `backup/staging-before-sync-20261207` points to that pre-sync commit.
- No force push, branch reset, or remote merge was performed. Do not retry a blanket rebase. Compare final file contents and transfer only genuinely missing changes onto a fresh branch from `feature/postgres-foundation`.
- A separate older stash entry was left untouched. Do not drop stashes or delete backups as part of this checkpoint.

## Next steps

1. Inspect the catalog VK route and Worker HTTP client together; expose the actual non-secret HTTP status for the repeated polling failure.
2. Compare the Avito diagnostics branch file-by-file against the current integration base. Preserve already-merged behavior and port only missing tests/docs/code.
3. Review the local Cian diagnostics diff and add it as a separate, narrowly scoped change after the branch is synchronized.
4. Run targeted unit tests and CI; only then consider a staging runtime retest.
5. Keep production, its Worker processes, Chrome profiles, secrets, and deployment settings untouched.

