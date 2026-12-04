# KiraF Staging — инвентаризация накопленных изменений

## Актуализация 2026-12-04 — сверка исторической инвентаризации

Этот inventory фиксирует рабочее дерево на 2026-12-01 и не должен читаться как описание текущей ветки без повторной сверки. Отмеченные здесь документы действительно содержат исторические статусы, которые позднее изменились.

В базовой ревизии `feature/postgres-foundation` (`b517c7ab6125019396d9981fff62f799af0d1ead`) текущий код уже содержит staging `DATABASE_URL` guard в `database.connect()` и terminalization исчерпавших попытки jobs в `team_jobs.claim_next_job()`. Это подтверждено чтением исходников и fake-driver/SQL-contract тестов. Поэтому прежние рекомендации о том, что эти два изменения ещё не внесены, относятся только к снимку на дату исходного отчёта.

`STAGING_DATABASE_URL_GUARD_2026-11-30.md` и `STAGING_E2E_BLOCKERS_REMEDIATION_2026-11-30.md` получили отдельные датированные уточнения. Исторические результаты тестов в них не переобъявляются результатами текущего прогона.

Текущий review Avito Worker import/logging safety — отдельная задача и отдельная ветка `review/avito-import-safety-20261204`; он не проверял Render, PostgreSQL, webhook, Chrome или внешние API. E2E readiness остаётся BLOCKED до отдельной разрешённой проверки инфраструктуры.

---


Дата: 2026-12-01  
Workspace: `D:\БОТ\GITgabClone\KiraF-Staging\vk-to-telegram-staging`  
Branch: `feature/postgres-foundation`  
HEAD: `fa2b05591b4e6c0bb0d5598a7cf120338798c7e4`

## Краткий вывод

Рабочее дерево содержит **15 изменённых tracked-файлов** и **7 untracked-файлов
до создания этого отчёта**. В Git index изменений не было. После создания
отчёта untracked-файлов станет 8. `.env.staging` не tracked, игнорируется
правилом `.gitignore:28` и в обычном `git status` не показывается. Его
содержимое не читалось.

Diff содержит несколько самостоятельных задач: fail-closed environment/DB
guard и изоляцию Avito profile; лимит повторных claims; ограничения VK Worker
delivery/auth; обязательный VK wall-post preview и confirmation; отдельные
исторические отчёты. Коммитов для этих изменений ещё нет, поэтому точная
авторская/коммитная атрибуция отсутствует; группировка ниже основана на
содержимом diff и истории запросов в этой рабочей сессии.

**Рекомендуется не коммитить весь worktree одним checkpoint.** Сначала
разделить код на логические наборы и отдельно пересмотреть устаревшие отчёты.
Никакие Git write-команды в ходе инвентаризации не выполнялись.

## Git-состояние

- `git status --short --untracked-files=all`: 15 tracked modifications, 7
  untracked entries до создания данного отчёта.
- `git diff --cached --name-status`: пусто; staged changes отсутствуют.
- `git diff --stat`: **15 files changed, 977 insertions(+), 97 deletions(-)**.
- HEAD совпадает с `origin/feature/postgres-foundation` на момент проверки.
- `.env.staging`: `git ls-files` не находит файл; `git check-ignore -v` указывает
  `.gitignore:28`; `git status --ignored --short -- .env.staging` выводит только
  `!! .env.staging`. Содержимое файла не открывалось.
- В status нет `.env`, токенов, секретных файлов или production-копии.
- Git index не менялся: выполнялись только read-only Git-команды. Новый отчёт —
  untracked-файл, он не staged.

## Tracked changes по логическим задачам

