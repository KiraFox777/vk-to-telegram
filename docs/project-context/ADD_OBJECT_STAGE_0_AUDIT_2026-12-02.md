# Этап 0 — read-only аудит «Добавить объект»

Дата: **2026-12-02**  
Статус: **read-only аудит кода и Frankfurt runtime выполнен; код, БД и инфраструктура не менялись**  
Проверяемая ветка: `feature/postgres-foundation`  
Runtime: Frankfurt staging `vk-to-telegram-test-fra`  
Live commit: `715f0bf8357a3bff0c3633c1a0560cd047a25d6f`  
Production: только read-only сравнение.

## 1. Границы и источники

Проверены:
- `property_catalog.py`
- `telegram_listing_callbacks.py`
- `vk_database.py`
- `team_worker_api.py`
- `database.py`
- `migrations/004_property_catalog.sql`, `migrations/006_property_foreigners_allowed.sql`
- `tests/test_property_catalog.py`
- `tests/test_telegram_listing_callbacks.py`
- `tests/test_vk_database_catalog_delivery.py`
- Render service metadata, deploy history, application logs и доступные metrics Frankfurt staging.
- Production `main` / `vk_database.py` — только для сравнения legacy-поведения.

Не выполнялись: тестовый запуск кода, DB connection/SQL, миграции, запись в Render, deploy, Worker запуск, реальные VK/Telegram действия. Aiven staging DB напрямую через Render SQL connector не доступна; фактическое состояние применённых миграций/данных в БД этим аудитом не подтверждалось.

## 2. Что уже есть

### Каталог и сохранение
- `properties`, `source_listings`, `property_media`, `property_events` определены в миграции **004_property_catalog.sql**. Важно: `property_media` уже создаётся миграцией 004; миграция 006 — это `006_property_foreigners_allowed.sql`, а не media migration.
- `create_or_update_property_from_draft()` записывает property, source listing и event в одной PostgreSQL transaction.
- Для одного и того же source URL используется advisory transaction lock и уникальное ограничение `(platform, normalized_url)`; это обеспечивает source-URL idempotency на уровне каталога.
- Staging DB connection pool включён отдельной конфигурацией; проверенный checkout в логах был около 0 ms.
- `database.py` явно отмечает, что legacy in-memory queue сохраняется отдельно; миграции не запускаются автоматически при startup.

### Duplicate matching
- Перед сохранением callback выполняет `find_duplicate_candidates()`; выбор кандидата остаётся за пользователем.
- Поиск сейчас консервативный: нормализованный адрес + числовые комнаты + совпадение площади (допуск 10% или 2 м²) либо телефона.
- Индекс по `properties.normalized_address` уже есть.
- Повторная ссылка того же source не считается новым кандидатом; отклонённые пользователем property IDs учитываются.

### VK delivery
- Состояния VK хранятся в `source_listings.vk_status`, error и message IDs.
- Перед отправкой проверяется предыдущий статус и существование VK-публикации для того же property; `sent`, `sending`, `unknown` блокируют повтор.
- Явный VK API error и неопределённый результат различаются; при unknown код не предлагает слепой повтор.
- Production legacy path использует in-memory draft/status; staging уже дополнен PostgreSQL catalog state, но сама отправка пока не вынесена в устойчивую очередь.

## 3. Подтверждённые ограничения и дефекты

### A. VK отправка всё ещё синхронна в Telegram callback — критично для скорости
В `_prepare_property_catalog_add()` после сохранения каталога вызывается `_load_draft_photos()`, затем `send_catalog_listing_to_vk()`. Вызов синхронный: скачивание Telegram photos, upload photos в VK и отправка текста происходят до завершения callback. Поэтому текущее «Добавить объект» не соответствует целевой модели быстрый ACK + background delivery.

### B. Нет атомарного межпроцессного claim VK delivery
`vk_database.py` проверяет durable VK status, затем использует `_DB_SEND_LOCK` и меняет локальный `draft["status"]`, после чего отдельно записывает `vk_status='sending'`. PostgreSQL update статуса не является условным compare-and-set/claim. Локальный lock не является распределённой блокировкой, а два callback могут иметь разные локальные draft dict. Два обработчика способны одновременно увидеть прежний pending/editing state до фиксации sending. Нужен атомарный PostgreSQL claim с уникальной outbox operation.

