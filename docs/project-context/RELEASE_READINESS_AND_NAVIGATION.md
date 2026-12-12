# KiraF — карта проекта и готовности

Этот документ — краткая карта навигации и последовательности выхода на стабильный релиз. Он не заменяет live GitHub, тематические runbooks или отдельное разрешение на runtime-действия.

## Быстрый старт

0. Coding agents: first read root [AGENTS.md](../../AGENTS.md) and [documentation rules](../DOCUMENTATION_RULES.md); complete its mandatory bootstrap before any task.

1. Проверить [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245): state, Draft, base/head SHA и checks.
2. Прочитать [текущий handoff](README.md).
3. Открыть [Git state](GIT_STATE.md) и [риски](RISKS_AND_TODO.md).
4. По выбранному блокеру прочитать [архитектуру](ARCHITECTURE.md) и один тематический runbook.
5. Сверить реализацию и тесты в текущем PR HEAD. Не повторять полный аудит без причины.

## Источники истины

| Вопрос | Источник |
|---|---|
| Текущий код и ветка | Live [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245) |
| Что сделано и как продолжать | [README handoff](README.md) |
| Runtime architecture и data flow | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Блокеры и запреты | [RISKS_AND_TODO.md](RISKS_AND_TODO.md) |
| Git workflow и branch rules | [GIT_STATE.md](GIT_STATE.md) |
| История изменений | [CHANGELOG.md](CHANGELOG.md) |
| Инструкции coding agents | [AGENTS.md](../../AGENTS.md) |
| Правила ведения документации | [DOCUMENTATION_RULES.md](../DOCUMENTATION_RULES.md) |
| Детальные результаты отдельных проверок | [docs/agent-tasks/reports](../agent-tasks/reports/) |

Старые SHA, CI numbers, service snapshots и migration states в исторических документах не являются текущими фактами. Проверять их по live источнику перед действием.

## Навигация по подсистемам

| Задача | Документ |
|---|---|
| Архитектура и data flow | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Avito/Cian, Chrome, Playwright, CDP, CAPTCHA | [AVITO_CIAN.md](AVITO_CIAN.md) |
| Локальная Windows-среда | [LOCAL_SETUP.md](LOCAL_SETUP.md) |
| Worker, PostgreSQL queue, lease, heartbeat, retry | [QUEUE_WORKER.md](QUEUE_WORKER.md) |
| Telegram delivery, retry и unknown outcomes | [TELEGRAM_DELIVERY_RELIABILITY.md](TELEGRAM_DELIVERY_RELIABILITY.md) |
| VK Catalog/outbox и migrations | [CATALOG_VK_ROLLOUT_CHECKLIST.md](CATALOG_VK_ROLLOUT_CHECKLIST.md) |
| Cloud.ru media ingestion и orphan planning | [ADD_OBJECT_STAGE_3_MEDIA_INGESTION_2026-12-03.md](ADD_OBJECT_STAGE_3_MEDIA_INGESTION_2026-12-03.md) |
| Staging topology and runtime evidence | [RISKS_AND_TODO.md](RISKS_AND_TODO.md) + [agent reports](../agent-tasks/reports/) |

## Где искать реализацию

| Компонент | Основные ориентиры |
|---|---|
| Flask ingress / webhook / API | `app.py` |
| Legacy in-memory queue | `avito_queue.py` |
| Local parser Worker | `avito_worker.py`, `worker_config.py` |
| Durable team queue | `team_worker_api.py`, `team_jobs.py`, `team_events.py` |
| Avito parser | `avito_parser.py` |
| Cian browser path | `cian_parser.py`, Playwright/CDP loader |
| VK Catalog/outbox | `property_catalog.py`, catalog sender/worker modules |
| Telegram/VK delivery | `app.py`, `vk_workflow.py`, `vk_database.py`, `telegram_listing_callbacks.py` |
| Cloud.ru media | `media_sync_executor.py`, `media_storage.py`, `media_repository.py`, `media_orphan_planner.py` |
| DB schema and migration gates | `migrations/`, `scripts/*preflight*`, `scripts/*readonly*` |
| Regression and integration tests | `tests/`, `.github/workflows/` |

## Runtime paths: не смешивать

- Legacy `/worker/*` — старый in-memory путь.
- PostgreSQL `/team-worker/*` — durable queue с lease/claim/heartbeat.
- `/catalog-vk/process-next` — отдельный VK publication outbox.
- Telegram/VK webhooks — durable incoming-event idempotency.
- Youla — отдельный server-side processing path.
- Avito/Cian browser parsing — локальный Worker и Chrome/CDP profiles, не stateless cloud worker.
- Cloud.ru media executor — отдельный consumer; наличие кода и CI не означает, что он запущен.

## Матрица готовности

1. **Implemented** — код присутствует.
2. **Code-tested** — тесты прошли на конкретном SHA.
3. **Staging-accepted** — подтверждено staging E2E с evidence.
4. **Production-ready** — есть review, migration/rollback plan, acceptance evidence и разрешение владельца.

| Подсистема | Код / CI | Staging / runtime |
|---|---|---|
| PostgreSQL foundation, durable jobs | Реализовано в PR #245; CI checks есть | DB identity и staging migration state не подтверждены |
| Telegram/VK reliability | Idempotency, retry и unknown-outcome guards покрыты тестами | Требуется staging bot/DB/webhook acceptance |
| VK Catalog/outbox | Lease fencing, atomic finalization, duplicate/relink guards реализованы | Требуется migration readiness и controlled acceptance |
| Avito/Cian | Parser/Worker code и regression tests есть | Staging Worker выключен; CDP isolation не подтверждена |
| Cloud.ru Stage 3 | Media pipeline и read-only orphan planner в коде | Bucket/credentials/consumer и live acceptance не готовы |
| Второй Telegram bot | Identity/routing guards реализованы | Полный wiring и E2E не подтверждены |

## План закрытия блокеров

1. Ротация раскрытого Aiven credential.
2. Read-only proof of staging DB/queue identity.
3. Read-only preflight migrations 010/011; apply только с отдельным разрешением.
4. Chrome/CDP profile isolation proof.
5. Cloud.ru bucket/credentials и отдельно согласованный consumer plan.
6. Staging E2E основных flows и второго бота.
7. Rollout/rollback plan с exact SHA, schema state и approval gates.

## Стоп-условия

PR #245 остаётся Draft. Не выполнять merge, deploy, restart, env/secrets/webhook changes, migrations, DB/queue writes, Worker start, Cloud.ru writes/deletes или реальные Telegram/VK sends без отдельного явного разрешения. Не создавать Render Background Worker. Не запускать local staging Worker до подтверждения DB/queue identity и Chrome/CDP isolation.
