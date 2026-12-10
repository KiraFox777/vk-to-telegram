# Локальная Windows-среда: пути, процессы и команды

Дата актуализации: **2026-11-12**.

## Основная папка проекта

Подтверждённый пользователем путь:

D:\БОТ\GITgabClone\vk-to-telegram-main

Именно эту папку использовать как основную локальную clone/workspace проекта. На контрольной точке после миграции ветка main была синхронизирована с GitHub commit 7482585, рабочее дерево чистое. Затем документация была обновлена напрямую в GitHub отдельными commits. Перед следующей разработкой сначала проверить status и выполнить fast-forward синхронизацию локальной папки. Прежняя папка D:\БОТ\GITgabClone\vk-to-telegram оставлена резервной копией — не продолжать в ней работу.

GitHub repository: KiraFox777/vk-to-telegram; authoritative branch: main.

## Где лежат основные файлы

| Путь относительно корня проекта | Назначение |
|---|---|
| app.py | Flask app, Telegram webhook, Render API и VK routing |
| avito_queue.py | Очередь задач на Render (in-memory) |
| avito_worker.py | Отдельный локальный worker/poller |
| avito_parser.py | Парсер Avito |
| avito_parser_playwright.py | Playwright + видимый Chrome для Avito и Cian |
| cian_parser.py | Разбор HTML/полей Cian и обработка фото |
| worker_config.py | Проверка конфигурации адреса Render/production |
| vk_workflow.py | Первая VK-панель: подготовка поста на стену |
| vk_database.py | Вторая VK-панель: добавление объявления в базу VK |
| youla_parser.py | Существующая отдельная обработка Youla |
| tests/ | Тесты очереди, worker API, routing, Cian и VK fields |
| .github/workflows/tests.yml | GitHub Actions CI |
| docs/project-context/ | Эта техническая документация |
| desktop_app.py | GUI-панель управления локальным сервером, Worker и Throne CLI |
| local_server.py | Локальный Flask-сервер: /health и защищённый /test-avito |
| start_server.bat / stop_server.bat | Запуск/остановка локального сервера |
| start_worker.bat | Запуск локального worker |
| stop_worker.bat | Остановка worker |
| .env | Локальные секреты и конфигурация; не публиковать |

## Python и зависимости

Виртуальное окружение проекта: .venv\Scripts\python.exe.
Зависимости проекта описаны в requirements.txt. Не заменять requirements без проверки совместимости Render и локального Windows worker.

## Worker: запуск и остановка

Запуск:

```powershell
Set-Location "D:\БОТ\GITgabClone\vk-to-telegram-main"
.\start_worker.bat
```

BAT проверяет наличие .venv\Scripts\python.exe и .env, затем запускает:

```powershell
.\.venv\Scripts\python.exe -u .\avito_worker.py
```

Остановка:

```powershell
.\stop_worker.bat
```

Остановка BAT завершает найденные процессы avito_worker.py через Stop-Process -Force. Это принудительное завершение; не останавливать worker посреди обработки, если можно дождаться завершения задания.

**Не запускать второй worker с тем же Chrome profile.** Один локальный worker использует один persistent Chrome profile для обоих сайтов.

## Переменные окружения worker

Имена, которые используются кодом (значения не копировать в документы/чат):

- RENDER_SERVICE_URL — обязательный адрес Render API.
- LOCAL_SERVER_SECRET — общий секрет для worker API, передаётся заголовком X-Local-Secret.
- ALLOW_PRODUCTION_WORKER — явное разрешение на production URL; без opt-in worker блокирует подключение к production.
- AVITO_WORKER_POLL_SECONDS — интервал опроса, по умолчанию 2 секунды; Worker ограничивает значение диапазоном 1–3 секунды.
- `AVITO_SAVE_PAGE_DIAGNOSTICS` — явное включение сохранения HTML/screenshot Avito; по умолчанию выключено.
- `AVITO_DIAGNOSTICS_DIR` — обязательная локальная директория для диагностических файлов; без неё сохранение не выполняется.
- WORKER_VK_ACTIONS_ENABLED — включает/отключает вызов VK-панелей при завершении worker job (серверная настройка Render).

Не печатать содержимое .env, не вставлять токены и секреты в логи/документы. При диагностике показывать только наличие переменной или факт корректной настройки, не её значение.

## Chrome и профиль

