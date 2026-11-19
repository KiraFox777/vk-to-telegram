# 001 — Независимый аудит incoming-event sending state

**Статус:** PASS WITH RISKS

## Задача и область проверки

Проведён read-only аудит реализации `processing → sending → done/unknown` и двух целевых unit-test модулей. Worker, парсеры, миграции, staging/production DB и внешние API не запускались. Файлы проекта и safety-копия Cian не менялись; stash не затрагивался.

- Проверяемая ветка: `fix/incoming-event-sending-state`
- Reviewed HEAD: `8aa2ad2e150c0c507f50e4e72ed8a5787910029d`
- Base SHA: `8aa2ad2e150c0c507f50e4e72ed8a5787910029d`
- Локальный `integration/postgres-foundation` и удалённый `origin/feature/postgres-foundation` указывают на этот же SHA.
- Ветка `fix/incoming-event-sending-state` не содержит отдельного commit относительно base: проверенная реализация находится в шести незакоммиченных изменениях рабочей копии. Поэтому ревью охватывало `git diff origin/feature/postgres-foundation` по этим файлам: 637 insertions, 71 deletion.
- Текущий рабочий каталог оставлен на своей ветке с теми же шестью изменёнными файлами.

## Проверки state machine

1. **Claim и fencing — PASS.** `claim_incoming_event()` принимает новый event ID, повторно claim-ит только `error` или stale `processing`; UUID токен заменяется атомарным `INSERT ... ON CONFLICT`. `begin_incoming_event_sending()`, `renew_incoming_event()` и `finish_incoming_event()` проверяют `(platform, event_key, claim_token)` и допустимый текущий outcome.
2. **Переходы после отправки — PASS WITH RISKS.** Завершение разрешает `error` только из `processing`, а `done`/`unknown` — из `sending`. Найденный дефект VK описан ниже.
3. **Потеря claim — PARTIAL.** До перехода в `sending` Telegram проверяет `ensure_incoming_event_claim()` и оба обработчика прекращают путь, если claim потерян или переход в `sending` не выполнен. После перехода фоновый heartbeat при потере lease очищает локальный токен, но не сигнализирует/не останавливает уже выполняющийся handler. При длительной приостановке процесса истёкший `sending` может стать `unknown`, а старый handler после возобновления всё ещё способен дойти до внешнего вызова. Внешние Telegram/VK API не принимают fencing token; exactly-once и строгую fencing-гарантию на удалённой стороне этот код обеспечить не может.
4. **Ранние Youla-уведомления — PASS.** Уведомление о предыдущей обработке в Telegram и VK отправляется после записи `sending`. Ошибка Telegram parse в claimed-режиме не порождает внешнее error-сообщение до перехода, оставляя возможность pre-send `error`.
5. **Истёкший `sending` и гонка claim — PASS по SQL-инвариантам.** `_quarantine_expired_sending()` блокирует строку `FOR UPDATE`, затем переводит её в `unknown` с тем же токеном. Обновление stale `processing` выполняется атомарным upsert с блокировкой конфликтующей строки: первый claim обновляет lease/token, последующий должен увидеть уже не stale строку. Независимый конкурентный PostgreSQL-тест этого поведения отсутствует.
6. **Повторные webhook и `unknown` — PASS по коду.** Fresh `sending` не подходит под условие повторного claim; expired `sending` сначала переводится в `unknown`; `unknown` не подходит ни под одну ветвь условия claim. Других прикладных SQL-писателей `incoming_events.outcome='processing'` в репозитории не найдено, кроме первичной вставки/условного upsert в `team_events.py`.

### Найденные замечания

