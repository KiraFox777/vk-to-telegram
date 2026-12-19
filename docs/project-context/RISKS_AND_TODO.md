# Риски и следующие задачи

> Здесь перечислены действующие блокеры и безопасный порядок их закрытия. Старые аудиты и записи об устранённых дефектах сохранены в истории и тематических отчётах; они не должны выглядеть как новые задачи.

> **Последняя актуализация:** **2026-12-17** — создан тег `kiraf-development-baseline-2026-12-17` на историческом `main` (57dbc60). Актуальный `main` HEAD: `cf7508847018916744ea89409cfa76b572419865`. PR #245 Open/Draft/unmerged/mergeable=true (HEAD 575a9b6, 912 ahead / 0 behind, 156 files, +39,741/−1,807). PR #248 Open/Draft/unmerged, base `main`. PR #248 остаётся отдельным открытым Draft PR (#248), не слитым в main. Его отношение к интеграции PR #245 отдельно не определено; не считать его superseded без отдельного решения владельца. Apply-readiness preflight mode added; workflow updated; regression tests added. Release blockers remain unchanged (see Critical staging blockers below).

## Критические staging blockers

### 1. Ротация staging Aiven credential
- В PR #205 ранее засветился staging `DATABASE_URL` в pytest output.
- Считать credential скомпрометированным, пока ротация не подтверждена.
- Не использовать старое значение, не выводить его и не копировать в issue/logs/docs.
- Обновление зависимых secret stores — только в согласованном безопасном процессе и с отдельным разрешением.

### 2. Доказательство DB/queue identity
- Read-only подтвердить, что Frankfurt webhook-owner и Worker API используют одну ожидаемую staging PostgreSQL database/queue.
- Не путать Aiven staging PostgreSQL и отдельный Render Free PostgreSQL resource.
- Не читать и не раскрывать значения секретов.
- Пока identity не доказана, не запускать staging Worker и не выполнять queue/DB writes.

### 3. Staging migrations 010 и 011
- Последняя документированная информация говорит, что migration 010 не применена; актуальное состояние БД в этом проходе не проверялось.
- Migration 011 (media) также не подтверждена применённой.
- Если журнал уже содержит 010 или 011, режим `apply-readiness` проверяет наличие соответствующих таблиц в public, имена и типы столбцов и допустимость NULL по правилам `scripts/check_staging_schema_readonly.py`. Отсутствие видимости таблиц блокирует продолжение. Отдельная итоговая проверка индексов и ограничений остаётся обязательной. Локальные тесты используют имитацию PostgreSQL.
- Не применять миграции без отдельного согласования и подтверждения целевой БД.
- **Added:** `apply-readiness` mode in `scripts/preflight_staging_migrations_readonly.py` validates prerequisites for 010/011 (ledger exists, no unknown/checksum mismatches, required tables/columns present, FK targets have single-column PK/UK, no conflicting tables). Workflow `.github/workflows/staging-postgres-migrate.yml` now runs this preflight before `database.py migrate`. All tests are mock-only. Migration application still requires separate explicit authorization.

