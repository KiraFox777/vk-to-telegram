# Task 009 — повторная проверка Cian Chrome/CDP

## Python-проверки

Интерпретатор: `D:\БОТ\GITgabClone\vk-to-telegram-main\.venv\Scripts\python.exe`, версия `Python 3.14.6`. Зависимости и исходники не менялись.

Для итогового запуска временные файлы направлялись в `.task009-temp` выделенного worktree; после проверок каталог удалён. Рабочий каталог команд — этот временный каталог:

```powershell
$repo = 'C:\Users\Sephi\.codex\worktrees\task-009-cian-cdp\vk-to-telegram-main'
$tmp = Join-Path $repo '.task009-temp'
$env:PYTHONPYCACHEPREFIX = Join-Path $tmp 'pycache'
$env:PYTEST_ADDOPTS = "-o cache_dir=$tmp\pytest-cache"
$env:PYTHONPATH = $repo
Push-Location $tmp
```

Выполнены только целевые команды:

```powershell
& 'D:\БОТ\GITgabClone\vk-to-telegram-main\.venv\Scripts\python.exe' --version
& 'D:\БОТ\GITgabClone\vk-to-telegram-main\.venv\Scripts\python.exe' -m pytest -q "$repo\tests\test_cian_chrome_launcher.py" "$repo\tests\test_cian_page_ready.py"
& 'D:\БОТ\GITgabClone\vk-to-telegram-main\.venv\Scripts\python.exe' -m py_compile "$repo\avito_parser_playwright.py"
```

Результат: pytest — **7 passed**; py_compile — **успешно** (код возврата 0). При первом запуске из временного каталога без `PYTHONPATH` сбор тестов завершился `ModuleNotFoundError: avito_parser_playwright`; после задания `PYTHONPATH=$repo` целевой запуск прошёл.

## Проверка процессов и решение о запуске

Пробовал штатные средства Windows только для чтения:

- `Get-CimInstance Win32_Process -Filter "Name = 'chrome.exe'"` — отказ: «Клиенту не удалось получить доступ к ресурсу CIM».
- `Get-Command wmic.exe -ErrorAction SilentlyContinue` — исполняемый файл не найден.
- `tasklist /FI "IMAGENAME eq chrome.exe" /FO CSV /NH` — ошибка «Имя пользователя или пароль неверны».
- `Get-Process chrome -ErrorAction SilentlyContinue | Select-Object Id,ProcessName,Path,StartTime` — строки процесса не возвращены, аргументы командной строки этим способом недоступны.
- Открыл Task Manager для проверки через UI; помощник не может прочитать окно из-за более высокого уровня целостности Windows.

Следовательно, нельзя достоверно установить, использует ли существующий Chrome профиль `D:\БОТ\CianParserProfile`. Chrome **не запускался**, процессы не завершались. Launcher и исполняемый файл Chrome в этой повторной проверке не проверялись, поскольку критерий свободного профиля не выполнен.

Не проверялись: аргументы запущенного Chrome, listener 9223, `http://127.0.0.1:9223/json/version` (значения Browser и Protocol-Version отсутствуют). WebSocket URL и токены не запрашивались. Worker, Playwright, парсеры, сайты и объявления не запускались/не открывались; внешние API не вызывались.
