# Staging PostgreSQL URL guard

Дата: 2026-11-30
Статус: **BLOCKED — частичная защита staging Worker; server-side connection guard не установлен.**

## Выполнено

`worker_config.validate_staging_database_url()` проверяет URL по компонентам: PostgreSQL-схему, точный staging host, порт `27922`, базу `defaultdb`, единственный параметр `sslmode=require`, отсутствие URL-параметров и fragment. Ошибки проверки не включают исходный URL или credentials.

`validate_worker_environment()` вызывает эту проверку в staging-режиме до запуска Worker polling. Поэтому staging Worker откажется стартовать при отсутствующем или несоответствующем `DATABASE_URL`.

Миграция не нужна. Тестовые credentials фиктивные; `.env`, `.env.staging` и реальные секреты не читались.

## BLOCKED

Изменение `database.py` для проверки непосредственно перед `psycopg.connect()` было отклонено средой: fallback для процесса без staging-маркера может считать staging-подключение production и обходить проверку. Не пытался повторять или обходить отклонённое действие.

Поэтому текущая правка **не защищает прямой server-side вызов `database.connect()`**. Пока отдельный staging marker для backend не установлен и не подтверждён, нельзя утверждать, что любой staging-процесс отклонит production URL до открытия соединения. Render и его environment не проверялись и не изменялись. Полная защита и E2E остаются BLOCKED.

Не добавлены тесты для проверки `database.connect()` до вызова драйвера: соответствующий кодовый diff отклонён. Production-код подключения не менялся.

## Изменённые файлы

- `worker_config.py`
- `tests/test_worker_config.py`
- `docs/project-context/STAGING_DATABASE_URL_GUARD_2026-11-30.md`

`database.py` и `tests/test_database.py` не изменены.

## Проверки

Через staging `.venv`:

```text
tests/test_worker_config.py
tests/test_worker_env_file.py
tests/test_database.py
tests/test_team_access.py
tests/test_team_ingress.py
tests/test_team_events.py
tests/test_team_jobs.py
tests/test_team_worker_api.py
tests/test_postgres_schema_contract.py
```

Результат: **140 passed, 9 subtests passed, 0 failed**. Эти тесты подтверждают staging Worker config validator, но не server-side guard в `database.connect()`.

`py_compile worker_config.py tests/test_worker_config.py`: успешно.
`git diff --check`: успешно.

PostgreSQL, Worker-процессы, Render, webhook и внешние API не запускались и не затрагивались.