### C. Ошибка в обработчике исключения
В `_prepare_property_catalog_add()` внутри `except` логируется `action`, хотя эта переменная не определена в области функции. При исходной ошибке сохранения exception handler сам может завершиться `NameError` и скрыть первоначальную причину. Исправить вместе с тестом, сохраняющим исходное исключение в диагностике.

### D. Partial photo delivery не является отдельным durable status
Если часть фото не загрузилась, `_send_database_draft()` всё равно может завершить запись статусом `sent`, добавив только текст о количестве неудачных фото. В текущем CHECK constraint `source_listings.vk_status` нет состояния `partial`. Нужны per-photo results и отдельный partial state, либо явно определённая эквивалентная модель.

### E. Duplicate matching не покрывает все типы объектов
`_rooms()` извлекает число. Значения `Студия`, `Дом`, `Комната` дают `None`; `find_duplicate_candidates()` сразу возвращает пустой список. Поэтому эти типы сейчас не проходят duplicate matching. Также нормализация адреса удаляет знаки/пробелы, но не унифицирует сокращения вроде «ул.» и «улица». SQL ограничивает адресные строки первыми 25 до Python-фильтрации комнат/площади/телефона — при большом числе записей одного адреса возможны пропуски подходящего кандидата.

### F. Фото-каталог ещё не интегрирован в Add Object flow
Миграция 004 уже создаёт `property_media`, но проверенный путь создания объекта сохраняет `photos_count`/ `media_status='pending_upload'` в `source_listings`; он не загружает Telegram-файлы в object storage и не создаёт постоянные записи media в этой таблице. Нужен отдельный media ingestion workflow.

### G. Семантика «обновить» требует уточнения
Выбор кандидата привязывает source listing к существующему property и обновляет поля property. Если у объекта уже есть VK publication, повторная карточка блокируется. Настоящее редактирование уже отправленного VK сообщения не реализовано. UI/тексты должны отличать «привязать источник» от будущего «обновить VK-карточку».

## 4. Текущие performance baseline (Frankfurt staging)

Render service metadata на момент проверки:
- Frankfurt region, Free plan, 1 instance.
- Start command: `gunicorn app:app --timeout 240` (без явной настройки worker count в service command).
- Auto Deploy = OFF, trigger = OFF.
- Live commit = `715f0bf8357a3bff0c3633c1a0560cd047a25d6f`.

Application logs 2026-12-02:
- За окно доступных callback logs 12:26–16:59 UTC получено 460 `LISTING_CALLBACK_TOTAL` samples (не только Add Object): min 34 ms, median 175 ms, p95 550 ms, p99 1,796 ms, max 1,895 ms. Это общий callback baseline редактора, не чистый add-only SLA.
- Для двух обычных `action=add` наблюдались DB atomic claim 186.0 ms и 102.7 ms.
- Вблизи этих add действий общий callback total был 634 ms и 441 ms соответственно. Это включает Telegram callback pipeline и последующие операции; sample size слишком мал для add p95.
- Для `add_db` были два `LISTING_CALLBACK_DB_CLAIM_FAILED` события около 17:08 UTC; в этих двух обработках общий callback duration составил 43 ms и 40 ms. Причина первичной ошибки по этим строкам не установлена; известный defect с undefined `action` может скрывать исходную ошибку, но связь пока не доказана.
- В логах встречались отдельные callback totals 804 ms и другие выбросы выше 500 ms.
- Render HTTP request/latency metrics за запрошенный интервал вернули пустые series; baseline взят из application logs. Это не полноценный HTTP p95 и не end-to-end измерение VK.

Вывод: текущие editor callbacks часто быстрые, но хвост задержки заметен. Сам Add Object имеет дополнительную синхронную работу с фото/VK, поэтому целевой показатель «до 500 ms до подтверждения сохранения» нужно измерять отдельно после разнесения каталога и delivery. Нельзя сравнивать его напрямую с общим callback p95.

## 5. Production comparison

В `main` legacy `vk_database.py` использует `_DB_DRAFTS`, `_DB_PENDING_EDITS` и локальный `_DB_SEND_LOCK`; каталог `property_catalog.py` отсутствует. Production остаётся полезным reference для текста карточки, порядка VK photo upload и обработки VK API ошибок, но не является архитектурным образцом для состояния/конкурентности. Новая staging-ветка уже сохраняет каталог в PostgreSQL, однако отправка в VK ещё синхронная и нуждается в outbox.

