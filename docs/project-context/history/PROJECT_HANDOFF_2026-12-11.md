# Архивный снимок: project-context handoff

> Сохранён без смысловой переработки из состояния PR #245 на 2026-12-11, до реорганизации документации. Содержимое может включать устаревшие SHA, CI, статусы и runtime-наблюдения. **Не использовать как текущий источник истины.** Для актуального состояния читать [корневой README](../../../README.md), [единый handoff](../README.md), [Git state](../GIT_STATE.md) и [риски](../RISKS_AND_TODO.md). Исторические утверждения имеют силу только на дату исходной записи.

---

## Актуальная контрольная точка KiraF — 2026-12-11 (единый handoff для следующей сессии)

> **Этот блок — источник актуального состояния для новых чатов.** Исторические записи ниже сохранены намеренно, но даты/ветки/SHA из них не описывают текущее состояние, если расходятся с этим блоком и фактическим GitHub.

**Карта проекта и выхода на Release Candidate:** [RELEASE_READINESS_AND_NAVIGATION.md](RELEASE_READINESS_AND_NAVIGATION.md). Начинать с неё, затем открывать только handoff, Git state, риски и тематический документ по выбранному блокеру.








### Cloud.ru Stage 3 — current engineering checkpoint (2026-12-11)

- The integrated code path is split: Telegram editor media references are durably enqueued in PostgreSQL; `media_sync_executor.py` is a standalone CLI that claims only Telegram-originated `ingest_source` jobs and uploads verified bytes to private Cloud.ru, with a new guarded opt-in daemon-thread entry inside the existing acceptance Web Service; Avito/Cian use the independent local spool and uploader path.

- **Gunicorn/overlap verification (read-only snapshot, 2026-12-11):** Render service `srv-dcc5cr6q1p3s738efk3g` reports `rootDir=""` (repository root), `startCommand="gunicorn app:app --timeout 240"`, Python runtime, Frankfurt region, and one configured instance. Its configured branch is `test/add-object-atomic-enqueue-recovery`; the latest Live deploy is commit `b4d2f5c5aadee5f848afcc584c5b94575b6b26aa`. The root-level `gunicorn.conf.py` is absent from both that branch and the deployed commit, so the new `worker_exit` hook is **not active in the current Frankfurt deployment**. This PR itself is not deployed. Once a deployed revision contains the file, Gunicorn 23.0.0 default config path `./gunicorn.conf.py` plus the empty rootDir/repository-root working directory guarantees automatic discovery with the existing command; no start-command change is needed. No Render setting or deployment was changed. The service has one instance and Gunicorn's default is one worker, but Gunicorn worker recycling can overlap old and replacement workers.
- **Executor concurrency contract:** `_MEDIA_SYNC_EXECUTOR_LOCK` is process-local, not a cross-process singleton. Two overlapping workers may both start poller threads. This is safe for job ownership because each process receives a unique worker ID and `claim_next_media_sync_job()` atomically claims rows with `FOR UPDATE SKIP LOCKED`; heartbeat renewal and completion require the same owner and an unexpired lease. Thus workers may process different jobs concurrently, but a stale owner cannot renew or complete a job after its lease expires/reassigns. This is a per-job lease, not a global executor lease; duplicate pollers can add polling/reconciliation load.
- **Shutdown/recovery:** Gunicorn `worker_exit` runs in the exiting worker process and calls the same stop/join routine with a 10-second bound. If a job is still in-flight beyond that bound, shutdown is logged as a timeout; the daemon thread is terminated with the worker, its job lease is no longer renewed, and another worker can reclaim it only after the 300-second lease expires. No live overlap/recovery was exercised. The staging DB/queue identity and credential rotation blockers still prohibit enabling this path.
- **Execution path (code-only, opt-in):** `app.py` now has a guarded embedded start for `media_sync_executor.run_forever()` inside the existing acceptance Web Service. The embedded thread registers a bounded `atexit` fallback, and root `gunicorn.conf.py` wires Gunicorn's `worker_exit` hook to the same stop/join routine (10-second bound). This uses Gunicorn's worker lifecycle rather than overriding SIGTERM; the hook runs in the worker process. The routine reports success only after the thread is confirmed dead; it does not claim that a Free Web Service is continuously available. Gunicorn automatically discovers `gunicorn.conf.py` from its working directory, including the existing `gunicorn app:app --timeout 240` command. It is considered only after the staging bot identity probe succeeds and read-only `getWebhookInfo` confirms the exact acceptance webhook URL; it requires `MEDIA_SYNC_EXECUTOR_ENABLED=true`, the exact acceptance service ID, queue/auth/webhook-secret configuration, validated staging DB URL and Cloud.ru client/bucket preflight. The flag defaults OFF; this change did not enable it or deploy the code. The local staging Worker remains OFF and no Render Background Worker is created. Because the Frankfurt service is Free and may sleep, this embedded loop is opportunistic, not a continuous-worker guarantee. Stage 3 remains runtime-incomplete until credentials/DB identity/migrations/bucket are confirmed and the owner separately approves enabling/deploying the path.
- Cloud.ru S3 adapter validates the endpoint, bucket/key, content type and SHA-256; uploads are verified with HEAD metadata and deterministic object keys. The media queue now uses PostgreSQL `clock_timestamp()` for lease expiry/reclaim, lease creation/renewal, owner checks and retry/defer scheduling; transaction-stable `NOW()` could otherwise accept a stale lease after a row-lock wait. Regression tests cover claim, renewal, completion, retry and defer paths. Unit/PG tests do not prove a real private bucket, credentials, permissions, throughput or Cloud.ru reachability.
- Fixed a credential-forwarding edge in Telegram media download: both token-bearing `getFile` and file-download GETs now disable redirects and reject 3xx before consuming a response. Regression tests assert redirect suppression and response closure.
- Latest code-and-test SHA: `540030f152bbb265c9a86290f73e6d716e09b415` (includes the guarded opt-in executor thread and fail-closed local Worker owner/URL pairing; the executor remains disabled by default and was not deployed). Python CI: **988 passed, 11 skipped, 38 subtests**, `py_compile` passed (push run [48843923312](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48843923312)); disposable PostgreSQL 16 migration 001–011/media integration: **2 passed** on preceding code-and-test SHA `bd63ea32c808a25e6844f369d33dbd5b2bafe199` (PR run [48840495067](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48840495067)). The latest change is code/tests/config-example only; no migration changed. These checks cover code/schema on disposable infrastructure, not Cloud.ru or live staging.

