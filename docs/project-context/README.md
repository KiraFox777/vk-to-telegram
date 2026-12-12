# KiraF — текущий handoff

> **Перед началом любой инженерной сессии:** прочитать корневой [AGENTS.md](../../AGENTS.md), затем этот handoff и [регламент документации](../DOCUMENTATION_RULES.md). Выполнить bootstrap и preflight из AGENTS.md до любых действий.

> **Назначение:** за несколько минут восстановить состояние проекта и безопасно выбрать следующую инженерную задачу. Это основной документ передачи работы. Для точных live-значений GitHub всегда проверяйте PR #245.

## 1. Проект в двух словах

KiraF обрабатывает объявления с Youla, Avito и Cian, доставляет их в Telegram, поддерживает VK Catalog/outbox и внутренние командные сценарии. Система состоит из webhook/API приложения, PostgreSQL persistence и очередей, локального browser Worker для Avito/Cian, отдельных delivery paths и media pipeline.

Подробная схема: [ARCHITECTURE.md](ARCHITECTURE.md).

## 2. Где находится код

| Назначение | GitHub |
|---|---|
| Репозиторий | [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram) |
| Интеграционная ветка | [fix/telegram-legacy-callback-idempotency](https://github.com/KiraFox777/vk-to-telegram/tree/fix/telegram-legacy-callback-idempotency) |
| Главный интеграционный PR | [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245) |
| Базовая ветка PR | `main` |

Live PR #245 и GitHub branch ref перепроверены 2026-12-11: **Open, Draft, unmerged, mergeable**; base SHA `520cefa6468d58c83ef8972c2b5b9bd1fdc32329`. Перед этой документационной синхронизацией PR HEAD и branch HEAD совпадали на `9aef3ee97e800e49233d9225d42bf1fd1fd3e34a`; текущий HEAD после синхронизации — docs-only потомок этого code/test checkpoint. Для точного live SHA проверяйте PR #245 и GitHub Refs API. Непосредственный parent code commit — docs-only `b872e72df1d25c42610ad8e9616974d68b52bf2e`. Точная Git/CI-картина и привязка запусков к SHA ведётся в [GIT_STATE.md](GIT_STATE.md).

## 3. Что подтверждено кодом и CI

Последний code/test checkpoint: `9aef3ee97e800e49233d9225d42bf1fd1fd3e34a`. На этом точном SHA push run [48876992651](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48876992651) завершил `tests` успешно: **1029 passed, 11 skipped, 38 subtests passed**; `py_compile` для application/database/scripts modules — success. В push-run job `media-postgres` был **skipped**.

Отдельный PR run [48877004767](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48877004767) на том же SHA завершил `tests` и `media-postgres` успешно; Python suite дал те же результаты, disposable PostgreSQL 16 integration — **2 passed**. Это CI validation на disposable environment, а не staging acceptance.

Это **code/CI validation**, а не staging acceptance. Более ранние контрольные точки `54c6bbbbef7ad1654a5ca13cb459115bde2a5262` и `b872e72df1d25c42610ad8e9616974d68b52bf2e` являются предками текущего HEAD; полная Git/CI-история с run IDs находится в [GIT_STATE.md](GIT_STATE.md).

## 4. Состояние основных подсистем

| Подсистема | Состояние |
|---|---|
| PostgreSQL foundation и durable jobs | Реализованы в интеграционной ветке; staging identity и live schema требуют подтверждения |
| Telegram/VK webhook и delivery reliability | Основные idempotency, retry и unknown-outcome safeguards реализованы и покрыты тестами |
| VK Catalog/outbox | Реализованы lease fencing, atomic finalization, duplicate/relink/repeat safeguards; staging acceptance не завершён |
| Avito/Cian parser и Worker | Код и regression coverage есть; локальный staging Worker выключен, Chrome/CDP isolation не подтверждена |
| Cloud.ru Stage 3 media | Код и CI есть; runtime pipeline не принят и не активирован |
| Второй Telegram bot | Кодовые identity/routing guards есть; полный wiring и E2E не подтверждены |

Подробности: [архитектура](ARCHITECTURE.md), [риски](RISKS_AND_TODO.md), [тематические документы](RELEASE_READINESS_AND_NAVIGATION.md).

## 5. Открытые блокеры

1. **Aiven credential:** ранее раскрытый staging DATABASE_URL считать compromised до подтверждённой ротации и безопасного обновления зависимых secret stores.
2. **DB/queue identity:** read-only доказать, что Frankfurt webhook-owner и Worker API используют одну и ту же ожидаемую staging PostgreSQL/queue.
3. **Migrations:** live staging ledger для миграций 010 и 011 не подтверждён. Сначала read-only preflight; применение — только после отдельного разрешения.
4. **Chrome/CDP:** не подтверждена изоляция staging Chrome-профиля и соответствие CDP port ↔ user-data-dir.
5. **Cloud.ru:** нет подтверждённого private bucket/credentials и live acceptance. Media executor остаётся default-off; интеграция в Frankfurt Web Service не гарантирует постоянную работу, поскольку Free service может засыпать.
6. **Second bot:** требуется подтвердить service env, webhook owner, DB identity, роли и полный restart/recovery E2E.

Подробный список и зависимости: [RISKS_AND_TODO.md](RISKS_AND_TODO.md).

## 6. Обязательные ограничения

- PR #245 не сливать и не переводить из Draft без отдельного решения владельца.
- Не делать force push и не переписывать чужие изменения.
- Не менять Render workspace/configuration, secrets, webhooks, deploys или restarts.
- Render workspace «Алексей's workspace» — строго read-only.
- Не запускать local staging Worker, пока не закрыты DB/queue identity и Chrome/CDP ownership checks.
- Не создавать Render Background Worker.
- Не выполнять staging/production migrations, DB/queue writes, Cloud.ru PUT/DELETE, реальные Telegram/VK sends или VK публикации без отдельного разрешения.
- Не включать `MEDIA_SYNC_EXECUTOR_ENABLED`; он default-off.
- Не выводить секреты, DATABASE_URL, bot tokens или значения env в логи/документацию.

## 7. Следующий безопасный маршрут

1. Проверить live PR #245: state, Draft, base, head SHA и CI.
2. Выбрать один конкретный кодовый или документальный блокер; не запускать параллельные изменения той же ветки.
3. Для code changes — изменить узкую область, добавить regression tests, проверить diff и CI на exact SHA.
4. Для runtime blockers — сначала только read-only evidence; любые writes/activation требуют отдельного согласования.
5. После каждого завершённого блока обновить handoff, риски и changelog.

## 8. Инструкции для агентов и документация

- [AGENTS.md](../../AGENTS.md) — обязательный входной протокол, безопасность, preflight и формат отчёта.
- [DOCUMENTATION_RULES.md](../DOCUMENTATION_RULES.md) — единые правила ведения документации и источники истины.

## 9. Тематические документы

- [Git и PR](GIT_STATE.md)
- [Архитектура](ARCHITECTURE.md)
- [Риски и приоритеты](RISKS_AND_TODO.md)
- [Карта и release readiness](RELEASE_READINESS_AND_NAVIGATION.md)
- [Каталог VK rollout](CATALOG_VK_ROLLOUT_CHECKLIST.md)
- [Avito/Cian](AVITO_CIAN.md)
- [Worker и очереди](QUEUE_WORKER.md)
- [Telegram delivery reliability](TELEGRAM_DELIVERY_RELIABILITY.md)
- [Локальная настройка](LOCAL_SETUP.md)
- [История изменений](CHANGELOG.md)

Старые handoff, audit snapshots и task reports — исторические свидетельства на дату записи, а не текущий operational status.