## 6. Проверки тестового покрытия (статический просмотр)

В просмотренных модулях:
- `tests/test_property_catalog.py`: 13 тестов, включая source URL idempotency, транзакционное создание, duplicate matching и VK status repository.
- `tests/test_telegram_listing_callbacks.py`: 49 тестов, включая duplicate flow, database-only save и callback UX. Многие внешние операции замоканы.
- `tests/test_vk_database_catalog_delivery.py`: 5 тестов на policy/status guards и duplicate publication blocking.
- `tests/test_database.py`: 18 тестов на конфигурацию подключения и pool.

Тесты в этом этапе не запускались. В просмотренных тестах не обнаружено интеграционного concurrency test для двух одновременных VK claims, crash/restart delivery recovery, partial photo persistence или неизвестного результата после фактического сетевого send. Перед реализацией проверить весь suite и добавить эти сценарии.

## 7. Уточнённая последовательность Этапа 1

1. Исправить exception path и покрыть исходную ошибку тестом.
2. Определить единый transaction boundary: property/source/event/outbox в одной транзакции.
3. Ввести outbox operation ID/idempotency key и уникальность по source + destination + operation kind.
4. Реализовать атомарный PostgreSQL claim (conditional UPDATE или `FOR UPDATE SKIP LOCKED`) с lease; не использовать local lock как гарантию корректности.
5. Сначала сделать database-only fast path и доказать, что callback отвечает после commit, не дожидаясь фото/VK.
6. Добавить тесты конкурентных нажатий и callback replay до любого VK E2E.

Перед созданием отдельного Render Worker проверить ограничения бесплатного плана и стоимость. Не запускать фоновые бесконечные потоки внутри web process без доказанной модели lifecycle/Gunicorn worker count. Не создавать платный ресурс без согласования. Возможную реализацию worker topology выбрать после оценки текущего бесплатного staging service и требований к надёжности.

## 8. Итог Этапа 0

Read-only аудит кода, production reference и Frankfurt runtime выполнен. Обнаружены конкретные блокеры скорости/надёжности; исходный план подтверждён, но уточнён:
- каталог уже имеет транзакционное source-URL idempotency;
- `property_media` уже определена миграцией 004;
- отсутствует VK outbox/atomic delivery claim;
- фото/VK пока выполняются синхронно;
- duplicate matcher не поддерживает нечисловые категории комнат;
- performance baseline editor callbacks имеет p95 550 ms и p99 1,796 ms по доступным 460 лог-записям, но это не Add Object-only baseline.

**Решение:** Этап 0 закрыт на уровне read-only аудита. Следующая работа — узкий кодовый scope Этапа 1, без изменения production, без миграции БД до отдельного согласования и без реальных VK writes.

## 9. Дополнительная проверка существующего PostgreSQL Worker

- В team_jobs.py уже реализован зрелый шаблон очереди: idempotent enqueue по external event key, атомарный claim через FOR UPDATE SKIP LOCKED, lease owner/expiry, renewal, переход в unknown после истечения sending lease и ограничение попыток.
- Это полезный технический образец для outbox, но текущая таблица jobs и её lifecycle обслуживают pipeline входящих Avito/Cian/Youla задач; не следует автоматически смешивать их с каталоговой операцией отправки в VK «Домики 3.0».
- В team_worker_api.py VK delivery дополнительно защищена _require_production_vk_delivery(), которая запрещает VK writes вне production. Поэтому существующий /team-worker/complete нельзя использовать для staging VK E2E без отдельного согласованного изменения guard. В рамках Этапа 0 guard не менялся.
- team_vk_adapter.py содержит reusable VK transport primitives, но photo upload выполняется последовательно и сам по себе не предоставляет durable outbox/idempotency. Использовать как transport reference, не как готовую очередь.
- Уточнённая рекомендация: отдельная catalog VK outbox-модель и атомарный claim, используя проверенные механизмы lease/SKIP LOCKED из team_jobs.py; staging delivery policy проектировать отдельно и не ослаблять production safety guard случайно.

