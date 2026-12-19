# KiraF Staging Worker: аудит подготовки

Дата: 2026-11-30  
Ветка: `feature/postgres-foundation`

## Краткий вывод

Локальная staging-конфигурация существует, изолирована от production endpoint/profile/CDP и проходит проверку `worker_config.py`. Безопасные unit/static проверки прошли. Исправлен fail-open default VK actions: при включённой team queue действия теперь выключены, если серверная настройка явно не включает их.

Это **не подтверждение готовности к E2E**. Render Environment Variables, webhook, live deploy и соответствие Render `DATABASE_URL` staging Aiven не проверялись и не изменялись. Worker, Chrome, парсеры и реальные внешние отправки не запускались.

## 1. Архитектура staging

Поток:

1. Второй Telegram-бот отправляет update на Telegram webhook staging Render.
2. `app.py` проверяет webhook secret и, при включённом team auth, авторизует пользователя через `team_ingress.py`.
3. `enqueue_for_user()` создаёт идемпотентную запись в PostgreSQL через `team_jobs.py`; staging DB должна быть staging Aiven `defaultdb`.
4. `team_worker_api.py` обслуживает `/team-worker/claim`, lease renew, complete и fail. Claim ограничен PostgreSQL lease и worker identity.
5. Локальный `avito_worker.py`, запущенный только через `start_worker_staging.bat`, использует staging endpoint и team queue. Он выбирает Avito/Cian обработчик, затем передаёт результат в `/team-worker/complete`.
6. Render доставляет результат в исходный private chat. Youla остаётся отдельным server-side путём; публичная публикация VK автоматически не выполняется.

Разделение очередей:

- `/worker/*` и `avito_queue.py` — отдельная legacy in-memory очередь.
- `/team-worker/*` и `team_jobs.py` — отдельная PostgreSQL очередь. Staging Worker не переключается на legacy очередь при ошибке team API.

Источники архитектурного описания: [ARCHITECTURE.md](ARCHITECTURE.md), [QUEUE_WORKER.md](QUEUE_WORKER.md), [TEAM_BOT_EXPANSION_PLAN.md](TEAM_BOT_EXPANSION_PLAN.md), [описание второго staging Worker](SECOND_TELEGRAM_BOT_STAGING_WORKER_2026-11-30.md).

## 2. Проверенные модули

- Конфигурация и изоляция: `worker_config.py`, `.env.staging.example`, `start_worker_staging.bat`, `start_cian_chrome_staging.bat`.
- Worker/parser integration: `avito_worker.py`, `avito_parser_playwright.py`, `avito_queue.py`.
- Team queue и PostgreSQL: `team_worker_api.py`, `team_jobs.py`, `database.py`, `team_events.py`, `team_access.py`.
- Ingress и server safeguards: `app.py`, `team_ingress.py`.
- Тесты: worker config/env-file/launchers, legacy queue/API/routing, PostgreSQL repository/schema contracts, team worker API/delivery, team ingress/auth/queue и event leases.

Просмотрены также относящиеся к worker материалы в `docs/project-context/`, включая `RISKS_AND_TODO.md` и staging deployment checkpoint. Исторические статусы Render/Aiven в документах не рассматривались как актуальная live-проверка.

## 3. Staging isolation и конфигурация

Фактические локальные значения проверены безопасно: секреты не выводились, только их наличие.

| Проверка | Результат |
|---|---|
| `.env.staging` существует и исключён из Git | PASS |
| `WORKER_ENVIRONMENT` | `staging` |
| `WORKER_ENV_FILE` задаётся staging launcher-ом | PASS; `.env.staging` обязателен, fallback на `.env` запрещён |
| Render endpoint | `https://vk-to-telegram-test.onrender.com` |
| `ALLOW_PRODUCTION_WORKER` | `false` |
| `TEAM_BOT_QUEUE_ENABLED` | `true` |
| `TEAM_BOT_WORKER_ID` | `local-listing-worker-staging` |
| `LOCAL_SERVER_SECRET` | SET; значение не раскрывалось |
| Avito profile | `D:\KiraF-Staging\AvitoChromeProfile` |
| Cian profile | `D:\KiraF-Staging\CianChromeProfile` |
| Cian CDP | `http://127.0.0.1:9224` |
| Production CDP `9223` | Не используется валидной staging-конфигурацией |
| `validate_worker_environment()` и выбранный env file | PASS |

