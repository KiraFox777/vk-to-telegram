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
| Frankfurt (test) | `srv-dc7loojm8hqs738499bg` | текущий тестовый staging | выключен |
| Frankfurt (acceptance) | `srv-dcc5cr6q1p3s738efk3g` | acceptance staging | выключен |
| Production | `srv-d90ja4btqb8s73ft58a0` | рабочий сервис | **не трогать** |

Oregon staging (`srv-dbv15mgm7kps739u5lh0`, `vk-to-telegram-test.onrender.com`) удалён из активной конфигурации (worker_config.py, тесты, документация). Исторические записи ниже сохранены для аудита. Текущий тестовый контур — Frankfurt test. Production не трогать. Одновременно не запускать два poller/receiver с одним bot token.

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


## Актуализация 02.12.2026 — PR ledger #126–#132 и webhook Frankfurt

> Эта запись исправляет устаревшие статусы в исторических разделах выше. Историю не удалять; при конфликте приоритет у этой актуализации и свежей проверки Render/GitHub.

### Обязательная документационная дисциплина для каждого PR

Каждый PR обязан обновлять `PROJECT_CONTEXT_V1.md` и этот реестр, когда меняются staging, диагностика, интеграции, поведение, тесты или cleanup. В самом PR добавить ссылки в секцию **Documentation updated**. Фиксировать отдельно: PR/merge SHA, CI checks, тесты и непроверенное, целевой сервис, Render deploy ID/commit/status, runtime evidence, rollback и следующий шаг. PR merged не означает deployed; deploy Live не означает E2E verified. Не закрывать работу без актуализации документации.

### История PR #126–#132

