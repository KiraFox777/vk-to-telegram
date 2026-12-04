# Avito Worker — import safety и logging rollback review

Дата проверки: 2026-12-04  
Репозиторий: `KiraFox777/vk-to-telegram`  
Review branch: `review/avito-import-safety-20261204`  
Base branch: `feature/postgres-foundation`  
Base commit: `b517c7ab6125019396d9981fff62f799af0d1ead`  
Статус: **CODE REVIEW — предварительно без блокирующих замечаний; live/E2E readiness не оценивалась и остаётся BLOCKED.**

## 1. Область проверки

Проверены опубликованные на review branch исходники, тесты и staging-документы:

- `avito_worker.py`
- `avito_parser_playwright.py`
- `tests/test_avito_worker.py`
- `tests/test_cian_team_worker_flow.py`
- `tests/test_worker_import_safety.py`
- восемь документов в `docs/project-context/`, включённых в исходный review changeset.

Проверка выполнялась чтением файлов из GitHub и статическим анализом diff. Код на GitHub в ходе первоначального review не запускался. Позднее в этой ветке были сделаны только документальные уточнения; Worker/parser code не менялся.

## 2. Итог по Worker и Parser

### Import safety

- Загрузка dotenv, строгая валидация окружения, разрешение Render URL, настройка stdout/stderr и создание файловых log handlers вынесены из import-time в явную инициализацию.
- При импорте модулей не должен запускаться Worker loop, polling, браузер или сетевые операции.
- `main()` вызывает инициализацию до начала рабочего цикла.
- `get()` и `post()` требуют успешно завершённой инициализации Worker.

### Инициализация и rollback

- Секрет, polling interval, queue mode и worker ID проверяются до завершения инициализации.
- Runtime globals назначаются только после успешной настройки обоих логгеров; `_WORKER_INITIALIZED` устанавливается последним.
- Worker и Parser logger state включает исходные handlers, level и propagate.
- При ошибке настройки второго логгера выполняется rollback обоих логгеров; новые handlers закрываются, исходное состояние восстанавливается.
- Повторная настройка логирования проверяет нормализованный путь и не создаёт дубликаты handlers для того же файла.
- Отдельные тесты покрывают сбой formatter, конструктор FileHandler и сценарий Parser, где addHandler успевает присоединить handler и затем выбрасывает исключение, а removeHandler также падает.

### Тестовые изменения

- Удалены глобальные изменения `os.environ` на уровне импорта из двух существующих test modules.
- Добавлены локальные fixtures для запрета сетевых соединений и подмены Worker HTTP helpers.
- Новый `test_worker_import_safety.py` проверяет import side effects в subprocess, порядок инициализации, fail-closed guards, сохранность runtime state и rollback logging handlers.

**Результат статического review:** в просмотренных изменениях не найдено блокирующего дефекта, который требовал бы остановить подготовку PR. Это не эквивалентно доказательству корректности всех runtime-сценариев.

## 3. Проверки и происхождение evidence

Пользователь сообщил следующие результаты локального запуска:

| Проверка | Результат | Источник evidence |
|---|---|---|
| `python -m pytest -q .\tests\test_worker_import_safety.py .\tests\test_avito_worker.py .\tests\test_cian_team_worker_flow.py` | **33 passed, 6.64s** | Вывод терминала, предоставленный пользователем |
| `python -m pytest -q .\tests\test_worker_import_safety.py .\tests\test_cian_team_worker_flow.py` | **20 passed, 6.66s** | Вывод терминала, предоставленный пользователем |
| `python -m py_compile .\avito_parser_playwright.py .\tests\test_cian_team_worker_flow.py` | Успешно | Вывод терминала, предоставленный пользователем |
| `python -m pip check` | No broken requirements found | Ранее предоставленный вывод терминала |
| `git diff --check` до staging | Без вывода | Вывод терминала, предоставленный пользователем |

Независимый повторный запуск тестов в ходе GitHub review **не выполнялся**. В GitHub Actions/CI для review head результат не подтверждён этим отчётом.

При staged check Git сообщил trailing whitespace в нескольких Markdown-файлах. Это выглядит как намеренные два пробела Markdown hard line breaks; автоматическое удаление не выполнялось, чтобы не менять форматирование. Также Git показал предупреждение о нормализации LF/CRLF в Windows.

## 4. Замечания и остаточные ограничения

