# Передача работы — 2026-11-12

## Контрольная точка

- Репозиторий: KiraFox777/vk-to-telegram.
- Главная ветка: main.
- Последний подтверждённый кодовый commit после PR #31: `7d41641b0d2ee5be3395bf6fe08b6271dbb386f6` (`7d41641`); затем добавлены документационные commits.
- PR #30 (shared worker) и PR #31 (Cian studio detection) merged.
- PR #30 merged: https://github.com/KiraFox777/vk-to-telegram/pull/30.
- Render service vk-to-telegram-1 развернул этот commit; статус LIVE.
- Документация project-context обновлена отдельными commits после интеграции.

## Что сделано

Общая интеграция Avito/Cian worker в PR #30:
- Telegram webhook в app.py направляет оба источника в одну очередь.
- Cian больше не парсится напрямую на Render.
- Локальный avito_worker.py забирает jobs с Render, выбирает Avito/Cian parser по hostname, открывает браузер через Playwright/Chrome и передаёт результат обратно.
- Очередь avito_queue.py использует pending/processing/sending/done/error и атомарные переходы.
- Worker API защищён LOCAL_SERVER_SECRET.
- worker_config.py требует явный RENDER_SERVICE_URL, HTTPS для удалённого сервера и opt-in ALLOW_PRODUCTION_WORKER=true для production.
- Фотографии передаются Base64, максимум 10.
- VK wall workflow и VK database workflow остаются независимыми.
- Добавлены поля площади, этажа, этажности, залога, предоплаты, коммунальных платежей и телефона собственника.
- Добавлены tests и GitHub Actions workflow.

PR #30 затронул:
.github/workflows/tests.yml, .gitignore, app.py, avito_parser.py, avito_parser_playwright.py, avito_queue.py, avito_worker.py, cian_parser.py, start_worker.bat, stop_worker.bat, tests/test_avito_queue.py, tests/test_avito_worker.py, tests/test_cian_parser.py, tests/test_vk_workflow_worker_fields.py, tests/test_worker_api.py, tests/test_worker_config.py, tests/test_worker_routing.py, vk_database.py, vk_workflow.py, worker_config.py.

## Проверки

- PR CI: 52 passed, 20 subtests passed; py_compile прошёл.
- После deploy выполнены два реальных Cian E2E теста:
  1. 1-комнатная квартира, 16 000 ₽/мес., 41 м² — 9/9 фото.
  2. Студия, 14 000 ₽/мес., 28 м² — 6/6 фото.
- Render logs подтвердили оба enqueue, claim и complete с HTTP 200; в выбранном интервале error/warning записей не было.
- В Telegram пришли карточки/фото и VK action prompts; отправка в VK database workflow отмечена ботом.
- Публичная публикация поста на стене VK не подтверждена и не должна подразумеваться.
- Баг с определением студии исправлен в PR #31; подробности ниже.

## Исправление Cian: студия ошибочно определялась как однокомнатная

