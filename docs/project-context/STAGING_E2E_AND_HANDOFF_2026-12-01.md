# KiraF — staging E2E и передача контекста

Дата актуализации: **2026-12-01**  
Ветка документа: `feature/postgres-foundation`  
Назначение: единая контрольная точка после завершения первого реального staging E2E Avito → PostgreSQL queue → локальный Worker → Telegram.

## 1. Итог этапа

**Первый staging E2E пройден успешно.** Через второго Telegram-бота пользователь дважды отправил одну Avito-ссылку. Оба сообщения были приняты сервером, оформлены как разные задания, обработаны локальным Worker, а результат с фотографиями вернулся в тот же Telegram-диалог.

Это подтверждено одновременно:
- экспортом Telegram, который предоставил пользователь: два ack «Объявление Avito принято в обработку», затем два результата с карточкой и 10 фотографиями;
- логами staging Render: два отдельных `AVITO QUEUED`, два успешных `/team-worker/claim`, два успешных `/team-worker/complete/<job_id>` со статусом HTTP 200; последующие claim-запросы вернули пустую очередь;
- работающим локальным Worker, запущенным через staging BAT-файл.

Это означает, что пройдена интеграционная проверка основного транспортного контура. Это **не** означает, что уже реализованы кнопки управления, единый каталог недвижимости или двойное сохранение объекта.

## 2. Проверенный пример E2E

Источник: Avito, квартира-студия 28 м², 10/10 этаж, цена 18 000 ₽, залог 12 000 ₽, адрес в с. Засечное Пензенской области. Парсер передал карточку и 10 фото.

Два задания:
- `3a67ae4c-1029-4422-9391-74bf7bd970fc`
- `2b26fe5c-f766-4a1c-98a2-b7ecd95f0f66`

Серверные логи staging:
- 09:45:06 — первое `AVITO QUEUED`, Telegram HTTP 200;
- 09:45:11 — второе `AVITO QUEUED`, Telegram HTTP 200;
- 09:45:13 — Worker забрал первое задание, `/team-worker/claim` HTTP 200;
- 09:45:38 — первое `/team-worker/complete` HTTP 200;
- 09:45:40 — Worker забрал второе задание;
- 09:45:56 — второе `/team-worker/complete` HTTP 200;
- затем claim вернул пустую очередь.

Повтор одной ссылки здесь был отправлен пользователем дважды, поэтому два задания и два результата ожидаемы. Не путать это с самопроизвольным дублем одной доставки.

Ограничение доказательства: прямой SQL-запрос к Aiven после E2E не выполнялся. Aiven — внешний managed PostgreSQL, а не Render Postgres; Render-инструмент запросов к Render PostgreSQL к нему неприменим. Факт успешной доставки подтверждён HTTP 200 completion и Telegram-экспортом, но не следует утверждать, что SQL-статусы строк были отдельно просмотрены.

## 3. Staging-инфраструктура

### Render

- Сервис: `vk-to-telegram-test`
- Service ID: `srv-dbv15mgm7kps739u5lh0`
- URL: https://vk-to-telegram-test.onrender.com
- Branch: `feature/postgres-foundation`
- Auto Deploy: OFF
- Проверенный live deploy: `dep-dc79cvmtlv9c73dp5g50`
- Сборка работала на кодовом commit `4189ec111b51cbb96940d1dab30a6c3f1632f6d6`; staging runtime configuration была применена отдельным deploy.

Не включать Auto Deploy и не запускать deploy автоматически в рамках последующей работы без проверки diff и отдельного безопасного плана.

### PostgreSQL / Aiven

- Используется существующая staging Aiven PostgreSQL `proba-postgres-test`, database `defaultdb`.
- Подключение с локальной машины пользователя ранее проверено: соединение успешно; диагностическая транзакция была read-only.
- В схеме присутствуют таблицы: `audit_log`, `incoming_events`, `jobs`, `listing_drafts`, `processed_listings`, `schema_migrations`, `user_identities`, `users`.
- Строгий schema audit staging ранее прошёл: 8 таблиц / 60 колонок, 68 constraints, 20 indexes; missing/mismatched required constraints/indexes = 0; migration ledger 2 записи, pending/unknown = 0/0, checksum mismatch = 0. Проверка выполнялась read-only.
- Не записывать в документацию hostname/URI, пароли, токены или иные секреты. Не просить пользователя присылать `.env.staging`.

