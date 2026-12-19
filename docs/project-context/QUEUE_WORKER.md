# Очередь, Render API и локальный worker

Историческая базовая документация legacy in-memory Worker на 2026-11-12 (main commit 59df5d5). **Не использовать этот вводный snapshot как описание текущей архитектуры.** Текущий PostgreSQL team queue, lease/claim semantics и ограничения staging описаны в актуальных разделах ниже и в [контрольной точке проекта](README.md).

## Компоненты

- Render Flask app: app.py.
- In-memory очередь Render: avito_queue.py.
- Локальный poller: avito_worker.py.
- Конфигурационные предохранители: worker_config.py.
- Авторизация worker API: заголовок X-Local-Secret, значение из LOCAL_SERVER_SECRET.
- Production Render URL: https://vk-to-telegram-1.onrender.com.

## Очередь

avito_queue.py хранит jobs в dict и pending deque под threading.Lock. Это in-memory queue, не Redis/Postgres и не постоянное хранилище.

Основные функции:
- enqueue(url, chat_id) — создаёт UUID job со статусом pending.
- claim() — выдаёт следующую pending job, переводит её в processing.
- begin_send(job_id) — атомарно переводит processing → sending, возвращает bool.
- release_send(job_id) — переводит sending → processing только после подтверждённого отказа внешней доставки.
- complete(job_id, result) — принимает только sending, переводит в done.
- fail(job_id, error) — допускает переход pending/processing → error; не перезаписывает sending/done/error.
- get_job(job_id) — возвращает копию состояния job.

### Переходы

```text
pending --claim--> processing --begin_send--> sending --complete--> done
   |                    |
   +------fail----------+------fail------------------------------> error

sending --release_send (confirmed external rejection)--> processing
```

Не возвращать sending автоматически в pending/processing при сетевом timeout. Неоднозначный timeout не доказывает, что Telegram не принял сообщение; слепой retry может дать дубль.

## Worker API

Все worker endpoints защищены проверкой worker_authorized() и заголовком X-Local-Secret.

| Метод | Endpoint | Назначение |
|---|---|---|
| GET | /health | Health check Render app |
| POST | /worker/claim | Забрать job |
| POST | /worker/complete/<job_id> | Передать результат и начать delivery |
| POST | /worker/fail/<job_id> | Сообщить об ошибке обработки |
| GET | /worker/status/<job_id> | Получить статус job |
| POST | /worker/enqueue | Создать job через API |

## Валидация URL

- разрешён HTTPS;
- host должен быть cian.ru или поддоменом *.cian.ru, либо avito.ru или поддоменом *.avito.ru;
- URL с username/password запрещён;
- похожие hostnames cian.ru.example.com и avito.ru.evil.example не проходят.
Проверка должна опираться на parsed hostname, а не на совпадение подстроки.

## Worker flow

1. Загружает .env.
2. worker_config.resolve_render_url() требует явный RENDER_SERVICE_URL.
3. Для удалённого адреса обязателен HTTPS; HTTP допустим только для loopback.
4. Production host блокируется, если явно не задан ALLOW_PRODUCTION_WORKER=true.
5. Проверяет LOCAL_SERVER_SECRET.
6. Каждые AVITO_WORKER_POLL_SECONDS секунд (default 10) вызывает POST /worker/claim.
7. Выбирает parser по hostname.
8. Собирает общий result JSON и до 10 фото в Base64.
9. Вызывает POST /worker/complete/<job_id>.
10. При исключении обработки вызывает POST /worker/fail/<job_id>.
11. Ошибки передачи и парсинга пишет в logs/render_transfer.log.

HTTP timeout в helper post() — 180 секунд.

## Что делает complete

- Проверяет существование job.
- Резервирует переход через begin_send(); если переход не разрешён — HTTP 409, внешняя доставка не начинается.
- Для обычного результата отправляет текст/фото в Telegram chat, откуда пришла ссылка.
- Для diagnostic-only результата отправляет диагностическое сообщение; VK workflows не вызываются.
- Проверяет Telegram HTTP response и JSON ok.
- При подтверждённом отказе освобождает резерв release_send(); при неоднозначном timeout оставляет sending, чтобы не рисковать дублем.
- После успешного основного Telegram этапа вызывает независимо send_prepare_message() и send_database_prepare_message() (если VK actions включены).
- Успешное завершение job не гарантирует безошибочную доставку каждой из двух VK-панелей: их результаты/ошибки проверять отдельно.

## Ограничения in-memory очереди

- Render restart может очистить текущие jobs и историю.
- Если worker завершится после claim, job может остаться processing.
- Очередь не имеет долговременной персистентности.
- Не менять на Redis/DB и не внедрять автоматический retry без отдельного согласования и плана миграции.

