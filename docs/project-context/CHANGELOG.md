## 2026-12-03 — Add Object Stage 3 Phase 0 server media foundation

- Добавлены PostgreSQL media asset registry + durable sync job queue (migration 009 authored, not applied), atomic claims/leases/retries/dead-letter and idempotent enqueue.
- Added Cloud.ru S3-compatible adapter: explicit lazy client config, private object PUT/GET, SHA-256 metadata + HEAD verification, deterministic object keys.
- Youla/Telegram media now has a server-side Telegram file_id ingestion queue path; assets are linked to catalog properties and populated into property_media only after verified cloud upload.
- Added draft reconciliation to repair missed enqueue/link operations; no local Windows Worker dependency for Youla/Telegram.
- Added server batch executor for Telegram getFile → bounded download → image validation → Cloud.ru upload/HEAD verification → PostgreSQL ready.
- Local durable spool remains deliberately deferred to a separate integration phase; schema reserves relative local_spool_ref. No local files or Worker touched.
- Exact tested PR code head `c0b08973abaed27ca4a5da36467516543bab731f` passed all three CI workflows: Python **644 passed, 1 skipped, 38 subtests** ([run](https://github.com/KiraFox777/vk-to-telegram/actions/runs/46987342302)), Listing UI/cache ([run](https://github.com/KiraFox777/vk-to-telegram/actions/runs/46987342276)), and disposable PostgreSQL 16 migration integration **2 passed** ([run](https://github.com/KiraFox777/vk-to-telegram/actions/runs/46987342936)). The integration workflow installs the lightweight worker dependencies, imports the media runtime, and applies migrations 001–009 to a clean ephemeral database. No Aiven migration/live cloud/Render/deployment/production operations.
- Added a guarded Frankfurt worker runbook: [ADD_OBJECT_STAGE_3_RENDER_WORKER_RUNBOOK_2026-12-03.md](ADD_OBJECT_STAGE_3_RENDER_WORKER_RUNBOOK_2026-12-03.md). It documents the PostgreSQL-polling Background Worker topology, manual-only deployment, secrets, acceptance checks, and the required explicit `RENDER_SERVICE_ID` allowlist update after the resource is created.
- Added `requirements-media-sync.txt` to avoid installing the parser/browser stack on the dedicated worker, plus a test that keeps its runtime dependency specs aligned with `requirements.txt`.
- Report: [ADD_OBJECT_STAGE_3_PHASE_0_CONTRACTS_2026-12-03.md](ADD_OBJECT_STAGE_3_PHASE_0_CONTRACTS_2026-12-03.md).

---

# Самая свежая контрольная точка — 2026-12-03

Stage 3 Phase 0: серверная основа media ingestion подготовлена в Draft PR #173 — media registry/queue, Cloud.ru adapter с проверкой SHA-256, Telegram server-side ingest/reconciliation и связь с property catalog. Migration 009 только создана, не применялась; live Cloud.ru/Render не запускались. Локальный durable spool Avito/Cian намеренно оставлен на отдельный следующий этап, но schema/API уже предусматривают relative spool reference и последующее подключение. Подробности: [ADD_OBJECT_STAGE_3_PHASE_0_CONTRACTS_2026-12-03.md](ADD_OBJECT_STAGE_3_PHASE_0_CONTRACTS_2026-12-03.md).

---

# Самая свежая контрольная точка — 2026-12-03

Stage 3 Phase 0: добавлены чистые media lifecycle contracts и S3-compatible presign/HEAD helpers с SDK-local/mocked tests. **Локальный durable spool Avito/Cian остаётся обязательной частью следующего этапа и ещё не реализован**; Youla/Telegram должны оставаться независимыми от Windows Worker. Подробности и границы проверки: [ADD_OBJECT_STAGE_3_PHASE_0_CONTRACTS_2026-12-03.md](ADD_OBJECT_STAGE_3_PHASE_0_CONTRACTS_2026-12-03.md).

---

# Самая свежая контрольная точка — 2026-12-02

Сначала читать [EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md](EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md): Telegram-редактор завершён и принят пользователем; Frankfurt staging deploy LIVE на `715f0bf...`; Auto Deploy OFF; Oregon cleanup только после проверки зависимостей. Следующий этап — staging acceptance единой кнопки «Добавить объект» (PostgreSQL catalog + VK «Домики 3.0»).

Текущая разработка «Добавить объект»: PR #168 содержит быстрый catalog-save + PostgreSQL VK outbox, bounded photo-step worker и atomic delivery claim. PR ещё открыт; migration 007 не применялась, Render и production не менялись. Подробности: [ADD_OBJECT_STAGE_1_IMPLEMENTATION_2026-12-02.md](ADD_OBJECT_STAGE_1_IMPLEMENTATION_2026-12-02.md).

Исторические контрольные точки ниже сохранены. При расхождении старых handoff с этой записью и текущим Render/GitHub состоянием приоритет у контрольной точки 2026-12-02 и фактического runtime.

---

# Актуальная контрольная точка — 2026-11-20

- `main` HEAD: `76cb4974aa35070a35b24db27152ec717fadcdc2`; PR #108 merged методом Merge commit.
- Родители merge: прежний main `980e07fceb0a522202394a6719e122a40a41d4d5` и PR HEAD `f35c9914aeeb90528b7940efed251c6c9350fdf1`.
- CI #999 и #1000 прошли на PR HEAD до merge; отдельный post-merge CI на merge SHA ещё требуется проверить.
- Сохранён main-only staging initial-admin bootstrap workflow; PR #108 объединил 274 коммита, 66 файлов (+9,426 / -283).
- Не выполнялись live staging, migrations на реальной БД, live Telegram/VK API, парсеры, Chrome, Worker loop или Render deploy. Queue/auth flags выключены.
- PR #35 и старые Draft PR #97/#98 не являлись частью интеграции PR #108.
- Полный итоговый отчёт: [POST_MERGE_MAIN_2026-11-20.md](POST_MERGE_MAIN_2026-11-20.md).

---

# Актуальная контрольная точка — 2026-11-20

- main: 980e07fceb0a522202394a6719e122a40a41d4d5, не изменялась.
- feature/postgres-foundation: 316a553d747f09303c41ae629248246b4918ce9b — источник интеграции.
- integration/main-preserving-20261120: HEAD ce0e591f694564a381ff046298a39da9da41a9da (последняя проверка до этой документационной синхронизации).
- Draft PR #108: mergeable=true, 265 commits, 66 files, +9,405 / -283. CI #985 (pytest + py_compile) прошёл: https://github.com/KiraFox777/vk-to-telegram/actions/runs/44643532569
- Privacy regression test Telegram webhook logging прошёл в CI #961.
- Относительно feature изменены только 9 путей: сохранён bootstrap workflow, безопасные правки app.py, privacy test и документация.
- PR #35 остаётся открытым Draft, mergeable=false; не использовать его как интеграционный кандидат.
- main не менялась, PR #108 не слит. Миграции, staging workflow dispatch, Render deploy, live API, parsers, Chrome и Worker loop не запускались. Queue/auth flags выключены.
- Подробный аудит и оставшиеся риски: [MAIN_INTEGRATION_READINESS_2026-11-20.md](MAIN_INTEGRATION_READINESS_2026-11-20.md).

---

# Project Context — навигация для следующих сессий

Дата актуализации: **2026-11-20**.

> **Сначала читать [PROJECT_STATUS_2026-11-19_CURRENT.md](PROJECT_STATUS_2026-11-19_CURRENT.md).** Это актуальная контрольная точка после merge PR #43 и #47, staging run #5 и успешного CI Python heartbeat. [PROJECT_STATUS_2026-11-19.md](PROJECT_STATUS_2026-11-19.md) и старые handoff ниже сохраняются как история.

Эта папка — единая техническая документация проекта. Начинать с этого README, затем открывать тематические документы. При расхождении старых handoff и текущего состояния приоритет у актуального GitHub main, затем у текущего кода и свежих проверок.

## Историческая контрольная точка до 19.11.2026

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- **Главная и авторитетная ветка: main.**
- Кодовый HEAD после переноса локальной инфраструктуры: [7482585ecebcf901d05e243ee283d887b2756bcd](https://github.com/KiraFox777/vk-to-telegram/commit/7482585ecebcf901d05e243ee283d887b2756bcd). После этого в GitHub main добавлены документационные commits с обновлённой передачей и настройкой; локальная копия пока не синхронизирована с ними.
- В main отправлены два коммита локальной инфраструктуры: `cd01c39` (desktop panel/local server/Throne CLI/specs) и следующий коммит с BAT-файлами локального сервера. Push завершился успешно: `9d28e44..7482585 main -> main`.
- Локальный рабочий каталог теперь: `D:\БОТ\GITgabClone\vk-to-telegram-main`; ветка `main`; последняя проверка локальной папки была на кодовом commit `7482585`. После этого документация обновлена напрямую в GitHub, поэтому локальная копия пока отстаёт и должна быть синхронизирована перед следующей разработкой.
- Прежний каталог `D:\БОТ\GITgabClone\vk-to-telegram` оставлен как резервная копия. Не продолжать работу в нём и не удалять его без отдельной проверки/согласования.
- PR [#30](https://github.com/KiraFox777/vk-to-telegram/pull/30) — shared Avito/Cian worker — влит в main.
- PR [#31](https://github.com/KiraFox777/vk-to-telegram/pull/31) — исправление определения студии Cian — влит в main.
- Render service `vk-to-telegram-1`: https://vk-to-telegram-1.onrender.com. Последний подтверждённый deploy в документации — commit `59df5d5`, статус LIVE. **После коммитов до 7482585 новый Render deploy не выполнялся**; не считать Render обновлённым автоматически.
- Локальная панель `VKTelegramPanel.exe` собрана и проверена. Через неё успешно запускались локальный Flask-сервер и Worker.
- Полный локальный набор тестов в новой среде: **56 passed, 20 subtests passed**; `pip check` — без сломанных зависимостей.
- Avito: один старт Chrome открыл `about:blank` и не загрузил карточку; две последующие проверки прошли успешно. Парсер не меняли. В диагностике 14–17 ноября пользователь подтвердил, что Avito в итоге работает; прежнюю тревогу считать ложной, не переписывать парсер без новой повторяемой ошибки.
- Cian, 14–17 ноября: зафиксированы ServicePipe challenge/CORS ошибки и пустая страница в отдельных попытках; отдельно обнаружено, что Worker не мог подключиться к `127.0.0.1:9223`, потому что CDP endpoint не слушал порт. Это разные причины; общая недоступность Cian не доказана. Подробности и безопасный план — [CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md](CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md).
- Следующая задача: последовательная проверка полного пользовательского цикла Avito, Cian и Youla в новой инфраструктуре — данные, фотографии, Telegram и обе независимые VK-панели. Публикация поста на стене VK только после явного подтверждения пользователя.
- Подробная свежая передача: [SESSION_HANDOFF_2026-11-12_LOCAL_DESKTOP_MIGRATION.md](SESSION_HANDOFF_2026-11-12_LOCAL_DESKTOP_MIGRATION.md).

## Самое важное: где делать изменения

1. Код проекта находится в GitHub-репозитории KiraFox777/vk-to-telegram.
2. Изменения исходного кода готовить в локальном клоне D:\БОТ\GITgabClone\vk-to-telegram-main. Перед работой проверить git status и актуальность origin/main; новые задачи начинать в отдельной feature-ветке от свежего origin/main. Прежняя папка D:\БОТ\GITgabClone\vk-to-telegram — резервная копия.
3. Каждую новую задачу разработки начинать от свежего main: создать отдельную feature-ветку от origin/main, внести узкие изменения, выполнить относящиеся тесты и открыть PR в main.
4. После проверки и merge PR ветка main становится источником следующего изменения. Не вести параллельную самостоятельную историю в старой ветке.
5. Render deploy — отдельный шаг после merge в main. В текущей конфигурации deploy выполнялся вручную; не предполагать, что merge сам автоматически развернул код.

Подробная схема и **приоритетный метод исправлений GitHub → локальная папка** — [GIT_STATE.md](GIT_STATE.md).

## Документы по теме

| Задача | Документ |
|---|---|
| Общая архитектура и маршрут объявления | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Парсеры Avito/Cian, Chrome, Playwright, фото, CAPTCHA | [AVITO_CIAN.md](AVITO_CIAN.md) |
| **План постоянного Chrome Cian через CDP (следующая задача)** | [CIAN_CDP_ARCHITECTURE.md](CIAN_CDP_ARCHITECTURE.md) |
| **Свежая диагностика Cian / ServicePipe, 14–17 ноября** | [CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md](CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md) |
| Как устроена интеграция shared worker | [LOCAL_WORKER_INTEGRATION.md](LOCAL_WORKER_INTEGRATION.md) |
| Render API, очередь и статусы | [QUEUE_WORKER.md](QUEUE_WORKER.md) |
| **Безопасная Telegram-доставка, fallback и статус unknown (Tasks 010–013, PR #80)** | [TELEGRAM_DELIVERY_RELIABILITY.md](TELEGRAM_DELIVERY_RELIABILITY.md) |
| Две независимые VK-панели | [VK_WORKFLOWS.md](VK_WORKFLOWS.md) |
| Локальные Windows-пути, процессы и команды | [LOCAL_SETUP.md](LOCAL_SETUP.md) |
| Ветки, PR, merge, локальная папка и Render | [GIT_STATE.md](GIT_STATE.md) |
| Текущие риски и следующие задачи | [RISKS_AND_TODO.md](RISKS_AND_TODO.md) |
| История изменений | [CHANGELOG.md](CHANGELOG.md) |
| **План внутреннего бота Telegram + VK, роли, БД и безопасная миграция** | [TEAM_BOT_EXPANSION_PLAN.md](TEAM_BOT_EXPANSION_PLAN.md) |
| Предыдущий этап интеграции Avito/Cian | [SESSION_HANDOFF_2026-11-12.md](SESSION_HANDOFF_2026-11-12.md) |
| **Последний этап: PR #61 merged, incoming-event hardening и следующий шаг** | [SESSION_HANDOFF_2026-11-19_PR61_MERGED.md](SESSION_HANDOFF_2026-11-19_PR61_MERGED.md) |
| Предыдущий этап: новая папка, desktop panel, EXE и GitHub push | [SESSION_HANDOFF_2026-11-12_LOCAL_DESKTOP_MIGRATION.md](SESSION_HANDOFF_2026-11-12_LOCAL_DESKTOP_MIGRATION.md) |

## Что вошло в интеграцию PR #30

- Avito и Cian используют одну очередь и один локальный worker.
- Cian больше не парсится непосредственно в Render webhook: ссылка ставится в очередь, а страница открывается локальным Chrome через Playwright.
- Worker выбирает парсер по hostname: Avito или Cian.
- Render API защищён LOCAL_SERVER_SECRET; worker использует заголовок X-Local-Secret.
- Добавлены конфигурационные ограничения для адреса Render и явного разрешения production worker.
- В очереди реализованы guarded transitions и резервирование отправки, чтобы не начинать повторную внешнюю доставку параллельно.
- Результат парсинга содержит поля объявления и фото в Base64; worker передаёт не более 10 фото.
- Сохранены две независимые VK-панели: подготовка поста на стену и добавление в базу VK.
- В VK workflow добавлены площадь, этаж, этажность, залог, предоплата, коммунальные платежи и телефон собственника.
- Добавлена нормализация цены, чтобы варианты вроде «18 000 руб./мес.» отображались как «18000 ₽».
- Добавлены routing/worker/queue/parser/VK tests и GitHub Actions workflow.

## Локальная структура и важные пути

- Основной локальный каталог: D:\БОТ\GITgabClone\vk-to-telegram-main. Прежний каталог D:\БОТ\GITgabClone\vk-to-telegram оставлен как резервная копия. После последних документационных commits локальный clone нужно fast-forward обновить с origin/main перед следующей работой.
- Виртуальное окружение: .venv\Scripts\python.exe.
- Секреты и адреса локального worker: корневой .env (не публиковать).
- Запуск worker: start_worker.bat; остановка: stop_worker.bat.
- Worker: avito_worker.py; очередь на Render: avito_queue.py.
- Chrome executable: C:\Program Files\Google\Chrome\Application\chrome.exe.
- Профиль Avito: D:\БОТ\AvitoParserProfile.
- Профиль Cian для целевой CDP-схемы: D:\БОТ\CianParserProfile (путь уже подготовлен локально и упомянут в отдельной ветке; проверить перед запуском).
- Логи worker: logs\render_transfer.log; диагностика браузера: logs\avito_diagnostics.log.
- Диагностические HTML/screenshot Avito: avito_page.html, avito_page.png в рабочей директории, если parser их создал.
- Worker — отдельный процесс на Windows, не Flask-сервер Render.

## Правила безопасной работы

- Перед любым изменением получить свежий git status --short --branch, проверить ветку и сравнение с origin/main.
- Не выполнять reset --hard, clean, force push, массовый staging или удаление backups/untracked-файлов.
- Не перезаписывать целиком app.py, vk_workflow.py, vk_database.py без анализа конкретного diff.
- Не менять Youla в рамках задач Avito/Cian.
- Не запускать два worker одновременно с одним Chrome profile.
- CAPTCHA решается только вручную в видимом Chrome; автоматический обход не реализовывать.
- CDP для Cian должен слушать только 127.0.0.1, не открывать порт 9223 наружу.
- Не раскрывать .env, токены, секреты и персональные данные.
- Не публиковать пост на стену VK без отдельного подтверждения пользователя.
- Не запускать production worker, реальные внешние отправки и Render deploy без явного разрешения.
- Перед реальным тестом Avito обязательно сказать: **VPN должен оставаться включённым во время работы с Avito/Cian.** и дождаться подтверждения пользователя.

## Важное замечание о старых документах

Handoff от 6, 7 и 11 ноября описывают промежуточные локальные этапы. В них встречается утверждение, что worker-код ещё не опубликован в GitHub main. Это было верно на момент тех записей, но устарело после merge PR #30 11 ноября. Текущая контрольная точка — [PROJECT_STATUS_2026-11-19.md](PROJECT_STATUS_2026-11-19.md); старые handoff и этот исторический раздел использовать только как историю.


## Add Object — Stage 2 (2026-12-03)

- [Stage 2: media storage audit and duplicate matching](ADD_OBJECT_STAGE_2_MEDIA_AND_DUPLICATES_2026-12-03.md) — canonical address matching, categorical room keys, and the explicit object-storage provider decision still required before permanent media ingestion.
