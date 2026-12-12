# Task 017 — устойчивость Worker при временных сбоях Render

Дата: 2026-12-10  
Ветка: `fix/worker-lease-retry-cian-stability`

## Контекст

В локальном `logs/render_transfer.log` за 2026-12-09 зафиксированы повторные HTTP 503 и `ReadTimeout` при обращении к Frankfurt Worker API. При этом в том же логе есть реальные успешные циклы обработки ЦИАН: объявления были распознаны, сформированы результаты и вызваны completion endpoints. Следовательно, нестабильность Render API — отдельный фактор надёжности, а не доказательство неисправности самого CIAN-парсера.

В PostgreSQL team queue lease выдаётся на 900 секунд. До изменения `_LeaseHeartbeat` прекращал работу после первой ошибки renew. Даже кратковременный 503/сетевой сбой немедленно запрещал Worker отправлять результат и мог оставить задачу в `processing` до истечения lease.

## Реализовано

### Heartbeat

В `avito_worker.py` добавлено ограниченное восстановление продления lease:

- повторяются только `requests.ConnectionError`, `requests.Timeout` и HTTP 5xx;
- задержки растут экспоненциально: 5, 10, 20, затем не более 30 секунд;
- суммарное окно восстановления по умолчанию — 180 секунд (допустимый диапазон 30–300 секунд);
- таймаут одного renew запроса ограничен 20 секундами;
- успешное восстановление пишет `JOB_LEASE_RENEW_RECOVERED`;
- HTTP 401/403/404/409 и прочие неповторяемые ошибки немедленно переводят heartbeat в lost;
- исчерпание окна также переводит heartbeat в lost, после чего `ensure_owned()` блокирует отправку результата.

Параметры:
- `AVITO_WORKER_LEASE_RENEW_SECONDS` — интервал heartbeat, default 60;
- `AVITO_WORKER_LEASE_RETRY_WINDOW_SECONDS` — окно восстановления, default 180;
- `AVITO_WORKER_LEASE_RETRY_DELAY_SECONDS` — начальная задержка, default 5.

### Защита от ложного восстановления

Серверная логика `renew_job_lease` обновляет lease только при совпадении владельца, статусе `processing/sending` и ещё не истёкшем `lease_until`. Поэтому повторная попытка не может воскресить истёкший lease. HTTP 409 трактуется как потеря владения и никогда не ретраится.

Изменение не повторяет Telegram-доставку и не меняет правила для статуса `sending` / результата `unknown`.

### ЦИАН

Ветка основана на диагностическом PR #209 и сохраняет уже проверенное удаление глобального заголовка `Upgrade-Insecure-Requests`, который в тесте вызывал отдельную CORS preflight ошибку. Также сохранены bounded navigation через `wait_until="commit"`, polling готовности страницы и диагностические snapshots. Автоматический обход CAPTCHA не добавлялся: challenge остаётся ручным шагом в открытом Chrome.

## Тесты

Добавлены unit-тесты:
- восстановление после HTTP 503;
- восстановление после временного сетевого исключения;
- немедленный fail-closed для HTTP 401/403/404/409;
- запрет отправки результата после подтверждённой потери lease.

GitHub Actions PR run [48442900652](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48442900652) завершился успешно: pytest и compile application/database modules — success.

После добавления теста ручного refresh и фикса capture main-frame response полный GitHub Actions PR run [48443415909](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48443415909) также завершился успешно: pytest и compile application/database modules — success на текущем HEAD `a8958527dc482a4dc57af2c1aede5a4939d0f48d`.

## Границы изменений

- Только отдельная GitHub-ветка и Draft PR.
- Нет deployment, restart, webhook mutation, DB writes, queue claims или Telegram/VK delivery.
- Локальные Windows worktrees и открытые Chrome профили не затрагивались.
- Изменение не устраняет первопричину первоначальной белой страницы ЦИАН и не гарантирует автоматическое прохождение challenge. Оно снижает риск потери активной задачи при кратковременных сетевых сбоях Worker ↔ Render.


## Дополнительная проверка ручного обновления Chrome

При чтении навигационного кода найден пограничный сценарий: `page.goto(wait_until="commit")` может завершиться таймаутом без возвращённого Response, после чего пользователь вручную обновляет вкладку Chrome. Сама страница может стать готовой, но локальная переменная ответа `page.goto` останется пустой, и парсер ошибочно сохранит HTTP status 0.

Исправление в `avito_parser_playwright.py`:
- обработчик `response` теперь сохраняет последний HTTP-ответ именно главного frame document;
- после readiness polling статус берётся из этого ответа, включая ручное обновление страницы;
- если ни `page.goto`, ни response event не дали HTTP-ответ, status 0 остаётся корректным unknown sentinel.

Добавлен тест `test_cian_fetch_uses_main_document_response_after_manual_refresh`, который моделирует таймаут начальной навигации и HTTP 200 после ручного refresh. Это исправляет классификацию успешного ручного восстановления, но не устраняет первопричину challenge/ServicePipe.


