# Интеграция Avito + Cian через локальный worker

Дата фиксации: **2026-11-06**  
Документ описывает изменения, подготовленные в GitHub branch `cian-local-worker-integration`. Это **не означает**, что они уже находятся в `main`, запущены локально или развернуты на Render.

## Контрольные точки Git

- Базовый `main` на момент создания ветки: `44a2e802d11128aadea90ab59a59854ffe5ab44a`.
- Интеграционная ветка: [cian-local-worker-integration](https://github.com/KiraFox777/vk-to-telegram/tree/cian-local-worker-integration).
- HEAD интеграционной ветки на момент документирования: `9e4376d52ee7e10584c20987b4c0403e8a703c3d`.
- GitHub compare: 12 коммитов впереди, 0 позади относительно базового `main`.
- Изменения `main`, merge, PR и deploy не выполнялись в рамках этой интеграции. Документация в `docs/project-context` фиксируется отдельно по явной просьбе пользователя.

Состав diff интеграционной ветки: `.gitignore`, `app.py`, `avito_parser.py`, `avito_parser_playwright.py`, `avito_worker.py`, `cian_parser.py`, `vk_database.py`, `vk_workflow.py`.

## Что изменено

### 1. Локальный Avito parser и worker

- В ветку добавлен `avito_parser.py` из предоставленного пользователем файла (550 строк; исходный файл проверен на синтаксис Python в ходе предыдущей работы).
- Добавлен `avito_worker.py`: опрашивает Render API, забирает задания, разбирает Avito/Cian, отправляет результат обратно.
- Worker выбирает парсер по hostname: Avito и Cian разрешены явно; неизвестные хосты отклоняются.
- Передача фотографий идёт в Base64, максимум 10 изображений.
- Вызовы Render worker API используют `X-Local-Secret` и `LOCAL_SERVER_SECRET`; helper проверяет HTTP status и JSON `status == "ok"`.
- Интервал опроса по умолчанию — 10 секунд; URL Render по умолчанию — `https://vk-to-telegram-1.onrender.com`.

### 2. Playwright / Chrome

- `avito_parser_playwright.py` расширен функцией `fetch_cian_page()`.
- Cian загружается через локальный видимый Chrome / persistent context, HTML передаётся в `parse_cian_html()`.
- Предусмотрено длительное ожидание страницы/ручного прохождения CAPTCHA; автоматический обход CAPTCHA не добавлялся.
- Для Avito сохраняется существующая функция загрузки страницы.

### 3. Cian parser

- В `cian_parser.py` добавлен/перенесён HTML parsing path `parse_cian_html()`, пригодный для HTML, полученного Playwright.
- Worker нормализует поля Cian: title, price, description, address, district, rooms, area, deposit, prepayment, utilities, floor, floors, phone, image URLs.
- Если доступ к карточке не подтверждён или не определён реальный заголовок, результат помечается `diagnostic_only=True`.

### 4. Render app и входящий маршрут

- В интеграционной версии `app.py` Cian направляется в общую очередь, вместо прямого HTTP probe Cian на Render.
- Avito также направляется в очередь.
- Worker endpoints используют очередь `avito_queue.py`.
- Для enqueue добавлена проверка поддерживаемых URL/hostnames.
- В `worker/complete` предусмотрена обработка `diagnostic_only`: диагностический результат не должен запускать подготовку VK-черновиков.
- Уведомления Telegram проверяют не только HTTP status, но и JSON `ok`.
- Маршрутные функции worker API размещены до запуска `app.run()`, чтобы они были зарегистрированы при запуске приложения.

### 5. Две VK-панели

- `vk_workflow.py`: в данные черновика и отображение добавлены Cian-поля площади, этажа, этажности, залога, предоплаты, коммунальных платежей и телефона.
- `vk_database.py`: аналогичные Cian-поля добавлены в независимую панель базы; залог отображается как «Залог» для Cian.
- Изменения в `vk_database.py` портированы поверх версии из `main`, а не заменой всего файла версией из старой экспериментальной ветки. Защитная логика безопасной загрузки фотографий из `main` сохранена.
- Две панели не объединялись: подготовка публикации на стену и подготовка записи в базу остаются разными workflow.

### 6. .gitignore

- Удалены правила игнорирования для `avito_parser.py` и `avito_worker.py`, чтобы эти исходники могли храниться в Git.
- Добавлены правила для локальных артефактов `avito_page.html` и `avito_page.png`.

## Что сознательно не менялось

- Ветка `main` не менялась исходным кодом интеграции.
- Render не деплоился и конфигурация сервиса не менялась.
- Реальные сообщения/публикации VK не отправлялись.
- Youla не затрагивалась.
- Существующие две VK-панели не объединялись.
- Очередь не переводилась с in-memory на Redis/БД.
- Механизм lease/retry/recovery для зависших заданий не реализовывался.
- Никакие секреты или значения `.env` в репозиторий не добавлялись.

## Что проверено и что ещё нет

Проверено read-only по GitHub:
- интеграционная ветка основана на указанном commit `main`;
- compare показывает 12 commits ahead / 0 behind;
- перечисленные файлы присутствуют в ветке;
- `fetch_cian_page()`, `parse_cian_html()`, поля Cian в обоих VK workflow и diagnostic-only guard присутствуют в коде.

Ранее отдельно проверен синтаксис загруженного `avito_parser.py`. Это не является тестом всей интеграции.

**Не выполнено:**
- полный `py_compile` / тестовый набор для всех изменённых файлов;
- запуск Flask app и worker;
- запуск Chrome/Playwright с реальными карточками Avito/Cian;
- проверка реального Telegram ответа и доставки фото;
- проверка фактического создания обоих VK-черновиков;
- проверка Render health и deployed commit;
- проверка поведения при падении worker / рестарте Render.

Поэтому интеграцию считать **подготовленной в отдельной ветке, но не принятой и не проверенной в runtime**.

## Следующие шаги — рекомендуемый порядок

### Шаг 1. Сверить локальную копию с GitHub
Только read-only:
```powershell
git status --short --branch
git branch --show-current
git log -1 --oneline --decorate
git fetch origin
git rev-parse origin/main
git rev-parse origin/cian-local-worker-integration
```
Перед `fetch` учесть, что он обновляет remote-tracking refs, но не меняет рабочие файлы. Не выполнять pull/reset/checkout автоматически.

### Шаг 2. Проверить diff интеграционной ветки
Сравнить `main...cian-local-worker-integration`, отдельно просмотреть:
- `app.py` — Cian enqueue, Avito enqueue, worker complete, Telegram response handling;
- `avito_worker.py` — worker loop, hostname allowlist, ошибки;
- `avito_parser_playwright.py` и `cian_parser.py` — Chrome, CAPTCHA, поля и фотографии;
- `vk_workflow.py` и `vk_database.py` — обе панели и сохранение защитной логики.

### Шаг 3. Статическая проверка
В локальной копии, после безопасного получения нужной ветки в отдельную рабочую копию/worktree:
```powershell
.\.venv\Scripts\python.exe -m py_compile app.py avito_parser.py avito_parser_playwright.py avito_worker.py cian_parser.py vk_workflow.py vk_database.py
```
Проверить зависимости и импорты. Не запускать worker на рабочей Render-очереди во время этой проверки.

### Шаг 4. Изолированный тест без внешней публикации
Подготовить безопасный тестовый режим/фикстуры, чтобы:
- проверить парсинг сохранённого HTML;
- проверить нормализацию Cian/Avito;
- проверить diagnostic-only guard;
- проверить формирование двух VK-черновиков без нажатия кнопок публикации;
- проверить обработку фото локально.
Не запускать worker против production Render queue без отдельного согласования.

### Шаг 5. Согласовать production smoke test
Отдельно решить, когда разрешено:
- запустить локальный worker, который опрашивает production Render;
- отправить тестовый Telegram результат;
- проверить создание VK-черновиков.
Публикация в VK остаётся отдельным явным действием.

### Шаг 6. PR и merge
После успешных проверок — показать diff и открыть PR из `cian-local-worker-integration` в `main`. Merge только после отдельного согласия пользователя.

### Шаг 7. Deploy
После merge отдельно согласовать deploy Render. Автоматически не деплоить.

## Известные риски, которые остаются

1. Очередь in-memory: рестарт Render теряет очередь.
2. Worker может умереть после claim, оставив задание в processing.
3. Ошибка ответа после внешней отправки может привести к неопределённости: Telegram/VK мог принять запрос, даже если клиент не получил ответ.
4. Один Chrome profile нельзя одновременно использовать несколькими worker-процессами.
5. CAPTCHA и изменения верстки Avito/Cian могут блокировать извлечение.
6. Ограничение 10 фото может быть недостаточным для отдельных объявлений.
7. Статус job done не следует трактовать как гарантию успешной подготовки обеих VK-панелей без отдельной проверки.

## Правило для следующих сессий

Считать `main` источником истины для текущей production-основы. Интеграционная ветка — кандидат на изменения. Не сливать её вслепую и не деплоить без согласия. Сначала сверка, затем тесты, затем PR, затем отдельное разрешение на merge/deploy.
