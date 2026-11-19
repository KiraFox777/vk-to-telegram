# Task 011 — VK-to-Telegram media delivery resilience

## Findings and changes

- `requests.get()` failures during photo download were already caught and retried up to three times per photo. If all photos were unavailable, the post went through the text-only send path. Added a mock regression for this fallback and HTML escaping.
- An exception from `sendPhoto` or `sendMediaGroup` escaped to the outer handler, which returned `False` without trying the post text. Media-send exceptions now trigger exactly one text-only attempt in the same Telegram channel.
- HTTP failures and Telegram JSON `{"ok": false}` already selected the text fallback; tests now cover HTTP failure even when the body claims success, JSON rejection on an album, and a rejected text fallback.
- Delivery returns success only when HTTP is successful and Telegram JSON has `ok: true`. If text fallback is rejected or raises, `send_to_tg()` returns `False`; the VK callback responds 503 and leaves the post unprocessed. After confirmed delivery, the post is marked processed and duplicate callbacks are ignored.
- User supplied VK text remains escaped for Telegram HTML (`<` and `&` become entities), while the existing bold contact footer remains formatted.

## Tests

Python: `D:\БОТ\GITgabClone\vk-to-telegram-main\.venv\Scripts\python.exe`, Python 3.14.6. No dependency changes.

- `python -m py_compile app.py tests/test_listing_pipeline.py` — exit 0.
- `pytest -q tests/test_listing_pipeline.py tests/test_worker_routing.py tests/test_avito_worker.py tests/test_worker_api.py` — **42 passed, 17 subtests passed**.
- Default suite, `pytest -q` — **75 passed, 20 subtests passed**.

Tests ran on a temporary source copy because importing the worker creates `logs`. The copy excluded `.env*`, `.venv`, Git metadata, logs, backups, safety copies and archives. Bytecode/cache output was redirected to temporary paths. The temporary copy was removed after testing.

No Worker loop, live parser, Chrome, website, CAPTCHA, or external API was run. No database, deployment environment, secrets, safety copy, backup, or stash was accessed.