## Дополнительная диагностика Render PostgreSQL — 2026-12-10

Read-only Render logs Frankfurt Worker API (`srv-dc7loojm8hqs738499bg`) за 2026-12-09 подтвердили прямую корреляцию с локальными `RENDER_CONNECTION_ERROR`:
- в 18:44:22Z, 18:44:30Z и далее API получил `psycopg_pool.PoolTimeout: couldn't get a connection after 5.00 sec`;
- рядом записаны `error connecting in 'pool-1': connection timeout expired`;
- локальный `render_transfer.log` в то же время (UTC+3) показывает ReadTimeout и повторные HTTP 503 для `/team-worker/claim`;
- в 18:44:47Z Render снова зафиксировал успешный checkout соединения.

Это подтверждает, что как минимум часть HTTP 503 была ответом самого Worker API на недоступность PostgreSQL pool, а не доказанным внешним отказом Render edge или VPN. Первопричина временных отказов соединения с Aiven ещё не установлена.

### Защита от потерянного ответа claim

Добавлен транзакционный advisory lock и повторный поиск активной задачи, уже принадлежащей тому же Worker instance ID. Если сервер успел закоммитить claim, но HTTP-ответ потерялся, повторный запрос вернёт ту же активную задачу, а не захватит следующую. Добавлен тест `test_claim_returns_existing_active_job_after_lost_claim_response`. Истёкшие lease не продлеваются, `sending` не затрагивается.


## Дополнительная проверка Render Free cold start — 2026-12-10

Read-only проверка Frankfurt Worker API (`vk-to-telegram-test-fra`, service `srv-dc7loojm8hqs738499bg`) показала:
- текущий compute plan сервиса — Free;
- Gunicorn стартовал в 00:19:47Z, PostgreSQL probe прошёл в 00:20:08Z;
- в 00:37:39Z Render отправил SIGTERM, после чего pool закрылся и Gunicorn завершился.

Интервал после последней startup/DB активности до остановки составляет около 17,5 минут. Это согласуется с документированным поведением Render Free web services: spin down после 15 минут без входящего HTTP/WebSocket трафика; следующий запрос запускает сервис примерно за минуту ([официальная документация Render](https://render.com/docs/free)). Сам факт SIGTERM не является доказательством единственной причины остановки, но Free-plan idle spin-down — отдельный подтверждённый платформенный фактор.

Важно разделять две причины:
1. В 18:44Z были конкретные PostgreSQL pool/connect timeouts, совпавшие по времени с локальными HTTP 503.
2. В 00:37Z наблюдалась остановка Free web service после периода без видимой активности; следующий запрос после сна может столкнуться с cold start.

Не менял тариф, не создавал keep-alive ping, не запускал деплой и не менял настройки Render. Переход на платный always-on план потребует отдельного решения по расходам.


Текущий HEAD отчёта и PR `614d2dfd5322b100fd7bbbbcc069d4b52ebd0801` проверен GitHub Actions PR run [48443934228](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48443934228): success — полный pytest и py_compile.

## Follow-up hardening — bounded backoff for repeated claim/API failures

При сопоставлении Render PostgreSQL pool timeout с локальным Worker обнаружено, что внешний цикл после необработанной ошибки claim повторял запрос через обычный polling interval (1–3 секунды). Во время длительной деградации API это могло создавать дополнительную нагрузку. Добавлен ограниченный экспоненциальный backoff только для ошибок внешнего цикла: базовая задержка удваивается до 30 секунд; любой успешный claim/empty poll возвращает обычный интервал. Нормальная частота polling и обработка задач после восстановления не меняются. Добавлены unit-тесты для роста задержки и верхней границы.

Это профилактика нагрузки, не доказанное исправление Aiven connection root cause. Изменение не затрагивает очередь, lease, webhook, Render runtime или внешнюю доставку.


## Operator clarification — current local Worker and staging queue (2026-12-10)

The operator confirmed in the project conversation:
- only one local Worker is currently running, and it is configured for production only;
- no Telegram message was observed as delivered for the stale staging job discussed in the handoff;
- the operator believes the project uses one database.

These are operator-provided runtime observations, not independently verified process or delivery telemetry. The earlier snapshot reporting two Worker PIDs is historical and must not be interpreted as the current process count. The production Worker must not be stopped, reconfigured, or used for staging validation.

Database topology still requires precise wording: the checked-in staging validator (worker_config.py) explicitly accepts the Aiven staging host/port/database, while the Render workspace separately lists a Free Render PostgreSQL resource named vk-to-telegram-staging-pg. The two are distinct database resources in the available configuration/inventory. A Free plan does not establish that they are the same database. Actual service DATABASE_URL values were not read, so whether webhook-owner and Worker API point to the same Aiven database remains unverified. Do not change database targets or infer identity from plan tier.

The operator's report that no Telegram message was delivered reduces one uncertainty but does not authorize an automatic queue reset or claim. The stale row must still be inspected read-only for its current status, attempts, lease owner/expiry, and delivery state. No queue mutation, Worker start, or external send was performed as part of this follow-up.
