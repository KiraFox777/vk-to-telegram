# Git state — current source of truth

Текущий источник истины: [единый handoff](README.md) и live [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245). `main` baseline: `520cefa6468d58c83ef8972c2b5b9bd1fdc32329`. PR #245 остаётся base `main`, Draft/Open/unmerged; не сливать. Ветка: `fix/telegram-legacy-callback-idempotency`; точный текущий HEAD, число коммитов и mergeability всегда читать из GitHub PR metadata.

Последний code-and-test SHA: `540030f152bbb265c9a86290f73e6d716e09b415`. Python CI: **988 passed, 11 skipped, 38 subtests**, `py_compile` passed (push run [48843923312](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48843923312)); disposable PostgreSQL 16 migration 001–011/media integration: **2 passed** on preceding code-and-test SHA `bd63ea32c808a25e6844f369d33dbd5b2bafe199` (PR run [48840495067](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48840495067)). The latest change is code/tests/config-example only; no migration changed. No live Cloud.ru or staging acceptance.

Кодовые изменения: media queue использует PostgreSQL `clock_timestamp()` для lease expiry/reclaim, создания и продления lease, owner checks и retry/defer scheduling, предотвращая проверку истёкшего lease по transaction-start `NOW()` после row-lock wait; регрессии покрывают claim/renew/complete/retry/defer. Telegram media downloader запрещает redirects и отклоняет 3xx для token-bearing getFile/download GET; Cloud.ru endpoint rejects embedded URL userinfo; staging bot identity probe checks `@KiraF_StagingBot` on both Frankfurt service IDs. Static webhook setter is now pinned to acceptance service `srv-dcc5cr6q1p3s738efk3g`; test-FRA is explicitly denied. Diagnostics-only mode prevents all setter API calls; legacy target/username override env vars are ignored. This is code-only; no live Telegram, Cloud.ru, Render mutation, DB or queue operations.

Stage 3 remains **code-integrated, runtime-incomplete**: `media_sync_executor.py` remains a standalone CLI and now also has a guarded opt-in daemon-thread entry inside the existing acceptance Web Service. It starts only after `@KiraF_StagingBot` identity verification and read-only `getWebhookInfo` confirms the exact acceptance URL, with exact acceptance service ID, queue/auth/webhook-secret checks, staging DB URL validation and Cloud.ru client/bucket preflight. `MEDIA_SYNC_EXECUTOR_ENABLED` defaults OFF; this work did not set it or deploy the code. The existing Frankfurt Free Web Service may sleep, so the embedded loop is not a continuous-worker guarantee. Local staging Worker is OFF; do not create a Render Background Worker. No live consumer is active. Cloud.ru bucket/credentials are not provisioned; staging migrations 010/011 are not confirmed applied; staging Aiven credential rotation and exact DB/queue identity remain blocked.

Second bot remains a single-token-per-process model: one `TG_BOT_TOKEN` and one `TELEGRAM_WEBHOOK_SECRET` per service. The identity probe covers test-FRA and acceptance; static `setWebhook` is acceptance-only, with diagnostics-only fail-closed. Fresh read-only logs show acceptance was the observed webhook owner at 16:44 UTC. Acceptance exposes legacy webhook override variable names (values not read), which current PR code ignores. Local staging team Worker now requires `TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID` and an exact URL match. The current static second-bot webhook target is acceptance-only; test-FRA, Oregon, missing owner ID and mismatched URL fail closed. `.env.staging.example` carries a placeholder; no local `.env` or PC file was changed. The owner must still confirm/set the acceptance service ID and URL before the local Worker can run; it remains OFF. Do not change secrets, webhook, Render, databases, queues or start any Worker without separate permission.


### Render runtime verification — 2026-12-11 (read-only)

**Owner clarification (2026-12-11):** Frankfurt Render Web Services are the currently used staging application environment. The local Worker on the user's PC is currently switched off. The absence of a Render Background Worker is not a missing staging service and is not a reason to provision one; the intended local staging Worker is simply inactive. Do not start it until staging DB/queue identity and isolated Chrome/CDP profile ownership are verified.