- **P1 — VK может оставить событие в активном `sending`.** После `begin_incoming_event_sending()` форматирование раннего уведомления (`format_previous_notice(previous)`) находится до `try`, который обрабатывает основную доставку. Исключение в этом промежутке попадает во внешний catch маршрута, который только логирует ошибку. `finish_incoming_event(..., "unknown")` не вызывается, heartbeat не останавливается, а событие может неопределённо долго оставаться `sending`. См. [app.py](../../../app.py#L864)–[app.py](../../../app.py#L883).
- **P1/P2 — старый handler не отменяется при потере lease после `sending`.** Heartbeat прекращает локальное владение, но приложение не получает сигнал отмены и не проверяет статус ещё раз прямо перед первым внешним вызовом. Если процесс был приостановлен и lease за это время истёк, запись могла стать `unknown`, но старый процесс способен возобновиться и отправить сообщение. Это не ведёт к автоматическому повторному claim `unknown`, но не удовлетворяет строгой формулировке «после потери claim не отправлять». См. [team_events.py](../../../team_events.py#L70)–[team_events.py](../../../team_events.py#L137), [app.py](../../../app.py#L1235)–[app.py](../../../app.py#L1257).
- **P2 — Telegram классифицирует отдельные pre-send ошибки как delivery.** `youla_stage` переключается в `delivery` сразу после парсинга, до `ensure_incoming_event_claim()` и `begin_incoming_event_sending()`. Если между этими точками возникает исключение, handler просит `finish(..., "unknown")`, но функция допускает `unknown` только из `sending`; запись остаётся `processing` и станет доступна лишь после истечения lease. Внешняя отправка при этом не происходит. Лучше менять stage после успешного fenced перехода в `sending`. См. [app.py](../../../app.py#L1194)–[app.py](../../../app.py#L1248), [app.py](../../../app.py#L1386)–[app.py](../../../app.py#L1395).

## Тестовое покрытие

В `tests/test_team_events.py` есть проверки SQL-предикатов, текущего/устаревшего токена, claim для fresh и expired `sending`, terminal outcomes и heartbeat loop. В `tests/test_app_team_queue.py` есть Telegram/VK duplicate-пути, Telegram parser failure, порядок раннего уведомления, `SystemExit` после имитации принятой Telegram-отправки и порядок VK notification/delivery.

Остаются пробелы:

- нет app-level теста, доказывающего отсутствие внешней отправки при `ensure_incoming_event_claim() == False` и `begin_incoming_event_sending() == False` для Telegram и VK;
- нет VK-теста для исключения после `sending` до/в раннем уведомлении и записи `unknown`;
- нет теста обычного исключения внешней доставки для Telegram и VK с проверкой `unknown`;
- нет конкурентного теста двух независимых PostgreSQL-соединений, одновременно claim-ящих одно событие;
- expired-sending staging-тест повторяет SQL вручную, а не проверяет `claim_incoming_event()` на реальной БД;
- нет теста, моделирующего возобновление старого handler после того, как его sending lease был переведён в `unknown`.

## Окружение и команды

Локальные `.venv`, `venv`, `pyvenv.cfg` и другие виртуальные окружения внутри проекта не обнаружены. Доступны Python 3.15 и 3.14; `pytest` не установлен ни в одном обнаруженном интерпретаторе.

Проверки доступности:

```text
py -0p
 -V:3.15[-64] C:\Users\Sephi\AppData\Local\Python\pythoncore-3.15-64\python.exe
 -V:Astral\CPython3.14.6 C:\Users\Sephi\AppData\Roaming\uv\python\cpython-3.14.6-windows-x86_64-none\python.exe

py -m pytest --version
No module named pytest

py -V:Astral\CPython3.14.6 -m pytest --version
No module named pytest
```

Целевые тесты не запускались; зависимости не устанавливались. Staging suite (`tests/staging_incoming_event_fencing.py`, `tests/staging_incoming_event_heartbeat.py`, `tests/staging_app_event_integration.py`) требует PostgreSQL и была намеренно пропущена.

CI проекта использует Python 3.11. После подготовки этого окружения и зависимостей целевая команда:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest -q tests/test_team_events.py tests/test_app_team_queue.py
```

## GitHub / PR

После `git fetch origin` обнаружено, что `integration/postgres-foundation` отсутствует среди удалённых GitHub refs. GitHub branch search также не нашёл её. Локальная ветка с таким именем и удалённая `feature/postgres-foundation` указывают на одинаковый SHA `8aa2ad2e150c0c507f50e4e72ed8a5787910029d`. Поэтому фактическая удалённая base для PR — `feature/postgres-foundation`, эквивалентная локальной integration-ветке на момент проверки.

Отчёт предназначен для отдельной ветки `codex/report-001-second-review-incoming-events`; PR должен содержать только этот файл. Код и тесты приложения в отчётную ветку не включаются. Inbox-задание не перемещалось в `done`.

## Безопасный следующий шаг

1. Исправить VK catch так, чтобы любое исключение после fenced перехода в `sending` завершало попытку как `unknown` либо прекращало heartbeat с последующей безопасной quarantine.
2. Перенести Telegram `youla_stage = "delivery"` на момент после успешного `begin_incoming_event_sending()`.
3. Явно определить и задокументировать поведение handler, который возобновился после потери lease; не заявлять exactly-once delivery.
4. Добавить unit-тесты отказа claim в обоих route, VK exception после `sending`, обычного delivery exception и lost-lease race.
5. Подготовить Python 3.11 venv, запустить только два целевых локальных unit-файла, затем отдельно планировать любые staging проверки.
