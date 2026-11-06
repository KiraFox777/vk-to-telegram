# Git: контрольная точка и осторожная работа

Дата обновления: **2026-11-06**.

## Репозиторий

GitHub: `KiraFox777/vk-to-telegram`, private. Production-основа — `main`.

## Новая локальная рабочая копия интеграции

Путь:
`D:\БОТ\GITgabClone\vk-to-telegram-integration`

Локальная ветка:
`cian-local-worker-integration-local`

Создана от удалённой `origin/cian-local-worker-integration`. В неё был слит `origin/main`; локальный merge-коммит:
`8a4e746 Merge latest main into local worker integration`.

Последние предоставленные результаты:
- `git status`: рабочее дерево чистое;
- локальная ветка ahead of `origin/cian-local-worker-integration` by 2 commits;
- `git rev-list --left-right --count origin/main...HEAD` → `0 21`.

Это локальное состояние на момент вывода команд, не свежая проверка GitHub. Merge-коммит не push-ился. Не отправлять его без отдельного разрешения.

В новой рабочей копии создана локальная `.venv` на Python 3.14.6. Она не должна попадать в Git.

## Старая рабочая копия

Путь:
`D:\БОТ\GITgabClone\vk-to-telegram`

В ней оставлена старая ветка `avito-worker-main` (последний известный локальный HEAD: `3272c61`). Она расходилась с новой интеграционной веткой и содержала множество неотслеживаемых локальных файлов, диагностик, сборок и резервных копий. Не пытаться сливать её целиком и не удалять эти файлы.

Создана резервная копия старой папки:
`D:\БОТ\GITgabClone\vk-to-telegram-backup-before-sync`

Копирование выполнялось через robocopy с исключением `.git`; по выводу команды: 15 608 файлов, около 1 GB, FAILED 0.

## Прочие локальные worktrees и ветки

Ранее существовали дополнительные ветки/worktrees, в том числе `cian-parser`, `deploy-photo-retry`, `fix-vk-photo-404`, `fix-vk-photo-404-clean`, `vk-only-deploy`, `vk-photos-publish`, `vk-post-format-20261030` и `backup-working-2026-10-22`. Их актуальное состояние после последних операций не перепроверено. Не удалять и не переключать их без предварительной read-only проверки.

## Правила Git

Без отдельного разрешения не выполнять:
- `git push`, `git pull`;
- `git reset`, `git clean`, `git stash`;
- checkout/switch веток;
- удаление веток или worktrees;
- массовый `git add .` / `git add -A`;
- commit, merge, PR, deploy.

В этой сессии пользователь разрешил обновить только документацию в `docs/project-context/` на GitHub `main`. Это разрешение не распространяется на исходный код, интеграционную ветку или production deploy.

## Безопасные read-only команды

```powershell
git status --short --branch
git branch -vv
git log -1 --oneline --decorate
git rev-list --left-right --count origin/main...HEAD
```

Не считать локальные remote-tracking refs актуальными без свежего `git fetch`; сам fetch не изменяет рабочие файлы, но выполняется только когда это нужно.