- Confirmed in the selected Render workspace: four Web Services, no Background Worker; all services have Auto Deploy off. The two Frankfurt staging Web Services run different historical branches, not PR #245: `feature/postgres-foundation` and `test/add-object-atomic-enqueue-recovery`.
- Fresh read-only logs (2026-12-11 16:30–17:20 UTC) show acceptance `gunicorn app:app --timeout 240`, DB probe OK, migrations up-to-date, expected bot identity, `setWebhook` to its own host and `pending=0`; it received SIGTERM at 17:10:15, but no Render event explains the cause. Test-FRA had no logs in that later window. This supports acceptance as the observed webhook owner and aligns with the PR's current static acceptance-only setter target. It does not prove exact DB identity; Render's Oregon Free PostgreSQL remains inaccessible through the empty IP allowlist, which was not changed.
- Earlier clean SIGTERM observations are historical; do not assume idle spin-down without a corresponding event. Earlier Dec 9 DB-pool timeout and Add Object claim errors remain historical signals.
- No secret values were read; no Render mutations, deploys, restarts, migrations, webhook changes, Worker starts or external deliveries were performed. Full evidence is in the canonical handoff and RISKS_AND_TODO.md.

Последние изменения в интеграционной ветке:
- Team Worker sending lease is 120 seconds; the local worker heartbeat is now clamped to 10–60 seconds so configured intervals cannot exceed the active sending lease. Regression test covers a 300-second environment setting.
- Cian and Avito Telegram acceptance acknowledgements use the shared result classifier; unknown ack no longer generates a false enqueue-failure message. Unhandled pre-enqueue failures request provider retry, and affected exception logs now expose only exception types, not token-bearing URLs.
- All Telegram Bot API POST call sites in `telegram_listing_callbacks.py` now go through a helper that disables redirects and rejects 3xx as unconfirmed; regression tests cover 307 and no-follow behavior.
- VK `message_new`: authorization/database outages and unhandled pre-enqueue failures now return retryable 503 instead of acknowledging and losing the event; enqueue retries remain idempotent by event key. Once VK Youla has entered `sending`, uncertain outcomes remain quarantined as `unknown` and are acknowledged to prevent replay. Regression tests cover both boundaries.
- Telegram redirects отключены во всех обнаруженных API POST call sites в app.py, vk_workflow.py, vk_database.py и Worker wrappers; 3xx в durable listing delivery — unknown, без небезопасного media-to-text fallback.
- Cian loader поддерживает ручное прохождение challenge в другой вкладке того же CDP browser context и один reload исходной страницы; CAPTCHA не обходится.
- VK wall photo extraction выбирает наибольший валидный rendition по width × height, не полагаясь на порядок sizes в API response.
- Local media uploader closes the direct Cloud.ru PUT response in a finally block; regression test asserts response closure.
- Staging acceptance and pool connection errors are now redacted: target validation precedes connection, raw driver errors are suppressed, and pool checkout/shutdown logs emit exception types only. The manual read-only staging-admin workflow now suppresses driver exception text as well; it was not dispatched, and the old main-branch copy must not be run before an approved merge/backport.
- Local media uploader authenticated API requests disable redirects and close responses, preventing `X-Local-Secret` forwarding to redirect targets; regression covers HTTP 302.
- Worker config проверяет точное соответствие acceptance Render service ID и URL. PostgreSQL drivers прогреваются при старте приложения без DB connection.
- Lease ownership/renewal/expiry в team_jobs.py и team_events.py используют PostgreSQL clock_timestamp(), а не transaction-stable NOW().
- VK duplicate guards учитывают исторический vk_sent_at: retryable error после предыдущей успешной публикации не позволяет другой source URL того же property создать дубль.
- PR #204: его единственный уникальный тестовый intent по attempt accounting адаптирован к текущему progress-aware SQL в #245; буквальный predicate из старого diff не соответствовал текущему SQL. PR остаётся открытым.
- PR #205: key atomic outbox/source-listing, lease fencing, sender handoff, retry accounting и Cian recovery behavior присутствуют в #245. Startup migration switch и configurable webhook target override намеренно не портированы; не сливать diverged branch wholesale.
- PR #211: docs-only; safety facts (Frankfurt Render Web Services as active staging, local PC Worker currently off, unverified DB identity, Aiven vs Render Free PostgreSQL distinction) перенесены в актуальный handoff.
- VK outbox repeat enqueue использует append-only history; owner notification создаётся только после финального исхода.
- Source relink теперь fenced по последнему outbox intent, vk_sent_at и непустому vk_message_ids; legacy publication evidence сохраняется даже если timestamp неизвестен.