Проверенная конфигурация avito_parser_playwright.py:
- По умолчанию Playwright выбирает установленный Google Chrome через `channel="chrome"`; overrides: `AVITO_CHROME_EXECUTABLE_PATH` или `AVITO_CHROME_CHANNEL`.
- Общий persistent profile: D:\БОТ\AvitoParserProfile.
- headless=False, браузер видимый, locale ru-RU.
- CAPTCHA/anti-bot challenge разрешается только вручную в этом окне.
- Не открывать второй worker с тем же profile; Chrome может заблокировать профиль.

## Логи и диагностические артефакты

Worker создаёт:
- logs\render_transfer.log — polling/передача, обработка задач, ошибки и фото Cian;
- logs\avito_diagnostics.log — диагностика Playwright loader;
- `avito_page.html` и `avito_page.png` — только при одновременном opt-in `AVITO_SAVE_PAGE_DIAGNOSTICS=1` и заданном `AVITO_DIAGNOSTICS_DIR`; по умолчанию не создаются.

Эти логи и HTML могут содержать URL объявлений и личные данные. Не публиковать их без очистки. Не удалять диагностические файлы и backups без согласования.

## Render

- Service: vk-to-telegram-1.
- URL: https://vk-to-telegram-1.onrender.com.
- Dashboard: https://dashboard.render.com/web/srv-d90ja4btqb8s73ft58a0.
- Render app работает отдельно от Windows worker. Перезапуск локального worker не перезапускает Render app и наоборот.

## Историческая граница GitHub main на commit 59df5d5

На старом commit 59df5d5 локальные вспомогательные файлы `local_server.py` и BAT-файлы локального диагностического сервера ещё не входили в дерево main. В последующих коммитах переноса desktop-инфраструктуры они добавлены в main; актуальный контрольный commit — 7482585.


## Desktop panel и EXE (проверено 2026-11-12)

### Исходники и сборка

- GUI исходник: `desktop_app.py` (PySide6).
- Основной spec: `VKTelegramPanel.spec`; дополнительные варианты сборки: `FomBot.spec`, `FomBotDebug.spec`, `FomBotDiag.spec`, `FomBotFinal.spec`.
- Иконки: `FomBot.ico`, `FomBot_icon.png`.
- Throne CLI включён в сборку из `tools/thronectl/unpacked/thronectl-v0.2.0-windows-amd64/thronectl.exe`.
- EXE собран командой:
  ```powershell
  & ".\.venv\Scripts\pyinstaller.exe" --noconfirm --distpath dist_migration --workpath build_migration VKTelegramPanel.spec
  ```
- Результат: `dist_migration\VKTelegramPanel\VKTelegramPanel.exe` и соседний каталог `_internal` (onedir).

### Важное ограничение EXE

Это GUI-launcher, а не полностью автономный portable-пакет со встроенным Python-проектом. EXE ищет корень проекта вверх от своей папки и ожидает рядом доступную структуру:
- `.venv\Scripts\python.exe`;
- `local_server.py`, `avito_worker.py` и остальные исходники;
- корневой `.env`;
- `tools\thronectl\...\thronectl.exe`.

Не перемещать один EXE отдельно от проекта. Для запуска из текущего расположения используется собранная папка внутри `dist_migration`.

### Проверенные возможности

- EXE запускается.
- Через GUI успешно запускались локальный Flask-сервер и Worker.
- Локальный сервер отвечал на `http://127.0.0.1:5050/health` со статусом `server=home, status=ok`.
- Worker подключался к Render и опрашивал очередь с интервалом 10 секунд.
- Throne CLI отображал статус установленного клиента; управление оставлено ручным (ВКЛ/ВЫКЛ/СТАТУС), автоматическое переключение VPN не добавлять.
- При остановке процессов Qt один раз сообщил `ProcessError.Crashed` / exit code 62097 после terminate/kill; сервер после остановки перестал отвечать. Это второстепенное сообщение GUI, не блокирующее проверенный запуск; не отвлекаться на исправление, пока нет практической проблемы.

### Python environment

- Python: 3.14.6 (Windows x64).
- Виртуальная среда: `.venv`.
- Проверенные дополнительные пакеты: PySide6 6.12.0, PyInstaller 6.22.3, pytest 9.2.0; Playwright 1.62.0.
- `pip check`: `No broken requirements found`.
- Полный тестовый набор: `56 passed, 20 subtests passed`.
- Chromium Playwright smoke check: запуск успешен. Сам Avito parser использует установленный Google Chrome по указанному выше пути.

### Локальный сервер