### Второй Telegram-бот

- Staging-бот: `@KiraF_StagingBot`.
- Он отделён от production-бота и подключён к тестовому Render-сервису.
- Bot token и webhook secret хранятся вне чата. Не запрашивать их и не помещать в Git.
- Локальному Worker `TG_BOT_TOKEN` не требуется: Telegram-доставка выполняется серверной частью Render.

## 4. Локальные папки и рабочие копии Windows

### Текущая staging-копия — использовать для этой задачи

```text
D:\БОТ\GITgabClone\KiraF-Staging\vk-to-telegram-staging
```

- Это отдельная staging clone/workspace.
- Ветка: `feature/postgres-foundation`.
- В ней используется собственное виртуальное окружение `.venv` и файл `.env.staging`.
- Реальный `.env.staging` игнорируется Git; его содержимое не читать, не печатать и не отправлять.
- Worker запускается только через `start_worker_staging.bat`.
- Пользователь обычно держит окно staging Worker открытым; не просить закрывать его без необходимости.
- Перед локальными изменениями сначала проверить `git status -sb`, текущую ветку и HEAD. Не делать reset/clean и не удалять локальные изменения.

### Production clone — не трогать

```text
D:\БОТ\GITgabClone\vk-to-telegram-main
```

На последней зафиксированной защитной контрольной точке:
- ветка `safety/cian-local-preservation`;
- HEAD `118a0f0783b0303c9b16ab6eb65300532bbb78b8`;
- сохранены незакоммиченные файлы:
  - `M cian_parser.py`
  - `M tests/test_cian_parser.py`
  - `?? cian_parser.py.backup_before_access_validation`
  - `?? start_cian_chrome.bat`
  - `?? start_cian_chrome_pr99_test.bat`

Эти файлы и ветку сохранять без изменений. Не переключать ветку, не stash/clean/reset, не копировать туда staging-изменения.

### Старая резервная папка

```text
D:\БОТ\GITgabClone\vk-to-telegram
```

Ранее оставлена резервной копией. Не использовать для текущей разработки и не удалять.

### Browser profiles

| Назначение | Путь / endpoint |
|---|---|
| Production Avito | `D:\БОТ\AvitoParserProfile` |
| Production Cian | `D:\БОТ\CianParserProfile` |
| Production Cian CDP | `http://127.0.0.1:9223` |
| Staging Avito | `D:\KiraF-Staging\AvitoChromeProfile` |
| Staging Cian | `D:\KiraF-Staging\CianChromeProfile` |
| Staging Cian CDP | `http://127.0.0.1:9224` |

Avito/Cian staging запускать с включённым VPN. Не запускать одновременно два Worker, использующих один browser profile. CAPTCHA/anti-bot challenge — только ручное действие в видимом браузере.

## 5. Ключевые части репозитория

Репозиторий: https://github.com/KiraFox777/vk-to-telegram

| Путь | Роль |
|---|---|
| `app.py` | Flask endpoints, Telegram webhook, авторизация update, маршрутизация событий и команд |
| `database.py` | PostgreSQL connection/schema helpers |
| `team_jobs.py` | Persistent team queue: enqueue/claim/lease/complete/fail/retry |
| `team_events.py` | Идемпотентность и fencing входящих webhook events |
| `team_worker_api.py` | API локального Worker, claim/renew/complete, отправка результата |
| `avito_worker.py` | Локальный последовательный Worker для Avito/Cian |
| `worker_config.py` | Fail-closed проверка staging/production конфигурации |
| `avito_parser.py` | Avito parser |
| `avito_parser_playwright.py` | Playwright/Chrome loader для Avito и Cian CDP |
| `cian_parser.py` | Cian HTML parsing, поля и фотографии |
| `youla_parser.py` | Youla; остаётся server-side Render path |
| `listing_format.py` | Форматирование результата объявления |
| `listing_history.py` | История успешной обработки |
| `vk_workflow.py` | Независимый Telegram UI подготовки/редактирования/preview/publish поста на стене VK |
| `vk_database.py` | Независимый Telegram UI «Домики 3.0» — добавление объявления в VK database |
| `tests/` | Unit, integration/mock, worker, queue, auth, parser, workflow tests |
| `docs/project-context/` | Архитектурные планы, handoff, локальная конфигурация и контрольные точки |
| `docs/agent-tasks/` | Задачи и отчёты для coding agents / проверок |
| `.github/workflows/` | GitHub Actions CI |
| `start_worker_staging.bat` | Безопасный staging launcher |
| `start_cian_chrome_staging.bat` | Staging Cian Chrome profile / CDP launcher |
| `.env.staging.example` | Только шаблон имён переменных; секретов нет |

