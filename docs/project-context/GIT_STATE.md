# Git state — текущие правила и контрольная точка

> Текущие HEAD, число коммитов и changed files всегда проверяйте в live GitHub PR; не обновляйте их по памяти или старым отчётам.

## Текущая интеграционная работа

Проверка GitHub на **2026-12-11** перед документационной синхронизацией:

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Интеграционная ветка: `fix/telegram-legacy-callback-idempotency`.
- Главный PR: [#245](https://github.com/KiraFox777/vk-to-telegram/pull/245), base `main`.
- Live PR state: **Open / Draft / not merged / mergeable=true**; base SHA `520cefa6468d58c83ef8972c2b5b9bd1fdc32329`.
- На момент независимой проверки PR #245 и GitHub Refs API совпадали на `9aef3ee97e800e49233d9225d42bf1fd1fd3e34a`; PR head ref — `fix/telegram-legacy-callback-idempotency`, base SHA — `520cefa6468d58c83ef8972c2b5b9bd1fdc32329`.
- PR #245 тогда был **Open / Draft / not merged / mergeable=true**. Code/test HEAD `9aef3ee…` имел непосредственный parent — docs-only `b872e72df1d25c42610ad8e9616974d68b52bf2e`.
- Эта документационная синхронизация добавляет docs-only descendant(s) поверх code/test checkpoint `9aef3ee…`; точный текущий PR/branch HEAD следует читать из live GitHub, а не угадывать по self-referential snapshot в этом файле.
- Ancestry подтверждена GitHub compare и commit parents: `54c6bbbbef7ad1654a5ca13cb459115bde2a5262` → `b872e72df1d25c42610ad8e9616974d68b52bf2e` → `9aef3ee97e800e49233d9225d42bf1fd1fd3e34a`. Все три SHA существуют; `9aef3ee…` — потомок `b872e72…` на один commit.
- Расхождение старых записей: root README и прежний GIT_STATE указывали на `54c6…`; PR description — на `b872…`; оба значения были промежуточными предками, а не текущим HEAD. Handoff содержал опечатанный SHA `54c6bbbbef7ad165e5c45dcb7892f6aa184ad96d`, которого GitHub не находит. Текущая контрольная точка теперь едина: `9aef3ee…`.
- PR diff содержит **154 файла**. Последний commit `9aef3ee…` изменяет ровно `media_sync_executor.py` и `tests/test_media_sync_executor.py` (19 additions/7 deletions и 30 additions соответственно). CI evidence всегда относится только к SHA, который checkout'ил соответствующий workflow.

### CI evidence по точному текущему SHA

**Текущий code/test HEAD `9aef3ee97e800e49233d9225d42bf1fd1fd3e34a`:**

- Push run [48876992651](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48876992651): job `tests` — success (**1029 passed, 11 skipped, 38 subtests passed**); `py_compile` для application, database и scripts modules — success. Job `media-postgres` — **skipped** в push-triggered run.
- PR run [48877004767](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48877004767) на том же SHA: jobs `tests` и `media-postgres` — success; Python suite — **1029 passed, 11 skipped, 38 subtests passed**; disposable PostgreSQL 16 integration — **2 passed**. Это отдельный PR-triggered run, не результат push-run.
- Focused тесты не запускались отдельно; регрессионные тесты из коммита входят в полный Python suite. PostgreSQL использовался только в disposable CI container, не в staging/production.

**Предыдущие checkpoints (исторические, не текущий HEAD):**

- `b872e72df1d25c42610ad8e9616974d68b52bf2e` — docs-only parent текущего code commit; его push run [48875457978](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48875457978) имел `tests` success и `media-postgres` skipped; PR run [48875467301](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48875467301) на том же SHA завершил оба job успешно.
- `54c6bbbbef7ad1654a5ca13cb459115bde2a5262` — более ранний docs-only ancestor; CI evidence для него сохранена в истории этого документа и не относится к текущему SHA.
- Code/test checkpoint `33e4d2177b92af8b6ddd179f605fda3e3a23b7f8` и его PR run [48869799423](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48869799423) — более ранняя validation history; не использовать как подтверждение текущего HEAD.

Все CI results относятся только к SHA, указанным выше, и не доказывают staging acceptance или production readiness.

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
