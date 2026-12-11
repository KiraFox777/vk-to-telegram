## 2026-12-11 — release-readiness audit (read-only)

### GitHub integration boundary

- Current main HEAD: 271b4f3574d385ac5ca120f55f72794f7716cb3e.
- Current feature/postgres-foundation HEAD: a78efa7649266bb49379d45913e8228837d14243; GitHub compare reports 177 commits ahead, 0 behind, 108 changed files. Treat this as a substantial integration delta, not as code already present in main.
- PR #35 was merged earlier at an older feature HEAD. Subsequent commits on feature/postgres-foundation are not automatically included in main.
- Cumulative webhook/idempotency stack #237–#244 remains open/Draft/unmerged. Latest #244 HEAD 33b46b0394c0181520bb4cd7639d9d634fc8d8bc: CI success, 727 tests, 38 subtests, py_compile passed. These checks cover the PR branch's cumulative code, not production runtime.
- Other unmerged stacks remain: Cian/Worker #208–#210 and catalog/VK outbox #215–#222, #225, #229–#236. Review branch ancestry before any future integration; do not merge an individual child PR directly into main.
- PR #211 is a documentation-only Draft PR and remains unmerged.

### Runtime / staging facts

- Render inventory: four web services, no Render background worker and no Render Workflow. Staging webhook owner and Frankfurt Worker API are separate services; both have a DATABASE_URL key, but secret values were not read, so shared physical database identity is unproven.
- feature/postgres-foundation staging services have Auto Deploy disabled. Production service is separate and must remain untouched.
- The second bot @KiraF_StagingBot was created earlier. Its current webhook ownership, secret alignment and DB wiring still require safe read-only confirmation.
- The local Worker currently serves production. Do not stop, repoint, or reuse it for staging.
- Cian header fix removes one proven CORS preflight cause; it does not prove that the initial ServicePipe challenge/blank-page issue is solved. CAPTCHA remains manual.

### Release blockers / order

1. Review the 177-commit / 108-file delta from feature/postgres-foundation to main; create a controlled integration plan with file-level risk review and CI, not an automatic merge.
2. Review the cumulative stacks #208–#244 in dependency order, including listing catalog, VK outbox and webhook idempotency.
3. Prove staging webhook-owner and Worker API target the same staging Aiven defaultdb without retrieving secret values.
4. Read-only verify required migrations 001/002 and schema contract before enabling code that uses incoming_events.claim_token.
5. Diagnose staging PostgreSQL pool/connectivity and webhook/callback timeouts. Do not start a Worker while queue state/ownership is unknown.
6. Only after gates pass, run an isolated staging E2E for Avito/Cian/Youla → Telegram and separate VK workflows. VPN stays enabled for Avito/Cian; CAPTCHA is manual; VK publication requires separate approval.
7. Validate second-bot user flows, authorization/roles, listing catalog/drafts, notification delivery, duplicate handling and restart recovery.
8. Update operational guides only when the corresponding code has actually entered main.

No merge, deploy/restart, environment or webhook mutation, migration, DB/queue write, Worker start, external Telegram/VK send, or VK publication was performed during this audit. Never expose secret values.

---
# 2026-12-10 — актуальная операционная поправка

Эта запись новее исторических разделов ниже и уточняет runtime-состояние, но не переписывает историю:

- Один локальный Worker сейчас работает только с production (подтверждено оператором). Не останавливать, не перенастраивать и не использовать для staging.
- Оператор не наблюдал отправки сообщения по ранее обсуждаемой staging job. Это пользовательское наблюдение, не delivery receipt; перед восстановлением очереди всё равно нужна read-only проверка текущей записи.
- Staging queue snapshot ранее содержал один просроченный `processing` lease. Не делать reset/reclaim вручную и не вызывать mutating claim endpoint для диагностики.
- Database identity не доказана. Staging validator указывает Aiven `defaultdb`, Render inventory отдельно содержит Free PostgreSQL resource `vk-to-telegram-staging-pg`; actual `DATABASE_URL` values не читались. Не считать их одной БД только из-за Free тарифа.
- PR #208/#209/#210 открыты Draft и не слиты. Изменения в них не являются production runtime.
- Последние CI проверки подтверждают кодовые тесты, но не заменяют live staging E2E.
- Запрещены без отдельного согласия: deploy/restart, merge, DB/queue mutation, webhook/env change, запуск staging Worker, реальные Telegram/VK отправки.

