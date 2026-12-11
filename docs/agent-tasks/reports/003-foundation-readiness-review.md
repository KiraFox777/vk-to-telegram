# 003 — PostgreSQL foundation readiness review after incoming-event hardening

Дата проверки: 2026-11-19

## Вывод

PR #61 соответствует текущей feature-основе, его Python 3.11 CI прошёл. При статической проверке переходов incoming events критического нарушения fencing или автоматического повтора неоднозначной отправки не обнаружено. Это не доказывает exactly-once delivery: Telegram/VK не принимают наш claim token, поэтому гонка между последней проверкой владения и HTTP-запросом остаётся.

До staging-проверки нужно синхронизировать staging Flask harness с кодом PR #61: текущая VK Youla заглушка не принимает новый аргумент claim_check. Также PR #35 остаётся Draft и GitHub считает его несливаемым с текущим main. Зелёные unit CI не подтверждают live staging или готовность PR #35 к merge.

## Проверенные refs и PR

| Ref | SHA / состояние |
|---|---|
| origin/main | 0b78ddbdc32cbd9b47a002fc2f30069ec9aa8974 |
| feature/postgres-foundation | 8aa2ad2e150c0c507f50e4e72ed8a5787910029d |
| fix/incoming-event-sending-state (PR #61) | ea415c973fb89c69d2c790e18074fe110f9114bb |
| test/staging-app-event-integration | bdc3b7cafcb0283b4fb02d436bb193b477fc694e |

- [PR #35 — PostgreSQL foundation](https://github.com/KiraFox777/vk-to-telegram/pull/35): open, Draft, не слит; head — feature SHA выше. GitHub сообщает mergeable=false. Сравнение текущих refs: feature впереди main на 200 коммитов, позади на 7; общий предок — fe2cdb9b8991ed04965bd6ccac73cd6db5ff27e2. Пересекаются staging workflows и worker/Cian тесты; обновление основы потребует отдельного разбора конфликтов.
- [PR #61 — incoming-event sending state](https://github.com/KiraFox777/vk-to-telegram/pull/61): open, Draft, не слит; base SHA совпадает с текущим feature SHA. Сравнение feature…PR #61: 0 коммитов позади, 2 впереди. Пропущенных более поздних foundation-коммитов не найдено; GitHub сообщает, что PR mergeable.
- [PR #62 — задание 003](https://github.com/KiraFox777/vk-to-telegram/pull/62): open, Draft, только постановка задачи.
- В проверяемом дереве AGENTS.md не найден.
- Локальный аудит был read-only; рабочие ветки и исходники не менялись.

## CI и границы доказательств

- PR #61, Actions run [#44437623040](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44437623040): success. Лог job показывает Python 3.11.18, 233 passed, 20 subtests passed in 3.58s; py_compile прошёл.
- Текущая feature-основа PR #35, Actions run [#44421211782](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44421211782): success, 212 passed, 20 subtests passed; py_compile прошёл.
- Staging run [#44419801119](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44419801119): success на test/staging-app-event-integration SHA bdc3b7c, до PR #61. Эта ветка на 4 коммита позади feature и на 2 впереди; run подтверждает тогдашний staging PostgreSQL / Flask путь, но не код PR #61.
- Полный локальный pytest и staging workflow в этом аудите не запускались; зависимости не устанавливались.
- Успешные unit/CI тесты не проверяют реальные Telegram/VK отправки, production поведение или live rollout.

## Findings

### P0

Не обнаружено.

### P1 — PR #35 не готов к слиянию в текущий main

GitHub сообщает для [PR #35](https://github.com/KiraFox777/vk-to-telegram/pull/35) mergeable=false; feature разошлась с актуальным main на 200/7 коммитов. Затронуты как минимум .github/workflows/staging-postgres-integration.yml, .github/workflows/staging-postgres-migrate.yml, tests/test_avito_worker.py и tests/test_cian_parser.py. Слияние PR #61 в feature этого расхождения с main не решит.

**Следующий узкий шаг:** отдельно обновить план интеграции PR #35 с актуальным main, разобрать конфликты и повторно проверить workflow и worker/Cian регрессии. В рамках задания ветки не объединялись.

### P1 — текущий staging Flask harness несовместим с PR #61

В PR #61 app.py::_send_youla_to_vk принимает claim_check (строка 418), а VK Youla handler передаёт claim_check=require_vk_claim (строки 898–901). В tests/staging_app_event_integration.py VK заглушка объявлена как lambda *args: deliveries.append(args) (строка 128), поэтому не принимает этот keyword. При запуске harness против PR #61 вызов приведёт к TypeError; handler попадёт в ветку неизвестного исхода вместо ожидаемого done, а тест на строках 148–152 упадёт. Текущая staging test branch также не содержит PR #61.

**Следующий узкий шаг:** обновить staging test branch после интеграции PR #61 и совместить заглушку с claim_check, сохранив проверку guard. Затем повторно прогнать только отдельно разрешённый staging workflow с внешними эффектами заглушенными. Harness в этой задаче не менялся и не запускался.

### P2 — истечение sending переводится в unknown лениво

В team_events.py просроченный sending становится unknown при renew или последующем claim того же event (renew_incoming_event, строки 80–103; _quarantine_expired_sending, строки 42–67, вызов из claim — 223–229). После завершения процесса heartbeat уже не работает, поэтому без следующего renew/дубликата строка может оставаться sending дольше lease. Claim SQL повторно захватывает только error или просроченный processing (строки 207–255), поэтому повторной отправки из просроченного sending не происходит.

Это задержка отражения терминального статуса, а не автоматический retry. Перед staging стоит подтвердить, что операционная сверка принимает ленивое обновление; отдельный janitor не добавлять без отдельного дизайна.

### P2 — Render и staging-окружение не подтверждают текущий код

В статусном документе записано, что Render test service последний раз был на старом commit 8a7f9a7c734a31d4955f9a4907691acca8656430, Auto Deploy выключен, health path не задан; значения env намеренно не проверялись. Более ранний deploy note фиксирует commit ee15f954f2e470f4785ca6568f1f722b8b266d07 и также сообщает, что HTTP readiness для /health независимо не подтверждена. Документы расходятся по старому deploy SHA, но оба показывают, что актуальность feature-кода не подтверждена.

Кодовые значения по умолчанию выключены: TEAM_BOT_AUTH_ENABLED=false (team_ingress.py:15–18) и TEAM_BOT_QUEUE_ENABLED=false (team_worker_api.py:23–27). Фактические значения Render env в аудите не читались. Секреты не запрашивались и не раскрывались.

**Следующий узкий шаг:** до любого staging deploy отдельным read-only preflight подтвердить сервис, commit и безопасные staging-переменные без вывода секретов; live HTTP health также проверить отдельно. Изменение env, настроек Render и deploy требует отдельного разрешения.

## Проверка state machine PR #61

Просмотрены полный diff PR #61 (8 файлов), team_events.py, участки Telegram/VK webhook в app.py, миграции 001/002, unit tests и staging Flask harness.

- processing → sending выполняется fenced update до внешней доставки; используются platform, event key, exact UUID claim token, состояние и неистёкшая lease (team_events.py:259–294). Ранняя доставка/уведомления Youla размещены после этой границы.
- До внешней отправки ошибка завершает только processing → error; done/unknown разрешены только из sending с текущим token и действующей lease (team_events.py:297–360).
- Heartbeat продлевает только собственный token в processing/sending; потеря ownership выставляет lost/stop и очищает локальный claim. Временные DB ошибки логируются, heartbeat повторяет попытку (team_events.py:70–103, 107–149).
- Истёкший sending блокируется строкой, переводится в unknown и не удовлетворяет условию повторного claim. Повторный webhook для свежего sending или unknown не запускает обработчик.
- Ошибка/неопределённый результат после начала отправки остаётся unknown; потерянный claim останавливает последующие отправки, насколько это возможно до HTTP boundary. Старый обработчик не может renew/finish новый claim.
- Миграции не менялись в PR #61. 001 создаёт схему, 002 добавляет nullable UUID claim_token; database.py:53–104 сортирует миграции по имени и применяет их только при явной команде.
- tests/test_team_events.py проверяет stale token, переходы, heartbeat/lost claim и transient DB retry; tests/test_app_team_queue.py покрывает Telegram/VK обработку, exception после sending и отсутствие отправки при потере claim. В staging harness есть реальные DB claim/heartbeat/finish сценарии, но его VK заглушка устарела.
- Остаточное ограничение: token нельзя передать Telegram/VK API. Если ownership теряется после последнего guard, но непосредственно перед/во время network call, приложение не может гарантировать provider-side fencing или exactly-once. Если внешний API принял сообщение, а подтверждение/фиксация потерялись, состояние остаётся/становится unknown и требует ручной сверки. Автоматический retry не предлагается.

## Foundation: готовность и зависимости staging-only проверки

**Реализовано:** PostgreSQL schema и явные команды проверки/миграции; team access/auth helpers; jobs и incoming events с token/lease state; опциональная worker API; Telegram/VK delivery adapters; staging PostgreSQL/heartbeat/Flask test harness. Согласно статусному документу миграции 001 и 002 ранее применялись только к staging Aiven.

**Проверено:** feature unit CI (212 tests + 20 subtests), PR #61 unit CI (233 + 20), предыдущий staging PostgreSQL/Flask workflow на старом test branch. Последний run не включает PR #61.

**Не проверено:** PR #61 через Flask harness против staging PostgreSQL; актуальный Render deploy/HTTP health; текущие значения staging env/feature flags; реальные Telegram/VK delivery; production DB/Render; отказоустойчивость под нагрузкой.

**Для staging-only проверки нужны:** актуальный feature/postgres-foundation; закрытая GitHub secret STAGING_DATABASE_URL, прошедшая hostname/port/database/sslmode guard; Python 3.11, requirements.txt и pytest в GitHub Actions; ручной workflow_dispatch с confirmation RUN_STAGING_POSTGRES_INTEGRATION_TESTS. Миграционный workflow отдельно требует APPLY_STAGING_MIGRATION. В этом аудите workflows не запускались.

## Рекомендуемый порядок следующих действий

1. Провести обычный review PR #61; текущая база совпадает с feature, CI зелёный. Статический аудит не выявил необходимости переписывать state machine; merge остаётся отдельным решением владельца.
2. В отдельном узком изменении синхронизировать staging harness с новой VK сигнатурой и обновить test branch до кода PR #61. Сохранить проверку claim guard, не ослаблять тест.
3. Перед staging deploy выполнить read-only preflight: актуальный commit/branch сервиса, staging-only DB target, безопасное состояние flags без вывода секретов. Актуальность Render readiness устранить отдельной согласованной задачей.
4. После отдельного явного разрешения выполнить staging-only test workflow на Aiven с mock внешних эффектов; отдельно оценить результаты и остаточные unknown доставки.
5. Миграции, deploy и реальные Telegram/VK сообщения требуют отдельных явных разрешений. Для внешних сообщений необходимы тестовые учётные записи и адресаты.

## Проверено / не проверено

| Проверено | Не проверено |
|---|---|
| GitHub PR metadata, branch SHAs, ahead/behind, PR #61 diff и CI log | Слияние PR #61/#35/#58/#59/#60 |
| Статические state transitions, token/lease predicates и unit-test cases | Выполнение локального pytest в этой задаче |
| Миграции 001/002, порядок и явный запуск через database.py | Подключение к БД или запуск миграций в этой задаче |
| Workflow guards и staging test source | Staging workflow, Render deploy, HTTP health, фактические Render env values |
| Исторический staging run и его commit | Текущая staging App-to-DB или Telegram/VK delivery |

## Границы выполнения

Не выполнялись merge, deploy, migrations, staging/production DB access, worker/parser execution, реальные Telegram/VK API или внешние отправки. Production, реальные парсеры и Cian safety work остаются за пределами этапа. Код, migration/workflow files, secrets, Render settings, env, safety-copy, backups и stash не изменялись.
