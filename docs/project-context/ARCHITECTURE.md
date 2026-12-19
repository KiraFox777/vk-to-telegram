# Архитектура KiraF — актуальная модель на 2026-12-11

> Раздел ниже дополняет исходное описание архитектуры от 2026-11-12. Старые описания in-memory queue и ранних staging путей — исторические; различать legacy и PostgreSQL team queue.

## Runtime paths

| Путь | Назначение | Runtime / границы |
|---|---|---|
| Legacy `/worker/*` | Старый Avito/Cian processing path | In-memory `avito_queue.py`; локальный parser Worker; не смешивать с PostgreSQL team queue |
| PostgreSQL `/team-worker/*` | Durable team queue и jobs для отдельного staging/second-bot контура | PostgreSQL leases, claim/heartbeat/complete/fail; локальный Worker выполняет browser parsing |
| Catalog VK `/catalog-vk/process-next` | Durable VK publication outbox processing | Worker выполняет fenced outbox шаги; lease owner и delivery ID передаются sender |
| Telegram/VK webhooks | Приём входящих событий | Durable `incoming_events` claims; retryable до необратимой отправки, ambiguous outcome -> `unknown` |
| Youla | Отдельный server-side путь | Синхронный parser/delivery path; pre-delivery failures должны оставаться retryable |

## Кнопки карточки в Telegram

При первой выдаче и при возврате к карточке используется `listing_main_keyboard` из `team_worker_api.py`. В верхнем ряду «Опубликовать» открывает предпросмотр перед публикацией на стене ВК. В нижнем ряду «Редактировать» открывает черновик, а «Добавить объект» запускает добавление в каталог с обработкой ВК. Отдельная команда «Добавить в БД» в редакторе сохраняет объект без отправки в ВК.

## Слои надёжности

1. **Ingress/idempotency:** уникальный event key, stable provider identity, claim token и статусы `processing/sending/done/error/unknown`. Active processing duplicate может вернуть retryable response; terminal/sending/unknown duplicate не инициирует повторную внешнюю отправку.
2. **Durable queue:** enqueue idempotent; потерянный ответ после commit не должен создавать вторую задачу; claim/lease fenced по worker identity и сроку действия. Lease expiry/renewal/ownership checks в team_jobs.py и team_events.py используют PostgreSQL clock_timestamp(), а не transaction-stable NOW(), чтобы ожидание row/advisory locks не продлевало истёкший lease.
3. **Worker execution:** heartbeat может ограниченно восстанавливаться после transient network/timeout/5xx; постоянная ошибка или потеря lease запрещает отправку результата. Parser Worker локальный, так как использует управляемые Chrome/CDP профили и ручное прохождение CAPTCHA. Cian loader может один раз перезагрузить исходный URL после того, как вручную пройденный challenge был обнаружен в другой вкладке того же CDP context; CAPTCHA не обходится автоматически.
4. **External delivery:** подтверждённый success, явный rejection и ambiguous result различаются. При неоднозначном результате не выполняется blind retry; фиксируется `unknown` и требуется reconciliation. Все обнаруженные Telegram Bot API POST call sites отключают redirects; 3xx в классифицируемых delivery paths остаётся unknown и не запускает fallback.
5. **Catalog/VK outbox:** outbox и source listing/draft меняют состояния транзакционно; финализация fenced по живому lease; повторная публикация соблюдает edit/new policy и не должна порождать дубликаты. Cross-source duplicate guard учитывает не только текущий vk_status/outbox status, но и исторический source_listings.vk_sent_at; ошибка поздней repeat-попытки не стирает факт прежней успешной публикации.
6. **Migration safety:** read-only preflight отделён от apply; migration workflow manual-only, typed confirmation, exact staging DB validation.

## Важная граница гарантий

