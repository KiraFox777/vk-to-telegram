# Git state — текущие правила и контрольная точка

> Текущие HEAD, число коммитов и changed files всегда проверяйте в live GitHub PR; не обновляйте их по памяти или старым отчётам.

## Текущая интеграционная работа

Проверка GitHub на **2026-12-17** — baseline tag created, apply-readiness preflight committed:

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Интеграционная ветка: `fix/telegram-legacy-callback-idempotency`.
- Главный PR: [#245](https://github.com/KiraFox777/vk-to-telegram/pull/245), base `main` (`cf7508847018916744ea89409cfa76b572419865`).
- Live PR state: **Open / Draft / not merged / mergeable=true**; base SHA `cf7508847018916744ea89409cfa76b572419865`.
- PR #245 HEAD: `575a9b66b06560756f85fd7de109a4ff9c95c48b`.
- Merge base (PR #245 head vs main): `cf7508847018916744ea89409cfa76b572419865` (current `main` HEAD; PR #245 is 0 behind).
- PR #245 ahead/behind main: **912 ahead / 0 behind**; 156 changed files, +39,741 / −1,807.
- PR #246: **Merged** — source HEAD `53dc530be74847da964e63dc338bf4272e06c17f`, merge commit `cbd8ecb586e3ad266553f7039b67e68b952e8997`.
- PR #247: **Merged** — source HEAD `d268091b93122c91536d29602b6eb3a19a4fe80e`, merge commit `cf7508847018916744ea89409cfa76b572419865` (текущий `main` HEAD).
- PR #244: промежуточный stacked PR в ancestry #245 — base `fix/vk-message-event-durable-idempotency`, head `fix/telegram-legacy-callback-idempotency`.
- PR #211: Open / Draft / unmerged / mergeable=false, base `main`, 2 files, 9 commits — старый docs PR.
- PR #204 / #205: Open, не Draft, не merged, base `feature/postgres-foundation` — требуют отдельной проверки уникального diff.
- PR #248: [docs/fast-bootstrap-rules](https://github.com/KiraFox777/vk-to-telegram/pull/248) — docs-only FAST/FULL modes, Open / Draft / unmerged, base `main`. PR #248 остаётся отдельным открытым Draft PR (#248), не слитым в main. Его отношение к интеграции PR #245 отдельно не определено; не считать его superseded без отдельного решения владельца.
- **Baseline tag:** `kiraf-development-baseline-2026-12-17` → `57dbc6065f526b91a5cc0d97257be49e88ad0801` (исторический `main` commit, не текущий HEAD).

### CI на точном PR #245 HEAD (`575a9b66b06560756f85fd7de109a4ff9c95c48b`)

- Run `49959673258`: Python tests **success**, `media-postgres` **success** (pull_request trigger)
- Run `49959673138`: Media migration PostgreSQL integration **success** (pull_request trigger)
- Run `49959663826`: Python tests **success** (push trigger)
- Это CI именно на PR #245 HEAD; не переносить результат на другой SHA и не объявлять staging/production acceptance

---

## CI evidence по историческому PR #245 HEAD (`13ddfce06961b1f36a04ae8caf3ffdfc08fb6834`)

- Run `49110601713`: Python tests **1034 passed, 11 skipped, 38 subtests passed**, `py_compile` success
- Run `49110601712`: Media migration PostgreSQL integration **2 passed**
- Это CI именно на историческом PR #245 HEAD; не переносить результат на другой SHA и не объявлять staging/production acceptance

---

## Пользовательский локальный snapshot (2026-12-17 — post baseline tag)

> Это terminal snapshot пользовательской рабочей копии, не независимая live-инспекция из внешней среды.

- Path: `D:\БОТ\GITgabClone\vk-to-telegram-pr245`
- Branch: `fix/telegram-legacy-callback-idempotency`
- HEAD: `575a9b66b06560756f85fd7de109a4ff9c95c48b` (PR #245 tip + apply-readiness preflight commit)
- `git status --short --branch`: `## fix/telegram-legacy-callback-idempotency...origin/fix/telegram-legacy-callback-idempotency`
- Staged diff: **пуст**
- Unstaged diff: **5 canonical docs changed** (documentation synchronization only; previous 1008/177 stat is stale and its origin in the current snapshot is unconfirmed; it does not describe the current local diff)

### Modified (committed in PR #245 — apply-readiness preflight, 2026-12-17)

| Файл | Описание изменений |
|---|---|
| `.github/workflows/staging-postgres-migrate.yml` | Apply-readiness preflight step before migrate |
| `scripts/preflight_staging_migrations_readonly.py` | `--mode apply-readiness` implementation |
| `tests/test_staging_migration_preflight.py` | 22 regression tests for apply-readiness |
| `docs/project-context/CATALOG_VK_ROLLOUT_CHECKLIST.md` | Pre-migration checks updated |
| `docs/project-context/RISKS_AND_TODO.md` | Blocker 3 updated |
| `docs/project-context/CHANGELOG.md` | 2026-12-17 baseline entry |

### Modified (пользовательская работа, незакоммичена, отсутствует в PR #245 remote)

| Файл | Описание изменений |
|---|---|
| `docs/STAGING_DIAGNOSTICS_REGISTER.md` | Актуализация staging реестра: Oregon удалён из активной конфигурации |
| `docs/project-context/LOCAL_SETUP.md` | Oregon references removed; Frankfurt test/acceptance pinned |
| `docs/project-context/SECOND_TELEGRAM_BOT_STAGING_WORKER_2026-11-30.md` | Актуализация 2026-12-11: Oregon убран, acceptance service ID pinned |
| `tests/test_app_team_auth.py` | Synthetic non-Frankfurt service ID вместо Oregon |
| `tests/test_database.py` | Все staging тесты используют Frankfurt test service ID `srv-dc7loojm8hqs738499bg` |
| `tests/test_worker_config.py` | Oregon service ID rejected, acceptance service added, URL/service ID pairing validated |
| `worker_config.py` | **Oregon constants removed, Frankfurt test/acceptance pinned, STAGING_RENDER_SERVICE_IDS updated** — это незакоммиченное изменение, которого нет в PR #245 remote HEAD |

### Untracked (пользовательская работа)

- `probe.txt` — diagnostic artifact `FCC_NEMOTRON_TOOL_TEST_2026`
- `scan_oregon.py` — Oregon scan script
- `test_address_flow.py` — duplicate matching experiment with empty-normalized address
- `test_normalize.py` — normalize_address edge cases (Cyrillic tokens, empty, None)
- `test_normalize2.py` — mixed-script analysis, Latin tokens not filtered, `_ADDRESS_TYPE_TOKENS` inspection

> **Важно:** локальный `worker_config.py` diff исключает Oregon URL/service ID из allowlist, но это **незакоммиченное изменение, отсутствующее на PR #245 remote HEAD**. Не представлять его как merged или CI-validated.

---

## Исторический снимок GitHub — 2026-12-12 (post-merge PR #246)

> **Этот снимок отражает состояние на 2026-12-12. Текущее состояние всегда проверяйте в live GitHub.**

- Repository: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- `main`: `cbd8ecb586e3ad266553f7039b67e68b952e8997` (merge commit PR #246).
- PR #245: Open / Draft / unmerged; base `main`; head `a062be4cf7db1d91e30d1b64a0fe33a82d720291`; 904 commits / 154 changed files. GitHub на 2026-12-12 сообщал `mergeable=false` после продвижения `main` через PR #246; ancestry/conflict state требовал reconciliation. На том HEAD: 3 `tests` checks succeeded, 3 `media-postgres` succeeded, 1 skipped. Skipped job не является acceptance evidence.
- PR #246: Merged into `main` at merge commit `cbd8ecb586e3ad266553f7039b67e68b952e8997`; source head `53dc530be74847da964e63dc338bf4272e06c17f`; 5 documentation files. Two GitHub Actions `tests` checks succeeded on the exact source head.
- PR #247 (follow-up): Open / Draft / unmerged; retargeted from the #246 branch to `main` after #246 merged. Base `main` at `cbd8ecb586e3ad266553f7039b67e68b952e8997`; source head before this documentation refresh `be4071b7caf6dccd756e949c3717d931bb37710c`; 5 documentation files. Two `tests` checks succeeded on that previous exact head; new CI required after refresh.
- PR #211: Open / Draft / unmerged / not mergeable; base SHA `271b4f3574d385ac5ca120f55f72794f7716cb3e`; head `7948d88cf708a96cdc332b58929163e64b76a588`; changes `README.md` and `docs/project-context/RISKS_AND_TODO.md`. Docs stale relative to current main; must be rebased/reconciled before consideration.
- PR #244: intermediate stacked PR in the #245 ancestry; base `fix/vk-message-event-durable-idempotency` at `0dd6522ec345ea6b2bab143d318cc09c3036a6dc`, head branch `fix/telegram-legacy-callback-idempotency` at `a062be4cf7db1d91e30d1b64a0fe33a82d720291`; Open / Draft / unmerged. Do not treat as independent main promotion.
- Do not infer runtime, staging, deployment, migration, or production acceptance from PR state or CI.

---

## CI evidence по историческому HEAD `9aef3ee97e800e49233d9225d42bf1fd1fd3e34a` (PR #245 HEAD на 2026-12-12)

- Push run [48876992651](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48876992651): job `tests` — success (**1029 passed, 11 skipped, 38 subtests passed**); `py_compile` для application, database и scripts modules — success. Job `media-postgres` — **skipped** в push-triggered run.
- PR run [48877004767](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48877004767) на том же SHA: jobs `tests` и `media-postgres` — success; Python suite — **1029 passed, 11 skipped, 38 subtests passed**; disposable PostgreSQL 16 integration — **2 passed**. Это отдельный PR-triggered run, не результат push-run.
- Focused тесты не запускались отдельно; регрессионные тесты из коммита входят в полный Python suite. PostgreSQL использовался только в disposable CI container, не в staging/production.

**Предыдущие checkpoints (исторические, не текущий HEAD):**

- `b872e72df1d25c42610ad8e9616974d68b52bf2e` — docs-only parent текущего code commit; его push run [48875457978](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48875457978) имел `tests` success и `media-postgres` skipped; PR run [48875467301](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48875467301) на том же SHA завершил оба job успешно.
- `54c6bbbbef7ad1654a5ca13cb459115bde2a5262` — более ранний docs-only ancestor; CI evidence для него сохранена в истории этого документа и не относится к текущему SHA.
- Code/test checkpoint `33e4d2177b92af8b6ddd179f605fda3e3a23b7f8` и его PR run [48869799423](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48869799423) — более ранняя validation history; не использовать как подтверждение текущего HEAD.

Все CI results относятся только к SHA, указанным выше, и не доказывают staging acceptance или production readiness.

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

# Источник истины

1. Live PR #245 — head/base refs, state, Draft, mergeability, commits, changed files, diff и checks.
2. Live GitHub branch/ref — фактический commit.
3. CI run — результат только для SHA, который он проверял.
4. Этот документ и handoff — навигация и зафиксированные решения, но не замена live GitHub.

## Безопасный Git workflow

- Перед каждой задачей проверить актуальный PR HEAD. Если он изменился с ожидаемой контрольной точки, остановиться и перечитать новые коммиты/diff.
- Не делать force push, rebase или reset общей ветки.
- Не перезаписывать файлы с чужими изменениями; перед коммитом проверить полный diff.
- Один законченный инженерный блок на один цикл; узкий scope и регрессионные тесты.
- Коммиты создавать только после проверки изменённых файлов и отсутствия случайных изменений.
- После push сверить новый HEAD и CI runs с GitHub API.
- Не объявлять тесты пройденными, если они не запускались на указанном SHA.

## Ветки и PR

| Объект | Правило |
|---|---|
| `main` | Базовая ветка PR #245; не менять напрямую в рамках этой работы |
| `fix/telegram-legacy-callback-idempotency` | Текущая cumulative integration branch |
| PR #245 | Остаётся Draft; не merge и не mark-ready без отдельного разрешения |
| PR #204/#205/#211 | Отдельные исторические/остаточные ветки; не переносить wholesale без сравнения с текущим кодом |

Текущая архитектура веток и остаточные расхождения описаны в PR #245. Перед cherry-pick/merge отдельно проверять ancestry и актуальный diff.

## Runtime и credentials — Git не является разрешением

- Frankfurt Render Web Services — текущая staging application environment; workspace «Алексей's workspace» read-only.
- Не создавать Render Background Worker.
- Локальный staging Worker выключен; не запускать до доказательства DB/queue identity и Chrome/CDP isolation.
- Aiven staging credential, ранее раскрытый в pytest output, считать скомпрометированным до подтверждённой ротации.
- Не читать/публиковать secrets; не менять env, webhooks, deploys, migrations, DB/queue state или внешние API без отдельного разрешения.

Подробные технические blockers: [RISKS_AND_TODO.md](RISKS_AND_TODO.md). Общая последовательность: [RELEASE_READINESS_AND_NAVIGATION.md](RELEASE_READINESS_AND_NAVIGATION.md).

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

### Этап B. Выборочный перенос из GitHub main в локальную рабочую папка

1. До любых действий в локальной папке проверить `git status -sb` и текущую ветку. Не предполагать, что это `main`; в нашем рабочем каталоге использовалась `avito-worker-main`.
2. Если есть незакоммиченные изменения или untracked-файлы, не делать `pull`, merge веток или массовую синхронизацию. Сначала определить, какие файлы принадлежат текущей работе.
3. Выполнить `git fetch origin main`. Это обновляет remote-tracking ref, но не переключает ветку и не перезаписывает рабочие файлы.
4. Проверить, изменён ли целевой локальный файл по `git status --short -- <file>`. Если он чистый, сравнить его с `origin/main:<file>`; если изменён — сначала изучить и сохранить пользовательскую версию, не перезаписывать её автоматически.
5. Получить точную версию нужного файла из `origin/main` во временный файл. Для Windows PowerShell и кириллицы использовать прямой вывод Git через CMD, чтобы избежать перекодировки:
   ```powershell
   cmd /c "git show origin/main:<path> > %TEMP%\<filename>"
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
- PR #98, #64, #63, #62, #60, #59 и #58, у которых feature/postgres-foundation является base, сохранены; часть теперь имеет mergeable=false. Их head branches и commits не удалялись. PR #98 не сливать вслепую: в нём устаревшие утверждения о Cian launcher; полезные Task 014 runtime findings уже отражены в main docs.
- Следующий стоп-гейт: Render DATABASE_URL target и наличие/отсутствие production Telegram credentials на staging service не подтверждены. До проверки не запускать deploy, webhook mutation, migrations, Worker или реальные парсеры.

---

## Контрольная точка 2026-12-02 — завершение Telegram editor и Frankfurt staging

- PR #150–#163 довели Telegram listing editor до согласованного пользователем интерфейса и логики: фотоальбом/control message, текстовые режимы, quick choices, district picker/learning, мгновенный ввод цены/залога, телефон change/keep, foreigners opt-in + remove, финальный layout.
- Последний PR #163 merged; Frankfurt deploy `dep-dc85bfuk1f9s73anh55g` LIVE на `715f0bf8357a3bff0c3633c1a0560cd047a25d6f`.
- Redis UI cache отключён на Frankfurt; PostgreSQL fallback и connection pooling остаются активными. Callback telemetry показывает быстрый ACK и значительно более короткий UI roundtrip, с отдельными медленными выбросами.
- Обновлены контрольные точки архитектуры, очереди, плана и рисков. Полный итог: [EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md](EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md).
- Oregon Render resources не удалялись: требуется отдельная проверка зависимостей.

## 2026-12-04 — Avito synthetic HTML fixtures (rebased)

- Перенесены две синтетические HTML fixtures и 11 regression tests на актуальную ветку diagnostics opt-in, основанную на `feature/postgres-foundation`.
- Проверяется извлечение цены, описания, адреса, координат, характеристик и photo URL, включая дедупликацию и сохранение порядка.
- Production `avito_parser.py` не менялся; тесты не запускают Chrome/Playwright, сеть, Worker или внешние API.
- На исходной stacked-ветке локальная combined-проверка дала **22 passed in 1.04s** (результат пользователя). GitHub Actions для rebased HEAD `0f35a0802aaba7a16a38fa5dd531cd885bbcf2dc`: обе проверки `tests` завершились успешно.



## 2026-12-06 — Avito characteristics section boundary

- В `extract_avito_characteristics()` добавлена проверка границы между заголовком и следующим списком: если раньше встречается следующий заголовок раздела, список не присваивается предыдущему разделу.
- Добавлен регрессионный тест на раздел без собственного списка, за которым следует раздел с характеристикой.
- Изменения не затрагивают browser/Worker/runtime, Render, БД и внешние API. Реальный Avito HTML/E2E не проверялся; итог CI фиксируется после завершения PR checks.


## 2026-12-06 — Avito JSON description fallback whitespace

- Исправлен JSON fallback описания: шаблон принимает допустимые пробелы и переносы вокруг двоеточия после ключа `description`.
- Добавлен regression test для JSON-only description без HTML-блока и meta description.
- Изменение ограничено extraction helper и тестами; runtime/browser E2E не выполнялись. CI должен подтвердить suite до merge.



## 2026-12-10 — webhook event and team queue recovery hardening (Draft PRs #237–#239)

- PR #237: expired legacy `incoming_events` rows in `sending` with NULL `claim_token` are now quarantined as `unknown`; UUID-bearing claims remain fenced with `IS NOT DISTINCT FROM`. CI: 691 passed, 38 subtests passed; compile passed.
- PR #238: Telegram queue event keys preserve `update_id=0`; fallback keys include both chat and message IDs, and missing stable identifiers fail closed. CI: 695 passed, 38 subtests passed; compile passed.
- PR #239: nullable `jobs.lease_until` is handled explicitly: NULL `processing` rows are recoverable, while NULL `sending` rows are quarantined as `unknown` and never automatically resent. CI: 697 passed, 38 subtests passed; compile passed.
- All three PRs remain Draft and unmerged, stacked in order #237 → #238 → #239. Validation is unit/mock/static only. No live database, migration, Worker, Render, Telegram or VK operation was performed.


## 2026-12-11 — retry webhook delivery when queue enqueue is uncertain (Draft PR)

- Telegram Avito/Cian and VK Avito/Cian webhook handlers now return a retryable HTTP 503 when durable job enqueue raises an exception, instead of acknowledging the incoming event as successful.
- This covers the lost-commit-response case: if PostgreSQL committed before the connection failed, the retried event hits the unique `(source_platform, external_event_key)` index and `enqueue_job()` returns the existing job ID; if it did not commit, the retry can insert it.
- Added route regression tests for Telegram Avito, Telegram Cian and VK enqueue failures.
- No live database, Worker, Render, Telegram or VK API operation was performed.

- Follow-up review found the synchronous Telegram Youla claim path still used the unscoped `message:<message_id>` fallback. It now reuses the chat-scoped event-key helper from PR #238; regression test covers equal message IDs in different chats.


## 2026-12-11 — preserve retries for synchronous Youla pre-delivery failures

- VK Youla now returns a retryable Callback API response when the durable incoming-event claim, parser, or pre-delivery claim validation fails. Previously the broad handler caught these failures and returned `ok`, permanently acknowledging an event that had not been delivered.
- Telegram Youla now returns HTTP 503 for retryable pre-delivery failures and for explicit Telegram delivery rejection instead of returning HTTP 200 after marking the event retryable.
- `finish_incoming_event(..., "error")` can release the current claim from either `processing` or `sending`, but only while its lease is active. This supports a definitive external rejection without misclassifying ambiguous outcomes; `unknown` and `done` remain restricted to `sending`.
- Added route and repository regression tests for these cases.

- Active incoming-event duplicates now return a distinct busy result (`None`) instead of being conflated with terminal/sending duplicates. Telegram and VK keep webhook delivery retryable while another handler is still in the pre-send processing stage; this prevents an immediate duplicate callback from acknowledging an event whose first handler may have crashed. Sending/done/unknown duplicates remain acknowledged to avoid duplicate external delivery.


## 2026-12-11 — durable idempotency for public VK wall posts (Draft PR #242)

- Replaced process-local `PROCESSED_POSTS` / `UNCERTAIN_POSTS` with PostgreSQL `incoming_events` claims scoped by VK group and wall post ID.
- Public wall-post sends now enter `sending` before Telegram delivery. Confirmed success becomes `done`; explicit rejection becomes retryable `error` and returns VK 503; ambiguous results become durable `unknown` and are never automatically resent.
- Active processing duplicates remain retryable; terminal/sending duplicates are acknowledged without a second Telegram send.
- Added claim fencing immediately before Telegram media/text requests and regression coverage for confirmed, rejected, ambiguous, duplicate, active, missing-identity and database-failure paths.
- Uses the existing `incoming_events` schema and claim-token migration; no new migration was added. Production behavior is unchanged until the Draft PR is reviewed, merged and deployed.


## 2026-12-11 — cumulative KiraF integration and webhook idempotency (Draft PR #245)

- Создан/поддерживается единый cumulative integration candidate в `fix/telegram-legacy-callback-idempotency`, PR #245 → `main`. Он собирает PostgreSQL foundation, Cian/Worker (#208–#210), catalog/VK outbox (#215–#222, #225, #229–#236) и webhook/event idempotency (#237–#244). PR Draft и не слит.
- Доведены durable incoming-event guards для публичных VK wall posts, private VK message events и legacy Telegram callbacks; pre-send failures остаются retryable, active processing duplicates различаются от terminal/sending duplicates, uncertain external delivery становится `unknown`.
- В catalog/VK outbox добавлены lease fencing/heartbeat/recovery, атомарная финализация outbox + source listing + persistent draft, notification outbox и lock-order hardening.
- Перенесены критические части PR #205: atomic outbox/source-listing transition to sending, reuse live outbox claim в sender и безопасная политика edit/new VK publication. Сам PR #205 целиком не сливался.
- Migration workflow переведён на manual-only typed confirmation; read-only preflight проверяет schema prerequisites. Migrations 001–009 recorded; migration 010 остаётся unapplied.
- Исправлена очистка Telegram webhook diagnostic error text: URL/Bot API token/control characters теперь корректно redacted; добавлен regression test.
- CI code-validation: 745 passed, 10 skipped, 38 subtests passed, py_compile success (run 48773740855); последующие push/PR checks на HEAD 0185001 также success. Opt-in PostgreSQL acceptance tests не запускались против staging DB.
- Никаких merge/deploy/restart, env/webhook mutation, migration apply, real DB/queue writes, Worker start или реальных Telegram/VK отправок в этом цикле не выполнялось.


## 2026-12-03 — Stage 3 Phase 0 local Worker API contract

- Draft PR #173 now includes a guarded server-side HTTP API for future local Avito/Cian Worker uploads: register intent, issue checksum-bound short-lived presigned PUT, verify object HEAD and atomically complete, expose safe status, and issue verified short-lived restore GET URL.
- Added dedicated direct-upload PostgreSQL completion transaction; it does not invent a background queue lease. It marks the upload job succeeded and asset READY only after server-side object verification, and preserves photo sort order when linking to `property_media`.
- Registration idempotency key is derived server-side from source platform, Worker job ID, photo index and media version. Conflicting metadata is rejected rather than silently reusing an asset.
- API is protected by existing local Worker authentication and `MEDIA_LOCAL_UPLOAD_API_ENABLED`, default false. It is code-only and not deployed.
- Added route tests and disposable PostgreSQL integration coverage for direct completion, READY state, property linkage/order and idempotent repeats.
- Latest fully validated code HEAD recorded in PR #173: `3148eb4bfff191364068a03d9b22c5df2313651b`; Python 683 passed / 1 skipped / 38 subtests, PostgreSQL 16 integration 2 passed, UI/cache success. Documentation updates after this code HEAD do not imply that later code changes were tested.
- Still deferred: Windows Worker manifest/spool, atomic restore-to-file, local retry/restart handling, VPN-on benchmark and live Cloud.ru test. Migration 009 not applied; no bucket/credentials provisioned; no Render config/deploy or Worker run; no production/Oregon/Frankfurt service changes.
- Canonical handoff: [ADD_OBJECT_STAGE_3_PRE_LOCAL_AUDIT_2026-12-03.md](ADD_OBJECT_STAGE_3_PRE_LOCAL_AUDIT_2026-12-03.md).

## 2026-12-03 — Local media spool Phase 1 foundation

> Historical checkpoint: this describes the initial spool-only slice. The later Phase 1–2 uploader, restore, fallback, and follow-up review are documented in the newer entries at the top of this changelog.


- Added `local_media_spool.py` with atomic photo writes, atomic manifest persistence, relative-only manifest paths, SHA-256/size/MIME validation, restart discovery, upload-state metadata and checksum-verified atomic restore.
- Added tests for idempotent persistence, changed-payload/version conflicts, restart discovery, path traversal/other-job path rejection, restore integrity and failure preservation.
- Wired into `avito_worker.py` behind `LOCAL_MEDIA_SPOOL_ENABLED` (default false): when explicitly enabled, local photo copies and manifest are persisted before the existing Base64 result is sent to Render. No Cloud.ru uploader/retry loop yet; the current user-visible delivery payload remains unchanged. No feature flag was enabled; no local Windows files or Worker processes were touched.
- GitHub Actions on the new commits failed before runner allocation (runner ID 0, zero steps). This is not counted as a test failure or a pass; validation remains pending a functioning runner.
- Next: wire local spool into the existing Worker with a default-off flag, preserve current user-visible delivery, then add a separate bounded background uploader and restart recovery.

## 2026-12-03 — Follow-up audit and test correction

- Re-audited the current local spool/uploader implementation and the latest GitHub Actions attempts.
- Found and corrected a deterministic test-fixture mismatch in `tests/test_local_media_spool.py`: the test persisted a UUID asset ID but asserted the unrelated literal `asset-123`.
- Fix commit: `1378ff0e73ff14aa2a0b602e6443e002558d54b9`.
- GitHub Actions reran for that exact commit, but Python, PostgreSQL integration, and UI/cache jobs again terminated before runner execution (jobs expose no steps/logs). No pass or test-level failure is claimed; local spool/uploader code remains unvalidated by CI.
- No runtime flags enabled, no local Worker run, no Cloud.ru calls, no migration, no Render changes, and no merge.


## 2026-12-03 — Worker flag-routing integration coverage

- Added an integration-level parametrized test for all eight combinations of LOCAL_MEDIA_SPOOL_ENABLED, LOCAL_MEDIA_UPLOAD_ENABLED, and TEAM_BOT_QUEUE_ENABLED.
- The test exercises process_job() with parser and HTTP boundaries stubbed; it verifies the actual legacy vs team-queue completion endpoint, manifest attachment, and whether spool persistence is called.
- The invariant is explicit: spool-only remains valid; a Cloud upload manifest is sent only when all three flags are enabled.
- Test commit: 9d0ff5a50d4872859696f1857662eb645daceb7f. Lifecycle audit updated in the same PR branch.
- Current CI remains inconclusive: Python, UI/cache and PostgreSQL jobs on the follow-up head again report failure with steps=null. No test execution or assertion failure is evidenced; root cause remains undetermined. Do not treat the new tests or current spool/uploader code as CI-validated.
- All local-media flags remain default-off. No local Worker, Windows files, Cloud.ru resource, database/migration, Render service/configuration, Telegram/VK API, or secret was touched. PR #173 remains Draft and unmerged.


## 2026-12-03 — GitHub Actions startup investigation

- Compared a known-good Python run (46995781370; 9 recorded steps and downloadable runner logs) with the latest failing PR jobs.
- Python (47171451035), UI/cache (47171451036), and PostgreSQL (47171451037) failed in about 3–4 seconds with `steps: null`. A manual retry of only the failed Python job (attempt 2, job 144487277463) reproduced the same behavior.
- Job log downloads for both Python attempts return `BlobNotFound`. Check metadata has one annotation per failed job, but the available response exposes no annotation text.
- Reviewed all three workflow definitions: they use standard `ubuntu-latest` jobs and ordinary checkout/setup/pip/test steps. No self-hosted runner or special gate is configured.
- Current conclusion: failure occurs before any workflow step executes, consistent with GitHub Actions scheduling/hosted-runner provisioning or job initialization. Exact GitHub-side cause is not established. This is not a test failure and not evidence of a defect in the new code.
- No workflow YAML changes, application changes, deployment, migration, Cloud.ru, local Worker, or external API writes were performed during this investigation. Retry did not touch application environments.