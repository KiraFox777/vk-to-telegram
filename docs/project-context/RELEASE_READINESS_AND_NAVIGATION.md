# KiraF — карта проекта и план выхода на стабильный релиз

> Назначение: единая навигационная карта для следующих инженерных сессий. Документ помогает быстро найти первоисточник, восстановить состояние проекта и продолжить работу без повторного полного аудита. Это индекс и план исполнения, а не замена тематическим документам.
>
> Последняя сверка содержимого GitHub: **2026-12-11**; latest code-tested commit `540030f152bbb265c9a86290f73e6d716e09b415` (Python CI 988 passed, py_compile succeeded; disposable PostgreSQL integration passed on preceding code SHA). Точный live PR #245 HEAD и docs-only commit count проверять по самому PR, не фиксировать здесь как вечное значение. Перед любым действием сверять live GitHub: ветки, PR HEAD, CI, Render и фактическую схему БД могут измениться.

## 1. Быстрый старт для следующего чата

Прочитать в указанном порядке:

1. [Project Context README](README.md) — актуальный handoff, текущая контрольная точка, запреты и состояние работ.
2. **Этот документ** — карта документов, компонентов, release-последовательность и чек-лист продолжения.
3. [GIT_STATE.md](GIT_STATE.md) — ветки, PR, ancestry, GitHub baseline и правила работы с клонами.
4. [RISKS_AND_TODO.md](RISKS_AND_TODO.md) — незакрытые риски, блокеры и история их устранения.
5. [ARCHITECTURE.md](ARCHITECTURE.md) — текущая архитектура, runtime paths и границы гарантий.
6. Тематический документ под конкретный блокер (см. таблицу ниже).
7. [CHANGELOG.md](CHANGELOG.md) — история изменений, если нужно выяснить, когда и почему появилось поведение.

**Не перечитывать весь CHANGELOG и весь README при каждом продолжении.** Сначала определить блокер по этому индексу, открыть только связанные тематические документы/отчёты, затем сверить соответствующий код и тесты.

### Обязательная live-проверка перед началом

- Открыть [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245): state, Draft, base, head branch, точный HEAD SHA, changed files, commits, checks.
- Проверить, не изменились ли main HEAD и PR #245 HEAD; не полагаться на SHA, записанные в старых handoff.
- Убедиться, что PR #245 всё ещё единственный cumulative integration target; проверить ancestry и отдельно оставшиеся ветки #204, #205, #211.
- Не считать зелёный CI доказательством staging/runtime/production readiness.
- Проверять фактические Render service IDs/URLs и DB identity только read-only, не раскрывая секреты.

## 2. Источник истины и Git-карта

Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).