| Файл | Содержание diff | Задача / тестовое покрытие |
|---|---|---|
| `worker_config.py` | Известные Render service IDs, fail-closed resolver, strict staging `DATABASE_URL` allowlist, Avito profile resolver и staging path checks. | Environment/DB boundary и локальная изоляция. Покрывается `tests/test_worker_config.py`, `tests/test_database.py`, `tests/test_cian_chrome_launcher.py`. |
| `database.py` | Разрешает окружение до подключения; проверяет staging URL до драйвера; санитизирует ошибки psycopg. Production path остаётся без staging target validation, но с generic connection error. | DB guard. Покрывается `tests/test_database.py` и config tests; соединение с реальной БД не запускалось. |
| `.env.staging.example` | Добавлен URL-шаблон с `REPLACE_WITH_STAGING_USER/PASSWORD`, staging host/port/database и `sslmode=require`, плюс предупреждение не применять production DB. | Пример конфигурации для DB guard. Проверяется парсером шаблона в `tests/test_worker_config.py`. Это placeholder, не credentials. |
| `avito_parser_playwright.py` | Выбор Chrome profile передан в `resolve_avito_chrome_profile()` вместо неявного production path default. | Profile isolation. Проверяется `tests/test_worker_config.py` и source-contract тестом `tests/test_cian_chrome_launcher.py`; браузер не запускался. |
| `tests/test_worker_config.py` | Tests для Render IDs/conflicts, unknown environment, staging URL/SSL, placeholder consistency, production/staging Avito profile и fail-closed unknown. | DB/environment/profile regression coverage. |
| `tests/test_database.py` | Fake-driver tests на порядок guards, URL cases, credentials sanitization, production compatibility и process-control exceptions. | DB guard regression coverage; `psycopg.connect` подменён fake. |
| `tests/test_cian_chrome_launcher.py` | Source assertion обновлён под вызов Avito profile resolver. | Связывает parser entry point с новой profile policy. |
| `team_jobs.py` | `claim_next_job()` принимает `max_attempts`, переводит исчерпанные pending/expired-processing jobs в terminal `error`, исключает их из selection; `SKIP LOCKED` сохранён. | Retry/recovery limit. Использует существующие `attempts` и `error` поля; миграция в diff отсутствует. |
| `tests/test_team_jobs.py` | Проверяет attempts increment, expired lease retry ниже limit и terminalization при достижении limit. | Fake-cursor SQL contract; PostgreSQL concurrency не проверялась. |
| `app.py` | Default `WORKER_VK_ACTIONS_ENABLED` выключен при активной team queue, явное значение сохраняет opt-in, legacy default при выключенной queue сохранён. | Сокращает риск VK action в team mode. Покрывается `tests/test_worker_api.py`. |
| `tests/test_worker_api.py` | Тестирует новый VK action default/legacy/explicit opt-in. | Регрессия для `app.py`. |
| `team_worker_api.py` | `hmac.compare_digest` для worker secret; VK delivery требует распознанный production environment и разрешённый flag; policy-blocked delivery завершается terminal error. | VK Worker containment и shared-secret hardening. Зависит от resolver из `worker_config.py`. Покрывается `tests/test_team_worker_api.py` и `tests/test_team_delivery.py`. |
| `tests/test_team_worker_api.py` | Проверки missing/empty/mismatch/matching secrets и terminal handling заблокированной VK доставки. | API/auth regression coverage. |
| `tests/test_team_delivery.py` | VK API calls блокируются при staging/unknown/missing environment и выключенном flag; production delivery test фиксирует разрешённый path; существующие Telegram delivery tests сохранены. | Delivery policy regression coverage с monkeypatch; реальные API не вызываются. |
| `vk_workflow.py` | Preview обязателен; confirmation содержит одноразовый токен, привязанный к draft и content fingerprint; cancel/edit/preview/confirmation state checks защищены `_DRAFT_LOCK`; request выполняется вне lock; pending edit stale/missing paths очищаются/проверяются под lock и Telegram response отправляется вне lock. | Публичный VK wall-post workflow и lock hygiene. `publish_unknown` оставляет неопределённый исход без автоматического retry. Покрывается новым `tests/test_vk_workflow_confirmation.py` и `tests/test_vk_workflow_worker_fields.py` для полей draft. |

### Тестовые файлы, добавленные или изменённые

- `tests/test_database.py`
- `tests/test_team_jobs.py`
- `tests/test_team_delivery.py`
- `tests/test_team_worker_api.py`
- `tests/test_worker_api.py`
- `tests/test_worker_config.py`
- `tests/test_cian_chrome_launcher.py`
- `tests/test_vk_workflow_confirmation.py` — untracked, создан в рамках
  последовательных VK preview/confirmation и concurrency задач. Содержит
  confirmation token/fingerprint, повтор callback, edit-vs-confirm race,
  missing/stale pending edit, in-flight cancel/edit/replay и RequestException
  сценарии; внешние вызовы заменены mocks.

В изменённом наборе есть небольшое число SQL/source-text contract tests. Они
проверяют ожидаемые запросы/интеграцию на уровне unit tests, но не заменяют
реальное выполнение SQL в PostgreSQL.

## Untracked files и происхождение

Все семь файлов ниже уже были в status до создания этого inventory report.

| Файл | Тип / происхождение | Рекомендация |
|---|---|---|
| `docs/project-context/FINAL_STAGING_READINESS_AUDIT_2026-11-30.md` | Итоговый readiness/security audit, создан ранее; untracked. | Не включать вместе с remediation без сверки: часть findings уже изменена последующими diff. |
| `docs/project-context/STAGING_DATABASE_URL_GUARD_2026-11-30.md` | Отчёт о staging URL guard; исторический статус указан BLOCKED. | Устарел: утверждает, что `database.connect()` guard не установлен, хотя текущий tracked diff его добавляет. Пересмотреть/пометить superseded перед commit. |
| `docs/project-context/STAGING_E2E_BLOCKERS_REMEDIATION_2026-11-30.md` | Исторический отчёт о двух blockers; утверждает, что изменения кода были отклонены и исходники не изменены. | Устарел и противоречит текущим tracked diff по DB guard и retry limit. Не коммитить как актуальный итог без исправления. |
| `docs/project-context/STAGING_E2E_READINESS_AUDIT_2026-11-30.md` | Предыдущий staging audit с конфигурационными/E2E blockers. | Историческая точка состояния; содержит выводы о старом поведении. Не считать текущим readiness evidence. |
| `docs/project-context/STAGING_MANUAL_VERIFICATION_2026-11-30.md` | Последняя ручная проверка, обновлённая 2026-12-01, с concurrency test results и NOT READY verdict. | Наиболее актуальный отчёт по VK publication concurrency; остаётся untracked. Согласовать filename-date/title при будущем документальном checkpoint. |
| `docs/project-context/STAGING_WORKER_PREPARATION_AUDIT_2026-11-30.md` | Предварительный audit Worker staging setup; untracked. | Сохранить только как исторический материал либо пометить superseded. Не является подтверждением live Render config. |
| `tests/test_vk_workflow_confirmation.py` | Новые mock-based regression tests для preview/confirmation и concurrency. | Логически включать вместе с `vk_workflow.py`. |

