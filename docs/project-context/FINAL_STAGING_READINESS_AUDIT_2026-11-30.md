# KiraF — финальный Staging Readiness Audit

## Уточнение 2026-12-04 — границы статуса PASS

Строка `Staging DATABASE_URL | PASS` выше означает наличие проверки в коде и локального unit-test coverage на fake driver. Она **не означает**, что был проверен live Render service identity, фактический staging `DATABASE_URL`, реальная PostgreSQL-схема или соединение.

В коде базовой ревизии `b517c7ab6125019396d9981fff62f799af0d1ead` `database.connect()` вызывает `resolve_database_environment()` и, для staging, `validate_staging_database_url()` до импорта `psycopg`/соединения. Непосредственные проверки находятся в `tests/test_database.py`; они не подключаются к реальной БД.

Поэтому общий вердикт этого аудита остаётся **BLOCKED — NOT READY FOR CONTROLLED STAGING E2E**. Этот документ не является подтверждением live-конфигурации или разрешением запускать E2E.

---


Дата: 2026-11-30  
Контур: `D:\БОТ\GITgabClone\KiraF-Staging\vk-to-telegram-staging`  
Ветка: `feature/postgres-foundation`  
HEAD: `fa2b05591b4e6c0bb0d5598a7cf120338798c7e4`  
Вердикт: **BLOCKED**

Аудит выполнен без изменений исходников и тестов. Реальные `.env`, `.env.staging`,
секреты, токены и значения окружения не читались. Выводы об инфраструктуре
Render/Aiven, webhook и runtime-конфигурации не делались.

## 1. Git-состояние и сохранность

В начале аудита `git status --short` показывал следующие изменённые tracked-файлы:

- `app.py`
- `database.py`
- `team_jobs.py`
- `tests/test_database.py`
- `tests/test_team_jobs.py`
- `tests/test_worker_api.py`
- `tests/test_worker_config.py`
- `worker_config.py`

Существовавшие untracked-отчёты:

- `docs/project-context/STAGING_DATABASE_URL_GUARD_2026-11-30.md`
- `docs/project-context/STAGING_E2E_BLOCKERS_REMEDIATION_2026-11-30.md`
- `docs/project-context/STAGING_E2E_READINESS_AUDIT_2026-11-30.md`
- `docs/project-context/STAGING_WORKER_PREPARATION_AUDIT_2026-11-30.md`

Staged changes отсутствовали. В списке изменений не было `.env`, `.env.staging`,
файлов токенов или других файлов, похожих на секреты. Игнорируемые файлы не
проверялись. Ранее существовавшие изменения сохранены; в рамках этого аудита
создан только данный Markdown-отчёт.

## 2. Проверенные компоненты

- Окружение и DB URL: `worker_config.py`, `database.py`.
- Очередь, retry и lease: `team_jobs.py`, миграции `001_initial_team_bot_schema.sql`
  и `002_incoming_event_claim_tokens.sql`.
- Auth/ingress и Worker API: `app.py`, `team_ingress.py`, `team_access.py`,
  `team_worker_api.py`.
- Локальная изоляция: `start_worker_staging.bat`,
  `start_cian_chrome_staging.bat`, `.env.staging.example`,
  `avito_worker.py`, `avito_parser_playwright.py`.
- VK workflows и доставка: `vk_workflow.py`, `team_vk_adapter.py`,
  `team_worker_api.py`.
- Четыре ранее существовавших отчёта из раздела Git-состояния. Их исторические
  утверждения о конфигурации не считались live-проверкой.

## 3. Security review

