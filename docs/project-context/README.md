## Применение staging 010/011 — 2026-12-19

- [Запуск 50478454179](https://github.com/KiraFox777/vk-to-telegram/actions/runs/50478454179) на f31f6750e1bcea8e265ef2fe73cfd0a246010de4 проверил восстановление копии 14 таблиц в отдельный PostgreSQL 18, сохранил зашифрованный artifact 17306023135 и применил только 010/011. Повторный запуск migration runner подтвердил идемпотентность. Ledger содержит 11 миграций, pending/unknown/checksum mismatches отсутствуют.
- Encrypted backup скачан на Fomin в work/task002/database-backup/backup.zip и archive/staging.dump.cms. ZIP SHA-256 c77a6fb17af8c3924a0c71e03059a9095209147dc42d942890a7a44581a9c437 совпал с GitHub artifact digest. Локальная расшифровка проверена соответствующим закрытым ключом, получен PostgreSQL custom archive 918231 байт. Временный незашифрованный dump удалён.
- Весь workflow завершился failure на последнем schema audit из-за имён двух автоматически названных CHECK media_assets. Сами миграции уже применены. Аудитор ожидал media_assets_check и media_assets_check1; PostgreSQL 18 использует column-derived checksum name и media_assets_check для второго ограничения.
- Аудитор теперь нормализует только эту пару generated names на таблице media_assets. Определения и флаги validation сохраняются и проверяются прежними правилами. 67 целевых офлайн-тестов проходят, включая legacy names, другую таблицу и неполное/невалидированное ограничение.
- Read-only workflow получил необязательный strict_schema для повторного полного аудита на integration. Базу повторно мигрировать для этой проверки не требуется.
- Правила AGENTS.md обновлены также в main (656d588, журнал 54b8d25). Подтверждение уже разрешённых операций повторно не требуется.

## Разрешение на staging 010/011 и правила автономности — 2026-12-19

Владелец разрешил backup с проверкой восстановления и применение только миграций 010/011. Отдельно поручил убрать повторные подтверждения уже согласованных действий из AGENTS.md. Разрешения сохраняются между ходами, ограничения защиты секретов/чужих изменений и проверки изоляции остаются.

Migration workflow допускает integration #245 и выполняет backup public schema с согласованным PostgreSQL snapshot, восстановление во временный PostgreSQL 18 и сверку таблиц, row counts и migration ledger. Только после проверки архив шифруется OpenSSL CMS AES-256-GCM публичным recipient certificate и сохраняется в Actions artifact на 30 дней. Закрытый ключ находится только на Fomin в C:\Users\Sephi\Documents\Codex\2026-12-18\new-chat\work\task002\backup-key\private-key.pem. Его содержимое не выводить и не коммитить. Зашифрованный artifact необходимо скачать локально для долговременного хранения.

После сохранения backup повторяется read-only preflight, затем выполняются миграции с lock_timeout=5s/statement_timeout=60s, проверка идемпотентности и schema audit. Отдельные миграции транзакционны, но 010 может сохраниться при ошибке 011. Никаких автоматических DROP для отката.

## Проверка готовности staging schema — задание №002, 2026-12-19

Read-only workflow staging-aiven-readonly-check.yml теперь допускает ветку #245 fix/telegram-legacy-callback-idempotency и проверяет точный github.sha. На этой ветке запускается существующий preflight --mode apply-readiness, допускающий только 010/011 как неприменённые миграции и проверяющий checksum ledger, FK prerequisites и конфликты таблиц/индексов. На прежних разрешённых ветках сохранён строгий schema audit. Подтверждение запуска CHECK_STAGING_AIVEN_READONLY прежнее. Workflow не применяет миграции и не выдаёт разрешение на их применение.

### Подтверждённая готовность 010/011 — 2026-12-19

- Read-only запуск [50477467007](https://github.com/KiraFox777/vk-to-telegram/actions/runs/50477467007) на точном коде 89a33f13294d82f191512b0721aa3c66541885b8 завершился success. Подтверждены defaultdb/public/READ_ONLY=on и PREFLIGHT_READY для 010_catalog_vk_notification_outbox.sql и 011_media_ingestion.sql. Успех preflight означает совпадение ledger/checksums и прохождение проверок FK prerequisites/conflicts. Миграции не применялись.
- На том же SHA прошли GitHub Actions Python tests (50477386463) и Media migration PostgreSQL integration (50477386339). Локально на Windows/Python 3.14.6 прошли 50 тестов preflight и проверка YAML/read-only состава workflow.
- Изучены полные SQL 010/011. 010 создаёт catalog_vk_notification_outbox с индексами, 011 создаёт media_assets и media_sync_jobs с индексами. Прямых DROP/UPDATE/DELETE или backfill существующих объектов эти файлы не содержат. Ограничения FK и DDL могут брать блокировки, поэтому нужен ограниченный timeout и согласованное окно.
- План следующего этапа — проверить сохранённую резервную копию staging, повторить preflight на точном SHA, применить только согласованные 010/011, проверить повторный запуск и строгий schema audit. Миграции выполняются по отдельным транзакциям, поэтому при ошибке 011 миграция 010 может уже остаться применённой. После ошибки сверить ledger, не удалять новые таблицы автоматически.
- Резервная копия исходников из №001 не является копией Aiven. До записи нужна отдельная проверенная копия БД. Владельцу направлен отдельный запрос разрешения на backup + 010/011 согласно AGENTS.md.
- Staging-секреты по-прежнему находятся в защищённом GitHub/Render хранении. Локальная .env.staging не создана. Сквозная обработка и восстановление после рестарта остаются незавершёнными.

Причина изменения — run 50476673704 на main подключился к Aiven в READ ONLY, но отклонил уже существующий каталог и версии 003–009, неизвестные старому контракту main. Свежую готовность 010/011 нужно проверять именно относительно integration, без переноса DATABASE_URL на компьютер.

# KiraF — текущий handoff

> **Перед началом любой инженерной сессии:** прочитать корневой [AGENTS.md](../../AGENTS.md), затем этот handoff и [регламент документации](../DOCUMENTATION_RULES.md). Выполнить bootstrap и preflight из AGENTS.md до любых действий.

> **Назначение:** за несколько минут восстановить состояние проекта и безопасно выбрать следующую инженерную задачу. Это основной документ передачи работы. Для точных live-значений GitHub всегда проверяйте PR #245.

> **Последняя актуализация:** **2026-12-17** — создан тег `kiraf-development-baseline-2026-12-17` на историческом `main` (57dbc60). Актуальный `main` HEAD: `cf7508847018916744ea89409cfa76b572419865`. PR #245: Open/Draft/unmerged/mergeable=true, HEAD `575a9b66b06560756f85fd7de109a4ff9c95c48b`. PR #248: Open/Draft/unmerged, base `main`. PR #248 остаётся отдельным открытым Draft PR (#248), не слитым в main. Его отношение к интеграции PR #245 отдельно не определено; не считать его superseded без отдельного решения владельца.

## 1. Проект в двух словах

KiraF обрабатывает объявления с Youla, Avito и Cian, доставляет их в Telegram, поддерживает VK Catalog/outbox и внутренние командные сценарии. Система состоит из webhook/API приложения, PostgreSQL persistence и очередей, локального browser Worker для Avito/Cian, отдельных delivery paths и media pipeline.

Подробная схема: [ARCHITECTURE.md](ARCHITECTURE.md).

## 2. Где находится код

| Назначение | GitHub |
|---|---|
| Репозиторий | [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram) |
| Интеграционная ветка | [fix/telegram-legacy-callback-idempotency](https://github.com/KiraFox777/vk-to-telegram/tree/fix/telegram-legacy-callback-idempotency) |
| Основной PR | [#245](https://github.com/KiraFox777/vk-to-telegram/pull/245) — Open / Draft / unmerged, base `main`, HEAD `575a9b66b06560756f85fd7de109a4ff9c95c48b`, 912 commits ahead / 0 behind, 156 files, +39,741/−1,807, **mergeable=true** |
| Stacked PR | [#244](https://github.com/KiraFox777/vk-to-telegram/pull/244) — промежуточный stacked PR в ancestry #245, base `fix/vk-message-event-durable-idempotency`, head `fix/telegram-legacy-callback-idempotency` |
| main HEAD | `cf7508847018916744ea89409cfa76b572419865` (текущий live HEAD); baseline tag `kiraf-development-baseline-2026-12-17` указывает на исторический `main` commit `57dbc6065f526b91a5cc0d97257be49e88ad0801` |
| PR #246 | Merged: source `53dc530be74847da964e63dc338bf4272e06c17f`, merge `cbd8ecb586e3ad266553f7039b67e68b952e8997` |
| PR #247 | Merged: source `d268091b93122c91536d29602b6eb3a19a4fe80e`, merge `cf7508847018916744ea89409cfa76b572419865` |
| PR #211 | Open / Draft / unmerged / mergeable=false, base `main`, 2 files, 9 commits — старый docs PR, не переносить его diff |
| PR #204 / #205 | Open, не Draft, не merged, base `feature/postgres-foundation` — требуют отдельной проверки уникального diff |

### CI на точном PR #245 HEAD (`575a9b66b06560756f85fd7de109a4ff9c95c48b`)

- Run `49959673258`: Python tests **success**, `media-postgres` **success** (pull_request trigger)
- Run `49959673138`: Media migration PostgreSQL integration **success** (pull_request trigger)
- Run `49959663826`: Python tests **success** (push trigger)
- Это CI именно на PR #245 HEAD; не переносить результат на другой SHA и не объявлять staging/production acceptance

## 3. Текущая рабочая копия (user terminal snapshot, 2026-12-17)

> **Примечание:** нижеследующие цифры отражают состояние **после** документационной синхронизации. Снимок до синхронизации (7 modified, 59/47) сохранён в истории.

- Path: `D:\БОТ\GITgabClone\vk-to-telegram-pr245`
- Branch: `fix/telegram-legacy-callback-idempotency`
- HEAD: `575a9b66b06560756f85fd7de109a4ff9c95c48b` (PR #245 tip + apply-readiness preflight commit)
- `git status --short --branch`: ahead 14, **6 modified**, 5 untracked
- Staged diff: пуст
- Unstaged diff: **5 canonical docs changed** (documentation synchronization only; previous 1008/177 stat is stale and its origin in the current snapshot is unconfirmed; it does not describe the current local diff)

### Modified (committed in PR #245 — apply-readiness preflight, 2026-12-17)

- `.github/workflows/staging-postgres-migrate.yml`
- `scripts/preflight_staging_migrations_readonly.py`
- `tests/test_staging_migration_preflight.py`
- `docs/project-context/CATALOG_VK_ROLLOUT_CHECKLIST.md`
- `docs/project-context/RISKS_AND_TODO.md`
- `docs/project-context/CHANGELOG.md`

### Modified (user work, не коммичены, не в PR #245 remote)

- `docs/STAGING_DIAGNOSTICS_REGISTER.md`
- `docs/project-context/LOCAL_SETUP.md`
- `docs/project-context/SECOND_TELEGRAM_BOT_STAGING_WORKER_2026-11-30.md`
- `tests/test_app_team_auth.py`
- `tests/test_database.py`
- `tests/test_worker_config.py`
- `worker_config.py` — **локальный diff удаляет Oregon URL/service ID из allowlist; этого изменения нет в PR #245 remote HEAD**

### Untracked (user work)

- `probe.txt`, `scan_oregon.py`, `test_address_flow.py`, `test_normalize.py`, `test_normalize2.py`

> Эти файлы — пользовательская работа. Не редактировать, не удалять, не форматировать, не перемещать, не включать в документационный diff. Полный список — в [GIT_STATE.md](GIT_STATE.md).

Live PR #245 и GitHub branch ref: **Open, Draft, unmerged, mergeable=true**; base `main` (`cf7508847018916744ea89409cfa76b572419865`). Точный live HEAD всегда проверяйте в PR #245 и GitHub Refs API. Текущий локальный HEAD `575a9b66b06560756f85fd7de109a4ff9c95c48b` (PR #245 tip + apply-readiness preflight commit). Точная Git/CI-картина и привязка запусков к SHA ведётся в [GIT_STATE.md](GIT_STATE.md).

## 4. Что подтверждено кодом и CI

**Последний подтверждённый code/test checkpoint:** `575a9b66b06560756f85fd7de109a4ff9c95c48b` (2026-12-17). GitHub Actions runs [49959673258](https://github.com/KiraFox777/vk-to-telegram/actions/runs/49959673258) (pull_request), [49959673138](https://github.com/KiraFox777/vk-to-telegram/actions/runs/49959673138) (pull_request), [49959663826](https://github.com/KiraFox777/vk-to-telegram/actions/runs/49959663826) (push): Python tests success, `media-postgres` success. Windows-local execution и runtime acceptance не проверены.

**Предыдущий code/test checkpoint:** `0f02a7573ef3ba1b7de12af1030b2a6696864a2a` (2026-12-13). GitHub Actions run [49110505284](https://github.com/KiraFox777/vk-to-telegram/actions/runs/49110505284): **1034 passed, 11 skipped, 38 subtests passed**; `py_compile` success; `media-postgres` skipped.

Это **code/CI validation**, а не staging acceptance. Более ранние контрольные точки `54c6bbbbef7ad1654a5ca13cb459115bde2a5262` и `b872e72df1d25c42610ad8e9616974d68b52bf2e` являются предками текущего HEAD; полная Git/CI-история с run IDs находится в [GIT_STATE.md](GIT_STATE.md) и [CHANGELOG.md](CHANGELOG.md).

## 5. Состояние основных подсистем

| Подсистема | Состояние |
|---|---|
| PostgreSQL foundation и durable jobs | Реализованы в интеграционной ветке; staging identity и live schema требуют подтверждения |
| Telegram/VK webhook и delivery reliability | Основные idempotency, retry и unknown-outcome safeguards реализованы и покрыты тестами |
| VK Catalog/outbox | Реализованы lease fencing, atomic finalization, duplicate/relink/repeat safeguards; staging acceptance не завершён |
| Avito/Cian parser и Worker | Код и regression coverage есть; локальный staging Worker выключен, Chrome/CDP isolation не подтверждена |
| Cloud.ru Stage 3 media | Код и CI есть; runtime pipeline не принят и не активирован |
| Второй Telegram bot | Кодовые identity/routing guards есть; полный wiring и E2E не подтверждены |

Подробности: [архитектура](ARCHITECTURE.md), [риски](RISKS_AND_TODO.md), [тематические документы](RELEASE_READINESS_AND_NAVIGATION.md).

## 6. Открытые блокеры

1. **Aiven credential:** ранее раскрытый staging DATABASE_URL считать compromised до подтверждённой ротации и безопасного обновления зависимых secret stores.
2. **DB/queue identity:** read-only доказать, что Frankfurt webhook-owner и Worker API используют одну и ту же ожидаемую staging PostgreSQL/queue.
3. **Migrations:** live staging ledger для миграций 010 и 011 не подтверждён. Сначала read-only preflight; применение — только после отдельного разрешения.
4. **Chrome/CDP:** не подтверждена изоляция staging Chrome-профиля и соответствие CDP port ↔ user-data-dir.
5. **Cloud.ru:** нет подтверждённого private bucket/credentials и live acceptance. Media executor остаётся default-off; интеграция в Frankfurt Web Service не гарантирует постоянную работу, поскольку Free service может засыпать.
6. **Second bot:** требуется подтвердить service env, webhook owner, DB identity, роли и полный restart/recovery E2E.

Подробный список и зависимости: [RISKS_AND_TODO.md](RISKS_AND_TODO.md).

## 7. Обязательные ограничения

- PR #245 не сливать и не переводить из Draft без отдельного решения владельца.
- Не делать force push и не переписывать чужие изменения.
- Не менять Render workspace/configuration, secrets, webhooks, deploys или restarts.
- Render workspace «Алексей's workspace» — строго read-only.
- Не запускать local staging Worker, пока не закрыты DB/queue identity и Chrome/CDP ownership checks.
- Не создавать Render Background Worker.
- Не выполнять staging/production migrations, DB/queue writes, Cloud.ru PUT/DELETE, реальные Telegram/VK sends или VK публикации без отдельного разрешения.
- Не включать `MEDIA_SYNC_EXECUTOR_ENABLED`; он default-off.
- Не выводить секреты, DATABASE_URL, bot tokens или значения env в логи/документацию.

## 8. Следующий безопасный маршрут

1. Проверить live PR #245: state, Draft, base, head SHA и CI.
2. Выбрать один конкретный кодовый или документальный блокер; не запускать параллельные изменения той же ветки.
3. Для code changes — изменить узкую область, добавить regression tests, проверить diff и CI на exact SHA.
4. Для runtime blockers — сначала только read-only evidence; любые writes/activation требуют отдельного согласования.
5. После каждого завершённого блока обновить handoff, риски и changelog.

## 9. Инструкции для агентов и документация

- [AGENTS.md](../../AGENTS.md) — обязательный входной протокол, безопасность, preflight и формат отчёта.
- [DOCUMENTATION_RULES.md](../DOCUMENTATION_RULES.md) — единые правила ведения документации и источники истины.

## 10. Тематические документы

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

---

# Актуальная контрольная точка KiraF — 2026-12-12 (единый handoff для следующей сессии)

> **Этот блок — источник актуального состояния для новых чатов.** Исторические записи ниже сохранены намеренно, но даты/ветки/SHA из них не описывают текущее состояние, если расходятся с этим блоком и фактическим GitHub.

> **Навигация для следующей инженерной сессии:** сначала открой [Карту проекта и план выхода на стабильный релиз](RELEASE_READINESS_AND_NAVIGATION.md). В ней собраны ссылки на все ключевые документы, карта кода, текущие release gates, последовательность закрытия блокеров и правила продолжения. Это индекс; фактическое состояние веток/PR/CI всегда перепроверять в GitHub.

### Worker sending-lease heartbeat bound (2026-12-11)

- The team Worker API transitions jobs to `sending` with a 120-second lease. The local Worker previously allowed `AVITO_WORKER_LEASE_RENEW_SECONDS` up to 300 seconds, so a custom interval could exceed the sending lease and let an active delivery expire before its first heartbeat.
- The effective heartbeat interval is now clamped to 10–60 seconds. Added a regression test with a configured 300-second value; the effective interval remains 60 seconds.
- `docs/project-context/QUEUE_WORKER.md` records the relationship between the 60-second cap and the 120-second sending lease.
- CI on `e9edd64a2a8fe8bd40222eadb17469481f0932f1`: **768 passed, 10 skipped, 38 subtests passed; py_compile passed** (push run [48793424386](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48793424386); PR runs [48793432781](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48793432781) and [48793434276](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48793434276) success).

### Avito/Cian queue acknowledgement and error logging (2026-12-11)

- Cian acceptance acknowledgements now use the shared Telegram delivery classifier; ambiguous/rejected acknowledgements are logged without claiming the already-enqueued job failed.
- Unhandled Cian/Avito queue preparation failures now return retryable HTTP 503 rather than acknowledging the webhook and sending a potentially false "queue failed" message. Durable event-key uniqueness makes replay after a committed enqueue idempotent.
- Removed raw exception/traceback logging from the affected Telegram notice/queue paths; logs contain exception types only, avoiding Bot API URLs that embed the bot token.
- Regression tests cover unknown acknowledgement outcomes for both Cian and Avito.
- CI on `3452e6d5495d1c0d107bef173997457fbd3a74ab`: **767 passed, 10 skipped, 38 subtests passed; py_compile passed** (push run [48792568770](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48792568770); PR runs [48792580372](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48792580372) and [48792580596](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48792580596) success).

### Telegram listing editor redirect hardening (2026-12-11)

- Audited all 22 Telegram POST call sites in `telegram_listing_callbacks.py` (callback acknowledgements, editor updates, photo operations, and notifications) and routed them through one helper that forcibly sets `allow_redirects=False`.
- The helper rejects HTTP 3xx as an unconfirmed response instead of allowing callers to interpret a redirect as a successful Telegram API response.
- Regression tests cover the no-redirect default and explicit 307 rejection. No live Telegram calls were made.
- CI on `5b8c6825f6b238a29666e6430e22dfd3e254f325`: **765 passed, 10 skipped, 38 subtests passed; py_compile passed** (push run [48792001634](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48792001634); PR runs [48792009362](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48792009362) and [48792012116](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48792012116) success).

### VK private message retry safety (2026-12-11)

- In the VK `message_new` team path, a temporary authorization/database outage now returns `retry`, HTTP 503; it no longer gets acknowledged as `ok` before durable enqueue.
- Unhandled failures before queue commit (including URL-resolution failures) also request a VK retry. The event-key uniqueness constraint makes a retry after a successful enqueue idempotent and returns the same job.
- Once synchronous VK Youla delivery has entered the irreversible `sending` phase, unexpected errors are quarantined as `unknown` and acknowledged; they are never retried automatically.
- Regression tests cover authorization outage, URL-resolution outage, and the existing post-`sending` unknown-outcome behavior.
- CI on `a6b5fce2a01b223e31d1b08a5ea54b34c7e26d0b`: **763 passed, 10 skipped, 38 subtests passed; py_compile passed** (push run [48791301433](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48791301433); PR runs [48791311490](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48791311490) and [48791310253](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48791310253) success).

### Legacy VK publication evidence (2026-12-11)

- Duplicate and relink guards now also inspect non-empty vk_message_ids. Migration 009 deliberately leaves legacy vk_sent_at timestamps NULL when no reliable timestamp exists; persisted VK message IDs remain durable evidence that the source was previously published, even if a later repeat failure changed vk_status to error. Same-source repeats remain allowed; a different source URL for the same property remains blocked.
- Relink tests cover the legacy case where vk_sent_at is NULL and the current outbox/source status is error, but message IDs remain.
- CI: 761 passed, 10 skipped, 38 subtests; py_compile success.

### Catalog source relink guard (2026-12-11)

- Explicit relink of an existing source listing now serializes against the latest outbox row before locking the source row. It is rejected while a VK intent is pending/processing/sending/unknown, or if the source has sent/partial/unknown state or a non-null vk_sent_at. This prevents a relink from changing source_listings.property_id while a queued outbox still carries the old property_id, and prevents moving a source after its historical VK publication.
- Relink remains allowed for un-published terminal error/blocked records; a new explicit VK intent can then be created against the new property. Same-property updates and same-source repeat publication remain supported.
- Regression tests cover active outbox, historical publication timestamp, and legacy sent status. CI: 760 passed, 10 skipped, 38 subtests; py_compile success.

### Webhook authorization diagnostics (2026-12-11)

- Telegram team authorization now logs start and elapsed milliseconds on successful authorization, and logs the exception type on unavailable auth. It does not log tokens, user IDs, or authorization payloads.
- CI: 757 passed, 10 skipped, 38 subtests; py_compile success.

### Catalog VK duplicate-history guard (2026-12-11)

- Duplicate checks across different source URLs for the same property now include source_listings.vk_sent_at IS NOT NULL, in addition to current status/outbox state. A previous successful publication therefore remains a duplicate blocker even if a later explicit repeat attempt for that same source ends in retryable/terminal error and changes vk_status to error. Repeats for the same source listing remain allowed.
- Applied to get_property_vk_publications(), claim_source_listing_vk_delivery() and claim_next_catalog_vk_delivery(); SQL tests now model the prior publication with current status error.
- CI: 757 passed, 10 skipped, 38 subtests; py_compile success.

### Lease fencing and startup warmup (2026-12-11)

- Lease deadlines and expiry checks in team_jobs.py and team_events.py now use PostgreSQL clock_timestamp(), not transaction-stable NOW(). This ensures a transaction that waited on a row/advisory lock cannot validate or renew a lease using a stale transaction-start timestamp. property_catalog.py already used wall-clock lease checks.
- app.py warms PostgreSQL drivers synchronously during module startup before request dispatch. This imports libraries only and opens no DB connection; the staging dependency probe remains read-only/backgrounded.
- Targeted SQL contract tests updated. CI: 757 passed, 10 skipped, 38 subtests; py_compile success.

### Cian и staging worker follow-up (2026-12-11)

- Cian loader теперь может восстановить исходную страницу объявления после ручного прохождения challenge в другой вкладке того же Chrome context: challenge в соседней вкладке должен быть реально обнаружен до перехода в ready; затем исходная страница перезагружается один раз с wait_until=commit. CAPTCHA не обходится и не решается автоматически.
- Worker config теперь распознаёт Frankfurt acceptance Render service только при точном соответствии RENDER_SERVICE_ID и RENDER_SERVICE_URL; произвольное смешивание staging service IDs/URLs отклоняется. Это только конфигурационная поддержка; сервис не перезапускался и не деплоился.
- Regression tests покрывают другой Cian tab и точную привязку acceptance service identity. CI: 756 passed, 10 skipped, 38 subtests; py_compile success.

### Последнее исправление — Telegram redirect safety (2026-12-11)

- В app._telegram_post_state() и team_worker_api._telegram_post_state() по умолчанию отключено автоматическое следование HTTP redirects; ответы 3xx классифицируются как unknown, чтобы не допустить повторной отправки после неоднозначного результата.
- В app._telegram_delivery_state() 3xx также fail-closed; подтверждённый Telegram JSON rejection при HTTP 4xx/5xx сохраняет прежнюю классификацию, не превращая известный отказ в unknown.
- vk_database._telegram_send() теперь по умолчанию не следует redirects; явное значение параметра по-прежнему может переопределить поведение, но стандартный путь безопасен.
- Regression tests покрывают 307 в webhook/Worker и default policy VK-draft sender. Это не означает, что все прямые requests.post в legacy app.py уже централизованы: оставшиеся legacy call sites требуют отдельного инвентарного аудита.
- CI на 5627059ba645766ec87a1c10a7dd7d4bdc30a073: 752 passed, 10 skipped, 38 subtests passed; py_compile success. 10 skipped включают opt-in PostgreSQL acceptance tests.

### Где находится работа сейчас (2026-12-17 baseline snapshot)

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Live `main`: `cf7508847018916744ea89409cfa76b572419865` (текущий HEAD). Baseline tag `kiraf-development-baseline-2026-12-17` указывает на исторический `main` commit `57dbc6065f526b91a5cc0d97257be49e88ad0801`. Перед любым действием HEAD перепроверять в GitHub.
- Главный cumulative integration candidate: [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245), branch `fix/telegram-legacy-callback-idempotency`, base `main`, Open / Draft / unmerged. GitHub сообщает `mergeable=true`; требуется ancestry/conflict review и line-level review перед любым merge. Live head `575a9b66b06560756f85fd7de109a4ff9c95c48b`; 912 commits ahead / 0 behind, 156 changed files, +39,741/−1,807. На этом SHA: Python tests success, `media-postgres` success (pull_request + push triggers). Это CI, не staging acceptance.
- [PR #248](https://github.com/KiraFox777/vk-to-telegram/pull/248) — docs-only: добавляет FAST/FULL bootstrap modes в `DOCUMENTATION_RULES.md`. Open / Draft / unmerged, base `main`. PR #248 остаётся отдельным открытым Draft PR (#248), не слитым в main. Его отношение к интеграции PR #245 отдельно не определено; не считать его superseded без отдельного решения владельца.
- [PR #246](https://github.com/KiraFox777/vk-to-telegram/pull/246) — документационный baseline (`AGENTS.md`, `DOCUMENTATION_RULES.md`, root README и навигация), merged в `main` commit `cbd8ecb586e3ad266553f7039b67e68b952e8997`; исходный head `53dc530be74847da964e63dc338bf4272e06c17f`, 5 файлов.
- [PR #247](https://github.com/KiraFox777/vk-to-telegram/pull/247) — follow-up handoff/Git/risk docs, merged в `main` merge commit `cf7508847018916744ea89409cfa76b572419865` (предок текущего main).
- [PR #211](https://github.com/KiraFox777/vk-to-telegram/pull/211) — старый docs-only Draft PR, Open / unmerged, head `7948d88cf708a96cdc332b58929163e64b76a588`, base SHA `271b4f3574d385ac5ca120f55f72794f7716cb3e`, mergeable=false. Не переносить содержимое.
- `feature/postgres-foundation` — более ранняя foundation/staging ветка; не путать с `main` и cumulative branch #245.
- Локальная Windows-папка: пользователь сообщил снимок `D:\БОТ\GITgabClone\vk-to-telegram-main` на ветке `safety/cian-local-preservation`, HEAD `118a0f0783b0303c9b16ab6eb65300532bbb78b8`. Незакоммиченные файлы: `M cian_parser.py`, `M tests/test_cian_parser.py`; untracked: `cian_parser.py.backup_before_access_validation`, `start_cian_chrome.bat`, `start_cian_chrome_pr99_test.bat`. Это пользовательский snapshot, не live inspection из текущей среды. Не переключать ветки, не stash/clean/reset и не изменять эти файлы.
- Локальная ветка `main` ранее сообщалась на SHA `57dbc6065f526b91a5cc0d97257be49e88ad0801`. Live compare текущего GitHub `main` с этим SHA показывает `main` ahead by 436 / behind by 0; прежнее сообщение `behind 10` было сделано на более раннем remote snapshot и больше не является актуальным. Перед любыми локальными действиями запросить свежие `git fetch`/status отдельно, не синхронизировать автоматически.

### Карта активных веток и PR — назначение

В таблице перечислены все PR-ветки cumulative chain, а не только диапазоны номеров. Их Draft/open статус не означает, что каждая ветка должна отдельно попасть в main: интегрировать следует cumulative PR #245 после review.

| PR | Ветка | За что отвечает | Отношение к #245 |
|---|---|---|---|
| #245 | `fix/telegram-legacy-callback-idempotency` | Главная cumulative integration ветка: PostgreSQL foundation, Worker, catalog/VK outbox, migrations/preflight, webhook/callback reliability. | Draft, Open, не слит; текущая рабочая ветка. |
| #208 | `fix/cian-cdp-navigation-polling` | Ограниченное ожидание навигации Cian и polling readiness. | В ancestry #245. |
| #209 | `diagnostics/cian-blank-page-poll-snapshots` | Диагностика blank-page/ServicePipe; фиксация main-document response после ручного refresh; удалён доказанно проблемный глобальный заголовок. | В ancestry #245. |
| #210 | `fix/worker-lease-retry-cian-stability` | Worker lease heartbeat retry/backoff, lost-claim recovery и Cian integration follow-up. | В ancestry #245. |
| #215 | `fix/catalog-vk-outbox-partial-conflict` | Conflict target для partial unique index VK outbox. | В ancestry #245. |
| #216 | `fix/catalog-vk-draft-lease-conflict` | Защита persistent draft от перезаписи устаревшим lease finisher. | В ancestry #245. |
| #217 | `fix/catalog-vk-outbox-lease-fencing` | Fencing outbox status writes по текущему живому lease. | В ancestry #245. |
| #218 | `fix/catalog-vk-outbox-attempt-accounting` | Корректный учёт retry/send attempts. | В ancestry #245. |
| #219 | `fix/catalog-vk-sending-lease-heartbeat` | Продление VK sending lease во время долгой отправки. | В ancestry #245. |
| #220 | `fix/catalog-vk-exhausted-processing-recovery` | Recovery exhausted expired processing rows; sending остаётся unknown. | В ancestry #245. |
| #221 | `fix/catalog-vk-final-status-atomicity` | Атомарная финализация outbox и source listing. | В ancestry #245. |
| #222 | `fix/catalog-vk-notice-ack-validation` | Проверка Telegram owner-notice acknowledgement. | В ancestry #245. |
| #225 | `feat/catalog-vk-durable-notifications` | Durable Telegram owner-notification outbox для VK/catalog событий. | В ancestry #245. |
| #229 | `fix/staging-driver-warmup-restacked-2026-12-10` | Warm up PostgreSQL drivers до startup probe; integration fixes. | В ancestry #245. |
| #230 | `feat/staging-migration-readonly-preflight-restacked-2026-12-10` | Read-only preflight для staging migrations. | В ancestry #245. |
| #231 | `fix/staging-preflight-null-source-conflicts` | Не считать NULL source IDs ложными migration conflicts. | В ancestry #245. |
| #232 | `fix/staging-preflight-column-prerequisites` | Проверка prerequisites для требуемых columns. | В ancestry #245. |
| #234 | `fix/staging-preflight-notification-fk-contract-restacked` | FK prerequisites notification outbox; successor закрытого #233. | В ancestry #245. |
| #235 | `fix/staging-preflight-single-column-fk-check` | Отклонение composite FK targets там, где ожидается single-column FK. | В ancestry #245. |
| #236 | `fix/catalog-vk-enqueue-lock-order` | Единый advisory/source lock order; предотвращение enqueue/finalization deadlocks. | В ancestry #245. |
| #237 | `fix/incoming-event-legacy-sending-quarantine` | Quarantine старых incoming events в sending без claim token. | В ancestry #245. |
| #238 | `fix/telegram-fallback-event-key-scope` | Scope Telegram fallback event keys по chat, а не только message ID. | В ancestry #245. |
| #239 | `fix/team-queue-null-lease-recovery` | Recover NULL processing leases; NULL sending leases переводить в unknown. | В ancestry #245. |
| #240 | `fix/webhook-retry-on-queue-enqueue-failure` | Retry webhook delivery при uncertain durable enqueue. | В ancestry #245. |
| #241 | `fix/incoming-event-retryable-pre-send-failures` | Retry synchronous Youla/webhook pre-delivery failures; active-processing duplicate остаётся retryable. | В ancestry #245. |
| #242 | `fix/vk-wall-post-durable-idempotency` | Durable idempotency public VK wall posts по group ID + post ID. | В ancestry #245. |
| #243 | `fix/vk-message-event-durable-idempotency` | Durable idempotency private VK message_event с проверкой event/peer identity. | В ancestry #245. |
| #244 | `fix/telegram-legacy-callback-idempotency` | Защита legacy Telegram callbacks от webhook replay; stable callback ID + sender identity. | В ancestry #245. |

**Другие открытые ветки вне cumulative PR #245:**
- [PR #204](https://github.com/KiraFox777/vk-to-telegram/pull/204), `fix/catalog-vk-outbox-send-retry-limit` — отдельная работа по retry limit/attempt accounting; не считать автоматически включённой.
- [PR #205](https://github.com/KiraFox777/vk-to-telegram/pull/205), `test/add-object-atomic-enqueue-recovery` — Add Object outbox atomic enqueue/recovery. Критические изменения перенесены в #245, но ветка не влита целиком; нужна отдельная сверка оставшегося уникального diff.
- [PR #211](https://github.com/KiraFox777/vk-to-telegram/pull/211), `docs/current-ops-checkpoint-2026-12-10` — отдельная документационная ветка в main, не входит в #245.

**Закрытые / заменённые этапы:** #233 заменён successor #234; #228 заменён restacked #230; #227/#226 заменены #229. Не восстанавливать старые ветки без сравнения их diff и актуального PR ancestry.

### Что уже сделано в cumulative stack

- PostgreSQL team queue / durable incoming events: lease fencing, idempotent enqueue, восстановление после потерянного HTTP claim response, retryable pre-send failure, разделение active-processing duplicate и terminal/sending duplicate.
- Webhook idempotency: публичные VK wall posts, private VK message events и legacy Telegram callbacks защищены durable claims; неопределённый внешний исход переводится в `unknown`, а не автоматически повторяется.
- Catalog/VK outbox: fencing владельца/lease, корректный attempt accounting, heartbeat длительных отправок, транзакционная финализация outbox + source listing + persistent draft, восстановление expired processing/sending и безопасная обработка notification outbox.
- Повторная VK публикация: в пределах 24 часов допускается edit только при неизменном числе текстовых частей и успешной подготовке фотографий; неоднозначный edit не запускает новую публикацию; после 24 часов создаётся новая публикация. При неизвестном предыдущем состоянии — fail closed.
- Staging migrations: read-only preflight проверяет prerequisites/FK/columns; migration workflow manual-only, требует точную typed confirmation и проверку staging Aiven target. Миграции не запускаются автоматически по push.
- Cian/Worker: bounded navigation/readiness polling, сохранение настоящего main-document HTTP response после ручного refresh, удаление глобального `Upgrade-Insecure-Requests`, ограниченное восстановление Worker lease heartbeat при transient network/5xx и backoff внешнего claim loop.
- Диагностика Telegram webhook: исправлена очистка Bot API URL/token/control characters в `last_error_message`; добавлен regression test на ранее найденный переэкранированный regex.
- Основные тесты и mock/unit coverage добавлены к каждому этапу. Это не доказывает runtime acceptance на реальной staging инфраструктуре.

### Последние проверки GitHub Actions

- PR #245 code HEAD `a062be4cf7db1d91e30d1b64a0fe33a82d720291`: 3 checks `tests` success; 3 `media-postgres` checks success; 1 `media-postgres` skipped. Эти проверки привязаны к указанному HEAD; skipped job не считается acceptance.
- PR #246 documentation HEAD `53dc530be74847da964e63dc338bf4272e06c17f`: оба GitHub Actions checks `tests` completed / success. Это CI на документационном commit; не staging/production validation.
- PR #211 HEAD `7948d88cf708a96cdc332b58929163e64b76a588`: два `tests` checks success, но это не устраняет устаревшую base и конфликты его документационного diff.
- Локальные тесты в рамках этого документационного прохода не запускались. Не переносить результаты CI с одного SHA на другой.
- CI не доказывает staging/production readiness.

### Что делает текущий инженерный проход

Работа ведётся как cumulative reliability/release-readiness review, не как серия несвязанных маленьких PR:

- Render: часть HTTP 503 коррелировала с PostgreSQL pool timeout; Free idle spin-down — отдельный фактор. Первопричина Aiven connection failures не установлена.

## Staging gate — не запускать Worker (наблюдения от 2026-12-10, Task 016)

> **Нижеследующие наблюдения датированы 2026-12-10 (Task 016 — Render staging runtime audit). Они не являются актуальным состоянием без повторной live-проверки.**

Последний предоставленный read-only preflight (2026-12-10) показал Aiven staging DB connected, 41 job в `done` и одну просроченную `processing` job. Её lease принадлежал `local-listing-worker-staging-42ce820cd4be`, но отсутствие живого владельца и итог Telegram-доставки не подтверждены. Очередь была помечена BLOCKED. Не сбрасывать эту job и не запускать staging Worker до подтверждения владельца/исхода доставки.

Отдельно не доказано, что webhook-owner и Frankfurt Worker API смотрят в один и тот же Aiven database identity. CDP 9224 не был доступен в аудите 2026-12-10; два локальных MAIN Worker процесса наблюдались ранее. Эти блокеры требуют read-only перепроверки перед контролируемым E2E.

## Текущие правила безопасности

- Никаких merge, deploy, restart, webhook changes, queue/DB writes или реальных Telegram/VK отправок без отдельного разрешения.
- `POST /team-worker/claim` — мутация, не health check.
- Истёкший `sending` нельзя автоматически повторять: результат внешней доставки может быть неизвестен.
- CAPTCHA решается вручную в видимом Chrome; не автоматизировать обход защиты.
- Сохранять локальные пользовательские изменения и открытые Chrome-профили.

Подробности: [AVITO_CIAN.md](AVITO_CIAN.md), [QUEUE_WORKER.md](QUEUE_WORKER.md), [RISKS_AND_TODO.md](RISKS_AND_TODO.md), [Task 015](../agent-tasks/reports/015-cian-cdp-live-tests-and-cors-header-2026-12-10.md), [Task 016](../agent-tasks/reports/016-render-staging-runtime-audit-2026-12-10.md), [Task 017](../agent-tasks/reports/017-worker-lease-retry-and-cian-stability-2026-12-10.md).

---

# Историческая контрольная точка — 2026-12-07

- [Task 016 — Render staging runtime audit](../agent-tasks/reports/016-render-staging-runtime-audit-2026-12-10.md) — current Render topology, staging logs, and E2E stop conditions.

Для текущего состояния парсеров и браузеров читать [AVITO_CIAN.md](AVITO_CIAN.md), для открытых рисков и следующих шагов — [RISKS_AND_TODO.md](RISKS_AND_TODO.md). Ранее указанный файл `STAGING_RUNTIME_CHECKPOINT_2026-12-07.md` отсутствует в текущем дереве репозитория; его содержимое не реконструировалось и не используется как источник.

---

# Актуальная контрольная точка — 2026-12-04

Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).

- Рабочая интеграционная база: `feature/postgres-foundation`.
- Последний функциональный merge: PR #187, commit `4bc6fbd22884eb4ef5440df6bbec6eb9e99680e0` — извлечение Avito price meta больше не зависит от порядка HTML-атрибутов. PR #185 ранее исправил Unicode decoding JSON fallback; PR #184/#186 синхронизировали документацию.
- Последние Avito этапы в базе: PR #177 — переносимая конфигурация Chrome; PR #180 — сохранение HTML/screenshot диагностики только по явному opt-in; PR #183 — две синтетические HTML fixtures и 11 регрессионных тестов.
- PR #183 затронул только fixtures, tests и документацию; production `avito_parser.py` не менялся.
- Три проверки CI на PR #183 завершились успешно до merge. Post-merge workflow на merge commit запускался отдельно и на момент этой записи ещё был в очереди; это не меняет успешный pre-merge gate.
- PR #185 прошёл все 3 CI checks до merge; post-merge checks на merge commit выполняются отдельно. PR #183 и #184 также прошли pre-merge CI.
- Runtime/E2E Avito/Cian после этих изменений не выполнялся. Chrome/Playwright, Worker, Render, БД и внешние API в рамках этих этапов не запускались.
- Локальная Windows-копия и её stash не изменялись через GitHub. Не выполнять reset/clean/stash drop и не перезаписывать локальные файлы.
- Реальные проверки Avito/Cian — только в отдельно согласованное окно, с включённым VPN; CAPTCHA/challenge решается вручную.

Сначала читать [AVITO_CIAN.md](AVITO_CIAN.md) и [AVITO_DIAGNOSTICS_OPT_IN_2026-12-04.md](AVITO_DIAGNOSTICS_OPT_IN_2026-12-04.md). Для полного статуса интеграционной ветки и старых этапов см. [GIT_STATE.md](GIT_STATE.md), [CHANGELOG.md](CHANGELOG.md) и [RISKS_AND_TODO.md](RISKS_AND_TODO.md).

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
| Opt-in HTML/screenshot диагностика Avito | [AVITO_DIAGNOSTICS_OPT_IN_2026-12-04.md](AVITO_DIAGNOSTICS_OPT_IN_2026-12-04.md) |
| **План постоянного Chrome Cian через CDP (следующая задача)** | [CIAN_CDP_ARCHITECTURE.md](CIAN_CDP_ARCHITECTURE.md) |
| **Свежая диагностика Cian / ServicePipe, 14–17 ноября** | [CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md](CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md) |
| **Свежие live-тесты Cian CDP и подтверждённая CORS-ошибка заголовка, 10 декабря** | [015-cian-cdp-live-tests-and-cors-header-2026-12-10.md](../agent-tasks/reports/015-cian-cdp-live-tests-and-cors-header-2026-12-10.md) |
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
- Сохранены две независимые VK-панели: подготовка поста на стену и добавление в VK database.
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