Создаваемый этим заданием файл `docs/project-context/STAGING_CHANGESET_INVENTORY_2026-12-01.md`
также будет untracked; это deliverable данного inventory, не исходное изменение.

## Логические checkpoint-группы и зависимости

Рекомендуемый порядок будущих отдельных commits/checkpoints (только план;
никаких `git add`/commit здесь не выполнялось):

1. **Environment, DB guard и profile isolation**
   - `worker_config.py`, `database.py`, `.env.staging.example`,
     `avito_parser_playwright.py`
   - `tests/test_worker_config.py`, `tests/test_database.py`,
     `tests/test_cian_chrome_launcher.py`
   - Связанные потому, что `database.py` и parser используют resolvers из
     `worker_config.py`; template должен соответствовать DB allowlist.
2. **Ограничение повторной выдачи jobs**
   - `team_jobs.py`, `tests/test_team_jobs.py`
   - Отдельный независимый checkpoint. Используются имеющиеся schema columns и
     statuses; по текущему diff миграция не нужна. Fake tests не доказывают
     реальную PostgreSQL concurrency.
3. **VK team-delivery gate и worker auth**
   - `app.py`, `team_worker_api.py`
   - `tests/test_worker_api.py`, `tests/test_team_worker_api.py`,
     `tests/test_team_delivery.py`
   - Этот checkpoint зависит от явного environment resolver из группы 1, потому
     что VK delivery разрешена только при известном production environment.
4. **Preview-confirmation и draft concurrency**
   - `vk_workflow.py`, `tests/test_vk_workflow_confirmation.py`
   - Отдельный checkpoint с публикационным workflow. Wall post всё ещё не
     проверен на live VK; ручной отчёт отдельно отмечает оставшийся lock note
     вокруг post-response state assignments.
5. **Актуальные отчёты**
   - Выбрать и согласовать только актуальные документы; не включать все старые
     untracked reports автоматически.
   - `STAGING_CHANGESET_INVENTORY_2026-12-01.md` — отдельный deliverable.
     `STAGING_MANUAL_VERIFICATION_2026-11-30.md` может идти в актуальный
     documentation checkpoint после проверки filename и фактов.

Перед любым checkpoint следует проверить diff на смешение пользовательских
правок, согласовать что делать с устаревшими audit documents и отдельно
проверить полный staged diff. Ничего из этого не сделано в рамках текущей задачи.

## Риски смешивания и исключения из будущего commit

- Все tracked изменения пока находятся в одном unstaged diff, хотя относятся к
  как минимум четырём независимым кодовым задачам.
- Исторические отчёты противоречат текущему коду: они могут ошибочно утверждать,
  что DB guard/retry limit отсутствуют, VK private delivery не ограничена или
  публикация допускает `publish_now`.
- В `STAGING_MANUAL_VERIFICATION_2026-11-30.md` указано, что post-response
  assignments в `_publish_draft()` происходят вне lock; этот nuance следует
  сохранить при переносе выводов, не объявлять E2E ready.
- Реальный Render configuration, webhook, credentials, Aiven DB identity и
  live service state не подтверждались этим inventory.
- **Не включать** `.env.staging`, `.env`, secret/token файлы, ignored runtime
  data, production checkout или миграции без отдельной проверки. `.env.staging`
  в текущем tracked/untracked списках нет и Git игнорирует его.
- Не считать один общий commit безопасным только потому, что unit tests ранее
  проходили: PostgreSQL concurrency и внешние side effects не проверялись.

## Проверки и действия

- Выполнены только разрешённые read-only Git команды (`status`, `diff`,
  `log`, `ls-files`, `check-ignore`) и чтение staging исходников/тестов/docs.
- `.env.staging` не открывался; его presence/ignore/tracked status проверялись
  только средствами Git.
- Тесты, py_compile и live проверки в задаче инвентаризации не запускались.
  Предыдущий manual verification report фиксирует **284 passed, 33 subtests
  passed** для согласованного локального набора; это исторический результат, не
  повторно выполненный в этом inventory.
- Git index не менялся; commit/push/deploy не выполнялись.
