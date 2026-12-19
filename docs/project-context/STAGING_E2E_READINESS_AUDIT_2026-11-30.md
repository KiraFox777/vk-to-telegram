# KiraF staging: аудит готовности к E2E

Дата: 2026-11-30
Контур: локальный staging-клон, ветка `feature/postgres-foundation`
Результат: **BLOCKED для E2E**. Локальная конфигурация Worker и выбранные unit-тесты прошли, но Render, webhook и фактическая цель `DATABASE_URL` не проверялись. Обнаружен важный пробел: приложение принимает любой PostgreSQL `DATABASE_URL`, без проверки, что staging-сервис подключён только к staging-БД.

## 1. Область и ограничения проверки

Проверены исходники, миграции, документация и безопасные локальные тесты. В текущем аудите:

- Не подключались к Render, Telegram, VK, Avito, Cian, Youla или PostgreSQL.
- Не запускались Worker loop, Chrome, парсеры, миграции и внешние отправки.
- Значения секретов не выводились. `.env.staging` проверялся выборочно; для секретных переменных фиксировался только статус `SET`/`MISSING`.
- Не менялись исходники, конфигурация, Render, webhook или production checkout. Создан только этот отчёт.

Статусы:

- **PASS** — проверено статически или безопасным локальным тестом.
- **FAIL** — в коде обнаружен недостаток, который должен быть разрешён до E2E.
- **BLOCKED** — вывод невозможен без проверки инфраструктуры/секретов или запрещённого внешнего действия.
- **NOT TESTED** — не запускалось.

## 2. Архитектура и поток

### Основной staging-поток

`Telegram → Render staging /telegram → auth + Telegram webhook secret → PostgreSQL staging jobs → локальный Worker → Render /team-worker/complete → Telegram или VK private delivery`

Для Avito/Cian Render принимает ссылку и ставит запись в PostgreSQL-очередь. Локальный Worker забирает задачу, обновляет lease, запускает нужный парсер и отправляет результат на сервер. Youla остаётся отдельным server-side сценарием в `app.py`: его парсинг не идёт через локальную очередь. VK private ingress доступен на VK callback route `/`; авторизация и постановка задачи выполняются до обработки ссылки.

Существуют две очереди: PostgreSQL team queue (`/team-worker/*`, `team_jobs.py`) и legacy in-memory очередь (`/worker/*`, `avito_queue.py`). В team mode Worker выбирает `/team-worker/*`; staging validator требует `TEAM_BOT_QUEUE_ENABLED=true` и отказывает до polling, если staging-конфигурация неверна.

### Карта компонентов