1. Rollback использует внутренний lock API стандартного модуля `logging`. Это техническая зависимость от implementation detail Python; сейчас не классифицировано как блокер, но стоит учитывать при обновлении Python.
2. Если rollback сам сталкивается с ошибкой восстановления, часть исходного состояния логгера теоретически может остаться невосстановленной: rollback errors подавляются, чтобы сохранить исходное исключение и не скрыть первопричину.
3. Перенастройка stdout/stderr не откатывается при последующей ошибке настройки логгеров.
4. Сетевые fixtures блокируют проверяемые в тестах socket/requests и Worker helper paths; они не являются универсальным sandbox для любой библиотеки или любого subprocess.
5. Никаких фактических Worker polling, Playwright/Chrome, Avito/Cian browsing, PostgreSQL, Render, VK/Telegram API или delivery операций этот review не выполнял.

Пункты 1–4 — ограничения/замечания для будущего hardening, а не утверждение о воспроизведённом сбое.

## 5. Сверка противоречивых staging-документов

В исходном review changeset были добавлены исторические отчёты с датами 2026-11-30 и 2026-12-01. Их статусы нельзя автоматически трактовать как описание кода на 2026-12-04.

На базовой ревизии `b517c7ab6125019396d9981fff62f799af0d1ead` непосредственно проверено:

- `database.connect()` вызывает `resolve_database_environment()`; для staging вызывает `validate_staging_database_url()` до импорта `psycopg` и до открытия соединения.
- `tests/test_database.py` содержит fake-driver tests, проверяющие отказ до вызова драйвера при отсутствующей/неизвестной среде и неверном staging DB target.
- `team_jobs.claim_next_job()` принимает `max_attempts` и переводит исчерпавшие лимит pending/expired-processing jobs в terminal `error` до дальнейшего выбора; `tests/test_team_jobs.py` содержит SQL-contract coverage.

Таким образом, исторические утверждения в `STAGING_DATABASE_URL_GUARD_2026-11-30.md` и `STAGING_E2E_BLOCKERS_REMEDIATION_2026-11-30.md` о том, что эти изменения не внесены, superseded последующим кодом. В `FINAL_STAGING_READINESS_AUDIT_2026-11-30.md` статус PASS для staging DB guard относится к коду/unit tests, а не к live infrastructure.

В эту review branch добавлены датированные уточнения в указанные документы и `STAGING_CHANGESET_INVENTORY_2026-12-01.md`. Исторические результаты тестов сохранены как исторические и не переобъявлены текущими.

## 6. Что не подтверждено

- Render service identity и deployment state.
- Реальные значения окружения и фактический staging `DATABASE_URL`.
- PostgreSQL connection, schema, migration ledger и конкурентная выдача задач.
- Telegram/VK webhook configuration, bot identity, tokens и server-side delivery.
- Live Avito/Cian parsing, browser profiles, VPN/CDP и фотографии.
- Production или staging runtime readiness.

**E2E verdict: BLOCKED / NOT TESTED.** Этот code review не является разрешением на запуск Worker, внешних API, миграций, webhook или staging/production действий.

## 7. GitHub review actions

- Исходные 13 файлов review changeset сохранены.
- Добавлены датированные уточнения к четырём историческим staging-документам.
- Добавлен этот review report.
- Изменения опубликованы только в `review/avito-import-safety-20261204`.
- Следующий шаг — draft PR в `feature/postgres-foundation` для review.
- Merge, deploy, изменение Render, webhook, БД или секретов не выполнялись и не подразумеваются.


## 8. GitHub Actions status — 2026-12-04

После открытия draft PR #176 GitHub Actions показал два failed pull_request runs для review head:

- `Python tests`, run #2984 (`47233924136`);
- `Listing UI cache tests`, run #502 (`47233924171`).

GitHub API вернул для обоих jobs статус `failure`, но список шагов пуст; получение job logs завершилось HTTP 404 `BlobNotFound`. Поэтому по доступным данным **нельзя утверждать, что упали сами pytest assertions**, и нельзя установить первопричину. Отдельный push run `Python tests` #2983 также завершился failure без доступных step logs.

Для обоих pull_request runs запрошен повтор failed jobs; GitHub подтвердил запрос, после чего оба run перешли в `queued`. Результат повторного запуска ещё не подтверждён. До появления доступных логов и завершённого успешного run CI считается **UNRESOLVED / NOT PASS**.



## 9. GitHub Actions — итог повторного запуска на 2026-12-04

После перевода репозитория в public failed jobs были повторно запущены. На прежнем commit `e6107ac213aa7f49f3e50593b50b59764c2dbeca` Runner стартовал, шаги выполнились и обнаружили один реальный regression в полном наборе тестов:

- `tests/test_avito_worker_delivery.py::test_post_preserves_unknown_delivery_state`
- Причина: тест напрямую вызывал `worker.post()`, не выставляя test-only initialized state и обязательные runtime values. Новый guard корректно блокировал запрос до HTTP mock.
- В том запуске: **583 passed, 1 failed, 38 subtests passed**; `py_compile` завершился успешно.
- Отдельный `Listing UI cache tests` run завершился успешно.

