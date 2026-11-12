# Project Context — навигация для следующих сессий

Дата актуализации: **2026-11-12**.

Эта папка — единая техническая документация проекта. Начинать с этого README, затем открывать тематические документы. При расхождении старых handoff и текущего состояния приоритет у актуального GitHub main, затем у текущего кода и свежих проверок.

## Текущая контрольная точка

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- **Главная и авторитетная ветка: main.**
- В handoff от 2026-11-12 записано, что после PR #31 кодовый commit main — `7d41641b0d2ee5be3395bf6fe08b6271dbb386f6`. Однако непосредственная проверка GitHub API перед созданием этого документа вернула для ветки `main` HEAD `836131276133699546b552ae7c1cd4ce38c9bc24` (`Fix Cian listing description extraction`). Это расхождение между исторической записью и фактическим ref требует проверки локальным `git fetch origin`/`git log`; не делать вывод о синхронности локальной копии и не выбирать базу feature-ветки, пока не сверены актуальные refs. Интеграция shared worker PR #30 — `59df5d5`.
- PR [#30](https://github.com/KiraFox777/vk-to-telegram/pull/30) — shared Avito/Cian worker — влит в main.
- PR [#31](https://github.com/KiraFox777/vk-to-telegram/pull/31) — Fix Cian studio room detection — влит в main.
- Render service vk-to-telegram-1: https://vk-to-telegram-1.onrender.com. После merge выполнен ручной deploy commit 59df5d5; Render сообщил LIVE.
- Реальная проверка Cian после deploy: два объявления подряд прошли обработку; первое — 9/9 фото, второе — 6/6 фото; Telegram-поток и отправка в VK database workflow сработали.
- Это подтверждает успешный E2E-сценарий на этих двух карточках, но не гарантирует разбор всех вариантов разметки Cian.
- Дополнительно PR #31 исправил определение студии; CI прошёл, локальный `tests/test_cian_parser.py` — 4 passed, а повторная реальная обработка объявления 336109256 в Telegram показала `🏠 Студия`.
- Следующий незавершённый этап: реальный тест Avito через тот же worker. Перед ним пользователь должен выключить VPN и явно подтвердить готовность.
- Отдельная следующая задача для Cian — постоянный видимый Chrome через CDP и отдельный профиль `D:\БОТ\CianParserProfile`. Это пока **план архитектуры, не реализованный CDP-код**. Подробности и критерии готовности: [CIAN_CDP_ARCHITECTURE.md](CIAN_CDP_ARCHITECTURE.md).
- Коммит `36d9ba6` в ветке `avito-worker-main` меняет профиль Cian с общего `AvitoParserProfile` на `CianParserProfile`. На момент фиксации плана он не был подтверждён как влитый в `main`; не считать его частью main без повторной проверки.

## Самое важное: где делать изменения

1. Код проекта находится в GitHub-репозитории KiraFox777/vk-to-telegram.
2. Изменения исходного кода готовить в локальном клоне D:\БОТ\GITgabClone\vk-to-telegram, но сначала проверить, что локальная копия синхронизирована с origin/main. Не считать старую локальную ветку avito-worker-main автоматически актуальной.
3. Каждую новую задачу разработки начинать от свежего main: создать отдельную feature-ветку от origin/main, внести узкие изменения, выполнить относящиеся тесты и открыть PR в main.
4. После проверки и merge PR ветка main становится источником следующего изменения. Не вести параллельную самостоятельную историю в старой ветке.
5. Render deploy — отдельный шаг после merge в main. В текущей конфигурации deploy выполнялся вручную; не предполагать, что merge сам автоматически развернул код.

Подробная схема и **приоритетный метод исправлений GitHub → локальная папка** — [GIT_STATE.md](GIT_STATE.md).

## Документы по теме

| Задача | Документ |
|---|---|
| Общая архитектура и маршрут объявления | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Парсеры Avito/Cian, Chrome, Playwright, фото, CAPTCHA | [AVITO_CIAN.md](AVITO_CIAN.md) |
| **План постоянного Chrome Cian через CDP (следующая задача)** | [CIAN_CDP_ARCHITECTURE.md](CIAN_CDP_ARCHITECTURE.md) |
| Как устроена интеграция shared worker | [LOCAL_WORKER_INTEGRATION.md](LOCAL_WORKER_INTEGRATION.md) |
| Render API, очередь и статусы | [QUEUE_WORKER.md](QUEUE_WORKER.md) |
| Две независимые VK-панели | [VK_WORKFLOWS.md](VK_WORKFLOWS.md) |
| Локальные Windows-пути, процессы и команды | [LOCAL_SETUP.md](LOCAL_SETUP.md) |
| Ветки, PR, merge, локальная папка и Render | [GIT_STATE.md](GIT_STATE.md) |
| Текущие риски и следующие задачи | [RISKS_AND_TODO.md](RISKS_AND_TODO.md) |
| История изменений | [CHANGELOG.md](CHANGELOG.md) |
| Итог последнего этапа | [SESSION_HANDOFF_2026-11-12.md](SESSION_HANDOFF_2026-11-12.md) |

## Что вошло в интеграцию PR #30

- Avito и Cian используют одну очередь и один локальный worker.
- Cian больше не парсится непосредственно в Render webhook: ссылка ставится в очередь, а страница открывается локальным Chrome через Playwright.
- Worker выбирает парсер по hostname: Avito или Cian.
- Render API защищён LOCAL_SERVER_SECRET; worker использует заголовок X-Local-Secret.
- Добавлены конфигурационные ограничения для адреса Render и явного разрешения production worker.
- В очереди реализованы guarded transitions и резервирование отправки, чтобы не начинать повторную внешнюю доставку параллельно.
- Результат парсинга содержит поля объявления и фото в Base64; worker передаёт не более 10 фото.
- Сохранены две независимые VK-панели: подготовка поста на стену и добавление в базу VK.
- В VK workflow добавлены площадь, этаж, этажность, залог, предоплата, коммунальные платежи и телефон собственника.
- Добавлена нормализация цены, чтобы варианты вроде «18 000 руб./мес.» отображались как «18000 ₽».
- Добавлены routing/worker/queue/parser/VK tests и GitHub Actions workflow.

## Локальная структура и важные пути

- Основной локальный каталог: D:\БОТ\GITgabClone\vk-to-telegram.
- Виртуальное окружение: .venv\Scripts\python.exe.
- Секреты и адреса локального worker: корневой .env (не публиковать).
- Запуск worker: start_worker.bat; остановка: stop_worker.bat.
- Worker: avito_worker.py; очередь на Render: avito_queue.py.
- Chrome executable: C:\Program Files\Google\Chrome\Application\chrome.exe.
- Профиль Avito: D:\БОТ\AvitoParserProfile.
- Профиль Cian для целевой CDP-схемы: D:\БОТ\CianParserProfile (путь уже подготовлен локально и упомянут в отдельной ветке; проверить перед запуском).
- Логи worker: logs\render_transfer.log; диагностика браузера: logs\avito_diagnostics.log.
- Диагностические HTML/screenshot Avito: avito_page.html, avito_page.png в рабочей директории, если parser их создал.
- Worker — отдельный процесс на Windows, не Flask-сервер Render.

## Правила безопасной работы

- Перед любым изменением получить свежий git status --short --branch, проверить ветку и сравнение с origin/main.
- Не выполнять reset --hard, clean, force push, массовый staging или удаление backups/untracked-файлов.
- Не перезаписывать целиком app.py, vk_workflow.py, vk_database.py без анализа конкретного diff.
- Не менять Youla в рамках задач Avito/Cian.
- Не запускать два worker одновременно с одним Chrome profile.
- CAPTCHA решается только вручную в видимом Chrome; автоматический обход не реализовывать.
- CDP для Cian должен слушать только 127.0.0.1, не открывать порт 9223 наружу.
- Не раскрывать .env, токены, секреты и персональные данные.
- Не публиковать пост на стену VK без отдельного подтверждения пользователя.
- Не запускать production worker, реальные внешние отправки и Render deploy без явного разрешения.
- Перед реальным тестом Avito обязательно сказать: **«⚠️ Перед запуском теста Avito — ВЫРУБИ VPN!»** и дождаться подтверждения пользователя.

## Важное замечание о старых документах

Handoff от 6, 7 и 11 ноября описывают промежуточные локальные этапы. В них встречается утверждение, что worker-код ещё не опубликован в GitHub main. Это было верно на момент тех записей, но устарело после merge PR #30 11 ноября. Текущая контрольная точка — этот README и SESSION_HANDOFF_2026-11-12.md.
