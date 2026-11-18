# Актуальный статус проекта — 19.11.2026

> Этот документ — краткая контрольная точка для продолжения работы в новом чате. Он фиксирует подтверждённые состояния GitHub, staging PostgreSQL, PR, проверки и ограничения. Перед любым действием всё равно перепроверять актуальное состояние GitHub.

## 1. Источник истины и ветки

Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).

- `main`: `e985954821e359ea9ae94cc0a0ff552945399b80` — последний подтверждённый HEAD на 19.11.2026.
- `feature/postgres-foundation`: `e85a65c69fb47cdc15ef79990305d24d4bd6ef86` — основа draft PR #35.
- Текущая исправляющая ветка: `fix/incoming-event-heartbeat`, создана от `feature/postgres-foundation` на SHA `e85a65c69fb47cdc15ef79990305d24d4bd6ef86`.
- Изменения из исправляющей ветки находятся в draft PR #42 и пока не слиты ни в feature-ветку, ни в `main`.
- Все изменения в рамках PostgreSQL foundation до сих пор не перенесены в `main`, кроме отдельных безопасных CI/test workflow commits, перечисленных ниже.

## 2. Состояние PR

| PR | Назначение | Состояние на 19.11.2026 |
|---|---|---|
| [#35](https://github.com/KiraFox777/vk-to-telegram/pull/35) | Большой PostgreSQL foundation и внутренний командный бот | OPEN, DRAFT, base `main`; не слит |
| [#42](https://github.com/KiraFox777/vk-to-telegram/pull/42) | Heartbeat и fencing входящих событий | OPEN, DRAFT, base `feature/postgres-foundation`; CI success: 204 passed, 20 subtests passed, py_compile success |
| [#37](https://github.com/KiraFox777/vk-to-telegram/pull/37) | Backport исправленных CI expectations в тесты | MERGED в `main`, commit `c42a78b46f3968fbaa852103379a677764d51baa` |
| [#38](https://github.com/KiraFox777/vk-to-telegram/pull/38) | Guarded staging PostgreSQL migration workflow | MERGED в `main`, commit `8567798cf10b8f31e1d57cb2d524800bc2399672` |
| [#39](https://github.com/KiraFox777/vk-to-telegram/pull/39) | PostgreSQL schema contract checks | MERGED только в `feature/postgres-foundation`, commit `829d8b348fe09db8a5fc4d1b7fb01848a9bb866e`; не в main |
| [#40](https://github.com/KiraFox777/vk-to-telegram/pull/40) | Rollback-safe staging PostgreSQL integration tests | MERGED только в `feature/postgres-foundation`, commit `e85a65c69fb47cdc15ef79990305d24d4bd6ef86`; не в main |
| [#41](https://github.com/KiraFox777/vk-to-telegram/pull/41) | Регистрация guarded staging integration workflow | MERGED в `main`, commit `e985954821e359ea9ae94cc0a0ff552945399b80` |

Важно: merge PR #39 и #40 в feature-ветку не означает merge PostgreSQL-кода в production/main. PR #35 остаётся отдельным большим draft PR.

## 3. Что уже сделано и подтверждено

### GitHub / CI

- PR #37 слит в main: изменены только тестовые ожидания для Avito Worker и Cian.
- PR #38 слит в main: добавлен ручной guarded workflow применения миграций только к staging Aiven. Workflow требует точное подтверждение и выбранную feature-ветку.
- PR #41 слит в main: зарегистрирован ручной guarded workflow интеграционных тестов staging PostgreSQL.
- PR #39 и #40 слиты в `feature/postgres-foundation`.
- После слияния PR #39/#40 общая проверка итогового feature-коммита завершилась успешно.
- На PR #39 было подтверждено: 200 тестов и 20 subtests passed.

### Staging PostgreSQL (Aiven)

Staging service: `proba-postgres-test`, database `defaultdb`, PostgreSQL 18.7, SSL require. Секреты и полную строку подключения не записывать в документацию.

- Миграция `001_initial_team_bot_schema.sql` применена успешно workflow run [#44407642381](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44407642381).
- Workflow проверил staging target, соединение, применение миграции и повторный запуск. Второй запуск сообщил, что схема уже актуальна.
- На staging реально выполнены четыре интеграционных теста через [run #44409824342](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44409824342): **4 passed in 11.52s**.
- Проверены: дедупликация одинакового события очереди, lifecycle/worker ownership/lease, retry processing jobs, expired sending -> unknown.
- Интеграционный fixture использует транзакционный rollback.
- Эти четыре теста проверяли queue/jobs; они не доказывают реальное поведение incoming_events heartbeat.

### Render и production

- Test Render service: `vk-to-telegram-test`, ветка `feature/postgres-foundation`, AutoDeploy выключен.
- Production Render service: `vk-to-telegram-1`, ветка `main`.
- В рамках перечисленных работ Render services и production DB не менялись и новые deploy не запускались.
- Не делать вывод, что merge workflow PR автоматически развернул приложение: deploy — отдельный шаг.

## 4. Что находится в PR #35

PR #35 — [feat: prepare PostgreSQL foundation for internal team bot](https://github.com/KiraFox777/vk-to-telegram/pull/35), draft, base `main`.

В feature-ветке есть:
- PostgreSQL connection helper и явные миграции (не выполняются автоматически при import/startup);
- users, identities, roles, audit log;
- Telegram/VK ingress authorization gates (feature flags выключены по умолчанию);
- VK private message transport и меню;
- единые команды управления сотрудниками;
- PostgreSQL job queue, worker lease, retry и безопасный статус unknown;
- shared worker API и optional PostgreSQL queue mode;
- обработка Youla на Render остаётся отдельным серверным сценарием; Youla не должна переноситься в локальную Avito/Cian очередь;
- incoming webhook event idempotency через таблицу `incoming_events`;
- история успешной обработки объявлений.

До merge PR #35 необходимо завершить review и тесты. Не сливать его автоматически только потому, что CI зелёный.

## 5. Текущая задача: heartbeat и fencing для incoming_events

### Почему это понадобилось

Старая реализация повторно захватывала событие со статусом `processing`, если `received_at` старше пяти минут. Длительная синхронная обработка Youla могла продолжаться дольше пяти минут, и повторный webhook мог ошибочно решить, что первое выполнение брошено.

### Что уже внесено в отдельную ветку

Ветка: `fix/incoming-event-heartbeat`.

Изменения:
- `team_events.py`: добавлена периодическая heartbeat-актуализация `received_at` раз в 60 секунд для работающего claim.
- `app.py`: перед отправкой результата Youla в Telegram/VK выполняется синхронная проверка владения claim; при потере claim отправка блокируется.
- Добавлен UUID `claim_token` на каждое получение события.
- Heartbeat и завершение события должны обновлять только строку с тем же UUID и outcome `processing`. Старый процесс не сможет продлить или завершить более новый claim.
- `migrations/002_incoming_event_claim_tokens.sql`: добавляет колонку UUID и частичный индекс для processing events.
- `tests/test_team_events.py`: добавлены проверки token-fencing, heartbeat renewal и завершения текущего claim.
- `tests/test_postgres_schema_contract.py`: добавлена проверка новой миграции.

Код и route-test commit: `e429ec06d7917d1b9a10a35e66e1445cfb044c72`. CI run [#44412606056](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44412606056): `204 passed, 20 subtests passed in 2.83s`; py_compile success. После этого в PR добавлены только документационные commits; текущий head проверять по ссылке PR #42.

**Статус этой правки: PR #42 открыт как DRAFT, CI успешно завершился.** Workflow [#44412606056](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44412606056): `204 passed, 20 subtests passed`; шаг `py_compile` также успешен. Это подтверждает unit/static checks, но не live staging heartbeat/fencing. PR #42 не слит.

### Важное требование миграции

Staging содержит только подтверждённую миграцию 001. Миграция 002 пока не применялась. Новый код `team_events.py` требует колонку `incoming_events.claim_token`, поэтому нельзя включать или разворачивать этот код на окружении до отдельного согласованного применения миграции 002.

Нельзя запускать миграцию 002 без отдельного явного согласия пользователя на конкретный workflow run. Не менять миграцию 001: она уже применена и checksum защищён.

## 6. Следующие шаги — порядок работы

1. Завершить проверку ветки `fix/incoming-event-heartbeat`: убедиться, что тесты корректны, нет race condition в heartbeat/finish, выполнить CI.
2. Открыть draft PR из `fix/incoming-event-heartbeat` в `feature/postgres-foundation`, а не в `main`.
3. Проверить PR и все CI checks. Не сливать без отдельного согласия пользователя.
4. После отдельного разрешения слить fix PR в `feature/postgres-foundation`.
5. После этого отдельно согласовать ручное применение миграции 002 на staging Aiven через guarded workflow. До этого не утверждать, что incoming_events heartbeat проверен на реальной БД.
6. Добавить/выполнить live staging tests для incoming_events: долгий claim обновляет received_at; старый token не может renew/finish после reclaim; terminal outcome останавливает heartbeat. Тесты должны быть изолированы и откатываться.
7. Повторно проверить весь PR #35, его diff относительно актуального main и CI.
8. Отдельно обсудить безопасный rollout: staging first, затем решение о production migration/deploy. Никаких production изменений без отдельного разрешения.
9. Только после всех review и отдельного согласия обсуждать merge PR #35 в main.

## 7. Постоянные правила безопасности

- Работать через отдельные feature branches и PR.
- Не менять `main` напрямую.
- Не сливать PR без отдельного явного согласия.
- Не трогать production Render, production env или production database.
- Не запускать реальные Avito/Cian парсеры, Youla-процессинг и worker без отдельного разрешения.
- Не включать командного бота, `TEAM_BOT_AUTH_ENABLED`, `TEAM_BOT_QUEUE_ENABLED` или live flags без отдельного разрешения.
- Не выполнять миграции без отдельного согласия на конкретный запуск.
- Не менять Render Start Command и не создавать публичные диагностические endpoints.
- Не делать платные upgrades Render.
- Не удалять данные, не force-push, не reset --hard, не clean.
- Не использовать массовый `git add .` / `git add -A`; добавлять только проверенные файлы.
- Не запрашивать, не выводить и не сохранять пароли, токены, DATABASE_URL или иные секреты.
- Не считать тесты на моках доказательством live integration; отдельно указывать, что именно реально проверено.
- Для реального Avito теста сначала предупредить: **«⚠️ Перед запуском теста Avito — ВЫРУБИ VPN!»** и дождаться подтверждения.
- Публикация поста VK — только после отдельного подтверждения пользователя.

## 8. Как продолжать в новом чате

Сначала открыть этот файл и проверить актуальные refs/PR/workflow runs в GitHub. Затем сверить [README.md](README.md), [GIT_STATE.md](GIT_STATE.md), [RISKS_AND_TODO.md](RISKS_AND_TODO.md) и [CHANGELOG.md](CHANGELOG.md). Не просить пользователя повторять уже зафиксированную информацию. Если новая проверка изменила статус, сначала обновить этот документ и CHANGELOG, затем продолжать.

---

## Дополнение после merge PR #43 — 19.11.2026

Этот файл сохраняет исходную историческую контрольную точку. Для актуального состояния использовать [PROJECT_STATUS_2026-11-19_CURRENT.md](PROJECT_STATUS_2026-11-19_CURRENT.md).

- PR #43 слит в `feature/postgres-foundation`, merge commit `57c917173417a464c7edc0082c1246da743671af`.
- Staging workflow run #44417202569 успешен: 4 базовых + 2 SQL-level incoming-event fencing tests, всего 6/6; все staging test writes откатываются.
- На staging Aiven применены migrations 001 и 002; production не затрагивалась.
- Новые Python heartbeat unit tests добавлены в `test/python-heartbeat-thread`; CI ещё требуется проверить.