### Live residual PR comparison — 2026-12-11

- PR #204 is still open; its only residual file is `tests/test_property_catalog.py`. The five-line assertion on that branch uses an older SQL literal. The cumulative branch already has the adapted progress-aware assertion for `status='processing'`, `next_photo_index`, and `photo_count`; no separate runtime code change was identified in #204.
- **PR #205 post-line-level evidence check (2026-12-11):** live PR #205 is base `feature/postgres-foundation` at `c0b8c71a669970160ae43ab4e4bb8bd97dfdd6c7`, head `d30fd1ca3c243435bb627830879e98edbe5a7ed1` (119 commits / 26 files, open/unmerged). Its base is the merge base with #245; #205 is diverged, not an ancestor to merge wholesale. Compared the #205 and #245 versions of the core files and their regression suites. The #245 tree contains explicit coverage for the same critical guarantees: atomic catalog/outbox transaction and savepoint isolation; source-listing transition to `sending` under the same live outbox lease; rollback on source-state conflict; lease expiry/recovery and stale-worker fencing; expired `sending` to `unknown`; sender claim handoff; repeat/edit publication policy; and PostgreSQL acceptance tests. Current test names include `test_outbox_managed_sender_does_not_reread_stale_source_status`, `test_saved_listing_add_runs_upsert_and_new_publication_intent`, `test_catalog_save_and_vk_outbox_insert_share_one_transaction`, `test_mark_catalog_vk_delivery_sending_updates_source_under_same_lease`, `test_mark_catalog_vk_delivery_sending_rejects_source_state_conflict`, `test_recover_expired_catalog_vk_delivery_marks_source_and_outbox_unknown`, `test_catalog_vk_finish_lease_conflict_does_not_overwrite_recovered_draft`, and `test_outbox_send_transition_rolls_back_when_source_status_conflicts`. The current PostgreSQL acceptance module has 10 cases, including independent-connection `SKIP LOCKED`, expired processing/sending recovery, late-finisher rejection, null-lease handling and atomic rollback. This is code/test presence, not a live Aiven acceptance rerun.
- Compared core file contents at #205 head and #245 HEAD: `listing_drafts.py` is byte-for-byte identical; `app.py`, `property_catalog.py`, `team_worker_api.py`, `telegram_listing_callbacks.py`, `vk_database.py`, `worker_config.py` and the associated tests have evolved on #245. Do not copy older #205 file versions over the cumulative implementation; reconcile behavior against current tests instead. PR #245 latest Python and disposable PostgreSQL media integration Actions on `bc2d98003f31feffdf8151d571ae045fc802f562` both succeeded (runs 48820203585 / 48820203561; duplicate workflow triggers also succeeded).
- PR #205's unique `docs/project-context/ADD_OBJECT_CURRENT_STATUS_2026-12-07.md` is absent from #245. It contains a historical checkpoint, not a current runbook: its migration state is 001–008 and its staging observations date to 2026-12-08. It records a corrected five-test Aiven acceptance run (5 passed, 77.63s) and confirms that the same run disclosed the staging Aiven DATABASE_URL credential. Retain the acceptance result as historical evidence only; current handoff supersedes the migration state (001–009 recorded; 010/011 pending) and credential rotation remains unconfirmed. Do not add this stale standalone document to the current docs tree.
### PR #205 residual line-by-line reconciliation — 2026-12-11

