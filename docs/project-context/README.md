# Project Context — навигация для следующих сессий

Эта папка — рабочая техническая документация для продолжения проекта в новых разговорах. Читать сначала этот файл, затем открывать только нужные тематические документы.

## Состояние и доверие к сведениям

Дата обновления: **2026-11-11**.

Текущая контрольная точка:
- Интеграция Avito/Cian worker находится в локальном основном каталоге пользователя: `D:\БОТ\GITgabClone\vk-to-telegram`, ветка `avito-worker-main`.
- Локальные изменения worker-кода не закоммичены и не опубликованы в GitHub `main`; текущие записи в GitHub `main` — только документация.
- Последняя полная локальная проверка: **42 passed, 20 subtests passed**; после завершающего LF в `avito_queue.py` точечный повтор: **27 passed, 17 subtests passed**.
- `py_compile` завершился успешно; `git diff --check` не обнаружил whitespace errors (были только предупреждения LF/CRLF).
- Worker, production polling, реальные Telegram/VK отправки и Render deploy в рамках этой проверки не выполнялись.

Для продолжения открыть:
- [SESSION_HANDOFF_2026-11-11.md](SESSION_HANDOFF_2026-11-11.md) — **самая свежая контрольная точка**, точные команды/результаты проверок и следующий безопасный шаг;
- [SESSION_HANDOFF_2026-11-07.md](SESSION_HANDOFF_2026-11-07.md) — предыдущая подробная история локальных изменений Avito;
- [LOCAL_WORKER_INTEGRATION.md](LOCAL_WORKER_INTEGRATION.md) — интеграция и результаты ранних проверок;
- [GIT_STATE.md](GIT_STATE.md) — локальные ветки, каталоги и Git-состояние;
- [RISKS_AND_TODO.md](RISKS_AND_TODO.md) — план и ограничения.

Локальный основной каталог, review worktree, исходная интеграционная копия, GitHub branches и Render deployment — разные состояния. Перед новыми изменениями запрашивать свежий локальный Git status/diff. Если документация расходится с кодом, сначала проверить актуальный код.

## Быстрый вход

| Задача | Документ |
|---|---|
| Понять всю систему и путь объявления | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Разобраться с Avito, Cian, Chrome и Playwright | [AVITO_CIAN.md](AVITO_CIAN.md) |
| Статус интеграции Avito/Cian worker | [LOCAL_WORKER_INTEGRATION.md](LOCAL_WORKER_INTEGRATION.md) |
| Последняя точка остановки и проверки | [SESSION_HANDOFF_2026-11-11.md](SESSION_HANDOFF_2026-11-11.md) |
| Очередь, Render API и worker | [QUEUE_WORKER.md](QUEUE_WORKER.md) |
| Две независимые VK-панели | [VK_WORKFLOWS.md](VK_WORKFLOWS.md) |
| Локальные процессы | [LOCAL_SETUP.md](LOCAL_SETUP.md) |
| Git, ветки и worktrees | [GIT_STATE.md](GIT_STATE.md) |
| Следующие шаги и риски | [RISKS_AND_TODO.md](RISKS_AND_TODO.md) |
| История документации | [CHANGELOG.md](CHANGELOG.md) |

## Главные правила

- **Основной локальный проект:** `D:\БОТ\GITgabClone\vk-to-telegram`, ветка `avito-worker-main`; исторический базовый HEAD до локальных интеграционных изменений: `3272c61`.
- **Исходная интеграционная копия:** `D:\БОТ\GITgabClone\vk-to-telegram-integration`.
- **Review worktree:** `D:\БОТ\GITgabClone\vk-to-telegram-merge-review`.
- Сначала read-only диагностика, затем краткий план, затем явное согласие на изменение.
- Не трогать Youla.
- Сохранять поведение Avito и независимость двух VK-панелей.
- Не запускать worker автоматически и не опрашивать production Render queue без отдельного явного разрешения.
- Не отправлять реальные Telegram сообщения, не публиковать в VK и не деплоить без отдельного разрешения.
- Не делать push/PR/merge/commit исходного кода без соответствующего разрешения.
- Не удалять резервные копии, ветки/worktrees, логи и неизвестные untracked-файлы без инвентаризации и согласования.
- Не раскрывать секреты и содержимое `.env`.

## Архитектурная мысль

Цель — общая обработка Avito/Cian через worker при сохранении Telegram-уведомлений и двух независимых VK-панелей. Unit tests и локальная smoke-проверка не равны production runtime/E2E проверке.

Исторический `PROJECT_CONTEXT_V1.md` в корне репозитория не удалять и не переписывать автоматически.


## Актуальная контрольная точка — 2026-11-11

Последняя локальная проверка очереди и worker API завершилась успешно: полный набор **42 passed, 20 subtests passed**; после завершающего LF в `avito_queue.py` точечный повтор `tests/test_avito_queue.py tests/test_worker_api.py` дал **27 passed, 17 subtests passed**. Подробные команды, предупреждение pytest, логика переходов `sending` и перечень непроверенных production-действий записаны в [SESSION_HANDOFF_2026-11-11.md](SESSION_HANDOFF_2026-11-11.md).

Не повторять эти проверки, если код и тесты не менялись. Изменения worker-кода остаются локальными в `avito-worker-main`; GitHub `main` содержит только документационную фиксацию. Worker, production polling, реальные Telegram/VK отправки и Render deploy в рамках этой проверки не выполнялись.