Исправление внесено отдельным тестовым коммитом `9db1b73b2608c7f1ffb96e2877c25e49de039d2b`:
- Удалена устаревшая подмена `RENDER_SERVICE_URL` при импорте модуля.
- В тесте `test_post_preserves_unknown_delivery_state` runtime guard state, loopback URL и фиктивный test-only secret задаются через локальный `patch.multiple`.
- `requests.post` остаётся замоканным; реальный сетевой вызов, `initialize_worker()`, Render, БД и внешние API не запускаются.

### Проверенные GitHub Actions на новом head

Head commit PR #176: `9db1b73b2608c7f1ffb96e2877c25e49de039d2b`.

| Event | Workflow | Run | Результат |
|---|---|---:|---|
| push | Python tests | #2987 | **success** |
| pull_request | Python tests | #2988 | **success** |
| pull_request | Listing UI cache tests | #504 | **success** |

В обоих Python test runs подтверждено: **584 passed, 38 subtests passed**. Шаг `py_compile` также завершился успешно. Listing UI/cache tests завершились успешно.

**CI status на head `9db1b73`: PASS для всех трёх указанных workflow.** Это подтверждает только GitHub Actions test suites на указанном commit. Live/E2E readiness по-прежнему **BLOCKED / NOT TESTED**; merge и deployment не выполнялись.


## 10. Повторная проверка GitHub Actions на документальном head

После коммита с CI-уточнениями `4412effbe4aff195350a0e3aa0366645f5d98b82` выполнены новые push и pull_request workflow. GitHub Actions checkout подтвердил точный head SHA `4412eff` для push job; pull_request workflows также завершились успешно.

| Event | Workflow | Run | Результат |
|---|---|---:|---|
| push | Python tests | #2989 | **success** |
| pull_request | Python tests | #2990 | **success** |
| pull_request | Listing UI cache tests | #505 | **success** |

В обоих Python runs по логам подтверждено: **584 passed, 38 subtests passed**; шаг компиляции application/database modules завершился успешно. Listing UI/cache run: **91 passed**.

**CI status на head `4412eff`: PASS для всех трёх workflow.** Ветка не отстаёт от base (`behind_by=0`), содержит 9 коммитов сверх base; GitHub сообщает `mergeable=true`. PR #176 остаётся open/draft/unmerged. Это техническая сверка GitHub, а не разрешение на merge или запуск runtime. E2E readiness остаётся **BLOCKED / NOT TESTED**.


## 11. PR #176 — снятие Draft и успешное слияние

Обновлено: 2026-12-04.

По явному указанию пользователя PR #176 переведён из Draft в Ready for review, после чего успешно слит в базовую ветку.

- Repository: `KiraFox777/vk-to-telegram`
- PR: [#176 — Refactor Avito Worker initialization and logging safety](https://github.com/KiraFox777/vk-to-telegram/pull/176)
- Head branch: `review/avito-import-safety-20261204`
- Base branch: `feature/postgres-foundation`
- Head SHA перед merge: `2c25fa1aa55061edb85ad2a3617f55e4546c2f06`
- Draft: `false` (Ready for review)
- Merge method: GitHub merge commit
- GitHub merge result: `merged=true`
- Merge commit: `f31ed4619cf5f318e76eee1b8a2337dadcfd8370`
- Merged at: `2026-12-04T00:24:27Z`
- Final PR state: `closed / merged`

### CI evidence на head перед слиянием

Все три workflow завершились успешно на точном head SHA `2c25fa1`:

| Event | Workflow | Run | Результат |
|---|---|---:|---|
| push | Python tests | #2991 | **success** — 584 passed, 38 subtests passed; compile step successful |
| pull_request | Python tests | #2992 | **success** — 584 passed, 38 subtests passed; compile step successful |
| pull_request | Listing UI cache tests | #506 | **success** — 91 passed |

### Что означает это слияние

Изменения PR #176 теперь находятся в `feature/postgres-foundation` через merge commit `f31ed46`. Это **не** означает слияние в `main`, production release или deployment.

### Safety boundary после merge

В рамках снятия Draft и merge не выполнялись и не разрешались автоматически:

- Render deployment или изменение Render services/configuration;
- запуск Worker loop, браузера/Playwright или Avito/Cian live parsing;
- PostgreSQL connection, schema changes или migrations;
- webhook, VK/Telegram API или delivery operations;
- любые staging/production runtime действия.

E2E readiness остаётся **BLOCKED / NOT TESTED**. Предыдущие формулировки в разделах 7–10 о том, что PR остаётся Draft/open/unmerged и merge ещё впереди, являются историческим состоянием на момент тех проверок и superseded этим разделом 11.
