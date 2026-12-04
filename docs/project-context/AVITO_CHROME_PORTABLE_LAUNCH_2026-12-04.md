# Portable Avito Chrome launch configuration — 2026-12-04

## Change

- Removed the hardcoded Windows Chrome executable path from `avito_parser_playwright.py`.
- By default Playwright launches the installed Google Chrome channel (`channel="chrome"`), preserving the intended visible Chrome workflow and persistent Avito profile.
- `AVITO_CHROME_EXECUTABLE_PATH` optionally selects an explicit browser executable. When set, it takes precedence over the channel setting.
- `AVITO_CHROME_CHANNEL` optionally selects another installed Playwright browser channel; its default is `chrome`.
- The existing profile selection via `resolve_avito_chrome_profile()`, `headless=False`, locale, CAPTCHA flow, navigation logic, and Cian CDP path are unchanged.

## Configuration examples

Default Google Chrome:

```dotenv
# No additional variable required.
```

Explicit executable:

```dotenv
AVITO_CHROME_EXECUTABLE_PATH=/path/to/chrome
```

Alternative installed channel:

```dotenv
AVITO_CHROME_CHANNEL=msedge
```

Do not set an executable path copied from another machine. Keep local browser paths in the local environment only; do not commit machine-specific values or secrets.

## Validation scope

- Added regression coverage for default Chrome channel, explicit executable path, alternate browser channel, and removal of the fixed Windows path.
- GitHub Actions validation is required for this code change.
- No Chrome, Playwright browser, Avito/Cian page, Worker, Render service, database, or external API was launched or contacted as part of this change.
- This is code/test validation only, not browser runtime or end-to-end verification.