| Компонент | Назначение, вход и выход | Зависимости и критические настройки | Тесты / замечания |
|---|---|---|---|
| Flask и `app.py` | Принимает Telegram `/telegram` и VK callback `/`; маршрутизирует команды, ссылки и callback-события | `TG_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `TEAM_BOT_AUTH_ENABLED`, `TEAM_BOT_QUEUE_ENABLED`, VK callback secrets | `test_app_team_auth.py`, `test_app_team_queue.py`, `test_team_commands_ingress.py`, `test_worker_api.py` |
| Telegram webhook | Проверяет webhook secret, при включённой team auth авторизует private sender, затем отправляет команду/задачу в очередь либо обрабатывает Youla | `TELEGRAM_WEBHOOK_SECRET`, `TEAM_BOT_AUTH_ENABLED`; очередь требует auth | Проверены ветки missing/invalid secret и auth outage в тестах; реальный webhook не проверялся |
| VK ingress | Проверяет VK secret, затем авторизует private message/callback; Avito/Cian могут попасть в team queue | `VK_SECRET`, `VK_CONFIRMATION_TOKEN`, team auth/queue | Тесты app queue и ingress; VK secret сравнивается обычным `!=`, не constant-time |
| `team_ingress.py` / `team_access.py` | Нормализует actor ID, запрещает group chats, проверяет allowlist/роль в БД | `TEAM_BOT_AUTH_ENABLED`, `DATABASE_URL`; DB outage не выдаёт доступ | `test_team_ingress.py`, `test_team_access.py`; без реальной БД |
| `team_jobs.py` | PostgreSQL job repository: enqueue, claim, lease, retry, delivery state и ручное разрешение unknown | SQL-транзакции, `SKIP LOCKED`, worker ID, lease owner | `test_team_jobs.py` использует fake cursor; SQL не исполнялся на PostgreSQL |
| `team_events.py` | Идемпотентность входящих webhook events, claim UUID, heartbeat, fencing и карантин ambiguous sends | `incoming_events`, миграция 002 | `test_team_events.py` — fake DB; транзакционная конкурентность на живой БД не проверялась |
| `database.py` и миграции | Открывает PostgreSQL-соединение и явно применяет миграции с checksum ledger | `DATABASE_URL`; миграции не запускаются автоматически | `test_database.py`, `test_postgres_schema_contract.py`; реальный DB target и schema не проверялись |
| `team_worker_api.py` | Защищённые `/team-worker/claim`, `/renew`, `/complete`, `/fail`; Telegram/VK delivery | `TEAM_BOT_QUEUE_ENABLED`, `LOCAL_SERVER_SECRET`, `TEAM_BOT_WORKER_ID`, серверный `TG_BOT_TOKEN`/VK token | `test_team_worker_api.py`, `test_team_delivery.py`; HTTP-вызовы в unit tests заменены mocks |
| Локальный Worker | Выбирает queue mode, claim/renew, dispatch парсеров, передаёт результат | staging launcher, `.env.staging`, точный staging endpoint и worker ID | `test_worker_config.py`, `test_worker_env_file.py`, launcher tests; loop не запускался |
| Avito parser | Visible persistent Chrome context; возвращает данные/фото, CAPTCHA остаётся для ручного решения | отдельный Avito Chrome profile | Статически проверены настройки; парсер и Chrome не запускались |
| Cian parser | Worker подключается к локальному CDP, ждёт готовую страницу, парсит HTML; timeout/challenge даёт diagnostic result | отдельный Cian profile, staging CDP `127.0.0.1:9224`, VPN | Launcher/config/schema tests; браузер не запускался |
| Youla parser | Server-side `requests.get` и HTML parsing; Telegram/VK delivery остаётся в Render-процессе | Render-side `DATABASE_URL`, bot/VK credentials, event fencing | `test_app_team_queue.py` подменяет parser и HTTP; live parsing не запускался |
| VK wall workflow | Подготавливает draft; `wall.post` вызывается callback-действием пользователя | VK token/group ID; доступ к callback должен быть защищён team auth | Статическая проверка `vk_workflow.py`; ни wall post, ни VK API не вызывались |
| Тесты и staging scripts | Unit/static contract checks, отдельные staging launchers и integration suites | Integration scripts могут обращаться к staging PostgreSQL | Запускались только перечисленные ниже локальные тесты; integration suites пропущены |

## 3. Webhook и авторизация

### Telegram

- `team_ingress.telegram_webhook_secret_configured()` принимает только строку формата Telegram secret, длиной 1–256 символов из разрешённого набора.
- `verify_telegram_webhook_secret()` использует `hmac.compare_digest`.
- В `app.telegram_webhook()` ошибочный/отсутствующий заголовок отклоняется с 401, когда валидный secret настроен. Если team auth или queue включены, но секрет не настроен, endpoint возвращает 503. Пустое/невалидное тело возвращает пустой ответ до обработки; update не выполняется.
- `TEAM_BOT_QUEUE_ENABLED=true` без `TEAM_BOT_AUTH_ENABLED` блокируется с 503. При включённой авторизации actor должен быть разрешённым private Telegram ID; неизвестный actor не доходит до команд, URL resolver или parser.
- При отсутствующем `DATABASE_URL` `authorize_platform_user()` отказывает закрыто; route переводит backend failure в 503.
- `test_app_team_auth.py` проверяет spoofed/missing header, отсутствующую настройку и auth backend failure. `test_team_ingress.py` покрывает `compare_digest`-helper и авторизацию private actor.
- Тело Telegram update не логируется; `test_telegram_webhook_does_not_log_private_message_payload` проверяет отсутствие текста, update ID и sender ID в логах.

### Worker API и токены

- Legacy `/worker/*` проверяет `LOCAL_SERVER_SECRET` через `worker_authorized()`. Team endpoints проверяют его через `team_worker_api._authorized()`. При пустом секрете запрос не авторизуется.
- Обе реализации Worker secret используют обычное сравнение `==`, а не `hmac.compare_digest`. Это hardening-рекомендация; тесты проверяют отказ без/с неверным секретом, но не timing behavior.
- `TEAM_BOT_AUTH_ENABLED` по умолчанию выключен; включённая auth требует БД и allowlist. Worker auth и user auth — отдельные проверки.
- В `team_worker_api._deliver()` отсутствующий `TG_BOT_TOKEN` вызывает ошибку до Telegram HTTP-запроса. Но `team_worker_complete()` обрабатывает её общим ambiguous-delivery путём и сохраняет задачу как `unknown`, хотя отправка не начиналась. Это безопасно против дубля, но требует ручного reconciliation и затрудняет диагностику конфигурации.
- В `app.py` нет единой проверки наличия `TG_BOT_TOKEN` до всех webhook-обработчиков. Поэтому корректность server-side token и webhook-поведения при его отсутствии не подтверждена; это обязательный инфраструктурный gate.
- VK confirmation secret проверяется в VK route, но обычным сравнением. Для queue/callback в team mode требуется team auth.

## 4. PostgreSQL, очередь и повторная обработка

### Что подтверждено кодом

- `enqueue_job()` проверяет platform, положительные numeric IDs и HTTPS URL с поддержанным Avito/Cian host. Повторный `external_event_key` возвращает существующий job ID через partial unique index и `ON CONFLICT`.
- `claim_next_job()` атомарно claim-ит задачу через `FOR UPDATE SKIP LOCKED`, назначает `lease_owner`/`lease_until` и увеличивает `attempts`.
- `renew_job_lease()`, `mark_job_sending()`, `complete_job()`, `fail_job()` и `retry_job()` проверяют текущего worker и состояние lease. Устаревший worker не может изменить задачу после потери lease.
- Retry parser/worker failures ограничен `max_attempts` (team API передаёт 3; верхняя граница repository — 10). Отправка не повторяется после ambiguous outcome: `sending` с истёкшим lease становится `unknown`; `unknown` требует ручного privileged reconciliation.
- Фото не сохраняются в `jobs.result` как base64 при переходе в `sending`; записывается только их количество.
- `team_events.py` применяет claim UUID к heartbeat, transition в `sending` и terminal update. Stale `sending` переводится в `unknown`; stale `processing` может быть безопасно перехвачен новым claim token. Потеря БД блокирует/обрывает действия, не выдаёт новую авторизацию.
- `001_initial_team_bot_schema.sql` содержит ожидаемые таблицы, ключи, статусы и индексы. `002_incoming_event_claim_tokens.sql` добавляет fencing token и processing lease index. `database.apply_migrations()` проверяет checksum и явно вызывается из CLI; автоматического применения при старте нет.
- `test_postgres_schema_contract.py` сравнивает schema contract с миграциями статически. Это не заменяет живую проверку миграций/индексов.

### Обнаруженные риски

1. **FAIL — нет code-level ограничения staging `DATABASE_URL`.** `database.connect()` принимает любой `postgres://` или `postgresql://` URL из окружения и передаёт его драйверу; host/database не сверяются с staging allowlist. Worker локально не подключается к БД, но Render-приложение использует произвольный серверный `DATABASE_URL`. Это не доказывает, что сейчас задан production URL, но означает, что код сам не предотвращает такую ошибку. До E2E необходимо безопасно подтвердить staging DB target и решить, нужен ли дополнительный runtime guard.
2. **FAIL — stale `processing` jobs могут увеличивать `attempts` без предела.** `claim_next_job()` перехватывает просроченную `processing` задачу без условия `attempts < max_attempts`; ограничение в `retry_job()` не применяется к таким повторным claim после падений/остановок Worker. Возможны бесконечные повторные парсинги и нагрузка. В `test_team_jobs.py` нет теста на предел таких recovery claims.
3. Реальные PostgreSQL транзакции, `SKIP LOCKED`, migration compatibility, DB outage и конкурентные claim/heartbeat в этом аудите **не запускались**. Fake-cursor unit tests подтверждают сформированный SQL/условия, но не поведение PostgreSQL.
4. При истёкшем lease `sending` задача намеренно становится `unknown`, а не возвращается в очередь. Это снижает риск дублей, но требует операционного процесса ручной сверки.

## 5. Worker и staging isolation

### PASS — локальные значения и fail-closed staging validator

`start_worker_staging.bat` задаёт `WORKER_ENVIRONMENT=staging` и `WORKER_ENV_FILE=.env.staging`. `resolve_worker_env_file()` в staging требует явный файл с именем `.env.staging`, отказывает при отсутствующем файле и запрещает fallback на `.env`. `avito_worker.py` загружает выбранный файл с `override=True`, валидирует окружение до `main()`/polling.

Выборочная проверка текущего локального `.env.staging` подтвердила:

| Настройка | Проверенный статус |
|---|---|
| Файл существует и игнорируется Git | PASS |
| `WORKER_ENVIRONMENT` | `staging` |
| `RENDER_SERVICE_URL` | `https://vk-to-telegram-test.onrender.com` |
| `ALLOW_PRODUCTION_WORKER` | `false` |
| `TEAM_BOT_QUEUE_ENABLED` | `true` |
| `TEAM_BOT_WORKER_ID` | `local-listing-worker-staging` |
| Avito profile | `D:\KiraF-Staging\AvitoChromeProfile` |
| Cian profile | `D:\KiraF-Staging\CianChromeProfile` |
| Cian CDP | `http://127.0.0.1:9224` |
| `LOCAL_SERVER_SECRET` | `SET` |
| `DATABASE_URL`, `TG_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` в локальном Worker env | `MISSING` |
| Локальная staging config validation | PASS |

Отсутствие bot token и database URL в локальном Worker env согласуется с архитектурой: Worker вызывает Render API, а DB/TG delivery выполняются server-side. Это **не подтверждает** наличие/правильность этих значений на Render.

`worker_config.validate_worker_environment()` запрещает production Render URL в staging, `ALLOW_PRODUCTION_WORKER=true`, placeholder/отсутствующий Local secret, неверный worker ID, production/shared profile, неверный Cian CDP host/port. `start_cian_chrome_staging.bat` использует отдельный профиль и loopback port 9224, отказывается стартовать при уже занятом порте.

### Ограничения изоляции

- Проверка локальной изоляции действительна для staging launcher/явного staging режима. При прямом запуске `avito_worker.py` без staging env selector код может выбрать legacy production mode и стандартный `.env`; фактическое содержимое `.env` не читалось. Production host дополнительно блокируется, если `ALLOW_PRODUCTION_WORKER` не включён, однако staging validator не заставляет все возможные способы запуска входить именно в staging mode. Для E2E использовать только `start_worker_staging.bat`.
- `WORKER_VK_ACTIONS_ENABLED` отсутствует в локальном `.env.staging` и не входит в локальную проверку Worker. В `app.py` default отключён, когда server queue включена; фактическое Render значение неизвестно. Явное `false` на staging Render остаётся обязательной проверкой.
- Локальный Worker и его profiles/CDP не запускались. Не подтверждены занятость/владелец порта, фактическое состояние Chrome profiles и наличие VPN.
- Render service URL, branch, Auto Deploy, server flags и server `DATABASE_URL` не проверялись.

## 6. Avito / Cian / Youla / VK

- **Avito:** `avito_parser_playwright.fetch_avito_page()` запускает visible persistent Chrome и ждёт страницу. CAPTCHA определяется как блокирующее состояние; код сообщает оператору решить её вручную и прекращает обработку по timeout. В проверенных фрагментах автоматического CAPTCHA solver или обхода не обнаружено. Реальный сайт/Chrome не запускались.
- **Cian:** `fetch_cian_page()` подключается к CDP, проверяет признаки challenge и готовность страницы; при challenge timeout возвращает диагностический отказ, а не пытается обходить защиту. Не обнаружено изменения fingerprint/cookies или solver; `test_cian_page_ready.py` также содержит проверки отсутствия solver/fingerprint mutation, но этот тест в текущем прогоне пропущен из-за import-time создания лог-файла.
- **Youla:** `parse_youla()` выполняет server-side HTTP GET; queue path намеренно обходится для Youla. `app.py` управляет event lease, Telegram/VK delivery и unknown state. Парсер/сайты не запускались.
- **VK:** `WORKER_VK_ACTIONS_ENABLED` управляет legacy Worker follow-up prep/database messages. Это не глобальный запрет всех VK функций. Team VK private delivery — отдельная целевая доставка. Wall publication вызывается из callback-пути `vk_workflow.handle_vk_callback()` через `_publish_draft()` → `_publish_to_vk()` → `wall.post`; автоматического wall publish из Worker не найдено. Пользователю показывается явная кнопка публикации (есть и прямой `publish_now`, и preview-then-publish сценарий). Team authorization защищает Telegram callback в team mode. Никаких VK API вызовов не было.
- **Логи:** Telegram webhook update payload не логируется согласно route/test. `_telegram_post_state()` пишет тип исключения, не полный endpoint. Тем не менее фактические Render logs/retention не проверялись; секреты не выводились. Worker logs включают listing URL/title, поэтому будущие операторы должны учитывать потенциальные персональные данные в логах.

## 7. Выполненные проверки

### Локальные unit/static tests

Запуск: `.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q` с указанными файлами:

- `tests/test_worker_config.py`
- `tests/test_worker_env_file.py`
- `tests/test_start_worker_staging_launcher.py`
- `tests/test_cian_chrome_launcher.py` (только чтение launcher scripts; Chrome не запускался)
- `tests/test_postgres_schema_contract.py`
- `tests/test_database.py`
- `tests/test_team_access.py`
- `tests/test_team_ingress.py`
- `tests/test_team_events.py`
- `tests/test_team_jobs.py`
- `tests/test_team_worker_api.py`
- `tests/test_team_delivery.py`
- `tests/test_app_team_auth.py`
- `tests/test_app_team_queue.py`
- `tests/test_team_commands_ingress.py`
- `tests/test_team_vk_adapter.py` (все HTTP-вызовы заменены mocks)
- `tests/test_worker_api.py` (все HTTP-вызовы заменены mocks)
- `tests/test_avito_queue.py`
- `tests/test_staging_schema_audit_import.py`

Результат: **230 passed, 22 subtests passed**. Внешние обращения, браузеры и DB в этих тестах не запускались; repository tests работают с fake cursor/monkeypatch, app/delivery tests — с Flask test client и подменёнными отправками.

### Синтаксис

`python -m py_compile` прошёл для 17 модулей: `app.py`, `worker_config.py`, `avito_worker.py`, `team_ingress.py`, `team_worker_api.py`, `team_jobs.py`, `team_events.py`, `database.py`, `team_access.py`, `team_vk_adapter.py`, `listing_history.py`, `vk_workflow.py`, `vk_database.py`, `avito_parser.py`, `avito_parser_playwright.py`, `cian_parser.py`, `youla_parser.py`. Bytecode cache создавался во временной папке вне checkout и удалён после проверки.

### Пропущенные тесты и проверки

- `tests/staging_postgres_integration.py`, `tests/staging_app_event_integration.py`, `tests/staging_incoming_event_fencing.py`, `tests/staging_incoming_event_heartbeat.py`: пропущены, поскольку интеграционные сценарии работают с PostgreSQL и могут выполнять записи.
- `tests/test_cian_page_ready.py`: fake Playwright/CDP; не запускался, так как импорт `avito_parser_playwright.py` создаёт `logs/avito_diagnostics.log` при импорте. Реальный Chrome в любом случае не запускался.
- Worker-import/flow тесты (`tests/test_avito_worker.py`, `tests/test_cian_team_worker_flow.py`) и parser/delivery pipeline tests, для которых в рамках этого прогона не подтверждена полная изоляция от import-time side effects, пропущены. Worker loop и parser не запускались.
- Не выполнялись live PostgreSQL/schema check, webhook smoke test, Telegram/VK API, Render/Aiven проверка, staging deployment и E2E.

## 8. Ошибки, риски и непокрытые сценарии

| Приоритет | Статус | Наблюдение | Рекомендуемое безопасное действие до E2E |
|---|---|---|---|
| Критический | FAIL + BLOCKED | Нет code-level staging allowlist для PostgreSQL URL; Render может использовать любой валидный postgres URL. Текущий target неизвестен | До включения auth/queue получить доказательство staging DB target через доверенную read-only процедуру; отдельно решить, нужен ли кодовый guard. Не присылать URL/credentials в чат |
| Высокий | FAIL | Просроченный `processing` job повторно claim-ится без лимита attempts; `retry_job(max_attempts=3)` не ограничивает recovery claims | Перед E2E решить лимит/terminal state для многократно expired processing; покрыть regression test с fake DB, затем отдельно согласовать кодовое изменение |
| Высокий | BLOCKED | Не подтверждены Render service, branch, Auto Deploy, server env, staging `DATABASE_URL`, bot token и секреты | Получить защищённые доказательства из Render Dashboard/approved read-only workflow; значения секретов не раскрывать |
| Высокий | BLOCKED | Не проверено соответствие Telegram webhook URL/secret второму staging bot | Проверять только staging bot/service в согласованной процедуре; production bot/webhook не трогать |
| Средний | FAIL / hardening | Worker `LOCAL_SERVER_SECRET` и VK callback secret сравниваются обычным равенством | Рассмотреть constant-time comparison в отдельном согласованном кодовом изменении |
| Средний | FAIL / операционный | Отсутствующий `TG_BOT_TOKEN` в team completion записывает задачу как `unknown`, хотя сеть не вызывалась | До запуска убедиться в наличии staging token; будущий fix должен различать pre-send configuration error и ambiguous send |
| Средний | BLOCKED | Нет проверки фактического `WORKER_VK_ACTIONS_ENABLED=false` на Render; локальная config этого флага не валидирует | Подтвердить именно staging server flag до queue/auth enable |
| Средний | NOT TESTED | Не проверялись graceful stop, реальный lease renewal, DB outage/reconnect и конкурентный запуск двух Worker | После статического/DB gates провести отдельную staging-only процедуру; сохранять VPN, CAPTCHA решать вручную |
| Низкий | NOT TESTED | Фактические Render log settings и содержание логов не проверялись | Проверить redaction/retention без вывода секретов перед E2E |

Worker `main()` работает в бесконечном polling loop без явного signal handler. При обычном исключении активный lease heartbeat останавливается в `finally`; graceful stop под Ctrl+C/SIGTERM в реальной среде не тестировался. После неожиданного завершения активный `processing` job может быть повторно claim-нут (см. отсутствие лимита выше).

## 9. Готовность и блокировки

### Уже готово — PASS

- Staging clone остаётся на ожидаемой ветке/HEAD; при начале этого аудита status содержал только ранее существовавшие `app.py`, `tests/test_worker_api.py` и прежний preparation report. Этот аудит не менял их.
- Локальный `.env.staging` существует, игнорируется Git, содержит ожидаемые безопасные staging URL/queue/worker/profile/CDP значения; секрет проверен только как `SET`.
- Staging validator и отдельные launchers fail-closed при ошибочном выборе URL/env file/profile/CDP.
- Выбранные unit/static тесты и py_compile прошли.
- Кодовый Telegram webhook secret guard, queue/auth gate, user allowlist и event/job idempotency присутствуют.

### Не готово — BLOCKED

- Фактический Render service/branch/Auto Deploy и server flags.
- Server `DATABASE_URL` target и соответствие актуальной PostgreSQL schema.
- Наличие staging-only `TG_BOT_TOKEN`, webhook secret и соответствие webhook.
- Подтверждение `WORKER_VK_ACTIONS_ENABLED=false`.
- Разрешение FAIL-риска неограниченного stale processing recovery.
- Проверка VPN/профилей/порта и тестовый план безопасного старта/остановки.

## 10. Чек-лист перед первым E2E

| Условие | Что и как проверить / доказательство | PASS | BLOCKED |
|---|---|---|---|
| Правильный Render service | В Dashboard сверить service identity и URL; зафиксировать имя/URL, не секреты | Только `vk-to-telegram-test` | Любая неоднозначность или `vk-to-telegram-1` |
| Правильная ветка и deploy policy | Сверить tracked branch и Auto Deploy; screenshot/запись без секретных значений | `feature/postgres-foundation`, Auto Deploy OFF | Любое несоответствие/непроверенный статус |
| Staging PostgreSQL | Доверенная read-only проверка DB identity/host/database и schema/migration ledger; секретный URL не копировать в чат | Доказано, что target — staging Aiven, schema соответствует 001/002 | Target неизвестен, совпадает с production или проверка требует write |
| Staging Telegram bot token | В Render проверить только наличие и принадлежность отдельному staging bot безопасным способом; токен не показывать | Отдельный token существует, production token отсутствует | Нет token, общий token или невозможно подтвердить |
| Telegram webhook secret | Сверить наличие server env и secret token, связанный только со staging bot; не выводить значение | Валидный secret на staging service и тот же webhook secret у staging bot | Нет/не совпадает/неизвестно |
| Webhook URL | Через согласованную read-only процедуру проверить URL staging service и правильного staging bot | URL указывает только на staging `/telegram` | Production URL, другой bot или проверка не выполнена |
| Auth и queue flags | Проверить актуальные server env names/boolean без раскрытия secrets | Включать только после прохождения DB/token/webhook gates; auth обязательна при queue | Любой flag включён до проверки зависимостей |
| `WORKER_VK_ACTIONS_ENABLED` | Проверить только staging service setting | Явно `false` | Значение отсутствует/true/неизвестно |
| Локальный Worker config | Повторить безопасную валидацию и проверить `.env.staging` ignore; secret только SET/MISSING | Уже PASS в этом аудите, конфиг не изменился | Любой mismatch |
| Chrome profiles/CDP | Перед тестом вручную сверить отдельные staging profiles и loopback 9224; не запускать production profile | Avito/Cian paths раздельны, CDP только 9224, 9223 не используется | Shared/production profile, неверный/неизвестный порт |
| VPN и CAPTCHA | До Avito/Cian теста подтвердить VPN вручную; CAPTCHA проходит только пользователь | VPN включён, ручное решение | VPN отключён или предлагается автоматический обход |
| Retry/recovery | Утвердить поведение повторного expired processing и ручной обработки `unknown` | Есть ограничение/процедура и ответственный | Неограниченный retry не принят владельцем |
| Запуск/остановка и rollback | Согласовать тестовое окно, оператора, stop trigger, остановку Worker первой, запрет production и обработку unknown jobs | План и ответственный зафиксированы | Нет плана или неясен способ безопасной остановки |
| Результат E2E | Сначала отдельное разрешённое staging-only окно; реальные сообщения/парсеры только по согласованному плану | Доказательства из staging, production не затронут | Любая потребность в production/неразрешённом внешнем действии |

## 11. Рекомендованный порядок дальнейших действий

1. Не запускать Worker и не включать queue/auth flags на основании одного этого отчёта.
2. Через разрешённый безопасный процесс подтвердить service/branch/Auto Deploy, staging DB target и схему, отдельный bot token/webhook secret и флаг VK actions. Никакие значения секретов не передавать в чат.
3. Решить риск неограниченного повторного claim expired processing jobs и конфигурационное поведение при отсутствующем `TG_BOT_TOKEN`; код в рамках этого аудита не менялся.
4. После этих gates оформить отдельное staging E2E окно, зафиксировать stop/rollback процедуру и владельца. Проверить локальный staging config непосредственно перед запуском.
5. Во время будущих Avito/Cian тестов держать VPN включённым, использовать только staging Chrome profiles/CDP 9224 и решать CAPTCHA вручную. Не публиковать VK wall post без отдельного явного действия пользователя.

### Действия, требующие отдельного согласования/участия владельца

- Любое изменение Render env, webhook, flags, deploy policy или deployment.
- Любая проверка/операция, требующая внешнего API, live PostgreSQL, миграции, записи в очередь или реальной отправки.
- Запуск Chrome, Worker loop, Avito/Cian/Youla parser и staging E2E.
- Любое исправление кода по найденным FAIL-наблюдениям.

До отдельного решения пользователя ничего из этого не выполнялось.