| Проверка | Статус | Вывод |
|---|---|---|
| Нет маркеров окружения | **PASS** | `resolve_database_environment()` отказывает, если вне Render отсутствует `WORKER_ENVIRONMENT`; автоматического production fallback нет. |
| Render service ID | **PASS / BLOCKED** | В коде staging и production ID сопоставлены с соответствующими средами; неизвестный/отсутствующий ID при Render-маркере отклоняется. Значения live-сервиса не проверялись. |
| Конфликт ID и `WORKER_ENVIRONMENT` | **PASS** | Противоречащее или неизвестное значение приводит к ошибке до DB-подключения. |
| Staging `DATABASE_URL` | **PASS** | Для staging до импорта/вызова драйвера проверяются PostgreSQL-схема, точный host, порт, имя базы и единственный параметр `sslmode=require`. Реальный DB target не проверялся. |
| Исключения подключения и credentials | **PASS по коду** | Исключения `Exception` из `psycopg.connect()` заменяются общими сообщениями без исходной причины. `KeyboardInterrupt` и `SystemExit` не перехватываются. Реальное поведение драйвера не проверялось соединением. |
| Production path | **PASS / BLOCKED** | Для известного production ID используется прежний URL/timeout/driver path; ошибки подключения теперь намеренно санитизируются. Локальный `start_worker.bat` не задаёт `WORKER_ENVIRONMENT`; его совместимость зависит от нечитанного `.env` и поэтому **BLOCKED**. |
| Team queue и пользовательская авторизация | **PASS при правильных flags** | Queue выключена по умолчанию. При включённой очереди Telegram ingress отказывает, если `TEAM_BOT_AUTH_ENABLED` выключен; VK queue path не принимает задачу без auth. Создание задачи требует активного авторизованного пользователя. |
| Telegram webhook secret | **PASS при правильных flags** | Валидный secret проверяется через constant-time helper. Если auth/queue включены без корректного webhook secret, endpoint fail-closed. Если оба режима выключены, остаётся legacy-путь без обязательного webhook secret. Значения Render flags не проверялись. |
| Worker API secret | **PASS с hardening-замечанием** | Team Worker endpoints требуют `LOCAL_SERVER_SECRET`; пустое значение не авторизует запрос. Сравнение использует `==`, а не constant-time сравнение. |
| VK действия Worker | **PARTIAL / BLOCKED** | `WORKER_VK_ACTIONS_ENABLED` по умолчанию выключен при включённой team queue, но `team_worker_api._deliver()` поддерживает отправку VK private DM для задач с `destination_platform="vk"` и этим флагом не ограничен. Публичный `wall.post` не является автоматической частью Worker delivery; фактическая staging-конфигурация VK не проверялась. |
| Retry limit задач | **PASS по SQL-коду и unit-тестам** | `claim_next_job()` переводит исчерпавшие предел pending/expired-processing задачи в терминальный `error`, записывает причину, очищает lease и увеличивает `attempts` при успешном claim. По умолчанию предел — 3; верхняя граница параметра — 10. |
| Lease и конкурентный claim | **PASS по коду; live concurrency не проверялась** | Выдача остаётся в транзакции с `FOR UPDATE SKIP LOCKED`; истёкший `sending` переводится в `unknown`, а не переотправляется автоматически. Интеграционный тест с реальной PostgreSQL не запускался. |
| Staging launcher / dotenv | **PASS для штатного launcher** | `start_worker_staging.bat` выставляет staging marker и явный `.env.staging`; `resolve_worker_env_file()` запрещает staging fallback на `.env`. Launcher проверяет наличие staging env-файла. |
| Staging profiles и Cian CDP | **PASS для штатного Worker path; direct invocation risk** | Валидатор требует отдельные staging profiles и loopback CDP `9224`; staging Chrome launcher использует отдельный профиль и проверяет занятость порта. При прямом запуске parser-модуля без валидатора остаются production defaults: Avito profile и Cian CDP `9223`. |
| CAPTCHA/anti-bot | **PASS по проверенному коду** | Avito/Cian challenge распознаётся и ожидается для ручного прохождения либо завершается диагностической ошибкой/timeout. Автоматического solver или обхода CAPTCHA в проверенных участках не обнаружено. Live сайты не проверялись. |
| VK wall posts | **PASS для отсутствия автоматической публикации; PARTIAL по подтверждению** | Публичная публикация вызывается через пользовательский Telegram callback. Начальная кнопка `publish_now` ведёт к публикации без обязательного preview; альтернативный callback `publish` требует preview. Если требуется обязательный второй шаг подтверждения после preview, это не обеспечено. Авторизация callback зависит от `TEAM_BOT_AUTH_ENABLED`. |

### Остаточные кодовые и конфигурационные риски

1. `.env.staging.example` содержит placeholder `LOCAL_SERVER_SECRET`, который должен
   быть заменён до запуска. Файл не является рабочей конфигурацией сам по себе.