## Production и тесты

- Production worker работает на локальном Windows-компьютере и явно настроен на production через env opt-in.
- Не запускать второй worker с тем же Chrome profile.
- Unit/CI tests не заменяют реальные E2E проверки.
- После deploy Cian прошёл два реальных теста 2026-11-12: 9/9 и 6/6 фотографий.
- Avito/Cian real E2E проводить только в согласованное окно; VPN должен оставаться включённым на протяжении всей проверки.


## Актуализация 2026-11-19 — Telegram delivery outcomes

После Tasks 010–013 и PR #80 действуют следующие правила внешней доставки:

1. Успех: HTTP success и JSON `ok: true`.
2. Подтверждённый отказ: JSON `ok: false`; для `ConnectTimeout` соединение не установлено. Только здесь допускается одна текстовая fallback-попытка после неудачной отправки фото/альбома.
3. Неопределённый исход: `ReadTimeout`, общий `ConnectionError`, транспортное исключение после начала запроса, некорректный/нечитаемый ответ или противоречие HTTP/JSON. Не делать fallback и не повторять отправку автоматически.

Для legacy `/worker/complete/<job_id>` неопределённая доставка становится терминальным результатом, сервер отвечает HTTP 200, а локальный Worker не трактует ответ как обычную ошибку или подтверждённый успех. В PostgreSQL team Worker (`/team-worker/complete/<job_id>`) неопределённый исход сохраняется как `unknown`, также с HTTP 200 для подавления автоматического повтора. Такие jobs разрешаются только через административную ручную сверку, не через retry.

Разделять контуры:
- `/worker/*` — прежняя in-memory очередь; её состояние не становится постоянным от PR #80.
- `/team-worker/*` — отдельный PostgreSQL API, управляемый `TEAM_BOT_QUEUE_ENABLED`; его не включать до отдельного решения.
- Youla не направляется в общую Avito/Cian очередь; она остаётся серверной обработкой Render.

Тесты PR #80: 265 passed, 20 subtests passed, compile check успешен. Это CI/mock validation, не live Telegram/VK delivery и не production E2E.


## 2026-11-30 — актуальное разделение legacy и PostgreSQL Worker

