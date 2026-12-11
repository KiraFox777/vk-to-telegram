# Git state — текущие правила и контрольная точка

> Текущие HEAD, число коммитов и changed files всегда проверяйте в live GitHub PR; не обновляйте их по памяти или старым отчётам.

## Текущая интеграционная работа

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Интеграционная ветка: `fix/telegram-legacy-callback-idempotency`.
- Главный PR: [#245](https://github.com/KiraFox777/vk-to-telegram/pull/245), base `main`.
- На последней проверке перед документационным рефакторингом PR был **Open / Draft / unmerged / mergeable**.
- Последний code/test SHA: `f60370ce166f69a2abe67b643a5c1d6d80fe72f4`. На нём Python CI — 1016 passed, 11 skipped, 38 subtests; `py_compile` успешен; disposable PostgreSQL CI успешен.
- Документационные изменения добавляются отдельными обычными коммитами в ту же ветку. Они не меняют runtime-код и не означают, что новый HEAD прошёл Python CI.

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