- Rechecked focused PR #205 patches against #245 at `87e63bc568092cd06f7e4eb2c409ad0a62f8fb89`, including `app.py`, `team_ingress.py`, `avito_parser_playwright.py`, `worker_config.py`, `team_worker_api.py`, `telegram_listing_callbacks.py` and their regression suites.
- Cian manual challenge recovery in another tab and navigation-commit timeout handling are present in #245; current `tests/test_cian_page_ready.py` explicitly covers reload of the original tab after a challenge is solved elsewhere and continues polling after a navigation commit timeout. #245 also adds stronger sanitized document snapshots and main-frame response tracking.
- Acceptance-service identity mapping is present in #245: `worker_config.py` maps the exact acceptance Render service ID to its exact approved URL, and tests reject service/URL cross-pairing.
- PR #205 Telegram Avito duplicate-event protection is superseded by #245's broader durable Telegram event-key implementation: stable update IDs, chat-scoped fallback keys, duplicate suppression, claim-to-sending fencing, and retryable 503 for pre-enqueue failures. Current `tests/test_app_team_queue.py` covers these boundaries; #245's newer event handling also covers Youla/Cian/VK paths beyond #205's narrower Avito case.
- PR #205's saved-draft repeat-add intent is already represented by `test_saved_listing_add_runs_upsert_and_new_publication_intent`; the later #245 fix adds truthful outbox retry-state handling for exhausted/missing delivery rows. Outbox-managed sender and finish logic in #245 retains the durable outbox as the source of truth and avoids stale source-status rereads.
- PR #205's `include_add=False` keyboard change remains intentionally unported: #245 retains the explicit Add action after save because the supported workflow allows an intentional repeat publication; the repeat-add regression protects that behavior. This is a product/UX policy choice, not a missing reliability guarantee.
- PR #205's `TEAM_AUTH_LOOKUP_START/DONE` timing in `team_ingress.py` remains observability-only and is not required for correctness. #245 already records the outer Telegram authorization gate duration and has broader callback/queue timing; no sensitive identity values are needed for those logs.
- PR #205's migration-on-start flag and configurable webhook service/URL/bot overrides remain intentionally excluded. They expand runtime mutation/configuration surface and are not needed to preserve atomic outbox behavior; no migrations or webhook changes were performed.
- The only PR #205 unique document remains the stale 2026-12-07 Add Object checkpoint; it is retained as historical evidence only, not copied over current migration/credential state.
- Fresh CI for current HEAD `87e63bc568092cd06f7e4eb2c409ad0a62f8fb89`: Python tests **967 passed, 11 skipped, 38 subtests**, `py_compile` passed (run [48829651228](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48829651228)); disposable PostgreSQL 16 migration/media integration **2 passed** (run [48829651408](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48829651408)). These runs validate CI only, not Frankfurt staging/Aiven runtime.

- **Disposition after code reconciliation:** the core atomic outbox/lease/recovery/sender/repeat-publication behavior is represented in #245. One real gap was found and fixed: Add Object previously told users every `error` would retry automatically, even after the 3-attempt budget was exhausted or when outbox creation failed and no row existed. Commit `36c3c7b67dd29af29242fee5c8e00c3767411510` now reports retryability only when a delivery row confirms `attempts < 3`, fails closed for missing attempt metadata, clearly marks no-row enqueue failure as manual-review/no-auto-retry, and persists the draft error status. Tests cover attempts 2/3 and failed enqueue. The PR #205 saved-draft repeat-add regression was ported in test-only commit `81c90a71b337fe90a5a53d5e6077a9115f388d74`; the outbox-managed sender no-stale-status-reread regression was added in `14bbd4f6f3a8611e867645fabefc77773e19a655`. Optional migration-on-start and configurable staging webhook-target/diagnostics override remain intentionally excluded; the `include_add=False` keyboard change and generic TEAM_AUTH_LOOKUP timing are UX/observability-only and remain unported (the current editor retains the Add action for explicit repeat intents; Telegram auth-gate timing is logged elsewhere). The historical standalone Add Object status doc is not copied because its 001–008 migration snapshot is superseded; its 5-test Aiven pass is retained only as historical evidence, with the credential leak still a blocker. PR #205 remains open/unmerged; no service, secret or database was changed.
- The preceding residual-PR note is superseded by the detailed file-by-file PR #205 disposition above. Do not merge the diverged branch wholesale.
- PR #211 remains an old docs-only Draft based on a stale `main` SHA and diverges from the current cumulative branch. Current safety/handoff facts are selectively carried into the maintained project-context docs; do not merge the old docs branch wholesale.

Перед продолжением всегда сверять live PR #245 и не считать CI доказательством runtime/staging acceptance.

Ниже сохранён исторический журнал Git-состояний. Старые разделы не удалялись; их ветки и SHA действительны только для дат соответствующих записей.

---

# Текущее состояние GitHub — 2026-12-04 (после PR #187)