Проект не обещает exactly-once для внешних Telegram/VK API: удалённая система может принять запрос, а подтверждение/запись результата потеряться. Правильное безопасное поведение — остановиться в `unknown`, не делать автоматический повтор, обеспечить durable evidence и ручную сверку.

## Текущая готовность

Кодовая реализация этих слоёв собрана в Draft PR #245, а не в main/production. Unit/mock/CI coverage успешна на указанном HEAD; staging runtime wiring, миграция 010, изолированный staging Worker, CDP mapping и полный E2E ещё не подтверждены. Не трактовать эту архитектурную документацию как разрешение на запуск.

---

# Архитектура проекта

Дата актуализации: **2026-11-12**. Описание относится к GitHub main после merge PR #30 (commit 59df5d5).

## Назначение

Проект принимает ссылки на объявления недвижимости, обрабатывает их и передаёт результат в Telegram, после чего предлагает пользователю отдельные действия через две независимые VK-панели. Для Avito и Cian используется общий локальный worker. Youla остаётся отдельной существующей функциональностью.

## Основные компоненты

| Компонент | Файл | Роль |
|---|---|---|
| Telegram webhook / Flask API | app.py | Принимает ссылки, управляет заданиями, отправляет Telegram-результаты, вызывает VK workflows |
| Очередь | avito_queue.py | In-memory очередь заданий и guarded state transitions |
| Локальный worker | avito_worker.py | Забирает задания с Render, выбирает парсер, возвращает результат |
| Avito parser | avito_parser.py | Извлекает поля Avito и фотографии |
| Browser loader | avito_parser_playwright.py | Открывает Avito/Cian в установленном Chrome через Playwright |
| Cian parser | cian_parser.py | Разбирает HTML/ответ Cian и нормализует поля |
| Worker configuration | worker_config.py | Проверяет адрес Render и блокирует неявное подключение к production |
| VK wall workflow | vk_workflow.py | Черновик, редактирование, preview и явная публикация на стену VK |
| VK database workflow | vk_database.py | Отдельный черновик и добавление в базу VK |
| GitHub Actions | .github/workflows/tests.yml | Запускает pytest и компиляцию worker-модулей |

## Полный путь Avito/Cian

1. Пользователь присылает ссылку в Telegram.
2. app.py определяет допустимый hostname и нормализует прямую ссылку на Avito/Cian к HTTPS.
3. Render webhook ставит задание в avito_queue.py; Cian больше не загружается и не парсится непосредственно в Render handler.
4. Локальный Windows worker циклически вызывает Render endpoint POST /worker/claim.
5. Worker определяет hostname: cian.ru/поддомены → Cian; avito.ru/поддомены → Avito.
6. Avito проходит через parse_avito(); Cian открывается локальным Chrome функцией fetch_cian_page(), затем HTML разбирается parse_cian_html().
7. Worker скачивает фотографии, преобразует их в Base64 (до 10 изображений) и формирует единый объект результата.
8. Worker отправляет результат на POST /worker/complete/<job_id>.
9. Render проверяет возможность перехода задания к отправке, отправляет текст/фото в исходный Telegram chat и фиксирует результат.
10. После успешного основного Telegram-этапа вызываются независимые VK-панели: подготовка поста на стену и добавление в базу. В зависимости от настройки VK actions могут быть отключены.
11. Пользователь отдельно принимает решение о публикации на стене или добавлении в базу. Подготовка черновика не равна публикации поста на стене.

## Безопасность и переходы

- Worker API защищён заголовком X-Local-Secret; секрет берётся из LOCAL_SERVER_SECRET.
- Render принимает только поддерживаемые Avito/Cian hostnames с HTTPS; проверка использует parsed hostname, а не простое совпадение подстроки.
- Worker не выбирает production URL по умолчанию: требуется явно заданный RENDER_SERVICE_URL; для production требуется явный ALLOW_PRODUCTION_WORKER=true.
- avito_queue.py защищает изменения статусов lock-ом.
- begin_send() атомарно резервирует задание для внешней отправки; повторный/параллельный вызов не должен повторно начать доставку.
- release_send() используется только при подтверждённом отказе внешнего API.
- Неизвестный исход сетевого timeout не следует автоматически повторять: внешний сервис мог принять сообщение, даже если ответ потерялся.