- Исходное объявление: https://penza.cian.ru/rent/flat/336109256/.
- Фактическая проблема: заголовок объявления «Сдаётся студия», но Telegram-карточка показывала «Комнаты: 1-комнатная квартира».
- Ветка GitHub: `fix/cian-studio-room-detection`, создана от свежего main.
- PR [#31](https://github.com/KiraFox777/vk-to-telegram/pull/31) изменил `cian_parser.py` и `tests/test_cian_parser.py`; CI успешно завершился.
- Исправление: заголовок конкретного объявления (og:title → twitter:title → title) используется для определения студии; `ё` приводится к `е`; при совпадении устанавливается `rooms = "Студия"`; старый числовой regex остаётся fallback.
- Regression test: заголовок студии плюс постороннее упоминание «1-комнатная квартира» в тексте похожих объявлений. Тест гарантирует, что посторонний текст не переопределяет студию.
- PR #31 влит в main, merge commit `7d41641b0d2ee5be3395bf6fe08b6271dbb386f6`.
- Локальная ветка: `avito-worker-main`; в рабочей папке были многочисленные пользовательские изменения/untracked-файлы. Полный pull/merge не делали.
- Выполнен `git fetch origin main`, проверено, что локальный `cian_parser.py` не был изменён Git; версии сравнили через временную копию из `origin/main`.
- Перед заменой создан backup `cian_parser.py.bak-before-studio-fix`; перенесён только `cian_parser.py`.
- Локальный тест `pytest tests/test_cian_parser.py -q`: **4 passed**, одно стороннее предупреждение AnyIO о deprecated `CallSpec2`.
- Повторный реальный Telegram результат для объявления 336109256: заголовок «Сдаётся студия», карточка `🏠 Студия`; цена 14 000 ₽, 28 м², этаж 1/16, адрес и финансовые поля на месте. Бот сообщил, что объявление уже отправлено в VK database и повторный черновик не создан.
- Render не обновлялся; для этого локального Cian parser fix он не нужен.

## Приоритетный метод для следующих багфиксов

Сначала отдельная GitHub feature-ветка от свежего `main` → узкий кодовый фикс + regression test → CI → PR → merge в main. Затем отдельно в локальной папке: проверить ветку и `git status`, сохранить незакоммиченные изменения, `git fetch origin main`, сравнить конкретный файл с `origin/main`, сделать backup и перенести только проверенный файл, запустить локальные тесты. Не делать pull/merge старой локальной ветки целиком, если там есть пользовательские изменения. Render deploy рассматривать отдельно и только для Render-side изменений.

## Следующий шаг

Реальный тест Avito через общий worker. Обязательное правило: до запуска написать пользователю ровно «⚠️ Перед запуском теста Avito — ВЫРУБИ VPN!» и дождаться явного подтверждения, что VPN выключен. После этого запросить ссылку, если её ещё нет. Не запускать тест раньше подтверждения.

## Локальные пути и важное различие

Основной локальный каталог пользователя: D:\БОТ\GITgabClone\vk-to-telegram.
Ветка, которую ранее использовали для интеграционных локальных изменений: avito-worker-main. Её текущее состояние после merge PR #30 неизвестно без свежего git status. Не продолжать в ней вслепую.
Исходная интеграционная копия ранее: D:\БОТ\GITgabClone\vk-to-telegram-integration.
Review worktree ранее: D:\БОТ\GITgabClone\vk-to-telegram-merge-review.
Считать эти два дополнительных каталога историческими рабочими копиями; не удалять их или backups без инвентаризации и согласия.

Перед дальнейшей разработкой:
1. В PowerShell перейти в D:\БОТ\GITgabClone\vk-to-telegram.
2. Выполнить git status --short --branch, git branch --show-current, git fetch origin, git status -sb, git log -1 --oneline.
3. Не стирать локальные изменения. Сравнить текущую ветку и файлы с origin/main.
4. Для следующей задачи создать feature branch от актуального origin/main.
5. Изменения делать в этом локальном каталоге, PR направлять в GitHub main.
6. После merge отдельно согласовать/проверить Render deploy.

## Локальные worker-файлы

- avito_worker.py — worker/poller.
- avito_queue.py — серверная in-memory очередь.
- worker_config.py — конфигурация Render URL и production guard.
- avito_parser.py — Avito parser.
- avito_parser_playwright.py — Chrome/Playwright loader для обоих сайтов.
- cian_parser.py — Cian HTML parser.
- start_worker.bat / stop_worker.bat — запуск/остановка worker.
- .venv\Scripts\python.exe — виртуальное окружение.
- .env — секреты; не показывать содержимое.
- Chrome: C:\Program Files\Google\Chrome\Application\chrome.exe.
- Persistent profile: D:\БОТ\AvitoParserProfile.
- logs\render_transfer.log и logs\avito_diagnostics.log — диагностические логи.

Не запускать два worker с одним Chrome profile. CAPTCHA только вручную в видимом Chrome. Не менять Youla. Не публиковать VK пост автоматически.

## Правила безопасности и процесса

- Сначала read-only диагностика и свежий diff.
- Не использовать reset --hard, clean, force push, массовый git add.
- Не удалять backups/untracked-файлы.
- Не раскрывать .env.
- Реальные Telegram/VK действия, production worker и Render deploy требуют отдельного явного разрешения.
