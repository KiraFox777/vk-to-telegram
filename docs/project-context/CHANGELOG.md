# История документации

## 2026-11-07 — локальный перенос Avito/Cian worker в основной каталог

Обновлена контрольная точка после разрешения конфликтов и переноса проверенного набора файлов.

Подтверждено выводами PowerShell пользователя:
- целевой локальный каталог: `D:\БОТ\GITgabClone\vk-to-telegram`;
- локальная ветка: `avito-worker-main`;
- базовый HEAD перед переносом: `3272c61`;
- перенесено 24 файла из `vk-to-telegram-merge-review`;
- контрольные суммы SHA-256 всех 24 файлов совпали;
- существующие пользовательские untracked-файлы не удалялись;
- перед переносом создана отдельная timestamped backup-папка;
- `pytest`, `py_compile` и `git diff --check` завершились с кодом 0;
- в review перед переносом: 29 passed, 20 subtests passed;
- формат цены дополнительно проверен на четырёх формах, включая NBSP и narrow NBSP;
- старое отдельное поле «Телефон в объявлении» убрано; используется единый `owner_phone`, контакт сообщества `VK_PHONE` сохранён.

**Граница состояния:** изменения в основном локальном каталоге пока не закоммичены и не отправлены. Код не опубликован в GitHub main и не развёрнут на Render. На GitHub main зафиксирована только документация этой контрольной точки.

Следующий этап:
1. аудит локального diff и состава новых файлов;
2. повторная безопасная проверка Avito/Cian/VK потоков в основном каталоге;
3. после отдельного согласования — локальный commit на `avito-worker-main`;
4. push/PR/merge/deploy рассматривать отдельно.

## 2026-11-07 — статус Cian worker и подготовка переноса в основной каталог

Ранее обновлены:
- `README.md` — навигация и handoff;
- `LOCAL_WORKER_INTEGRATION.md` — результаты локальной проверки Cian, 8 фото, две VK-подготовки и формат цены;
- `GIT_STATE.md` — локальные ветки и правила Git;
- `RISKS_AND_TODO.md` — план переноса и риски;
- `SESSION_HANDOFF_2026-11-07.md` — handoff предыдущей контрольной точки.

Подтверждённые результаты временной копии:
- полный тестовый набор: 29 passed, 20 subtests passed;
- карточка Cian через Playwright: HTTP 200, 8 фото;
- обе VK-подготовки сохранили 8 фото;
- Telegram/VK вызовы замоканы;
- формат цены: `18 000 руб./мес.` → `💎 18000 ₽`;
- реальных Telegram/VK отправок и production worker run не было.

## 2026-11-06 — обновление после локальной подготовки integration worktree

Обновлены:
- `LOCAL_WORKER_INTEGRATION.md`;
- `GIT_STATE.md`;
- `RISKS_AND_TODO.md`;
- `README.md`;
- добавлен `SESSION_HANDOFF_2026-11-06.md`.

Подтверждено выводами PowerShell пользователя:
- новая рабочая копия: `D:\БОТ\GITgabClone\vk-to-telegram-integration`;
- ветка: `cian-local-worker-integration-local`;
- локальный merge-коммит: `8a4e746`;
- compare `origin/main...HEAD`: 0 behind / 21 ahead;
- виртуальная среда Python 3.14.6 создана;
- зависимости установлены, `pip check` без ошибок;
- py_compile без ошибок;
- pytest: 13 passed, 3 subtests passed.

Не выполнялись: push интеграционной ветки, PR, merge интеграционного кода в main, Render deploy, реальный Telegram E2E и VK publish.

## 2026-11-06 — первая модульная структура

Создана папка `docs/project-context/` на отдельной ветке `docs/project-context-2026-11-06`.

Созданы README, ARCHITECTURE, AVITO_CIAN, LOCAL_WORKER_INTEGRATION, QUEUE_WORKER, VK_WORKFLOWS, LOCAL_SETUP, GIT_STATE, RISKS_AND_TODO и CHANGELOG.

Это документация, не изменение исходного кода. Существующий `PROJECT_CONTEXT_V1.md` в корне не переписывался автоматически.
