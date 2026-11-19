# Task 009 — verify Cian Chrome launcher and local CDP

## Goal
Run the next bounded, practical verification using the existing Python environment and the launcher from PR #71. This is a local-only check; do not turn it into another broad audit.

## Known Python interpreter
Use this exact interpreter if it exists:
`D:\БОТ\GITgabClone\vk-to-telegram-main\.venv\Scripts\python.exe`

The interpreter is outside this task worktree. It may be used read-only to execute tests against the current task worktree. Do not modify, upgrade, reinstall into, or recreate that virtual environment. Do not copy it into the worktree.

## Step A — tests
From this task worktree:
1. Confirm the interpreter path exists and print its version.
2. Run:
   - `python -m pytest -q tests/test_cian_chrome_launcher.py tests/test_cian_page_ready.py`
   - `python -m py_compile avito_parser_playwright.py`
3. If pytest or a dependency is unavailable, report the exact missing dependency/error. Do not install anything and do not spend time repairing the environment.
4. Do not run the entire test suite; keep this task focused.

## Step B — safe Chrome/CDP launch check
Only if Step A is complete (pass or a clearly reported environment limitation):
1. Inspect running Chrome processes and their command lines. If any process is already using `D:\БОТ\CianParserProfile`, do NOT terminate it and do NOT launch a second Chrome with that profile. Report that the check is blocked pending normal user closure of that Cian-profile Chrome.
2. Do not touch or close any process using `D:\БОТ\AvitoParserProfile`.
3. Confirm the launcher exists in this worktree and Chrome executable exists at `C:\Program Files\Google\Chrome\Application\chrome.exe`.
4. Run `start_cian_chrome.bat` once. Do not launch Worker, Playwright, any parser, or any listing.
5. Verify the started Chrome process command line includes:
   - `--user-data-dir=D:\БОТ\CianParserProfile`
   - `--remote-debugging-address=127.0.0.1`
   - `--remote-debugging-port=9223`
6. Verify listener on port 9223 is bound only to `127.0.0.1`, not `0.0.0.0`, `::`, or a LAN address.
7. Request `http://127.0.0.1:9223/json/version`. Report only `Browser` and `Protocol-Version`; NEVER print, log, or include `webSocketDebuggerUrl` or any other WebSocket URL/token.
8. If launch or endpoint check fails, report the precise failure. Do not try alternate ports, profiles, or launch configurations.
9. Leave the dedicated Cian Chrome window open after a successful check for the next controlled stage. Do not open Cian or any other website.

## Hard boundaries
- No Worker, Playwright, parser, real listing, Cian/Avito website, or external website/API.
- No CAPTCHA interaction or automation, solver, cookies, stealth, or fingerprint changes.
- No database, migrations, Render, staging, production, deploy, secrets, or .env access.
- Do not modify application code, launcher, docs, tests, dependencies, or the existing virtual environment.
- Do not touch the Cian safety-copy, backup, stash, archives, or Avito profile.
- No killing Chrome processes.
- No broad audit and no unrelated cleanup.

## Deliverable
Open a Draft PR based on this task branch containing only a concise report:
`docs/agent-tasks/reports/009-cian-chrome-cdp-verification.md`

Report:
- exact interpreter/version and test outcomes;
- whether a pre-existing Cian-profile process blocked launch;
- Chrome executable/process command-line verification (redact unrelated command-line data);
- listener local address and port;
- CDP `Browser` and `Protocol-Version` only;
- whether Chrome was left open;
- explicit list of checks not performed.

Do not merge this PR or any dependency PR. Keep it short and factual.