### Ключевые ограничения кода

- `/telegram` проверяет webhook secret, затем авторизует Telegram sender через `users` / `user_identities`.
- URL Avito/Cian создаёт persistent job через `enqueue_for_user`.
- `/team-worker/claim` защищён `X-Local-Secret`; Worker получает lease.
- Worker отправляет результат через `/team-worker/complete/<job_id>`.
- Доставка с неопределённым исходом не должна автоматически повторяться: внешний API мог принять сообщение, даже если ответ потерялся.
- VK delivery из Worker ограничена production policy; staging не должен публиковать реальные VK wall posts.
- Текущий `team_worker_api._deliver` для Telegram отправляет plain text / photo / media group и пока не подключает management inline keyboard.

## 6. Предшествующая инженерная работа, уже зафиксированная в PR/CI

### PostgreSQL foundation и team access

В рамках серии работ были добавлены/проверены:
- таблицы пользователей и привязок идентичностей Telegram/VK;
- роли и серверная авторизация пользователей;
- webhook event idempotency;
- PostgreSQL jobs queue с безопасным claim, lease, renew, retry/failure и fencing;
- аудит действий;
- worker API и защита общим секретом;
- конфигурационная валидация окружения;
- разделение production/staging runtime.

### Надёжность и безопасность Worker

PR #124 — [Staging foundation: PostgreSQL isolation, worker safety and VK confirmation](https://github.com/KiraFox777/vk-to-telegram/pull/124), ветка `feature/postgres-foundation`. В описании PR зафиксированы:
- fail-closed environment resolution;
- проверка staging PostgreSQL URL и изоляции Avito Chrome profile;
- bounded retries для team jobs и восстановление expired lease;
- ограничения VK Worker delivery и constant-time secret comparison;
- preview-bound confirmation для VK wall post с защитой от replay и конкурентных подтверждений;
- CI run #1202: 362 tests passed, 33 subtests passed; compile checks passed.

PR #124 в контрольной точке handoff остаётся открытым и не слитым. Не считать его содержимое частью production `main`.

### Схема staging и второй бот

- Подготовлены отдельный staging launcher и отдельный env file.
- Если выбранный `.env.staging` отсутствует, Worker прекращает запуск; fallback к production `.env` запрещён.
- Проверяется точный Render test URL, queue mode, отдельный Worker secret/ID, разные Chrome profiles и loopback-only Cian CDP.
- Отдельный Telegram staging bot подключён к staging Render service.
- Production launcher, profiles, bot, Render service и database не используются staging-процессом.

### Работа с GitHub Copilot

Copilot использовался как coding assistant в ходе большой серии разработки/проверок проекта. В доступной GitHub-истории PR #124 и commit metadata фиксируют итоговый кодовый scope и CI, но **не дают достоверной построчной атрибуции, какие конкретно файлы/строки создал Copilot, а какие были написаны/изменены вручную**. Поэтому в этой документации корректно зафиксированы проверяемые результаты работ и PR, а не выдуманное авторство отдельных функций. Если позже будет предоставлен конкретный Copilot session/export, его можно добавить как отдельный первичный источник.

## 7. Что означает завершённый этап и что ещё не готово

### Завершено и проверено

- staging PostgreSQL foundation и схема;
- второй Telegram bot + отдельный staging Render route;
- локальный Worker с изоляцией конфигурации и browser profiles;
- реальный E2E Avito → PostgreSQL queue → local Worker → Telegram;
- два разных job прошли обработку и доставку, очередь затем опустела;
- PR #124 CI: 362 tests + 33 subtests, compile checks.

### Не завершено

