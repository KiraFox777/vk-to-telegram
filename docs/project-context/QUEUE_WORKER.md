# Очередь, Render API и локальный worker

## Компоненты

- Render Flask app: `app.py`.
- Очередь: `avito_queue.py`.
- Локальный poller/worker: `avito_worker.py`.
- Авторизация worker API: заголовок `X-Local-Secret`, значение берётся из `LOCAL_SERVER_SECRET`.

В изученной версии worker использовал Render URL по умолчанию:
`https://vk-to-telegram-1.onrender.com`.

Период опроса по умолчанию: 10 секунд. HTTP timeout в helper `post()`: 180 секунд.

## Очередь

`avito_queue.py` реализует:
- `enqueue(url, chat_id)`;
- `claim()`;
- `complete(job_id, result)`;
- `fail(job_id, error)`;
- `get_job(job_id)`.

Данные находятся в Python dict/deque под Lock. Это **in-memory**, не постоянное хранилище.

Статусы:
- `pending`;
- `processing`;
- `done`;
- `error`.

Нет подтверждённого механизма lease/visibility timeout, автоматического requeue или восстановления после рестарта.

## API

| Метод и маршрут | Назначение |
|---|---|
| `GET /health` | Health check |
| `POST /worker/claim` | Забрать следующее pending-задание |
| `POST /worker/complete/<job_id>` | Передать результат обработки |
| `POST /worker/fail/<job_id>` | Передать ошибку |
| `GET /worker/status/<job_id>` | Прочитать состояние задания |
| `POST /worker/enqueue` | Создать задание через worker API |

Все worker API endpoints проверяют `worker_authorized()`.

### Текущие особенности обработчиков

- `worker_fail(job_id)` вызывает `fail()` и возвращает `status: ok`, даже если job ID неизвестен: `fail()` в очереди ничего не меняет для неизвестного ID.
- `worker_status(job_id)` возвращает 404 для неизвестного задания.
- `worker_enqueue()` в изученной версии проверял URL через `startswith()` для четырёх вариантов Avito/Cian и наличие `chat_id`. Это не полноценная hostname validation; при изменении проверять scheme и parsed hostname.
- Worker в своём цикле выбирает Cian по hostname `cian.ru` или поддоменам; иначе использует Avito parser. Входной app route должен не допустить посторонние хосты.

## Worker flow

1. Проверить наличие `LOCAL_SERVER_SECRET`.
2. Циклически вызвать `POST /worker/claim`.
3. Если задания нет — sleep.
4. Разобрать hostname.
5. Avito → `parse_avito()`; Cian → `parse_cian_listing()`.
6. Сформировать JSON result и Base64-фотографии.
7. Вызвать `POST /worker/complete/<job_id>`.
8. При ошибке обработки попытаться вызвать `POST /worker/fail/<job_id>`.
9. При ошибке связи с Render залогировать её и повторить опрос после паузы.

## Complete semantics

В изученном `app.py`:
- обычный результат отправляется в Telegram (фотоальбом до 10 или текст без фото);
- при успешной отправке job помечается complete;
- затем независимо вызываются `send_prepare_message()` и `send_database_prepare_message()`;
- ошибки VK prep логируются независимо;
- диагностический результат `diagnostic_only` отправляет диагностическое сообщение, отмечает job complete и не запускает VK панели.

**Важно:** `done` не означает гарантированную доставку обеих VK-панелей. В текущем порядке отметка complete происходит до их вызова.

При будущей доработке проверять Telegram JSON `ok == true`, а не только HTTP status. Не менять порядок статусов без анализа повторных отправок и дублей.

## Известные последствия in-memory queue

- Render restart может очистить очередь и историю.
- Worker crash после claim может оставить job в processing.
- При неясном исходе Telegram/VK нельзя слепо повторять отправку: внешний сервис мог принять запрос, а ответ потеряться.

Не переводить очередь на Redis/DB и не менять модель retry без отдельного плана и разрешения.


---

## Актуальное дополнение — защита переходов состояний (локальная проверка 2026-11-11)

В локальной версии `avito_queue.py` добавлен промежуточный статус `sending` и атомарная резервация перед внешней доставкой:

- `claim()`: `pending → processing`;
- `begin_send(job_id)`: `processing → sending`, иначе возвращает `False`;
- `complete(job_id, result)`: принимает только `sending`, затем `done`; возвращает bool;
- `fail(job_id, error)`: принимает только `pending` или `processing`, затем `error`; возвращает bool.

В `app.py` endpoint `/worker/complete/<job_id>` резервирует job через `begin_send()` до Telegram delivery и отвечает 409, если переход запрещён. Endpoint `/worker/fail/<job_id>` также отвечает 409, если `fail()` отклоняет переход, и 404 для неизвестного job.

Не переводить `sending` автоматически обратно в `pending`: при timeout/потере ответа неизвестно, принял ли Telegram сообщение; повторная доставка может создать дубль. Это fail-closed поведение, а не механизм автоматического retry.

### Локальная проверка 2026-11-11

- `pytest -v tests/test_worker_api.py`: 15 passed, 17 subtests passed;
- `pytest -q tests/test_avito_worker.py tests/test_avito_queue.py`: 17 passed;
- полный `pytest -q`: 42 passed, 20 subtests passed;
- после финального LF в `avito_queue.py`, `pytest -q tests/test_avito_queue.py tests/test_worker_api.py`: 27 passed, 17 subtests passed;
- `py_compile app.py avito_queue.py avito_worker.py`: успешно;
- `git diff --check`: без whitespace errors, только предупреждения LF/CRLF.

Предупреждение AnyIO pytest plugin о переименовании `CallSpec2` — предупреждение зависимости, не ошибка проекта. Подробный handoff и границы проверки: [SESSION_HANDOFF_2026-11-11.md](SESSION_HANDOFF_2026-11-11.md).

**Не означает production-проверку:** worker и production polling не запускались; реальные Telegram/VK отправки и deploy не выполнялись. Эти изменения кода остаются локальными и не опубликованы в GitHub `main`.