| PR | Содержание | Зафиксированный результат |
|---|---|---|
| [#126](https://github.com/KiraFox777/vk-to-telegram/pull/126) | Оптимизация callback auth: атомарный SQL claim с проверкой identity/owner, active user, draft TTL, chat/message ID, dedupe; auth LRU TTL 5 сек. | Слит ранее; точные SHA и CI детали в текущей записи не подтверждены. Не придумывать. |
| [#127](https://github.com/KiraFox777/vk-to-telegram/pull/127) | Redis cache для простых navigation actions с PostgreSQL fallback; PostgreSQL остаётся source of truth. | Слит ранее. Oregon fast path измерен ~212–348 мс; первый DB fallback/warm-up ~1845 мс. Активный edit field намеренно не кешируется. |
| [#128](https://github.com/KiraFox777/vk-to-telegram/pull/128) | Точный Telegram 400 `message is not modified` обрабатывается как идемпотентный no-op. | Слит ранее, CI прошёл, ранее развёрнут в Oregon. Другие 400 не подавлять. |
| [#129](https://github.com/KiraFox777/vk-to-telegram/pull/129) | Диагностика latency редактора: `LISTING_FIELD_LOOKUP`, `LISTING_FIELD_SAVE`, `LISTING_FIELD_MESSAGE`. | Merge SHA `1133dece7fe1812aaeac289dcbabb841ddac76de`; ранее вручную deployed на Frankfurt. |
| [#130](https://github.com/KiraFox777/vk-to-telegram/pull/130) | Guarded webhook setup только для Frankfurt и `@KiraF_StagingBot`; getMe, setWebhook, getWebhookInfo; не удаляет pending updates. | Merge SHA из истории `f2c12f7349c6e0d8b30860f5659be3ca1e5cfb18`. Первый deploy `dep-dc7mrtmi0phs73dk07qg` завис и был отменён. Последующий лог 01:26:15 UTC подтвердил setup success + getWebhookInfo host Frankfurt. |
| [#131](https://github.com/KiraFox777/vk-to-telegram/pull/131) | Документация webhook rollout и cleanup inventory. | Merge SHA `3118ae376e430e79e7d2850d39fcfd0c2e976bde`. |
| [#132](https://github.com/KiraFox777/vk-to-telegram/pull/132) | Recovery revert helper из `app.py` и тестов к состоянию PR #129; сохраняет docs. | Merge SHA `15068928637d9bef7e267006a2c3910be5b49056`; CI 3/3 success. Deploy `dep-dc7n57m8bjmc7385eup0` был Live, но позже deactivated. Текущая ветка `feature/postgres-foundation` и последующие Render deploys снова содержат PR #130 helper (commit `38d27fb1cf86f7e5a18f80dfba2dbff126128388`). Не считать revert активным без выяснения branch ancestry. |

### DEP-005 — webhook Frankfurt: статус обновлён

- Целевой bot: `@KiraF_StagingBot`; целевой URL: `https://vk-to-telegram-test-fra.onrender.com/telegram`.
- Render Frankfurt services: `srv-dc7loojm8hqs738499bg` (test), `srv-dcc5cr6q1p3s738efk3g` (acceptance); production `srv-d90ja4btqb8s73ft58a0` не трогать. Oregon staging (`srv-dbv15mgm7kps739u5lh0`) удалён из активной конфигурации.
- Подтверждение фактического переключения: лог Frankfurt `STAGING_TELEGRAM_WEBHOOK_SETUP success` в 01:26:15 UTC; следующий `STAGING_TELEGRAM_WEBHOOK_INFO` показал host `vk-to-telegram-test-fra.onrender.com`, path `/telegram`, pending=0, last_error_message=[none].
- Первый PR #130 deploy `dep-dc7mrtmi0phs73dk07qg` был отменён после зависания до app startup; это не был успешный rollout.
- Recovery deploy PR #132 `dep-dc7n57m8bjmc7385eup0` на commit `15068928...` завершился Live, затем был deactivated более поздним deploy.
- Render service branch: `feature/postgres-foundation`, Auto Deploy OFF. Ветка GitHub и фактический deploy сейчас содержат helper из PR #130, commit `38d27fb1cf86f7e5a18f80dfba2dbff126128388`; это расходится с ожидаемым результатом PR #132. Выяснить историю ветки read-only, не делать force-push/reset.
- Изменение Frankfurt env var `STAGING_TELEGRAM_WEBHOOK_SET_ON_START` на false было отправлено через Render; Render принял изменение и инициировал deploy `dep-dc7n7pt1lr6c73bmri2g`. Последняя проверка: `update_in_progress`. До Live и проверки логов считать применение false **не подтверждённым**. Не инициировать новый deploy/env update поверх него.
- Следующее действие: дождаться deploy `dep-dc7n7pt1lr6c73bmri2g`, проверить startup logs (setup helper не должен повторно вызывать setWebhook), проверить getWebhookInfo остаётся Frankfurt. После этого пользовательский E2E update через бота и проверка `TELEGRAM_UPDATE_RECEIVED` + latency markers в Frankfurt.
- Значения токенов, секретов и env vars не читать и не выводить. В документах фиксировать только имена переменных и безопасные статусы.

### Состояние cleanup

- PR #130 tests в `tests/test_app_team_auth.py` — постоянные regression tests, не мусор; если helper будет удалён окончательно, пересмотреть тесты вместе с кодом и оставить эквивалентную проверку безопасного поведения.
- Ничего не удалено. Ни тесты, ни ресурсы, ни env vars не удалять в рамках этой актуализации.
- Старые EXP-001 / DEP-003 и DEP-005 выше содержат исторические формулировки «webhook пока не переключён» и «ожидает deploy». Считать их историей, а не текущим статусом.


### DEP-005 runtime follow-up — 02.12.2026 01:28 UTC
- Deploy `dep-dc7n7pt1lr6c73bmri2g` теперь **Live** на commit `38d27fb1cf86f7e5a18f80dfba2dbff126128388`.
- После рестарта startup `STAGING_TELEGRAM_WEBHOOK_INFO` снова подтвердил Frankfurt URL, path `/telegram`, pending=0, last_error_message=[none]. В startup logs этого рестарта нет записи `STAGING_TELEGRAM_WEBHOOK_SETUP success`; повторный setWebhook не подтверждён.
- `STAGING_DEPENDENCY_PROBE postgres=ok` (1514 ms) и `redis=ok` (1299 ms).
- При остановке предыдущего процесса присутствовал `PythonFinalizationError: cannot join thread at interpreter shutdown` из psycopg pool destructor. Зафиксировать как shutdown warning; root cause старого deploy hang не установлен.
- Осталось: провести пользовательский E2E тест входящего update и проверить `TELEGRAM_UPDATE_RECEIVED` / `LISTING_FIELD_LOOKUP/SAVE/MESSAGE` на Frankfurt.


## PROMOTION-001 — обязательный staging → production runbook (02.12.2026)

- **Статус:** обязательный контрольный процесс; production rollout не начат и не разрешён.
- **Документ истины:** `PROJECT_CONTEXT_V1.md`, раздел 49.
- **Назначение:** переносить только конкретные проверенные PR/commits из Frankfurt staging, а не всю тестовую ветку автоматически.
- **Обязательные проверки:** staging E2E Telegram/editor/PostgreSQL/queue/worker/photos; migration/schema diff; отдельный production PostgreSQL и Redis/Valkey; Render env-name parity без чтения секретных значений; отдельные Telegram bot credentials/webhook; VK external side effects; локальный Worker/Chrome profile isolation; backup, rollback, single receiver.
- **Production guard:** service `srv-d90ja4btqb8s73ft58a0` не трогать без отдельного явного подтверждения точного rollout scope. Не менять production env, deploy, schema, webhook, bot, VK публикации или worker.
- **Staging guard:** Frankfurt `srv-dc7loojm8hqs738499bg` (test) и `srv-dcc5cr6q1p3s738efk3g` (acceptance) — текущие тестовые контуры; Oregon `srv-dbv15mgm7kps739u5lh0` удалён из активной конфигурации. Auto Deploy OFF на всех; ручные deploy only.
- **Rollback:** до production rollout документировать previous commit/deploy, schema backward compatibility, backup/restore, webhook receiver ownership и external side effects.
- **Критерий завершения:** каждый gate в разделе 49 отмечен, либо пользователь отдельно согласовал исключение; после каждого действия подтверждены deploy/runtime/E2E и оба документа обновлены.

## GIT-001 — PR #132 recovery и повторное добавление webhook helper (02.12.2026)

- **PR #132:** merged commit `15068928637d9bef7e267006a2c3910be5b49056`; он удалил startup helper и три связанных теста из кода.
- **Повторное добавление:** commit `38d27fb1cf86f7e5a18f80dfba2dbff126128388`, создан 01:25:17Z, прямой потомок #132 merge, повторно добавил тот же helper и тесты. GitHub связывает этот commit с открытым umbrella PR #124; текущий base branch head на момент проверки — `f3b24de0db8e32b12ad63fdf3571f91e078dc372`, parent `38d27fb...`.
- **Render Frankfurt:** текущий service branch `feature/postgres-foundation`, Auto Deploy OFF; deploy `dep-dc7n7pt1lr6c73bmri2g` Live на `38d27fb...`. Предыдущий recovery deploy `dep-dc7n57m8bjmc7385eup0` на `1506892...` deactivated.
- **Интерпретация:** Render исполнял текущий commit ветки; это не подтверждение того, что Render проигнорировал revert. Почему helper повторно добавлен отдельным commit — не установлено. Никаких reset/force-push.
- **Следующий шаг:** проверить PR #124 head/base и diff до следующих code changes. Пока Frankfurt стабилен, не запускать новый deploy ради этой проверки.
- **Production/Oregon:** не затронуты и не должны затрагиваться в этом расследовании.

## LATENCY-001 — редактор Frankfurt: задержка устранена по пользовательской проверке (02.12.2026)

- Пользовательский результат: пользователь сообщил «работает отлично сейчас» и подтвердил, что задержка больше не мешает работе. Статус: пользовательская проверка успешна на Frankfurt staging.
- Не переутверждать причину: нет доказательства, что эффект вызван одной конкретной оптимизацией; не приписывать результат Redis/PostgreSQL без отдельного сравнения.
- Серверные данные bulk run: 12 LISTING_FIELD_LOOKUP outcome=found; 12 LISTING_FIELD_SAVE outcome=saved; lookup 28–50 ms; save преимущественно 35–36 ms, один 44 ms; ERROR-level logs за запрошенный интервал отсутствовали.
- UI: повторно открытая карточка/редактор показала ранее сохранённые значения; это визуальная проверка. Отдельный свежий DB-read marker на момент reopen не выделен. Переходы «Назад» из редактора к меню и затем к карточке визуально подтверждены.
- Ограничения: логи не содержат имён полей, поэтому 12 save не доказывают покрытие всех 11 полей. «Добавить объект» не подключён. Не нажимать VK «Опубликовать» без отдельного подтверждения.
- Остаток E2E: повторные действия/idempotency, полный photo/album E2E на Frankfurt, очередь/Worker, migration/schema parity, production dependency/env parity, backup/rollback. См. PROJECT_CONTEXT_V1.md, разделы 49–50.
- Среда: только Frankfurt srv-dc7loojm8hqs738499bg; production srv-d90ja4btqb8s73ft58a0 не затрагивались. Oregon staging (srv-dbv15mgm7kps739u5lh0) удалён из активной конфигурации. Auto Deploy OFF; в рамках пользовательской проверки deploy/env/webhook/database/Redis не менялись.
- Следующий шаг: продолжать staging E2E по уже подключённым функциям, затем закрыть production promotion gates. До следующих code PR read-only проверить PR #124 head/base/diff. Не merge/force-push/reset.

### Очередность оставшихся проверок
1. Повторные Telegram actions и idempotency.
2. Полный путь фото/альбома на Frankfurt.
3. Очередь и локальный Worker с изолированным staging Chrome profile.
4. Migration/schema diff и раздельность production dependencies.
5. Backup/restore и rollback plan.
6. Точный список проверенных PR/commit SHA для отдельного production change set; production — только после отдельного явного подтверждения.


## REDIS-001 — Frankfurt → Oregon Redis: timeout diagnosis (02.12.2026)

- **Frankfurt app:** `srv-dc7loojm8hqs738499bg`, region Frankfurt, Free, one instance, Auto Deploy OFF.
- **Redis:** `kiraf-staging-session-cache`, `red-dc7lfmijnfac73d7pebg`, Oregon, Free, status available, Redis 8.1.10. Shared staging resource; do not delete or repurpose without consumer inventory.
- **Code:** `listing_ui_state.py` uses connect/socket timeout 0.35 s and max_connections 32. `refresh_listing_ui_session` performs sequential GET + SET; warm performs SET; callback claim is one Lua EVAL. PostgreSQL remains source of truth and fallback.
- **Logs:** successful callback Redis claims at 01:50:52–01:51:53 UTC mostly 155–157 ms, one 310 ms. Warm timeout at 01:53:58 UTC. Refresh timeouts at 01:54:04, 01:54:08, 01:54:21, 01:54:25, 01:54:30, 01:56:47, 01:56:50 UTC.
- **Metrics:** sampled Redis CPU approx 0.0013–0.0023 units, memory approx 3.6–9.5 MB, 1–2 active connections. No evidence of resource saturation in sampled metrics. Redis resource logs returned no events for the queried interval.
- **Assessment:** cross-region network + 350 ms timeout is a plausible contributor, not a proven root cause. Redis health/status is available; metrics do not indicate CPU/memory/connection pressure. Existing unit tests use FakeRedis and do not exercise real network timeout behavior.
- **Safety:** read-only investigation only. No Redis keys or env values read; no configuration, deploy, webhook, DB, Worker, VK, Telegram, Oregon or production changes.
- **Next:** preserve PostgreSQL fallback. Compare Frankfurt-local Redis vs disabling cross-region cache for Frankfurt (DB fallback). Resource creation, env update and deploy require separate approval. Validate with p50/p95 latency, timeout count and callback timing before calling it fixed.


## REDIS-002 — Frankfurt-only Redis bypass / PostgreSQL fallback validation pending (02.12.2026)

- Set `LISTING_UI_REDIS_ENABLED=false` on Frankfurt staging only (`srv-dc7loojm8hqs738499bg`). This bypasses optional Redis cache and uses existing PostgreSQL fallback/source-of-truth path.
- Frankfurt-local free Key Value creation was rejected by Render because workspace has maximum one free Key Value instance (currently Oregon). No paid resource/upgrade was made.
- Deploys `dep-dc7ns095efls73958410` and `dep-dc7ns17udhic73ddg5s0` both reached Live on code commit `a898d3fdaf035ab69500eb16f8188e2456c98e6`; Auto Deploy remains OFF. Second deploy was an unintended duplicate and completed.
- Runtime evidence: PostgreSQL dependency probe OK (1634 ms); Redis explicitly disabled; Telegram webhook probe still points to Frankfurt `/telegram`, pending=0, no last error.
- This remains a temporary containment/diagnostic change, not proof of the Redis root cause. Live Frankfurt E2E on 2026-12-02 verified edit/back/edit navigation, field lookup (129 ms), field save (136 ms), and Telegram control edits HTTP 200 with Redis disabled. Callback DB claims: 486.7 ms first edit, then 124.3/79.6/92.0 ms. Photo operations, repeat/idempotency, Youla-after-bypass, broader p95 and Worker/Avito E2E remain pending.
- First old process shutdown logged psycopg pool deallocator `PythonFinalizationError: cannot join thread at interpreter shutdown`; investigate separately.
- No production/Oregon change, no Redis keys read, no paid resources, no database migrations, no Worker/VK side effects.
- Added unit coverage in PR #141: with Redis disabled, navigation callback falls back to PostgreSQL authorization and renders the editor. Live Telegram/editor E2E remains pending.



## DBPOOL-001 — Explicit psycopg pool shutdown cleanup (02.12.2026)

- **Evidence:** Frankfurt deploys logged `PythonFinalizationError: cannot join thread at interpreter shutdown` from `psycopg_pool.ConnectionPool.__del__` during Gunicorn worker/master shutdown.
- **Fix:** PR #138 merged squash, merge commit `819529d98f86baaf04433ecec65a392c9e88dfd6`. Adds idempotent explicit close/reset and `atexit.register`, with tests for successful close and contained close failure.
- **CI:** Python tests run #1670 — success; Listing UI cache tests run #15 — success.
- **Runtime:** Frankfurt deploy `dep-dc7nvgek1f9s73aml240` Live on code commit `819529d...`; subsequent deploy `dep-dc7o02t9fdbs73bpr7k0` Live on `f9cd071...`. During shutdown of the preceding process, `STAGING_DB_POOL_CLOSED` was logged; no destructor warning appeared in that shutdown interval.
- **Conclusion:** explicit pool cleanup is runtime-verified on Frankfurt staging. No production/Oregon action.


## WORKER-001 — Staging Worker endpoint must match the webhook queue (02.12.2026)

- Frankfurt staging webhook is hosted on `srv-dc7loojm8hqs738499bg`; the previous local Worker guard accepted only Oregon URL `https://vk-to-telegram-test.onrender.com`.
- This created a potential queue split: Frankfurt webhook enqueues into Frankfurt PostgreSQL while the local Worker polls Oregon. This is a code/config alignment risk; no current local Worker process target was independently observed.
- PR #143 merged squash (SHA `37890f61b44509ac5f771969b7fb4872a655fde7`); CI passed (Python tests #1712; Listing UI cache tests #23). Frankfurt is canonical and Oregon remains an explicitly named legacy staging URL in the allowlist. `.env.staging.example` now points to Frankfurt. Production URL remains rejected in staging.
- The real ignored `.env.staging` was not read or modified. Before local Worker restart, its RENDER_SERVICE_URL must be checked/updated to Frankfurt; do not claim live Avito E2E until Frankfurt enqueue/claim/complete are observed.
- No Render config/deploy, Worker process, webhook, database, Redis, VK, Oregon or production action.


## REDIS-003 — Redis-disabled editor live E2E (02.12.2026)

- Frankfurt staging callbacks at 02:24:52–02:25:04 UTC verified edit → back → edit → field.
- Telegram callback acknowledgements and control message edits returned HTTP 200.
- PostgreSQL atomic callback claims succeeded; cache status was unavailable/requires_db as expected with Redis disabled.
- Field lookup found in 129 ms; field save succeeded in 136 ms; final editor message handled.
- One first claim took 486.7 ms; later claims took 79.6–124.3 ms. This is a small sample, not a p95 benchmark.
- This is a partial live E2E pass. Photo workflows, duplicate/replay behavior, Youla after bypass, and Avito/Cian Worker E2E on Frankfurt remain open.



## DIAG-001 — Telegram Update type log classification (02.12.2026)

- Frankfurt logs showed real message/callback updates tagged `type=unknown`, because `app.py` inspected a top-level `type` field not present in Telegram's standard Update shape.
- **Fix merged:** PR #146, squash merge `17d998ac97b397118ed561f6e99581d57725f0a9`. Classifies known Telegram Update variant keys (including `message` and `callback_query`) without logging payload contents.
- **CI:** Python tests run #1728 — success; Listing UI cache tests run #26 — success.
- **Deploy:** Frankfurt `dep-dc7o6kuc6qcc73d3nkig` Live at 02:33:56 UTC. Startup confirmed webhook still configured for Frankfurt `/telegram`, pending=0/no last error, PostgreSQL OK and Redis disabled.
- **Runtime classification proof:** pending next Telegram message/callback after deploy; do not claim new log labels observed until then.
- No production/Oregon change.



## PR-LEDGER-003 — PR #147 (02.12.2026)

- PR #147 documentation ledger merged squash, SHA `d522b8181f1ef0347543bf30bd12518357e16402`.
- CI: Python tests run #1734 — success; Listing UI cache tests run #27 — success.
- Documentation only; no deploy or runtime side effects.


## PR-LEDGER-004 — PR #148 (02.12.2026)

- PR #148 documentation alignment merged squash, SHA `f3ca3cf95666dfc5eb7daffb31f3b8ca3276d646`.
- CI: Python tests run #1742 — success; Listing UI cache tests run #28 — success.
- Updated four project docs to clarify Frankfurt as active staging endpoint and Oregon as legacy. No deployment/runtime side effects.
- Local Worker `.env.staging` was not read; actual running Worker target remains unverified.


## EDITOR-ALBUM-001 — Telegram photo edits must refresh the delivered album (02.12.2026)

- Confirmed root cause: the editor's photo removal and clear callbacks only updated PostgreSQL telegram_photo_file_ids / photos_count and edited the control text. They did not re-send the already-delivered Telegram album. The old telegram_media_message_ids remained in the draft.
- Initial media delivery and persistence live in team_worker_api._deliver() and send_listing_control_card(). The editor fix is isolated to the callback/draft path.
- PR #150 squash-merged into feature/postgres-foundation; merge SHA 2f04aa61f651508d903d076ef56fc29d67e97d8d. It refreshes multi-photo albums with sendMediaGroup, single-photo output with sendPhoto, and clears old media references when no photos remain. New references are persisted before old messages are deleted; a failed/uncertain replacement does not delete the previous album.
- Added a PostgreSQL-backed editor-cache refresh after photo additions and a fresh DB read on «Готово».
- CI passed: 468 Python tests and 38 subtests; Listing UI cache workflow passed (code commit df550ea7b3991bb57c1958577dc4b5513b12d6ff).
- Frankfurt deploy dep-dc816ndg1s2s738dkd7g is Live on merge SHA 2f04aa61f651508d903d076ef56fc29d67e97d8d. Auto Deploy remains OFF.
- Runtime startup confirmed PostgreSQL OK, Redis disabled, Frankfurt webhook /telegram and pending=0. The last_error_message field still contains a previously observed Read timeout expired; webhook was not modified.
- Telegram may reject deletion of old messages due to permissions or its deletion time window. The user-facing editor reports incomplete cleanup instead of claiming the old album was removed.
- User E2E acceptance remains pending: remove one photo and verify the replacement album and old-album cleanup; also verify add-photo → «Готово» and clear-all.
- No production/Oregon change, webhook update, database migration, VK write, Worker process action or environment-variable change.


## EDITOR-ALBUM-002 — Move editor navigation after refreshed Telegram media (02.12.2026)

- User E2E for PR #150 found that replacement photos and caption appeared, but navigation buttons stayed on the previous control message.
- Cause: Telegram `sendMediaGroup` cannot include inline keyboard markup; the existing editor control message was not being relocated.
- PR #151 creates a new editor control message immediately after the refreshed media, persists its chat/message reference via `set_listing_draft_control_message()`, then deletes the old control message. If deletion is rejected, it attempts to clear the old keyboard and adds a warning to the new menu. If the new menu cannot be confirmed or persisted, the old control remains available for recovery.
- Covers multiple photos, one remaining photo, no photos, photo removal, clear-all and add-photo → «Готово».
- CI on final PR head `dc15ff7e0f7701f6c6cf89c093c69e4eb52b734b`: Python tests #1798 — success; Listing UI cache #43 — success. Intermediate Python run #1787 failed on a mocked callback lacking the control reference; the fallback was corrected and the final head passed.
- PR #151 squash-merged into `feature/postgres-foundation`, merge SHA `2dc754af15837f901597420dc7abaf59e9105c95`. Frankfurt deploy `dep-dc81edmtlv9c73c5f56g` is Live. Startup: PostgreSQL OK (3116.9 ms), Redis disabled, Frankfurt webhook `/telegram`, pending=0. Existing historical `Read timeout expired` remains visible in webhook diagnostics; no webhook mutation. Auto Deploy remains OFF. Пользователь подтвердил, что расположение альбома и меню после PR #151 визуально корректное («Вот щас нормально да!»). Проверка дополнительных фото-сценариев остаётся отдельной.
- Expected layout: media album + caption, then a separate editor message with all navigation buttons. This separation is a Telegram API limitation, not a design choice.
- No production/Oregon, Render runtime, webhook, environment, DB migration or VK side effects.


## EDITOR-VISUAL-001 — единый визуальный стиль Telegram editor (02.12.2026)

- PR #152 merged squash в feature/postgres-foundation, merge SHA 220906deaa8570de5acb47550116f8dec022b9d4. CI: Python tests, compile application/database modules и listing UI/cache callback tests — success.
- Frankfurt deploy dep-dc81l46tlv9c73c64r20 — Live на merge SHA 220906deaa8570de5acb47550116f8dec022b9d4. Startup: PostgreSQL OK (1510 ms), Redis disabled, webhook host vk-to-telegram-test-fra.onrender.com /telegram, pending=0. Исторический Read timeout expired остаётся в webhook diagnostics; webhook не меняли. ERROR-level logs в проверенном startup interval отсутствовали.
- Emoji-маркеры добавлены ко всем основным полям и фото-действиям. «Добавить объект» вынесено на отдельную строку с синим маркером 🔷. Telegram inline keyboard не позволяет менять фон кнопки.
- Основные callback-действия показывают краткие контекстные toast-подсказки. Это не полноценная анимация между сообщениями; искусственные задержки и дополнительные сообщения не добавляются.
- Существующие PostgreSQL, owner authorization, callback dedupe и media/control replacement из PR #150/#151 не менялись.
- Визуальный E2E PR #152 с пользователем ещё не выполнен. Цель только Frankfurt, Auto Deploy OFF; production/Oregon не затрагивались.


## EDITOR-CHOICE-001 — quick-choice menus and precedence-safe district learning (02.12.2026)

- PR #156 open against `feature/postgres-foundation`; not merged or deployed.
- Utilities, price terms and room/object type open direct choice menus. Numeric price editing remains available as a separate action. Room labels are normalized for the final card; `Дом` and `Комната` are preserved as valid types.
- District picker currently contains 53 raw labels derived from `address_districts_final.json`, `address_districts_streets.json` and `district_house_rules.py`; 10 options per page across 6 pages. Similar labels are not auto-merged.
- Learning model: manual address corrections are stored in `district_learning_rules` using normalized keys. Special street+house rules and curated exact-address/street dictionaries remain authoritative. Learned exact-address rules sit below curated exact mappings but above generic street fallbacks; learned street-only rules are final fallback. Conflicting learned rules are never overwritten.
- Frankfurt Youla refreshes the learned-rule snapshot before parsing. Authenticated `GET /worker/district-rules` supplies the same rules to the local Avito Worker before each job. If DB table/API is unavailable, static parser dictionaries remain active.
- Migration `005_district_learning_rules.sql` is part of PR #156 but is NOT applied. Shared staging Aiven migration requires explicit user approval through the guarded staging migration workflow.
- CI on code head `1f21654f4e0d396dd286eff64b99f3ad3e04b6f9`: 512 Python tests + 38 subtests passed; Listing UI/cache workflow and compile step passed.
- No Render deploy, DB migration, webhook mutation, Worker restart, VK publication, production or Oregon action. Auto Deploy remains OFF.
