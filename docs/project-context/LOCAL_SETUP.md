# Локальная Windows-среда: пути, процессы и команды

Дата актуализации: **2026-11-12**.

## Основная папка проекта

Подтверждённый пользователем путь:

D:\БОТ\GITgabClone\vk-to-telegram

Именно эту папку использовать как локальный clone/workspace проекта. Перед работой проверить текущую ветку и синхронизацию с GitHub main; не предполагать, что локальная папка уже обновлена после PR #30.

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
| start_worker.bat | Запуск локального worker |
| stop_worker.bat | Остановка worker |
| .env | Локальные секреты и конфигурация; не публиковать |

## Python и зависимости

Виртуальное окружение проекта: .venv\Scripts\python.exe.
Зависимости проекта описаны в requirements.txt. Не заменять requirements без проверки совместимости Render и локального Windows worker.

## Worker: запуск и остановка

Запуск:

```powershell
Set-Location "D:\БОТ\GITgabClone\vk-to-telegram"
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
- AVITO_WORKER_POLL_SECONDS — интервал опроса, по умолчанию 10 секунд.
- WORKER_VK_ACTIONS_ENABLED — включает/отключает вызов VK-панелей при завершении worker job (серверная настройка Render).

Не печатать содержимое .env, не вставлять токены и секреты в логи/документы. При диагностике показывать только наличие переменной или факт корректной настройки, не её значение.

## Chrome и профиль

Проверенная конфигурация avito_parser_playwright.py:
- Chrome executable: C:\Program Files\Google\Chrome\Application\chrome.exe.
- Общий persistent profile: D:\БОТ\AvitoParserProfile.
- headless=False, браузер видимый, locale ru-RU.
- CAPTCHA/anti-bot challenge разрешается только вручную в этом окне.
- Не открывать второй worker с тем же profile; Chrome может заблокировать профиль.

## Логи и диагностические артефакты

Worker создаёт:
- logs\render_transfer.log — polling/передача, обработка задач, ошибки и фото Cian;
- logs\avito_diagnostics.log — диагностика Playwright loader;
- avito_page.html и avito_page.png — диагностические артефакты Avito в рабочей директории при успешной загрузке.

Эти логи и HTML могут содержать URL объявлений и личные данные. Не публиковать их без очистки. Не удалять диагностические файлы и backups без согласования.

## Render

- Service: vk-to-telegram-1.
- URL: https://vk-to-telegram-1.onrender.com.
- Dashboard: https://dashboard.render.com/web/srv-d90ja4btqb8s73ft58a0.
- Render app работает отдельно от Windows worker. Перезапуск локального worker не перезапускает Render app и наоборот.

## Что не относится к текущей GitHub main

Старые локальные вспомогательные серверы/скрипты могут встречаться в рабочем каталоге, backups или untracked-файлах. Не считать их частью актуального GitHub main, пока они не присутствуют в текущем дереве репозитория. В частности, local_server.py и BAT-файлы локального диагностического сервера не входят в дерево main на commit 59df5d5.