### Second Telegram bot — routing and identity checkpoint (2026-12-11)

- The application process is intentionally single-bot: `app.py` reads one `TG_BOT_TOKEN` and one `TELEGRAM_WEBHOOK_SECRET` from its own service environment. Fresh logs identify acceptance as the observed `@KiraF_StagingBot` owner. Both Frankfurt services expose the token/secret variable names, but values were not read, so whether test-FRA has the same bot or a separate token is unproven. This is not a multi-bot router; two bot identities must not share one process configuration.
- The webhook endpoint is `POST /telegram`; when queue/auth mode is enabled, a valid Telegram secret header is mandatory, and user authorization is then resolved against the PostgreSQL team access table. The local parser Worker uses explicit `RENDER_SERVICE_URL` plus its own `LOCAL_SERVER_SECRET`; it does not need the Telegram bot token. `worker_config.resolve_render_url()` now requires `TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID` for local staging team-worker mode and pins it to the current static acceptance-only owner plus exact matching `RENDER_SERVICE_URL`; test-FRA, Oregon, missing owner ID and mismatched URLs fail closed. `.env.staging.example` contains a placeholder, and the user's local `.env` was not touched. Render-hosted services retain exact service ID→URL mapping. The server-side media executor separately requires verified bot identity and exact `getWebhookInfo` acceptance URL. The server-side media executor does need the staging bot token to resolve persisted Telegram file IDs.
- The current code's read-only bot identity probe covers both Frankfurt service IDs (`srv-dc7loojm8hqs738499bg` test-FRA and `srv-dcc5cr6q1p3s738efk3g` acceptance) and requires `@KiraF_StagingBot`; it does not impose that identity on production/Oregon. Based on fresh read-only Render logs, the static webhook setter is now pinned to the observed acceptance owner only; test-FRA is explicitly denied. No configurable URL/service-ID/username overrides are consumed. `STAGING_TELEGRAM_WEBHOOK_DIAGNOSTICS_ONLY=true` is a fail-closed guard that prevents all Telegram API calls from the setter. The code change is not deployed and did not alter the live webhook.
- Fresh Render read-only logs for 2026-12-11 16:30–17:20 UTC: acceptance service started `gunicorn app:app --timeout 240` at 16:43:42; startup reported queue/auth enabled and token present, PostgreSQL probe OK, migrations up-to-date, expected bot identity, `setWebhook` success, and `getWebhookInfo` host `kiraf-add-object-acceptance-fra.onrender.com`, pending=0, no last error. It received SIGTERM at 17:10:15; Render events returned no event in that interval, so the cause is undetermined. Test-FRA had no logs in the same interval. This is read-only evidence from currently deployed older branches, not PR #245.
- Environment-variable name inspection (values not read): both Frankfurt services expose `TG_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `LOCAL_SERVER_SECRET`, and team queue/auth flags. Acceptance additionally exposes `STAGING_TELEGRAM_WEBHOOK_BOT_USERNAME`, `STAGING_TELEGRAM_WEBHOOK_DIAGNOSTICS_ONLY`, `STAGING_TELEGRAM_WEBHOOK_SERVICE_ID`, and `STAGING_TELEGRAM_WEBHOOK_URL`; the current PR code does not consume these override names. Live logs indicate acceptance was the webhook owner at that observation, and the PR setter is statically pinned to acceptance; the legacy overrides cannot redirect it. Local staging Worker routing is now fail-closed: `TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID` must be the acceptance service ID and `RENDER_SERVICE_URL` must equal the static acceptance URL. The example uses a placeholder, so the local Worker cannot start until the owner confirms and configures the pair. Do not change live webhook, local files, env or secrets.
- This is code in the PR branch, not deployed runtime evidence. Historical Frankfurt Render logs from the earlier read-only inspection reported the expected bot identity and webhook configured, but they do not prove that the current PR code is deployed or that current service secrets/DB target are correct. Do not read secret values or change webhook configuration.
- Remaining external gates: Aiven credential rotation is unconfirmed; exact DB/queue identity is unproven; migrations 010/011 have not been applied to live staging; Cloud.ru private bucket/credentials are not provisioned; and no authorized media executor process is running. Local staging Worker remains OFF.

### Current integration hardening (2026-12-11)

- Staging acceptance connections use `connect_staging_database()`: validate the approved target and suppress raw PostgreSQL driver exceptions; regression checks both exception text and formatted traceback for DSN/password leakage.
- Staging pool checkout and shutdown logs emit exception types only; they do not emit driver/pool tracebacks. Tests inject fake DSNs into failing pool operations and assert they are absent from errors and logs.
- The manual read-only staging-admin GitHub workflow now suppresses PostgreSQL driver exception text and reports only the exception type. It was not dispatched. `main` still has the previous workflow until an approved merge/backport; do not dispatch it from `main` before the fix is active.
- The authenticated local media API helper in `local_media_uploader.py` forces `allow_redirects=False` and closes responses. HTTP 3xx is a retryable failure, not a redirect; `X-Local-Secret` is never forwarded to another host. Regression covers HTTP 302, response closure and retry-wait.
- Local spool capacity guard is read-only/fail-open for optional copies: 10 GiB high-water / 2 GiB free reserve by default, with total/pending bytes, valid manifest count, oldest pending age and free disk metrics. No automatic deletion.
- Local media manifest attachment and uploader startup now share `local_media_upload_mode_enabled()`, which requires local spool, local upload and PostgreSQL team queue mode. Spool-only mode remains possible; the legacy queue cannot receive a manifest while the uploader is stopped.
- VK `send_to_tg` selects the largest valid photo rendition by width × height rather than assuming the last `sizes[]` entry is largest.
- Historical integration checkpoint (superseded by the Cloud.ru Stage 3 checkpoint above): HEAD `14bbd4f6f3a8611e867645fabefc77773e19a655` passed **967 tests, 11 skipped, 38 subtests** and `py_compile` (run [48826811337](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48826811337)). Its disposable PostgreSQL media integration evidence remains historical; the newer code-tested SHA and runs are recorded above. No staging DB, Cloud.ru bucket, Render configuration/service state or external delivery was mutated.
- Historical handoff note: PR #245 HEAD is always read from live metadata. The docs-only CI run on `5983098210b817fb39049e57989ea10f153dfde1` (967 passed, 11 skipped, 38 subtests; run [48831003562](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48831003562)) predates the current media downloader and second-bot identity fixes; the newer code-tested SHA is recorded above.
- PR #205 residual line-by-line review was refreshed against PR #245 at the preceding checkpoint; Cian challenge recovery, acceptance service identity, and durable queue/event protections are present or superseded by stronger #245 behavior. Deliberately excluded: startup migrations, webhook target overrides, and hide-Add keyboard UX; see `GIT_STATE.md` / `RISKS_AND_TODO.md` for file-level disposition. The old CI run references here are historical; current validation is recorded in the Cloud.ru Stage 3 checkpoint above.
- Add Object Telegram status now distinguishes a retryable outbox error (`attempts < 3`) from exhausted or unknown attempt state. If outbox insertion/confirmation failed and no durable delivery row exists, the callback explicitly says no automatic retry exists and requests manual review; the draft's `vk_status=error` is persisted without overwriting a concurrently finalized delivery. Regression coverage includes attempts 2/3 and enqueue failure.
- Saved listing drafts retain the explicit Add action path for a new publication intent; the PR #205 regression for this path was added to #245. An additional regression proves an outbox-managed sender does not reread stale source status after remote send; both are included in the 967-test run.
- **Security blocker remains:** the earlier staging Aiven `DATABASE_URL` exposure in PR #205 is not undone by log redaction. Treat that credential as compromised until rotation and dependent secret-store updates are confirmed. No rotation is recorded; do not use it for staging work. No secret is reproduced here.


### Render topology and runtime verification — live read-only snapshot 2026-12-11

**Важное уточнение владельца staging (2026-12-11):** staging-контур сейчас размещён во Frankfurt на существующих Render Web Services. Отдельный локальный staging Worker на ПК в данный момент выключен; его отсутствие не означает, что staging Web Services не работают или что нужен Render Background Worker. Render Background Worker в workspace действительно не обнаружен, но это отдельный тип ресурса и создавать его не требуется для текущей схемы. Локальный Worker не запускать, пока отдельно не подтверждены staging DB/queue identity и изоляция Chrome/CDP-профиля. Это уточнение заменяет прежнюю ошибочную трактовку отсутствия Render Background Worker как отсутствия staging Worker-инфраструктуры.

- Render workspace: four Web Services, no `background_worker`; all four services have `autoDeploy=no`. No service, deploy, configuration, secret, webhook or database setting was changed.
- Production `vk-to-telegram-1` (`srv-d90ja4btqb8s73ft58a0`) is Free/Oregon on `production-hotfix-base-20261205`; latest live deploy `414f530b3d2a5925b7c7fab67efeebf0562d9d5e` (2026-12-09).
- Frankfurt `vk-to-telegram-test-fra` (`srv-dc7loojm8hqs738499bg`) is Free on `feature/postgres-foundation`; latest live deploy `0cb88aaae0e19ebd0974a5ab4914cac2f8cfe65d` (2026-12-07).
- Frankfurt `kiraf-add-object-acceptance-fra` (`srv-dcc5cr6q1p3s738efk3g`) is Free on `test/add-object-atomic-enqueue-recovery`; latest live deploy `b4d2f5c5aadee5f848afcc584c5b94575b6b26aa` (2026-12-09). Neither Frankfurt service runs the current PR #245 branch.
- Fresh read-only logs queried for 2026-12-11 16:30–17:20 UTC. Acceptance (`srv-dcc5cr6q1p3s738efk3g`) ran `gunicorn app:app --timeout 240`; startup at 16:44 UTC reported PostgreSQL probe `ok`, migrations `up_to_date=true`, expected bot identity `@KiraF_StagingBot`, successful `setWebhook`, and `getWebhookInfo` configured with host `kiraf-add-object-acceptance-fra.onrender.com`, pending=0, no last error. It received SIGTERM at 17:10:15 UTC; no Render event explained the termination. Test-FRA (`srv-dc7loojm8hqs738499bg`) had no logs in the same window. These logs show the acceptance service could reach its configured DB, but do not identify that DB as the intended Aiven instance or the Render Free PostgreSQL resource. They also show acceptance as the observed webhook owner, consistent with the PR's current static acceptance-only setter target. The PR is not deployed and no live webhook was changed.
- Earlier 2026-12-11 observation: test-FRA and acceptance each emitted clean Gunicorn `SIGTERM` after roughly 15 minutes. In the later 16:30–17:20 UTC window, acceptance restarted and again shut down cleanly at 17:10:15; no Render event explained it, so do not assert idle spin-down as the cause. Test-FRA had no logs in that later window. Neither service is a continuously running Worker.
- Historical 2026-12-09 errors remain relevant: test-FRA had repeated pool connection timeouts; acceptance had `LISTING_CALLBACK_DB_CLAIM_FAILED action=add_db`, `/telegram` handler errors and one Gunicorn worker SIGKILL/OOM warning. The later successful startup probes do not erase those historical signals.
- Separate Render Free PostgreSQL `vk-to-telegram-staging-pg` (`dpg-dbvhmcou01pc73ds7000-a`) is in Oregon, status `available`, expiration 2026-12-19. Direct read-only MCP SQL inspection was blocked because its external IP allowlist is empty. The allowlist was not changed; therefore its schema/migration ledger and relationship to either Frankfurt app remain unverified.
- No secrets or environment-variable values were read. The exact DB identity used by the Telegram webhook owner remains unproven. Do not start a Worker or run migrations until the exposed Aiven credential is rotated and DB identity/CDP profile ownership are verified.

### Worker sending-lease heartbeat bound (2026-12-11)

- The team Worker API transitions jobs to `sending` with a 120-second lease. The local Worker previously allowed `AVITO_WORKER_LEASE_RENEW_SECONDS` up to 300 seconds, so a custom interval could exceed the sending lease and let an active delivery expire before its first heartbeat.
- The effective heartbeat interval is now clamped to 10–60 seconds. Added a regression test with a configured 300-second value; the effective interval remains 60 seconds.
- `docs/project-context/QUEUE_WORKER.md` records the relationship between the 60-second cap and the 120-second sending lease.
- Latest code-tested SHA `51e645c4d5e6cf84ea826b1a40a8f457eed45cf7`: **962 passed, 11 skipped, 38 subtests; py_compile passed** (Python run [48816470043](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48816470043)); full migrations 001–011 + media repository on disposable PostgreSQL 16: **2 passed** (run [48817448949](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48817448949)). This is not staging acceptance.

### Avito/Cian queue acknowledgement and error logging (2026-12-11)

- Cian acceptance acknowledgements now use the shared Telegram delivery classifier; ambiguous/rejected acknowledgements are logged without claiming the already-enqueued job failed.
- Unhandled Cian/Avito queue preparation failures now return retryable HTTP 503 rather than acknowledging the webhook and sending a potentially false “queue failed” message. Durable event-key uniqueness makes replay after a committed enqueue idempotent.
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

### Operational safety and staging blockers (2026-12-11)

- Локальный Worker на ПК сейчас выключен; staging обслуживается существующими Frankfurt Render Web Services. Не создавать для этого отдельный Render Background Worker. Перед включением локального staging Worker отдельно подтвердить DB/queue identity и изоляцию Chrome/CDP. Production Worker/профили не перенастраивать.
- Staging webhook-owner и Frankfurt Worker API пока не доказаны как одна Aiven database identity. Aiven staging и отдельный Render Free PostgreSQL resource — разные targets; не считать их взаимозаменяемыми.
- В PR #205 записано, что staging Aiven DATABASE_URL credential попал в pytest output. Ротация не подтверждена; до неё credential считать раскрытым. Не копировать URL/пароль в чат, PR или документацию; любые secret rotations — отдельная согласованная операция.
- Второй staging Telegram bot создан, но текущая webhook/secret/DB wiring и полный E2E readiness не подтверждены.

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

### VK photo rendition selection (2026-12-11)

- VK wall-post photo extraction now selects the largest valid rendition by width × height instead of trusting the last item in the API sizes array. Invalid/missing URLs are ignored; the selected URL is trimmed.
- Added regression coverage with large/small renditions. CI on code-tested SHA `d9566f70f6169282889a0a8a300a134eeee62da1` passed (962 passed, 11 skipped, 38 subtests).

### Где находится работа сейчас

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Авторитетная стабильная ветка: `main`, HEAD `520cefa6468d58c83ef8972c2b5b9bd1fdc32329`. Это baseline; интеграционная разработка ведётся отдельно.
- Основная рабочая интеграционная ветка: `fix/telegram-legacy-callback-idempotency`.
- Исторический integration snapshot до media redirect/bot identity fixes: PR #245 был Draft/Open/unmerged, latest tested SHA `51e645c4d5e6cf84ea826b1a40a8f457eed45cf7`, 143 changed files. Его CI результаты и spool capacity details сохранены как история; актуальный tested SHA `065bba7a0eb4fe576425a25580d10645e68e8c99` и 144 changed files отражены в текущем handoff выше.
- PR #245 собирает PostgreSQL foundation и cumulative stack Cian/Worker, catalog/VK outbox и webhook idempotency. Он не означает, что код уже находится в `main`, развернут на Render или принят staging/production.
- `feature/postgres-foundation` — более ранняя долгоживущая foundation/staging ветка, от которой развивалась значительная часть stack. Её нельзя путать с текущей интеграционной веткой PR #245 и с `main`.
- [PR #211](https://github.com/KiraFox777/vk-to-telegram/pull/211), branch `docs/current-ops-checkpoint-2026-12-10`, — отдельный Draft docs-only PR в `main`, не входит в #245. Его полезные safety facts перенесены в актуальный handoff: staging работает на Frankfurt Render Web Services, локальный staging Worker на ПК сейчас выключен; staging DB identity не подтверждена; Aiven и Render Free PostgreSQL — разные ресурсы; в Render workspace не обнаружен отдельный background Worker. Сам PR остаётся открытым.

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
- [PR #204](https://github.com/KiraFox777/vk-to-telegram/pull/204), `fix/catalog-vk-outbox-send-retry-limit` — его тестовый intent адаптирован к текущему progress-aware SQL guard в #245; буквальный predicate из старого diff устарел. PR остаётся открытым как source history.
- [PR #205](https://github.com/KiraFox777/vk-to-telegram/pull/205), `test/add-object-atomic-enqueue-recovery` — ключевые atomic outbox/source-listing transitions, lease fencing, attempt accounting, sender handoff и Cian recovery присутствуют в #245. Startup migration switch и configurable webhook target override сознательно не перенесены; branch remains open and must not be merged wholesale. В PR #205 зафиксировано раскрытие staging Aiven DB credential в pytest output; credential считается скомпрометированным до подтверждённой ротации.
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

### Последняя проверка CI

- Актуальный code-validation HEAD `db7904f6b4af673053faf330b93ab603159927b8`: **749 passed, 10 skipped, 38 subtests passed; py_compile passed** (push run [48777859513](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48777859513)); PR runs [48777866764](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48777866764) и [48777868709](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48777868709) также success.
- VK outbox repeat enqueue теперь append-only для terminal history: новая попытка получает новый UUID, активный delivery возвращается без переписывания error history/photo progress.
- Telegram owner notice теперь создаётся только для окончательного результата доставки. Retryable `error` не занимает уникальный notification slot; уведомление об ошибке создаётся лишь когда исчерпан retry budget. Это позволяет последующей успешной попытке доставить корректное success notice.
- Все VK API POST-вызовы (получение upload URL, загрузка/сохранение фото, messages.edit/send) теперь запрещают HTTP redirects. Redirect от messages.edit/send трактуется как `unknown`, без автоматического повторения; это не позволяет переслать `access_token` из POST body на другой host по 307/308. Добавлены redirect regression tests.

- На code-validation commit `3b77cd29cfdf1cb05a85ffef816a4c1a6b47ade7`: **745 passed, 10 skipped, 38 subtests passed; py_compile passed** (run [48773740855](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48773740855)).
- Текущий на тот момент HEAD `0185001f5dd60c92271f94679488069bf54e8d19` получил успешные push/PR workflow runs [48773957873](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48773957873), [48773965665](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48773965665), [48773969809](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48773969809). Push run подтвердил 745 passed, 10 skipped, 38 subtests passed; py_compile step success.
- 10 skipped включают opt-in PostgreSQL acceptance tests, которые создают/удаляют изолированную схему в staging DB; в этой работе они не запускались без отдельного разрешения.
- CI — автоматическая проверка кода, не доказательство staging/production readiness.

### Что делает текущий инженерный проход

Работа ведётся как cumulative reliability/release-readiness review, не как серия несвязанных маленьких PR:
1. Проверять весь интегрированный путь webhook → durable event/job → Worker lease → parser/Telegram → catalog/VK outbox/notification.
2. Искать расхождения между отдельными PR и конечным cumulative diff #245: транзакционные границы, owner/lease fencing, повторные события, uncertain external outcomes, миграционные prerequisites, main-only workflows.
3. Исправлять найденные дефекты прямо в существующей ветке #245, добавлять регрессионные тесты, запускать CI и синхронизировать существующую документацию.
4. После кода — закрывать runtime blockers только read-only проверками и готовить rollout/rollback checklist. Не объявлять готовность по одному зелёному CI.

### Текущие release blockers / неизвестные факты

1. PR #245: **144 changed files** at the latest live metadata snapshot; exact HEAD/commit count must be read from GitHub. Key functional PR #204/#205 changes are selectively reconciled. Remaining review is risk-focused (migrations, startup workflows, runtime paths), not a blind merge of diverged branches. PR #217's remaining assertion is superseded.
2. Не доказано, что staging webhook-owner и Frankfurt Worker API используют одну и ту же staging Aiven database. Значения DATABASE_URL/секретов не читались. Render Free PostgreSQL resource не считать этой Aiven DB.
3. Staging Aiven ledger 001–009 — последнее подтверждённое состояние (2026-12-09); migrations 010 и 011 не подтверждены как применённые и должны считаться pending до нового read-only preflight. Disposable PostgreSQL CI применил 001–011, но это не staging acceptance. Любое применение — только после отдельного разрешения.
4. Dedicated local staging Worker на ПК сейчас OFF; не запускать его до credential rotation, подтверждения DB/queue identity и отдельной Chrome/CDP isolation. Production Worker и его профили остаются отдельными production-only ресурсами: не использовать их для staging и не перенастраивать. Frankfurt Render Web Services — действующая staging-инфраструктура; Render Background Worker создавать не требуется и запрещено.
5. Cian Worker config ожидает CDP port 9224, но прежняя browser audit связывала 9224 с primary profile и 9231 с тестовым. Текущий mapping port ↔ user-data-dir не подтверждён.
6. Ранее были PostgreSQL pool/connectivity timeouts и HTTP 503; первопричина Aiven connectivity не установлена. Нельзя запускать Worker против неподтверждённой очереди.
7. Второй staging Telegram bot создан, но текущая webhook/secret/DB wiring и полный E2E readiness не подтверждены.
8. Stage 3 media ingestion из source PRs #172/#173 селективно интегрирован в #245: media repository/executor, Cloud.ru adapter, Telegram ingest, локальный Worker spool/uploader и API. Migration `011_media_ingestion.sql` проверена в disposable PostgreSQL CI, но не применялась к Aiven. Cloud.ru bucket/credentials не provisioned. `media_sync_executor.py` остаётся отдельным CLI и теперь имеет guarded opt-in daemon-thread entry в существующем acceptance Web Service после identity/DB/Cloud.ru preflight; `MEDIA_SYNC_EXECUTOR_ENABLED` defaults OFF, код не deployed, активного consumer нет. Render Background Worker создавать запрещено; local staging Worker и media flags остаются OFF. Graceful shutdown and spool capacity guard проверены CI; automatic cleanup запрещён до утверждения retention policy.
8. Полный staging E2E Avito/Cian/Youla → Telegram, catalog/draft/notification и restart recovery ещё требует контролируемого отдельного окна. CAPTCHA только вручную.

### Что запрещено без отдельного явного разрешения

Не merge-ить PR; не deploy/restart; не менять Render env/webhooks/infra; не применять миграции; не писать в реальные DB/queue; не использовать production Worker/профили для staging; не запускать dedicated local staging Worker; не создавать Render Background Worker; не отправлять реальные Telegram сообщения и не публиковать VK; не выполнять listing actions; не обходить CAPTCHA; не читать/раскрывать секреты. Не изменять локальные пользовательские worktrees, stash или защищённые Chrome profiles.

### Как следующему чату продолжать

1. Сначала прочитать этот блок в `docs/project-context/README.md`, затем [GIT_STATE.md](GIT_STATE.md), [RISKS_AND_TODO.md](RISKS_AND_TODO.md), [ARCHITECTURE.md](ARCHITECTURE.md), [CATALOG_VK_ROLLOUT_CHECKLIST.md](CATALOG_VK_ROLLOUT_CHECKLIST.md), [CHANGELOG.md](CHANGELOG.md), [TELEGRAM_DELIVERY_RELIABILITY.md](TELEGRAM_DELIVERY_RELIABILITY.md).
2. Проверить GitHub PR #245: текущие head SHA, base/head, CI и changed files. Не считать SHA из handoff текущим без проверки.
3. Продолжать в `fix/telegram-legacy-callback-idempotency` и обновлять PR #245; не создавать дублирующий integration PR и не начинать работу с `main`/устаревшей feature ветки.
4. Выбрать следующий крупный незакрытый correctness/release blocker и продолжить без повторного аудита уже подтверждённых участков.
5. Оставить PR Draft и не выполнять запрещённые live операции.

---

# Исторический snapshot — 2026-12-10 (superseded by the 2026-12-11 current handoff above)

**Текущая рабочая ветка:** `feature/postgres-foundation`.  
**Открытые Draft PR:** [#208](https://github.com/KiraFox777/vk-to-telegram/pull/208) → [#209](https://github.com/KiraFox777/vk-to-telegram/pull/209) → [#210](https://github.com/KiraFox777/vk-to-telegram/pull/210). Все три PR открыты, не слиты; #209 основан на #208, #210 — на #209. Не менять порядок интеграции без проверки актуальных base/head.

## Проверенное состояние на 2026-12-10

- PR #208 HEAD `83eb15f76dcae5dff874e252348b14ded9d35c35`: Python tests и Listing UI cache tests — success (runs [48401842105](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48401842105), [48401841494](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48401841494)).
- PR #209 HEAD `c6ed900dc7560fac02a1d71a6e0c7881edb9294d`: Python tests — success ([run 48441095091](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48441095091)).
- PR #210 code HEAD `1a6198215e29ab86fc36909b2a6498649126973f`: Python tests and compile — success ([run 48444913284](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48444913284)). Subsequent commits in that branch only refresh project documentation and do not change the tested code or tests.
- Эти результаты относятся к указанным HEAD/CI runs; локальный полный набор тестов в этой проверке не запускался.
- CIAN: удалён доказанно проблемный глобальный `Upgrade-Insecure-Requests`; добавлен захват настоящего main-document response после ручного refresh. Первоначальный ServicePipe challenge/blank page остаётся нерешённым; CAPTCHA только вручную.
- Worker: heartbeat повторяет только временные network/timeout/5xx ошибки с ограниченным окном; постоянные ошибки и HTTP 409 fail-closed. Повторный claim тем же уникальным worker instance возвращает его активную задачу.
- Render: часть HTTP 503 коррелировала с PostgreSQL pool timeout; Free idle spin-down — отдельный фактор. Первопричина Aiven connection failures не установлена.

## Staging gate — не запускать Worker

Historical read-only preflight snapshot (2026-12-10): Aiven staging DB connected, 41 job в `done` и одна просроченная `processing` job. Её lease принадлежал `local-listing-worker-staging-42ce820cd4be`; исход Telegram-доставки тогда не был подтверждён, очередь была помечена BLOCKED. Это не текущее runtime наблюдение: позже владелец подтвердил, что local staging Worker на ПК OFF. Не сбрасывать старую job и не запускать Worker без отдельной сверки.

Отдельно не доказано, что webhook-owner и Frankfurt Worker API используют один и тот же Aiven database identity. CDP 9224 не был доступен в последнем аудите; два локальных MAIN Worker процесса наблюдались ранее. Эти блокеры требуют read-only перепроверки перед контролируемым E2E.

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
- Реальные проверки Avito/Cian — только в отдельно согласованное окно, с включённым VPN; CAPTCHA/challenge решается вручную в видимом Chrome.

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

- [Stage 2: media storage audit and duplicate matching](ADD_OBJECT_STAGE_2_MEDIA_AND_DUPLICATES_2026-12-03.md) — canonical address matching, categorical room keys, and the selected Cloud.ru Evolution Object Storage provider; account/bucket/configuration remain a separate staging prerequisite.