- Интеграционная ветка: `feature/postgres-foundation`.
- Последний функциональный merge: PR [#187](https://github.com/KiraFox777/vk-to-telegram/pull/187), commit `4bc6fbd22884eb4ef5440df6bbec6eb9e99680e0`.
- PR #187 исправляет извлечение Avito meta price независимо от порядка HTML-атрибутов; все 3 pre-merge CI checks прошли.
- PR #185 исправляет Unicode decoding JSON fallback; все 3 pre-merge CI checks прошли.
- PR #183, #180 и #177 — предыдущие Avito этапы; PR #184 и #186 — документационные синхронизации.
- Post-merge CI PR #187 выполняется отдельно; runtime/E2E не запускался.
- PR #124 head `a78efa7649266bb49379d45913e8228837d14243` является ancestor #245; #245 — cumulative promotion candidate, PR #124 отдельно сливать не нужно.
- Локальная Windows-копия, stash, backups, Render, DB, Worker, production и внешние интеграции не менялись.

---

# Текущее состояние GitHub — 2026-12-04 (дополнение после PR #185)

- Интеграционная ветка: `feature/postgres-foundation`.
- Последний функциональный merge: PR [#185](https://github.com/KiraFox777/vk-to-telegram/pull/185), commit `460c1cbed373d39b01441cb536b789ebcff4ab12`.
- PR #185 исправляет Unicode decoding в Avito JSON fallbacks; pre-merge CI: 3 checks success. Post-merge checks выполняются отдельно.
- PR #184 (документационная синхронизация) также merged, commit `e4897660fd7a983d97852e7b7894ff64a850f2a7`.
- Предыдущие Avito этапы: PR #177, #180 и #183 merged; детали в `AVITO_CIAN.md` и `CHANGELOG.md`.
- PR #124 — исторический foundation PR; его head уже входит в ancestry #245, поэтому отдельный merge создаст дублирование.
- Локальная Windows-копия, stash, backups, Render, DB, Worker, production и внешние интеграции не менялись.

---

# Текущее состояние GitHub — 2026-12-04

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Интеграционная ветка: `feature/postgres-foundation`.
- HEAD после merge PR #183: `7da81cf4da57128a9abb2b94d2ebffe6b6e95d4e`.
- PR #177, #180 и #183 объединены в интеграционную ветку; последний merge — Avito synthetic HTML fixtures.
- PR #124 по-прежнему открыт, но его head уже ancestor #245. Текущий #245 заменяет отдельное promotion foundation; не выполнять отдельный merge #124.
- Source PRs #172/#173 остаются открытыми как история Stage 3; их design/code изменения селективно интегрированы в cumulative PR #245. Migration 011 не применялась к Aiven; Render worker, Cloud.ru bucket и runtime flags не активированы.
- GitHub-изменения не обновляют автоматически локальную Windows-копию. Перед локальным переключением проверить `git status --short --branch`, сделать fetch и сохранить все пользовательские изменения/stash.
- Никаких локальных веток, stash, backups или файлов пользователя в рамках этих GitHub операций не удалялось и не изменялось.
- Render deploy, env, DB, Telegram/VK integrations, Worker и production не изменялись.

---

# Git: главная ветка, локальная папка и порядок изменений

Дата актуализации: **2026-11-12**.

## Репозиторий и источник истины

- GitHub: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Главная ветка: **main**.
- PR #31 завершился merge commit `7d41641`; затем в main добавлены desktop/local-server изменения. Текущий HEAD main: `7482585ecebcf901d05e243ee283d887b2756bcd`.
- Последние значимые PR: [#30 — Integrate shared Avito and Cian local worker](https://github.com/KiraFox777/vk-to-telegram/pull/30) и [#31 — Fix Cian studio room detection](https://github.com/KiraFox777/vk-to-telegram/pull/31); оба merged.
- Интеграционный commit: [59df5d5](https://github.com/KiraFox777/vk-to-telegram/commit/59df5d564c122fd878674dd1c1fbad315cc9bc07). Последний фикс студии: [7d41641](https://github.com/KiraFox777/vk-to-telegram/commit/7d41641b0d2ee5be3395bf6fe08b6271dbb386f6).
- Render был вручную развёрнут на более раннем commit `59df5d5` (LIVE по последней подтверждённой записи). После commit `7482585` новый deploy не выполнялся.

**Правило:** код, который должен стать новой рабочей версией проекта, в конечном счёте должен попасть в GitHub main. Не считать старую локальную ветку источником истины, если она расходится с origin/main.

## Актуальное состояние после переноса desktop-инфраструктуры (2026-11-12)

- После завершения локальной миграции GitHub `main` и локальный `main` были синхронизированы на кодовом commit `7482585ecebcf901d05e243ee283d887b2756bcd`.
- Затем эта документация была обновлена напрямую через GitHub отдельными commits. Локальный clone пользователя ещё не получил эти документационные commits и перед следующей разработкой должен быть fast-forward обновлён.
- Локальная папка: `D:\БОТ\GITgabClone\vk-to-telegram-main`.
- Последняя проверка пользователя: `git status -sb` → `## main...origin/main` (чисто, без ahead/behind).
- Два коммита, отправленные в рамках переноса:
  - `cd01c39` — `Add desktop panel and local worker server`;
  - следующий коммит — `Add local server start and stop scripts`.
- Push сначала получил HTTP 408, но повторный `git push origin main` завершился успешно и обновил remote с `9d28e44` до `7482585`.
- Старый каталог `D:\БОТ\GITgabClone\vk-to-telegram` — резервная копия; новые изменения в нём не делать. Не удалять и не синхронизировать его автоматически.
- Перед каждой новой задачей всё равно выполнять `git status -sb` и проверять, что рабочая папка — именно новая.

## Основной локальный каталог

Подтверждённый актуальный Windows-путь:

D:\БОТ\GITgabClone\vk-to-telegram-main

Это основная локальная clone/workspace, ветка `main`. На момент последней локальной проверки (до прямого обновления документации в GitHub) она была синхронизирована на `7482585` и имела чистое рабочее дерево. Перед следующей работой синхронизировать с текущим `origin/main`.

Прежняя папка:

D:\БОТ\GITgabClone\vk-to-telegram

Оставлена резервной копией. Не использовать её для новых изменений, не удалять и не перезаписывать без отдельной инвентаризации и согласия.

Перед работой в PowerShell:

```powershell
Set-Location "D:\БОТ\GITgabClone\vk-to-telegram-main"
git status -sb
git branch --show-current
git fetch origin
git status -sb
git log -1 --oneline
```

Для новой задачи создавать отдельную feature-ветку от актуального `origin/main`. Не делать разработку прямо в `main`. Сначала проверить чистоту рабочей копии. Не делать reset/clean и не терять локальные правки ради синхронизации.

## Куда вносить следующие изменения

**Правильная схема разработки:**

1. Начать с актуального origin/main.
2. Убедиться, что локальные изменения сохранены и рабочая копия не содержит чужих незакоммиченных файлов.
3. Создать отдельную feature-ветку от актуального origin/main, например feature/cian-room-type-fix.
4. Изменять нужные файлы в локальной папке D:\БОТ\GITgabClone\vk-to-telegram.
5. Запустить узкие тесты, затем дополнительные тесты по затронутым компонентам.
6. Просмотреть git diff и git diff --check; добавить только конкретные файлы, не делать git add . автоматически.
7. Commit и push feature-ветки.
8. Открыть PR из feature-ветки в main.
9. После CI и review влить PR в main.
10. Отдельно выполнить/проверить Render deploy из актуального main.

Не вести новые рабочие изменения непосредственно в main и не продолжать вслепую в старой avito-worker-main. Если эта ветка содержит полезные локальные правки, их нужно сначала сравнить с main и переносить выборочно, а не сливать всю ветку без анализа.

## Приоритетный и удобный метод точечных исправлений: GitHub → локальная папка

Этот порядок подтверждён на исправлении Cian studio detection (PR #31) и является предпочтительным для похожих багфиксов, особенно когда локальная ветка содержит независимые пользовательские изменения.

### Этап A. Исправление через GitHub

1. Уточнить симптом и получить воспроизводимый пример (URL/входные данные/фактический и ожидаемый результат).
2. Проверить актуальный GitHub `main` и создать отдельную feature-ветку **от свежего main**, не от старой локальной ветки.
3. Найти минимальное место ошибки; внести узкий исправляющий diff. Не переписывать файл целиком без необходимости.
4. Добавить regression test, который воспроизводит исходную ошибку и проверяет ожидаемое поведение. По возможности учесть соседний сценарий, чтобы не сломать существующую логику.
5. Запустить относящиеся тесты и CI; просмотреть diff. Не считать фикс готовым только потому, что код выглядит правильно.
6. Открыть PR в `main`. Проверить changed files, diff, CI и mergeability.
7. После явного согласования влить PR в `main`. Зафиксировать merge commit/SHA. **Сам merge не означает, что локальная папка или Render обновились.**

### Этап B. Выборочный перенос из GitHub main в локальную рабочую папку

1. До любых действий в локальной папке проверить `git status -sb` и текущую ветку. Не предполагать, что это `main`; в нашем рабочем каталоге использовалась `avito-worker-main`.
2. Если есть незакоммиченные изменения или untracked-файлы, не делать `pull`, merge веток или массовую синхронизацию. Сначала определить, какие файлы принадлежат текущей работе.
3. Выполнить `git fetch origin main`. Это обновляет remote-tracking ref, но не переключает ветку и не перезаписывает рабочие файлы.
4. Проверить, изменён ли целевой локальный файл по `git status --short -- <file>`. Если он чистый, сравнить его с `origin/main:<file>`; если изменён — сначала изучить и сохранить пользовательскую версию, не перезаписывать её автоматически.
5. Получить точную версию нужного файла из `origin/main` во временный файл. Для Windows PowerShell и кириллицы использовать прямой вывод Git через CMD, чтобы избежать перекодировки:
   ```powershell
   cmd /c "git show origin/main:<path> > %TEMP%\\<filename>"
   ```
6. Сравнить локальный файл с временной копией через `git diff --no-index`. Убедиться, что diff содержит ожидаемый фикс, а не посторонние изменения/повреждение кодировки.
7. Перед заменой сделать резервную копию целевого локального файла. Затем скопировать только этот проверенный файл. Не переносить весь `main` поверх рабочей папки.
8. Запустить локальные regression tests и относящиеся тесты. Затем выполнить реальный E2E тест только если он отдельно разрешён и безопасен.
9. Проверить итоговый `git status` и diff. Не коммитить и не отправлять локальную ветку автоматически: GitHub main уже содержит фикс, а локальная папка может иметь другую историю и независимые изменения.

### Этап C. Render — отдельно

Render deploy не является частью переноса локального файла. Сначала определить, менялся ли код, который действительно исполняется на Render. Для локального-only парсера Cian deploy не нужен. Если изменён Render-side код, отдельно проверить настройки auto-deploy и получить явное разрешение перед deploy.

### Подтверждённый пример: исправление студии в Cian

- PR [#31](https://github.com/KiraFox777/vk-to-telegram/pull/31) создан от свежего `main`, изменил `cian_parser.py` и `tests/test_cian_parser.py`.
- Логика: заголовок конкретного объявления (`og:title`, `twitter:title`, затем `<title>`) имеет приоритет для распознавания студии; `ё` нормализуется в `е`; при обнаружении студии устанавливается `rooms = "Студия"`; старый поиск числового количества комнат остаётся fallback.
- Regression test проверяет, что в заголовке объявления указана студия, а посторонний текст страницы содержит «1-комнатная квартира» — посторонний текст не должен переопределить тип объявления.
- PR CI: workflow `Python tests` — success; `Run tests` и `Compile worker modules` — success.
- PR #31 влит в main; merge commit: `7d41641b0d2ee5be3395bf6fe08b6271dbb386f6`.
- Локальная ветка пользователя оставалась `avito-worker-main` с множеством независимых изменённых и untracked-файлов. Вместо pull/merge выполнен fetch, проверено состояние только `cian_parser.py`, сделана резервная копия `cian_parser.py.bak-before-studio-fix`, затем перенесён только этот файл.
- Локальный тест: `python -m pytest tests\\test_cian_parser.py -q` — **4 passed**; одно предупреждение AnyIO/pytest о deprecated `CallSpec2` не является ошибкой.
- Реальная повторная обработка объявления [336109256](https://penza.cian.ru/rent/flat/336109256/) в Telegram подтвердила правильный заголовок и поле `🏠 Студия`; цена 14 000 ₽, площадь 28 м², этаж 1/16 и остальные показанные поля присутствовали. Бот сообщил, что объявление уже находится в VK database и повторный черновик не создан.
- Render не менялся и для этого локального парсерного фикса не требовался.

## Render

- Render service: vk-to-telegram-1.
- URL: https://vk-to-telegram-1.onrender.com.
- Dashboard: https://dashboard.render.com/web/srv-d90ja4btqb8s73ft58a0.
- Service ID: srv-d90ja4btqb8s73ft58a0.
- Deploy после PR #30: commit 59df5d5, статус LIVE.
- На момент последнего deploy auto-deploy был выключен; deploy инициировался вручную. Перед будущим релизом проверить актуальную настройку.

## Что изменил PR #30

Состав файлов PR: .github/workflows/tests.yml, .gitignore, app.py, avito_parser.py, avito_parser_playwright.py, avito_queue.py, avito_worker.py, cian_parser.py, start_worker.bat, stop_worker.bat, тесты worker/queue/Cian/VK и worker_config.py.

PR перенёс shared Avito/Cian worker в main, убрал прямой Cian parsing из Render webhook и подключил Cian к общей очереди. Также добавлены защищённые переходы очереди, поля объявления для VK workflows и CI.

## Не смешивать

- GitHub main — целевая и авторитетная ветка.
- Локальный clone — рабочая копия, которая может отставать или содержать незакоммиченные правки.
- Feature branch — место для новой задачи до PR.
- Render — развёрнутая версия; после merge она не обязательно меняется автоматически.
- Старые handoff и backup-каталоги — история, не источник актуального кода.

## Защитные правила

Не выполнять без отдельного разрешения:
- git reset --hard, git clean, force push;
- удаление веток/worktrees/backups/untracked-файлов;
- массовый git add . / git add -A;
- commit, push, PR, merge и deploy (это отдельные действия).

Перед каждым изменением получать свежий status и изучать конкретный diff. Секреты из .env не выводить и не включать в документацию.


## Контрольная точка 2026-11-30 — подготовка второго Telegram-бота

- GitHub main: 729f5bde17b8d27520ee93a96ae25085d60df04d (merge PR #116).
- Render production vk-to-telegram-1: branch main, Auto Deploy OFF; не менять.
- Render staging vk-to-telegram-test: branch feature/postgres-foundation, Auto Deploy OFF; live deploy d06ef5e822c1b8a4b915c64fde4c42b93812cd17 от 2026-11-19.
- feature/postgres-foundation сравнение с main: 0 ahead / 162 behind. Уникальных коммитов в feature относительно main нет, однако branch используется открытым PR #98 как base; не перемещать ref до отдельной проверки PR diff и согласования способа сохранить его уникальный Cian runtime report.
- PR #79 направлен в отдельную ветку test/staging-main-integration-20261119, не в Render target branch; не считать его обновлением текущего staging service.
- Секреты и значения env не читались. Render DATABASE_URL target и текущий TG_BOT_TOKEN test service не подтверждены.


## Контрольная точка 2026-11-30 — staging branch synced

- main HEAD: c59103320f330ba09644adf0095a30b4a0d571b0 (после PR #118).
- feature/postgres-foundation HEAD: 2f83177f9328c0c35cf3aa9a585e15a11ce4f434 (merge PR #119).
- Сравнение main → feature: ahead 1 / behind 0, changed files 0; дерево исходников совпадает. Дополнительный commit в feature — merge commit для сохранения истории.
- Render vk-to-telegram-test отслеживает feature/postgres-foundation, Auto Deploy OFF; live deploy всё ещё d06ef5e822c1b8a4b915c64fde4c42b93812cd17 от 19.11.2026.
- Единственный локальный Worker production-only; не использовать для staging и не останавливать/перенастраивать.
- PR #205 сообщает о раскрытии staging Aiven DATABASE_URL credential в pytest output; ротация не подтверждена, до неё credential считать скомпрометированным. Acceptance fixture и pool logging теперь подавляют DSN-bearing exception text, но credential rotation всё равно обязательна.
- Render deploy не запускался; service settings/env, Aiven, Telegram token/webhook не менялись.
- PR #98, #64, #63, #62, #60, #59 и #58, у которых feature/postgres-foundation является base, оставлены открытыми. Часть теперь mergeable=false; не закрывать/не сливать без сохранения и проверки уникального содержимого.
- Следующий стоп-гейт: Render DATABASE_URL target и наличие/отсутствие production Telegram credentials на staging service не подтверждены. До проверки не запускать deploy, webhook mutation, migrations, Worker или реальные парсеры.
