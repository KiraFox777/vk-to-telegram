# Актуальная контрольная точка — 19.11.2026 (после PR #43)

## Текущее положение

- Рабочая основа: `feature/postgres-foundation`.
- PR [#43](https://github.com/KiraFox777/vk-to-telegram/pull/43) слит в `feature/postgres-foundation` через Squash.
- Merge commit: `57c917173417a464c7edc0082c1246da743671af`.
- PR #43 добавил rollback-safe SQL integration tests для incoming-event fencing и исправленную копию staging integration workflow в test branch.
- PR #35 остаётся отдельным большим draft PR в `main`; merge PR #43 не переносит PostgreSQL foundation в `main`.

## Подтверждённые staging PostgreSQL проверки

- Миграции `001_initial_team_bot_schema.sql` и `002_incoming_event_claim_tokens.sql` применены только к staging Aiven; повторный migrate подтвердил idempotency.
- Staging integration workflow run [#44417202569](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44417202569) — Success.
- Target validation пройдена, `PostgreSQL connection: OK`.
- 4 базовых PostgreSQL integration tests и 2 incoming-event fencing SQL tests прошли: всего 6/6.
- Проверены stale claim takeover, fencing старого UUID, heartbeat SQL predicate действующего claim и запрет перехвата свежего claim.
- Все staging integration tests используют rollback.

**Ограничение:** fencing suite выполняет SQL-предикаты против реальной staging schema. Она не вызывает Python `team_events.py` и не измеряет реальное расписание фонового Python thread.

## Python heartbeat — текущая работа

В отдельной ветке `test/python-heartbeat-thread` добавлены и слиты в `feature/postgres-foundation` через PR [#47](https://github.com/KiraFox777/vk-to-telegram/pull/47), merge commit `690d72cbd71dba3b1b54313e1f7d404d9d1dda5e`, unit tests:
- heartbeat loop повторяет renew и штатно останавливается по stop event;
- при потере владения локальный claim удаляется;
- временная ошибка БД не завершает heartbeat немедленно — следующая итерация повторяет попытку;
- `_start_heartbeat` создаёт и запускает daemon thread с ожидаемыми target/name/args.

CI run [#44417830149](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44417830149) завершился Success: **208 passed, 20 subtests passed in 3.07s**, `py_compile` успешен. Тесты детерминированно проверяют Python loop и запуск через fake Thread. Они **не** доказывают реальное 60-секундное wall-clock timing или длительную работу с настоящим PostgreSQL.

## Безопасность и границы

- Изменения идут через отдельные ветки и PR, не напрямую в `main`.
- PR #43 не запускал deploy, production DB, production Render, парсеры, Telegram/VK API или внешние отправки.
- Миграции 001/002 относятся только к staging Aiven; новых миграций в текущей задаче нет.
- Не запускать реальные Youla/Avito/Cian handlers, внешнюю доставку, production deploy или production migrations в рамках unit/CI тестов.
- Не использовать force-push/reset. Неуспешные обратимые изменения откатывать отдельным revert-коммитом.
- Для реального Avito E2E сохраняется обязательное предупреждение об отключении VPN и ожидание подтверждения.
- Не публиковать VK wall посты без отдельного подтверждения.

## Порядок продолжения

1. Проверить race conditions и остановку heartbeat при terminal outcome/потере claim.
2. При необходимости добавить интеграционный тест реального thread с управляемыми Event/DB mocks.
3. Отдельно планировать staging rollout приложения; production rollout не включать в этот этап.

Исторические документы ниже по дате могут содержать прежние статусы. При расхождении использовать этот addendum и свежие GitHub refs.

## Дополнение — heartbeat cleanup и проверка реального thread

- В отдельной ветке `fix/heartbeat-lost-claim-cleanup` исправлена очистка локального claim: `ensure_incoming_event_claim` теперь удаляет локальную запись/останавливает heartbeat при отрицательном renew; `finish_incoming_event` делает то же при rowcount=0.
- Если `Thread.start()` завершается ошибкой, локальный claim очищается и ошибка пробрасывается вызывающему коду.
- Добавлены тесты потери claim в ensure/finish, отказа запуска потока и тест с настоящим Python daemon thread: короткий тестовый интервал, минимум два renew, штатная остановка и join.
- CI run [#44418266239](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44418266239) — Success: **212 passed, 20 subtests passed in 2.99s**, py_compile success.
- Это проверяет реальный Python thread lifecycle с замоканным renew и ускоренным интервалом; не является нагрузочным тестом с PostgreSQL и не измеряет реальный 60-секундный интервал.
- Следующий шаг: открыть PR в `feature/postgres-foundation`, провести review и после merge отдельно спланировать staging-only long-running test без внешних отправок.

## Дополнение — PR #49 и staging heartbeat test

- PR [#49](https://github.com/KiraFox777/vk-to-telegram/pull/49) слит в `feature/postgres-foundation`, merge commit `8cceed4f80ccd64c3943bb9f13d838a9159e2e25`. Исправлена немедленная очистка локального claim при потере ownership/неуспешном finish, а также cleanup при ошибке старта heartbeat thread.
- CI [#44418362935](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44418362935): Success, 212 passed, 20 subtests passed; py_compile success.
- PR [#50](https://github.com/KiraFox777/vk-to-telegram/pull/50) слит в `feature/postgres-foundation`, merge commit `37c325a6d06f01e76d5c5937658ed67426f67949`.
- Добавлен opt-in test `tests/staging_incoming_event_heartbeat.py`: реальные `team_events` functions и Python daemon thread используют настоящие staging PostgreSQL connections; проверяется обновление `received_at`, отсутствие stale takeover, finish и удаление уникальной тестовой строки в `finally`.
- CI на feature после PR #50 [#44418668711](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44418668711): Success, 212 passed, 20 subtests passed; py_compile success.
- Отдельный staging workflow подготовлен в ветке `test/staging-python-heartbeat`, с точным confirmation `RUN_STAGING_POSTGRES_INTEGRATION_TESTS` и строгой проверкой staging Aiven host/port/db/sslmode. Сам staging heartbeat test **ещё не запускался**.
- Для реальной проверки необходимо вручную запустить GitHub Actions workflow `Staging PostgreSQL integration tests` на ветке `test/staging-python-heartbeat` с указанным confirmation. Tooling этой сессии не позволяет выполнить workflow_dispatch; не утверждать, что staging test уже прошёл.

## Итог — реальный staging Python heartbeat test пройден

- Пользователь вручную запустил workflow `Staging PostgreSQL integration tests` на `test/staging-python-heartbeat` с подтверждением.
- Run [#44418962564](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44418962564): **Success**, event `workflow_dispatch`, branch `test/staging-python-heartbeat`.
- Job `integration`: target guard подтвердил staging Aiven `defaultdb` (host/port/db/sslmode); PostgreSQL connectivity OK.
- Базовые PostgreSQL job integration tests: **4 passed**.
- Incoming-event fencing SQL integration tests: **2 passed**.
- Реальный Python heartbeat + PostgreSQL test: **1 passed in 6.71s**. Тест использовал настоящий `team_events` Python daemon thread и реальные PostgreSQL connections; подтверждено обновление `received_at`, запрет stale takeover для живого claim и успешный finish. Уникальная тестовая строка удаляется в `finally`.
- Все integration и diagnostics jobs завершились success.
- Feature branch CI после PR #50 [#44418668711](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44418668711): **212 passed, 20 subtests passed**, py_compile success.
- Это подтверждает работу heartbeat в staging Aiven на коротком тестовом интервале; не является длительным нагрузочным тестом, проверкой реального 60-секундного cadence под нагрузкой или live app rollout.
- Production DB, Render, live parsers и внешняя доставка Telegram/VK не затрагивались. Следующий этап — спланировать контролируемую проверку интеграции приложения с staging DB отдельно от внешних отправок.


## Дополнение — staging Flask webhook integration и Render preflight (19.11.2026)

- PR [#53](https://github.com/KiraFox777/vk-to-telegram/pull/53) merged в `feature/postgres-foundation`, merge commit `2fb9f705f222cdd34855c49f61174afe57a5b664`. Добавлены staging-only Flask integration tests для Telegram `/telegram` и VK `/` webhook route; PostgreSQL claim/heartbeat/finish реальные, parser и Telegram/VK внешние эффекты заглушены.
- Staging workflow [#44419801119](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44419801119) — Success на `test/staging-app-event-integration`, SHA `bdc3b7cafcb0283b4fb02d436bb193b477fc694e`; target guard, PostgreSQL connection, базовые DB tests, fencing, Python heartbeat и Flask webhook integration завершились успешно.
- PR [#55](https://github.com/KiraFox777/vk-to-telegram/pull/55) добавил документ с точным scope и ограничениями; squash merged в `feature/postgres-foundation`, commit `c3b2440db978528d7392272bbd0b8bdf77c9cd02`. CI [#44420098670](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44420098670) — Success.
- Render staging service `vk-to-telegram-test` (ID `srv-dbv15mgm7kps739u5lh0`) проверен read-only: workspace Алексей's workspace; branch `feature/postgres-foundation`; Auto Deploy OFF; Free Oregon; URL `https://vk-to-telegram-test.onrender.com`; healthCheckPath не задан; последний live deploy использует старый commit `8a7f9a7c734a31d4955f9a4907691acca8656430`, не актуальный feature HEAD.
- Последние доступные Render error logs пусты. Запрос Render URL через web fetch недоступен, поэтому HTTP readiness не подтверждена. Состояние env vars (включая наличие DATABASE_URL) намеренно не раскрывалось/не проверялось.
- В `database.py` подключение PostgreSQL опционально и не выполняется при импорте; `team_events.py` открывает соединение при работе incoming-event claim. Перед staging deploy необходимо отдельно подтвердить наличие правильного staging `DATABASE_URL`, наличие миграций 001/002 в staging Aiven и отсутствие production credentials в test service.
- Deploy не запускался, env vars не менялись, migrations не запускались, Render Start Command не менялся. Следующий шаг — подготовить staging-only deploy checklist и затем отдельным явным подтверждением запустить deploy конкретного feature commit.


## Дополнение — PR #61 merged (19.11.2026)

- PR [#61 — Harden incoming Telegram/VK event sending state](https://github.com/KiraFox777/vk-to-telegram/pull/61) уже слит в `feature/postgres-foundation`.
- Merge commit: [49949bff9d21e035634055465d4f9286a22ec2c5](https://github.com/KiraFox777/vk-to-telegram/commit/49949bff9d21e035634055465d4f9286a22ec2c5).
- CI run [#44437623040](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44437623040), workflow #638 — Success.
- PR #61 усилил переходы `processing → sending → done/unknown`, heartbeat lease и проверки владения claim перед Telegram/VK отправкой и VK photo upload. Неопределённый исход фиксируется как `unknown`, автоматической повторной отправки нет.
- Независимое ревью не выявило blocking correctness issues. Review COMMENT опубликован; формальный APPROVE GitHub запретил, так как ревью выполнялось от имени автора PR.
- Ограничение: Telegram/VK не принимают DB claim token, поэтому узкое окно гонки между последней проверкой владения и внешним сетевым вызовом остаётся; exactly-once не гарантируется.
- Известная задача перед staging Flask integration: VK test stub не принимает новый keyword `claim_check`. Требуется узко поправить только test harness/mocks, затем запустить тесты с внешними API заглушками.
- PR [#35](https://github.com/KiraFox777/vk-to-telegram/pull/35) остаётся OPEN/DRAFT, base `main`, mergeable=false. Его head теперь включает merge commit PR #61. Не сливать PR #35.
- Следующая задача: Codex task на совместимость staging VK stub с `claim_check`, отдельный PR в `feature/postgres-foundation`, независимое ревью и CI.
- Подробная передача: [SESSION_HANDOFF_2026-11-19_PR61_MERGED.md](SESSION_HANDOFF_2026-11-19_PR61_MERGED.md).
- После завершения этого узкого этапа вернуться к основной цели — полноценному потоку Avito/Cian/Youla, фотографиям, дедупликации и надёжной доставке в Telegram/VK. Не запускать реальные Avito tests без предупреждения об отключении VPN и подтверждения пользователя.

- Подготовлено отдельное задание Codex: [004-staging-vk-claim-check-test-harness.md](../agent-tasks/inbox/004-staging-vk-claim-check-test-harness.md). Оно фиксирует узкий scope, тесты и запреты; исполнение ещё не начиналось.