Следующий приоритет: подтвердить read-only состояние staging job и фактическую DB identity между webhook-owner и Worker API; затем провести review PR stack в порядке #208 → #209 → #210. Сохранять VPN включённым при ручных проверках Avito/Cian; CAPTCHA проходится только человеком.

---

## 2026-11-30 — актуальное сетевое правило Avito/Cian

VPN всегда должен оставаться включённым при проверках Avito и Cian. Это правило имеет приоритет над любыми более старыми историческими инструкциями ниже. Реальные E2E — только в отдельно согласованное окно; CAPTCHA решается вручную, обход антибот-защиты не автоматизируется.

---

## 2026-11-20 — принято решение: изолированный staging на втором Telegram-боте

- Фактическое состояние уточнено пользователем: сейчас **один Telegram-бот**, обслуживающий прежние функции через `vk-to-telegram-1`. Ранее записанное в документах предположение о уже существующем отдельном staging Telegram-боте было неверным; этот блок является актуальным решением и имеет приоритет.
- Согласован безопасный план: создать **второго Telegram-бота** (итого два), использовать существующий `vk-to-telegram-test` и существующую staging Aiven `defaultdb`. Не создавать третий бот, новый Render service или новую БД.
- `vk-to-telegram-1`, его текущий бот/webhook, env и прежняя функциональность остаются нетронутыми. Не перенаправлять основной webhook на staging.
- Для тестового бота нужны отдельные bot token и `TELEGRAM_WEBHOOK_SECRET`; Telegram user ID администратора не меняется. Не копировать production token/secret в staging.
- Отдельный локальный Worker staging profile/config обязателен к проектированию; точные env vars, URL/secret и фактическая зависимость Worker от Telegram credentials должны быть сначала проверены в коде. Существующий production launcher/config не переписывать. Для Cian не использовать защищённый production Chrome profile; предусмотреть отдельный профиль.
- **Текущий стоп-пункт:** второй бот ещё не создан; сначала выполнить read-only аудит `vk-to-telegram-test`, его env var names (без значений), webhook/service wiring, staging DB target и локального Worker config. Никаких Render env/webhook mutations, deploy, DB writes/migrations, включения `TEAM_BOT_AUTH_ENABLED`/`TEAM_BOT_QUEUE_ENABLED`, запуска Worker или реальных парсеров без отдельного явного согласования.
- Порядок: архитектурный/config audit → staging Worker isolation design → создание второго бота пользователем через BotFather → настройка только тестового Render service → mock/readiness → отдельно согласованные staging E2E → план переноса с rollback на `vk-to-telegram-1`.

---

## 2026-11-20 — rollout blocker: Telegram webhook origin authentication

