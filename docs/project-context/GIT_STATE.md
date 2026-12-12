# Git state — current source of truth

Актуальное состояние проекта и краткие блокеры находятся в [единый handoff](README.md#актуальная-контрольная-точка-kiraf--2026-12-12-единый-handoff-для-следующей-сессии). Этот документ владеет Git branch/PR картой и локальными workspace snapshots. Все SHA ниже датированы и должны перепроверяться перед действием.

## Live GitHub snapshot — 2026-12-12

- Repository: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- `main`: `cbd8ecb586e3ad266553f7039b67e68b952e8997` (merge commit PR #246).
- PR #245: Open / Draft / unmerged; base `main`; head `a062be4cf7db1d91e30d1b64a0fe33a82d720291`; 904 commits / 154 changed files. GitHub currently reports `mergeable=false` after `main` advanced through PR #246; ancestry/conflict state must be reconciled before considering integration. On this exact head, 3 `tests` checks succeeded, 3 `media-postgres` checks succeeded and 1 was skipped. The skipped job is not acceptance evidence.
- PR #246: Merged into `main` at merge commit `cbd8ecb586e3ad266553f7039b67e68b952e8997`; source head `53dc530be74847da964e63dc338bf4272e06c17f`; 5 documentation files. Two GitHub Actions `tests` checks succeeded on the exact source head.
- PR #247 (this follow-up): Open / Draft / unmerged; retargeted from the #246 branch to `main` after #246 merged. Base `main` at `cbd8ecb586e3ad266553f7039b67e68b952e8997`; source head before this documentation refresh `be4071b7caf6dccd756e949c3717d931bb37710c`; 5 documentation files. Two `tests` checks succeeded on that previous exact head; new CI is required after this refresh.
- PR #211: Open / Draft / unmerged / not mergeable; base SHA `271b4f3574d385ac5ca120f55f72794f7716cb3e`; head `7948d88cf708a96cdc332b58929163e64b76a588`; changes `README.md` and `docs/project-context/RISKS_AND_TODO.md`. Its two tests checks succeeded on that head, but its docs are stale relative to current main and it must be rebased/reconciled before consideration.
- PR #244 is an intermediate stacked PR in the #245 ancestry: base `fix/vk-message-event-durable-idempotency` at `0dd6522ec345ea6b2bab143d318cc09c3036a6dc`, head branch `fix/telegram-legacy-callback-idempotency` at `a062be4cf7db1d91e30d1b64a0fe33a82d720291`; Open / Draft / unmerged. Do not treat it as an independent main promotion.
- Do not infer runtime, staging, deployment, migration, or production acceptance from PR state or CI.

## User-reported Windows workspace snapshot — 2026-12-12

Path: `D:\БОТ\GITgabClone\vk-to-telegram-main`.

- Branch: `safety/cian-local-preservation`; last previously reported HEAD: `118a0f0783b0303c9b16ab6eb65300532bbb78b8`.
- Modified: `cian_parser.py`, `tests/test_cian_parser.py`.
- Untracked: `cian_parser.py.backup_before_access_validation`, `start_cian_chrome.bat`, `start_cian_chrome_pr99_test.bat`.
- `git diff --stat`: 47 insertions / 5 deletions across the two modified tracked files; staged diff empty.
- This is user-provided terminal output, not a live filesystem inspection. Preserve all five paths. No reset, clean, stash, checkout, branch switch, pull, or file replacement is authorized by this snapshot.
- Earlier local branch listing showed local `main` at `57dbc6065f526b91a5cc0d97257be49e88ad0801`. A live GitHub compare against current `main` now reports 436 commits ahead / 0 behind; the earlier `behind 10` report referred to an older remote snapshot and is no longer current. Refresh local fetch/status before any future local operation.

## Safe Git handling

Use isolated GitHub branches/worktrees. Before any local Git action, request a fresh `git status --short --branch`, `git diff --stat`, and `git diff --cached --stat`; preserve modified and untracked files. Never infer a clean worktree from a prior session.

---

# Historical Git-state journal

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
