# Очередь, Render API и локальный worker

Дата актуализации: **2026-11-12**. Текущий код — GitHub main, commit 59df5d5.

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


## 2026-11-30 — обязательное сетевое правило Avito/Cian

VPN должен оставаться включённым при любых проверках Avito и Cian. Старое указание выключать VPN в историческом блоке выше устарело и не применяется. Реальные E2E запускаются только в отдельно согласованное окно; CAPTCHA решается вручную, обход антибот-защиты не автоматизируется.


## 2026-12-11 — дополнительный catalog VK poller в локальном staging Worker

Сохранённые локальные материалы от 08.12 показывают следующую реализацию в локальной версии `avito_worker.py` (каталог `KiraF-Staging\vk-to-telegram-pr205` / соседний sync clone):

- `poll_catalog_vk_delivery()` — отдельный poller outbox для VK catalog delivery.
- Активируется только при `TEAM_QUEUE_MODE`.
- Вызывает `POST /catalog-vk/process-next` с timeout 210 секунд.
- При HTTP/transport exception пишет `CATALOG_VK_QUEUE_POLL_FAILED` и возвращает управление основному циклу; обычный Worker claim не должен блокироваться ошибкой catalog queue.
- В основном loop catalog poll вызывается отдельно перед `/team-worker/claim` (или legacy `/worker/claim`).

### Наблюдения из логов 08.12

- Повторяются `CATALOG_VK_POLL_OK` (включая `scheduled=True`) и `TEAM_WORKER_CLAIM_OK job_available=False`.
- Встречаются отдельные `ReadTimeout` при catalog poll и `RENDER_CONNECTION_ERROR`; позже polling возобновляется.
- Успешный ответ `scheduled=True` означает, что сервер запланировал/обработал poll request согласно API response, но не является сам по себе доказательством завершённой VK API публикации/доставки конкретной outbox записи.
- По этим логам нельзя подтвердить успешный end-to-end catalog VK delivery, точный текущий PR205 HEAD или наличие poller в main.

Перед дальнейшей работой сверить фактический код и тесты в локальном PR205 clone, GitHub branch и staging Render отдельно. Не переносить poller повторно, пока не установлен точный commit/blob. Не запускать Worker loop, VK external calls или Render deploy без отдельного разрешения.