- **BLOCKER:** Before the webhook-secret guard, `/telegram` trusted the sender ID from request JSON and did not verify Telegram's `X-Telegram-Bot-Api-Secret-Token`. This could allow forged updates to impersonate an allowlisted Telegram account if the public endpoint is reachable.
- Fix prepared in PR [#115](https://github.com/KiraFox777/vk-to-telegram/pull/115): validate `TELEGRAM_WEBHOOK_SECRET` (Telegram's 1–256 character allowlist), constant-time header comparison, reject missing/wrong header, and fail closed if team auth/queue is enabled without a valid configured secret. Final tested HEAD `b5aa42a02aeec74c8c310d7b5342191d75b3472f`; CI [#44653076054](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44653076054) and [#44653080023](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44653080023) passed: 291 tests + 20 subtests and py_compile. Do not enable flags until PR is merged, a dedicated staging Render service and separate staging Telegram bot are confirmed, and that bot's `setWebhook.secret_token` matches the staging Render secret. Never repoint the production bot to staging.
- When no webhook secret is configured and both team flags are off, legacy behavior remains unchanged. If the secret is configured, all Telegram webhook requests must carry it.
- No secret value is stored in source or docs. No Telegram API call, Render config change, deploy, staging DB write, migration, parser, Chrome or Worker loop was performed.
- Official reference: https://core.telegram.org/bots/api#setwebhook
- Full review and rollout gates: [TEAM_BOT_STAGING_READINESS_REVIEW_2026-11-20.md](TEAM_BOT_STAGING_READINESS_REVIEW_2026-11-20.md).

---

## 2026-11-20 — актуальный результат строгого read-only аудита staging Aiven

- Строгий аудит [workflow run #44650719051](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44650719051) прошёл на `main` SHA `a93c4c6de166a20ef6263e92941a2673a256922d`; target guard и подключение к staging Aiven `defaultdb` успешны, транзакция `READ ONLY`.
- Проверены 8 таблиц / 60 колонок, 68 constraints, 20 indexes; отсутствующие или mismatched обязательные constraints/indexes: 0; migration ledger: 2, pending/unknown: 0, checksum mismatch: 0. Checker завершился `PASS: staging schema matches the repository contract`.
- Предыдущий запуск [#44649654963](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44649654963) завершился до DB connection из-за standalone Python import path. Исправление вошло через PR [#113](https://github.com/KiraFox777/vk-to-telegram/pull/113), merge SHA `a93c4c6de166a20ef6263e92941a2673a256922d`; CI [#44649920955](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44649920955) passed. Секреты Aiven не менялись.
- Известное ограничение: CHECK/index definitions сравниваются по нормализованным semantic fragments, не по полному PostgreSQL SQL AST; полная Boolean equivalence не доказана.
- Отчёт: [STRICT_STAGING_AIVEN_SCHEMA_AUDIT_2026-11-20.md](STRICT_STAGING_AIVEN_SCHEMA_AUDIT_2026-11-20.md). Документальная синхронизация PR [#114](https://github.com/KiraFox777/vk-to-telegram/pull/114); финальный PR head `ca5d95c77c32dff51d3364b9905fd4bb48a38586`, CI success: [#44651464697](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44651464697), [#44651470723](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44651470723). PR #114 merged; merge SHA `e0b1641f86e55ef50ffd04dbaf6a36522ea005d4`.
- Аудит не менял схему или данные: DDL/DML/migrations не выполнялись. Production DB, Render, парсеры, Chrome, Worker loop, реальные Telegram/VK API и wall posts не затрагивались.
- **Следующий безопасный этап:** устранить Telegram webhook-origin blocker через PR #115, затем отдельно согласовать конфигурацию `TELEGRAM_WEBHOOK_SECRET` в Render и Telegram `setWebhook.secret_token` и провести approved staging verification. Queue/auth flags не включать до прохождения этих gates.
- VPN для Avito/Cian должен оставаться включённым.

---


# Актуальное состояние после staging Aiven integration — 2026-11-20

- `main` HEAD: `63e9e8bff509c853ed9226d4dda9875295dea40b` (PR #110 merged).
- Staging integration workflow [#44645933286](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44645933286): оба jobs success; target guard и PostgreSQL connectivity прошли.
- Реальные staging PostgreSQL tests: **10 passed** — job lifecycle 4, incoming-event fencing 3, Python heartbeat 1, Flask webhook 2 (Telegram/VK внешние эффекты stubbed).
- Tests использовали transaction rollback или explicit cleanup; workflow не запускал migrations. Это не live external delivery и не production verification.
- `TEAM_BOT_QUEUE_ENABLED` и `TEAM_BOT_AUTH_ENABLED` остаются выключенными; не включать без отдельного решения после полного staging review.
- Не выполнялись Render deploy, production DB операции, live Telegram/VK API, парсеры, Chrome или Worker loop.
- Остаётся риск публичного VK wall-post dedup: process-local `PROCESSED_POSTS` / `UNCERTAIN_POSTS` теряются при перезапуске.
- Следующий приоритет: разобрать staging результаты и проверить схему/миграции read-only; затем отдельно согласовать дальнейшую staging rollout-последовательность. Flags не включать автоматически.
- VPN для Avito/Cian всегда оставлять включённым.
- Полный отчёт: [STAGING_AIVEN_INTEGRATION_2026-11-20.md](STAGING_AIVEN_INTEGRATION_2026-11-20.md).
---

# Актуальное дополнение — 2026-11-20: интеграционная ветка PR #108

- Integration branch HEAD на момент проверки: ce0e591f694564a381ff046298a39da9da41a9da; base main SHA 980e07fceb0a522202394a6719e122a40a41d4d5.
- Draft PR #108: mergeable=true; 265 commits, 66 files, +9,405 / -283.
- CI #985 success: pytest + py_compile. Privacy regression test также прошёл в CI #961.
- Относительно feature изменены только 9 путей; уникальный main-only staging initial-admin bootstrap workflow сохранён.
- Удалено логирование полного Telegram webhook payload; regression test проверяет отсутствие message text, update_id и sender ID в логах.
- Следующий этап — завершить review PR #108. Не сливать в main без отдельного подтверждения.
- Миграции, staging workflow dispatch, Render deploy, live parsers/Chrome/Worker loop и реальные Telegram/VK API не запускались. TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED выключены.
- VPN для Avito/Cian должен оставаться включённым.
- Подробный отчёт: [MAIN_INTEGRATION_READINESS_2026-11-20.md](MAIN_INTEGRATION_READINESS_2026-11-20.md).

---

# Актуальное дополнение — 2026-11-20: интеграционная ветка PR #108

- Integration branch HEAD: f00ec4922d3fdb48086ce6e0aaa321701a94cd1d; base main SHA 980e07fceb0a522202394a6719e122a40a41d4d5.
- Draft PR #108: mergeable=true; 260 commits, 66 files, +9,389 / -283.
- CI #978 success: pytest + py_compile на текущем HEAD. Privacy regression test также прошёл в CI #961.
- Относительно feature изменены только 9 путей; уникальный main-only staging initial-admin bootstrap workflow сохранён.
- Удалено логирование полного Telegram webhook payload; regression test проверяет отсутствие message text, update_id и sender ID в логах.
- Следующий этап — завершить review PR #108. Не сливать в main без отдельного подтверждения.
- Миграции, staging workflow dispatch, Render deploy, live parsers/Chrome/Worker loop и реальные Telegram/VK API не запускались. TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED выключены.
- VPN для Avito/Cian должен оставаться включённым.
- Подробный отчёт: [MAIN_INTEGRATION_READINESS_2026-11-20.md](MAIN_INTEGRATION_READINESS_2026-11-20.md).

---

# Актуальное дополнение — 2026-11-20: интеграционная ветка PR #108

- Integration branch HEAD: 06af29346fa42784e88303b6379f5445d274a32d; base main SHA 980e07fceb0a522202394a6719e122a40a41d4d5.
- Draft PR #108: mergeable=true; 255 commits, 66 files, +9,378 / -283.
- CI #970 success: pytest + py_compile на текущем HEAD. Privacy regression test также прошёл в CI #961.
- Уникальный main-only staging initial-admin bootstrap workflow сохранён; PR #35 остаётся Draft/mergeable=false.
- Удалено логирование полного Telegram webhook payload; regression test проверяет отсутствие message text, update_id и sender ID в логах.
- Следующий этап — завершить review PR #108. Не сливать в main без отдельного подтверждения.
- Миграции, staging workflow dispatch, Render deploy, live parsers/Chrome/Worker loop и реальные Telegram/VK API не запускались. TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED выключены.
- VPN для Avito/Cian должен оставаться включённым.
- Подробный отчёт: [MAIN_INTEGRATION_READINESS_2026-11-20.md](MAIN_INTEGRATION_READINESS_2026-11-20.md).

---

# Актуальное дополнение — 2026-11-20: интеграционная ветка PR #108

- Подготовлена integration/main-preserving-20261120 от main SHA 980e07fceb0a522202394a6719e122a40a41d4d5.
- Merge commit имеет двух родителей: main и feature/postgres-foundation. Уникальный main-only staging bootstrap workflow сохранён.
- Draft PR #108: mergeable=true; CI #952 success (pytest + py_compile). Это не live staging, DB, API или production verification.
- PR #35 остаётся Draft/mergeable=false и не является кандидатом на merge.
- В app.py удалено логирование полного Telegram webhook JSON и устранён дублирующий helper _is_youla_host.
- Следующий этап — review PR #108; main не менять и не сливать без отдельного подтверждения.
- Миграции, staging workflow dispatch, Render deploy, live parsers/Chrome/Worker loop и реальные Telegram/VK API не запускались. TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED выключены.
- VPN для Avito/Cian должен оставаться включённым.
- Подробный отчёт: [MAIN_INTEGRATION_READINESS_2026-11-20.md](MAIN_INTEGRATION_READINESS_2026-11-20.md).

---

# Исторические контрольные точки подготовки PR #108 (устарели; текущий статус указан выше)

> Разделы ниже сохранены для истории промежуточной работы. При расхождении использовать актуальный верхний блок и PR #108.

# Актуальное дополнение — 2026-11-20: интеграция feature → main

- PR #107 слит в feature/postgres-foundation; merge commit 9218c8f54baf09e0e340a3ceffc23072b0a61488; актуальный feature HEAD после документационных обновлений e536066f4d4b791707fe3c2fe0cb7079b6c5569e.
- Сравнение main и feature: 235 commits ahead / 52 behind, 77 changed files, merge base fe2cdb9b8991ed04965bd6ccac73cd6db5ff27e2.
- PR #35 остаётся Draft, mergeable=false. Это блокер для слияния: требуется конкретный conflict report и ручное разрешение конфликтов с сохранением поведения обеих веток.
- Следующий приоритет — безопасный GitHub-only integration review и mock CI. Не менять main и не сливать PR #35 до отдельного подтверждения.
- Не запускать staging workflows, миграции, Render deploy, live parsers/Chrome/Worker loop, реальные Telegram/VK API. TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED выключены.
- VPN для Avito/Cian должен оставаться включённым.
- Подробный план: [MAIN_INTEGRATION_READINESS_2026-11-20.md](MAIN_INTEGRATION_READINESS_2026-11-20.md).

---

# Актуальное дополнение — 19.11.2026

**Главная текущая задача — heartbeat/fencing входящих Telegram/VK событий**, а не E2E Avito/Cian. Перед следующей работой обязательно открыть [PROJECT_STATUS_2026-11-19.md](PROJECT_STATUS_2026-11-19.md): там указаны актуальные ветки, PR, staging schema и последовательность rollout.

- PR #35 остаётся OPEN/DRAFT и не слит в main.
- PR #39 и #40 слиты только в `feature/postgres-foundation`; это не означает, что PostgreSQL app code находится в main.
- PR #37, #38 и #41 слиты в main; они касаются тестовых ожиданий и guarded GitHub Actions workflows.
- Staging Aiven содержит миграцию 001; миграция 002 для incoming event claim tokens ещё не применялась.
- Ветка `fix/incoming-event-heartbeat` содержит код heartbeat/token fencing, migration 002, unit/static tests и документацию. CI для PR #42 успешно завершился: 204 passed, 20 subtests passed; py_compile прошёл. Live staging tests для incoming_events ещё не выполнялись.
- Не запускать migration 002, не включать feature flags, не деплоить и не запускать реальные парсеры до отдельных согласований.
- До применения migration 002 новый `team_events.py` нельзя включать на окружении, где нет `incoming_events.claim_token`.

---

# Риски, известные ограничения и следующие шаги

Дата актуализации: **2026-11-17**.

## Текущая точка

- После миграции локальная папка и GitHub `main` были синхронизированы на `7482585ecebcf901d05e243ee283d887b2756bcd`. Затем документация обновлена напрямую в GitHub отдельными commits, поэтому локальный clone нужно fast-forward обновить до следующей разработки.
- Новая локальная папка: `D:\БОТ\GITgabClone\vk-to-telegram-main`; ветка `main`, последнее подтверждённое рабочее дерево чистое.
- Старый каталог `D:\БОТ\GITgabClone\vk-to-telegram` оставлен резервной копией.
- В GitHub опубликованы desktop panel, local server, Throne CLI files/specs, start/stop BAT-файлы, обновлённый .gitignore и fallback телефона собственника в VK database editor.
- EXE `dist_migration\VKTelegramPanel\VKTelegramPanel.exe` собран и проверен; GUI запускает локальный сервер и Worker.
- Новое Python-окружение: Python 3.14.6; `pip check` без ошибок; тесты: **56 passed, 20 subtests passed**.
- Render после commit 7482585 отдельно не развёртывался. Последний документально подтверждённый deploy — commit 59df5d5; перед будущим deploy проверить auto-deploy и согласовать действие с пользователем.
- Avito Chrome startup: один неудачный запуск с `about:blank`, затем две успешные проверки; парсер и профиль не менялись. Пока считать единичным transient startup/navigation issue.

## Актуальное наблюдение Cian / ServicePipe (2026-11-14—2026-11-17)

- В отдельных попытках Cian выдавал challenge ServicePipe; в Chrome наблюдались ошибки CORS preflight/`net::ERR_FAILED` для challenge-ресурсов, а Playwright получал пустую страницу.
- Отдельно Worker завершился с `ECONNREFUSED 127.0.0.1:9223`. Это означает, что CDP listener не был доступен на localhost; ошибка возникает до загрузки Cian и не должна трактоваться как блокировка сайта.
- В обычном Chrome главная страница Cian открылась, а одна конкретная карточка после challenge показала 404. Общая недоступность Cian не доказана.
- `servicepipe-solver` 0.1.0 обнаружен в локальном venv, но лог приложения одновременно сообщал `servicepipe_solver_not_installed`; причина расхождения не установлена. Solver не запускать и не использовать для обхода антибот-защиты.
- Пользователь подтвердил, что Avito в итоге работает; прежняя тревога была ложной. Не считать Avito сломанным без новых воспроизводимых данных.
- Полная хронология, ограничения выводов и безопасные read-only шаги: [CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md](CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md).

## Приоритетные следующие шаги

1. Проверить полный сценарий Avito через новую desktop-инфраструктуру: ссылка → worker → Chrome → поля объявления → фотографии → Telegram → VK actions. Перед реальным Avito/Cian тестом VPN должен оставаться включённым; запускать проверку только в отдельно согласованное тестовое окно.
2. Проверить полный сценарий Cian в той же инфраструктуре, включая фото и корректное определение студии.
3. Проверить Youla, убедившись, что миграция и запуск панели не затронули существующий Youla handler/parser.
4. Отдельно проверить обе VK-панели: подготовка/редактирование поста на стену и добавление объявления в VK database. Не публиковать пост на стене без отдельного явного подтверждения.
5. Проверить порядок и количество фото, особенно различие между найденными URL, загруженными файлами и фактически отправленными фото.
6. Если Chrome снова не откроет карточку, сохранить полный лог конкретной попытки и проверить startup/navigation/profile; не менять парсер по одному случайному сбою.
7. Не тратить время на Qt stop warning (ProcessError.Crashed / 62097), пока остановка реально работает и не мешает процессу.
8. После дальнейших изменений обновлять CHANGELOG и session handoff; README/GIT_STATE/LOCAL_SETUP обновлять при изменении контрольной точки или локальной архитектуры.

## Архитектурные риски

### In-memory queue
- Queue хранится в памяти Render процесса; рестарт Render может очистить незавершённые jobs.
- Worker crash после claim может оставить job в processing.
- Не внедрять Redis/DB/retry без отдельного проекта и решения пользователя.

### Неоднозначная внешняя доставка
- При timeout неизвестно, принял ли Telegram запрос.
- Не снимать sending reservation автоматически при неоднозначном timeout: это может привести к дублю.
- Диагностировать конкретный job и внешний результат до ручного повтора.

### Chrome profile / CAPTCHA
- Для Avito используется `D:\БОТ\AvitoParserProfile`; отдельный профиль Cian `D:\БОТ\CianParserProfile` уже добавлен в `main` через PR #33. Постоянный CDP lifecycle Cian ещё требует отдельной реализации и проверки.
- Не запускать второй worker с тем же профилем.
- CAPTCHA решать только вручную; автоматический обход запрещён.
- VPN должен оставаться включённым при любых проверках Avito и Cian; старое указание отключать VPN устарело и не применяется.

### Парсинг
- Сайт может менять HTML/JSON-LD и названия полей.
- Наличие HTTP 200 не гарантирует карточку объявления.
- Найденные image URLs и успешно скачанные/отправленные фото — разные счётчики.
- Cian studio/room normalization пока требует проверки.

### VK workflows
- Две панели независимы; ошибка одной не должна скрывать другую.
- Отправка данных в VK database workflow не означает публикацию поста на стене.
- Не включать автоматическую публикацию.

## Безопасность

- Не выводить .env, токены, LOCAL_SERVER_SECRET, VK/TG credentials.
- Не делать массовый staging, reset/clean, force push или удаление backups.
- Не запускать два worker на одном Chrome profile.
- Не менять Youla в рамках Avito/Cian задач.
- Не делать production deploy без явного разрешения пользователя.

## Актуальное дополнение — 19.11.2026, после PR #43

- PR #43 слит в `feature/postgres-foundation` (commit `57c917173417a464c7edc0082c1246da743671af`).
- Staging run #44417202569: 6/6 tests passed. Два incoming-event fencing теста проверяют SQL-предикаты на реальной staging schema с rollback; это не проверка Python thread timing.
- Миграции 001 и 002 применены только к staging Aiven. Production DB, Render и production code не менялись.
- Unit tests Python heartbeat loop и thread startup слиты через PR #47 в `feature/postgres-foundation` (commit `690d72cbd71dba3b1b54313e1f7d404d9d1dda5e`); CI run #44417830149: 208 passed, 20 subtests passed, py_compile success.
- Тесты используют fake Thread и не проверяют реальное 60-секундное wall-clock timing. Следующий шаг — дополнительный review race conditions и проектирование интеграционной проверки длительного claim. Не запускать live handlers, парсеры, внешнюю доставку или deploy в рамках этих тестов.
- Актуальная контрольная точка: [PROJECT_STATUS_2026-11-19_CURRENT.md](PROJECT_STATUS_2026-11-19_CURRENT.md).

## Дополнение — 19.11.2026: heartbeat cleanup

- Локальное состояние claim теперь очищается сразу, если renew подтверждает потерю владения или finish обновил 0 строк; ошибка старта daemon thread также очищает local state.
- CI run #44418266239 успешен: 212 passed, 20 subtests passed; включает тест настоящего Python thread с mocked renew и ускоренным интервалом.
- Ограничение: это не проверка PostgreSQL under load и не измерение реального 60-second cadence. Следующий этап — изолированный staging-only test длительной обработки/renew без реальных парсеров и внешней доставки.

## Актуальное дополнение — staging Python heartbeat

- PR #49 и #50 слиты в `feature/postgres-foundation`; CI feature branch после PR #50 успешен: 212 passed, 20 subtests passed, py_compile success.
- Подготовлен `tests/staging_incoming_event_heartbeat.py`, который использует реальные Python event claim/heartbeat functions и staging PostgreSQL. Он создаёт уникальную строку и удаляет её в `finally`; если workflow будет принудительно прерван до cleanup, одна строка с UUID может остаться.
- Staging test ещё не запускался. Следующий шаг: вручную dispatch `Staging PostgreSQL integration tests` на `test/staging-python-heartbeat` с точным confirmation `RUN_STAGING_POSTGRES_INTEGRATION_TESTS`, затем проверить jobs/logs и убедиться, что test завершился с 1 passed.
- Production, Render, parsers и external messaging не включать.

## Обновление — 19.11.2026: staging Python heartbeat подтверждён

- Workflow #44418962564 успешно завершён: staging Aiven target guard и DB connection OK; базовые PostgreSQL tests 4/4, fencing SQL tests 2/2, реальный Python heartbeat PostgreSQL test 1/1 (6.71s).
- Подтверждено обновление claim heartbeat реальным Python daemon thread против staging PostgreSQL, защита от stale takeover и успешное завершение.
- Ограничение остаётся: короткий тестовый интервал, без длительного нагрузочного теста и без проверки live application rollout/60-second cadence под нагрузкой.
- Следующий шаг: спланировать отдельный staging app integration test без парсеров и внешней доставки; production/Render/live messaging не включать.


## Дополнение — staging Render preflight (19.11.2026)

- Staging service `vk-to-telegram-test` read-only проверен: branch `feature/postgres-foundation`, Auto Deploy OFF, Free Oregon, Start Command прежний `gunicorn app:app --timeout 240`; live deploy пока на старом commit `8a7f9a7c734a31d4955f9a4907691acca8656430`.
- Error logs на момент проверки пусты. HTTP readiness не подтверждена; health check path не настроен. Наличие/значение `DATABASE_URL` не проверялось, секреты не читались.
- До staging deploy обязательно подтвердить, что `DATABASE_URL` в test service указывает только на Aiven staging `defaultdb`, что схема 001/002 актуальна, и что test service не содержит production credentials. Не запускать миграции из приложения: `database.py` явно не мигрирует автоматически.
- Auto Deploy выключен, поэтому Git push сам по себе не обновляет сервис. Следующий deploy должен быть отдельным ручным deploy точного feature commit после review diff и отдельного подтверждения пользователя. Production service не трогать.
- Не включать реальные webhook deliveries, парсеры или Telegram/VK отправку в smoke test; использовать только read-only readiness check либо отдельный безопасный тестовый путь с заглушенными внешними эффектами.


## 2026-11-30 — подготовка изоляции второго бота

- PR #117 слит в main (merge SHA 257fe128673ebaf2630f15360bd476cf0886ef56); CI #46419425803 завершился PASS: 307 tests + 22 subtests, compile passed. Кодовый staging Worker launcher и fail-closed env selection теперь присутствуют в main. Инфраструктурные настройки не менялись.
- На момент записи эта строка описывала старое состояние до PR #119; актуальный статус branch sync см. в контрольной точке 2026-11-30 ниже.
- Read-only Render metadata не раскрывает имена/значения env; нельзя подтвердить, что DATABASE_URL тестового сервиса указывает на Aiven staging, и нельзя подтвердить, что в сервисе отсутствует production bot token. Не выводить/не запрашивать секретные значения.
- Staging Aiven schema audit #44650719051 и integration run #44645933286 относятся к GitHub Actions staging secrets, не доказывают DB target текущего Render test service.
- PR #79 остаётся открытым Draft и обновляет отдельную ветку test/staging-main-integration-20261119, а не Render target branch feature/postgres-foundation. PR #98 содержит отдельные результаты Cian runtime; сохранить и сверить его уникальные документы, не закрывать/сливать вслепую.
- Следующий инфраструктурный gate: привести только vk-to-telegram-test к reviewed main SHA; подтвердить staging Aiven target и безопасное отсутствие production credentials; настроить второй bot token/webhook secret; выставить staging WORKER_VK_ACTIONS_ENABLED=false; включать auth/queue только в согласованном E2E окне. Production vk-to-telegram-1 не трогать.


## Контрольная точка 2026-11-30 — staging branch синхронизирована с main

- PR #119 успешно слит в feature/postgres-foundation; merge commit 2f83177f9328c0c35cf3aa9a585e15a11ce4f434.
- GitHub compare: main c59103320f330ba09644adf0095a30b4a0d571b0 vs feature/postgres-foundation: ahead 1 / behind 0, changed files 0. Единственный дополнительный commit — merge commit PR #119; дерево исходников совпадает с main.
- Render vk-to-telegram-test уже отслеживает feature/postgres-foundation; Auto Deploy OFF. Поэтому push/merge ветки не вызвал deploy.
- Последний live deploy остаётся d06ef5e822c1b8a4b915c64fde4c42b93812cd17 от 2026-11-19. Сервис не перезапускался и всё ещё работает на прежнем артефакте.
- Открытые PR #98, #64, #63, #62, #60, #59 и #58, использующие feature/postgres-foundation как base, сохранены; часть теперь имеет mergeable=false. Их head branches и commits не удалялись. PR #98 не сливать вслепую: в нём устаревшие утверждения о Cian launcher; полезные Task 014 runtime findings уже отражены в main docs.
- Следующий gate: безопасно подтвердить Render DATABASE_URL target (Aiven staging defaultdb) и отсутствие production Telegram credentials на test service; настроить только staging flags/secrets, затем создать/подключить второй Telegram-бот. До этого не запускать deploy, webhook mutation, migrations, Worker или реальные парсеры.

## Документационные расхождения, найденные при аудите main — 2026-12-10

- Историческая запись от 2026-11-20 ниже утверждает, что второй staging Telegram bot ещё не создан. Более поздний read-only аудит Render (отчёт Task016 в PR #209) обнаружил у acceptance service диагностический bot username `@KiraF_StagingBot`. Поэтому формулировка «бот ещё не создан» устарела как описание текущего состояния; при этом webhook owner, token/secret wiring и разрешённость live E2E требуют отдельной проверки. Не изменять webhook.
- `docs/project-context/QUEUE_WORKER.md` на main датирован 2026-11-12 и описывает старую in-memory очередь `avito_queue.py`. В PostgreSQL foundation / PR #210 уже существует отдельный team queue с lease/claim lifecycle. Не использовать main-версию старого queue guide для диагностики новой team queue; актуальную реализацию сверять с кодом и документами ветки PR #210.
- `docs/project-context/LOCAL_SETUP.md` содержит исторические локальные пути, версии Python и инструкции запуска. Они не подтверждают текущее состояние пользовательской Windows-машины. Не запускать команды stop/start и не предполагать, что исторические CDP endpoints доступны.

Это документальные несоответствия, а не основание автоматически менять runtime. Полная синхронизация этих руководств должна выполняться после review/merge соответствующего кода, чтобы не описать в main ещё не интегрированную архитектуру как действующую.
