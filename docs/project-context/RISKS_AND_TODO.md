## 2026-11-20 — PR #112: строгий read-only аудит схемы staging (подготовлен, не запущен)

- PR #112 открыт Draft: [ссылка](https://github.com/KiraFox777/vk-to-telegram/pull/112), base main `f15e306eef8a7e2cc401771e4ea62934df5d6424`. Кодовый checkpoint до финальной сверки документации: `a716cb83c331b5ced2a0e72ad47540a45fec6857`.
- CI #1039 / run [#44648051829](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44648051829) passed на кодовом checkpoint `a716cb83...`. Последующий snapshot `98d8a7df77ddb980bead43551541f57da7da79ed` прошёл оба CI на точном SHA: [#44648700477](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44648700477) и [#44648703118](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44648703118), оба success.
- Новый workflow запускается только вручную из main с точным confirmation input; подключается только к проверенному staging Aiven endpoint и выполняет READ ONLY transaction. Миграции и DDL/DML отсутствуют.
- Проверяются public tables/columns/types/nullability, key constraint signatures, FK targets/delete actions, required CHECK constraints, indexes/health и migration ledger/checksums; отсутствующие/лишние объекты и дрейф завершают workflow ошибкой.
- Известное ограничение: CHECK и index definitions сравниваются по нормализованным семантическим фрагментам, не через полный SQL AST; полная Boolean equivalence не доказывается.
- **Не выполнять merge без отдельного подтверждения. Не dispatch workflow без отдельного подтверждения на staging Aiven read-only подключение.**
- Queue/auth flags остаются выключенными. Подробно: [STRICT_STAGING_AIVEN_SCHEMA_AUDIT_2026-11-20.md](STRICT_STAGING_AIVEN_SCHEMA_AUDIT_2026-11-20.md).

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

1. Проверить полный сценарий Avito через новую desktop-инфраструктуру: ссылка → worker → Chrome → поля объявления → фотографии → Telegram → VK actions. Перед реальным тестом обязательно написать: **«⚠️ Перед запуском теста Avito — ВЫРУБИ VPN!»** и дождаться явного подтверждения.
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
- Перед Avito тестом отключить VPN по обязательному предупреждению и дождаться подтверждения.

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
