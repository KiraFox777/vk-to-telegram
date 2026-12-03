## 2026-12-03 — Follow-up media pipeline code review

- Fixed an unbound `selected` reference in `enqueue_local_media_assets`, which prevented local media intent registration from completing.
- Fixed partial Telegram fallback selection so only uncovered/failed photo slots are returned and queued; covered local slots no longer cause a missing-key lookup.
- Fixed uploader restart handling for assets already marked `failed_permanent`, symlinked spool-root acceptance, and mixed-version worker-job recovery.
- Saturated retry counters at the manifest validation limit and clarified Cloud.ru HEAD match/missing/mismatch semantics.
- Added regression coverage for local intent batch registration, partial fallback, terminal-state restart, symlink spool root, mixed media versions, out-of-order SQL RETURNING rows and mismatched HEAD metadata.
- CI remains unavailable for the newest changes: GitHub Actions exits before runner allocation (runner ID 0, zero steps). No green result is claimed.

## 2026-12-03 — Local media spool, uploader, restore and fallback foundation

- Added `local_media_spool.py`: atomic local photo writes and manifest replacement, relative-only paths, image/MIME/size/pixel validation, SHA-256, restart discovery, symlink/path containment, serialized in-process manifest mutations, retry metadata and verified atomic restore.
- Wired Avito/Cian `process_job` to persist local originals behind `LOCAL_MEDIA_SPOOL_ENABLED` (default false). A spool write error is logged by type and does not stop the existing Base64 delivery path. Spool writing is synchronous before Render completion and its T1 disk-write overhead still needs measurement.
- Added `local_media_uploader.py`: separate daemon thread, one photo per cycle, Render register/presign/complete calls, direct Cloud.ru PUT with exact signed checksum headers, persistent exponential retry, safe signed-URL host/path checks, and recovery of server draft/asset IDs after a lost response.
- Added automatic restore of missing/corrupt local originals from READY Cloud.ru objects: authenticated restore URL, private streamed GET, exact size/SHA-256 check, atomic local replace. No automatic cleanup/deletion is implemented.
- Server registers local upload intents against the Telegram draft before the album is shown, using two SQL statements for up to ten photos. Telegram file-ID ingestion skips photo slots covered by active local assets. A permanent local failure is marked in PostgreSQL and queues Telegram fallback in the same transaction, including property linkage where already saved.
- Added authenticated job recovery and permanent-failure endpoints. The API and Worker flags remain default-off; no Cloud.ru credentials are sent to the local Worker.
- Review fixes: local spool failure is fail-open for delivery; symlink checks preserve lexical path identity; invalid poll interval no longer prevents Worker startup; Telegram fallback reconciliation handles partial local slots and interrupted property linking.
- Added tests for local spool invariants, retry backoff, upload request contract, restart recovery, atomic restore, permanent-failure fallback, Worker integration order, and PostgreSQL local/Telegram slot deduplication.
- Current code is in Draft PR #173 only. GitHub Actions attempts after the local spool/uploader additions ended before runner allocation (runner ID 0, zero steps). This is not a test result; no green status is claimed for these latest changes.
- No migration was applied, no Cloud.ru bucket/resources were created, no Render configuration/deployment changed, and no Windows Worker/local user files were touched.

## 2026-12-03 — предлокальный resource audit и снижение idle polling

- Добавлен PRE_LOCAL_RESOURCE_AUDIT_2026-12-03.md: официальные Cloud.ru Free Tier, актуальные тарифы, организационные квоты, bucket hard cap, versioning, retention, скрытые затраты, Render/Aiven polling, presigned API gaps, Telegram restore fallback, Base64 limits и VPN/Chrome ограничения.
- Media executor получил adaptive idle backoff 2→4→8→16→30 секунд; после появления работы быстрый интервал восстанавливается. Reconciliation cadence остаётся 60 секунд.
- Первый CI выявил устаревшее ожидание в idle-poll unit test; интервал исправлен так, чтобы первая пауза оставалась базовой. На code head ac03efc481db112e9dd41b245aaf2d573ff5be7f: Python **663 passed, 1 skipped, 38 subtests**, UI/cache success; PostgreSQL integration не затрагивалась и последний завершённый прогон остаётся 2 passed.

---

## 2026-12-03 — Add Object Stage 3 Phase 0 review fixes

- Restored the complete historical changelog from the PR base branch; the Phase 0 entry is additive and no previous project history is removed.
- Fixed Telegram draft media reconciliation transaction ownership: the initial SELECT and nested idempotent enqueue/property-link savepoints now commit together before the owned PostgreSQL connection closes. Added disposable PostgreSQL integration coverage for the full reconciliation path.
- Scoped expired-lease recovery to the claiming worker's source/operation filters; the Telegram worker no longer mutates expired Avito/Cian jobs.
- Added per-process worker-owner fencing, 300-second lease heartbeat (60-second renewal), 40 MP image dimension guard, bounded Cloud.ru SDK timeouts/retries, 60-second draft reconciliation cadence and a supporting partial index.
- Cloud.ru PutObject payload integrity now uses its documented S3 `X-Amz-Checksum-Sha256` header; presigned PUT binds the checksum header in SigV4, so object metadata is no longer the only SHA-256 evidence.
- Classified permanent media errors for immediate dead-letter and transient network/429/5xx/BadDigest for retry; retry backoff includes bounded jitter.
- Credential/permission failures and missing Cloud.ru bucket now release the lease and defer jobs without consuming attempts, protecting the durable queue from bad runtime configuration.
- Aligned the asset lifecycle contract with the atomic Telegram ingest operation: claim sets `uploading`, verified completion sets `ready`, and retry/defer returns to `retry_wait`.
- Added PostgreSQL integration coverage for owned-connection reconciliation commit and cross-source lease isolation. Exact CI results are tracked in the Phase 0 report and PR #173.

---

## 2026-12-01 — staging E2E Avito → PostgreSQL queue → local Worker → Telegram пройден

- На staging Render `vk-to-telegram-test` подключён второй Telegram-бот `@KiraF_StagingBot`, а локальный Worker запущен из отдельной clone `D:\БОТ\GITgabClone\KiraF-Staging\vk-to-telegram-staging` через `start_worker_staging.bat`.
- Пользователь отправил один и тот же Avito URL дважды. Сервер создал два самостоятельных queue jobs; локальный Worker забрал и завершил оба. Render logs подтвердили два `AVITO QUEUED`, два успешных claim и два completion HTTP 200; затем очередь стала пустой.
- Пользователь предоставил Telegram export: два ack о принятии и два результата объявления с 10 фотографиями. E2E считается успешно пройденным.
- Staging DB — Aiven `proba-postgres-test/defaultdb`; Render PostgreSQL connector к этой БД неприменим. Прямой SQL-аудит статусов именно этих двух job после E2E не выполнялся — не утверждать обратное.
- PR #124 фиксирует 362 tests + 33 subtests и compile checks. PR #124 на контрольной точке остаётся открытым; его код не считать слитым в production main.
- Copilot участвовал в coding workflow; GitHub PR/commit metadata не содержит достоверной построчной атрибуции agent vs ручных изменений. В handoff зафиксированы проверяемый scope PR и CI, без выдуманного авторства.
- Уточнено продуктовое решение: одна кнопка «Добавить объект» должна запускать сохранение и в общей PostgreSQL базе недвижимости, и в VK «Домики 3.0». Нужны независимые статусы, идемпотентность и обработка частичного/неизвестного результата.
- Полный handoff: [STAGING_E2E_AND_HANDOFF_2026-12-01.md](STAGING_E2E_AND_HANDOFF_2026-12-01.md). Production bot, Render, DB и local clone не изменялись.

---

## 2026-11-20 — зафиксировано решение об изоляции staging Telegram

- Пользователь уточнил: фактически сейчас один Telegram-бот; он обслуживает прежнюю функциональность через `vk-to-telegram-1`. Прежнее предположение, что тестовый бот уже существует, было ошибочным.
- Согласовано создать второго Telegram-бота (всего два) и использовать существующие `vk-to-telegram-test` и staging Aiven `defaultdb`; третий бот, новый Render service и новая БД не нужны.
- Основной service `vk-to-telegram-1`, его текущий бот/webhook/secrets и прежняя функциональность остаются нетронутыми. Тестовый бот будет иметь отдельные bot token и webhook secret; Telegram user ID администратора остаётся прежним.
- Отдельная staging-конфигурация/launcher локального Windows Worker должна быть спроектирована после проверки фактических зависимостей по коду. Production launcher/config и защищённый Chrome profile не менять/не переиспользовать для staging Cian.
- На момент фиксации второй бот не создан, конфигурации Render/Aiven/Worker не менялись, deploy, webhook changes, flags, migrations, Worker loop и live parsers не запускались. Следующая задача — read-only audit архитектуры, Render test service, staging DB target и локальной Worker конфигурации.

