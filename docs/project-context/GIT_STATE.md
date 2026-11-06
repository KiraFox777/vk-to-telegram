# Git: контрольная точка и осторожная работа

## Репозиторий

GitHub: `KiraFox777/vk-to-telegram`.

На момент read-only проверки GitHub:
- default branch: `main`;
- repository visibility: private;
- main HEAD: `25552a9a6449f009cd5425f514e94dcf79f49b2e`;
- commit message: `Delete PROJECT_CONTEXT_RU.md`;
- commit timestamp: 2026-11-06 16:28:44 UTC.

Текущий GitHub `main` содержит `PROJECT_CONTEXT_V1.md` с историей проекта и разделами 45–46. Не заменять и не удалять этот файл автоматически.

## Локальный снимок пользователя

Последний предоставленный вывод команд из:
`D:\БОТ\GITgabClone\vk-to-telegram`

Активная ветка:
`avito-worker-main`

Локальный HEAD:
`2c9afca Integrate Cian parsing and VK listing fields`.

Git status:
`avito-worker-main...origin/avito-worker-main [ahead 25]`.

Это ahead относительно локальной remote-tracking ссылки, не обязательно относительно текущего GitHub состояния. Не делать вывод о возможности push без свежего fetch/сверки и разрешения пользователя.

Отслеживаемое локальное изменение:
- `app.py` — удалён импорт `from avito_parser import parse_avito`.

Неотслеживаемые файлы включали:
- локальные BAT-файлы;
- `local_server.py`;
- `requirements-render.txt`;
- диагностические скрипты/данные;
- HTML/screenshot;
- резервные копии;
- `build/`, `dist/`;
- архивы и другие локальные материалы.

Ничего из этого не удалять и не добавлять массово.

## Локальные ветки и worktrees

Последний `git branch -vv` показывал:
- `avito-worker-main`;
- `backup-working-2026-10-22`;
- `cian-parser`;
- `deploy-photo-retry`;
- `fix-vk-photo-404`;
- `fix-vk-photo-404-clean`;
- `main`;
- `vk-only-deploy`;
- `vk-photos-publish`;
- `vk-post-format-20261030`.

Знак `+` в `git branch -vv` означал, что некоторые ветки checkout в дополнительных worktrees. Не удалять worktrees и не переключать ветки без изучения.

## Local-only файлы

В локальном `.gitignore`:
```text
avito_worker.py
avito_parser.py
```

Проверка `git check-ignore` подтверждала, что оба файла исключены. Проверка `git ls-files` показывала tracked:
- `avito_parser_playwright.py`;
- `avito_queue.py`;
- `cian_parser.py`.

Не добавлять локальные worker/parser в Git автоматически.

## Безопасные read-only команды

```powershell
git status --short --branch
git branch -vv
git log -1 --oneline --decorate
git diff -- app.py
git check-ignore -v avito_worker.py avito_parser.py
git ls-files avito_worker.py avito_parser.py avito_parser_playwright.py avito_queue.py cian_parser.py
```

## Запрещено без отдельного разрешения

- `git pull`, `git push`;
- `git reset`, `git clean`, `git stash`;
- переключение веток/checkout;
- удаление веток/worktrees;
- массовый `git add .` или `git add -A`;
- commit, merge, deploy.

Перед разрешённым staging использовать только конкретные согласованные пути. Не менять локальную рабочую директорию, чтобы привести её к GitHub.