## Две VK-панели

Потоки не объединять:
- vk_workflow.py — подготовка поста на стену VK.
- vk_database.py — добавление карточки в базу VK.

Общие поля результата могут использоваться обеими панелями, но draft state и callbacks независимы. Не заменять одну панель другой и не публиковать автоматически.

## Youla

Youla обрабатывается существующим отдельным handler/parser. PR #30 не ставил целью переписывать Youla. Любое изменение Youla требует отдельной задачи и проверки регрессий.

## Что хранится где

- Render queue находится в памяти Flask-процесса Render; это не Redis/Postgres и не постоянная очередь.
- Локальный worker, Chrome, Playwright и persistent browser profile работают на Windows-компьютере.
- Render хранит серверную часть приложения и обрабатывает webhook/API; браузерный парсинг Avito/Cian выполняется локально.
- Worker создаёт локальные диагностические логи в logs/.

## Важное ограничение

Успешное завершение основного Telegram-этапа и статус job не гарантируют, что каждая последующая VK-панель доставила своё сообщение без ошибки. Проверять отдельно Telegram, wall workflow и database workflow. Полная production проверка Cian на двух карточках подтверждена 2026-11-12; Avito E2E после merge ещё ожидает отдельного теста.


## Актуализация 2026-11-19 — безопасная доставка Telegram и два worker-контура

Tasks 010–013 и интеграция PR #80 добавили общую модель результата внешней Telegram-отправки:

- Успех подтверждается только HTTP success вместе с JSON `ok: true`.
- Подтверждённый отказ (`ok: false`) и `ConnectTimeout` позволяют одну текстовую fallback-попытку после отказа медиа.
- Неоднозначный исход (например, `ReadTimeout`, общий `ConnectionError`, нечитаемый/противоречивый ответ) не запускает fallback или автоматическую повторную отправку; результат фиксируется как `unknown`.
- Youla остаётся отдельным серверным путём Render. Avito/Cian используют локальный Worker; PostgreSQL team Worker работает через отдельный `/team-worker/*` API и включается независимо от legacy `/worker/*`.
- Публичные VK wall-post callbacks используют durable `incoming_events` claim state (`processing` / `sending` / `done` / `error` / `unknown`) в Draft PR #242 вместо process-local dedup sets. Confirmed delivery сохраняется как `done`, явный отказ возвращается VK на retry, ambiguous outcome становится `unknown` и не отправляется повторно. Внешняя доставка всё равно не является exactly-once: сбой между Telegram accept и записью `done` консервативно остаётся `unknown`.

Подробности Tasks 010–013, PR #80, fallback и ограничений — в [TELEGRAM_DELIVERY_RELIABILITY.md](TELEGRAM_DELIVERY_RELIABILITY.md). Интеграция PR #80 не означает, что team queue/auth включены в production или что Render был развёрнут.


---

## Актуализация 2026-12-02 — текущий staging и Telegram editor

Старое описание in-memory queue выше относится к legacy `/worker/*`. Для второго бота актуальный путь — PostgreSQL team queue через `/team-worker/*`, Aiven staging `proba-postgres-test/defaultdb`, отдельный Frankfurt Render service и локальный staging Worker для Avito/Cian. Youla остаётся синхронным server-side Render path.

Активный staging service: `vk-to-telegram-test-fra` (`srv-dc7loojm8hqs738499bg`), URL https://vk-to-telegram-test-fra.onrender.com, branch `feature/postgres-foundation`, Auto Deploy OFF. Последний проверенный deploy `dep-dc85bfuk1f9s73anh55g` LIVE на `715f0bf8357a3bff0c3633c1a0560cd047a25d6f`. Production `vk-to-telegram-1` не менялся.

