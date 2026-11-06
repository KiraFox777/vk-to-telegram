# Интеграция Avito + Cian через локальный worker

Дата обновления: **2026-11-06**

Документ разделяет состояние GitHub и фактические результаты на компьютере пользователя. Интеграционный код остаётся отдельной кандидатной веткой и **не перенесён в production main**.

## Контрольные точки Git

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram), private.
- Production-основа: GitHub `main`.
- Интеграционная удалённая ветка: [cian-local-worker-integration](https://github.com/KiraFox777/vk-to-telegram/tree/cian-local-worker-integration).
- Известный HEAD удалённой интеграционной ветки до локальной синхронизации: `8b33339bfb2e440710b9911d1279692ebd621b3a`.
- В локальном worktree создана ветка `cian-local-worker-integration-local` от `origin/cian-local-worker-integration`.
- В неё слит актуальный на момент синхронизации `origin/main`; локальный merge-коммит: `8a4e746` (`Merge latest main into local worker integration`).
- Последний предоставленный локальный compare: `git rev-list --left-right --count origin/main...HEAD` → **0 21** (0 позади main, 21 впереди).
- Последний предоставленный `git status`: рабочее дерево чистое; локальная ветка опережает `origin/cian-local-worker-integration` на 2 коммита.

Локальный merge-коммит **не отправлялся** в GitHub. Удалённая ветка не обновлялась. Это не merge интеграционного кода в main.

## Состав интеграции

В интеграционной ветке ранее были подготовлены:
- `.github/workflows/worker-integration-checks.yml`;
- `app.py`;
- `avito_parser.py`, `avito_parser_playwright.py`;
- `avito_worker.py`, `worker_config.py`;
- `cian_parser.py`;
- `vk_database.py`, `vk_workflow.py`;
- `tests/test_avito_queue.py`, `tests/test_worker_api.py`, `tests/test_worker_config.py`;
- изменения `.gitignore`.

Основная задумка: общий локальный worker для Avito/Cian, защищённые worker API, Playwright для Cian, сохранение Telegram-результата и независимости двух VK-панелей. Подробности реализации и ограничения ниже следует сверять с кодом перед изменениями.

## Что подтверждено текущей локальной сессией

Рабочая копия:
`D:\БОТ\GITgabClone\vk-to-telegram-integration`

Локальная ветка:
`cian-local-worker-integration-local`

Окружение и проверки:
- Создана локальная виртуальная среда `.venv` на **Python 3.14.6**.
- Установлены зависимости из `requirements.txt`.
- Отдельно установлен `pytest` (он не входил в установленный набор: первый запуск завершился сообщением `No module named pytest`).
- `python -m pip check` → **No broken requirements found**.
- `python -m py_compile app.py avito_worker.py worker_config.py` → завершилось без ошибок.
- `python -m pytest -q` → **13 passed, 3 subtests passed in 0.53s**.
- `.venv` создана в новой рабочей копии; старую рабочую папку и её окружение не заменяли.
- До этих проверок в новой копии проверено наличие `worker_config.py`, `avito_worker.py`, `app.py` и каталога `tests`.

Эти проверки подтверждают установку зависимостей, синтаксис трёх перечисленных модулей и прохождение текущего pytest-набора. Они **не подтверждают** запуск Flask, worker, Chrome/Playwright, доступ к реальным Avito/Cian, Telegram-доставку, работу VK-панелей или Render.

## Текущая точка остановки

Следующая команда уже была предложена, но её результат ещё не получен:

```powershell
Get-Content .\worker_config.py
```

Цель — проверить конфигурацию и защиту от случайного подключения локального worker к production. Перед отправкой вывода убедиться, что в файле нет секретов; значения секретов и содержимое `.env` не публиковать.

После проверки конфигурации нужно решить, как поднять **изолированный локальный тестовый endpoint и отдельную очередь**, чтобы не опрашивать production Render queue.

## Известная конфигурационная защита worker

По ранее изученной интеграции:
- `RENDER_SERVICE_URL` задаётся явно; автоматический выбор адреса сервера не используется.
- Удалённый endpoint должен использовать HTTPS; HTTP допускается только для localhost/loopback.
- Production URL `https://vk-to-telegram-1.onrender.com` блокируется, пока явно не разрешено `ALLOW_PRODUCTION_WORKER=true`.
- Worker API использует `X-Local-Secret`, значение берётся из `LOCAL_SERVER_SECRET`.

Перед запуском всё равно проверить фактический текущий `worker_config.py`. Не запускать worker против production URL во время локальной диагностики.

## Архитектурные ограничения и сохранение поведения

- Очередь `avito_queue.py` хранится в памяти процесса; рестарт Render может потерять задания.
- Один Chrome profile нельзя одновременно использовать несколькими процессами worker.
- CAPTCHA не обходить автоматически; если потребуется, проходить вручную.
- Сохранять прежнее поведение Avito.
- Две VK-панели остаются раздельными: подготовка публикации и подготовка записи в базу.
- Youla не менять.
- Диагностический результат Cian (challenge/CAPTCHA/нет карточки/неподтверждённый заголовок) не должен инициировать VK-подготовку.
- `WORKER_VK_ACTIONS_ENABLED=false` отключает два последующих VK-действия worker; это не глобальный выключатель всех VK-функций приложения.

## Что не выполнялось и не разрешено автоматически

- Локальный Flask app не запускался.
- Worker не запускался.
- Production Render queue не опрашивалась.
- Render не деплоился; настройки сервиса не менялись.
- Реальные Avito/Cian страницы через Playwright в этой новой рабочей копии не проверялись.
- Telegram end-to-end доставка не проверялась.
- VK-панели в реальном Telegram workflow не проверялись.
- Реальные объявления в VK не публиковались.
- Youla не менялась.
- Локальный merge-коммит не push-ился.
- PR не создавался; merge в main не выполнялся.

## Порядок дальнейшей работы

1. Проверить `worker_config.py` без раскрытия секретов.
2. Проверить только наличие нужных переменных окружения, не выводя значения.
3. Подготовить изолированный локальный endpoint с тестовым секретом и отдельной очередью.
4. Прогнать enqueue / claim / complete / fail, проверку `X-Local-Secret`, тестовый HTML Avito/Cian, diagnostic-only, фотографии и выключение VK-действий.
5. Только после этого отдельно согласовать запуск браузера/Playwright. Не использовать один профиль одновременно.
6. Затем отдельно согласовать тестовую Telegram-доставку и проверку двух VK-панелей.
7. Перед PR показать diff и результаты. Push ветки, PR, merge в main и Render deploy — отдельные действия, требующие явного согласия.

## Ранее выполненный CI

Ранее зафиксирован успешный GitHub Actions run:
[run #42279393150](https://github.com/KiraFox777/vk-to-telegram/actions/runs/42279393150), commit `8b33339bfb2e440710b9911d1279692ebd621b3a`.

Он проверял CI на GitHub runner. Это не заменяет локальные проверки текущего worktree и не является runtime/E2E проверкой.

## Правило для следующих сессий

Начинать с этого документа и [SESSION_HANDOFF_2026-11-06.md](SESSION_HANDOFF_2026-11-06.md). Считать `main` production-основой, а `cian-local-worker-integration-local` — локальной кандидатной веткой. Не делать push, PR, merge, deploy, внешнюю отправку или VK publish без отдельного разрешения.