`worker_config.py` отвергает production URL в staging, включённый production opt-in, неправильный endpoint, неверный queue mode, placeholder/missing secret, отсутствующую/невалидную worker identity, общие/production профили и не-loopback CDP либо порт `9223`. Валидатор fail-closed до начала polling. Обычный Worker не требует локального `DATABASE_URL`; DB connection нужен серверной части Render.

Проверка локального `.env.staging` не подтверждает, что серверный Render secret совпадает с локальным.

## 4. Server-side safeguards

- `TEAM_BOT_AUTH_ENABLED` выключен по умолчанию в коде; queue не принимает team traffic без auth.
- Если auth или queue включены без корректного `TELEGRAM_WEBHOOK_SECRET`, Telegram ingress отвечает fail-closed. Заголовок проверяется constant-time сравнением; пользователь из JSON сам по себе не считается подтверждением источника.
- `LOCAL_SERVER_SECRET` защищает worker endpoints. Значения секрета в логах/отчёте не показывались.
- `team_worker_api.py` возвращает общие ошибки очереди и не пишет payload/секреты в лог; ambiguous Telegram delivery переводится в `unknown`, автоматического retry нет.
- **Исправлено в этом изменении:** при `TEAM_BOT_QUEUE_ENABLED=true` отсутствующий `WORKER_VK_ACTIONS_ENABLED` теперь означает disabled. Явное `WORKER_VK_ACTIONS_ENABLED=true` остаётся отдельным opt-in. При выключенной team queue прежний legacy default сохранён для совместимости.
- Render flags и webhook configuration не читались и не менялись. Поэтому их фактическое состояние не подтверждено; staging server-side `WORKER_VK_ACTIONS_ENABLED=false` следует задать/проверить до E2E отдельно. Никакие дополнительные флаги не включались.

## 5. Повторная обработка, leases и потеря PostgreSQL

- `team_jobs.py` использует уникальность platform/event key для дедупликации, `FOR UPDATE SKIP LOCKED` для claim и owner/expiry predicates для renew/complete/retry.
- Истёкший `sending` lease переводится в `unknown`, а не возвращается в очередь; confirmed rejection отличается от неопределённого результата.
- Worker heartbeat прекращает разрешать отправку после потери lease; соответствующие fake-DB/API tests прошли.
- `team_worker_api.py` переводит DB exceptions в общие `503` на claim/renew; complete/fail не должны начать внешнюю отправку, если DB операции до доставки не прошли. Live reconnect/availability не проверялись.
- Worker loop имеет бесконечный polling loop без явного signal-based graceful shutdown. При принудительной остановке DB lease ограничивает повторную выдачу, а неопределённая отправка должна остаться `unknown`; штатный shutdown в этой задаче не запускался и не проверялся.

## 6. Логи и секреты

- Локальный staging secret проверялся только как SET/MISSING. Ни `.env.staging`, ни значения TG/DB/Render секретов не выводились.
- Worker передаёт secret в header; код не печатает значение header или `LOCAL_SERVER_SECRET`. Staging worker пишет ID/host/URL объявления в лог — URL может содержать пользовательские данные, поэтому логи не следует публиковать без очистки.
- Team worker API не логирует exception text от Telegram delivery.
- В legacy `app.py` имеются `logger.exception()` в путях доставки; сетевое исключение потенциально может содержать URL Telegram Bot API, где используется token. Live logs не читались; безопаснее дополнительно санитизировать такие traceback до rollout. Это остаётся риском, а не утверждением о фактической утечке.

## 7. Изменения и найденные проблемы

Изменённые файлы:

- `app.py` — безопасный default для VK actions при включённой team queue.
- `tests/test_worker_api.py` — регрессионная проверка: team queue default off, legacy default сохранён, явный opt-in разрешён.
- `docs/project-context/STAGING_WORKER_PREPARATION_AUDIT_2026-11-30.md` — этот отчёт.

