# Локальная Windows-среда и команды

Рабочая папка, подтверждённая выводом PowerShell:

```powershell
D:\БОТ\GITgabClone\vk-to-telegram
```

## Виртуальное окружение

BAT-файлы ожидают Python здесь:

```text
.venv\Scripts\python.exe
```

Worker BAT также требует существующий `.env`.

Не просить и не публиковать содержимое `.env`. Токены и секреты должны оставаться локальными.

## Запуск worker

```powershell
cd D:\БОТ\GITgabClone\vk-to-telegram
.\start_worker.bat
```

BAT:
- переходит в директорию проекта;
- проверяет `.venv\Scripts\python.exe`;
- проверяет наличие `.env`;
- запускает `python -u avito_worker.py`;
- оставляет окно открытым после завершения.

Эквивалентный прямой запуск:

```powershell
.\.venv\Scripts\python.exe -u .\avito_worker.py
```

Worker бесконечно опрашивает рабочий Render API. **Не запускать для диагностики без прямого разрешения.**

## Остановка worker

```powershell
.\stop_worker.bat
```

BAT ищет процессы, в command line которых есть `avito_worker.py`, и завершает их через `Stop-Process -Force`.

Это принудительная остановка. Если worker обрабатывает задание, оно может остаться в статусе `processing`. Поиск потенциально может совпасть с несколькими процессами.

## Запуск локального диагностического сервера

```powershell
.\start_server.bat
```

Он запускает `local_server.py` через локальный Python. BAT проверяет наличие venv, но не проверяет заранее наличие `.env`.

Сервер слушает только:
`127.0.0.1:5050`.

Маршруты:
- `GET /health`;
- `GET /test-avito?url=...` — требует `X-Local-Secret` и вызывает локальный `parse_avito()`.

Health check:

```powershell
Invoke-RestMethod http://127.0.0.1:5050/health
```

## Остановка локального сервера

```powershell
.\stop_server.bat
```

BAT ищет процессы с `local_server.py` и завершает их принудительно через `Stop-Process -Force`.

## Локальные и Render зависимости

Локальный `requirements.txt` на момент проверки:

```text
flask==3.0.3
gunicorn==23.0.0
requests==2.32.3
python-dotenv==1.0.1
beautifulsoup4==4.12.3
python-telegram-bot==20.8
playwright==1.62.0
Pillow==12.3.0
```

`requirements-render.txt`:

```text
flask==3.0.3
gunicorn==23.0.0
requests==2.32.3
beautifulsoup4==4.12.3
Pillow==12.3.0
```

Локально дополнительно указаны dotenv, python-telegram-bot и Playwright. Python-пакет Playwright сам по себе не доказывает, что браузерные бинарники установлены.

## Диагностика без запуска

Сначала можно прочитать:
- BAT-файлы;
- имена процессов (не останавливая их);
- наличие venv и файлов;
- список установленных пакетов без показа секретов.

Не запускать worker, сервер, build или тест, который обращается к реальным Telegram/VK/Render, без согласования.