| Объект | Подтверждённое назначение / состояние | Где проверять |
|---|---|---|
| `main` | Стабильная базовая ветка, HEAD на 2026-12-11: `520cefa6468d58c83ef8972c2b5b9bd1fdc32329`. | [GitHub main](https://github.com/KiraFox777/vk-to-telegram/tree/main), [GIT_STATE](GIT_STATE.md) |
| `fix/telegram-legacy-callback-idempotency` | Текущая cumulative integration branch, включает `main` как merge parent. | [Branch](https://github.com/KiraFox777/vk-to-telegram/tree/fix/telegram-legacy-callback-idempotency) |
| [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245) | Draft/Open/unmerged, GitHub mergeable=true; latest code-tested SHA `540030f152bbb265c9a86290f73e6d716e09b415`; 145 changed files at last live check. | Сам PR — актуальный источник live HEAD, commit count, diff и CI. |
| `feature/postgres-foundation` | Более ранняя foundation/staging ветка; не путать с main и текущей integration branch. | [GIT_STATE](GIT_STATE.md) |
| [PR #204](https://github.com/KiraFox777/vk-to-telegram/pull/204) | Единственный уникальный тестовый сценарий attempt accounting адаптирован к актуальному progress-aware SQL в #245; буквальная строка из старого diff была stale. PR остаётся открытым как source history. | PR #204 diff + `tests/test_property_catalog.py` |
| [PR #205](https://github.com/KiraFox777/vk-to-telegram/pull/205) | Core atomic outbox/source-listing, lease fencing, sender handoff, retry accounting и Cian recovery ported; startup migration switch и webhook-target override намеренно excluded. Не merge wholesale. | PR #205 body/patch + current code/tests |
| [PR #211](https://github.com/KiraFox777/vk-to-telegram/pull/211) | Отдельный docs-only Draft PR; не часть cumulative #245. Не использовать как источник более свежего runtime-контекста без сравнения дат. | PR #211 |
| [PR #172/#173](https://github.com/KiraFox777/vk-to-telegram/pull/173) | Source/design PRs for Add Object Stage 3. Their docs and media code are selectively integrated into #245; migration is `011_media_ingestion.sql` after existing 009/010. Source PRs remain open as history; no runtime resources were provisioned. | Stage 3 docs, PR #172, PR #173 |
| [PR #14](https://github.com/KiraFox777/vk-to-telegram/pull/14) | Largest valid VK photo rendition selection is ported into current `app.send_to_tg`; old delivery implementation superseded by durable current pipeline. | PR #14 + `app.py` + `tests/test_listing_pipeline.py` |
| [PR #26](https://github.com/KiraFox777/vk-to-telegram/pull/26) | Standalone Cian Playwright queue/worker superseded by shared `avito_worker.py` and current parser integration; do not reintroduce a parallel queue. | PR #26 + `avito_worker.py` + `AVITO_CIAN.md` |
| [PR #64](https://github.com/KiraFox777/vk-to-telegram/pull/64) | Test-only claim-check adjustment superseded by current claim-check coverage in listing/VK delivery tests. | PR #64 + `tests/test_listing_pipeline.py` |
| [PR #68](https://github.com/KiraFox777/vk-to-telegram/pull/68) | Manual-only Cian challenge behavior is represented in current `avito_parser_playwright.py`; solver/cookie automation is not used. | PR #68 + `AVITO_CIAN.md` |
| [PR #71](https://github.com/KiraFox777/vk-to-telegram/pull/71) | Dedicated Cian launcher is present as `start_cian_chrome.bat`; current PowerShell launcher is the evolved version. Runtime profile/CDP ownership still needs staging acceptance. | PR #71 + launcher + `AVITO_CIAN.md` |
| [PR #79](https://github.com/KiraFox777/vk-to-telegram/pull/79) | Old main-to-staging-branch sync targets historical `test/staging-main-integration`, not the current release candidate. No code to port into #245. | PR #79 |
| [PR #98](https://github.com/KiraFox777/vk-to-telegram/pull/98) | Historical Cian CDP runtime-verification documentation; findings retained in current Cian docs/task reports. Documentation only. | PR #98 + task reports |
| [PR #124](https://github.com/KiraFox777/vk-to-telegram/pull/124) | Earlier PostgreSQL foundation head is an ancestor of #245 and fully represented in the cumulative branch. Do not merge separately. | PR #124 ancestry + #245 |
| [PR #165/#166](https://github.com/KiraFox777/vk-to-telegram/pull/166) | Historical fast catalog/Add Object plans; actual implementation and current architecture docs supersede the planning branches. | PR #165/#166 |
| [PR #174](https://github.com/KiraFox777/vk-to-telegram/pull/174) | Public-release/legal proposal excluded from product RC. `.env.staging` is already ignored; generic template changes are less accurate than current staging-specific config. Added proprietary LICENSE requires explicit owner/legal decision. | PR #174; no license copied |
| [PR #175](https://github.com/KiraFox777/vk-to-telegram/pull/175) | Public-repository synchronization and handoff docs only; separate from private product RC. | PR #175 |
| [PR #198](https://github.com/KiraFox777/vk-to-telegram/pull/198) | Cian blank-page staging diagnostics are historical docs; current `AVITO_CIAN.md` and task reports retain operational findings. No separate code patch to port. | PR #198 |

Validated code-and-test snapshot 2026-12-11: PR #245 remains Draft/Open/unmerged; latest live PR metadata is authoritative for current HEAD and changed-file count (144 at the last snapshot). Latest code-and-test SHA `7d8c7e0ffc767180687f35be99ddb842f9e826c6`, base `main` HEAD `520cefa6468d58c83ef8972c2b5b9bd1fdc32329`. Python CI: **981 passed, 11 skipped, 38 subtests**, py_compile passed (push run [48840695916](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48840695916)); disposable PostgreSQL 16 migrations 001–011 + media integration: **2 passed** on preceding SHA `bd63ea32c808a25e6844f369d33dbd5b2bafe199` (run [48840495067](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48840495067)). This is code/schema validation, not staging/runtime acceptance.

## 3. Навигация: какой документ открыть под какую задачу

| Если задача про… | Сначала открыть | Затем / подтверждение |
|---|---|---|
| Общее состояние, что сделано и что дальше | [README.md](README.md) | Этот документ, [RISKS_AND_TODO](RISKS_AND_TODO.md) |
| Ветки, PR, ancestry, безопасная синхронизация | [GIT_STATE.md](GIT_STATE.md) | PR #245, compare commits |
| Архитектура и полный путь данных | [ARCHITECTURE.md](ARCHITECTURE.md) | Кодовые модули из раздела 4 |
| Release blockers и приоритеты | [RISKS_AND_TODO.md](RISKS_AND_TODO.md) | Связанные task reports |
| История исправлений | [CHANGELOG.md](CHANGELOG.md) | PR/commit/CI ссылки в записи |
| Legacy Worker, PostgreSQL team queue, lease, heartbeat, claim/retry | [QUEUE_WORKER.md](QUEUE_WORKER.md) | `avito_worker.py`, `team_worker_api.py`, `team_jobs.py`, `team_events.py`, тесты |
| Avito/Cian, Chrome, Playwright, CDP, CAPTCHA, профили | [AVITO_CIAN.md](AVITO_CIAN.md) | [Task 015](../agent-tasks/reports/015-cian-cdp-live-tests-and-cors-header-2026-12-10.md), [Task 017](../agent-tasks/reports/017-worker-lease-retry-and-cian-stability-2026-12-10.md) |
| Telegram delivery outcomes, неизвестный результат, retry/fallback | [TELEGRAM_DELIVERY_RELIABILITY.md](TELEGRAM_DELIVERY_RELIABILITY.md) | [ARCHITECTURE](ARCHITECTURE.md), `app.py`, `team_worker_api.py`, `vk_database.py`, tests |
| VK Catalog, outbox, lease fencing, duplicate/relink/repeat publication, owner notices | [CATALOG_VK_ROLLOUT_CHECKLIST.md](CATALOG_VK_ROLLOUT_CHECKLIST.md) | [RISKS_AND_TODO](RISKS_AND_TODO.md), `property_catalog.py`, migration 009/010, tests |
| PostgreSQL migration/preflight/schema/FK/checksum | [CATALOG_VK_ROLLOUT_CHECKLIST.md](CATALOG_VK_ROLLOUT_CHECKLIST.md) | `scripts/preflight_staging_migrations_readonly.py`, `scripts/check_staging_schema_readonly.py`, `migrations/` |
| Render topology, staging service, DB ownership, timeouts | [Task 016](../agent-tasks/reports/016-render-staging-runtime-audit-2026-12-10.md) | [README current handoff](README.md), [RISKS_AND_TODO](RISKS_AND_TODO.md) |
| Youla parser / district resolver / delivery | [ARCHITECTURE](ARCHITECTURE.md), [TELEGRAM_DELIVERY_RELIABILITY](TELEGRAM_DELIVERY_RELIABILITY.md) | `youla_parser.py`, shared resolver, incoming event path, tests |
| Локальная Windows-среда, Chrome profiles, команды и пути | [LOCAL_SETUP.md](LOCAL_SETUP.md) | [AVITO_CIAN](AVITO_CIAN.md); не менять пользовательские worktrees/profiles без разрешения |
| Задачи и отчёты 10–11 декабря | [Task 015](../agent-tasks/reports/015-cian-cdp-live-tests-and-cors-header-2026-12-10.md), [Task 016](../agent-tasks/reports/016-render-staging-runtime-audit-2026-12-10.md), [Task 017](../agent-tasks/reports/017-worker-lease-retry-and-cian-stability-2026-12-10.md) | [CHANGELOG](CHANGELOG.md), [RISKS_AND_TODO](RISKS_AND_TODO.md) |

## 4. Карта кода: где искать реализацию

Пути ниже — навигационные ориентиры; перед правкой сверять наличие/переименование файлов в актуальном PR HEAD.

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
| Tests/CI | `tests/`, `.github/workflows/` | Regression tests and exact commit association of CI |

### Важные runtime distinction

- Legacy `/worker/*`: in-memory `avito_queue.py` и legacy path.
- PostgreSQL `/team-worker/*`: durable queue, lease/claim/heartbeat/complete/fail.
- `/catalog-vk/process-next`: отдельный durable VK publication outbox processing path.
- Telegram/VK webhooks: durable incoming-event claim/idempotency.
- Youla: отдельный server-side processing path.
- Parser Worker использует локальные Chrome/CDP profiles и ручной CAPTCHA; это не обычный stateless cloud worker.

## 5. Матрица готовности: не смешивать код, CI и runtime

Для каждой подсистемы вести четыре отдельных статуса:

1. **Implemented** — изменение присутствует в коде.
2. **Code-tested** — unit/contract/regression tests и CI успешны на конкретном SHA.
3. **Staging-accepted** — подтверждено на staging с безопасным тестовым сценарием и зафиксированными логами.
4. **Production-ready** — есть review, миграционный/rollback plan, acceptance evidence и разрешение на выпуск.

Зелёные тесты не переводят автоматически задачу в staging-accepted.

| Блок | Код / CI (по документам) | Что ещё доказать до релиза |
|---|---|---|
| PostgreSQL foundation | Большая часть cumulative stack реализована в PR #245; preflight подготовлен | Совпадение DB identity webhook owner и Worker API; актуальный ledger/checksums; migration 010 preflight/apply approval; acceptance |
| Worker / durable queue | Lease fencing, heartbeat bounds, retries, lost-claim recovery, NULL lease recovery реализованы и покрыты тестами | Безопасное staging E2E; состояние просроченных jobs; один owner на queue; restart recovery |
| Cian / CDP | Навигация, диагностика, manual challenge recovery и тесты развиваются | Реальный mapping CDP port ↔ Chrome profile; ServicePipe/blank-page поведение; isolated staging profile |
| Avito | Парсер и worker paths имеют регрессионную базу | Полный актуальный staging parser → queue → delivery acceptance |
| VK Catalog | Outbox, fencing, atomic finalization, duplicate/relink/repeat safeguards реализованы в PR #245 | DB migration readiness; безопасный тест без публикации или отдельное разрешение на тестовую публикацию; notification outcome |
| Telegram | Idempotency, redirect hardening, delivery classifier, callback handling покрыты тестами | Проверить staging bot/webhook/secret/DB wiring; тестовая доставка только с разрешением |
| Youla | Pre-send retry / post-send unknown semantics уточнены | Сквозной staging сценарий и проверка reconciliation неизвестного исхода |
| Render | Есть audit и конфигурационная поддержка Frankfurt acceptance target | Подтвердить реальную топологию, service identity, DB wiring, connection pool/timeout и deployment health |

## 6. Приоритетный план завершения проекта

Работать по блокерам и зависимостям, не по хронологии PR.

### P0 — подтвердить baseline и интеграционную целостность

- [x] Снять live snapshot main и PR #245: HEAD, base, checks, changed files, commits; синхронизировать main history в integration branch.
- [ ] Сверить все 144 изменённых файла и выполнить line-level review cumulative diff.
- [x] Проверить ancestry активного stack #208–#210, #215–#222, #225, #229–#232, #234–#244: текущие heads являются ancestors integration head, кроме одного superseded test-only commit PR #217. тестовый intent PR #204 адаптирован под progress-aware SQL в #245; PR #205 остаётся предметом selective residual-diff reconciliation.
- [x] Селективно интегрировать Stage 3 media code/docs из PR #172/#173, перенумеровать media migration в 011, объединить schema contracts и включить disposable PostgreSQL 16 validation в PR CI. Остались live staging prerequisites: подтверждение Aiven migrations 010/011, private Cloud.ru bucket/credentials, owner-approved enable/deploy of the guarded opt-in Telegram `media_sync_executor.py` daemon thread inside the existing acceptance Web Service (default OFF; Free service may sleep; no Render Background Worker is to be created), second-bot live wiring, Windows/VPN acceptance.
- [ ] Выявить файлы, добавленные только в PR, и main-only workflows/bootstrap/runtime differences.
- [ ] Установить последний code-tested SHA, отделив его от docs-only HEAD.
- [ ] Убедиться, что документация не содержит конфликтующих текущих контрольных точек; старые блоки явно исторические.

**Выход P0:** один подтверждённый baseline, список уникальных рисков и отсутствие случайного пропуска изменений.

### P1 — PostgreSQL и staging identity (read-only)

- [x] Read-only Render evidence (2026-12-11 16:44 UTC) identifies acceptance `srv-dcc5cr6q1p3s738efk3g` as the observed webhook owner (`@KiraF_StagingBot`, `setWebhook` to its own host, pending=0); test-FRA had no logs in the same window. PR code's static setter is now acceptance-only; test-FRA is denied and diagnostics-only mode blocks all API calls. No live webhook was changed.
- [ ] Owner must confirm acceptance as the intended long-term webhook owner and approve the PR's static target before deployment. The local staging team Worker now fails closed unless `TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID` is the acceptance service ID and `RENDER_SERVICE_URL` exactly matches the acceptance URL. The example placeholder must be replaced only after owner confirmation; do not change live webhook or local Worker files/config before approval.
- [ ] Подтвердить, что выбранный Telegram webhook owner и соответствующий Frankfurt Worker API смотрят в один и тот же staging Aiven DB identity.
- [ ] Не читать и не выводить DATABASE_URL/пароли/токены; использовать только безопасный fingerprint в read-only транзакции. Aiven staging не путать с отдельным Render Free PostgreSQL resource.
- [ ] Запустить только разрешённые read-only preflight/schema checks после подтверждения target.
- [ ] Последнее подтверждённое Aiven ledger 001–009 (2026-12-09); read-only проверить статус/checksums 010/011 после безопасной ротации staging credential.
- [ ] Проверить migration 010 SQL/checksum, prerequisites, FK/unique target и отсутствие конфликтующей таблицы.
- [ ] Проверить незавершённые jobs/events и неоднозначные sending outcomes, ничего не сбрасывая и не меняя.

**Выход P1:** staging DB однозначно идентифицирована, preflight чистый, migration plan готов. Это ещё не разрешение применять миграцию.

### P2 — Worker и очереди

- [ ] Проверить claim/renew/complete/fail и соответствие heartbeat максимальному sending lease.
- [ ] Проверить потерянный HTTP claim response и повтор claim тем же worker identity.
- [ ] Проверить recovery истёкшего processing; sending без достоверного результата — только unknown/quarantine, не автоматический resend.
- [ ] Подтвердить один ожидаемый Worker owner и отсутствие конкурирующих локальных процессов.
- [ ] Проверить service identity и точный Render URL/ID acceptance service.
- [ ] Текущий dedicated local staging Worker на ПК выключен; не запускать до credential rotation, доказательства exact DB/queue identity и отдельного CDP profile isolation plan. Production Worker и его профили остаются отдельными и не должны переиспользоваться. Frankfurt Render Web Services остаются действующей staging-инфраструктурой; Render Background Worker не создавать. Для Telegram media queue code-only opt-in path уже wired into acceptance Web Service startup after bot identity and DB/Cloud.ru preflight; `MEDIA_SYNC_EXECUTOR_ENABLED` remains OFF and code is not deployed. Owner approval plus runtime prerequisites are required before enabling; Free service sleep prevents a continuous-worker guarantee.

**Выход P2:** предсказуемые lease/retry/recovery semantics и безопасная готовность staging Worker.

### P3 — интеграции и сквозные сценарии

- [ ] Avito: вход → queue → parser → result → Telegram.
- [ ] Cian: то же, включая ручной challenge; CAPTCHA не обходить.
- [ ] Youla: pre-send failure retry; post-send ambiguity quarantine.
- [ ] Telegram: webhook idempotency, callback deduplication, explicit delivery outcome.
- [ ] VK Catalog: outbox lifecycle, atomic finalization, owner notice, duplicate/relink/repeat policy.
- [ ] Проверить restart recovery и повторные webhook events.
- [ ] Отдельно фиксировать тестовые данные, логи, SHA и outcome. Никаких реальных публикаций/сообщений без разрешения.

**Выход P3:** доказанные end-to-end сценарии по каждому обязательному бизнес-пути.

### P4 — Release Candidate и production

- [ ] Review cumulative diff и разрешение на merge.
- [ ] Зафиксировать release candidate SHA и зелёный CI на нём.
- [ ] Утвердить backup, migration sequence и rollback/reconciliation plan.
- [ ] Отдельно получить разрешение на production migration/deploy.
- [ ] Выпустить контролируемо, проверить health/logs/queue/delivery, иметь план отката.
- [ ] После релиза обновить этот документ и все тематические checkpoints.

**Выход P4:** воспроизводимый release с доказательствами, а не только «CI зелёный».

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
- reset/clean/stash drop или перезаписывать пользовательские локальные worktrees и Chrome profiles.

Особенно важно: истёкший `sending` означает потенциально неизвестный внешний результат. Не делать blind retry. `POST /team-worker/claim` — мутация, а не health check.

## 8. Протокол обновления документации после каждого инженерного блока

После завершения каждого логического блока:

1. Зафиксировать задачу, причину и изменённые файлы/символы.
2. Записать тестовую команду, результат, CI run и точный tested SHA.
3. Отдельно отметить, что НЕ проверялось: staging, live API, migration, Render, production.
4. Обновить тематический документ и RISKS_AND_TODO; CHANGELOG — только для подтверждённых изменений.
5. Обновить текущий handoff в README, если изменились рабочая ветка, PR, HEAD, блокеры или запреты.
6. Обновить этот индекс только при изменении структуры документов, карты кода, release-последовательности или ключевого статуса.
7. Не дублировать полные отчёты в нескольких местах: в README — короткий handoff, в тематическом документе — инженерные детали, в CHANGELOG — история, здесь — ссылки и маршрут.

## 9. Шаблон старта следующей сессии

Следующий инженерный чат должен выполнить последовательно:

1. Прочитать [README.md](README.md) и этот документ.
2. Проверить live PR #245 и main refs.
3. Прочитать только тематические документы по самому высокому открытому блокеру.
4. Сверить этот блокер с кодом, тестами и CI на соответствующем SHA.
5. Выбрать следующую крупную работу, которая закрывает зависимость для release, а не добавляет scope.
6. Выполнить максимально возможный безопасный объём работы без live-операций, требующих разрешения.
7. Обновить handoff и тематическую документацию, затем перейти к следующему блокеру.

**Критерий успеха:** следующая сессия за несколько минут понимает где работать, где искать доказательства, что нельзя трогать и какой следующий блокер закрывать — без повторного исследования всего репозитория.
