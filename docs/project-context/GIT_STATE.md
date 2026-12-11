# Git state — текущие правила и контрольная точка

> Текущие HEAD, число коммитов и changed files всегда проверяйте в live GitHub PR; не обновляйте их по памяти или старым отчётам.

## Текущая интеграционная работа

Снимок live GitHub на **2026-12-11**:

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Интеграционная ветка: `fix/telegram-legacy-callback-idempotency`.
- Главный PR: [#245](https://github.com/KiraFox777/vk-to-telegram/pull/245), base `main`.
- Live PR state: **Open / Draft / not merged / mergeable=true**; base SHA `520cefa6468d58c83ef8972c2b5b9bd1fdc32329`.
- Live PR HEAD: `288bace4100bc106e5c45dcb7892f6aa184ad96d`. Последний commit — **docs-only**; его родитель и последний code/test-changing SHA — `33e4d2177b92af8b6ddd179f605fda3e3a23b7f8`.
- Не смешивать эти контрольные точки: code/test SHA фиксирует последний commit с изменениями кода/тестов; live PR HEAD может продвигаться документационными коммитами. CI evidence всегда относится только к SHA, который checkout'ил соответствующий workflow.

### CI evidence по точным SHA

**Live docs-only HEAD `288bace4100bc106e5c45dcb7892f6aa184ad96d`:**

- Push run [48872250915](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48872250915): job `tests` — success; **1027 passed, 11 skipped, 38 subtests passed**. Команда `py_compile` успешно проверила application, database и scripts modules (не тестовые файлы). В этом push-triggered run job `media-postgres` был **skipped**.
- PR run [48872262959](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48872262959) на том же точном HEAD: jobs `tests` и `media-postgres` — success; Python suite и `py_compile` дали те же результаты. Таким образом, PostgreSQL job был skipped именно в push run, но на этом же SHA отдельно успешно выполнился в PR-triggered workflow.
- Дополнительный media migration workflow [48872263141](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48872263141) на том же SHA также завершился успешно. Не использовать его вместо привязки к основным workflow выше.

**Последний code/test checkpoint `33e4d2177b92af8b6ddd179f605fda3e3a23b7f8`:**

- PR run [48869799423](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48869799423): jobs `tests` и `media-postgres` — success; Python suite — **1027 passed, 11 skipped, 38 subtests passed**; `py_compile` для application, database и scripts modules — success.
- `media-postgres` применил миграции 001–011 и выполнил **2 integration tests** на disposable PostgreSQL 16. Это изолированная CI-база, не staging и не production.
- Отдельный focused запуск `tests/test_staging_migration_preflight.py` не выполнялся; этот файл входил в полный Python suite.

Эти CI runs подтверждают только указанные commit/workflow/environment. Они не доказывают staging acceptance или production readiness. Документационные commits не меняют code/test checkpoint, пока не затрагивают код или тесты.

## Источник истины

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