---

## 2026-11-20 — Telegram webhook origin-authentication guard identified and prepared

- Readiness review found that `/telegram` did not validate Telegram's `X-Telegram-Bot-Api-Secret-Token` header; trusting `from.id` from request JSON alone is insufficient to authenticate webhook origin.
- Added `TELEGRAM_WEBHOOK_SECRET` format validation, constant-time header comparison, HTTP 401 for a missing/wrong configured header, and fail-closed HTTP 503 when team auth/queue is enabled without a valid secret. Legacy behavior is unchanged when both flags are off and no secret is configured.
- Added regression tests for secret validation and spoofed/missing-header rejection. Official reference: https://core.telegram.org/bots/api#setwebhook
- PR [#115](https://github.com/KiraFox777/vk-to-telegram/pull/115), tested HEAD `b5aa42a02aeec74c8c310d7b5342191d75b3472f`; CI [#44653076054](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44653076054) and [#44653080023](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44653080023) passed: 291 tests + 20 subtests and py_compile.
- Implementation and validation: branch `fix/telegram-webhook-secret-guard-20261120`; see [TEAM_BOT_STAGING_READINESS_REVIEW_2026-11-20.md](TEAM_BOT_STAGING_READINESS_REVIEW_2026-11-20.md). Feature flags remain disabled; no Render secret or Telegram webhook was changed. A dedicated staging Render service and separate staging Telegram bot must be confirmed before any real webhook test.

---

## 2026-11-20 — strict read-only staging Aiven schema audit passed; PR #113 fix verified

- Strict audit workflow [#44650719051](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44650719051) завершился success на `main` SHA `a93c4c6de166a20ef6263e92941a2673a256922d`; checker подключился к staging Aiven `defaultdb` и выполнил запросы в транзакции `READ ONLY`.
- Проверены 8 таблиц и 60 колонок; найдено 68 constraints и 20 indexes. Missing/mismatched required constraints/indexes: 0; migration ledger: 2 entries, pending/unknown: 0/0, checksum mismatches: 0. Итог: `PASS: staging schema matches the repository contract`.
- Первый запуск [#44649654963](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44649654963) остановился до DB connection из-за импорта `database` при standalone запуске скрипта. PR [#113](https://github.com/KiraFox777/vk-to-telegram/pull/113) исправил sys.path и добавил regression test; CI [#44649920955](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44649920955) passed; merge SHA `a93c4c6de166a20ef6263e92941a2673a256922d`. Aiven credentials не менялись.
- Ограничение checker сохраняется: CHECK/index definitions сопоставляются по нормализованным semantic fragments, не через полный SQL AST / formal equivalence.
- Документальный итоговый отчёт: [STRICT_STAGING_AIVEN_SCHEMA_AUDIT_2026-11-20.md](STRICT_STAGING_AIVEN_SCHEMA_AUDIT_2026-11-20.md). PR [#114](https://github.com/KiraFox777/vk-to-telegram/pull/114) содержит обновление отчёта и синхронизацию проектной документации; CI для финального PR head `ca5d95c77c32dff51d3364b9905fd4bb48a38586`: [#44651464697](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44651464697) и [#44651470723](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44651470723), оба success. PR #114 merged; merge SHA `e0b1641f86e55ef50ffd04dbaf6a36522ea005d4`.
- No DDL/DML, migrations, schema repair, production DB, Render deploy, live parsers/Chrome/Worker loop, external Telegram/VK API, or public VK wall posts. `TEAM_BOT_QUEUE_ENABLED` and `TEAM_BOT_AUTH_ENABLED` remain disabled. Staging schema PASS is not rollout approval.

---

## 2026-11-20 — PR #112: strict read-only staging Aiven schema audit prepared

- Создан Draft PR [#112](https://github.com/KiraFox777/vk-to-telegram/pull/112), ветка `audit/staging-aiven-schema-contract-20261120`, base main `f15e306eef8a7e2cc401771e4ea62934df5d6424`. Кодовый checkpoint до финальной сверки документации: `a716cb83c331b5ced2a0e72ad47540a45fec6857`.
- CI [#44648051829](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44648051829), run 1039: success на кодовом checkpoint `a716cb83...` (pytest + py_compile). Последующий snapshot `98d8a7df77ddb980bead43551541f57da7da79ed` также прошёл оба CI на точном SHA: [#44648700477](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44648700477) и [#44648703118](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44648703118), оба success.
- Добавлены ручной main-only workflow с exact confirmation и read-only schema contract checker; проверяются таблицы/колонки, PK/FK/UNIQUE/CHECK, индексы, migration ledger/checksums. Credentials не выводятся, миграции/DDL/DML не выполняются.
- Review исправил NULL handling для FK target columns у не-FK constraints; correction включена в CI-проверенный HEAD.
- Добавлен подробный отчёт [STRICT_STAGING_AIVEN_SCHEMA_AUDIT_2026-11-20.md](STRICT_STAGING_AIVEN_SCHEMA_AUDIT_2026-11-20.md). CHECK/index semantic matching имеет оговорённое ограничение: fragment comparison, не полный SQL AST proof.
- PR остаётся Draft/open; merge не выполнялся. Staging audit workflow не dispatch-ился. На merge и на staging dispatch нужны отдельные подтверждения. Queue/auth flags выключены.

---

## 2026-11-20 — staging Aiven integration passed on main

- Проверен `main` HEAD `63e9e8bff509c853ed9226d4dda9875295dea40b` после PR #110.
- Staging workflow [#44645933286](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44645933286): оба jobs success, target guard и PostgreSQL connectivity успешны.
- PostgreSQL integration tests: **10 passed** — 4 job lifecycle, 3 incoming-event fencing, 1 Python heartbeat, 2 Flask webhook integration.
- Webhook tests использовали заглушки внешних эффектов; тесты выполнялись с rollback или явной очисткой. Миграции, production DB, Render, реальные парсеры, Chrome, Worker loop и внешние Telegram/VK отправки не запускались.
- `TEAM_BOT_QUEUE_ENABLED` и `TEAM_BOT_AUTH_ENABLED` остаются выключенными.
- Подробный отчёт: [STAGING_AIVEN_INTEGRATION_2026-11-20.md](STAGING_AIVEN_INTEGRATION_2026-11-20.md).

## 2026-11-20 — PR #108 merged into main

- PR #108 успешно слит в `main` методом Merge commit.
- Merge commit и проверенный HEAD main: `76cb4974aa35070a35b24db27152ec717fadcdc2`.
- Родители: прежний main `980e07fceb0a522202394a6719e122a40a41d4d5` и PR HEAD `f35c9914aeeb90528b7940efed251c6c9350fdf1`; squash/rebase не применялись.
- PR: 274 commits, 66 files, +9,426 / -283; сохранён `.github/workflows/staging-initial-admin-bootstrap.yml`.
- CI #999 и #1000 прошли на точном PR HEAD `f35c9914...` (pytest + compile application/database modules). Post-merge CI на merge SHA отдельно не подтверждался.
- В интеграцию вошли приватизационный logging fix Telegram webhook и regression test, устранение дублирующего `_is_youla_host`, а также предшествующие улучшения Youla delivery из PR #107.
- PR #104/#105/#106 по Cian challenge timeout ранее merged; история и проверки описаны в нижних записях changelog.
- Не запускались staging dispatch, migrations на реальной БД, live API, парсеры, Chrome, Worker loop или Render deploy. `TEAM_BOT_QUEUE_ENABLED` и `TEAM_BOT_AUTH_ENABLED` остаются выключенными.
- Подробный отчёт: [POST_MERGE_MAIN_2026-11-20.md](POST_MERGE_MAIN_2026-11-20.md).

## 2026-11-20 — PR #108 latest CI green

- Актуальный интеграционный HEAD перед этой записью: f2c9a81ef522cd2570c79425d7bd5732c43541df.
- GitHub Actions run #966 завершился success; pytest и py_compile прошли на актуальном PR head.
- Privacy regression test для Telegram webhook payload включён в прошедший pytest.
- PR #108 остаётся Draft, mergeable=true; merge в main не выполнялся.

## 2026-11-20 — privacy regression test

- Добавлен тест test_telegram_webhook_does_not_log_private_message_payload в tests/test_app_team_auth.py: проверяет отсутствие тела сообщения, update_id и sender ID в логах Telegram webhook.
- Новый CI запущен для актуального HEAD; результат будет зафиксирован после завершения.

## 2026-11-20 — integration PR #108 подготовлен

- Создана отдельная ветка integration/main-preserving-20261120 от main SHA 980e07fceb0a522202394a6719e122a40a41d4d5.
- Создан merge commit 840168c287cde08fa5c2e1d97d68c48e0bfaf38c с двумя родителями: main и feature/postgres-foundation SHA 316a553d747f09303c41ae629248246b4918ce9b.
- Уникальный main-only staging bootstrap workflow сохранён в объединённом дереве; другие main-only задачи доставки/тесты проверены как представленные более новыми реализациями feature.
- В app.py удалён дублирующий _is_youla_host и прекращено логирование полного Telegram webhook payload; оставлены только безопасные метаданные события.
- Открыт Draft PR #108. GitHub сообщает mergeable=true; 66 файлов, 9,328 additions, 283 deletions.
- GitHub Actions #952 прошёл: pytest и py_compile успешны. Это mock/unit CI, не live staging/DB/API verification.
- main не менялась. Нет миграций, deploy, staging workflow dispatch, live parsers, Chrome, Worker loop, Telegram/VK API calls. Queue/auth flags выключены.

## 2026-11-20 — повторная сверка после документационных обновлений

- Последняя проверка GitHub compare перед этим документальным commit: main 980e07fceb0a522202394a6719e122a40a41d4d5; feature 1dac9dfb48714462921092c90886767e733e2f04; общий base fe2cdb9b8991ed04965bd6ccac73cd6db5ff27e2.
- Состояние: diverged, feature ahead 239 / behind 52, 77 файлов. В это число входят documentation-only commits после merge PR #107; функциональная точка PR #107 — 9218c8f54baf09e0e340a3ceffc23072b0a61488.
- PR #35 по-прежнему Draft и mergeable=false. Не сливать; сначала получить и разобрать конфликты.
- VPN для Avito/Cian остаётся включённым. Никаких live действий или изменений main не было.

## 2026-11-20 — подготовка feature → main

- PR #107 проверен и слит в feature/postgres-foundation (squash commit 9218c8f54baf09e0e340a3ceffc23072b0a61488); GitHub Actions #936 прошёл tests и compile.
- Создан MAIN_INTEGRATION_READINESS_2026-11-20.md с контрольными SHA, результатом compare и безопасным планом интеграции в main.
- На момент аудита main = 980e07fceb0a522202394a6719e122a40a41d4d5; feature на момент merge PR #107 = 9218c8f54baf09e0e340a3ceffc23072b0a61488; актуальный HEAD после документационных обновлений = e536066f4d4b791707fe3c2fe0cb7079b6c5569e; общий base = fe2cdb9b8991ed04965bd6ccac73cd6db5ff27e2.
- Compare показывает diverged: feature ahead 235 / behind 52, 77 файлов (пять последующих documentation commits добавили один файл). PR #35 остаётся Draft и GitHub сообщает mergeable=false. Merge в main запрещён до разбора конфликтов и полного CI результирующего дерева.
- Кодовые изменения main не выполнялись; staging workflows, миграции, Render, Worker, парсеры и live Telegram/VK API не запускались. Queue/auth flags остаются выключенными.
- Актуальное правило: VPN для Avito/Cian должен оставаться включённым.

## 2026-11-20 — audit main → feature integration

- Добавлен [отчёт аудита main/feature](../agent-tasks/reports/main-feature-integration-audit-2026-11-20.md): сверены 52 main-only commits, кодовые различия PR #79, staging integration workflow и наличие Task 010–013 reports.
- Подтверждено, что переносить код из PR #79 не нужно: feature содержит более развитый webhook/Worker и более полное staging integration workflow. PR #79 остаётся устаревшим Draft на старой staging-базе и не является кандидатом на merge.
- Зафиксирован отдельный долг legacy VK wall delivery: process-local dedup/uncertain state не переживает рестарт; exactly-once не гарантируется.
- PR #107 на момент аудита: 10 commits ahead / 0 behind; GitHub Actions run #932 прошёл tests и compile. Это mock/CI проверка, не live E2E.
- Никакие кодовые файлы в рамках самого аудита не менялись; merge, deploy, миграции, live API/парсеры и включение queue/auth flags не выполнялись.

## 2026-11-20 — integration branch: Task 014 documentation reconciliation

- Перенесены процедура и фактический отчёт Task 014 по detach локального Playwright-клиента от уже запущенного Cian Chrome.
- Зафиксирован ограниченный положительный результат: после `playwright.stop()` Chrome PID `24320`, исходная вкладка `about:blank` и loopback CDP endpoint `127.0.0.1:9223` сохранились.
- Отдельно отмечено расхождение в истории launcher: Task 014 описывает неудачную первоначальную попытку и временный локальный workaround, тогда как проверка PR #99 ранее подтвердила запуск точного репозиторного BAT. Перед любым изменением launcher нужно сверить использованный blob; не объявлять текущий launcher сломанным на основании одного отчёта.
- Обновлены `AVITO_CIAN.md` и `CIAN_CDP_ARCHITECTURE.md`; в актуальной инструкции Avito VPN должен оставаться включённым.
- Дополнительно изолированы ошибки двух вторичных Youla-действий после подтверждённой доставки: сбой VK-подготовки не блокирует подготовку базы, и наоборот. Mock-регрессии проверяют оба сбоя и потерю event claim.
- Только mock-тесты и код webhook. Парсеры, Worker, очереди, базы, Render, Telegram/VK live API и production не запускались и не менялись.

## 2026-11-19 — Telegram delivery reliability: Tasks 010–013 and PostgreSQL integration PR #80

- Tasks #010–#013 (PRs #75–#78) harden Telegram URL extraction, Youla hostname routing, VK-to-Telegram delivery, media fallback and uncertain-send handling; the four detailed reports are in `docs/agent-tasks/reports/`.
- PR [#80](https://github.com/KiraFox777/vk-to-telegram/pull/80) merged the same delivery safeguards into `feature/postgres-foundation` (merge commit `1e15cb60775d8dae1312b039aaab44f24c3bfba9`), preserving team authorization and incoming-event fencing.
- Confirmed success requires HTTP success plus Telegram JSON `ok: true`. A confirmed rejection or `ConnectTimeout` permits one text fallback; ambiguous outcomes (including `ReadTimeout` and general `ConnectionError`) become `unknown` and are not retried automatically.
- Legacy Youla/Worker and PostgreSQL team Worker both suppress duplicate sends after ambiguous delivery. VK callback uncertainty in the legacy flow uses process-local `UNCERTAIN_POSTS`; this is not durable and does not provide exactly-once delivery. PostgreSQL team jobs retain `unknown` for explicit admin reconciliation.
- PR #80 CI: **265 passed, 20 subtests passed**; Python compile check passed.
- Validation was mock/unit/CI only. No live parsers, Chrome, Telegram/VK API, production DB, migrations, or Render deploy were run as part of Tasks #010–#013 / PR #80.
- See [TELEGRAM_DELIVERY_RELIABILITY.md](TELEGRAM_DELIVERY_RELIABILITY.md) for behavior and boundaries.

## 2026-11-18 — PostgreSQL foundation (PR #35, draft)

- В feature-ветке `feature/postgres-foundation` добавлены необязательный PostgreSQL connector `database.py`, начальная схема `migrations/001_initial_team_bot_schema.sql`, зависимость psycopg 3 и тесты конфигурации.
- Текущая in-memory очередь и все обработчики не переключены на БД; подключение и миграции не запускаются автоматически.
- Уточнён shortlist бесплатного PostgreSQL: Aiven Free — первый кандидат на проверку, Neon Free — запасной; доступность из России не подтверждена.
- CI на базовом commit `fe2cdb9` уже имел три падающих теста (два устаревших ожидания вызова Worker и один тест нормализации адреса Cian). На feature-ветке добавленные тесты проходят; три базовых падения остаются и не связаны с изменениями БД.
- Не создавались внешние БД/аккаунты, не добавлялись secrets, не менялись Render, Telegram/VK, парсеры и Worker.



## 2026-11-18 — План внутреннего Telegram + VK бота

- Добавлен `TEAM_BOT_EXPANSION_PLAN.md`: зафиксированы согласованные роли и доступ, нативный VK DM интерфейс, общая очередь и доставка в исходный диалог, исследование БД/российских провайдеров, этапы реализации и обязательные регрессионные ограничения.
- Обновлён индекс документации `README.md`.
- Изменения только документационные. Код, парсеры, очередь, Render, VK/Telegram настройки и инфраструктура не менялись.

# История документации

## 2026-11-17 — диагностика Cian / ServicePipe и локального CDP

Добавлен [CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md](CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md); обновлены README, AVITO_CIAN, CIAN_CDP_ARCHITECTURE и RISKS_AND_TODO. Прежние handoff и исторические записи не удалялись.

Зафиксированы наблюдения пользователя за 14–17 ноября:
- В отдельных загрузках Cian наблюдались ServicePipe challenge-ресурсы, CORS preflight ошибки и `net::ERR_FAILED`; Playwright оставался на пустой странице.
- Отдельная ошибка Worker `ECONNREFUSED 127.0.0.1:9223` означает недоступность локального CDP listener и не является доказательством блокировки Cian.
- Обычный Chrome открыл главную страницу Cian; одна конкретная карточка после challenge показала 404. Общая недоступность сайта не установлена.
- `servicepipe-solver` 0.1.0 обнаружен в локальном venv, однако приложение одновременно логировало `servicepipe_solver_not_installed`. Причина расхождения не установлена; solver не запускался и не должен использоваться для автоматического обхода challenge/CAPTCHA.
- Отдельный профиль Cian уже находится в main через PR #33; постоянный Chrome/CDP lifecycle всё ещё не подтверждён как реализованный.
- Пользователь уточнил, что Avito работает; предыдущая тревога по Avito была ложной.

Границы: в рамках этого документационного обновления исходники парсеров не менялись, Worker/Render не запускались, deploy не выполнялся, CAPTCHA автоматически не решалась. Диагностические выводы не расширяются за пределы наблюдавшихся URL и попыток.

## 2026-11-07 — локальный перенос Avito/Cian worker в основной каталог

Обновлена контрольная точка после разрешения конфликтов и переноса проверенного набора файлов.

Подтверждено выводами PowerShell пользователя:
- целевой локальный каталог: `D:\БОТ\GITgabClone\vk-to-telegram`;
- локальная ветка: `avito-worker-main`;
- базовый HEAD перед переносом: `3272c61`;
- перенесено 24 файла из `vk-to-telegram-merge-review`;
- контрольные суммы SHA-256 всех 24 файлов совпали;
- существующие пользовательские untracked-файлы не удалялись;
- перед переносом создана отдельная timestamped backup-папка;
- `pytest`, `py_compile` и `git diff --check` завершились с кодом 0;
- в review перед переносом: 29 passed, 20 subtests passed;
- формат цены дополнительно проверен на четырёх формах, включая NBSP и narrow NBSP;
- старое отдельное поле «Телефон в объявлении» убрано; используется единый `owner_phone`, контакт сообщества `VK_PHONE` сохранён.

**Граница состояния:** изменения в основном локальном каталоге пока не закоммичены и не отправлены. Код не опубликован в GitHub main и не развёрнут на Render. На GitHub main зафиксирована только документация этой контрольной точки.

Следующий этап:
1. аудит локального diff и состава новых файлов;
2. повторная безопасная проверка Avito/Cian/VK потоков в основном каталоге;
3. после отдельного согласования — локальный commit на `avito-worker-main`;
4. push/PR/merge/deploy рассматривать отдельно.

## 2026-11-07 — статус Cian worker и подготовка переноса в основной каталог

Ранее обновлены:
- `README.md` — навигация и handoff;
- `LOCAL_WORKER_INTEGRATION.md` — результаты локальной проверки Cian, 8 фото, две VK-подготовки и формат цены;
- `GIT_STATE.md` — локальные ветки и правила Git;
- `RISKS_AND_TODO.md` — план переноса и риски;
- `SESSION_HANDOFF_2026-11-07.md` — handoff предыдущей контрольной точки.

Подтверждённые результаты временной копии:
- полный тестовый набор: 29 passed, 20 subtests passed;
- карточка Cian через Playwright: HTTP 200, 8 фото;
- обе VK-подготовки сохранили 8 фото;
- Telegram/VK вызовы замоканы;
- формат цены: `18 000 руб./мес.` → `💎 18000 ₽`;
- реальных Telegram/VK отправок и production worker run не было.

## 2026-11-06 — обновление после локальной подготовки integration worktree

Обновлены:
- `LOCAL_WORKER_INTEGRATION.md`;
- `GIT_STATE.md`;
- `RISKS_AND_TODO.md`;
- `README.md`;
- добавлен `SESSION_HANDOFF_2026-11-06.md`.

Подтверждено выводами PowerShell пользователя:
- новая рабочая копия: `D:\БОТ\GITgabClone\vk-to-telegram-integration`;
- ветка: `cian-local-worker-integration-local`;
- локальный merge-коммит: `8a4e746`;
- compare `origin/main...HEAD`: 0 behind / 21 ahead;
- виртуальная среда Python 3.14.6 создана;
- зависимости установлены, `pip check` без ошибок;
- py_compile без ошибок;
- pytest: 13 passed, 3 subtests passed.

Не выполнялись: push интеграционной ветки, PR, merge интеграционного кода в main, Render deploy, реальный Telegram E2E и VK publish.

## 2026-11-06 — первая модульная структура

Создана папка `docs/project-context/` на отдельной ветке `docs/project-context-2026-11-06`.

Созданы README, ARCHITECTURE, AVITO_CIAN, LOCAL_WORKER_INTEGRATION, QUEUE_WORKER, VK_WORKFLOWS, LOCAL_SETUP, GIT_STATE, RISKS_AND_TODO и CHANGELOG.

Это документация, не изменение исходного кода. Существующий `PROJECT_CONTEXT_V1.md` в корне не переписывался автоматически.

## 2026-11-07 — проверка отдельных финансовых полей Avito

В `SESSION_HANDOFF_2026-11-07.md` добавлено дополнение о локальной проверке:
- в локальный untracked `avito_parser.py` основного каталога добавлена ровно одна строка передачи `prepayment` в итоговый словарь;
- сохранённый HTML объявления проверен напрямую через `extract_avito_characteristics(html)`: залог `5000 ₽`, предоплата отсутствует, этаж 13 из 17;
- отдельно ранее проверена передача двух полей через worker-parser boundary с mock;
- зафиксированы локальные пути HTML и промежуточных patch/backup-кандидатов на будущую очистку;
- никаких исходников в GitHub не публиковали, локальные файлы не удаляли, Telegram/VK отправки не выполняли.

Следующий шаг: проверить форматирование Telegram-текста без реальной отправки. Подробности и ограничения — в актуальном handoff.


## 2026-11-11 — восстановлена явная настройка production-доступа Avito Worker

По диагностике локальная панель запускала внешний `avito_worker.py` из основного каталога проекта; worker завершался на старте из-за штатного guard в `worker_config.py`: production Render URL был задан, но `ALLOW_PRODUCTION_WORKER` не был включён.

Пользователь подтвердил необходимость продолжать работу Avito с production Render во время тестирования Cian и явно разрешил включить флаг. Пользователь выполнил локальную команду, которая установила ровно одну запись `ALLOW_PRODUCTION_WORKER=true` и создала резервную копию `.env`:
`D:\БОТ\GITgabClone\vk-to-telegram\.env.before_worker_allow_20261111_164012.bak`.

Проверка команды вернула `Настройка включена: True`, `Количество записей: 1`. Изменён только локальный `.env`; исходники, защитный guard и Cian не менялись. На момент записи успешный повторный запуск worker и обработка production-очереди ещё не подтверждены логом пользователя. Перед запуском через панель worker должен перечитать `.env`; после старта он сможет обрабатывать реальные production jobs.



## 2026-11-11 — фиксация проверок очереди и worker API

Добавлен [SESSION_HANDOFF_2026-11-11.md](SESSION_HANDOFF_2026-11-11.md) с командами, точными результатами и границами проверки.

Подтверждено выводами PowerShell пользователя в локальном основном каталоге на ветке `avito-worker-main`:
- `tests/test_worker_api.py`: 15 passed, 17 subtests passed;
- `tests/test_avito_worker.py tests/test_avito_queue.py`: 17 passed;
- полный `pytest -q`: 42 passed, 20 subtests passed;
- после добавления завершающего LF в `avito_queue.py`: повтор `tests/test_avito_queue.py tests/test_worker_api.py` — 27 passed, 17 subtests passed;
- `py_compile app.py avito_queue.py avito_worker.py` — успешно;
- `git diff --check` — без whitespace errors; только предупреждения о LF/CRLF.

Зафиксирована защита переходов очереди `pending → processing → sending → done`; `fail()` допускает только `pending/processing → error` и не перезаписывает отправляемые/терминальные состояния. API возвращает 409 при запрещённом переходе.

Одно предупреждение pytest связано с deprecated alias `CallSpec2` в AnyIO plugin и не является ошибкой проекта.

**Граница:** результаты относятся к локальному коду. Worker не запускался, production Render queue не опрашивалась, реальные Telegram/VK отправки и Render deploy не выполнялись. Исходники worker не публиковались в GitHub `main`; обновлена только документация. Не повторять проверки без изменения исходников/тестов.

## 2026-11-12 — PR #30 влит, shared Avito/Cian worker развёрнут и проверен

- PR [#30](https://github.com/KiraFox777/vk-to-telegram/pull/30) влит в главную ветку main.
- Текущий commit main: [59df5d5](https://github.com/KiraFox777/vk-to-telegram/commit/59df5d564c122fd878674dd1c1fbad315cc9bc07).
- Render service vk-to-telegram-1 вручную развернул этот commit; статус LIVE.
- Общий путь Avito/Cian, очередь, локальный worker, guarded delivery, VK fields и CI описаны в LOCAL_WORKER_INTEGRATION.md, ARCHITECTURE.md и QUEUE_WORKER.md.
- Два реальных Cian объявления обработаны после deploy: 9/9 и 6/6 фотографий; отправка в VK database workflow подтверждена ботом. Публичная публикация VK wall не подтверждена.
- Обновлены README.md, GIT_STATE.md, ARCHITECTURE.md, LOCAL_SETUP.md, LOCAL_WORKER_INTEGRATION.md, QUEUE_WORKER.md, AVITO_CIAN.md, RISKS_AND_TODO.md.
- Добавлен SESSION_HANDOFF_2026-11-12.md.
- В документации отдельно указано, что старые handoff от 6–11 ноября отражают историческое состояние, когда интеграционный код ещё не был в main.
- Зафиксировано правило дальнейшей разработки: локальный каталог D:\БОТ\GITgabClone\vk-to-telegram, новые feature branches от origin/main, PR в main, Render deploy отдельно после merge.
- Следующий E2E тест — Avito; перед запуском обязательно предупредить о выключении VPN и дождаться явного подтверждения.
- Отдельный follow-up: выяснить, почему объявление с заголовком «студия» отображается как «1-комнатная квартира».



## 2026-11-12 — исправлено определение студии Cian; закреплён GitHub-first workflow

- PR [#31](https://github.com/KiraFox777/vk-to-telegram/pull/31) merged в `main`; merge commit `7d41641b0d2ee5be3395bf6fe08b6271dbb386f6`.
- В `cian_parser.py` заголовок конкретного объявления используется как источник определения студии; добавлен regression test против ложного совпадения по постороннему тексту страницы.
- GitHub Actions: `Python tests`, `Run tests`, `Compile worker modules` — success.
- В локальной папке на ветке `avito-worker-main` было много независимых пользовательских изменений и untracked-файлов. Вместо pull/merge перенесён только проверенный `cian_parser.py`; перед заменой создан `cian_parser.py.bak-before-studio-fix`.
- Локальный `tests/test_cian_parser.py`: 4 passed; одно предупреждение AnyIO/pytest не является ошибкой.
- Повторный Telegram E2E для объявления 336109256 показал корректное `🏠 Студия`, цену 14 000 ₽, 28 м², этаж 1/16 и остальные данные карточки. Повторный VK-черновик не создавался, так как объявление уже было в базе.
- Render не менялся; фикс относится к локальному Cian parser.
- Приоритетный процесс для аналогичных исправлений теперь описан в `GIT_STATE.md`: GitHub feature branch от свежего main → regression test/CI → PR → merge → выборочный перенос конкретных файлов в локальную рабочую папку с backup и тестами. Не синхронизировать старую локальную ветку целиком при наличии независимых изменений.

## 2026-11-12 — перенос локальной среды в новую папку, desktop panel и публикация в GitHub

Подтверждено командами PowerShell пользователя и успешной сборкой/запуском:

- Основной локальный каталог теперь `D:\БОТ\GITgabClone\vk-to-telegram-main`; прежний `D:\БОТ\GITgabClone\vk-to-telegram` сохранён как резервная копия.
- Новая папка работает на ветке `main`. После отправки двух коммитов GitHub и локальная ветка синхронизированы на `7482585ecebcf901d05e243ee283d887b2756bcd`; последняя проверка `git status -sb` показала чистое `main...origin/main`.
- Первый коммит: `cd01c39` — `Add desktop panel and local worker server`. Второй коммит добавил `start_server.bat` и `stop_server.bat` (`Add local server start and stop scripts`). Оба коммита отправлены в GitHub main.
- Push сначала получил HTTP 408; проверка remote показала старый SHA, повторный push завершился успешно: `9d28e44..7482585 main -> main`.
- В GitHub добавлены `desktop_app.py`, `local_server.py`, два BAT-файла локального сервера, иконки, пять PyInstaller spec-файлов и папка `tools/thronectl` с CLI, LICENSE и README.
- Обновлён `.gitignore`: добавлены исключения для backup-файлов, pytest cache, PyInstaller build/dist, локальной папки `i-am-not-a-robot` и диагностических артефактов.
- В `vk_database.py` добавлен fallback: при пустом `owner_phone` редактор использует `phone`. Другие строки файла не менялись.
- Создано новое окружение Python 3.14.6; установлены зависимости проекта, PySide6 6.12.0, PyInstaller 6.22.3 и pytest 9.2.0. Playwright 1.62.0; `pip check` сообщил `No broken requirements found`.
- Полный локальный набор: **56 passed, 20 subtests passed**.
- PyInstaller собрал onedir EXE: `dist_migration\VKTelegramPanel\VKTelegramPanel.exe`. EXE успешно запущен; через GUI запускались локальный сервер и Worker.
- Важно: EXE — GUI launcher, он использует проектную папку, .venv, .env и исходные скрипты рядом/в родительском каталоге; не переносить один EXE отдельно.
- Локальный сервер на `127.0.0.1:5050` успешно отвечал `/health` со статусом `home / ok`. Worker запускался и опрашивал Render с интервалом 10 секунд.
- Throne CLI работает из включённого в сборку пути; управление оставлено ручным. Не добавлять автоматическое включение/выключение VPN.
- Один первый Avito запуск показал `about:blank` и не загрузил объявление; две следующие проверки прошли успешно. Сравнение `avito_parser.py` старой и новой папок после нормализации CRLF/LF показало одинаковое содержимое. Код парсера не менялся.
- Render deploy после commit 7482585 не выполнялся. Локальная миграция и проверка EXE не являются доказательством обновления Render.
- Добавлен handoff `SESSION_HANDOFF_2026-11-12_LOCAL_DESKTOP_MIGRATION.md`; обновлены README, GIT_STATE, LOCAL_SETUP и RISKS_AND_TODO.

Следующая задача: последовательная end-to-end проверка Avito, Cian и Youla в новой инфраструктуре, включая Telegram, фотографии и обе VK-панели. Для реального Avito теста обязательно предупредить об отключении VPN и дождаться подтверждения.


## 2026-11-18 — внутренний командный бот

- В feature-ветке `feature/postgres-foundation` (draft PR #35) добавлен `team_access.py`: резолв активной учётной записи, одинаковые права Admin/Moderator, управление ролями/активностью и audit log.
- Добавлена явная bootstrap-команда первого администратора через `INITIAL_ADMIN_TELEGRAM_ID`; автоматического создания администратора при старте нет.
- Последний активный Admin/Moderator защищён от понижения/блокировки; привилегированные изменения сериализуются advisory lock.
- Добавлены тесты правил доступа. Подключение webhook, реальная БД и live-платформы пока не менялись; production остаётся на прежнем коде.


## 2026-11-18 — привязка Telegram и VK к одной учётной записи

- `team_access.assign_identity` получил явный параметр `target_user_id` для привязки второй платформы к уже существующему пользователю.
- Роль существующей учётной записи сохраняется, если новая роль не указана явно.
- Добавлены проверки конфликтующих привязок и тесты защиты последнего активного Admin/Moderator.
- Изменения находятся только в feature-ветке `feature/postgres-foundation`, PR #35; production не менялся.

- CI: на head `89ba37c` получено 73 passed; 3 старых базовых ошибки остаются (2 Avito Worker mock expectations и 1 Cian address prefix). Compile step переведён на `if: always()` и расширен на `database.py`/ `team_access.py`, чтобы синтаксис новых модулей проверялся независимо от pytest.

## 2026-11-18 — Telegram authorization gate

- Добавлены `team_ingress.py` и ранняя проверка в `/telegram`: private messages и callbacks проходят проверку numeric sender ID через allowlist до существующих обработчиков и парсеров.
- Неавторизованные события не запускают workflow; недоступная БД приводит к fail-closed HTTP 503.
- Gate управляется `TEAM_BOT_AUTH_ENABLED` и по умолчанию выключен, чтобы не затронуть текущую production-систему до bootstrap и отдельного переключения.
- Добавлены unit и Flask route tests. На head `9d91217`: 104 passed, 3 известные ошибки базового main; syntax compile успешен.
- VK личные сообщения и platform-aware queue ещё не подключены.

## 2026-11-18 — VK private transport foundation

- Добавлен `team_vk_adapter.py` с VK native keyboard, callback buttons и отправкой сообщений через VK API; токен берётся только из env.
- Добавлена проверка private peer для VK `message_new` и `message_event` и allowlist authorization через общий access layer.
- Новые функции протестированы без реальных VK API запросов. На head `5a04740`: 104 passed, 3 известных базовых ошибки; syntax compilation прошла.
- VK callback route и общий persistent job queue ещё не подключены.

## 2026-11-18 — persistent job repository

- Добавлен `team_jobs.py`: idempotent enqueue, atomic `SKIP LOCKED` claim, worker-owned leases, retry и контролируемые статусы отправки.
- Неоднозначная отправка переводится в `unknown` и не переотправляется автоматически.
- В миграцию добавлены `lease_owner` и индекс истечения lease для статуса `sending`; очередь ограничивает URL доменами Avito/Cian/Youla.
- Репозиторий пока не подключён к webhook/Worker; существующая очередь и production не менялись.

- CI на head `6cf55cc`: 119 passed; 3 известных базовых ошибки Avito/Cian; syntax compilation новых модулей успешна.

## 2026-11-18 — shared PostgreSQL queue wiring

- Добавлен отдельный optional worker API `/team-worker/*`, включаемый только `TEAM_BOT_QUEUE_ENABLED=true`; legacy endpoints не менялись.
- Авторизованные Telegram и VK private DM могут ставить Avito/Cian ссылки в общую PostgreSQL очередь с идемпотентностью входных событий.
- Локальный Worker поддерживает старый и новый режим; парсинг остаётся локальным.
- Добавлена доставка результата и фото в исходный личный диалог через Telegram/VK transport.
- Неоднозначная внешняя отправка помечается `unknown`, чтобы не отправлять дубликат автоматически.
- Добавлены тесты API, ingress, worker protocol и доставки фото; live API/БД не использовались.
- Production-переключатели не включены, деплой и миграция БД не выполнялись.

- Очередь принимает только HTTPS URL Avito/Cian/Youla на стандартном порту; фото не сохраняются в JSONB PostgreSQL (только счётчик). VK Callback API требует непустой `VK_SECRET` и стабильный ID события/сообщения.

- Актуальный CI для team queue: 139 тестов пройдено; остаются 3 заранее существовавшие ошибки Avito Worker/Cian; syntax compilation прошла.


## 2026-11-18 — VK team menu and callback actions

- В VK private DM подключено постоянное нативное меню: профиль и помощь; `/start`, `/help` и текстовые команды меню показывают его только авторизованным сотрудникам.
- Добавлен Callback API `message_event` с повторной проверкой VK secret, личного peer и серверного allowlist при каждом нажатии.
- Реализовано подтверждение callback через `messages.sendMessageEventAnswer`; профиль показывает числовой VK ID, внутренний ID и роль.
- Добавлены тесты маршрута VK callbacks и транспортного подтверждения. Реальных запросов к VK API не выполнялось.
- Управление пользователями из меню, Telegram UX и перенос Youla в общую очередь остаются следующими задачами. Production не менялся.


## 2026-11-18 — Управление сотрудниками из Telegram и VK

- Добавлен единый `team_commands.py` с командами списка, добавления, привязки второго мессенджера, назначения роли и включения/отключения доступа.
- Команды доступны в личных диалогах Telegram и VK после серверной авторизации; VK групповые чаты не допускаются.
- Список сотрудников показывает внутренний ID, роль, статус и привязанные platform IDs; запрос списка повторно проверяет Admin/Moderator на уровне БД.
- В VK меню для Admin/Moderator добавлена кнопка «Управление командой» с повторной проверкой callback.
- Добавлены unit/mock тесты. Реальная БД и API не подключались; production не менялся.
## 2026-11-18 — Youla остаётся независимой от локального Worker

- Зафиксировано уточнение пользователя: Youla продолжает обрабатываться непосредственно на Render существующим синхронным сценарием; локальный Windows Worker для неё не нужен.
- Новая PostgreSQL очередь и локальный Worker относятся к Avito/Cian. Youla не должна попадать в эту очередь и не должна зависеть от состояния локального компьютера.
- Добавлен regression test: при включённом `TEAM_BOT_QUEUE_ENABLED` Telegram Youla по-прежнему вызывает `parse_youla` на серверном пути и отправляет результат напрямую, не создавая job для локального Worker.
- Документация архитектуры и этапов обновлена. Текущий VK private queue ingress принимает Avito/Cian; Youla в нём пока не поддерживается и не направляется в локальную очередь.
- Реальные ссылки Youla, Render, локальный Worker, Telegram/VK API и production не запускались/не менялись.
## 2026-11-18 — Youla доступна из Telegram и VK

- Youla остаётся серверным сценарием Render и не переносится в локальную очередь Avito/Cian.
- Общая подготовка результата Youla используется входами Telegram и VK; парсер, нормализация адреса, поиск телефона и форматирование остаются едиными.
- VK private DM теперь распознаёт Youla после обязательной проверки Callback API secret и авторизации сотрудника. Результат отправляется в тот же личный peer.
- Для VK добавлена отправка фотографий: скачивание разрешено только с HTTPS CDN-хостов `cdnN.youla.io`, только из каталога оригинальных JPG, без редиректов, максимум 10 изображений и 8 MiB на файл; затем фото загружаются через VK messages photo upload API.
- VK получает обычный читаемый текст без HTML-разметки и фотографии как нативные вложения. Если загрузка фото не удалась, бот всё равно старается отправить текст результата.
- VK Youla работает даже при выключенной общей очереди и локальном Worker. Avito/Cian остаются в очереди и требуют её включения.
- Добавлен `team_events.py`: persistent idempotency через `incoming_events` для Youla webhook событий Telegram/VK; дубли VK Callback API и Telegram update игнорируются, явные ошибки парсинга допускают повтор, неоднозначная доставка не переотправляется автоматически. Просроченный claim восстанавливается через 5 минут.
- Добавлены regression-тесты: авторизованный VK Youla без очереди, запрет запуска парсера для неавторизованного VK пользователя, проверка домена Youla и дедупликация Telegram/VK событий.
- Проверки GitHub Actions: **167 passed, 3 known baseline failures, 20 subtests passed**; `py_compile` passed. Ошибки прежние: два устаревших ожидания `log_response=True` в тестах Avito Worker и ожидание префикса `ул.` в тесте Cian parser.
- Реальные ссылки Youla, Telegram/VK API и production не запускались; изменения остаются в draft PR.


## 2026-11-18 — Повторная обработка ранее отправленных объявлений

- Добавлен `listing_history.py`: история только успешных доставок, ключ площадка + host/path; tracking query и завершающий слеш нормализуются.
- Повторная ссылка не блокируется: пользователю показывается дата предыдущей успешной обработки (МСК), после чего новая обработка выполняется полностью.
- Avito/Cian фиксируются после подтверждённой доставки локальным Worker; Youla фиксируется после успешной отправки из Render в Telegram/VK.
- Ошибки парсинга/неоднозначная доставка не записываются как успешная обработка. Недоступность истории не должна останавливать новую задачу.
- Добавлены unit-тесты нормализации ключа, всех трёх площадок, чтения/записи истории и текста уведомления.


## 2026-11-19 — PostgreSQL staging verification and incoming-event heartbeat work

- PR #39 (schema contract tests) и PR #40 (rollback-safe PostgreSQL integration suite) слиты в `feature/postgres-foundation`, не в `main`.
- Итоговая CI проверка feature branch после обоих merge завершилась успешно.
- На staging Aiven успешно применена только миграция 001; повторный migrate подтвердил idempotence.
- Staging integration workflow выполнил 4 live PostgreSQL tests: duplicate job idempotency, lifecycle/worker ownership/lease, retry processing jobs, expired sending -> unknown. Результат: 4 passed in 11.52s; fixture использует rollback.
- PR #35 остаётся draft/open, base `main`; большой PostgreSQL foundation не слит.
- PR #37, #38 и #41 проверены как merged в main; main HEAD на контрольной точке — `e985954821e359ea9ae94cc0a0ff552945399b80`.
- Создана feature branch `fix/incoming-event-heartbeat` от `feature/postgres-foundation`. В ней добавлены UUID claim fencing, heartbeat renewal раз в 60 секунд, проверка владения непосредственно перед отправкой результата в Telegram/VK, миграция `002_incoming_event_claim_tokens.sql`, unit/route/static tests.
- Миграция 002 не запускалась; CI PR #42 успешен (204 passed, 20 subtests passed, py_compile success), но live staging tests heartbeat/fencing ещё не выполнялись. Никакие Render deploys, production DB операции, реальные парсеры и live Telegram/VK отправки не выполнялись.
- Добавлен [PROJECT_STATUS_2026-11-19.md](PROJECT_STATUS_2026-11-19.md) как актуальная контрольная точка с PR inventory, проверками, ограничениями и пошаговым планом.
- Создан draft PR #42 из `fix/incoming-event-heartbeat` в `feature/postgres-foundation`; CI run #44412606056 успешен: 204 passed, 20 subtests passed, py_compile success. Следующий шаг: дополнительное review diff/логики, затем дождаться решения пользователя. Merge PR #42 и migration 002 требуют отдельных согласований.

## 2026-11-19 — PR #43 merged; staging fencing verified; Python heartbeat tests

- PR [#43](https://github.com/KiraFox777/vk-to-telegram/pull/43) слит в `feature/postgres-foundation` через Squash, merge commit `57c917173417a464c7edc0082c1246da743671af`.
- Staging workflow run [#44417202569](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44417202569) завершился Success: PostgreSQL connection OK, 4 базовых integration tests + 2 SQL-level incoming-event fencing tests passed (6/6), с rollback.
- На staging Aiven применены миграции 001 и 002; повторный migrate подтвердил актуальную схему. Production DB не затрагивалась.
- В ветке `test/python-heartbeat-thread` добавлены unit tests Python heartbeat loop: успешное renew/stop, потеря claim, retry после временной DB ошибки, регистрация/запуск daemon thread. Они не измеряют реальный 60-секундный timing.
- CI run [#44417830149](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44417830149): **208 passed, 20 subtests passed in 3.07s**, py_compile success.
- PR [#47](https://github.com/KiraFox777/vk-to-telegram/pull/47) слит в `feature/postgres-foundation`, merge commit `690d72cbd71dba3b1b54313e1f7d404d9d1dda5e`. Render, production, парсеры и live Telegram/VK delivery не запускались.

## 2026-11-19 — heartbeat claim cleanup and real-thread test

- Исправлена очистка локального claim при потере владения в `ensure_incoming_event_claim` и при неуспешном finish (SQL rowcount=0); heartbeat останавливается сразу, не ожидая следующего 60-секундного цикла.
- При ошибке `Thread.start()` локальное состояние claim очищается.
- Добавлены три regression tests и тест с настоящим daemon thread, управляемым Event и коротким тестовым heartbeat interval.
- CI [#44418266239](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44418266239): **212 passed, 20 subtests passed in 2.99s**, py_compile success.
- Реальный PostgreSQL long-running test и staging app rollout ещё не выполнялись.

## 2026-11-19 — staging Python heartbeat test prepared

- PR #49 merged: immediate local claim cleanup on ownership loss, unsuccessful finish, and heartbeat thread startup failure.
- PR #50 merged: opt-in staging test that invokes the real Python heartbeat thread and real PostgreSQL connections, checks `received_at` renewal and stale takeover fencing, then deletes only its unique test row in `finally`.
- Feature CI after PR #50 [#44418668711](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44418668711): 212 passed, 20 subtests passed; py_compile success.
- Manual staging workflow run still pending. It must be dispatched on `test/staging-python-heartbeat` with exact confirmation `RUN_STAGING_POSTGRES_INTEGRATION_TESTS`.

## 2026-11-19 — real staging Python heartbeat test passed

- Staging workflow [#44418962564](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44418962564) completed successfully on `test/staging-python-heartbeat`.
- Target guard verified staging Aiven `defaultdb`; PostgreSQL connectivity OK.
- PostgreSQL integration: 4 passed; incoming-event fencing: 2 passed; real Python heartbeat against staging PostgreSQL: 1 passed in 6.71s.
- The real heartbeat thread renewed `received_at`, a live claim resisted stale takeover, and finish succeeded; test's unique row is cleaned up in `finally`.
- No production DB, Render, live parsers, or Telegram/VK delivery involved.


## 2026-11-19 — staging Flask webhook integration passed; Render preflight

- PR #53 merged into `feature/postgres-foundation`; staging Flask integration tests cover Telegram `/telegram` and VK `/` webhook route against staging PostgreSQL, with parser and external Telegram/VK effects stubbed.
- Staging workflow [#44419801119](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44419801119) completed successfully: DB target guard/connectivity, baseline integration, fencing, Python heartbeat and Flask webhook integration all passed.
- PR #55 documentation merged at `c3b2440db978528d7392272bbd0b8bdf77c9cd02`; CI #44420098670 succeeded.
- Read-only Render preflight: staging service `vk-to-telegram-test` is on `feature/postgres-foundation`, Auto Deploy OFF, Free Oregon. Current live deploy is still old commit `8a7f9a7c734a31d4955f9a4907691acca8656430`. No recent error logs were returned; public HTTP readiness and environment-variable presence were not verified.
- No Render deploy, environment update, migration, parser, production, or real messaging action was performed. Next step is a guarded staging-only deploy after verifying staging DATABASE_URL and target commit.


## 2026-11-19 — актуализация staging и Cian CDP статуса

- Зафиксировано, что staging Aiven существует, миграции 001/002 применены, первичный Admin создан и проверен read-only workflow.
- Записан успешный staging PostgreSQL integration workflow run #7; отмечено, что он использовал mock внешних эффектов и не является live E2E.
- Отражены слияния PR #93–#95 в `feature/postgres-foundation`, без изменений `main` и production.
- Документирован результат Cian Tasks 006–009: manual-only challenge, отдельный Chrome launcher, 7 целевых тестов и успешный compile check.
- Зафиксировано, что локальный Chrome/profile/CDP listener и Playwright detach safety не подтверждены; следующий шаг — контролируемый Windows эксперимент.
- Подтверждено, что `TEAM_BOT_AUTH_ENABLED` и `TEAM_BOT_QUEUE_ENABLED` остаются выключенными, а legacy `/worker/*` не заменён PostgreSQL team queue.


## 2026-11-19 — Cian launcher PR #99 and Windows runtime check

- PR #99 (`fix: make Cian Chrome launcher Unicode-safe`) merged into `feature/postgres-foundation` via squash; merge commit `e200026567f2d865123ca739eedf97f4f10481cf`.
- Windows runtime test used the exact repository BAT content in a separate local file; protected local working-copy files were not overwritten.
- ASCII/Unicode-path/loopback/port static checks passed. Launcher started Chrome and CDP `/json/version` returned `Chrome/157.0.8103.39`, protocol `1.3`.
- This verifies launcher startup and local CDP availability only. Worker, real Cian listing, challenge handling, parser and delivery were not tested. No real listing or Telegram/VK API calls occurred. Chrome remains open; close it normally before another launch with the same profile.


## 2026-11-19 — Cian diagnostic results in PostgreSQL team queue

- PR [#101](https://github.com/KiraFox777/vk-to-telegram/pull/101) merged into `feature/postgres-foundation` (merge commit `d7c7d470d389fd89f53deeb471602c25f8ef0602`).
- PostgreSQL team-worker completion now formats `diagnostic_only` results as a clear warning and sends them through the existing Telegram/VK delivery path.
- Confirmed diagnostic delivery completes the job but is excluded from successful listing history; ambiguous delivery remains `unknown` with no automatic resend.
- Added mock-only formatter and completion tests. CI Python tests and compile step passed.
- No live Cian/Avito parsing, Chrome, PostgreSQL, Telegram/VK API, Render deploy, migration or queue flag changes.


## 2026-11-19 — Cian manual challenge timeout handling

- PR [#104](https://github.com/KiraFox777/vk-to-telegram/pull/104) merged into `feature/postgres-foundation` (merge commit `fa99379131c3ea8cf9180229186feee95b2bcd7b`).
- Cian readiness-wait expiry now raises a typed error with explicit `challenge` vs `unavailable` classification.
- Worker converts only this typed timeout into a diagnostic-only completion, avoiding automatic re-claim/retry of the same unresolved manual challenge after confirmed warning delivery.
- Unrelated browser/network/parser exceptions retain the existing retry/failure path. Challenge tab retention is unchanged.
- Added mock tests; GitHub Actions run #905 passed Python tests and compile. No live browser, listing, DB, external APIs, Render deploy or queue flags were involved.


## 2026-11-30 — отдельный staging Worker для второго Telegram-бота

- Подготовлен staging-only launcher start_worker_staging.bat, отдельный Cian Chrome launcher и .env.staging.example.
- Worker теперь может загрузить явно выбранный dotenv file; staging mode требует именно .env.staging и не использует production .env fallback.
- Добавлены fail-closed проверки staging Render URL, PostgreSQL queue mode, отдельного worker secret/ID, раздельных Chrome профилей и loopback CDP port 9224.
- Production launcher, текущие production Chrome profiles, Render services, Aiven, Telegram bot/webhook и VK integrations не изменялись.
- Добавлены unit/static regression tests; результаты CI будут записаны после завершения PR checks.


## 2026-11-30 — PR #117 merged: staging Worker для второго Telegram-бота

- PR #117 успешно слит в main, merge commit 257fe128673ebaf2630f15360bd476cf0886ef56.
- GitHub Actions run #46419425803: 307 passed, 22 subtests passed; compile step passed.
- Код staging Worker, изолированные профили, отдельные BAT launchers, .env.staging.example, тесты и документы теперь в main.
- Render/Aiven/Telegram/local Windows production не менялись; второй бот ещё не создан; staging service всё ещё требует обновления кода и безопасной проверки env/DB target.


## 2026-11-30 — PR #119: синхронизация существующей staging branch

- PR #119 merged в feature/postgres-foundation, merge commit 2f83177f9328c0c35cf3aa9a585e15a11ce4f434.
- После merge сравнение main vs feature: ahead 1 / behind 0, changed files 0; исходное дерево feature совпадает с main.
- Render vk-to-telegram-test уже отслеживает эту ветку, Auto Deploy OFF; live deploy остался на старом commit d06ef5e822c1b8a4b915c64fde4c42b93812cd17. Deploy не запускался.
- Старые Draft PR, использующие feature branch как base, сохранены и требуют отдельной reconciliation; никакие PR/ветки не удалялись.


---

## 2026-12-02 — завершение Telegram editor и Frankfurt staging

- PR #150–#163 довели Telegram listing editor до согласованного пользователем интерфейса и логики: фотоальбом/control message, текстовые режимы, quick choices, district picker/learning, мгновенный ввод цены/залога, телефон change/keep, foreigners opt-in + remove, финальный layout.
- Последний PR #163 merged; Frankfurt deploy `dep-dc85bfuk1f9s73anh55g` LIVE на `715f0bf8357a3bff0c3633c1a0560cd047a25d6f`.
- Redis UI cache отключён на Frankfurt; PostgreSQL fallback и connection pooling остаются активными. Callback telemetry показывает быстрый ACK и значительно более короткий UI roundtrip, с отдельными медленными выбросами.
- Обновлены контрольные точки архитектуры, очереди, плана и рисков. Полный итог: [EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md](EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md).
- Oregon Render resources не удалялись: требуется отдельная проверка зависимостей.


## 2026-12-03 — Stage 3 Phase 0 local Worker API contract

- Draft PR #173 now includes a guarded server-side HTTP API for future local Avito/Cian Worker uploads: register intent, issue checksum-bound short-lived presigned PUT, verify object HEAD and atomically complete, expose safe status, and issue verified short-lived restore GET URL.
- Added dedicated direct-upload PostgreSQL completion transaction; it does not invent a background queue lease. It marks the upload job succeeded and asset READY only after server-side object verification, and preserves photo sort order when linking to `property_media`.
- Registration idempotency key is derived server-side from source platform, Worker job ID, photo index and media version. Conflicting metadata is rejected rather than silently reusing an asset.
- API is protected by existing local Worker authentication and `MEDIA_LOCAL_UPLOAD_API_ENABLED`, default false. It is code-only and not deployed.
- Added route tests and disposable PostgreSQL integration coverage for direct completion, READY state, property linkage/order and idempotent repeats.
- Latest fully validated code HEAD recorded in PR #173: `3148eb4bfff191364068a03d9b22c5df2313651b`; Python 683 passed / 1 skipped / 38 subtests, PostgreSQL 16 integration 2 passed, UI/cache success. Documentation updates after this code HEAD do not imply that later code changes were tested.
- Still deferred: Windows Worker manifest/spool, atomic restore-to-file, local retry/restart handling, VPN-on benchmark and live Cloud.ru test. Migration 009 not applied; no bucket/credentials provisioned; no Render config/deploy or Worker run; no production/Oregon/Frankfurt service changes.
- Canonical handoff: [ADD_OBJECT_STAGE_3_PRE_LOCAL_AUDIT_2026-12-03.md](ADD_OBJECT_STAGE_3_PRE_LOCAL_AUDIT_2026-12-03.md).

## 2026-12-03 — Local media spool Phase 1 foundation

> Historical checkpoint: this describes the initial spool-only slice. The later Phase 1–2 uploader, restore, fallback, and follow-up review are documented in the newer entries at the top of this changelog.


- Added `local_media_spool.py` with atomic photo writes, atomic manifest persistence, relative-only manifest paths, SHA-256/size/MIME validation, restart discovery, upload-state metadata and checksum-verified atomic restore.
- Added tests for idempotent persistence, changed-payload/version conflicts, restart discovery, path traversal/other-job path rejection, restore integrity and failure preservation.
- Wired into `avito_worker.py` behind `LOCAL_MEDIA_SPOOL_ENABLED` (default false): when explicitly enabled, local photo copies and manifest are persisted before the existing Base64 result is sent to Render. No Cloud.ru uploader/retry loop yet; the current user-visible delivery payload remains unchanged. No feature flag was enabled; no local Windows files or Worker processes were touched.
- GitHub Actions on the new commits failed before runner allocation (runner ID 0, zero steps). This is not counted as a test failure or a pass; validation remains pending a functioning runner.
- Next: wire local spool into the existing Worker with a default-off flag, preserve current user-visible delivery, then add a separate bounded background uploader and restart recovery.

## 2026-12-03 — Follow-up audit and test correction

- Re-audited the current local spool/uploader implementation and the latest GitHub Actions attempts.
- Found and corrected a deterministic test-fixture mismatch in `tests/test_local_media_spool.py`: the test persisted a UUID asset ID but asserted the unrelated literal `asset-123`.
- Fix commit: `1378ff0e73ff14aa2a0b602e6443e002558d54b9`.
- GitHub Actions reran for that exact commit, but Python, PostgreSQL integration, and UI/cache jobs again terminated before runner execution (jobs expose no steps/logs). No pass or test-level failure is claimed; local spool/uploader code remains unvalidated by CI.
- No runtime flags enabled, no local Worker run, no Cloud.ru calls, no migration, no Render changes, and no merge.


## 2026-12-03 — Worker flag-routing integration coverage

- Added an integration-level parametrized test for all eight combinations of LOCAL_MEDIA_SPOOL_ENABLED, LOCAL_MEDIA_UPLOAD_ENABLED, and TEAM_BOT_QUEUE_ENABLED.
- The test exercises process_job() with parser and HTTP boundaries stubbed; it verifies the actual legacy vs team-queue completion endpoint, manifest attachment, and whether spool persistence is called.
- The invariant is explicit: spool-only remains valid; a Cloud upload manifest is sent only when all three flags are enabled.
- Test commit: 9d0ff5a50d4872859696f1857662eb645daceb7f. Lifecycle audit updated in the same PR branch.
- Current CI remains inconclusive: Python, UI/cache and PostgreSQL jobs on the follow-up head again report failure with steps=null. No test execution or assertion failure is evidenced; root cause remains undetermined. Do not treat the new tests or current spool/uploader code as CI-validated.
- All local-media flags remain default-off. No local Worker, Windows files, Cloud.ru resource, database/migration, Render service/configuration, Telegram/VK API, or secret was touched. PR #173 remains Draft and unmerged.


## 2026-12-03 — GitHub Actions startup investigation

- Compared a known-good Python run (46995781370; 9 recorded steps and downloadable runner logs) with the latest failing PR jobs.
- Python (47171451035), UI/cache (47171451036), and PostgreSQL (47171451037) failed in about 3–4 seconds with `steps: null`. A manual retry of only the failed Python job (attempt 2, job 144487277463) reproduced the same behavior.
- Job log downloads for both Python attempts return `BlobNotFound`. Check metadata has one annotation per failed job, but the available response exposes no annotation text.
- Reviewed all three workflow definitions: they use standard `ubuntu-latest` jobs and ordinary checkout/setup/pip/test steps. No self-hosted runner or special gate is configured.
- Current conclusion: failure occurs before any workflow step executes, consistent with GitHub Actions scheduling/hosted-runner provisioning or job initialization. Exact GitHub-side cause is not established. This is not a test failure and not evidence of a defect in the new code.
- No workflow YAML changes, application changes, deployment, migration, Cloud.ru, local Worker, or external API writes were performed during this investigation. Retry did not touch application environments.
