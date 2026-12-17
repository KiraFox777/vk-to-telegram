# KiraF — Карта проекта и готовности

> Назначение: единая навигационная карта для следующих инженерных сессий. Документ помогает быстро найти первоисточник, восстановить состояние проекта и продолжить работу без повторного полного аудита. Это индекс и план исполнения, а не замена тематическим документам.
>
> Последняя редакционная сверка: **2026-12-17**. Baseline tag `kiraf-development-baseline-2026-12-17` created on `main` at `57dbc60`. Все изменяемые сведения о ветках, PR, CI и runtime необходимо перепроверять по live-источникам перед действием.

## 1. Быстрый старт для следующего часа

Перед любой инженерной работой выполнить bootstrap из [AGENTS.md](../../AGENTS.md): прочитать корневой README, текущий handoff, [DOCUMENTATION_RULES.md](../DOCUMENTATION_RULES.md), проверить live GitHub и рабочее дерево, затем открыть документ нужной подсистемы.

Прочитать в указанном порядке:

1. [Project Context README](README.md) — актуальный handoff, текущая контрольная точка, запреты и состояние работы.
2. **Этот документ** — карта документов, компонентов, release-последовательности и чек-лист продолжения.
3. [GIT_STATE.md](GIT_STATE.md) — ветки, PR, ancestry, GitHub baseline и правила работы с клонами.
4. [RISKS_AND_TODO.md](RISKS_AND_TODO.md) — открытые риски, блокеры и история их устранения.
5. [ARCHITECTURE.md](ARCHITECTURE.md) — текущая архитектура, runtime paths и границы гарантий.
6. Тематический документ под конкретный блокер (см. таблицу ниже).
7. [CHANGELOG.md](CHANGELOG.md) — история изменений, если нужно выяснить, когда и почему появилось поведение.

**Не перечитывать весь CHANGELOG и весь README при каждом продолжении.** Сначала определить блокер по этому индексу, открыть только связанные тематические документы/отчёты, затем сверить соответствующий код и тесты.

### Обязательная live-проверка перед началом

- Открыть [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245): state, Draft, base, head branch, точный HEAD SHA, changed files, commits, checks.
- Проверить, не изменились ли main HEAD и PR #245 HEAD; не полагаться на SHA, записанные в старых handoff.
- Убедиться, что PR #245 всё ещё единственный cumulative integration target; проверить ancestry и отдельно оставшиеся ветки #204, #205, #211.
- Не считать зелёный CI доказательством staging/runtime/production readiness.
- Проверить фактические Render service IDs/URLs и DB identity только read-only, не раскрывая секреты.

## 2. Источник истины и Git-карта

Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).

