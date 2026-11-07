# Project Context — навигация для следующих сессий

Эта папка — рабочая техническая документация для продолжения проекта в новых разговорах. Читать сначала этот файл, затем открывать только нужные тематические документы.

## Состояние и доверие к сведениям

Дата обновления: **2026-11-07**.

Текущая контрольная точка:
- Интеграция Avito/Cian worker перенесена из review worktree в локальный основной каталог пользователя: `D:\БОТ\GITgabClone\vk-to-telegram`.
- Перенесено 24 файла; контрольные суммы SHA-256 источника и назначения совпали.
- В локальном основном каталоге pytest и py_compile завершились с кодом 0; `git diff --check` без замечаний.
- Локальные изменения **не закоммичены и не отправлены в GitHub**. GitHub `main` содержит эту документацию, но не интеграционный код.
- Следующий шаг — аудит локального diff и безопасная smoke-проверка без реальных Telegram/VK отправок и без production Render queue.

Для продолжения открыть:
- [SESSION_HANDOFF_2026-11-07.md](SESSION_HANDOFF_2026-11-07.md) — актуальная точка остановки и конкретный следующий шаг;
- [LOCAL_WORKER_INTEGRATION.md](LOCAL_WORKER_INTEGRATION.md) — интеграция и результаты проверок;
- [GIT_STATE.md](GIT_STATE.md) — локальные ветки, каталоги и Git-состояние;
- [RISKS_AND_TODO.md](RISKS_AND_TODO.md) — план и ограничения.

Локальный основной каталог, review worktree, исходная интеграционная копия, GitHub branches и Render deployment — разные состояния. Перед следующими изменениями запрашивать свежий локальный Git status/diff. Если документация расходится с кодом, сначала проверить актуальный код.

## Быстрый вход

| Задача | Документ |
|---|---|
| Понять всю систему и путь объявления | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Разобраться с Avito, Cian, Chrome и Playwright | [AVITO_CIAN.md](AVITO_CIAN.md) |
| Статус интеграции Avito/Cian worker | [LOCAL_WORKER_INTEGRATION.md](LOCAL_WORKER_INTEGRATION.md) |
| Текущая точка остановки | [SESSION_HANDOFF_2026-11-07.md](SESSION_HANDOFF_2026-11-07.md) |
| Очередь, Render API и worker | [QUEUE_WORKER.md](QUEUE_WORKER.md) |
| Две независимые VK-панели | [VK_WORKFLOWS.md](VK_WORKFLOWS.md) |
| Локальные процессы | [LOCAL_SETUP.md](LOCAL_SETUP.md) |
| Git, ветки и worktrees | [GIT_STATE.md](GIT_STATE.md) |
| Следующие шаги и риски | [RISKS_AND_TODO.md](RISKS_AND_TODO.md) |
| История документации | [CHANGELOG.md](CHANGELOG.md) |

## Главные правила

- **Основной локальный проект:** `D:\БОТ\GITgabClone\vk-to-telegram`, ветка `avito-worker-main`, последний подтверждённый HEAD до локальных изменений: `3272c61`.
- **Исходная интеграционная копия:** `D:\БОТ\GITgabClone\vk-to-telegram-integration`.
- **Review worktree:** `D:\БОТ\GITgabClone\vk-to-telegram-merge-review`.
- Сначала read-only диагностика, затем краткий план, затем явное согласие на изменение.
- Не трогать Youla.
- Сохранять поведение Avito и независимость двух VK-панелей.
- Не запускать worker против production Render queue.
- Не отправлять реальные Telegram сообщения, не публиковать в VK и не деплоить без отдельного разрешения.
- Не делать push/PR/merge/commit без соответствующего разрешения.
- Не удалять резервные копии, ветки/worktrees, логи и неизвестные untracked-файлы без инвентаризации и согласования.
- Не раскрывать секреты и содержимое `.env`.

## Архитектурная мысль

Цель — общая обработка Avito/Cian через worker при сохранении Telegram-уведомлений и двух независимых VK-панелей. Unit tests и локальная smoke-проверка не равны production runtime/E2E проверке.

Исторический `PROJECT_CONTEXT_V1.md` в корне репозитория не удалять и не переписывать автоматически.
