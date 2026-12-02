# Реестр staging-диагностик и временных артефактов

Назначение: единая точка учёта проверок, тестовых изменений, диагностических файлов и временной инфраструктуры. Перед любой уборкой сначала читать этот файл, затем сверять фактическое состояние GitHub, Render и тестов. Не удалять ничего только потому, что оно выглядит временным.

Последнее обновление: 2026-12-02
Рабочая ветка: `feature/postgres-foundation`

## Правила учёта и уборки

1. Любую новую диагностику, тестовый endpoint, скрипт, временную таблицу, Redis-ключ, Render-сервис или эксперимент сразу заносить сюда.
2. Для каждой записи фиксировать: зачем создано, где находится, какие данные затрагивает, как проверить, статус, критерий удаления и что будет потеряно.
3. Разделять **постоянные регрессионные тесты** и **одноразовые эксперименты**. Постоянные тесты не удалять при обычной уборке.
4. Ничего не удалять до проверки ссылок из кода, CI, документации и staging-конфигурации.
5. Сначала составить список кандидатов на удаление и показать пользователю; удаление — отдельный согласованный этап.
6. Не записывать сюда секреты, токены, пароли, полные connection strings или значения переменных окружения.

## Staging-контуры — актуальные

| Контур | Render service ID | Назначение | Автодеплой |
|---|---|---|---|
| Oregon | `srv-dbv15mgm7kps739u5lh0` | основной staging | выключен |
| Frankfurt | `srv-dc7loojm8hqs738499bg` | региональный эксперимент | выключен |
| Production | `srv-d90ja4btqb8s73ft58a0` | рабочий сервис | **не трогать** |

Frankfurt использует staging PostgreSQL Aiven и общий Oregon Redis. Текущий тестовый контур — Frankfurt. Oregon в рамках текущего эксперимента не трогать. Production не трогать. Одновременно не запускать два poller/receiver с одним bot token.

## Активные проверки и изменения

### DEP-001 — startup-проверка PostgreSQL и Redis на staging

- **Код:** `app.py`, функция `_start_staging_dependency_probe()`.
- **Триггер:** один раз при старте приложения; только если `resolve_database_environment()` определяет среду как staging.
- **PostgreSQL:** вызывает `database.check_connection()`, выполняет только `SELECT 1`.
- **Redis:** при включённом `LISTING_UI_REDIS_ENABLED` вызывает `PING`; если отключён — пишет `redis=disabled`.
- **Логи:** `STAGING_DEPENDENCY_PROBE`; только статус, тип исключения и длительность. Секреты и адреса не выводятся.
- **Побочные эффекты:** не меняет данные; Redis PING не создаёт ключей.
- **Критерий успеха:** отдельные записи `postgres=ok` и `redis=ok` в логах Frankfurt после deploy.
- **Статус:** добавлено в код; ожидает CI и ручного deploy на Frankfurt.
- **Удаление:** не удалять до подтверждения обеих зависимостей и решения, нужна ли эта безопасная startup-диагностика постоянно. Если оставить — это эксплуатационная диагностика, не мусор.

### DEP-002 — распознавание Frankfurt как staging

- **Код:** `worker_config.py`, `resolve_database_environment()`.
- **Причина:** Frankfurt service ID ранее отсутствовал в allowlist. При обращении к БД приложение могло отказать с `Unknown Render service identity`; startup-probe не смог бы честно проверить PostgreSQL.
- **Изменение:** Frankfurt service ID `srv-dc7loojm8hqs738499bg` добавлен к разрешённым staging service IDs. Staging URL guard PostgreSQL остаётся прежним; проверка целевого Aiven host/port/db/SSL не ослабляется.
- **Тест:** `tests/test_worker_config.py::test_confirmed_render_service_ids_resolve_environment` расширен на оба staging ID.
- **Статус:** изменение подготовлено в текущей ветке; ожидает CI и deploy.
- **Удаление:** не удалять, пока Frankfurt staging существует. Если сервис будет удалён, сначала сверить, нет ли нового назначения этому ID.

### DEP-003 — Telegram webhook startup probe

- **Код:** `app.py`, `_start_staging_telegram_webhook_probe()`.
- **Назначение:** read-only вызов Telegram `getWebhookInfo`.
- **Важно:** не переключает webhook и не вызывает `setWebhook`.
- **Лог:** `STAGING_TELEGRAM_WEBHOOK_INFO`.
- **Статус:** существующая read-only диагностика. До выполнения PR #130 она показывала Oregon; после переключения использовать только свежий лог Frankfurt для подтверждения.
- **Удаление:** только после проверки, что на неё больше не опираются при диагностике webhook.

### DEP-004 — идемпотентное редактирование Telegram control message

- **Код:** `telegram_listing_callbacks.py`, `_edit_control_message()`.
- **Причина:** Telegram отвечает HTTP/API 400 `message is not modified`, когда текст и клавиатура уже совпадают. Это не ошибка состояния и не потеря данных.
- **Поведение:** только этот точный класс ответа (HTTP 400, API 400, описание начинается с `Bad Request: message is not modified:`) считается успешным no-op; остальные ошибки продолжают подниматься.
- **Лог:** `TELEGRAM_CONTROL_EDIT_NOOP` и `TELEGRAM_CONTROL_EDIT_RETURN noop=True`.
- **Тесты:** проверка no-op и отдельная проверка, что прочие Telegram 400 не подавляются.
- **Статус:** подготовлено в отдельной ветке; ожидает CI и staging-проверки.
- **Удаление:** постоянная защита идемпотентности; не удалять без замены эквивалентным тестом.