Telegram result delivery использует альбом фото и отдельное control message. Управляющее сообщение связано с persistent listing draft; callbacks проверяют owner/context и атомарно claim-ят действие. Итоговая структура и логика редактора описаны в [EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md](EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md).

Важное уточнение по производительности: экспериментальный Redis UI cache отключён в Frankfurt (`LISTING_UI_REDIS_ENABLED=false`), PostgreSQL остаётся source of truth и используется fallback. Не трактовать исторические разделы с Redis/in-memory как описание активного callback path.


## Youla → Telegram photo delivery resilience (2026-12-05)

Telegram receives Youla photo URLs in `sendMediaGroup` and fetches the remote images itself. If any item cannot be fetched, Telegram can reject the entire album with `WEBPAGE_CURL_FAILED` (observed: `failed to send message #2`). The listing parse can therefore succeed while media delivery fails.

The staging/integration code must preserve this delivery policy:
- confirmed Telegram media rejection (`ok: false`) → exactly one text-only fallback attempt;
- connection timeout before connection establishment → one safe text fallback attempt;
- ambiguous response/network outcome (`ReadTimeout`, generic `ConnectionError`, malformed/contradictory response) → no fallback or automatic resend, to avoid duplicate delivery;
- only after confirmed Telegram delivery may downstream VK controls be sent.

Regression coverage lives in `tests/test_listing_pipeline.py`, including the concrete `WEBPAGE_CURL_FAILED: failed to send message #2` response. This is mock-only coverage, not live API verification. See [YOULA_TELEGRAM_PHOTO_DELIVERY_2026-12-05.md](YOULA_TELEGRAM_PHOTO_DELIVERY_2026-12-05.md). Production was deliberately left unchanged after a single incident; do not infer that this staging-branch behavior is deployed.


## Cloud.ru Telegram media sync execution — 2026-12-11

Telegram editor media references are durably queued in PostgreSQL. `media_sync_executor.py` processes only Telegram-originated `ingest_source` jobs, downloads verified media using the staging bot token, uploads to the private Cloud.ru bucket and commits READY state after HEAD/checksum verification. The local Avito/Cian parser Worker and its spool/uploader remain a separate path.

The executor remains usable as a standalone CLI, and #245 now adds an **opt-in daemon-thread entry inside the existing acceptance Frankfurt Web Service**. `app.py` considers startup only after the read-only bot identity probe verifies `@KiraF_StagingBot`; it then requires read-only `getWebhookInfo` to confirm the exact acceptance webhook URL, exact acceptance service ID, and `MEDIA_SYNC_EXECUTOR_ENABLED=true`, queue/auth/webhook-secret configuration, staging DB environment and URL validation, and Cloud.ru client/bucket preflight. The worker owner ID is unique per process; the thread is daemonized and stoppable. The flag defaults OFF; this code was not deployed or started.

This does not create a Render Background Worker and does not start the local staging Worker. The existing Frankfurt service is Free and may sleep, so an embedded thread is opportunistic rather than continuously available. Runtime acceptance remains blocked on Aiven credential rotation, proof that webhook owner and Worker API share the intended staging DB/queue, live migration ledger 010/011, private Cloud.ru bucket/credentials, and explicit owner approval to enable/deploy. Do not enable the flag or perform live acceptance as part of code-only work.


The local parser Worker has a separate fail-closed routing guard: when team queue/auth mode is enabled, `TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID` must identify the current acceptance-only webhook owner and `RENDER_SERVICE_URL` must match that exact URL. Test-FRA, Oregon, missing owner ID and mismatched URL are rejected. The repository `.env.staging.example` contains an explicit placeholder; no user-local file was changed. This does not start the Worker, and owner confirmation is still required before the placeholder is replaced.