### 4. PR #245 — крупный cumulative diff, mergeable=true
- 912 commits ahead / 0 behind, 156 files, +39,741/−1,807 над main; merge base is current `main` HEAD `cf7508847018916744ea89409cfa76b572419865` (PR #245 contains all `main` commits).
- Требуется ancestry/conflict и line-level review перед любым merge.
- PR #245 остаётся Draft; **не выполнять merge без явного разрешения владельца** (AGENTS.md).

### 5. Уникальный остаточный diff PR #204 / #205
- Оба PR основаны на `feature/postgres-foundation`, не на `main`.
- Их уникальный остаточный diff ещё требует отдельной проверки.
- Не считать их автоматически включёнными целиком в #245 и не менять их.

### 6. PR #211 — старый Open/Draft/unmergeable docs PR
- Не переносить его содержимое как актуальное.

### 7. Staging webhook/secret/DB wiring и полный E2E не подтверждены
- Telegram webhook, secret, DB wiring — нет read-only доказательства что всё сконфигурировано как ожидается.
- Полный end-to-end staging прогон не выполнялся.

### 8. Chrome/CDP profile mapping не подтверждён
- Отдельные профили Avito/Cian и CDP endpoint 9224 заявлены в документации, но live-проверка не выполнялась.

### 9. Ранее обнаруженные pool/connectivity timeouts требуют диагностики
- Read-only Render logs (Task 016, 2026-12-10) показывали PostgreSQL pool checkout timeouts на `vk-to-telegram-test-fra` и webhook/Gunicorn timeout + callback DB-claim errors на `kiraf-add-object-acceptance-fra`.
- Это исторические наблюдения 2026-12-10, не сегодняшние live runtime проверки.

### 10. Local Worker не запускать до gatев
- DB/queue identity, queue inspection (stale pending/processing jobs), Chrome/CDP isolation должны быть подтверждены.
- CAPTCHA только вручную.

---

## Stop conditions (не смягчать без явного разрешения)

- PR #245 остаётся Draft/unmerged — **нет merge, deploy, restart, Render mutation, secrets/config change, webhook mutation, migration apply, staging/production DB/queue write, Worker start, Cloud.ru write/delete, real Telegram/VK send/publication** без отдельного явного разрешения (AGENTS.md).
- Render workspace "Алексей's workspace" — read-only.
- Не создавать Render Background Worker.
- Ранее засвеченный staging Aiven credential считать скомпрометированным до подтверждения ротации.
- Не обходить fail-closed gates чтобы заставить тест/воркфлоу пройти.
- Сохранить все staged/unstaged/untracked изменения. Деструктивные Git команды (reset, clean, stash drop, checkout, switch, force push) запрещены без явного одобрения пользователя.

### 4. Chrome/CDP ownership isolation
- Не подтверждена фактическая связка staging CDP port ↔ Chrome user-data-dir/profile.
- Локальный staging Worker на ПК пользователя выключен.
- Не запускать его до read-only подтверждения изоляции staging-профиля от production browser и доказательства DB/queue identity.
- Не останавливать, не перенастраивать и не использовать production Worker/profile.

### 5. Worker isolation and queue ownership
- Render workspace has no confirmed separate background Worker/Workflow. The parser Worker is local because it requires Chrome/CDP and manual CAPTCHA. Do not start it against a live/staging queue until DB identity, queue ownership/state, and isolated Worker configuration are confirmed.

### 6. Cian CDP profile mapping
- Config expects port 9224, while a prior audit associated 9224 with a primary profile and 9231 with a test profile. Current port ↔ user-data-dir mapping remains unverified. Do not launch or attach to a protected profile as a diagnostic shortcut.

### 7. Aiven connectivity
- PostgreSQL pool/connectivity timeouts and HTTP 503 were observed; root cause remains unresolved. Do not start a Worker against an unverified queue or change pool/service settings without approval.

### 8. Staging Telegram wiring
- A second staging bot exists, but current webhook, secret, DB wiring and full E2E readiness are not confirmed. Do not alter production bot/webhook.

## Cloud.ru Stage 3

- Код media ingestion, PostgreSQL models/queue, Cloud.ru adapter, Telegram server-side ingest и orphan planner присутствуют в PR #245.
- Orphan planner read-only: fail-closed валидация S3 listing metadata, object size и pagination tokens; delete operations отсутствуют.
- `media_sync_executor.py` имеет standalone CLI и guarded opt-in entry внутри существующего Frankfurt Acceptance Web Service. `MEDIA_SYNC_EXECUTOR_ENABLED` по умолчанию OFF.
- Embedded thread не является гарантированно постоянно работающим consumer: Frankfurt Free Web Service может засыпать.
- Private Cloud.ru bucket/credentials и live PUT/HEAD acceptance не подтверждены.
- Не создавать Render Background Worker и не запускать executor. Сначала отдельный согласованный design/runtime plan после закрытия credential и DB identity blockers.
- Возможные orphan objects после неуспешной фиксации job требуют отдельного безопасного lifecycle design. Planner сам ничего не удаляет; удаление запрещено без отдельного разрешения.

## Второй Telegram bot

- Процесс приложения использует один `TG_BOT_TOKEN` и один `TELEGRAM_WEBHOOK_SECRET`; боты должны быть изолированы по service environment.
- В коде есть строгая identity/routing проверка для Frankfurt acceptance target.
- Полный актуальный webhook/secret/DB wiring, права/роли, duplicate handling и restart recovery E2E не подтверждены.
- Не менять webhook/secrets и не отправлять реальные сообщения без отдельного разрешения.

## Прочие staging acceptance

После закрытия предыдущих зависимостей потребуются контролируемые проверки:
- Avito/Cian/Youla → PostgreSQL queue → Worker → Telegram.
- VK Catalog/outbox и уведомления без реальной публикации либо по отдельному согласованию.
- Поведение после рестарта, истечения lease и восстановления неизвестного внешнего исхода.
- PostgreSQL pool/connectivity и webhook/callback timeouts на точной staging identity.

## Приоритетный порядок

1. Подтвердить ротацию скомпрометированного Aiven credential.
2. Read-only доказать DB/queue identity webhook owner и Worker API.
3. Выполнить read-only preflight migrations 010/011; запросить отдельное разрешение до apply.
4. Подтвердить Chrome/CDP profile isolation.
5. Согласовать Cloud.ru bucket, credentials и безопасный consumer execution plan.
6. Отдельно согласовать и выполнить staging E2E для media, второго бота и основных listing flows.
7. Подготовить rollout/rollback checklist с точными SHA, migration state и approval gates.

## Стоп-условия

Без отдельного разрешения запрещены:
- merge PR #245 или снятие Draft;
- Render changes, deploy/restart, secrets/env/webhook mutation;
- staging/production migrations и DB/queue writes;
- запуск local Worker или media executor;
- Cloud.ru PUT/DELETE и любые реальные Telegram/VK sends или публикации;
- изменение production runtime, Chrome profiles и пользовательских файлов.

Если blocker нельзя безопасно доказать read-only, зафиксировать неизвестность и перейти к другой независимой безопасной задаче. Не пытаться обходить runtime gates.

---

# Исторический снимок реестра рисков — 2026-12-12

> **Этот блок отражает состояние реестра рисков на 2026-12-12. Действующий реестр — в начале документа (раздел «Критические staging blockers»).**

Каноническая краткая контрольная точка на 2026-12-12: [project-context README](README.md#актуальная-контрольная-точка-kiraf--2026-12-12-единый-handoff-для-следующей-сессии). Git branch/PR snapshots: [GIT_STATE.md](GIT_STATE.md). Датированные записи ниже сохранены как история и evidence.

## Блокеры релиза на 2026-12-12 (исторический снимок)

1. **Cumulative integration review:** PR [#245](https://github.com/KiraFox777/vk-to-telegram/pull/245) оставался Draft/unmerged с 154 changed files на live HEAD `a062be4cf7db1d91e30d1b64a0fe33a82d720291`. После продвижения `main` через PR #246 GitHub сообщал `mergeable=false`; требовался recheck ancestry/conflicts и line-level review (#204/#205). CI checks на том HEAD прошли кроме одного skipped `media-postgres`; это не staging acceptance. No blind merge.
2. **Staging database identity:** Не доказано, что staging Telegram webhook owner и Frankfurt Worker API используют один и тот же Aiven database identity. Не читать и не выводить DATABASE_URL/secret values; использовать только approved read-only identity evidence.
3. **Migration 010:** `010_catalog_vk_notification_outbox.sql` оставалась unapplied согласно доказательствам проекта. Требуется fresh read-only preflight и отдельное явное разрешение перед apply.
4. **Worker isolation and queue ownership:** Render workspace не имел подтверждённого отдельного background Worker/Workflow. Parser Worker локальный (требует Chrome/CDP и manual CAPTCHA). Не запускать против live/staging queue до подтверждения DB identity, queue ownership/state, isolated Worker configuration.
5. **Cian CDP profile mapping:** Config ожидает port 9224, тогда как prior audit ассоциировал 9224 с primary profile и 9231 с test profile. Текущий port ↔ user-data-dir mapping оставался unverified. Не запускать и не присоединяться к защищённому профилю как diagnostic shortcut.
6. **Aiven connectivity:** PostgreSQL pool/connectivity timeouts и HTTP 503 наблюдались; root cause оставался unresolved. Не запускать Worker против unverified queue или менять pool/service settings без approval.
7. **Staging Telegram wiring:** Второй staging bot существовал, но текущий webhook, secret, DB wiring и full E2E readiness не были confirmed. Не менять production bot/webhook.
8. **End-to-end acceptance:** Avito/Cian/Youla → Telegram, catalog/draft/notification и restart recovery всё ещё требовали separately controlled staging window. CAPTCHA оставалась manual; no bypass.
9. **Documentation PR ordering:** PR #246 merged в `main` at `cbd8ecb586e3ad266553f7039b67e68b952e8997`. PR #247 был follow-up documentation PR, now based directly on `main`; требовалось refresh handoff snapshots и rerun CI перед merge. PR #211 based on old main SHA `271b4f3…`, not mergeable, README/RISKS diff stale. Не merge independently и не копировать его risk replacement over current register.
10. **Local Windows preservation:** User-reported `safety/cian-local-preservation` worktree содержал modified Cian parser/tests плюс untracked backup и два BAT launchers. No local branch switch, pull, reset, clean, stash, или overwrite до fresh preflight и explicit approval.

## Stop conditions (исторический снимок)

Without separate explicit authorization: do not merge/close PRs; deploy/restart; mutate Render services, env, webhooks or secrets; apply migrations; write to staging/production databases or queues; start Workers/parsers/browser automation against live resources; perform Cloud.ru writes/deletes; send real Telegram/VK messages or publish; или change protected local Chrome profiles/worktrees. Never print or store secret values.

---

# Historical risk journal

The dated entries below preserve prior investigations and decisions. Their statements about current services, branches, queue rows, migrations, and blockers are historical unless independently revalidated.

---

## 2026-12-11 — preserve legacy VK message-ID evidence

- Migration 009 intentionally does not backfill vk_sent_at from generic updated_at values. For legacy source listings whose vk_sent_at remains NULL, non-empty vk_message_ids are now treated as durable publication evidence in get_property_vk_publications(), claim_source_listing_vk_delivery(), claim_next_catalog_vk_delivery() and the source-relink guard.
- This closes the case where a historical sent source later enters error after an explicit repeat attempt: status alone is no longer the only duplicate signal. Same-source repeat remains allowed; a different source URL for the same property is blocked.
- Regression test covers vk_sent_at=NULL, vk_status=error, outbox error and non-empty vk_message_ids. CI HEAD 30fef771685f8cd3ef9911a0855595b0df578c10: 761 passed, 10 skipped, 38 subtests; py_compile passed (push 48790309858).

---

## 2026-12-11 — serialize source relinking against VK outbox

- create_or_update_property_from_draft() now locks the latest catalog_vk_outbox row before locking an existing source row when a target property link is requested, even when the callback does not request a new VK send. The outbox lock selects the latest intent deterministically.
- Relinking is rejected when an active/ambiguous outbox state exists (pending/processing/sending/unknown), when source vk_status is sent/partial/sending/unknown, or when vk_sent_at proves a historical publication. This avoids stale outbox.property_id and prevents moving a source listing after a confirmed VK post.
- Relinking remains allowed for unpublished terminal error/blocked records; same-property saves and same-source repeat publication remain available.
- Regression tests cover active outbox, historical timestamp and legacy sent status. CI HEAD b984cc783b7eddf8fde9d0f698f45c81b23a9564: 760 passed, 10 skipped, 38 subtests; py_compile passed (push 48789608548; PR 48789619624 and 48789616519 success).

---

## 2026-12-11 — Telegram webhook authorization timing diagnostics

- The auth gate now logs TELEGRAM_AUTH_START and TELEGRAM_AUTH_DONE duration_ms on success, and logs only exception type for authorization-unavailable errors. No token, user ID, or update payload is emitted.
- CI HEAD 29413f5c70205f6ce9eca0dacddf30322707e122: 757 passed, 10 skipped, 38 subtests; py_compile passed (push 48788163477; PR 48788172024 and 48788169068 success).

---

## 2026-12-11 — preserve VK duplicate protection after repeat failure

- Cross-source duplicate guards now consider source_listings.vk_sent_at IS NOT NULL in get_property_vk_publications(), claim_source_listing_vk_delivery() and claim_next_catalog_vk_delivery(). If a property was successfully published once, a later failed repeat on that source may set vk_status='error', but must not erase the historical publication fact and allow another source URL for the same property to create a duplicate VK post.
- Same-source explicit repeat publications remain allowed; this guard only blocks a different source listing linked to the same property.
- Regression SQL tests cover a historical publication whose current source/outbox statuses are error. CI HEAD 3a044903eddb7778994ee4b7181499a3e532d311: 757 passed, 10 skipped, 38 subtests; py_compile passed (push 48787775862; PR 48787788956 and 48787785518 success).

---

## 2026-12-11 — wall-clock lease fencing for webhook and Worker jobs

- team_jobs.py now uses clock_timestamp() for all lease_until creation, renewal, expiry and ownership predicates. team_events.py uses clock_timestamp() for received_at lease timestamps and expiry/ownership checks. This avoids transaction-start NOW() becoming stale while waiting on locks. property_catalog.py already used clock_timestamp() for its outbox leases.
- app.py warms PostgreSQL drivers on its synchronous startup import path before request dispatch. This imports modules only; no database connection or migration is opened.
- Tests assert the wall-clock SQL predicates. CI HEAD 61934fe10e406d59f4dc176fcd0ad282b9c94f6c: 757 passed, 10 skipped, 38 subtests; py_compile passed (push 48787162099; PR 48787175602 and 48787169687 success).

---

## 2026-12-11 — Cian external-tab challenge recovery and acceptance service identity

- Cian polling now observes other Cian tabs in the same CDP browser context. It records only tabs where a challenge marker was actually seen; after that tab becomes ready, it reloads the original listing once to reuse the browser session. No CAPTCHA solving/bypass is performed.
- Worker config now recognizes the Frankfurt acceptance Render service only when its exact service ID maps to the exact approved Render URL. Staging service ID/URL cross-pairing fails closed. No Render mutation or deployment occurred.
- Regression tests cover the external-tab reload and exact acceptance service identity. CI HEAD f3a44d7c383f4a676770f1ee83a1ab3ee16806d9: 756 passed, 10 skipped, 38 subtests; py_compile passed (push 48786260620; PR 48786271034 and 48786268490 success).

---

# Current risks and next steps — 2026-12-11

Каноническая контрольная точка и полный список release blockers находятся в [project-context README](README.md#актуальная-контрольная-точка-kiraf--2026-12-11-единый-handoff-для-следующей-сессии). Рабочая интеграционная ветка — `fix/telegram-legacy-callback-idempotency`, PR [#245](https://github.com/KiraFox777/vk-to-telegram/pull/245), Draft / unmerged. Сначала сверять live PR HEAD и CI. Не считать зелёный CI подтверждением staging/production readiness.

Этот файл ниже сохраняет детальный инженерный журнал рисков и устранённых проблем. Более старые runtime наблюдения необходимо трактовать с учётом дат и последующих уточнений.

## 2026-12-11 — Telegram redirect hardening

- app._telegram_post_state() and team_worker_api._telegram_post_state() now default to allow_redirects=False; a 3xx response is treated as unknown, suppressing automatic resend. A confirmed Bot API JSON rejection remains a rejection even when the HTTP status is 4xx/5xx.
- vk_database._telegram_send() defaults to redirects disabled for draft/callback messages.
- Regression coverage includes 307 in webhook and Worker send wrappers plus VK-draft helper defaults. All discovered Telegram API POST call sites in app.py, vk_workflow.py and vk_database.py now disable redirects, including callback acknowledgements and staging setWebhook. CI HEAD 7e4ed82efb0de04652e0abc457be526b4eb542ea: 754 passed, 10 skipped, 38 subtests; py_compile passed (push 48785258761; PR 48785268259 and 48785265468 success). A dedicated regression verifies that a 307 media response does not trigger a Telegram text fallback.
- Follow-up closed: all discovered direct Telegram API POST call sites in app.py, vk_workflow.py and vk_database.py were changed to allow_redirects=False. Durable listing delivery treats 3xx as unknown and suppresses text fallback. No remaining Telegram POST call sites were found in the additional production modules inspected.

---

## 2026-12-11 — VK outbox integration follow-up

- The cumulative integration branch now includes the critical PR #205 source/outbox atomic send transition: under the same live outbox lease, catalog_vk_outbox moves from processing to sending and its source_listings row moves from pending/error/sent to sending in one transaction. A source-state conflict rolls the outbox transition back.
- The Worker now passes its durable delivery ID/owner context into the VK sender. An outbox-managed send reuses the already acquired and fenced claim; it skips the legacy source-listing claim and the redundant property-publication precheck, which otherwise rejected a row already moved to sending. Regression tests assert both the worker metadata and no second claim.
- The staging Worker config expects the dedicated staging Cian user-data directory and CDP loopback port 9224. A prior browser audit associated 9224 with the primary profile in one test session and used 9231 as an isolated test profile; the current live process-to-profile mapping was not verified. Do not start the staging Worker until the CDP endpoint is confirmed to belong to the staging profile (or the configured port is corrected). No Chrome profile was opened, closed, redirected, or modified during this work.
- The catalog VK drainer now continues beyond one 12-step batch until the visible queue is idle and records a pending wake-up when a new schedule request arrives while busy. The local Worker polls the Render /catalog-vk/process-next endpoint in PostgreSQL queue mode; callback wake-ups and fallback web worker identities are unique per run, avoiding same-owner lease collisions across instances. Render has no separate background Worker resource in the inspected workspace. The staging local Worker with isolated browser profiles still needs a separate runtime confirmation.
- Catalog VK outbox recovery now treats a missing lease timestamp as expired: processing is reclaimable, while sending is quarantined as unknown. Notification rows in sending with a NULL lease are also quarantined as unknown; no uncertain external send is automatically repeated.
- The staging migration workflow is manual-only (no marker-file push trigger), requires the exact typed confirmation, validates the exact staging Aiven host/port/database/SSL mode, and can be dispatched from main after integration as well as the legacy foundation branch. No migration was applied during this work.
- Migration 009's source_listings.vk_sent_at is now used by the sender. A deliberate repeat within 24 hours edits the existing VK message(s) in place only when the text-part count is unchanged and photo preparation succeeded. If the count differs or photo restoration is partial, the existing post is left unchanged and the delivery is blocked for manual reconciliation. After 24 hours, a new publication is created and its timestamp/message IDs replace the previous current publication metadata. An uncertain edit is quarantined; it never falls back to a new send.
- If the previous VK publication state cannot be read, the sender fails closed before any external VK action. An edit does not reset vk_sent_at; a new send does.
- Added opt-in isolated PostgreSQL acceptance tests for NULL-lease recovery and rollback of a conflicting source-listing transition. They are skipped by ordinary CI unless a separately approved acceptance DB is provided; they were not run against the live staging database in this session.
- The PR #205 branch is not merged wholesale. Its remaining branch-only changes still require targeted reconciliation; this follow-up ports the relevant atomic transition and acceptance coverage, not the entire branch.
- CI on the current integration head must pass before these code changes can be treated as validated. No staging/production migration, DB write, Worker start, VK/Telegram send, deployment, or Render mutation was performed.

---

## 2026-12-10 — Durable Telegram owner-notification outbox

- New migration `010_catalog_vk_notification_outbox.sql` creates a separate notification queue linked one-to-one with each VK outbox delivery. It is an explicit migration; do not deploy the code until migration 010 has been applied to the intended production PostgreSQL database through the approved migration procedure.
- Normal VK finalization inserts the owner notice in the same PostgreSQL transaction as the lease-fenced outbox, source-listing, and persistent Telegram-draft status updates. Expired VK lease recovery inserts its notice in the same transaction as recovery status reconciliation. Unique `delivery_id` plus `ON CONFLICT DO NOTHING` makes enqueue idempotent.
- Notification sending has its own short lease and attempts counter. Only a confirmed Telegram Bot API `ok: true` is marked `sent`. An explicit Telegram HTTP 4xx response carrying Bot API `ok: false` is safe to retry with exponential delay, capped at five attempts. HTTP 5xx and redirects are ambiguous and become `unknown`. A connect timeout before HTTP connection can be retried. Read timeout, malformed response, redirect, lost acknowledgement, or expired notification lease becomes terminal `unknown`; it is never resent automatically because Telegram may already have accepted it.
- The notification-to-delivery foreign key uses `ON DELETE RESTRICT`, not cascade: a future retention/cleanup task cannot silently erase an unsent or ambiguous owner notice by deleting its VK delivery row. Any archival policy must explicitly account for notification state first.
- Lease-fenced source-status updates must preserve previously checkpointed `vk_message_ids` when a caller supplies no new IDs. Empty status-only writes now retain the durable IDs so an ambiguous sender failure cannot erase evidence needed for manual reconciliation.\n- Main VK outbox claim now serializes claims per `property_id` with a transaction-scoped advisory lock and checks other source listings plus their outbox states (`processing`, `sending`, `sent`, `partial`, `unknown`). A duplicate/unresolved publication blocks the newly claimed delivery atomically, synchronizes its source listing and Telegram draft, and enqueues an owner notice. This closes the gap where distinct source URLs linked to one property could both be published by the main Worker. Regression test: `test_claim_next_catalog_vk_delivery_blocks_existing_publication_for_same_property`.
- The catalog-save transaction also links the persistent Telegram draft to the newly enqueued VK delivery. The callback must not write its initially observed `pending` status a second time: a polling Worker can finalize the delivery between transaction commit and callback completion. That stale-write race is covered by `test_catalog_add_does_not_overwrite_atomic_vk_delivery_status`.\n- Notification retries and terminal states are isolated from VK delivery state. A notification failure cannot enqueue or repeat a VK publication. Stale notification workers are lease-fenced.
- Worker processes one notification step before claiming another VK delivery and immediately attempts the notice after a successful durable VK finalization. Pending retryable notices are picked up on subsequent Worker steps; a missing Telegram token leaves them pending.
- Regression coverage checks transactional enqueue, idempotency, lease fencing, confirmed success, explicit rejection retry, ambiguous outcomes, and recovery enqueue. No live Telegram/VK delivery, database/queue writes, webhook changes, or Render operations.
- Catalog-to-draft atomicity: `create_or_update_property_from_draft()` now links `listing_drafts` identifiers and initial VK state in the same PostgreSQL transaction as catalog persistence/outbox enqueue. A missing or mismatched draft aborts the catalog transaction; the callback no longer performs a second post-commit link write.
- Notification HTTP requests explicitly disable redirect following. A 3xx response therefore remains visible to the notifier and is recorded as `unknown` rather than silently following a redirect and potentially misclassifying the remote outcome.
- **Operational prerequisite:** migration 010 must be applied before this branch is deployed. The migration has not been run, and no deployment or runtime operation is authorized/performed. Existing PR #222 remains a parent Draft PR and must be considered when integrating this stacked branch.
---

- Stacked-branch integration blocker (2026-12-10): PR #227 (`fix/staging-driver-warmup-stacked-227`) is based on an older PR #225 parent commit `b87ac707`; comparing current PR #225 head `6a961bc6` with #227 reports `diverged` (11 commits ahead, 22 behind) and GitHub reports #227 `mergeable=false`. PR #228 is stacked on #227 and must be treated as transitively stale. Do not merge either child PR until their changes are deliberately rebased/reapplied onto the current parent and both CI workflows pass. No force-push or branch rewrite was performed.

---

## 2026-12-10 — актуальные rollout blockers

- PR #208 → #209 → #210 остаются открытыми Draft; кодовый CI для bounded Worker claim/API backoff завершился success (run [48444913284](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48444913284)). Последующий HEAD содержит только документационные обновления; отдельный CI для него был запущен.
- CIAN: удалён глобальный заголовок, вызвавший подтверждённую CORS preflight ошибку; захватывается реальный main-document response после ручного Chrome refresh. Первоначальный ServicePipe challenge/blank page всё ещё не имеет доказанной первопричины.
- Worker: heartbeat retry и idempotent claim добавлены в PR #210. Новый backoff уменьшает частоту повторных claim после ошибок API, но не устраняет доказанную отдельно проблему Aiven PostgreSQL pool/connect timeout.
- Последний read-only staging preflight: Aiven DB подключается; queue: 41 `done`, 1 просроченная `processing`, queue gate BLOCKED. Не подтверждены остановка владельца `local-listing-worker-staging-42ce820cd4be` и исход Telegram-доставки. Не сбрасывать запись и не запускать Worker до сверки.
- Не доказано, что webhook-owner и Frankfurt Worker API смотрят в один и тот же Aiven database. Последний аудит также обнаружил два локальных MAIN Worker процесса и недоступный CDP 9224; перед E2E нужны read-only подтверждения актуального процесса, DB identity и CDP endpoint.
- Второй staging Telegram bot и Frankfurt staging services уже существуют; старый пункт ниже о том, что второй бот ещё не создан, исторический и более не является актуальным blocker.
- Запрещены merge/deploy/runtime mutations, queue/DB writes, webhook changes и внешняя доставка без отдельного согласования.

Подробные доказательства: [Task 015](../agent-tasks/reports/015-cian-cdp-live-tests-and-cors-header-2026-12-10.md), [Task 016](../agent-tasks/reports/016-render-staging-runtime-audit-2026-12-10.md), [Task 017](../agent-tasks/reports/017-worker-lease-retry-and-cian-stability-2026-12-10.md).

---

## 2026-12-10 — Cian initial challenge remains under investigation

- Confirmed: page-wide `Upgrade-Insecure-Requests: 1` caused a Cian telemetry CORS preflight rejection; removed in PR #209 and covered by a focused regression assertion.
- Not confirmed: the root cause of initial blank documents / ServicePipe challenge failures. The Chromium feature flag did not consistently prevent them; after manual browser refresh and user CAPTCHA resolution, listing fetches succeeded quickly.
- Keep CAPTCHA manual and keep production Chrome/Worker/Render/database untouched. Do not treat the header fix as a complete challenge fix.
- Full evidence and remaining diagnostic steps: [Task 015 — Cian live diagnostics and CORS header](../agent-tasks/reports/015-cian-cdp-live-tests-and-cors-header-2026-12-10.md).

---

## 2026-11-30 — актуальное сетевое правило Avito/Cian

VPN всегда должен оставаться включённым при проверках Avito и Cian. Это правило имеет приоритет над любыми более старыми историческими инструкциями ниже. Реальные E2E — только в отдельно согласованное окно; CAPTCHA решается вручную, обход антибот-защиты не автоматизируется.

---

## Историческая запись 2026-11-20 — план изолированного staging на втором Telegram-боте (реализован позднее)

- Фактическое состояние уточнено пользователем: сейчас **один Telegram-бот**, обслуживающий прежние функции через `vk-to-telegram-1`. Ранее записанное в документах предположение о уже существующем отдельном staging Telegram-боте было неверным; этот блок является актуальным решением и имеет приоритет.
- Согласован безопасный план: создать **второго Telegram-бота** (итого два), использовать существующий `vk-to-telegram-test` и существующую staging Aiven `defaultdb`. Не создавать третий бот, новый Render service или новую БД.
- `vk-to-telegram-1`, его текущий бот/webhook, env и прежняя функциональность остаются нетронутыми. Не перенаправлять основной webhook на staging.
- Для тестового бота нужны отдельные bot token и `TELEGRAM_WEBHOOK_SECRET`; Telegram user ID администратора не меняется. Не копировать production token/secret в staging.
- Отдельный локальный Worker staging profile/config обязателен к проектированию; точные env vars, URL/secret и фактическая зависимость Worker от Telegram credentials должны быть сначала проверены в коде. Существующий production launcher/config не переписывать. Для Cian не использовать защищённый production Chrome profile; предусмотреть отдельный профиль.
- **Текущий стоп-пункт:** второй бот ещё не создан; сначала выполнить read-only аудит `vk-to-telegram-test`, его env var names (без значений), webhook/service wiring, staging DB target и локального Worker config. Никаких Render env/webhook mutations, deploy, DB writes/migrations, включения `TEAM_BOT_AUTH_ENABLED`/`TEAM_BOT_QUEUE_ENABLED`, запуска Worker или реальных парсеров без отдельного явного согласования.
- Порядок: архитектурный/config audit → staging Worker isolation design → создание второго бота пользователем через BotFather → настройка только тестового Render service → mock/readiness → отдельно согласованные staging E2E → план переноса с rollback на `vk-to-telegram-1`.

---

## 2026-11-20 — rollout blocker: Telegram webhook origin authentication

- **BLOCKER:** Before the webhook-secret guard, `/telegram` trusted the sender ID from request JSON and did not verify Telegram's `X-Telegram-Bot-Api-Secret-Token`. This could allow forged updates to impersonate an allowlisted Telegram account if the public endpoint is reachable.
- Fix prepared in PR [#115](https://github.com/KiraFox777/vk-to-telegram/pull/115): validate `TELEGRAM_WEBHOOK_SECRET` (Telegram's 1–256 character allowlist), constant-time header comparison, reject missing/wrong header, and fail closed if team auth/queue is enabled without a valid configured secret. Final tested HEAD `b5aa42a02aeec74c8c310d7b5342191d75b3472f`; CI [#44653076054](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44653076054) and [#44653080023](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44653080023) passed: 291 tests + 20 subtests and py_compile. Do not enable flags until PR is merged, a dedicated staging Render service and separate staging Telegram bot are confirmed, and that bot's `setWebhook.secret_token` matches the staging Render secret. Never repoint the production bot to staging.
- When no webhook secret is configured and both team flags are off, legacy behavior remains unchanged. If the secret is configured, all Telegram webhook requests must carry it.
- No secret value is stored in source or docs. No Telegram API call, Render config change, deploy, staging DB write, migration, parser, Chrome or Worker loop was performed.
- Official reference: https://core.telegram.org/bots/api#setwebhook
- Full review and rollout gates: [TEAM_BOT_STAGING_READINESS_REVIEW_2026-11-20.md](TEAM_BOT_STAGING_READINESS_REVIEW_2026-11-20.md).

---

## 2026-11-20 — актуальный результат строгого read-only аудита staging Aiven

- Строгий аудит [workflow run #44650719051](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44650719051) прошёл на `main` SHA `a93c4c6de166a20ef6263e92941a2673a256922d`; target guard и подключение к staging Aiven `defaultdb` успешны, транзакция `READ ONLY`.
- Проверены 8 таблиц / 60 колонок, 68 constraints, 20 indexes; отсутствующие или mismatched обязательные constraints/indexes: 0; migration ledger: 2, pending/unknown: 0, checksum mismatch: 0. Checker завершился `PASS: staging schema matches the repository contract`.
- Предыдущий запуск [#44649654963](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44649654963) завершился до DB connection из-за standalone Python import path. Исправление вошло через PR [#113](https://github.com/KiraFox777/vk-to-telegram/pull/113), merge SHA `a93c4c6de166a20ef6263e92941a2673a256922d`; CI [#44649920955](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44649920955) passed. Секреты Aiven не менялись.
- Известное ограничение: CHECK/index definitions сравниваются по нормализованным semantic fragments, не по полному PostgreSQL SQL AST; полная Boolean equivalence не доказана.
- Отчёт: [STRICT_STAGING_AIVEN_SCHEMA_AUDIT_2026-11-20.md](STRICT_STAGING_AIVEN_SCHEMA_AUDIT_2026-11-20.md). Документальная синхронизация PR [#114](https://github.com/KiraFox777/vk-to-telegram/pull/114); финальный PR head `ca5d95c77c32dff51d3364b9905fd4bb48a38586`, CI success: [#44651464697](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44651464697), [#44651470723](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44651470723). PR #114 merged; merge SHA `e0b1641f86e55ef50ffd04dbaf6a36522ea005d4`.
- Аудит не менял схему или данные: DDL/DML/migrations не выполнялись. Production DB, Render, парсеры, Chrome, Worker loop, реальные Telegram/VK API и wall posts не затрагивались.
- **Следующий безопасный этап:** устранить Telegram webhook-origin blocker через PR #115, затем отдельно согласовать конфигурацию `TELEGRAM_WEBHOOK_SECRET` в Render и Telegram `setWebhook.secret_token` и провести approved staging verification. Queue/auth flags не включать до прохождения этих gates.
- VPN для Avito/Cian должен оставаться включённым.

---

## Актуальное состояние после staging Aiven integration — 2026-11-20

- `main` HEAD: `63e9e8bff509c853ed9226d4dda9875295dea40b` (PR #110 merged).
- Staging integration workflow [#44645933286](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44645933286): оба jobs success; target guard и PostgreSQL connectivity прошли.
- Реальные staging PostgreSQL tests: **10 passed** — job lifecycle 4, incoming-event fencing 3, Python heartbeat 1, Flask webhook 2 (Telegram/VK внешние эффекты stubbed).
- Tests использовали transaction rollback или explicit cleanup; workflow не запускал migrations. Это не live external delivery и не production verification.
- `TEAM_BOT_QUEUE_ENABLED` и `TEAM_BOT_AUTH_ENABLED` остаются выключенными; не включать без отдельного решения после полного staging review.
- Не выполнялись Render deploy, production DB операции, live Telegram/VK API, парсеры, Chrome или Worker loop.
- Публичный VK wall-post dedup переведён на durable `incoming_events` в Draft PR #242; до merge/deploy production всё ещё использует текущую версию с process-local `PROCESSED_POSTS` / `UNCERTAIN_POSTS`.
- Следующий приоритет: разобрать staging результаты и проверить схему/миграции read-only; затем отдельно согласовать дальнейшую staging rollout-последовательность. Flags не включать автоматически.
- VPN для Avito/Cian всегда оставлять включённым.
- Полный отчёт: [STAGING_AIVEN_INTEGRATION_2026-11-20.md](STAGING_AIVEN_INTEGRATION_2026-11-20.md).

---

## Актуальное дополнение — 2026-11-20: интеграционная ветка PR #108

- Integration branch HEAD на момент проверки: ce0e591f694564a381ff046298a39da9da41a9da; base main SHA 980e07fceb0a522202394a6719e122a40a41d4d5.
- Draft PR #108: mergeable=true; 265 commits, 66 files, +9,405 / -283.
- CI #985 success: pytest + py_compile. Privacy regression test также прошёл в CI #961.
- Относительно feature изменены только 9 путей; уникальный main-only staging initial-admin bootstrap workflow сохранён.
- Удалено логирование полного Telegram webhook payload; regression test проверяет отсутствие message text, update_id и sender ID в логах.
- Следующий этап — завершить review PR #108. Не сливать в main без отдельного подтверждения.
- Миграции, staging workflow dispatch, Render deploy, live parsers/Chrome/Worker loop и реальные Telegram/VK API не запускались. TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED выключены.
- VPN для Avito/Cian должен оставаться включённым.
- Подробный отчёт: [MAIN_INTEGRATION_READINESS_2026-11-20.md](MAIN_INTEGRATION_READINESS_2026-11-20.md).

---

## Контрольная точка 2026-11-30 — подготовка изоляции второго бота

- PR #117 слит в main (merge SHA 257fe128673ebaf2630f15360bd476cf0886ef56); CI #46419425803 завершился PASS: 307 tests + 22 subtests, compile passed. Кодовый staging Worker launcher и fail-closed env selection теперь присутствуют в main. Инфраструктурные настройки не менялись.
- На момент записи эта строка описывала старое состояние до PR #119; актуальный статус branch sync см. в контрольной точке 2026-11-30 ниже.
- Read-only Render metadata не раскрывает имена/значения env; нельзя подтвердить, что DATABASE_URL тестового сервиса указывает на Aiven staging, и нельзя подтвердить, что в сервисе отсутствует production bot token. Не выводить/не запрашивать секретные значения.
- Staging Aiven schema audit #44650719051 и integration run #44645933286 относятся к GitHub Actions staging secrets, не доказывают DB target текущего Render test service.
- PR #79 остаётся открытым Draft и обновляет отдельную ветку test/staging-main-integration-20261119, а не Render target branch feature/postgres-foundation. PR #98 содержит отдельные результаты Cian runtime; сохранить и сверить его уникальные документы, не закрывать/сливать вслепую.
- Следующий инфраструктурный gate: привести только vk-to-telegram-test к reviewed main SHA; подтвердить staging Aiven target и безопасное отсутствие production credentials; настроить второй bot token/webhook secret; выставить staging WORKER_VK_ACTIONS_ENABLED=false; включать auth/queue только в согласованном E2E окне. Production vk-to-telegram-1 не трогать.


## Контрольная точка 2026-11-30 — staging branch синхронизирована с main

- PR #119 успешно слит в feature/postgres-foundation; merge commit 2f83177f9328c0c35cf3aa9a585e15a11ce4f434.
- GitHub compare: main c59103320f330ba09644adf0095a30b4a0d571b0 vs feature/postgres-foundation: ahead 1 / behind 0, changed files 0. Единственный дополнительный commit — merge commit PR #119; дерево исходников совпадает с main.
- Render vk-to-telegram-test уже отслеживает feature/postgres-foundation, Auto Deploy OFF. Поэтому push/merge ветки не вызвал deploy.
- Последний live deploy остаётся d06ef5e822c1b8a4b915c64fde4c42b93812cd17 от 2026-11-19. Сервис не перезапускался и всё ещё работает на прежнем артефакте.
- Открытые PR #98, #64, #63, #62, #60, #59 и #58, использующие feature/postgres-foundation как base, сохранены; часть теперь имеет mergeable=false. Их head branches и commits не удалялись. PR #98 не сливать вслепую: в нём устаревшие утверждения о Cian launcher; полезные Task 014 runtime findings уже отражены в main docs.
- Следующий gate: безопасно подтвердить Render DATABASE_URL target (Aiven staging defaultdb) и отсутствие production Telegram credentials на test service; настроить только staging flags/secrets, затем создать/подключить второй Telegram-бот. До этого не запускать deploy, webhook mutation, migrations, Worker или реальные парсеры.


## Контрольная точка 2026-11-30 — второй бот создан, staging branch синхронизирована

- Пользователь создал второго Telegram-бота через BotFather: @KiraF_StagingBot. Токен сохранён пользователем вне чата; значение не запрашивалось и не раскрывалось.
- PR #122 синхронизации main → feature/postgres-foundation слит, merge commit 8baa99e7517790e6010f196e4a90abe54018c14b. Сравнение main → feature после merge: ahead 2 / behind 0 / changed files 0; два дополнительных commit в feature сохраняют историю merge и staging checkpoint. Дерево файлов совпадает с main.
- Render vk-to-telegram-test по-прежнему отслеживает feature/postgres-foundation, Auto Deploy OFF. Последний live deploy остаётся d06ef5e822c1b8a4b915c64fde4c42b93812cd17 от 2026-11-19; PR #122 не запускал deploy.
- Пользователь подтвердил, что в staging Render Environment есть только DATABASE_URL. Значение не читалось; соответствие staging Aiven defaultdb не подтверждено. Также не проводилась проверка наличия/отсутствия иных credentials средствами Render API.
- TG_BOT_TOKEN, TELEGRAM_WEBHOOK_SECRET, LOCAL_SERVER_SECRET и flags в Render не добавлялись; webhook не устанавливался; Aiven и production не менялись; Worker, Chrome и парсеры не запускались.
- Кодовые требования: staging Render должен иметь отдельный TG_BOT_TOKEN и TELEGRAM_WEBHOOK_SECRET; WORKER_VK_ACTIONS_ENABLED=false; TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED включать только после подтверждения DB target и полного preflight. Локальный .env.staging требует отдельный LOCAL_SERVER_SECRET, TEAM_BOT_QUEUE_ENABLED=true, WORKER_ENVIRONMENT=staging и отдельные Chrome profiles; TG_BOT_TOKEN локальному Worker не нужен.
- Следующий стоп-гейт: безопасно подтвердить DATABASE_URL target и отсутствие production credentials на test service, затем настроить только staging secrets, установить webhook только второго бота и выполнить read-only smoke test. Если для секретов нужен пользовательский ввод, просить только одно минимальное действие в Render Dashboard; никогда не просить присылать токен в чат.


---

## Контрольная точка 2026-12-02 — редактор и Render cleanup

- Telegram editor milestone is complete and user-accepted; final UI/logic and staging runtime are recorded in [EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md](EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md).
- Frankfurt staging is LIVE at commit `715f0bf8357a3bff0c3633c1a0560cd047a25d6f`; Auto Deploy remains OFF.
- Oregon test service, Oregon Key Value and Oregon Render Postgres are not approved for deletion yet. Verify webhook/Worker/env dependencies and export any needed data first. No resources were deleted.
- Next priority: staging acceptance of the unified PostgreSQL catalog + VK «Домики 3.0» Add Object action; then Cloud.ru Evolution Object Storage/local media sync. Keep production untouched.

---

## 2026-12-10 — Cian response status must not be inferred

- Fixed `fetch_cian_page()`: a ready DOM after a timed-out `page.goto()` is not proof that the main-document HTTP response was captured. Missing response is represented as status `0`, which becomes `access=http_error` in `parse_cian_html()`.
- Regression assertion added to the navigation-commit-timeout test. Await current-head CI before treating the hardening as validated.
- This does not fix or explain the initial blank page / ServicePipe challenge.

---

## 2026-12-10 — VK catalog outbox lease and retry hardening

- PR #215 fixes the enqueue conflict target to match migration 009's partial unique index for active/ambiguous outbox states.
- PR #216 prevents a stale sender from overwriting a recovered Telegram draft state and adds conditional source-listing status updates.
- PR #217 adds a source-status writer fenced by the exact outbox row, worker owner, active wall-clock lease, and expected outbox phase. It locks the outbox row before changing `source_listings`, so lease recovery and stale status writes serialize. Finalization also requires an unexpired lease; expired `sending` recovery reconciles the linked source listing to `unknown`.
- PR #218 corrects retry accounting: an attempt already counted when all photo preparation is complete is not counted again when a processing lease expires or a pre-send error is finalized.
- CI on PR #217: 637 passed, 38 subtests passed; compile passed. CI on PR #218: 637 passed, 38 subtests passed; compile passed. Both remain Draft and unmerged.
- The separate PR #205 branch contains a broader atomic outbox/source-listing implementation, but it is based on `feature/postgres-foundation` and is substantially diverged from the #210 → #215 → #216 stack (119 commits ahead / 76 behind at comparison). Do not merge or retarget it blindly; reconcile the targeted outbox changes deliberately.
- The VK sender stage receives a bounded 300-second lease. PR #219 renews it every 45 seconds during photo preparation (`processing`) and the external VK send (`sending`), only while the same worker still owns an unexpired lease. Transient renewal errors are retried on the next heartbeat; confirmed lease loss is fail-closed. If the lease expires while the external outcome is uncertain, recovery marks the delivery `unknown`; automatic resend remains prohibited to avoid duplicate publication. This is a lease-liveness safeguard, not remote-outcome reconciliation.
- No database writes, queue claims, VK/Telegram publication, webhook changes, Render changes, deployments, or production/staging runtime operations were performed during this code audit.


- PR #219 adds the catalog VK sending lease heartbeat. CI run `48541296435` (processing and sending heartbeat): 641 passed, 38 subtests passed; `py_compile` passed. Draft, unmerged. No live operations were performed.

- PR #220 reconciles exhausted expired `processing` rows as terminal `error` in the outbox and linked source listing, and updates the Telegram draft/owner notice with the same status. Expired `sending` remains `unknown`; non-exhausted processing leases remain retryable. CI run `48541994469`: 643 passed, 38 subtests passed; `py_compile` passed. Draft, unmerged; no live operations.

- VK outbox finalization follow-up: `finish_catalog_vk_delivery()` now updates the linked `source_listings` row in the same PostgreSQL transaction as the outbox terminal/retryable status. `partial` maps to source `sent`; durable VK message IDs are copied when present and existing IDs are preserved when the final result has none. This closes the normal-return path where the sender could report `unknown` after a failed source-status write while the outbox became `unknown`, leaving the source row stuck at `sending`. Regression coverage checks all final statuses and the partial mapping. Still fail-closed: if VK accepted a post but the database itself is unavailable before the message ID checkpoint, the result remains `unknown` and manual reconciliation is required; no exactly-once guarantee is claimed.
- Restart recovery follow-up: expired VK `sending` / exhausted pre-send `processing` recovery now updates the persistent `listing_drafts.payload.vk_status` in the same PostgreSQL transaction as the outbox and source-listing reconciliation. This removes the prior one-shot gap where recovery could terminalize the outbox, then fail to update the draft; the next pass would no longer select that terminal row. The worker's follow-up draft update remains best-effort but is now an idempotent UI refresh, not the only durable status write. Recovery regression tests assert the draft update is part of the same transaction. No live DB or Telegram operations were run.
- VK message-ID durability follow-up: after each successful `wall.post` response, the sender now checkpoints the accumulated message IDs to the lease-fenced source listing before attempting the next text chunk. If that checkpoint fails, it stops immediately and reports `unknown`; it does not continue to later chunks or retry the accepted chunk. The persistent worker result keeps the in-memory IDs when a subsequent status read returns no IDs. This narrows the process-crash window between multiple VK chunks, but cannot eliminate the fundamental uncertainty if VK accepts a post and PostgreSQL is unavailable before the first ID checkpoint.
- Concurrent claim/recovery audit: `claim_next_catalog_vk_delivery()` previously had its own exhausted-processing cleanup SQL. Under concurrent workers or recovery batches beyond the recovery limit, that path could terminalize an expired row as `error` before `recover_expired_catalog_vk_deliveries()` synchronized source listing and persistent Telegram draft. Claim now only requeues expired processing rows whose next attempt remains below the limit; exhausted rows remain expired/processing until the transactional recovery routine marks outbox, source listing, and draft together. The second inline exhausted-row cleanup was removed. Regression test asserts the claim query cannot set terminal `error` and excludes rows whose progress-aware attempt count reaches the limit.
- Lease-race regression: finalization remains fenced by current worker ID and unexpired lease; if a stale worker loses the outbox update, `finish_catalog_vk_delivery()` returns false before touching the source listing. A regression test asserts no source update is issued after that conflict. The worker only updates the persistent Telegram draft and sends a completion notice when finalization returned true.
- Normal-completion Telegram draft durability: the final outbox transaction now also writes `listing_drafts.payload.vk_status` (including `partial`) after the lease-fenced outbox update, alongside the source-listing status. The worker's subsequent Telegram draft persistence is therefore only a best-effort refresh; a transient failure there no longer leaves the durable draft stale. If the lease fence fails, neither source listing nor draft is changed. Regression coverage asserts the third transactional write and the stale-owner early return.

- Lock-order follow-up: the legacy `claim_source_listing_vk_delivery()` path now reads the property key without a row lock, acquires the per-property advisory lock, then locks/revalidates the source row. This matches the main outbox claimer's advisory-before-source-row order and removes the prior source-row → advisory versus advisory → source-row deadlock cycle. If the property was relinked between the initial read and row lock, the legacy claimant fails closed and returns no claim; caller may retry.

---

## 2026-12-03 — Stage 3 Phase 0 local Worker API contract

- Draft PR #173 now includes a guarded server-side HTTP API for future local Avito/Cian Worker uploads: register intent, issue checksum-bound short-lived presigned PUT, verify object HEAD and atomically complete, expose safe status, and issue verified short-lived restore GET URL.
- Added dedicated direct-upload PostgreSQL completion transaction; it does not invent a background queue lease. It marks the upload job succeeded and asset READY only after server-side object verification, and preserves photo sort order when linking to `property_media`.
- Registration idempotency key is derived server-side from source platform, Worker job ID, photo index and media version. Conflicting metadata is rejected rather than silently reusing an asset.
- API is protected by existing local Worker authentication and `MEDIA_LOCAL_UPLOAD_API_ENABLED`, default false. It is code-only and not deployed.
- Added route tests and disposable PostgreSQL integration coverage for direct completion, READY state, property linkage/order and idempotent repeats.
- Latest fully validated code HEAD recorded in PR #173: `3148eb4bfff191364068a03d9b22c5df2313651b`; Python 683 passed / 1 skipped / 38 subtests, PostgreSQL 16 integration 2 passed, UI/cache success. Documentation updates after this code HEAD do not imply that later code changes were tested.
- Still deferred: Windows Worker manifest/spool, atomic restore-to-file, local retry/restart handling, VPN-on benchmark and live Cloud.ru test. Migration 009 not applied; no bucket/credentials provisioned; no Render config/deploy or Worker run; no production/Oregon/Frankfurt service changes.
- Canonical handoff: [ADD_OBJECT_STAGE_3_PRE_LOCAL_AUDIT_2026-12-03.md](ADD_OBJECT_STAGE_3_PRE_LOCAL_AUDIT_2026-12-03.md).

---

## 2026-12-03 — Local media spool Phase 1 foundation

> Historical checkpoint: this describes the initial spool-only slice. The later Phase 1–2 uploader, restore, fallback, and follow-up review are documented in the newer entries at the top of this changelog.


- Added `local_media_spool.py` with atomic photo writes, atomic manifest persistence, relative-only manifest paths, SHA-256/size/MIME validation, restart discovery, upload-state metadata and checksum-verified atomic restore.
- Added tests for idempotent persistence, changed-payload/version conflicts, restart discovery, path traversal/other-job path rejection, restore integrity and failure preservation.
- Wired into `avito_worker.py` behind `LOCAL_MEDIA_SPOOL_ENABLED` (default false): when explicitly enabled, local photo copies and manifest are persisted before the existing Base64 result is sent to Render. No Cloud.ru uploader/retry loop yet; the current user-visible delivery payload remains unchanged. No feature flag was enabled; no local Windows files or Worker processes were touched.
- GitHub Actions on the new commits failed before runner allocation (runner ID 0, zero steps). This is not counted as a test failure or a pass; validation remains pending a functioning runner.
- Next: wire local spool into the existing Worker with a default-off flag, preserve current user-visible delivery, then add a separate bounded background uploader and restart recovery.

---

## 2026-12-03 — Follow-up audit and test correction

- Re-audited the current local spool/uploader implementation and the latest GitHub Actions attempts.
- Found and corrected a deterministic test-fixture mismatch in `tests/test_local_media_spool.py`: the test persisted a UUID asset ID but asserted the unrelated literal `asset-123`.
- Fix commit: `1378ff0e73ff14aa2a0b602e6443e002558d54b9`.
- GitHub Actions reran for that exact commit, but Python, PostgreSQL integration, and UI/cache jobs again terminated before runner execution (jobs expose no steps/logs). No pass or test-level failure is claimed; local spool/uploader code remains unvalidated by CI.
- No runtime flags enabled, no local Worker run, no Cloud.ru calls, no migration, no Render changes, and no merge.

---

## 2026-12-03 — Worker flag-routing integration coverage

- Added an integration-level parametrized test for all eight combinations of LOCAL_MEDIA_SPOOL_ENABLED, LOCAL_MEDIA_UPLOAD_ENABLED, and TEAM_BOT_QUEUE_ENABLED.
- The test exercises process_job() with parser and HTTP boundaries stubbed; it verifies the actual legacy vs team-queue completion endpoint, manifest attachment, and whether spool persistence is called.
- The invariant is explicit: spool-only remains valid; a Cloud upload manifest is sent only when all three flags are enabled.
- Test commit: 9d0ff5a50d4872859696f1857662eb645daceb7f. Lifecycle audit updated in the same PR branch.
- Current CI remains inconclusive: Python, UI/cache and PostgreSQL jobs on the follow-up head again report failure with steps=null. No test execution or assertion failure is evidenced; root cause remains undetermined. Do not treat the new tests or current spool/uploader code as CI-validated.
- All local-media flags remain default-off. No local Worker, Windows files, Cloud.ru resource, database/migration, Render service/configuration, Telegram/VK API, or secret was touched. PR #173 remains Draft and unmerged.

---

## 2026-12-03 — GitHub Actions startup investigation

- Compared a known-good Python run (46995781370; 9 recorded steps and downloadable runner logs) with the latest failing PR jobs.
- Python (47171451035), UI/cache (47171451036), and PostgreSQL (47171451037) failed in about 3–4 seconds with `steps: null`. A manual retry of only the failed Python job (attempt 2, job 144487277463) reproduced the same behavior.
- Job log downloads for both Python attempts return `BlobNotFound`. Check metadata has one annotation per failed job, but the available response exposes no annotation text.
- Reviewed all three workflow definitions: they use standard `ubuntu-latest` jobs and ordinary checkout/setup/pip/test steps. No self-hosted runner or special gate is configured.
- Current conclusion: failure occurs before any workflow step executes, consistent with GitHub Actions scheduling/hosted-runner provisioning or job initialization. Exact GitHub-side cause is not established. This is not a test failure and not evidence of a defect in the new code.
- No workflow YAML changes, application changes, deployment, migration, Cloud.ru, local Worker, or external API writes were performed during this investigation. Retry did not touch application environments.