- inline keyboard в новой Telegram delivery path;
- persistent Telegram drafts/callback state поверх PostgreSQL;
- одна кнопка сохранения объекта с двумя назначениями;
- каталог `properties` / `source_listings` / `property_media`;
- идемпотентная оркестрация двойного сохранения в PostgreSQL и VK «Домики 3.0»;
- полноценный UI поиска, открытия, редактирования и архивирования объектов;
- production rollout и миграция на production bot.

## 8. Зафиксированное продуктовое решение: одна кнопка — два назначения

После успешного парсинга бот должен показать привычную карточку объявления с management actions. Основное действие сохранения — одна понятная кнопка (рабочее название **«➕ Добавить объект»** или **«Сохранить объект»**).

Одно нажатие запускает оба назначения:
1. Создать или связать карточку объекта и сохранить source listing в общей PostgreSQL базе недвижимости.
2. Передать объявление в существующий VK database workflow «Домики 3.0» с сохранением его текущих правил форматирования, редактирования, фото и защиты от повторной отправки.

Это единая пользовательская команда, а не выбор между двумя хранилищами. VK wall-post workflow остаётся отдельным сценарием и не запускается автоматически от этой кнопки.

### Надёжность двух назначений

PostgreSQL и VK API не участвуют в общей ACID-транзакции. Поэтому нельзя обещать атомарный rollback двух внешне независимых операций. Реализация должна:
- создать единый action/request ID и зафиксировать намерение пользователя в PostgreSQL;
- вести независимые статусы назначения: PostgreSQL save и VK «Домики 3.0» delivery;
- сделать каждое назначение идемпотентным по action ID и стабильному source URL/listing key;
- при частичном успехе повторять только неуспешную/безопасно повторяемую часть;
- при неизвестном результате VK send не отправлять повторно вслепую; переводить действие в состояние проверки;
- отвечать пользователю точным итогом: оба успешно, только одно успешно, или результат требует сверки;
- записывать пользователя, время, action ID и исходы в audit log;
- не создавать каталогный объект автоматически при одном лишь парсинге — только после нажатия кнопки.

Нельзя переиспользовать `listing_drafts` или `processed_listings` как каталог недвижимости: это черновики редактора и история обработок соответственно.

## 9. Следующий этап разработки

1. Сверить текущие функции `vk_database.py`, `vk_workflow.py`, Telegram webhook callback routing и `team_worker_api.py` на точной ветке/HEAD.
2. Спроектировать PostgreSQL draft/action state и миграцию для каталога объектов; сначала определить минимальную модель `properties`, `source_listings`, `property_media`.
3. Реализовать единый Telegram result card и callback handler с авторизацией, ownership, idempotency, expiry и audit.
4. Реализовать action orchestration для двух назначений: PostgreSQL catalog + VK «Домики 3.0».
5. Сохранить независимую кнопку/сценарий подготовки VK wall post.
6. Добавить тесты на callback security, duplicate callbacks, повторные клики, partial success, unknown VK outcome, retry и duplicate source listing.
7. Проверить на staging с безопасным тестовым объектом; реальные VK side effects выполнять только в специально согласованном E2E. Production не менять.

## 10. Жёсткие границы безопасности

- Production Render `vk-to-telegram-1`, production bot, webhook, DB и Worker не трогать.
- Не менять production clone и его локальные незакоммиченные файлы.
- Не запускать `start_worker.bat`, `start_cian_chrome.bat`, `stop_worker.bat` из production clone.
- Не выводить/запрашивать токены, пароли, `.env`, `.env.staging`, DATABASE_URL.
- Не использовать force-push, reset, clean, destructive cleanup.
- Не включать VK wall-post публикацию в staging.
- Не считать отсутствие прямой SQL-проверки подтверждением конкретных значений строк в Aiven.
- Все новые изменения вести отдельной feature branch/PR, CI и staging-only проверка до обсуждения production rollout.


---

## Актуализация 2026-12-01 — согласовано полное ТЗ Telegram

Полное продуктовое и техническое ТЗ Telegram UX и обработки объявлений внесено в [TELEGRAM_UX_AND_PROCESSING_REDESIGN.md](TELEGRAM_UX_AND_PROCESSING_REDESIGN.md). Связанные документы:
- [VK_WORKFLOWS.md](VK_WORKFLOWS.md) — старые workflow как справка и уточнение целевого единого UI;
- [TEAM_BOT_EXPANSION_PLAN.md](TEAM_BOT_EXPANSION_PLAN.md) — пакетная обработка, параллельные источники и порядок работ;
- [PROPERTY_DATABASE_PLAN.md](PROPERTY_DATABASE_PLAN.md) — модель каталога и повторное использование существующих объектов.

