# Второй Telegram-бот: подготовка staging Worker

> **Актуализация 2026-12-11:** действующая staging-инфраструктура — существующие Frankfurt Render Web Services. Локальный staging Worker на ПК выключен; не запускать до подтверждения DB/queue identity и Chrome/CDP isolation. Render Background Worker создавать не требуется. Один процесс приложения использует ровно один `TG_BOT_TOKEN` и один `TELEGRAM_WEBHOOK_SECRET`; второй бот должен быть изолирован переменными отдельного Frankfurt staging Web Service, а не совместно маршрутизироваться с production-ботом. PR #245 adds a read-only `getMe` identity probe for both Frankfurt service IDs (`srv-dc7loojm8hqs738499bg` test-FRA and `srv-dcc5cr6q1p3s738efk3g` acceptance), requiring `@KiraF_StagingBot`; it does not apply to production/Oregon. The `setWebhook` mutation path is pinned to the observed acceptance owner (`srv-dcc5cr6q1p3s738efk3g`) and test-FRA is denied; regression tests cover both directions. Fresh read-only Render logs (2026-12-11 16:44 UTC) show acceptance startup identifying the expected bot and setting its webhook to the acceptance host; test-FRA had no logs in the same observation window. Acceptance exposes legacy webhook override variable names (names only; values not read) that current PR code intentionally ignores. `STAGING_TELEGRAM_WEBHOOK_DIAGNOSTICS_ONLY=true` blocks all setter API calls. `worker_config.resolve_render_url()` now requires `TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID` to equal the acceptance service ID and the local `RENDER_SERVICE_URL` to match the static acceptance URL exactly; test-FRA/Oregon/missing/mismatched settings fail closed. `.env.staging.example` carries a placeholder; the user's local `.env` was not touched. The new server-side media executor is separate from that local parser Worker: it can run only as an opt-in daemon thread inside the existing acceptance Web Service, after bot identity and read-only `getWebhookInfo` confirms the exact acceptance webhook URL, plus staging DB/Cloud.ru preflight; `MEDIA_SYNC_EXECUTOR_ENABLED` remains OFF and no deploy/start occurred. The Free Web Service may sleep, so this is not continuous execution. Thus the local Worker API URL still requires owner confirmation. Do not change target, URL, secrets or webhook. `STAGING_TELEGRAM_WEBHOOK_SET_ON_START` remains opt-in/default-off. Исторические инструкции ниже не разрешают запуск или изменение секретов/webhook.

Дата: 2026-11-30  
Базовый main до PR: 729f5bde17b8d27520ee93a96ae25085d60df04d

Код PR #117 слит в main: 257fe128673ebaf2630f15360bd476cf0886ef56. CI #46419425803: 307 tests + 22 subtests passed; py_compile passed.

## Цель

Создать второго Telegram-бота через BotFather и подключить его к уже существующему vk-to-telegram-test с существующей staging Aiven defaultdb. Первый бот и production vk-to-telegram-1 остаются нетронутыми. Это не задача создания третьего бота или нового Render/Aiven ресурса.

## Изменения кода, вошедшие в main через PR #117

- worker_config.py: явный выбор env file; staging mode fail-closed; точная проверка Render test URL, queue flag, worker secret/ID, профилей и loopback Cian CDP.
- avito_worker.py: при заданном WORKER_ENV_FILE загружает только выбранный файл с override=True; staging launcher устанавливает этот путь до старта Python. Если файла нет — запуск прекращается.
- avito_parser_playwright.py: Avito Chrome profile и Cian CDP URL стали configurable, production defaults прежние.
- start_worker_staging.bat: отдельный staging launcher, не меняющий start_worker.bat.
- start_cian_chrome_staging.bat: отдельный Cian Chrome profile и CDP 127.0.0.1:9224; production launcher/9223 остаются неизменными.
- .env.staging.example: только пример, без реального секрета. Реальный .env.staging добавлен в .gitignore.

## Обязательные staging значения (локально)

| Переменная | Требование |
|---|---|
| WORKER_ENVIRONMENT | staging |
| WORKER_ENV_FILE | задаётся launcher как .env.staging |
| RENDER_SERVICE_URL | Frankfurt: https://vk-to-telegram-test-fra.onrender.com; Oregon legacy: https://vk-to-telegram-test.onrender.com only when Oregon owns the webhook/queue |
| LOCAL_SERVER_SECRET | отдельный staging secret, совпадает с test Render |
| TEAM_BOT_QUEUE_ENABLED | true |
| TEAM_BOT_WORKER_ID | отдельный идентификатор |
| AVITO_CHROME_USER_DATA_DIR | D:\KiraF-Staging\AvitoChromeProfile |
| CIAN_CHROME_USER_DATA_DIR | D:\KiraF-Staging\CianChromeProfile |
| CIAN_CDP_URL | http://127.0.0.1:9224 |