- `local_server.py` слушает `127.0.0.1:5050`.
- `GET /health` — проверка состояния.
- `POST /test-avito` — локальная диагностическая точка, защищённая `LOCAL_SERVER_SECRET`.
- Секрет хранится только в `.env`; не выводить его значение и не добавлять в Git.
- Для управления сервером доступны `start_server.bat` и `stop_server.bat`; Worker управляется отдельными `start_worker.bat` / `stop_worker.bat`.

### Git ignore

Обновлённый корневой `.gitignore` исключает `.env`, виртуальные окружения, логи, backup-файлы, pytest cache, PyInstaller build/dist каталоги, `i-am-not-a-robot/` и локальные HTML/PNG диагностические артефакты. Сам каталог `i-am-not-a-robot` перенесён в новую папку как локальный вспомогательный материал, но в Git не добавлялся.


## 2026-11-30 — staging Worker для второго Telegram-бота

- Не использовать текущий start_worker.bat для staging: он загружает стандартный .env.
- Создать локальный .env.staging копированием .env.staging.example, заполнить отдельный staging LOCAL_SERVER_SECRET, совпадающий с test Render, и не коммитить файл.
- Запускать staging только через start_worker_staging.bat; launcher выставляет WORKER_ENVIRONMENT=staging и WORKER_ENV_FILE=.env.staging. При отсутствии файла Worker завершается, не читая .env.
- Для текущего Frankfurt test bot/queue Staging Render URL: https://vk-to-telegram-test-fra.onrender.com. Старый Oregon URL https://vk-to-telegram-test.onrender.com разрешён только для отдельно обслуживаемого Oregon staging контура. Worker должен опрашивать тот же Render service, которому принадлежит webhook/queue.
- Avito profile: D:\KiraF-Staging\AvitoChromeProfile; Cian profile: D:\KiraF-Staging\CianChromeProfile; staging Cian launcher: start_cian_chrome_staging.bat, CDP 127.0.0.1:9224.
- Production profiles D:\БОТ\AvitoParserProfile / D:\БОТ\CianParserProfile и production BAT-файлы не использовать для staging и не менять.
- TG_BOT_TOKEN локальному Worker не нужен. Не печатать значения .env / .env.staging.


---

## Актуальная staging-копия — 2026-12-01

Для текущей разработки второго бота и PostgreSQL team queue используется отдельная локальная staging clone:

`D:\БОТ\GITgabClone\KiraF-Staging\vk-to-telegram-staging`

- Ветка: `feature/postgres-foundation`.
- Worker запускать только через `start_worker_staging.bat`; он явно выбирает `.env.staging`.
- Реальный `.env.staging` не читать и не публиковать.
- Staging Avito/Cian Chrome profiles: `D:\KiraF-Staging\AvitoChromeProfile` и `D:\KiraF-Staging\CianChromeProfile`; Cian CDP — loopback `127.0.0.1:9224`.
- Текущий Frankfurt staging Render: `https://vk-to-telegram-test-fra.onrender.com`; legacy Oregon staging: `https://vk-to-telegram-test.onrender.com` только при отдельном владельце webhook/queue. Staging PostgreSQL — отдельная Aiven `proba-postgres-test/defaultdb`.
- Перед локальной работой проверять `git status -sb`, ветку и HEAD. Не делать reset/clean и не терять незакоммиченные изменения.

Production clone `D:\БОТ\GITgabClone\vk-to-telegram-main` имеет отдельную защитную контрольную точку и локальные незакоммиченные изменения в Cian-файлах и BAT-файлах; её не переключать, не очищать и не использовать для staging-разработки. Старая папка `D:\БОТ\GITgabClone\vk-to-telegram` остаётся резервной копией.

После 2026-12-01 успешный реальный E2E Avito → PostgreSQL queue → local staging Worker → Telegram описан в [STAGING_E2E_AND_HANDOFF_2026-12-01.md](STAGING_E2E_AND_HANDOFF_2026-12-01.md).


## One-command staging preflight — 2026-12-10

A read-only PowerShell preflight is available at `scripts/staging_preflight.ps1`. From the project root, run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\staging_preflight.ps1
```

It checks `.env.staging` without printing values, verifies the staging-only endpoint/database/profile settings, checks the Frankfurt `/health` endpoint and local Cian CDP port 9224, warns about any existing Worker process, and runs the focused CIAN/staging configuration tests. It also opens the approved staging Aiven database and performs a read-only count of job statuses; if pending/processing/sending jobs exist or the DB cannot be checked, it blocks Worker start. It does not start Chrome or Worker, claim queue jobs, send Telegram messages, or call VK.
