# Cian: постоянный Chrome через CDP — задача и целевая архитектура

**Дата актуализации:** 2026-11-20  
**Репозиторий:** `KiraFox777/vk-to-telegram`  
**Основная интеграционная база:** `feature/postgres-foundation`  
**Область изменений:** только браузерный слой Cian и его интеграция с локальным Worker.  
**Статус:** `feature/postgres-foundation` содержит CDP loader, отдельный launcher и mock-тесты (PR #99); `main` пока не содержит весь этот набор (PR #35 остаётся Draft). Task 014 подтвердил сохранение Chrome, ручной вкладки и loopback CDP после `playwright.stop()` в одном контролируемом сценарии. Это не доказывает Worker E2E. В отчёте Task 014 есть расхождение по launcher: PR #99 содержит ASCII-only launcher с явным `exit 0`, поэтому отчёт не является достаточным доказательством дефекта текущего blob; перед изменениями launcher нужно сверить фактически использованную версию.

---

## 1. Цель

Сейчас Cian обрабатывается локальным Worker через Playwright и видимый Chrome. Требуется перейти к следующей модели:

- один отдельный видимый Chrome для Cian остаётся запущенным между заданиями;
- Chrome использует отдельный профиль `D:\БОТ\CianParserProfile`;
- Worker подключается к нему через Chrome DevTools Protocol (CDP);
- на каждое объявление открывается отдельная рабочая вкладка;
- после задания закрывается только рабочая вкладка, Chrome и его профиль остаются открытыми;
- CAPTCHA, если она появляется, пользователь проходит вручную.

Постоянный Chrome нужен для сохранения одной браузерной сессии и исключения повторного запуска браузера на каждое объявление. Это **не гарантирует уменьшения количества CAPTCHA**: решение о проверке принимает Cian, CDP не является обходом защиты.

## 2. Что уже есть в main

### 2.1 Общая цепочка Avito/Cian

- Telegram webhook на Render принимает ссылки и ставит Avito/Cian в общую очередь.
- Локальный `avito_worker.py` забирает задания через Worker API.
- Worker определяет источник по hostname и направляет задание в соответствующий parser.
- Cian: `parse_cian_listing()` → `fetch_cian_page()` → `parse_cian_html()` → обработка фотографий → передача результата на Render.
- Worker обрабатывает задания последовательно.
- Общая очередь, Telegram-доставка, передача фотографий и VK-панели уже существуют и не являются целью CDP-переделки.

### 2.2 История профилей и текущее ограничение

Исторически изменение отдельного пути профиля Cian было слито в `main` через PR #33.

Подтверждённый merge commit:
`a3d161b5fe093cda4c509bcc9981bbaed4d917b7`.

Ранее согласованные пути профилей:

| Источник | Профиль |
|---|---|
| Avito | `D:\БОТ\AvitoParserProfile` |
| Cian | `D:\БОТ\CianParserProfile` |

В `feature/postgres-foundation` `fetch_cian_page()` подключается к уже запущенному Chrome через `127.0.0.1:9223`; Chrome запускается отдельно через `start_cian_chrome.bat` с профилем `D:\БОТ\CianParserProfile`. Сам CDP endpoint не доказывает профиль автоматически — его нужно проверять по command line процесса. В `main` эта реализация пока не интегрирована; PR #35 остаётся Draft.

Ветка `avito-worker-main` не является базой для дальнейшей работы. Переносить её целиком или повторно переносить коммит профиля не нужно.

**Граница сделанного:** loader подключается к CDP, создаёт отдельную вкладку и закрывает только её. При неготовой странице вкладка остаётся открытой для ручного вмешательства. Task 014 подтвердил, что `playwright.stop()` после `connect_over_cdp()` сохранил Chrome PID, исходную ручную вкладку и CDP endpoint. Это подтверждение только для проверенной версии и сценария; последовательная работа Worker jobs и полный lifecycle ещё не подтверждены.

### 2.3 Manual-only challenge handling

- Использовать только видимый Chrome и ручное прохождение CAPTCHA/challenge пользователем.
- Не применять solver, автоматическое получение/внедрение challenge cookies, proof-of-work, fingerprint spoofing или stealth-маскировку.
- Если страница не становится готовой до timeout, возвращается контролируемая ошибка, а вкладка остаётся доступной пользователю.

### 2.4 Существующий Cian parser

- `cian_parser.py` умеет разбирать HTML и JSON-LD.
- Уже реализовано извлечение основных полей объявления и фотографий.
- Фотографии скачиваются, обрабатываются и передаются в Base64; в прежних реальных проверках удавалось получить все найденные фотографии (в частности, 9/9 и 6/6).
- Текущий HTML-парсер нужно сохранить как рабочую основу и fallback.
- Не переписывать извлечение данных одновременно с внедрением CDP.

## 3. Архитектура CDP

### 3.1 Два независимых браузерных контура

| Источник | Браузерный механизм | Профиль |
|---|---|---|
| Avito | Существующий Playwright loader; не менять | `D:\БОТ\AvitoParserProfile` |
| Cian | Отдельный постоянно работающий Chrome; Worker подключается через CDP | `D:\БОТ\CianParserProfile` |

Не объединять профили и не переводить Avito на CDP в рамках этой задачи.

### 3.2 Запуск отдельного Chrome

В этой ветке добавлен `start_cian_chrome.bat`. Он запускает установленный Chrome:

`C:\Program Files\Google\Chrome\Application\chrome.exe`

с отдельным профилем `D:\БОТ\CianParserProfile` и параметрами:

- `--remote-debugging-address=127.0.0.1`
- `--remote-debugging-port=9223`
- `--no-first-run`

Окно Chrome остаётся видимым. Скрипт создаёт каталог профиля, если его ещё нет. Перед запуском нужно штатно закрыть Chrome, который уже использует этот профиль: нельзя одновременно открывать один профиль двумя Chrome процессами. Не удаляйте lock-файлы вручную. Если обычный Chrome уже владеет профилем, закройте его обычным способом, затем запустите launcher.

Этот launcher задаёт параметры запуска, но сам по себе не подтверждает, что Chrome стартовал, CDP доступен или профиль активен. Скрипт не проверяет endpoint и не запускает Worker. Не меняйте адрес listener с `127.0.0.1` и не публикуйте порт 9223 в локальную сеть или интернет.

### 3.3 Жизненный цикл Playwright-подключения

Предпочтительная первая реализация — **не постоянно подключённый Playwright-менеджер**, а короткоживущее подключение на одно Cian-задание:

1. Worker начинает обработку Cian job.
2. Инициализирует Playwright и подключается к уже запущенному Chrome по адресу `http://127.0.0.1:9223`.
3. Получает существующий browser context.
4. Создаёт отдельную вкладку для задания.
5. Загружает объявление и получает HTML с метаданными.
6. Закрывает только созданную вкладку.
7. Безопасно отсоединяет клиент Playwright, не завершая Chrome.
8. Следующее задание повторяет подключение к тому же Chrome и профилю.

Пример API для проверки при реализации:

```python
playwright = sync_playwright().start()
browser = playwright.chromium.connect_over_cdp(
    "http://127.0.0.1:9223"
)
context = browser.contexts[0]
```

Это ориентир, а не готовый патч. Нужно проверить API и фактическое поведение на используемой версии Playwright.

**Результат Task 014:** в контролируемом Windows-эксперименте `playwright.stop()` после `chromium.connect_over_cdp()` не завершил Chrome PID `24320`, сохранил заранее открытую вкладку `about:blank` и доступность `127.0.0.1:9223`. Скрипт закрыл только созданную им вкладку; `browser.close()` и `context.close()` не вызывались. Следовательно, `playwright.stop()` подтверждён как detach для конкретной проверенной комбинации Chrome/Playwright и этого сценария. Не переносить этот вывод на `browser.close()` или `context.close()`.

**Ограничения:** в Task 014 ручная вкладка и CDP после detach проверялись через read-only HTTP `/json/list`; повторное подключение второго Playwright-клиента не выполнялось. Это не Worker E2E и не серия последовательных Cian jobs. См. [Task 014 report](../agent-tasks/reports/014-cian-cdp-detach-runtime-verification.md).

### 3.4 Обработка одной Cian-задачи

Для каждого задания:

1. Подключиться к CDP Chrome.
2. Получить существующий context и создать новую вкладку.
3. Открыть URL с сохранением текущего поведения навигации: `wait_until="domcontentloaded"`, начальный timeout — 100000 мс.
4. Сохранить HTTP status и content-type, если ответ доступен.
5. Проверить, что загружена настоящая карточка объявления, а не пустая страница, заглушка или challenge.
6. Если появилась CAPTCHA, оставить видимую вкладку доступной пользователю и ждать ручного прохождения до текущего лимита (по умолчанию 300 секунд).
7. После ручного прохождения дождаться признаков готовой карточки. HTTP 200 сам по себе недостаточен.
8. Вернуть тот же контракт, который ожидает `parse_cian_listing()`: HTML, title, final URL, status и content-type.
9. Сохранить существующие HTML parsing, нормализацию, загрузку фото, crop, Base64 и отправку результата.
10. В `finally` закрыть только созданную для задания вкладку и безопасно отсоединить Playwright-клиент. Chrome и его постоянный профиль должны остаться активными.

При ошибке или timeout:

- записать тип ошибки, URL без секретов, title, final URL, status и длительность ожидания;
- при необходимости сохранять локальные диагностические артефакты, учитывая персональные данные;
- передать ошибку существующему fail-механизму Worker;
- не отправлять неполный результат как успешно распарсенное объявление;
- не выполнять бесконечные повторы.

### 3.5 Если Cian Chrome недоступен

CDP-подключение должно быть ленивым и относиться только к Cian job.

- Если Chrome не запущен или порт 9223 недоступен, Cian-задание получает понятную контролируемую ошибку.
- Worker не должен запускать второй Chrome с тем же профилем.
- Отсутствие Cian Chrome не должно ломать обработку Avito.
- Не открывать CDP-порт наружу.

## 4. CAPTCHA и ограничения

Разрешённый сценарий:

- видимый Chrome;
- отдельный постоянный профиль Cian;
- ручное прохождение CAPTCHA;
- ожидание готовности карточки в пределах timeout;
- сохранение состояния штатным профилем Chrome;
- логирование количества и длительности проверок.

Не добавлять:

- автоматическое решение CAPTCHA и сервисы её распознавания;
- stealth-плагины и маскировку автоматизации;
- подмену fingerprint;
- ротацию IP/proxy для обхода ограничений;
- бесконечные повторные запросы.

CDP — способ управлять уже запущенным Chrome, а не обходить защиту Cian.

## 5. Что не менять без отдельного согласования

- `app.py` и Telegram webhook;
- `avito_queue.py`, схему очереди и статусы заданий;
- Avito parser и его браузерный loader;
- `youla_parser.py` и Youla handler;
- общий формат результата и передачу фотографий;
- `vk_workflow.py`, `vk_database.py`, две VK-панели и пользовательские кнопки;
- Render API и production deployment.

Автоматическая публикация постов VK запрещена. Подготовка черновика и публикация после явного подтверждения остаются раздельными действиями.

Не переделывать очередь на Redis/PostgreSQL в рамках CDP-задачи: это отдельная архитектурная работа.

## 6. Последовательность реализации

### Этап 0. Безопасная подготовка

- Проверить актуальный GitHub `main`, локальную ветку, `git status`, незакоммиченные изменения и backups.
- Не использовать старую `avito-worker-main` как базу.
- Не переносить повторно профильный коммит: изменение уже влито через PR #33.
- Не переключать грязную локальную папку вслепую; при необходимости использовать отдельный worktree/клон, сохранив исходную папку.
- Зафиксировать версии Python, Playwright и Chrome.

### Этап 1. Отдельный Chrome с CDP

- Добавить `start_cian_chrome.bat` с отдельным профилем и loopback-only CDP.
- Добавить read-only проверку доступности CDP и понятную диагностику: Chrome не запущен, профиль занят, порт недоступен.
- Проверить ручной запуск Chrome и ручное прохождение CAPTCHA.
- На этом этапе не менять parser и не запускать реальные задания Worker.

### Этап 2. Эксперимент с безопасным detach — частично выполнен (Task 014)

- В контролируемом Windows-сценарии Chrome с CDP был запущен с отдельным профилем Cian.
- До подключения Playwright пользователь открыл ручную вкладку `about:blank`.
- Playwright подключился через `connect_over_cdp()`, создал и закрыл только свою тестовую вкладку, затем вызвал `playwright.stop()`.
- После detach Chrome PID `24320`, ручная вкладка и CDP endpoint `127.0.0.1:9223` сохранились.
- `browser.close()` и `context.close()` не вызывались и не проверялись.
- Повторное подключение второго Playwright-клиента не выполнялось; проверка страниц была read-only через HTTP CDP `/json/list`.
- Результат подтверждает только `playwright.stop()` для проверенной версии и сценария. Серия Worker jobs и cleanup lifecycle ещё требуют отдельной проверки.
- Отчёт: [Task 014](../agent-tasks/reports/014-cian-cdp-detach-runtime-verification.md).

### Этап 3. Подключить Cian loader

- Изменить только Cian ветку `fetch_cian_page()`.
- Сохранить существующий контракт результата и проверки готовности карточки/CAPTCHA.
- Убрать per-job запуск отдельного persistent context.
- Закрывать только вкладку текущего задания.
- Оставить Avito loader без изменений.
- Обработать отсутствие CDP, потерю соединения, timeout и ошибки закрытия вкладки.

### Этап 4. Интеграционные проверки

Проверить последовательно несколько Cian jobs:

- один Chrome PID и один профиль сохраняются между заданиями;
- каждое задание использует новую рабочую вкладку;
- после задания вкладка закрывается, Chrome остаётся открытым;
- ручная CAPTCHA позволяет продолжить обработку после появления карточки;
- timeout приводит к контролируемой ошибке;
- потеря Chrome/CDP диагностируется;
- Avito продолжает работать через прежний loader и профиль;
- очередь, Telegram, фотографии и обе VK-панели не регрессируют.

### Этап 5. Реальные тесты и измерение результата

Для каждого тестового объявления записать:

- время подключения к Chrome и открытия объявления;
- была ли CAPTCHA и сколько ручных проверок потребовалось;
- длительность прохождения проверки;
- успешно ли получена карточка;
- количество найденных и доставленных фотографий;
- остался ли Chrome открытым после задания.

Не считать задачу успешной после одного удачного объявления. Нужна серия последовательных тестов.

### Этап 6. Завершение

- Пройти относящиеся к задаче тесты и CI.
- Подготовить узкий PR в `main`.
- После merge отдельно решить, требуется ли Render deploy. Если меняется только локальный Worker/browser loader и Render-код не меняется, deployment обычно не нужен.
- Обновить `AVITO_CIAN.md`, `RISKS_AND_TODO.md`, `CHANGELOG.md` и handoff по фактическому результату.

## 7. Definition of Done

1. Cian использует `D:\БОТ\CianParserProfile`.
2. Отдельный Chrome запускается один раз с CDP только на `127.0.0.1:9223`.
3. Worker подключается к уже работающему Chrome.
4. Последовательные задания используют один Chrome/profile, но отдельные вкладки.
5. Для `playwright.stop()` после `connect_over_cdp()` локально подтверждено сохранение Chrome и ручной вкладки; `browser.close()` и `context.close()` не использовать.
6. CAPTCHA проходит пользователь вручную; автоматического обхода нет.
7. Сохранены readiness checks и контракт данных Cian parser.
8. Avito, Youla, очередь, Telegram, фото и обе VK-панели не сломаны.
9. Тесты и CI проходят.
10. Серия реальных Cian-заданий подтверждает стабильную обработку; влияние на CAPTCHA описано только по наблюдениям.

## 8. Обязательные сценарии тестирования

| Сценарий | Ожидаемое поведение |
|---|---|
| CDP Chrome не запущен | Понятная ошибка для Cian; второй Chrome не запускается |
| Порт 9223 недоступен | Контролируемая ошибка соединения с loopback |
| Профиль занят обычным Chrome | Второй процесс с тем же профилем не запускается |
| Карточка доступна без CAPTCHA | HTML возвращается, рабочая вкладка закрывается |
| Появилась CAPTCHA | Видимая вкладка доступна пользователю, ожидание ограничено timeout |
| CAPTCHA пройдена вручную | Worker распознаёт карточку и продолжает pipeline |
| CAPTCHA не пройдена | Контролируемый fail, без бесконечного ожидания |
| Второе объявление после первого | Тот же Chrome/profile, новая рабочая вкладка |
| Ошибка парсинга или фото | Закрывается только вкладка текущего задания |
| CDP disconnect | Ошибка логируется; нет запуска второго Chrome |
| Одновременно работает Avito | Avito использует прежний loader и свой профиль |
| Worker остановлен | Chrome не завершается неожиданно |

## 9. Инструкция для следующего этапа

1. Проверить актуальный GitHub `main` и локальный `git status`.
2. Учитывать, что отдельный профиль Cian уже в `main` через PR #33.
3. Не использовать `avito-worker-main` как базу и не переносить её целиком.
4. Сначала завершить read-only проверку и безопасную подготовку.
5. Работать по одному небольшому шагу; для PowerShell давать пользователю одну команду за раз.
6. Не менять код до завершения этапа 0.
7. Не запускать реальные задания, не менять Render и не выполнять внешние действия без отдельного согласования.

**Главное:** следующая задача — изменить только жизненный цикл браузера Cian: отдельный постоянный Chrome + CDP + временная вкладка на одно задание. Общий Worker и весь существующий pipeline должны сохраниться.


## 10. Дополнение: фактическая диагностика ServicePipe и CDP (2026-11-14—2026-11-17)

Свежие наблюдения записаны отдельно: [CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md](CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md).

Важное разграничение для дальнейшей реализации:

- `ECONNREFUSED 127.0.0.1:9223` означает, что локальный CDP endpoint не принимал соединение. Это проверять отдельно от доступности Cian и ServicePipe.
- Запущенный обычный Chrome без аргумента `--remote-debugging-port=9223` не является CDP Chrome и не удовлетворяет требованиям этой архитектуры.
- Ошибки CORS preflight/`net::ERR_FAILED` у `servicepipe.tech` и пустая страница наблюдались в отдельных попытках, но причина и масштаб проблемы не установлены.
- Не использовать solver-пакеты, автоматическое прохождение CAPTCHA, proof-of-work или подмену fingerprint. Проверка пользователем в видимом Chrome остаётся ручной.
- Целевой отдельный профиль Cian уже находится в `main` через PR #33; это не означает, что постоянный Chrome/CDP lifecycle уже реализован.
- Не начинать интеграцию CDP, пока не подтверждены правильный профиль, локальный listener на `127.0.0.1:9223` и безопасный detach Playwright без завершения Chrome.

Статус архитектурной задачи остаётся прежним: отдельный профиль Cian есть, но полная реализация постоянного Chrome через CDP и её интеграционные проверки не подтверждены.


## 11. Фактический результат Tasks 006–009 — 2026-11-19

Реализация Tasks 006, 008 и доступные артефакты Task 009 перенесены в `feature/postgres-foundation` отдельным PR #95.

- Cian loader оставлен manual-only: никаких solver/cookie injection/fingerprint masking.
- Добавлен отдельный launcher `start_cian_chrome.bat`: профиль `D:\БОТ\CianParserProfile`, CDP loopback `127.0.0.1:9223`.
- Mock/static tests: **7 passed**; `py_compile` успешен.
- Проверить существующие Chrome процессы средствами Windows не удалось из-за отказа доступа. Поэтому launcher не запускался, CDP listener и endpoint не проверялись.
- Runtime detach safety не доказана: нельзя утверждать, что Chrome и ручные вкладки гарантированно остаются открытыми после завершения Playwright client.

**Следующий обязательный шаг — контролируемый локальный эксперимент на Windows**, после проверки, что профиль Cian свободен: подтвердить PID Chrome, открыть ручную вкладку, создать/закрыть отдельную тестовую вкладку через CDP, завершить только Playwright client и повторно проверить PID и ручную вкладку. Не запускать Worker и реальные объявления в рамках этого эксперимента.


## 12. Windows runtime verification of launcher — 2026-11-19

PR #99 (`fix: make Cian Chrome launcher Unicode-safe`) was merged into `feature/postgres-foundation` with squash merge commit `e200026567f2d865123ca739eedf97f4f10481cf`.

A Windows runtime check was then completed using the exact repository launcher content (blob `48381eb815feaee6de6d31947c220e95127871a8`), copied to a separate local test filename so protected local files were not overwritten.

Observed results:
- Static checks passed: ASCII-only file, Unicode path construction, loopback CDP address, port 9223.
- The previously running Cian Chrome was closed normally before the test.
- The tested BAT launched Chrome successfully.
- `http://127.0.0.1:9223/json/version` returned Browser `Chrome/157.0.8103.39` and Protocol-Version `1.3`.

This verifies the launcher and CDP endpoint in this Windows environment only. It does **not** verify Worker integration, `fetch_cian_page()`, real listing navigation/parsing, challenge handling, or result delivery. No real listing was parsed and no Telegram/VK API was called. Keep the running Cian Chrome instance; do not launch another process with the same profile. Close it normally before a future launcher test.

The architecture's full Definition of Done remains open; this launcher check is not an end-to-end Cian test.


## 13. Cian manual challenge timeout outcome

PR #104 adds a typed readiness-timeout outcome to the local Cian loader. At the end of the manual wait:

- Challenge markers present: return a diagnostic outcome with `access=challenge`.
- No challenge markers and no listing content: return a diagnostic outcome with `access=unavailable`.
- Both outcomes are delivered as warnings by the existing Worker completion route and are not recorded as successfully processed listings.
- Unrelated browser/network exceptions remain on the existing retry/failure path; they are not silently reclassified as CAPTCHA.
- The challenge tab is retained for manual work. The timeout handler does not close the browser or start another Chrome process.

This is mock-tested only. It does not yet prove a live Cian challenge timeout or end-to-end Windows Worker execution.


## 14. Task 014 — подтверждённый Playwright detach (2026-11-19)

В контролируемом Windows runtime-эксперименте проверен следующий сценарий: подключение через `chromium.connect_over_cdp()`, создание отдельной `about:blank` страницы, закрытие только этой страницы и вызов `playwright.stop()`.

Наблюдения после detach:
- Chrome PID `24320` продолжал работать.
- Исходная ручная вкладка `about:blank` сохранилась.
- CDP endpoint `127.0.0.1:9223` продолжал отвечать.
- `browser.close()` и `context.close()` не вызывались.

**Вывод:** `playwright.stop()` подтверждён для данного сценария и протестированной комбинации Chrome/Playwright. Это снимает прежнюю неопределённость Task 009 только в отношении detach клиента. Это не подтверждает последовательную работу Worker jobs, переходы по реальным карточкам, Cian parsing, CAPTCHA flow или end-to-end доставку.

### Ограничение по launcher — требуется сверка артефакта

В отчёте Task 014 записано, что первоначальный запуск BAT завершился сообщением об ошибке, после чего для самого эксперимента использовался временный локальный workaround. При этом отдельный отчёт PR #99 зафиксировал успешный запуск точного repository launcher и доступность CDP. Эти записи нельзя объединять в утверждение, что текущий launcher неисправен: перед исправлением нужно сопоставить SHA/blob BAT, использованный в каждом эксперименте. До такой сверки launcher не менять.

Подробный первичный отчёт: [014-cian-cdp-detach-runtime-verification.md](../agent-tasks/reports/014-cian-cdp-detach-runtime-verification.md).
> Актуализация 2026-11-30: утверждение в исторических разделах этого документа о том, что Cian CDP ещё не интегрирован в main, устарело. Текущий main (729f5bde) содержит fetch_cian_page() в avito_parser_playwright.py, который подключается к уже запущенному Chrome через connect_over_cdp("http://127.0.0.1:9223"); start_cian_chrome.bat также присутствует в main. Production profile: D:\БОТ\CianParserProfile. Staging PR добавляет отдельные D:\KiraF-Staging\CianChromeProfile и 127.0.0.1:9224; production launcher и порт не меняются. См. AVITO_CIAN.md и TEAM_BOT_EXPANSION_PLAN.md.



## 15. Staging runtime и диагностика белой страницы — 2026-12-07

Для staging используется отдельный Chrome profile `D:\\KiraF-Staging\\CianChromeProfile` и loopback CDP endpoint `127.0.0.1:9224`. Production остаётся на отдельном профиле и порту `9223`; не переносить staging values в production launcher/config.

Пользователь подтвердил ручное прохождение challenge в одной вкладке Cian и последующее обновление белой вкладки объявления. После этого одна конкретная карточка загрузилась, Worker получил HTML и 8 фото, а staging Render подтвердил приём HTTP 200. Это подтверждает только recovery в конкретной общей браузерной сессии, а не устранение challenge в целом.

Дополнительная наблюдаемость `fetch_cian_page()` опубликована в отдельной ветке `feature/cian-blank-page-diagnostics-pr`, Draft PR [#199](https://github.com/KiraFox777/vk-to-telegram/pull/199) в `feature/postgres-foundation` (ещё не слит): document/ServicePipe/HTTP error responses, failed requests, JS page errors и console errors. URL query/fragment очищаются, текстовые сообщения проходят sanitization, буферы ошибок ограничиваются 50 записями. Никакие cookies, storage, authorization headers или request bodies не собираются. Проверки на staging-базе: py_compile passed, Cian tests **7 passed**, полный pytest **613 passed, 38 subtests passed**; GitHub Actions PR #199 — **3/3 checks passed**.

Staging Worker, который работал с 2026-12-01, не перезапускался и пока не использует код PR #199; актуальные staging env values в памяти процесса также не подтверждены. Перед controlled restart проверить очередь, процесс и фактическую конфигурацию. Не запускать параллельный Worker и не открывать второй Chrome с тем же профилем.

Подробная диагностика и границы выводов: [CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md](CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md).