TG_BOT_TOKEN локальному Worker не требуется. Он нужен только серверному процессу для отправки сообщений от имени соответствующего бота.

## Защита внешних эффектов

- На staging Render перед тестами установить WORKER_VK_ACTIONS_ENABLED=false.
- TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED включать только после проверки staging DB, webhook secret и второго bot token.
- Не выполнять реальные парсеры/Worker/Chrome до отдельного E2E окна; для Avito/Cian VPN должен оставаться включён.
- Youla остаётся server-side Render path.
- VK wall post не публиковать без отдельного подтверждения.

## Фактическое состояние инфраструктуры на дату документа (кодовая подготовка PR #117 уже в main)

- main SHA: 729f5bde17b8d27520ee93a96ae25085d60df04d.
- vk-to-telegram-test: branch feature/postgres-foundation, Auto Deploy OFF, live deploy d06ef5e822c1b8a4b915c64fde4c42b93812cd17. PR #119 синхронизировал branch с main; compare показывает ahead 1 / behind 0, changed files 0 (дополнительный merge commit 2f83177f9328c0c35cf3aa9a585e15a11ce4f434).
- vk-to-telegram-1: branch main, Auto Deploy OFF; не изменяется.
- Staging Aiven schema audit #44650719051 и integration run #44645933286 прошли в GitHub Actions, но не подтверждают, что Render test service использует staging Aiven.
- Render connector не предоставил безопасную проверку наличия env keys без чтения секретных значений; DATABASE_URL target и наличие production bot token в test service пока не подтверждены.

## Действия, которые потребуют владельца

1. Создать второго бота в BotFather и получить token. Не отправлять token обычным сообщением в чат.
2. Если потребуется, самостоятельно добавить TG_BOT_TOKEN и TELEGRAM_WEBHOOK_SECRET в staging Render Dashboard, либо согласовать безопасный способ их передачи.
3. На Windows создать .env.staging из примера и заполнить staging LOCAL_SERVER_SECRET, совпадающий с test Render.
4. После подготовки к запуску включить staging Cian Chrome launcher, затем Worker только в согласованном тестовом окне.

## Стоп-условия

Не переключать production bot/webhook/secrets; не запускать deploy, webhook mutation, migrations, live Worker/parsers, VK publication или queue/auth flags до проверки staging target и согласованного E2E.


## Контрольная точка 2026-11-30 — второй бот создан, staging branch синхронизирована

- Пользователь создал второго Telegram-бота через BotFather: @KiraF_StagingBot. Токен сохранён пользователем вне чата; значение не запрашивалось и не раскрывалось.
- PR #122 синхронизации main → feature/postgres-foundation слит, merge commit 8baa99e7517790e6010f196e4a90abe54018c14b. Сравнение main → feature после merge: ahead 2 / behind 0 / changed files 0; два дополнительных commit в feature сохраняют историю merge и staging checkpoint. Дерево файлов совпадает с main.
- Render vk-to-telegram-test по-прежнему отслеживает feature/postgres-foundation, Auto Deploy OFF. Последний live deploy остаётся d06ef5e822c1b8a4b915c64fde4c42b93812cd17 от 2026-11-19; PR #122 не запускал deploy.
- Пользователь подтвердил, что в staging Render Environment есть только DATABASE_URL. Значение не читалось; соответствие staging Aiven defaultdb не подтверждено. Также не проводилась проверка наличия/отсутствия иных credentials средствами Render API.
- TG_BOT_TOKEN, TELEGRAM_WEBHOOK_SECRET, LOCAL_SERVER_SECRET и flags в Render не добавлялись; webhook не устанавливался; Aiven и production не менялись; Worker, Chrome и парсеры не запускались.
- Кодовые требования: staging Render должен иметь отдельный TG_BOT_TOKEN и TELEGRAM_WEBHOOK_SECRET; WORKER_VK_ACTIONS_ENABLED=false; TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED включать только после подтверждения DB target и полного preflight. Локальный .env.staging требует отдельный LOCAL_SERVER_SECRET, TEAM_BOT_QUEUE_ENABLED=true, WORKER_ENVIRONMENT=staging и отдельные Chrome profiles; TG_BOT_TOKEN локальному Worker не нужен.
- Следующий стоп-гейт: безопасно подтвердить DATABASE_URL target и отсутствие production credentials на test service, затем настроить только staging secrets, установить webhook только второго бота и выполнить read-only smoke test. Если для секретов нужен пользовательский ввод, просить только одно минимальное действие в Render Dashboard; никогда не просить присылать токен в чат.