## Постоянные тесты — не считать мусором

| Файл | Назначение | Статус |
|---|---|---|
| `tests/test_worker_config.py` | защита staging/production контуров и URL-ограничений БД | постоянный регрессионный тест |
| `tests/test_listing_ui_state.py` | Redis-кеш Telegram-навигации | постоянный регрессионный тест |
| `tests/test_database.py` | поведение PostgreSQL-подключения | постоянный регрессионный тест |

Новые тесты добавлять в существующие тематические файлы, если они относятся к уже имеющемуся модулю. Не плодить одноразовые `test_temp_*.py`.

## Временные эксперименты и внешние ресурсы

### EXP-001 — Frankfurt staging service

- **Ресурс:** Render `vk-to-telegram-test-fra`, ID `srv-dc7loojm8hqs738499bg`.
- **Назначение:** проверить поведение приложения ближе к Aiven PostgreSQL в Европе.
- **Redis:** использует общий Oregon Key Value; Redis-запросы из Frankfurt идут между регионами.
- **Webhook:** пока не переключён; фактически указывает на Oregon.
- **Статус:** эксперимент активен, deploy Live на commit `0630ed0...` до добавления текущих изменений.
- **Критерий завершения:** сравнить задержки PostgreSQL/Redis и Telegram, решить — сохранять Frankfurt или удалять.
- **Удаление:** только после фиксации итогов сравнения и проверки, что сервис больше не нужен. Перед удалением проверить webhook и отсутствие активных receiver/poller.

### EXP-002 — общий Oregon Redis для staging

- **Ресурс:** Render Key Value ID `red-dc7lfmijnfac73d7pebg`.
- **Назначение:** кеш Telegram listing navigation.
- **Используется:** Oregon и Frankfurt staging.
- **Статус:** активный ресурс, не мусор.
- **Удаление:** только после отключения всех потребителей и проверки, что Redis не используется другими staging-сервисами.

## Как проводить будущую уборку

Перед удалением любого кандидата:

- [ ] найти все ссылки на имя/путь/ID в коде и документации;
- [ ] проверить импорты, тесты, workflow и Render service configuration;
- [ ] установить, является ли объект постоянным тестом или одноразовым экспериментом;
- [ ] проверить, не хранит ли он единственную копию полезных результатов;
- [ ] записать сюда решение: оставить / архивировать / удалить, дату и причину;
- [ ] получить отдельное подтверждение пользователя на фактическое удаление.

**Запрещено:** массово удалять файлы по маске, удалять неизвестные Redis-ключи, удалять staging-ресурсы или диагностические записи без инвентаризации.


## DEP-005 — управляемое переключение Telegram webhook на Frankfurt (PR #130)

- **Код:** `app.py`, `_configure_frankfurt_staging_telegram_webhook()`.
- **Цель:** перевести только тестовый бот `@KiraF_StagingBot` с Oregon на Frankfurt.
- **Точный guard:** Render service ID должен быть `srv-dc7loojm8hqs738499bg`; требуется явный startup-флаг `STAGING_TELEGRAM_WEBHOOK_SET_ON_START=true`, включённые team auth/queue, валидные настройки и совпадение Telegram getMe username.
- **Webhook URL:** `https://vk-to-telegram-test-fra.onrender.com/telegram`; `drop_pending_updates=false`; после установки выполняется getWebhookInfo.
- **PR/commit:** [PR #130](https://github.com/KiraFox777/vk-to-telegram/pull/130), squash commit `f2c12f7349c6e0d8b30860f5659be3ca1e5cfb18`; CI прошёл.
- **Тесты:** `tests/test_app_team_auth.py` — success path, отказ на чужом Render service ID, отказ при неожиданной личности бота. Это постоянные regression tests, не временный мусор.
- **Текущий статус:** Render env update включил флаг только на Frankfurt и инициировал deploy `dep-dc7mrtmi0phs73dk07qg`. Последние доступные логи показывали build_in_progress; setup success и фактический host webhook ещё не подтверждены.
- **Обязательное завершение:** после подтверждения success и host Frankfurt выключить флаг (false/удалить), дождаться следующего Frankfurt deploy/restart и проверить, что webhook остаётся Frankfurt. Не оставлять флаг true.
- **Безопасность:** никогда не читать/логировать значения bot token или webhook secret. Oregon и production не изменять.
- **Удаление:** не удалять helper или тесты до завершения миграции и отдельного решения; затем оценить, оставить ли helper как защищённый ops механизм или удалить его вместе с соответствующими тестами.

## Реестр тестов и cleanup-кандидатов

- На ветке `feature/postgres-foundation` в `tests/` присутствует набор unit/regression и staging integration tests. Файлы `staging_*.py` — не автоматически мусор: они проверяют fencing, heartbeat, app event integration и PostgreSQL integration.
- `tests/test_app_team_auth.py` содержит как существующие проверки team auth, так и новые тесты защищённой webhook-настройки из PR #130.
- Текущий cleanup status: **ничего не удалено; кандидаты на удаление ещё не утверждены**.
- Перед уборкой инвентаризировать все тестовые файлы, workflow references, imports, fixtures, env usage и связи с staging. Отдельно помечать: `keep/regression`, `keep/integration`, `temporary/needs-review`, `candidate/remove-after-proof`.
- Запрещено удалять тесты/артефакты пакетно, по имени или только из-за того, что они выглядят временными. Сначала список кандидатов и риски, затем отдельное согласование удаления.
