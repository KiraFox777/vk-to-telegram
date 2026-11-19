# Task 014 — controlled Cian CDP detach runtime verification

## Goal

Resolve the only remaining uncertainty from Task 009: whether stopping the local Playwright client after connecting over CDP leaves the dedicated Cian Chrome process and a pre-existing manual tab alive.

This is a local Windows browser-lifecycle experiment only. It must not open any real website or listing and must not run the Worker or parser.

## Already completed — do not repeat

Task 009 already completed:
- `tests/test_cian_chrome_launcher.py` and `tests/test_cian_page_ready.py`: 7 passed.
- `py_compile avito_parser_playwright.py`: passed.
- The process/profile availability check was blocked by Windows access errors; Chrome was not launched and CDP was not checked.

Do not rerun these Python tests or repeat the broad Task 009 audit.

## Preconditions

1. Use the existing task worktree and the already-installed Python environment. Do not create, upgrade, reinstall, or modify a virtual environment.
2. Before any Chrome launch, ask the user to confirm that all Chrome windows using `D:\БОТ\CianParserProfile` have been closed normally. Never terminate a Chrome process.
3. If the user cannot confirm the Cian profile is free, stop without launching anything.
4. Do not touch `D:\БОТ\AvitoParserProfile`, Cian safety copies, backups, stashes, archives, or lock files.
5. Confirm the launcher and Chrome executable exist. Do not change the launcher or try alternate paths/ports.

## Procedure

### A. Start the dedicated Chrome

Only after the user confirms the Cian profile is free:
1. Run `start_cian_chrome.bat` exactly once.
2. Leave the visible Chrome window open.
3. Verify the process command line uses:
   - `--user-data-dir=D:\БОТ\CianParserProfile`
   - `--remote-debugging-address=127.0.0.1`
   - `--remote-debugging-port=9223`
4. Verify the listener is bound only to `127.0.0.1:9223`.
5. Request `http://127.0.0.1:9223/json/version`. Report only `Browser` and `Protocol-Version`. Never print or store `webSocketDebuggerUrl`.
6. If Windows denies process inspection or the listener cannot be verified, stop and report the blocker. Do not work around permissions or continue to Playwright.

### B. Prepare a manual tab

1. Ask the user to open one blank tab in the already-running Cian Chrome window and leave it open.
2. Record the Chrome PID if Windows permits. Do not infer it from an unrelated Chrome process.
3. Record the count of existing tabs/pages without printing sensitive URLs.

### C. Test Playwright client disconnect only

Use a short, isolated Python script that:
1. Starts `sync_playwright()`.
2. Connects to `http://127.0.0.1:9223` with `chromium.connect_over_cdp()`.
3. Selects the existing browser context.
4. Creates one new `about:blank` page.
5. Closes only the page created by this script.
6. Calls `playwright.stop()` to stop the local Playwright client.

Hard restrictions:
- Do NOT call `browser.close()`, `context.close()`, or close any page that existed before the script.
- Do not navigate any tab away from `about:blank`.
- Do not launch another Chrome process.
- Do not start the Worker, parser, or any job.

### D. Verify after disconnect

1. Confirm the original Chrome PID is still running, if PID inspection is available.
2. Re-query the local CDP endpoint and confirm it still responds.
3. Reconnect only for a read-only page listing; confirm the user's original blank tab remains.
4. Close the second read-only Playwright client with `playwright.stop()`; do not close the browser/context or manual tab.
5. Leave Chrome open for the user.

If any check cannot be performed, record it as unknown, not passed.

## Hard boundaries

- No Avito/Cian websites, real listings, external websites, or external APIs.
- No Worker, parser, queue jobs, Telegram/VK, database, migrations, Render, staging, production, or deploy.
- No CAPTCHA interaction/automation, solver, cookie injection, stealth, or fingerprint changes.
- No secrets, tokens, `.env`, WebSocket URL, or credentials in output.
- No killing processes, forced shutdown, profile cleanup, or changes to launcher/application code/dependencies.
- No repetition of completed Task 009 Python tests.

## Deliverable

Create a concise factual report:
`docs/agent-tasks/reports/014-cian-cdp-detach-runtime-verification.md`

Include:
- user confirmation that the Cian profile was free before launch;
- launcher execution result;
- Chrome PID before/after, if accessible;
- listener bind address and port;
- CDP `Browser` and `Protocol-Version` only;
- whether the manual tab survived the Playwright client stop;
- whether the CDP endpoint remained available;
- every blocked or unperformed check.

Do not claim detach safety unless the Chrome process and pre-existing manual tab both survive the client stop. Open a Draft PR from this task branch; do not merge it or any dependency PR.
