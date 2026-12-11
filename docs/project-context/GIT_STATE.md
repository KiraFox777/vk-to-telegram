## Актуальная контрольная точка KiraF — 2026-12-11 (единый handoff для следующей сессии)

> **Этот блок — источник актуального состояния для новых чатов.** Исторические записи ниже сохранены намеренно, но даты/ветки/SHA из них не описывают текущее состояние, если расходятся с этим блоком и фактическим GitHub.

### Где находится работа сейчас

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Авторитетная стабильная ветка: `main`, HEAD `271b4f3574d385ac5ca120f55f72794f7716cb3e`. Это текущий baseline, а не ветка, в которой сейчас ведётся интеграционная разработка.
- Основная рабочая интеграционная ветка этой сессии: `fix/telegram-legacy-callback-idempotency`.
- Её единственный cumulative integration PR: [#245](https://github.com/KiraFox777/vk-to-telegram/pull/245), base `main`, Draft, Open, **не слит**. Последний code-validation SHA до документационной синхронизации: `0185001f5dd60c92271f94679488069bf54e8d19`. После docs-only commits точный текущий HEAD всегда брать из PR #245, не из статического handoff. В PR API отражено 511 commits; compare ранее показывал 500+ commits ahead / 0 behind / 123 changed files. Это большой интеграционный diff, а не кандидат на слепой merge.
- PR #245 собирает PostgreSQL foundation и cumulative stack Cian/Worker, catalog/VK outbox и webhook idempotency. Он не означает, что код уже находится в `main`, развернут на Render или принят staging/production.
- `feature/postgres-foundation` — более ранняя долгоживущая foundation/staging ветка, от которой развивалась значительная часть stack. Её нельзя путать с текущей интеграционной веткой PR #245 и с `main`.
- [PR #211](https://github.com/KiraFox777/vk-to-telegram/pull/211), branch `docs/current-ops-checkpoint-2026-12-10`, — отдельный старый Draft docs-only PR в `main`; он не входит в PR #245. Его документы могут быть исторически полезны, но не являются текущей рабочей веткой и не должны перезаписывать более свежую handoff-информацию из PR #245.

### Карта активных веток и PR — назначение

| PR / ветка | Назначение | Состояние / отношение к #245 |
|---|---|---|
| #245 `fix/telegram-legacy-callback-idempotency` | Главная cumulative integration ветка: объединённая проверка PostgreSQL foundation, Worker, catalog/VK outbox, migrations/preflight, webhook/callback reliability | Draft, Open, не слит; текущая рабочая ветка |
| #208 `fix/cian-cdp-navigation-polling` | Ограниченное ожидание навигации Cian и устойчивое polling readiness | В ancestry #245 |
| #209 `diagnostics/cian-blank-page-poll-snapshots` | Диагностика blank-page/ServicePipe, фиксация реального main-document response, удаление доказанно проблемного глобального заголовка | В ancestry #245 |
| #210 `fix/worker-lease-retry-cian-stability` | Worker lease heartbeat retry/backoff, lost-claim recovery и Cian integration follow-up | В ancestry #245 |
| #215–#222 | Каталог/VK outbox: partial unique conflict, draft/source lease fencing, attempt accounting, sending heartbeat, exhausted recovery, атомарная финализация, Telegram notice acknowledgement | Кумулятивная цепочка в ancestry #245 |
| #225 `feat/catalog-vk-durable-notifications` | Durable Telegram owner-notification outbox для VK/catalog событий | В ancestry #245 |
| #229–#236 | Staging driver warmup; read-only migration preflight; FK/column prerequisite checks; корректировка lock order для catalog enqueue/finalization | Кумулятивная цепочка в ancestry #245; #233 закрыт как superseded, используемый successor — #234 |
| #237–#244 | Webhook/event reliability: quarantine старых sending без claim token; chat-scoped Telegram event key; NULL lease recovery; retry при enqueue uncertainty и synchronous pre-send failures; durable VK wall-post/message-event и Telegram callback idempotency | Кумулятивная цепочка в ancestry #245 |
| #211 `docs/current-ops-checkpoint-2026-12-10` | Отдельная документационная синхронизация | Draft, не входит в #245 |
| #205 `test/add-object-atomic-enqueue-recovery` | Add Object VK outbox atomicity/recovery | Отдельный открытый PR; критические части перенесены в #245, ветка целиком не влита |
| #204 `fix/catalog-vk-outbox-send-retry-limit` | Отдельная проверка/документация retry accounting VK outbox | Отдельный открытый PR; не считать автоматически частью #245 |
| #208–#244 — отдельные PR/ветки, а не самостоятельные production releases | Каждая ветка решает узкий этап; cumulative integration проверяется только на точном HEAD #245 | Не merge-ить по отдельности без проверки актуального ancestry/base/head |

### Что уже сделано в cumulative stack

- PostgreSQL team queue / durable incoming events: lease fencing, idempotent enqueue, восстановление после потерянного HTTP claim response, retryable pre-send failure, разделение active-processing duplicate и terminal/sending duplicate.
- Webhook idempotency: публичные VK wall posts, private VK message events и legacy Telegram callbacks защищены durable claims; неопределённый внешний исход переводится в `unknown`, а не автоматически повторяется.
- Catalog/VK outbox: fencing владельца/lease, корректный attempt accounting, heartbeat длительных отправок, транзакционная финализация outbox + source listing + persistent draft, восстановление expired processing/sending и безопасная обработка notification outbox.
- Повторная VK публикация: в пределах 24 часов допускается edit только при неизменном числе текстовых частей и успешной подготовке фотографий; неоднозначный edit не запускает новую публикацию; после 24 часов создаётся новая публикация. При неизвестном предыдущем состоянии — fail closed.
- Staging migrations: read-only preflight проверяет prerequisites/FK/columns; migration workflow manual-only, требует точную typed confirmation и проверку staging Aiven target. Миграции не запускаются автоматически по push.
- Cian/Worker: bounded navigation/readiness polling, сохранение настоящего main-document HTTP response после ручного refresh, удаление глобального `Upgrade-Insecure-Requests`, ограниченное восстановление Worker lease heartbeat при transient network/5xx и backoff внешнего claim loop.
- Диагностика Telegram webhook: исправлена очистка Bot API URL/token/control characters в `last_error_message`; добавлен regression test на ранее найденный переэкранированный regex.
- Основные тесты и mock/unit coverage добавлены к каждому этапу. Это не доказывает runtime acceptance на реальной staging инфраструктуре.

### Последняя проверка CI

- На code-validation commit `3b77cd29cfdf1cb05a85ffef816a4c1a6b47ade7`: **745 passed, 10 skipped, 38 subtests passed; py_compile passed** (run [48773740855](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48773740855)).
- Текущий на тот момент HEAD `0185001f5dd60c92271f94679488069bf54e8d19` получил успешные push/PR workflow runs [48773957873](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48773957873), [48773965665](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48773965665), [48773969809](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48773969809). Push run подтвердил 745 passed, 10 skipped, 38 subtests passed; py_compile step success.
- 10 skipped включают opt-in PostgreSQL acceptance tests, которые создают/удаляют изолированную схему в staging DB; в этой работе они не запускались без отдельного разрешения.
- CI — автоматическая проверка кода, не доказательство staging/production readiness.

### Что делает текущий инженерный проход

Работа ведётся как cumulative reliability/release-readiness review, не как серия несвязанных маленьких PR:
1. Проверять весь интегрированный путь webhook → durable event/job → Worker lease → parser/Telegram → catalog/VK outbox/notification.
2. Искать расхождения между отдельными PR и конечным cumulative diff #245: транзакционные границы, owner/lease fencing, повторные события, uncertain external outcomes, миграционные prerequisites, main-only workflows.
3. Исправлять найденные дефекты прямо в существующей ветке #245, добавлять регрессионные тесты, запускать CI и синхронизировать существующую документацию.
4. После кода — закрывать runtime blockers только read-only проверками и готовить rollout/rollback checklist. Не объявлять готовность по одному зелёному CI.

### Текущие release blockers / неизвестные факты

1. Полный 123-file cumulative diff #245 требует line-level review и сверки ancestry, duplicate/superseded PR, main-only workflow/bootstrap и runtime paths.
2. Не доказано, что staging webhook-owner и Frankfurt Worker API используют одну и ту же staging Aiven database. Значения DATABASE_URL/секретов не читались.
3. Staging Aiven migrations 001–009 ранее подтверждены в ledger; migration 010 добавлена позднее в PR #245 и остаётся unapplied. Сначала read-only preflight, затем отдельное разрешение перед apply.
4. В Render workspace не обнаружен отдельный background Worker/Workflow; parser Worker локальный из-за Chrome/CDP и ручной CAPTCHA. Нужен изолированный staging Worker, но не запускать его до проверки DB identity, очереди и CDP profile.
5. Cian Worker config ожидает CDP port 9224, но прежняя browser audit связывала 9224 с primary profile и 9231 с тестовым. Текущий mapping port ↔ user-data-dir не подтверждён.
6. Ранее были PostgreSQL pool/connectivity timeouts и HTTP 503; первопричина Aiven connectivity не установлена. Нельзя запускать Worker против неподтверждённой очереди.
7. Второй staging Telegram bot создан, но текущая webhook/secret/DB wiring и полный E2E readiness не подтверждены.
8. Полный staging E2E Avito/Cian/Youla → Telegram, catalog/draft/notification и restart recovery ещё требует контролируемого отдельного окна. CAPTCHA только вручную.

### Что запрещено без отдельного явного разрешения

Не merge-ить PR; не deploy/restart; не менять Render env/webhooks/infra; не применять миграции; не писать в реальные DB/queue; не запускать staging Worker на живой очереди; не отправлять реальные Telegram сообщения и не публиковать VK; не выполнять listing actions; не обходить CAPTCHA; не читать/раскрывать секреты. Не изменять локальные пользовательские worktrees, stash или защищённые Chrome profiles.

### Как следующему чату продолжать

1. Сначала прочитать этот блок в `docs/project-context/README.md`, затем [GIT_STATE.md](GIT_STATE.md), [RISKS_AND_TODO.md](RISKS_AND_TODO.md), [ARCHITECTURE.md](ARCHITECTURE.md), [CATALOG_VK_ROLLOUT_CHECKLIST.md](CATALOG_VK_ROLLOUT_CHECKLIST.md), [CHANGELOG.md](CHANGELOG.md), [TELEGRAM_DELIVERY_RELIABILITY.md](TELEGRAM_DELIVERY_RELIABILITY.md).
2. Проверить GitHub PR #245: текущие head SHA, base/head, CI и changed files. Не считать SHA из handoff текущим без проверки.
3. Продолжать в `fix/telegram-legacy-callback-idempotency` и обновлять PR #245; не создавать дублирующий integration PR и не начинать работу с `main`/устаревшей feature ветки.
4. Выбрать следующий крупный незакрытый correctness/release blocker и продолжить без повторного аудита уже подтверждённых участков.
5. Оставить PR Draft и не выполнять запрещённые live операции.

---

# Текущее состояние GitHub — 2026-12-04 (после PR #187)

- Интеграционная ветка: `feature/postgres-foundation`.
- Последний функциональный merge: PR [#187](https://github.com/KiraFox777/vk-to-telegram/pull/187), commit `4bc6fbd22884eb4ef5440df6bbec6eb9e99680e0`.
- PR #187 исправляет извлечение Avito meta price независимо от порядка HTML-атрибутов; все 3 pre-merge CI checks прошли.
- PR #185 исправляет Unicode decoding JSON fallback; все 3 pre-merge CI checks прошли.
- PR #183, #180 и #177 — предыдущие Avito этапы; PR #184 и #186 — документационные синхронизации.
- Post-merge CI PR #187 выполняется отдельно; runtime/E2E не запускался.
- PR #124 остаётся отдельным promotion PR в `main`; этот документ не означает согласие на его merge.
- Локальная Windows-копия, stash, backups, Render, DB, Worker, production и внешние интеграции не менялись.

---

# Текущее состояние GitHub — 2026-12-04 (дополнение после PR #185)

- Интеграционная ветка: `feature/postgres-foundation`.
- Последний функциональный merge: PR [#185](https://github.com/KiraFox777/vk-to-telegram/pull/185), commit `460c1cbed373d39b01441cb536b789ebcff4ab12`.
- PR #185 исправляет Unicode decoding в Avito JSON fallbacks; pre-merge CI: 3 checks success. Post-merge checks выполняются отдельно.
- PR #184 (документационная синхронизация) также merged, commit `e4897660fd7a983d97852e7b7894ff64a850f2a7`.
- Предыдущие Avito этапы: PR #177, #180 и #183 merged; детали в `AVITO_CIAN.md` и `CHANGELOG.md`.
- PR #124 — отдельный promotion PR в `main`; этот документ не означает согласие на его merge.
- Локальная Windows-копия, stash, backups, Render, DB, Worker, production и внешние интеграции не менялись.

---

# Текущее состояние GitHub — 2026-12-04

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Интеграционная ветка: `feature/postgres-foundation`.
- HEAD после merge PR #183: `7da81cf4da57128a9abb2b94d2ebffe6b6e95d4e`.
- PR #177, #180 и #183 объединены в интеграционную ветку; последний merge — Avito synthetic HTML fixtures.
- PR #124 по-прежнему открыт как отдельный кандидат интеграции `feature/postgres-foundation` в `main`. Его нельзя автоматически считать одобренным к merge: это отдельное продвижение staging foundation в main.
- PR #172/#173 относятся к Add Object Stage 3 и остаются отдельной последовательностью работ; не менять их базу/порядок без отдельной проверки.
- GitHub-изменения не обновляют автоматически локальную Windows-копию. Перед локальным переключением проверить `git status --short --branch`, сделать fetch и сохранить все пользовательские изменения/stash.
- Никаких локальных веток, stash, backups или файлов пользователя в рамках этих GitHub операций не удалялось и не изменялось.
- Render deploy, env, DB, Telegram/VK integrations, Worker и production не изменялись.

---

# Git: главная ветка, локальная папка и порядок изменений

Дата актуализации: **2026-11-12**.

## Репозиторий и источник истины

- GitHub: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Главная ветка: **main**.
- PR #31 завершился merge commit `7d41641`; затем в main добавлены desktop/local-server изменения. Текущий HEAD main: `7482585ecebcf901d05e243ee283d887b2756bcd`.
- Последние значимые PR: [#30 — Integrate shared Avito and Cian local worker](https://github.com/KiraFox777/vk-to-telegram/pull/30) и [#31 — Fix Cian studio room detection](https://github.com/KiraFox777/vk-to-telegram/pull/31); оба merged.
- Интеграционный commit: [59df5d5](https://github.com/KiraFox777/vk-to-telegram/commit/59df5d564c122fd878674dd1c1fbad315cc9bc07). Последний фикс студии: [7d41641](https://github.com/KiraFox777/vk-to-telegram/commit/7d41641b0d2ee5be3395bf6fe08b6271dbb386f6).
- Render был вручную развёрнут на более раннем commit `59df5d5` (LIVE по последней подтверждённой записи). После commit `7482585` новый deploy не выполнялся.

**Правило:** код, который должен стать новой рабочей версией проекта, в конечном счёте должен попасть в GitHub main. Не считать старую локальную ветку источником истины, если она расходится с origin/main.

## Актуальное состояние после переноса desktop-инфраструктуры (2026-11-12)

- После завершения локальной миграции GitHub `main` и локальный `main` были синхронизированы на кодовом commit `7482585ecebcf901d05e243ee283d887b2756bcd`.
- Затем эта документация была обновлена напрямую через GitHub отдельными commits. Локальный clone пользователя ещё не получил эти документационные commits и перед следующей разработкой должен быть fast-forward обновлён.
- Локальная папка: `D:\БОТ\GITgabClone\vk-to-telegram-main`.
- Последняя проверка пользователя: `git status -sb` → `## main...origin/main` (чисто, без ahead/behind).
- Два коммита, отправленные в рамках переноса:
  - `cd01c39` — `Add desktop panel and local worker server`;
  - следующий коммит — `Add local server start and stop scripts`.
- Push сначала получил HTTP 408, но повторный `git push origin main` завершился успешно и обновил remote с `9d28e44` до `7482585`.
- Старый каталог `D:\БОТ\GITgabClone\vk-to-telegram` — резервная копия; новые изменения в нём не делать. Не удалять и не синхронизировать его автоматически.
- Перед каждой новой задачей всё равно выполнять `git status -sb` и проверять, что рабочая папка — именно новая.

## Основной локальный каталог

Подтверждённый актуальный Windows-путь:

D:\БОТ\GITgabClone\vk-to-telegram-main

Это основная локальная clone/workspace, ветка `main`. На момент последней локальной проверки (до прямого обновления документации в GitHub) она была синхронизирована на `7482585` и имела чистое рабочее дерево. Перед следующей работой синхронизировать с текущим `origin/main`.

Прежняя папка:

D:\БОТ\GITgabClone\vk-to-telegram

Оставлена резервной копией. Не использовать её для новых изменений, не удалять и не перезаписывать без отдельной инвентаризации и согласия.

Перед работой в PowerShell:

```powershell
Set-Location "D:\БОТ\GITgabClone\vk-to-telegram-main"
git status -sb
git branch --show-current
git fetch origin
git status -sb
git log -1 --oneline
```

Для новой задачи создавать отдельную feature-ветку от актуального `origin/main`. Не делать разработку прямо в `main`. Сначала проверить чистоту рабочей копии. Не делать reset/clean и не терять локальные правки ради синхронизации.

## Куда вносить следующие изменения

**Правильная схема разработки:**

1. Начать с актуального origin/main.
2. Убедиться, что локальные изменения сохранены и рабочая копия не содержит чужих незакоммиченных файлов.
3. Создать отдельную feature-ветку от актуального origin/main, например feature/cian-room-type-fix.
4. Изменять нужные файлы в локальной папке D:\БОТ\GITgabClone\vk-to-telegram.
5. Запустить узкие тесты, затем дополнительные тесты по затронутым компонентам.
6. Просмотреть git diff и git diff --check; добавить только конкретные файлы, не делать git add . автоматически.
7. Commit и push feature-ветки.
8. Открыть PR из feature-ветки в main.
9. После CI и review влить PR в main.
10. Отдельно выполнить/проверить Render deploy из актуального main.

Не вести новые рабочие изменения непосредственно в main и не продолжать вслепую в старой avito-worker-main. Если эта ветка содержит полезные локальные правки, их нужно сначала сравнить с main и переносить выборочно, а не сливать всю ветку без анализа.

## Приоритетный и удобный метод точечных исправлений: GitHub → локальная папка

Этот порядок подтверждён на исправлении Cian studio detection (PR #31) и является предпочтительным для похожих багфиксов, особенно когда локальная ветка содержит независимые пользовательские изменения.

### Этап A. Исправление через GitHub

1. Уточнить симптом и получить воспроизводимый пример (URL/входные данные/фактический и ожидаемый результат).
2. Проверить актуальный GitHub `main` и создать отдельную feature-ветку **от свежего main**, не от старой локальной ветки.
3. Найти минимальное место ошибки; внести узкий исправляющий diff. Не переписывать файл целиком без необходимости.
4. Добавить regression test, который воспроизводит исходную ошибку и проверяет ожидаемое поведение. По возможности учесть соседний сценарий, чтобы не сломать существующую логику.
5. Запустить относящиеся тесты и CI; просмотреть diff. Не считать фикс готовым только потому, что код выглядит правильно.
6. Открыть PR в `main`. Проверить changed files, diff, CI и mergeability.
7. После явного согласования влить PR в `main`. Зафиксировать merge commit/SHA. **Сам merge не означает, что локальная папка или Render обновились.**

### Этап B. Выборочный перенос из GitHub main в локальную рабочую папку

1. До любых действий в локальной папке проверить `git status -sb` и текущую ветку. Не предполагать, что это `main`; в нашем рабочем каталоге использовалась `avito-worker-main`.
2. Если есть незакоммиченные изменения или untracked-файлы, не делать `pull`, merge веток или массовую синхронизацию. Сначала определить, какие файлы принадлежат текущей работе.
3. Выполнить `git fetch origin main`. Это обновляет remote-tracking ref, но не переключает ветку и не перезаписывает рабочие файлы.
4. Проверить, изменён ли целевой локальный файл по `git status --short -- <file>`. Если он чистый, сравнить его с `origin/main:<file>`; если изменён — сначала изучить и сохранить пользовательскую версию, не перезаписывать её автоматически.
5. Получить точную версию нужного файла из `origin/main` во временный файл. Для Windows PowerShell и кириллицы использовать прямой вывод Git через CMD, чтобы избежать перекодировки:
   ```powershell
   cmd /c "git show origin/main:<path> > %TEMP%\\<filename>"
   ```
6. Сравнить локальный файл с временной копией через `git diff --no-index`. Убедиться, что diff содержит ожидаемый фикс, а не посторонние изменения/повреждение кодировки.
7. Перед заменой сделать резервную копию целевого локального файла. Затем скопировать только этот проверенный файл. Не переносить весь `main` поверх рабочей папки.
8. Запустить локальные regression tests и относящиеся тесты. Затем выполнить реальный E2E тест только если он отдельно разрешён и безопасен.
9. Проверить итоговый `git status` и diff. Не коммитить и не отправлять локальную ветку автоматически: GitHub main уже содержит фикс, а локальная папка может иметь другую историю и независимые изменения.

### Этап C. Render — отдельно

Render deploy не является частью переноса локального файла. Сначала определить, менялся ли код, который действительно исполняется на Render. Для локального-only парсера Cian deploy не нужен. Если изменён Render-side код, отдельно проверить настройки auto-deploy и получить явное разрешение перед deploy.

### Подтверждённый пример: исправление студии в Cian

- PR [#31](https://github.com/KiraFox777/vk-to-telegram/pull/31) создан от свежего `main`, изменил `cian_parser.py` и `tests/test_cian_parser.py`.
- Логика: заголовок конкретного объявления (`og:title`, `twitter:title`, затем `<title>`) имеет приоритет для распознавания студии; `ё` нормализуется в `е`; при обнаружении студии устанавливается `rooms = "Студия"`; старый поиск числового количества комнат остаётся fallback.
- Regression test проверяет, что в заголовке объявления указана студия, а посторонний текст страницы содержит «1-комнатная квартира» — посторонний текст не должен переопределить тип объявления.
- PR CI: workflow `Python tests` — success; `Run tests` и `Compile worker modules` — success.
- PR #31 влит в main; merge commit: `7d41641b0d2ee5be3395bf6fe08b6271dbb386f6`.
- Локальная ветка пользователя оставалась `avito-worker-main` с множеством независимых изменённых и untracked-файлов. Вместо pull/merge выполнен fetch, проверено состояние только `cian_parser.py`, сделана резервная копия `cian_parser.py.bak-before-studio-fix`, затем перенесён только этот файл.
- Локальный тест: `python -m pytest tests\\test_cian_parser.py -q` — **4 passed**; одно предупреждение AnyIO/pytest о deprecated `CallSpec2` не является ошибкой.
- Реальная повторная обработка объявления [336109256](https://penza.cian.ru/rent/flat/336109256/) в Telegram подтвердила правильный заголовок и поле `🏠 Студия`; цена 14 000 ₽, площадь 28 м², этаж 1/16 и остальные показанные поля присутствовали. Бот сообщил, что объявление уже находится в VK database и повторный черновик не создан.
- Render не менялся и для этого локального парсерного фикса не требовался.

## Render

- Render service: vk-to-telegram-1.
- URL: https://vk-to-telegram-1.onrender.com.
- Dashboard: https://dashboard.render.com/web/srv-d90ja4btqb8s73ft58a0.
- Service ID: srv-d90ja4btqb8s73ft58a0.
- Deploy после PR #30: commit 59df5d5, статус LIVE.
- На момент последнего deploy auto-deploy был выключен; deploy инициировался вручную. Перед будущим релизом проверить актуальную настройку.

## Что изменил PR #30

Состав файлов PR: .github/workflows/tests.yml, .gitignore, app.py, avito_parser.py, avito_parser_playwright.py, avito_queue.py, avito_worker.py, cian_parser.py, start_worker.bat, stop_worker.bat, тесты worker/queue/Cian/VK и worker_config.py.

PR перенёс shared Avito/Cian worker в main, убрал прямой Cian parsing из Render webhook и подключил Cian к общей очереди. Также добавлены защищённые переходы очереди, поля объявления для VK workflows и CI.

## Не смешивать

- GitHub main — целевая и авторитетная ветка.
- Локальный clone — рабочая копия, которая может отставать или содержать незакоммиченные правки.
- Feature branch — место для новой задачи до PR.
- Render — развёрнутая версия; после merge она не обязательно меняется автоматически.
- Старые handoff и backup-каталоги — история, не источник актуального кода.

## Защитные правила

Не выполнять без отдельного разрешения:
- git reset --hard, git clean, force push;
- удаление веток/worktrees/backups/untracked-файлов;
- массовый git add . / git add -A;
- commit, push, PR, merge и deploy (это отдельные действия).

Перед каждым изменением получать свежий status и изучать конкретный diff. Секреты из .env не выводить и не включать в документацию.


## Контрольная точка 2026-11-30 — подготовка второго Telegram-бота

- GitHub main: 729f5bde17b8d27520ee93a96ae25085d60df04d (merge PR #116).
- Render production vk-to-telegram-1: branch main, Auto Deploy OFF; не менять.
- Render staging vk-to-telegram-test: branch feature/postgres-foundation, Auto Deploy OFF; live deploy d06ef5e822c1b8a4b915c64fde4c42b93812cd17 от 2026-11-19.
- feature/postgres-foundation сравнение с main: 0 ahead / 162 behind. Уникальных коммитов в feature относительно main нет, однако branch используется открытым PR #98 как base; не перемещать ref до отдельной проверки PR diff и согласования способа сохранить его уникальный Cian runtime report.
- PR #79 направлен в отдельную ветку test/staging-main-integration-20261119, не в Render target branch; не считать его обновлением текущего staging service.
- Секреты и значения env не читались. Render DATABASE_URL target и текущий TG_BOT_TOKEN test service не подтверждены.


## Контрольная точка 2026-11-30 — staging branch synced

- main HEAD: c59103320f330ba09644adf0095a30b4a0d571b0 (после PR #118).
- feature/postgres-foundation HEAD: 2f83177f9328c0c35cf3aa9a585e15a11ce4f434 (merge PR #119).
- Сравнение main → feature: ahead 1 / behind 0, changed files 0; дерево исходников совпадает. Дополнительный commit в feature — merge commit для сохранения истории.
- Render vk-to-telegram-test отслеживает feature/postgres-foundation, Auto Deploy OFF; live deploy всё ещё d06ef5e822c1b8a4b915c64fde4c42b93812cd17 от 19.11.2026.
- Render deploy не запускался; service settings/env, Aiven, Telegram token/webhook не менялись.
- PR #98, #64, #63, #62, #60, #59 и #58, у которых feature/postgres-foundation является base, оставлены открытыми. Часть теперь mergeable=false; не закрывать/не сливать без сохранения и проверки уникального содержимого.
- Следующий стоп-гейт: Render DATABASE_URL target и наличие/отсутствие production Telegram credentials на staging service не подтверждены. До проверки не запускать deploy, webhook mutation, migrations, Worker или реальные парсеры.