### Согласованные требования Telegram
- Единая карточка: «Опубликовать» сверху; «Редактировать» снизу слева; «Добавить объект» снизу справа.
- «Добавить объект» = PostgreSQL create/update/link + VK «Домики 3.0»; VK wall post — отдельный подтверждаемый workflow.
- Редактор по приоритету: фото, телефон, описание, затем дополнительные характеристики.
- Фото принимаются нативными Telegram attachments/media groups; поддерживаются preview, удаление и очистка.
- Одиночный и потоковый режимы; в потоковом режиме ссылки собираются до ручного нажатия «Запустить обработку».
- Avito/Cian local Worker и Youla Render path запускаются независимо/параллельно с per-source limits.
- Финальный отчёт показывает частичные успехи, включая частичную загрузку фотографий.
- Найденный ранее объект не блокирует работу; показывается краткая карточка и доступны открыть, проигнорировать или быстрое «Это не тот объект».
- Cloud.ru Evolution выбран первым object-storage провайдером; локальная копия и фоновая синхронизация обязательны.

### Следующий шаг перед кодом
Проверить только безопасные git metadata локальной staging-копии: status, branch, HEAD и последний commit. После этого синхронизировать её с актуальной feature branch без reset/clean и без перезаписи локальных изменений. Затем провести точечный аудит Telegram delivery/callbacks и начать с единой карточки результата.

Ни один кодовый файл, Render deploy, staging runtime setting, база данных, Worker или production-компонент в рамках этой документальной актуализации не изменялся. Staging Auto Deploy остаётся OFF.


## Telegram unified-card implementation checkpoint — 2026-12-01

Рабочая ветка: `feature/telegram-unified-listing-card`.

Выполнено в коде ветки:
- раннее Youla acknowledgement до парсинга;
- unit-тесты acknowledgement;
- persistent listing-draft repository с owner binding и idempotent upsert per job;
- migration 003 для уникальной связи draft ↔ job;
- CI compile coverage для нового модуля.

Не выполнено и не должно считаться проверенным:
- применение migration 003 к staging Aiven;
- интеграция worker delivery: media group → одно control message;
- callback handler для трёх действий на общей persistent draft;
- перенос редактора и VK wall preview/confirmation на persistent draft;
- E2E Telegram album + control card.

Никаких изменений Render, staging DB или production в этом checkpoint нет.


## Telegram unified-card implementation checkpoint — 2026-12-01 (CI green)

Ветка: `feature/telegram-unified-listing-card`.

Реализовано:
- Telegram album delivery и отдельное управляющее сообщение после подтверждённой доставки;
- PostgreSQL owner-bound listing drafts, album message IDs, Telegram photo file IDs и control message reference;
- единая карточка с Publish / Edit / Add object;
- owner/message-bound callbacks, TTL 7 дней, idempotency и no-resend при неизвестном результате;
- persistent field editor и native Telegram photo add/remove/clear-confirm;
- сохранены отдельные confirmation steps старых VK wall и «Домики 3.0» workflows.

CI: 384 passed, 33 subtests passed; compile passed.

Ограничения/следующие задачи:
- legacy VK wall и VK DB редакторы пока in-memory compatibility adapters;
- перенос этих workflow на тот же PostgreSQL draft/editor;
- интеграционные тесты на реальном staging Telegram webhook + PostgreSQL;
- применение migration 003 перед staging rollout;
- Cloud.ru media sync;
- полноценный end-to-end редактор/preview для VK DB, duplicate matching и album attachments.

Не применялись миграции к Aiven, не было Render deploy/изменения конфигурации, production не затрагивался.


## Property catalog implementation checkpoint — 2026-12-01

