# Git: главная ветка, локальная папка и порядок изменений

Дата актуализации: **2026-11-12**.

## Репозиторий и источник истины

- GitHub: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Главная ветка: **main**.
- Текущий подтверждённый HEAD main: 59df5d564c122fd878674dd1c1fbad315cc9bc07.
- Последний интеграционный PR: [#30 — Integrate shared Avito and Cian local worker](https://github.com/KiraFox777/vk-to-telegram/pull/30), merged.
- Commit: [59df5d5](https://github.com/KiraFox777/vk-to-telegram/commit/59df5d564c122fd878674dd1c1fbad315cc9bc07).
- Render после этого commit был вручную развёрнут; статус deploy — LIVE.

**Правило:** код, который должен стать новой рабочей версией проекта, в конечном счёте должен попасть в GitHub main. Не считать старую локальную ветку источником истины, если она расходится с origin/main.

## Основной локальный каталог

Подтверждённый пользователем Windows-путь:

D:\БОТ\GITgabClone\vk-to-telegram

Это локальный clone/workspace. Сам путь не гарантирует, что папка сейчас находится на main или содержит последний commit. Последняя известная локальная рабочая ветка до merge PR #30 называлась avito-worker-main; её актуальный HEAD и чистоту после merge нельзя предполагать без свежей проверки.

Перед работой в PowerShell:

```powershell
Set-Location "D:\БОТ\GITgabClone\vk-to-telegram"
git status --short --branch
git branch --show-current
git fetch origin
git status -sb
git log -1 --oneline
```

Эти команды показывают состояние/обновляют сведения о remote; они не меняют файлы и не переключают ветку.

Если локальная папка содержит изменения, сначала сохранить и изучить их. Не делать reset/clean и не терять локальные правки ради синхронизации.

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
