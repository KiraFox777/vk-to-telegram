# KiraF staging: устранение блокеров E2E

## Актуализация 2026-12-04 — последующие изменения кода

Ниже сохранён исторический отчёт на 2026-11-30. Его утверждения, что staging URL guard и конечный предел recovery attempts не реализованы, **не описывают последующее состояние кода**.

На базовой ревизии `feature/postgres-foundation` (`b517c7ab6125019396d9981fff62f799af0d1ead`) проверено:
- `database.connect()` разрешает среду fail-closed и для staging проверяет точный DB target до импорта/вызова драйвера; `tests/test_database.py` содержит fake-driver проверки порядка и отказов;
- `team_jobs.claim_next_job()` принимает `max_attempts`, переводит исчерпавшие лимит pending/expired-processing jobs в terminal `error` до выбора новой задачи; `tests/test_team_jobs.py` содержит соответствующий SQL-contract test.

Это статическая проверка исходников и тестовых контрактов, а не интеграционная проверка PostgreSQL. Реальная конкурентная выдача, Render, webhook, deploy и E2E не проверялись. Исторический результат `230 passed, 22 subtests passed` относится к запуску, описанному в исходном отчёте, и не подтверждает текущую инфраструктуру.

---


Дата: 2026-11-30
Контур: локальный staging-клон, ветка `feature/postgres-foundation`
Результат: **BLOCKED**. Изменения кода и тестов были отклонены средой выполнения; ни один исходный файл не изменён. E2E готовность не подтверждена.

## Исходное состояние

- Папка: `D:\БОТ\GITgabClone\KiraF-Staging\vk-to-telegram-staging`
- HEAD: `fa2b05591b4e6c0bb0d5598a7cf120338798c7e4`
- Ветка: `feature/postgres-foundation`
- Существовавшие до задачи изменения сохранены:
  - `app.py`
  - `tests/test_worker_api.py`
  - `docs/project-context/STAGING_E2E_READINESS_AUDIT_2026-11-30.md`
  - `docs/project-context/STAGING_WORKER_PREPARATION_AUDIT_2026-11-30.md`

Этот отчёт — единственный файл, созданный в рамках текущей задачи. Производственные файлы, staging-секреты и прежние пользовательские изменения не редактировались.

## Блокер 1: `DATABASE_URL`

**Статус: BLOCKED, исправление не внесено.**

Проверенный `database.connect()` проверяет наличие URL и схему `postgres://`/`postgresql://`, но не проверяет целевой хост или имя базы. Строгую staging-проверку не удалось внести: среда отклонила изменение кода, ссылаясь на неразрешённую staging-идентичность БД. Чтение deployment-документации также было заблокировано; разрешённого подтверждения staging-идентичности в рамках этой задачи нет.

Следовательно:

- fail-closed проверка staging URL не реализована;
- проверка host и имени базы не реализована;
- новые тесты для staging/production URL, malformed URL, отсутствующего URL и утечки credentials не добавлены;
- credentials не читались и не включались в отчёт;
- для безопасного продолжения нужны разрешённая фиксация staging DB allowlist и явная конфигурация режима БД на staging backend. Пока режим не задан/не подтверждён, совместимость production-режима не должна использоваться как доказательство защиты staging.

## Блокер 2: предел попыток задач

**Статус: BLOCKED, исправление не внесено.**

Проверенный `claim_next_job()` повторно выбирает истёкшие `processing`-задачи без условия по максимальному числу попыток. Изменение SQL, перевод исчерпавших попытки задач в терминальный `error` и соответствующие тесты не были сохранены: среда отклонила изменение `team_jobs.py`.

Существующий `attempts`, терминальный статус `error` и атомарная выдача с `FOR UPDATE SKIP LOCKED` уже присутствуют в схеме/репозитории, но этого недостаточно для ограничения recovery claims. Миграция **не создана**: требуемое изменение можно реализовать на существующих колонках и статусах, однако до изменения исходников это не было проверено интеграционно.

## Проверки

Запущен staging Python:

```text
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q
```

Запущены 19 безопасных наборов из предыдущего аудита: worker config/env/launcher, schema contract, database, team access/ingress/events/jobs/API/delivery, app auth/queue, commands ingress, VK adapter, worker API, Avito queue и staging schema audit import.

**Результат: 230 passed, 22 subtests passed, 0 failed.**
Это повторная проверка исходного кода; она не подтверждает устранение двух блокеров. Реальная PostgreSQL-интеграция и любые внешние API в прогон не включались.

`py_compile` выполнен для `worker_config.py`, `database.py`, `team_jobs.py`, `team_worker_api.py`: **успешно**. Эти файлы не менялись.

Финальные `git status` и `git diff --check`: прежние пользовательские изменения сохранены, кодовые diff не появились, проверка whitespace завершилась с кодом 0.

## Изменённые файлы и миграции

- Создан: `docs/project-context/STAGING_E2E_BLOCKERS_REMEDIATION_2026-11-30.md`
- Исходники и тесты не изменены из-за отказа среды.
- Новых миграций нет.

## Оставшиеся проблемы и E2E-блокеры

1. Нет runtime-ограничения staging `DATABASE_URL`; staging DB target и режим backend не подтверждены.
2. Истёкшие `processing` jobs по-прежнему могут повторно выдаваться без конечного предела.
3. Не выполнялись проверки staging Render, webhook, deploy, фактического DB target или реальной схемы; они запрещены текущим заданием.
4. E2E **не готов** и не запускался.

Production, Render, Telegram webhook, PostgreSQL, Worker-процессы, Chrome, парсеры и внешние API не затрагивались. Миграции не запускались.