Добавлена миграция `004_property_catalog.sql` и репозиторий `property_catalog.py`:
- `properties` отделена от `source_listings`;
- `property_events` хранит историю действий/изменений;
- `property_media` содержит только metadata/storage keys, не бинарные данные;
- idempotency по source + normalized URL; разные URL автоматически не объединяются;
- «Добавить объект» сохраняет PostgreSQL property/source listing перед запуском VK «Домики 3.0» confirmation workflow;
- PostgreSQL media/VK delivery статусы независимы;
- VK send status сохраняется до внешнего side effect; sent/sending/unknown блокируют слепой повтор;
- staging queue mode соблюдает `WORKER_VK_ACTIONS_ENABLED=false`, VK write calls заблокированы.

CI: 417 passed, 33 subtests passed, compile passed.

Не применялись новые миграции 003/004 к staging Aiven, не менялись Render или production. Cloud.ru media sync и локальная копия фотографий ещё не реализованы; `property_media` пока пустая.


## Youla shared-card integration — 2026-12-01

Youla остаётся синхронным server-side Render workflow. В team-auth mode после успешной доставки Youla media создаётся persistent listing draft и единая control card. Telegram photo file IDs сохраняются из send response, поэтому используются те же editor/callback/property-catalog paths, что и у Avito/Cian. Legacy non-team-auth path сохранён для совместимости. Unknown result control-card step не приводит к повторной отправке уже доставленного объявления.

CI: 417 passed, 33 subtests passed, compile passed.


## Duplicate matching checkpoint — 2026-12-01

Реализован консервативный duplicate review:
- normalized address + matching rooms + (area within 10% OR exact phone);
- address alone never merges;
- user sees old listing details and can explicitly update existing, reject as not same (immediate next candidate), or create new;
- source URL upsert remains idempotent and non-empty values preserve old data;
- if target property already has a sent/sending/unknown VK publication, a second VK send is blocked to prevent duplicates. Updating an existing VK message is still a separate pending implementation.



## Staging migration preflight — 2026-12-01

Before staging rollout:
- The read-only schema audit now includes migration 003 indexes and all four property-catalog tables/constraints/indexes from migration 004. It loads only the dedicated `.env.staging` and validates the exact approved Aiven staging URL before connecting.
- Added `scripts/apply_staging_migrations.py`. It loads only `.env.staging`, validates the hard-coded staging host/port/database/SSL target, then calls the existing checksum-protected migration runner. It never prints connection credentials.
- Local commands after the unified-card PR is merged into `feature/postgres-foundation` and the staging checkout is fast-forwarded:
  - `.\.venv\Scripts\\python.exe scripts\apply_staging_migrations.py`
  - `.\.venv\Scripts\\python.exe scripts\check_staging_schema_readonly.py`
- The migration command applies only pending migrations and refuses any previously applied migration whose checksum changed.
- Render staging service remains on `feature/postgres-foundation`, Auto Deploy OFF. It has not been deployed with the new code. No staging DB migration has been executed by this work.
- Production remains untouched.

Next gate: CI green on the latest branch head, merge only into `feature/postgres-foundation`, apply and audit migrations locally against the strictly validated staging Aiven target, then manually deploy the staging Render service and perform Telegram E2E with the local staging Worker/VPN. Do not enable Auto Deploy.

## 2026-12-02 — Frankfurt queue endpoint alignment

The active test bot webhook is currently owned by Frankfurt staging (vk-to-telegram-test-fra.onrender.com). The local staging Worker must poll that same service to consume jobs created by the webhook. The old Oregon URL remains a separate legacy staging target and must only be used when the bot webhook/queue is intentionally owned by Oregon. The ignored local .env.staging was not read or modified; before restarting the Worker for Frankfurt E2E, verify/update only its RENDER_SERVICE_URL to the Frankfurt endpoint. Never print other environment values. This endpoint alignment change does not itself prove the local Worker is connected or that Avito E2E passed.

## 2026-12-02 — Frankfurt queue endpoint alignment

The active test bot webhook is currently owned by Frankfurt staging (vk-to-telegram-test-fra.onrender.com). The local staging Worker must poll that same service to consume jobs created by the webhook. The old Oregon URL remains a separate legacy staging target and must only be used when the bot webhook/queue is intentionally owned by Oregon. The ignored local .env.staging was not read or modified; before restarting the Worker for Frankfurt E2E, verify/update only its RENDER_SERVICE_URL to the Frankfurt endpoint. Never print other environment values. This endpoint alignment change does not itself prove the local Worker is connected or that Avito E2E passed.