Старое описание in-memory очереди выше относится только к legacy endpoint /worker/*. В актуальном main дополнительно присутствует PostgreSQL team queue:

- /team-worker/claim, /team-worker/renew/<job_id>, /team-worker/complete/<job_id> и /team-worker/fail/<job_id> обслуживаются team_worker_api.py.
- avito_worker.py выбирает legacy или team queue по TEAM_BOT_QUEUE_ENABLED; staging Worker для второго Telegram-бота обязан использовать TEAM_BOT_QUEUE_ENABLED=true и отдельный LOCAL_SERVER_SECRET.
- Team queue сохраняет jobs в PostgreSQL через DATABASE_URL; в staging-контуре DATABASE_URL должен указывать на уже существующую staging Aiven defaultdb. Не смешивать её с legacy in-memory queue.
- Youla остаётся server-side Render path и не переносится в локальный Avito/Cian Worker.
- Сетевой результат доставки unknown не повторять автоматически.
- Staging Worker запускается только через start_worker_staging.bat, который явно выбирает .env.staging; существующий start_worker.bat остаётся production/legacy launcher.
- Staging Cian CDP endpoint: http://127.0.0.1:9224; production остаётся на http://127.0.0.1:9223.


### Повторная доставка ссылки из Telegram в командную очередь

Для Avito и ЦИАН с включённой очередью PostgreSQL ключом служит `update_id`, а при его отсутствии — сочетание идентификаторов чата и сообщения. Новое событие с той же ссылкой создаёт свою задачу.

Обработчик запрашивает у `enqueue_for_user` признак создания задачи через `return_created=True`. Только запрос, успешно завершивший вставку, отправляет сообщение о прошлой обработке и подтверждение приёма. При повторе события обработчик возвращает HTTP 200 без этих отправок. Если результат записи неизвестен, обработчик возвращает HTTP 503 для повторной доставки события. Когда запись уже состоялась, а ответ базы потерян, задача сохранится, но уведомление может отсутствовать. Неоднозначный результат отправки в Telegram автоматически не повторяется.

Это правило не распространяется на старую очередь в памяти. Локальные проверки с имитацией PostgreSQL и Telegram приведены в `tests/test_telegram_listing_replay.py`.

## 2026-11-30 — обязательное сетевое правило Avito/Cian

VPN должен оставаться включённым при любых проверках Avito и Cian. Старое указание выключать VPN в историческом блоке выше устарело и не применяется. Реальные E2E запускаются только в отдельно согласованное окно; CAPTCHA решается вручную, обход антибот-защиты не автоматизируется.


---

## Актуализация 2026-12-02 — Frankfurt и быстрые callbacks **[SUPERSEDED / устаревшее]**

> **Примечание 2026-12-16:** нижеследующий раздел отражает понимание на 2026-12-02. Статический конфигурационный контракт PR #245 HEAD (`13ddfce...`) указывает на иную топологию — см. актуализацию 2026-12-16 ниже. Историческое свидетельство сохранено для аудита, но не используйте его как описание текущего контракта.

Активный staging Worker должен опрашивать Frankfurt URL https://vk-to-telegram-test-fra.onrender.com — тот же Render service, которому принадлежит webhook и PostgreSQL team queue. Oregon URL https://vk-to-telegram-test.onrender.com — отдельный legacy staging service; не переключать Worker туда без явного изменения владельца webhook/queue.

В активном Frankfurt сервисе `LISTING_UI_REDIS_ENABLED=false`; Redis UI cache не является зависимостью редактора. Render KV `kiraf-staging-session-cache` находится в Oregon, а приложение — во Frankfurt; межрегиональные обращения к нему давали timeout/latency. Сейчас callback работает через PostgreSQL fallback/connection pool, а PostgreSQL остаётся источником истины.

Наблюдавшиеся Frankfurt logs 2026-12-02: callback ACK часто 17–70 ms, atomic DB claim примерно 80–150 ms, Telegram control-message edit — десятки миллисекунд; встречаются более медленные выбросы. Это telemetry, не SLA.

Редакторский итоговый порядок кнопок и field semantics: [EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md](EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md).


## Актуализация 2026-12-16 — статический контракт PR #245 HEAD: acceptance service, не test-FRA

По статическому коду PR #245 HEAD `13ddfce06961b1f36a04ae8caf3ffdfc08fb6834` (worker_config.py, tests):

- `STAGING_RENDER_URL` указывает на `https://vk-to-telegram-test-fra.onrender.com`, service ID `srv-dc7loojm8hqs738499bg` (Frankfurt test-FRA).
- `STAGING_ACCEPTANCE_RENDER_URL` указывает на `https://kiraf-add-object-acceptance-fra.onrender.com`, service ID `srv-dcc5cr6q1p3s738efk3g` (Frankfurt acceptance).
- `FRANKFURT_STAGING_RENDER_URL_BY_SERVICE_ID` содержит **только acceptance service ID** (`srv-dcc5cr6q1p3s738efk3g`), а не test-FRA service ID.
- При локальном team Worker с `TEAM_BOT_QUEUE_ENABLED` или `TEAM_BOT_AUTH_ENABLED` код требует явный `TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID`; `RENDER_SERVICE_URL` должен совпадать с URL определённого Frankfurt webhook owner.
- Следовательно, **статический конфигурационный контракт для локального staging team Worker указывает на Frankfurt acceptance service (`srv-dcc5cr6q1p3s738efk3g`), а не на `vk-to-telegram-test-fra`**.

> **Важно:** Это вывод по статическому коду PR #245 HEAD. Он **НЕ доказывает**, что live Render webhook, service environment и Worker API фактически используют одну БД или правильно настроены. DB/queue identity должна быть подтверждена read-only отдельно (см. RISKS_AND_TODO.md).
>
> Oregon URL (`https://vk-to-telegram-test.onrender.com`, service ID `srv-dbv15mgm7kps739u5lh0`) всё ещё присутствует в remote PR #245 code allowlist. Пользовательский локальный diff в `worker_config.py` удаляет его, но это пока не часть remote PR HEAD; детали в [GIT_STATE.md](GIT_STATE.md).


## Runtime audit checkpoint — 2026-12-10

See [Task 016 — Render staging runtime audit](../agent-tasks/reports/016-render-staging-runtime-audit-2026-12-10.md).

- The staging Worker remains a local Windows process launched only by `start_worker_staging.bat`; the Render inventory currently has no dedicated background-worker service. Do not create one as an automatic workaround.
- `.env.staging.example` and `worker_config.py` require the staging Aiven PostgreSQL host/port/database. A separate Render PostgreSQL instance named `vk-to-telegram-staging-pg` exists in Oregon, but it is not the target accepted by the staging validator. Do not switch databases without a planned migration.
- Read-only Render logs showed PostgreSQL pool checkout timeouts on `vk-to-telegram-test-fra`, plus webhook/Gunicorn timeout and callback DB-claim errors on `kiraf-add-object-acceptance-fra`. These require diagnosis before live queue processing.
- Do not start the local staging Worker until the Aiven staging queue has been checked for stale pending/processing jobs. The Render database connector could not query the separate Render PostgreSQL because its external IP allowlist is empty; no allowlist change was made.


## Safety note — PostgreSQL team queue inspection

`POST /team-worker/claim` is a mutating operation, not a health check. Before selecting a job, `claim_next_job()` also:
- changes expired `sending` jobs to terminal `unknown` (delivery may already have reached Telegram);
- moves exhausted `pending` or expired `processing` jobs to terminal `error`;
- claims one eligible job and assigns a lease.

Therefore, never call `/team-worker/claim` merely to test API connectivity or confirm that the database is reachable. Use a read-only PostgreSQL transaction to inspect queue counts and, when any row is `processing`, its job ID, attempt count, lease owner, lease expiry, and age. Do not reset a `processing` row manually: an unexpired lease may belong to a live Worker, while an expired lease can be safely reclaimed only by the guarded queue logic after the owning Worker is confirmed inactive. Treat `sending` as a separate reconciliation case and never auto-retry it after lease expiry.


## 2026-12-10 — восстановление heartbeat после временных ошибок Render

Team Worker получает lease на 900 секунд. Ранее heartbeat при первом исключении из `POST /team-worker/renew/<job_id>` немедленно помечал lease потерянным, даже если причиной был кратковременный HTTP 503, timeout или разрыв соединения. Это могло оставить job в `processing` до истечения lease, хотя сам Worker продолжал работать.

Теперь heartbeat:
- повторяет только временные транспортные ошибки (`ConnectionError`, `Timeout`) и HTTP 5xx;
- использует ограниченный экспоненциальный backoff (по умолчанию 5, 10, 20, 30 секунд) в пределах окна восстановления 180 секунд;
- завершает восстановление после успешного renew и пишет `JOB_LEASE_RENEW_RECOVERED`;
- немедленно fail-closed при HTTP 401/403/404/409 и других неповторяемых ошибках;
- после исчерпания окна восстановления помечает lease потерянным; `ensure_owned()` по-прежнему запрещает отправку результата.

Параметры локального Worker:
- `AVITO_WORKER_LEASE_RENEW_SECONDS` — интервал heartbeat, default 60, clamp 10–60 seconds; hard cap 60 seconds keeps renewal safely ahead of the API's 120-second `sending` lease;
- `AVITO_WORKER_LEASE_RETRY_WINDOW_SECONDS` — максимальное окно восстановления, default 180, clamp 30–300;
- `AVITO_WORKER_LEASE_RETRY_DELAY_SECONDS` — начальная задержка повторов, default 5, clamp 1–30.

Важно: retry renew не продлевает lease сам по себе и не восстанавливает уже истёкший lease. Серверный SQL требует `lease_until > NOW()`; ответ 409 означает потерю владения и не повторяется. Никаких автоматических повторов Telegram-доставки это изменение не добавляет. Подробности и тесты — Task 017.


## 2026-12-10 — идемпотентный claim после потерянного HTTP-ответа

Если PostgreSQL успел зафиксировать `claim_next_job()`, но HTTP-ответ Worker не дошёл до локального процесса, Worker повторяет `POST /team-worker/claim`. Без защиты повторный запрос мог забрать другую задачу, оставив первую в `processing` с lease, но без локального обработчика.

Теперь `claim_next_job()`:
- сериализует запросы claim одного worker через транзакционный PostgreSQL advisory lock;
- сначала ищет уже принадлежащую этому worker активную задачу `processing` с `lease_until > NOW()`;
- возвращает её без увеличения attempts и без повторного claim;
- только если такой задачи нет, выполняет обычное истечение/claim flow.

Истёкший lease не возвращается как активный и не продлевается этим путём. После expiry применяется прежняя ограниченная логика reclaim/terminal handling. Состояние `sending` не переотправляется и не восстанавливается этим механизмом. Это делает повторный claim после потерянного ответа идемпотентным для одного уникального Worker instance ID.


## 2026-12-10 — ограничение нагрузки при повторных ошибках Worker API

В локальном Worker повторные ошибки claim/API ранее приводили к новому запросу каждые 1–3 секунды. Во время PostgreSQL pool timeout это могло создавать лишнюю нагрузку на уже деградировавший API. Теперь только после необработанной ошибки соединения/claim применяется ограниченный backoff: базовый интервал polling → удвоение до 30 секунд. Успешный claim или пустой ответ сразу возвращает обычный polling interval. Успешная обработка задач и heartbeat не замедляются. Это ограничивает шторм повторных запросов, но само по себе не исправляет первопричину Aiven pool/connect timeout.
