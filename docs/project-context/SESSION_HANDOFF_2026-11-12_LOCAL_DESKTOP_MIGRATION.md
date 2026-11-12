# Передача работы — 2026-11-12: новая локальная папка, desktop panel и EXE

## Контрольная точка

- Репозиторий: [KiraFox777/vk-to-telegram](https://github.com/KiraFox777/vk-to-telegram).
- Главная ветка: `main`.
- Кодовый commit после локальной миграции: `7482585ecebcf901d05e243ee283d887b2756bcd`; на нём пользователь проверил `git status -sb` → `## main...origin/main` (чисто и синхронизировано).
- После этого документы в `docs/project-context/` были обновлены напрямую в GitHub отдельными commits. Текущий GitHub main HEAD: `8edee307a0cf9e8b4094be3c61da3872613eb691`.
- Локальный clone на ПК остался на `7482585` и теперь отстаёт только на документационные commits; перед следующей разработкой нужно проверить чистоту и выполнить fast-forward обновление с origin/main.
- Два новых коммита отправлены в GitHub:
  - `cd01c39` — `Add desktop panel and local worker server`;
  - `Add local server start and stop scripts` — добавлены `start_server.bat` и `stop_server.bat`.
- Push с первого раза получил HTTP 408. Проверка показала, что remote ещё оставался на `9d28e44`. Повторный `git push origin main` прошёл успешно: `9d28e44..7482585 main -> main`.
- Старый локальный каталог `D:\БОТ\GITgabClone\vk-to-telegram` сохранён как резервная копия. Новая основная папка: `D:\БОТ\GITgabClone\vk-to-telegram-main`. Новую работу вести только в новой папке.

## Цели проекта, которые остаются неизменными

1. Пользователь отправляет в Telegram ссылку на объявление Avito, Cian или Youla.
2. Для Avito/Cian Render принимает ссылку и ставит задание в общую очередь; локальный Windows Worker забирает задание и открывает страницу через Chrome/Playwright.
3. Worker получает поля объявления и фотографии, возвращает результат в Telegram. Поддержка Youla и её существующие обработчики должны сохраняться.
4. Пользователь может подготовить пост VK, увидеть/отредактировать черновик и отдельно подтвердить публикацию.
5. Вторая VK-панель добавляет объявление в базу VK независимо от workflow публикации поста на стене.
6. **Автоматическая публикация поста на стене VK запрещена.** Нужна отдельная команда/подтверждение пользователя.
7. Сохранить рабочие Avito, Cian, Youla, обе VK-панели и ручное управление Throne. Не допускать автоматического включения/выключения VPN.

## Что было сделано в новой папке

### 1. Новая локальная копия

- Новая папка создана как отдельный clone GitHub main.
- Старую папку не удаляли и не перезаписывали — она остаётся backup.
- Скопированы и проверены SHA256 ключевых локальных файлов: `local_server.py`, `start_server.bat`, `stop_server.bat`, `desktop_app.py`, `start_worker.bat`, `stop_worker.bat`, Throne CLI.
- Папка `i-am-not-a-robot` перенесена как есть, но в Git не добавлялась и в текущий workflow не интегрировалась.
- Скопирован локальный `.env`; его содержимое не показывать и не публиковать.
- Chrome profiles сохранены отдельно; не удалять, не пересоздавать и не запускать два Worker на одном профиле.

### 2. Python environment и зависимости

- Python: **3.14.6**, Windows x64.
- Виртуальная среда: `.venv\Scripts\python.exe`.
- Установлены зависимости из `requirements.txt`, а также:
  - PySide6 6.12.0;
  - PyInstaller 6.22.3;
  - pytest 9.2.0.
- Playwright 1.62.0 установлен; smoke test запуска Chromium прошёл.
- `pip check` → `No broken requirements found`.
- Полный тестовый набор: **56 passed, 20 subtests passed**.

### 3. Desktop panel

Добавлены:
- `desktop_app.py` — PySide6 GUI управления локальным сервером, Worker и Throne CLI;
- `local_server.py` — локальный Flask server;
- `start_server.bat` / `stop_server.bat`;
- иконки `FomBot.ico`, `FomBot_icon.png`;
- spec-файлы `FomBot.spec`, `FomBotDebug.spec`, `FomBotDiag.spec`, `FomBotFinal.spec`, `VKTelegramPanel.spec`;
- `tools/thronectl/unpacked/thronectl-v0.2.0-windows-amd64/` с `thronectl.exe`, LICENSE и README.

В `.gitignore` добавлены:
- `*.bak-*`;
- `.pytest_cache/`;
- PyInstaller каталоги `build/`, `dist/`, `build_migration/`, `dist_migration/`;
- `i-am-not-a-robot/`;
- локальные диагностические HTML/PNG артефакты.

### 4. Изменение VK database editor

В `vk_database.py` добавлен fallback для телефона собственника: если `owner_phone` пустой, использовать `phone`:

```python
elif key == "owner_phone":
    value = str(draft.get("owner_phone") or draft.get("phone") or "").strip()
```

Это изменение прошло полный локальный набор тестов.

## EXE: сборка, расположение и ограничения

Сборка выполнялась командой:

```powershell
& ".\.venv\Scripts\pyinstaller.exe" --noconfirm --distpath dist_migration --workpath build_migration VKTelegramPanel.spec
```

Результат:

```
dist_migration\VKTelegramPanel\VKTelegramPanel.exe
dist_migration\VKTelegramPanel\_internal\...
```

Это **onedir GUI launcher**, не автономный EXE со встроенным Python-проектом. Код ищет корень проекта, поднимаясь от `sys.executable`, и проверяет наличие:
- `.venv\Scripts\python.exe`;
- `local_server.py`.

Для полноценной работы рядом в корне проекта должны оставаться `.env`, `.venv`, `avito_worker.py`, `local_server.py`, остальные Python-модули и `tools`. Не перемещать один EXE отдельно от этой структуры.

EXE был успешно запущен. Через GUI пользователь запускал и локальный сервер, и Worker; оба стартовали. После остановки GUI показал `QProcess.ProcessError.Crashed` / exit code 62097 после terminate/kill; затем health check перестал подключаться, то есть сервер остановился. Это второстепенное сообщение Qt, не блокирующее проверенный запуск. Не отвлекаться на него, пока остановка реально работает и пользователь не сообщает о практической проблеме.

## Локальный сервер и Worker

- Local server: `127.0.0.1:5050`.
- `GET /health` вернул:
  ```
  server status
  home   ok
  ```
- `POST /test-avito` защищён `LOCAL_SERVER_SECRET`; не выводить секрет.
- Worker запускался через `start_worker.bat` и через GUI.
- Worker сообщил Render URL и polling interval 10 seconds.
- Локальный сервер и Worker — отдельные процессы; Render app работает отдельно.
- Не запускать одновременно два Worker, использующих один Chrome profile.
- BAT остановки Worker может завершать процесс принудительно; не прерывать активную обработку без необходимости.

## Avito / Chrome: единичный startup сбой

- В первой попытке Worker получил Avito job, но Chrome показал только `about:blank`, объявление не открылось, затем браузер закрылся.
- Две следующие проверки прошли успешно.
- Содержимое старого и нового `avito_parser.py` сравнили после нормализации CRLF/LF: **содержимое идентично**. Отличие размера было только из-за line endings.
- Parser, Chrome profile и настройки не меняли.
- Рабочее решение: пока считать первый случай transient Chrome startup/navigation issue. Если повторится серией, собрать полный лог конкретной попытки и отдельно диагностировать запуск Chrome, загрузку URL и профиль. Не менять парсер по одному случаю.

## Render: важная граница

- Render URL: https://vk-to-telegram-1.onrender.com.
- Новая локальная папка, desktop panel и EXE не означают, что Render обновлён.
- После commit `7482585` Render deploy в этой сессии не выполнялся.
- Последний известный из предыдущей документации deploy — commit `59df5d5`, статус LIVE; проверить текущий Render deploy перед любыми выводами.
- Не запускать Render deploy без отдельного явного разрешения пользователя.

## Проверки, выполненные в этой сессии

| Проверка | Результат |
|---|---|
| Python 3.14.6 venv | создана и используется |
| Установка зависимостей | успешно |
| `pip check` | No broken requirements found |
| Playwright Chromium smoke test | Chromium запущен |
| `pytest tests -v` | 56 passed, 20 subtests passed |
| Local server `/health` | home / ok |
| Worker start | успешно, polling 10s |
| Desktop panel source | запускается |
| EXE build | успешно |
| EXE launch | успешно |
| Server + Worker через EXE | оба запускаются |
| Git status | чистый |
| GitHub push | успешно, main на 7482585 |

## Что НЕ считать выполненным

- Не считать, что весь полный E2E цикл Avito/Cian/Youla проверен через новую desktop panel только потому, что Worker и server стартуют.
- Не считать, что Render развернул commit 7482585.
- Не считать EXE полностью portable/self-contained.
- Не считать, что единичный сбой Chrome доказал дефект парсера.
- Не считать отправку данных в VK database workflow публикацией поста на стене VK.

## Следующий план работы

Проверять по одному источнику, фиксируя точные результаты каждого:

1. **Avito:** реальная ссылка → очередь → локальный Worker → Chrome → поля объявления → фотографии → Telegram → VK action buttons. Перед запуском обязательно написать: **«⚠️ Перед запуском теста Avito — ВЫРУБИ VPN!»** и дождаться подтверждения пользователя, что VPN выключен.
2. **Cian:** тот же путь через общий Worker; проверить поля, студию и количество/порядок фото.
3. **Youla:** проверить, что существующий parser/handler не затронут переносом и работает в новой папке.
4. **VK database workflow:** проверить сохранение полей, включая телефон собственника с fallback `owner_phone → phone`.
5. **VK wall workflow:** проверить подготовку и редактирование черновика; публикацию не выполнять без отдельного подтверждения.
6. После E2E проверки обновить этот handoff, CHANGELOG, RISKS_AND_TODO и README.

## Правила работы с пользователем и проектом

- Общаться по-русски, прямо и практично.
- Давать **одну PowerShell-команду за раз**; не превращать задачу в длинную цепочку микропроверок.
- Не изменять файлы без согласования; перед правкой изучить конкретный diff.
- Не использовать `git reset --hard`, `git clean`, force push, массовый `git add .` / `git add -A`.
- Не удалять старую папку, backups, Chrome profiles и untracked-файлы без отдельной инвентаризации и согласия.
- Не выполнять GitHub/Render операции без явного разрешения.
- Не раскрывать .env, tokens, LOCAL_SERVER_SECRET, VK/TG credentials.
- Не менять Youla в рамках узкой задачи Avito/Cian.
- CAPTCHA решается вручную в видимом Chrome; автоматический обход не реализовывать.
- Throne VPN управляется вручную; автоматическое переключение запрещено.
- Публикация на стене VK — только после явного подтверждения пользователя.