2. `validate_worker_environment()` требует `DATABASE_URL` в staging, однако
   `.env.staging.example` его не документирует. Значит копия только этого шаблона
   не пройдёт текущую проверку без дополнительного значения в окружении. Фактический
   `.env.staging` не читался; наличие и безопасная настройка URL **BLOCKED**.
3. `TEAM_BOT_AUTH_ENABLED`, `TELEGRAM_WEBHOOK_SECRET`, `TG_BOT_TOKEN`,
   `WORKER_VK_ACTIONS_ENABLED` и VK credentials — серверная конфигурация, не
   подтверждённая этим локальным аудитом. Необходимо проверить их наличие/режим
   в staging отдельно, не раскрывая значения.
4. Флаг `WORKER_VK_ACTIONS_ENABLED=false` не запрещает VK private-DM delivery в
   `team_worker_api._deliver()`. Если staging должен быть полностью изолирован
   от любых VK API вызовов, требуется отдельное решение до E2E.
5. VK webhook secret и `LOCAL_SERVER_SECRET` сравниваются обычным равенством.
   Это hardening-рекомендация; тесты не оценивают timing leakage.
6. Локальный `start_worker.bat` не задаёт `WORKER_ENVIRONMENT`. После удаления
   implicit production fallback он может завершиться ошибкой, если явный
   production marker не задаётся в `.env`; сам `.env` не читался.
7. Ручной аудит подтвердил кодовые guards, но не соответствие deployment branch,
   Render service ID/runtime, staging `DATABASE_URL`, DB schema, webhook/bot
   pairing или значений секретов.

## 4. Разрешённые тесты

До запуска проверено, что выбранные тесты используют fake DB/repository connections,
монкируют HTTP-вызовы или проверяют локальные файлы. Тест schema-audit запускает
подпроцесс только для импорта скрипта; его `main()` и подключение к БД не вызываются.
Тесты launcher не запускают Chrome.

Запущен только разрешённый набор:

```text
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q tests\test_worker_config.py tests\test_database.py tests\test_worker_env_file.py tests\test_start_worker_staging_launcher.py tests\test_cian_chrome_launcher.py tests\test_postgres_schema_contract.py tests\test_team_access.py tests\test_team_ingress.py tests\test_team_events.py tests\test_team_jobs.py tests\test_team_worker_api.py tests\test_team_delivery.py tests\test_app_team_auth.py tests\test_app_team_queue.py tests\test_team_commands_ingress.py tests\test_team_vk_adapter.py tests\test_worker_api.py tests\test_avito_queue.py tests\test_staging_schema_audit_import.py
```

Результат: **258 passed, 31 subtests passed, 0 failed**.

`py_compile` выполнен для безопасных проверяемых модулей: `app.py`, `database.py`,
`team_jobs.py`, `team_worker_api.py`, `team_ingress.py`, `worker_config.py`,
`team_access.py`, `team_events.py`, `team_commands.py`, `team_vk_adapter.py`,
`avito_worker.py`, `avito_parser_playwright.py`, `cian_parser.py`, `vk_workflow.py`,
`vk_database.py` — успешно.

`git diff --check` — успешно. Полный pytest и интеграционные тесты не запускались.

## 5. Непроверенные внешние зависимости

- Render service/deploy state, server environment variables и фактический runtime ID.
- Aiven/PostgreSQL host, база, schema, миграционный ledger и реальная конкурентная
  выдача jobs.
- Telegram webhook URL, bot identity, webhook secret и фактический `TG_BOT_TOKEN`.
- VK webhook configuration, VK credentials и server-side VK action flags.
- Фактические значения локальных staging env-файлов; они намеренно не открывались.

## 6. Итоговый вердикт

**BLOCKED — NOT READY FOR CONTROLLED STAGING E2E.**

До отдельного E2E-согласования необходимо безопасно подтвердить staging-only
Render/Aiven/webhook configuration и решить, допустима ли VK private-DM доставка
из staging Worker и достаточно ли однокликового `publish_now` подтверждения.
Дополнительно нужно устранить/объяснить несоответствие между обязательным для
валидатора `DATABASE_URL` и шаблоном `.env.staging.example`. Никакие live-проверки
или внешние действия в рамках этого аудита не выполнялись.