| Объект | Подтверждённое назначение / состояние | Где проверить |
|---|---|---|
| Инструкции coding agents | Обязательный bootstrap, preflight, безопасность и формат отчёта. | [AGENTS.md](../../AGENTS.md) |
| Правила документации | Владельцы источников истины, evidence/status labels и checklist. | [DOCUMENTATION_RULES.md](../DOCUMENTATION_RULES.md) |
| `main` | Стабильная базовая ветка. На **2026-12-17** live HEAD: `cf7508847018916744ea89409cfa76b572419865`; baseline tag `kiraf-development-baseline-2026-12-17` указывает на исторический commit `57dbc6065f526b91a5cc0d97257be49e88ad0801`. Перед действием всегда перепроверять live. | [GitHub main](https://github.com/KiraFox777/vk-to-telegram/tree/main), [GIT_STATE](GIT_STATE.md) |
| `fix/telegram-legacy-callback-idempotency` | Текущая cumulative integration branch. | [Branch](https://github.com/KiraFox777/vk-to-telegram/tree/fix/telegram-legacy-callback-idempotency) |
| [PR #246](https://github.com/KiraFox777/vk-to-telegram/pull/246) | **Merged** into `main` at `cbd8ecb586e3ad266553f7039b67e68b952e8997`; governance baseline (`AGENTS.md`, documentation rules, root README and navigation). | PR #246 |
| [PR #247](https://github.com/KiraFox777/vk-to-telegram/pull/247) | **Merged** — source HEAD `d268091b93122c91536d29602b6eb3a19a4fe80e`, merge commit `cf7508847018916744ea89409cfa76b572419865` (текущий `main` HEAD). | PR #247 |
| [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245) | Open / Draft / unmerged; cumulative PostgreSQL, Worker, Cian, Catalog/VK Outbox и webhook/callback idempotency integration candidate. HEAD `575a9b66b06560756f85fd7de109a4ff9c95c48b`, base `main` (`cf750884...`), 912 ahead / 0 behind, 156 files, +39,741/−1,807, **mergeable=true**. | Live PR for exact HEAD, diff and CI. |
| `feature/postgres-foundation` | Более ранняя foundation/staging ветка; не путать с main и текущей integration branch. | [GIT_STATE](GIT_STATE.md) |
| [PR #204](https://github.com/KiraFox777/vk-to-telegram/pull/204) | Отдельная ветка retry limit/attempt accounting; проверить уникальный diff, не считать автоматически включённым. | PR #204 + compare с #245 |
| [PR #205](https://github.com/KiraFox777/vk-to-telegram/pull/205) | Add Object atomic enqueue/recovery; критические части портированы, но ветка не влита целиком. Сверить остаточный diff отдельно. | PR #205 + compare с #245 |
| [PR #211](https://github.com/KiraFox777/vk-to-telegram/pull/211) | Старый docs-only Draft PR на base SHA `271b4f3…`, mergeable=false; README/RISKS diff не является актуальным источником состояния. | Rebase and reconcile before any merge consideration. |

### Исторический снимок 2026-12-17 (baseline)

`main` HEAD `cf7508847018916744ea89409cfa76b572419865` (текущий live HEAD). Baseline tag `kiraf-development-baseline-2026-12-17` указывает на исторический `main` commit `57dbc6065f526b91a5cc0d97257be49e88ad0801`. PR #245 Open / Draft / unmerged at `575a9b66b06560756f85fd7de109a4ff9c95c48b` (912 commits ahead / 0 behind, 156 changed files, +39,741/−1,807); GitHub `mergeable=true`. PR #246, #247 — merged. PR #248 (docs-only FAST/FULL) Open / Draft / unmerged, base `main`. PR #248 остаётся отдельным открытым Draft PR (#248), не слитым в main. Его отношение к интеграции PR #245 отдельно не определено; не считать его superseded без отдельного решения владельца. PR #211 остался на старом `271b4f3…` main и не mergeable. CI на точном PR #245 HEAD `575a9b6...`: Python tests success, `media-postgres` success (pull_request + push). CI не является staging acceptance.

## 3. Навигация: какой документ открыть под какую задачу

| Если задача про… | Сначала открыть | Затем / подтверждение |
|---|---|---|
| Общее состояние, что сделано и что дальше | [README.md](README.md) | Этот документ, [RISKS_AND_TODO](RISKS_AND_TODO.md) |
| Ветки, PR, ancestry, безопасная синхронизация | [GIT_STATE.md](GIT_STATE.md) | PR #245, compare commits |
| Архитектура и полный путь данных | [ARCHITECTURE.md](ARCHITECTURE.md) | Кодовые модули из раздела 4 |
| Release blockers и приоритеты | [RISKS_AND_TODO.md](RISKS_AND_TODO.md) | Связанные task reports |
| История изменений | [CHANGELOG.md](CHANGELOG.md) | PR/commit/CI ссылки в записях |
| Legacy Worker, PostgreSQL team queue, lease, heartbeat, claim/retry | [QUEUE_WORKER.md](QUEUE_WORKER.md) | `avito_worker.py`, `team_worker_api.py`, `team_jobs.py`, `team_events.py`, тесты |
| Avito/Cian, Chrome, Playwright, CDP, CAPTCHA, профили | [AVITO_CIAN.md](AVITO_CIAN.md) | [Task 015](../agent-tasks/reports/015-cian-cdp-live-tests-and-cors-header-2026-12-10.md), [Task 017](../agent-tasks/reports/017-worker-lease-retry-and-cian-stability-2026-12-10.md) |
| Telegram delivery outcomes, неизвестный результат, retry/fallback | [TELEGRAM_DELIVERY_RELIABILITY.md](TELEGRAM_DELIVERY_RELIABILITY.md) | [ARCHITECTURE](ARCHITECTURE.md), `app.py`, `team_worker_api.py`, `vk_database.py`, тесты |
| VK Catalog, outbox, lease fencing, duplicate/relink/repeat publication, owner notices | [CATALOG_VK_ROLLOUT_CHECKLIST.md](CATALOG_VK_ROLLOUT_CHECKLIST.md) | [RISKS_AND_TODO](RISKS_AND_TODO.md), `property_catalog.py`, migration 009/010, тесты |
| PostgreSQL migration/preflight/schema/FK/checksum | [CATALOG_VK_ROLLOUT_CHECKLIST.md](CATALOG_VK_ROLLOUT_CHECKLIST.md) | `scripts/preflight_staging_migrations_readonly.py`, `scripts/check_staging_schema_readonly.py`, `migrations/` |
| Render topology, staging service, DB ownership, timeouts | [Task 016](../agent-tasks/reports/016-render-staging-runtime-audit-2026-12-10.md) | [README current handoff](README.md), [RISKS_AND_TODO](RISKS_AND_TODO.md) |
| Youla parser / district resolver / delivery | [ARCHITECTURE](ARCHITECTURE.md), [TELEGRAM_DELIVERY_RELIABILITY](TELEGRAM_DELIVERY_RELIABILITY.md) | `youla_parser.py`, shared resolver, incoming event path, тесты |
| Локальная Windows-среда, Chrome profiles, команды и пути | [LOCAL_SETUP.md](LOCAL_SETUP.md) | [AVITO_CIAN](AVITO_CIAN.md); не менять пользовательские worktrees/profiles без разрешения |
| Задачи и отчёты 10–11 декабря | [Task 015](../agent-tasks/reports/015-cian-cdp-live-tests-and-cors-header-2026-12-10.md), [Task 016](../agent-tasks/reports/016-render-staging-runtime-audit-2026-12-10.md), [Task 017](../agent-tasks/reports/017-worker-lease-retry-and-cian-stability-2026-12-10.md) | [CHANGELOG](CHANGELOG.md), [RISKS_AND_TODO](RISKS_AND_TODO.md) |

## 4. Карта кода: где искать реализацию

Пути ниже — навигационные ориентиры; перед правкой сверить наличие/переименование файлов в актуальном PR HEAD.

| Подсистема | Основные файлы / символы | Что проверять |
|---|---|---|
| Flask/webhook/API | `app.py` | Telegram/VK ingress, enqueue, delivery classification, webhook handlers, startup |
| Legacy in-memory queue | `avito_queue.py` | Старый `/worker/*` путь; не смешивать с durable PostgreSQL queue |
| Local parser Worker | `avito_worker.py`, `worker_config.py` | Выбор queue mode, polling, claim/heartbeat/complete/fail, catalog drainer, service identity |
| Durable team Worker API | `team_worker_api.py`, `team_jobs.py`, `team_events.py` | Claim/lease fencing, event idempotency, retryable pre-send errors, unknown outcome |
| Avito | `avito_parser.py`, browser loader | Extraction, media, fixtures, parser regression |
| Cian | `cian_parser.py`, Playwright/CDP loader | Main-document response, ServicePipe/blank page, manual challenge recovery, correct Chrome profile/port |
| VK Catalog/outbox | `property_catalog.py`, catalog sender/worker modules | Claim, heartbeat, attempt accounting, lease fencing, atomic finalization, duplicate/relink guards |
| Telegram/VK delivery | `app.py`, `team_worker_api.py`, `vk_database.py`, `vk_workflow.py`, `telegram_listing_callbacks.py` | Redirect policy, explicit success/rejection/unknown, durable callback and notice state |
| Youla | `youla_parser.py` and shared resolver/delivery modules | Pre-send retry vs post-send unknown quarantine |
| DB/migrations | `database.py`, `migrations/*.sql`, `scripts/*preflight*`, `scripts/*schema*readonly*` | Migration ledger/checksum, prerequisites, FK/unique target, read-only gate |
| Tests/CI | `tests/`, `.github/workflows/` | Regression tests и exact commit association of CI |

### Важные runtime distinction

- Legacy `/worker/*`: in-memory `avito_queue.py` и legacy path.
- PostgreSQL `/team-worker/*`: durable queue, lease/claim/heartbeat/complete/fail.
- `/catalog-vk/process-next`: отдельный durable VK publication outbox processing path.
- Telegram/VK webhooks: durable incoming-event claim/idempotency.
- Youla: отдельный server-side processing path.
- Parser Worker использует локальные Chrome/CDP профили и ручной CAPTCHA; это не обычный stateless cloud worker.

## 5. Матрица готовности: не смешивать код, CI и runtime

Для каждой подсистемы вести четыре отдельных статуса:

1. **Implemented** — изменение присутствует в коде.
2. **Code-tested** — unit/contract/regression тесты и CI успешны на конкретном SHA.
3. **Staging-accepted** — подтверждено на staging с безопасным тестовым сценарием и зафиксированными логами.
4. **Production-ready** — есть review, миграционный/rollback plan, acceptance evidence и разрешение на выпуск.

Зелёные тесты не переводят задачу автоматически в staging-accepted.

| Блок | Код / CI (по документам) | Что ещё доказать до релиза |
|---|---|---|
| PostgreSQL foundation | Большая часть cumulative stack реализована в PR #245; preflight подготовлен | Совпадение DB identity webhook owner и Worker API; актуальный ledger/checksums; migration 010 preflight/apply approval; acceptance |
| Worker / durable queue | Lease fencing, heartbeat bounds, retries, lost-claim recovery, NULL lease recovery реализованы и покрыты тестами | Безопасное staging E2E; состояние простроченных jobs; один owner на queue; restart recovery |
| Cian / CDP | Навигация, диагностика, manual challenge recovery и тесты развиваются | Реальный mapping CDP port → Chrome profile; ServicePipe/blank-page поведение; isolated staging profile |
| Avito | Парсер и worker paths имеют региональную базу | Полный актуальный staging parser → queue → delivery acceptance |
| VK Catalog | Outbox, fencing, atomic finalization, duplicate/relink/repeat safeguards реализованы в PR #245 | DB migration readiness; безопасный тест без публикации или отдельное разрешение на тестовую публикацию; notification outcome |
| Telegram | Idempotency, redirect hardening, delivery classifier, callback handling покрыты тестами | Проверить staging bot/webhook/secret/DB wiring; тестовая доставка только с разрешением |
| Youla | Pre-send retry / post-send unknown semantics уточнены | Сквозные staging сценарии и проверка reconciliation неизвестного источника |
| Render | Есть audit и конфигурационная поддержка Frankfurt acceptance target | Подтвердить реальную топологию, service identity, DB wiring, connection pool/timeout и deployment health |

## 6. Приоритетный план завершения проекта

Работать по блокам и зависимостям, не по хронологии PR.

### P0 — Подтвердить baseline и интегральную цельность

- [ ] Снять live snapshot main и PR #245: HEAD, base, checks, changed files, commits.
- [ ] Сверить все 154 (или актуальное число) изменённых файлов и выполнить line-level review cumulative diff.
- [ ] Проверить PR ancestry: какие ветки уже включены, какие superseded, какие имеют уникальный остаточный diff (#204/#205/#211).
- [ ] Выявить файлы, добавленные только в PR, и main-only workflows/bootstrap/runtime differences.
- [ ] Установить последний code-tested SHA, отделив его от docs-only HEAD.
- [ ] Убедиться, что документация не содержит конфликтующих текущих контрольных точек; старые блоки явно исторические.

**Выход P0:** один подтверждённый baseline, список уникальных рисков и отсутствие случайного пропуска изменений.

### P1 — PostgreSQL и staging identity (read-only)

- [ ] Подтвердить, что Telegram webhook owner и Frankfurt Worker API смотрят в одну и ту же staging Aiven DB identity.
- [ ] Не читать и не выводить DATABASE_URL/пароли/токены; использовать только безопасный fingerprint в read-only транзакции.
- [ ] Запустить только разрешённые read-only preflight/schema checks после подтверждения target.
- [ ] Проверить migration ledger и checksums 001–009.
- [ ] Проверить migration 010 SQL/checksum, prerequisites, FK/unique target и отсутствие конфликтующей таблицы.
- [ ] Проверить неразрешённые jobs/events и неоднозначные sending outcomes, ничего не сбрасывая и не меняя.

**Выход P1:** staging DB однозначно идентифицирована, preflight чистый, migration plan готов. Это ещё не разрешение применять миграцию.

### P2 — Worker и очереди

- [ ] Проверить claim/renew/complete/fail и соответствие heartbeat максимальному sending lease.
- [ ] Проверить потерянный HTTP claim response и повтор claim тем же worker identity.
- [ ] Проверить recovery истёкшего processing; sending без достоверного результата — только unknown/quarantine, не автоматический resend.
- [ ] Подтвердить один ожидаемый Worker owner и отсутствие конкурирующих локальных процессов.
- [ ] Подтвердить service identity и точный Render URL/ID acceptance service.
- [ ] Только после DB/queue gate планировать изолированный staging Worker запуск отдельным разрешённым окном.

**Выход P2:** предсказуемые lease/retry/recovery semantics и безопасная готовность staging Worker.

### P3 — Интеграции и сквозные сценарии

- [ ] Avito: вход → queue → parser → result → Telegram.
- [ ] Cian: то же, включая ручной challenge; CAPTCHA не обходить.
- [ ] Youla: pre-send failure retry; post-send ambiguity quarantine.
- [ ] Telegram: webhook idempotency, callback deduplication, explicit delivery outcome.
- [ ] VK Catalog: outbox lifecycle, atomic finalization, owner notice, duplicate/relink/repeat policy.
- [ ] Проверить restart recovery и повторные webhook events.
- [ ] Отдельно зафиксировать тестовые данные, логи, SHA и outcome. Никаких реальных публикаций/сообщений без разрешения.

**Выход P3:** доказанные end-to-end сценарии по каждому обязательному бизнес-пути.

### P4 — Release Candidate и production

- [ ] Review cumulative diff и разрешение на merge.
- [ ] Зафиксировать release candidate SHA и зелёный CI на нём.
- [ ] Утвердить backup, migration sequence и rollback/reconciliation plan.
- [ ] Отдельно получить разрешение на production migration/deploy.
- [ ] Выпустить контролируемо, проверить health/logs/queue/delivery, иметь план отката.
- [ ] После релиза обновить этот документ и все тематические checkpoint'ы.

**Выход P4:** воспроизводимый release с доказательствами, а не просто «CI зелёный».

## 7. Стоп-условия и безопасность

До отдельного явного разрешения пользователя запрещено:

- merge PR #245 или других PR;
- deploy/restart Render services, менять env vars, webhook wiring или инфраструктуру;
- применять любую миграцию, включая 010;
- писать в staging/production DB или queue, сбрасывать/requeue jobs, менять их статусы;
- запускать staging Worker на живой очереди;
- отправлять реальные Telegram сообщения, публиковать VK или выполнять listing actions;
- автоматизировать CAPTCHA/challenge bypass;
- читать, печатать, копировать или помещать в документацию секреты;
- reset/clean/stash drop или переписывать пользовательские локальные worktrees и Chrome profiles.

Особенно важно: истёкший `sending` обозначает потенциально неизвестный внешний результат. Не делать blind retry. `POST /team-worker/claim` — мутация, а не health check.

## 8. Протокол обновления документации после каждого инженерного блока

После завершения каждого логического блока:

1. Зафиксировать задачу, причину и изменённые файлы/символы.
2. Записать тестовую команду, результат, CI run и точный tested SHA.
3. Отдельно отметить, что НЕ проверялось: staging, live API, migration, Render, production.
4. Обновить тематический документ и RISKS_AND_TODO; CHANGELOG — только для подтверждённых изменений.
5. Обновить текущий handoff в README, если изменились рабочая ветка, PR, HEAD, блокеры или запреты.
6. Обновить этот индекс только при изменении структуры документов, карт кода, release-последовательности или ключевого статуса.
7. Не дублировать полные отчёты в нескольких местах: в README — краткий handoff, в тематическом документе — инженерные детали, в CHANGELOG — история, здесь — ссылки и маршруты.

## 9. Шаблон старта следующей сессии

Следующий инженерный час должен начаться последовательно:

1. Прочитать [README.md](README.md) и этот документ.
2. Проверить live PR #245 и main refs.
3. Прочитать только тематические документы по самому высокому открытому блоку.
4. Сверить этот блок с кодом, тестами и CI на соответствующем SHA.
5. Выбрать следующую крупную работу, которая закрывает зависимость для release, а не добавляет scope.
6. Выполнить максимально возможный объём безопасной работы без live-операций, требующих разрешения.
7. Обновить handoff и тематическую документацию, затем перейти к следующему блоку.

**Критерий успеха:** следующая сессия за несколько минут понимает, где работать, где искать доказательства, что не трогать и какой следующий блокер закрыть — без повторного исследования всего репозитория.