Других безопасных source defects, требующих изменения в рамках аудита, не выявлено. Недоступность или настройки Render/Aiven не исправлялись: это инфраструктурные действия вне разрешённого scope.

## 8. Запущенные проверки

Использован проектный `.venv` с pytest 9.2.0. Первый вызов системного Python 3.15 не стартовал: `pytest` в нём отсутствует; зависимости не устанавливались.

- Первый набор (**185 passed, 22 subtests passed**): `test_worker_config.py`, `test_worker_env_file.py`, `test_start_worker_staging_launcher.py`, `test_cian_chrome_launcher.py`, `test_avito_queue.py`, `test_worker_api.py`, `test_worker_routing.py`, `test_avito_worker.py`, `test_team_jobs.py`, `test_database.py`, `test_postgres_schema_contract.py`, `test_team_worker_api.py`, `test_team_ingress.py`, `test_app_team_auth.py`, `test_app_team_queue.py`.
- Второй набор (**32 passed**): `test_team_events.py` (fake DB/event lease and heartbeat) и `test_team_delivery.py` (mocked Telegram/VK delivery).
- Итого: **217 passed, 22 subtests passed**.
- `python -m py_compile` для `app.py`, Worker/config, PostgreSQL/team queue и parser integration модулей: **PASS**.
- Runtime import check при `TEAM_BOT_QUEUE_ENABLED=true` и отсутствии `WORKER_VK_ACTIONS_ENABLED`: **DISABLED**, PASS.
- Проверка реальной локальной staging-конфигурации валидатором: **PASS**, secret status только SET.

До запуска тестов проверены их effects: сетевые отправки в unit tests заменены mocks; queue/DB repository использует fake cursor; schema contract читает локальные SQL файлы. Реальных сетевых запросов, DB connections/записей и запуска браузера этими тестами не выполнялось.

## 9. Пропущено

- `tests/staging_postgres_integration.py`, `tests/staging_incoming_event_fencing.py`, `tests/staging_incoming_event_heartbeat.py`: не запускались. Это staging DB integration tests; они открывают соединение и выполняют записи внутри rollback-транзакций. Rollback не делает такой запуск локальным unit test.
- Тесты, способные обращаться к сайтам/запускать Chrome/парсеры, и полный test suite вслепую не запускались; для проверки изоляции они не нужны.
- Не запускались Worker loop, Chrome, Avito/Cian/Youla parser, Telegram/VK delivery, Render/Aiven smoke checks, migrations, webhook operations или deploy.

## 10. Остаточные риски и перед первым E2E

До первого теста владелец должен отдельно подтвердить:

1. Что staging Render запущен с reviewed code, имеет Auto Deploy/deploy состояние под контролем и использует именно staging Aiven `defaultdb`; production `DATABASE_URL` исключён.
2. Что в staging Render настроены только credentials второго бота и его `TELEGRAM_WEBHOOK_SECRET`; webhook относится только к нему. Production bot/webhook не менять.
3. Что `TEAM_BOT_AUTH_ENABLED`/`TEAM_BOT_QUEUE_ENABLED` включаются только в согласованном порядке после проверки DB и webhook, а `WORKER_VK_ACTIONS_ENABLED=false` задан явно.
4. Что локальный secret согласован со staging service безопасным способом; проверять/сообщать только SET/MISSING.
5. Что выбранное тестовое объявление и получатель согласованы. Запускать только `start_worker_staging.bat`; отдельный Chrome запускать только в согласованное окно через staging launcher. VPN оставить включённым, CAPTCHA решать вручную.
6. Перед E2E отдельно оценить sanitization exception logs и договориться о процедуре graceful остановки/проверки `unknown` jobs.

### Действия, требующие отдельного согласования

- Любое чтение/изменение Render Environment Variables, webhook, deploy/start command или service settings.
- Любое подключение к staging Aiven, schema/data inspection, migration или integration test.
- Любой запуск Worker, Chrome, parser, внешний Telegram/VK call или реальная обработка объявления.
- Любая VK операция, включая отправку в VK private chat; публичная публикация требует отдельного явного разрешения.
- Любое изменение production service, database, bot, webhook, token или environment.

В рамках этого аудита ни одно из перечисленных действий не выполнялось.
