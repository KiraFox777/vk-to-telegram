# Avito и Cian: парсинг, Chrome, Playwright, фотографии

Дата актуализации: **2026-11-19**. Описан код GitHub main после PR #30.

## Общий путь

Avito и Cian входят через общий маршрут в app.py, ставятся в одну очередь avito_queue.py, забираются одним локальным avito_worker.py. Worker выбирает parser по hostname. Парсинг обоих сайтов выполняется на Windows через локальный Chrome/Playwright; Render не должен загружать саму страницу объявления напрямую.

## Avito

Путь вызовов:
avito_worker.py → parse_avito_listing(url) → parse_avito(url) из avito_parser.py → browser loader из avito_parser_playwright.py.

Parser result включает:
- title, price, description;
- address/district, latitude/longitude;
- characteristics, rooms/area;
- deposit/prepayment;
- floor/total_floors;
- final URL и photos.

Worker кодирует не более 10 фото в Base64 при передаче на Render. Не переносить лимит 10 внутрь парсера без отдельного решения.

## Cian

Путь вызовов:
avito_worker.py → parse_cian_listing(url) → fetch_cian_page() из avito_parser_playwright.py → parse_cian_html() из cian_parser.py → загрузка/обрезка фото → Base64.

Cian больше не обрабатывается напрямую в Render Telegram webhook. Render ставит ссылку в общую очередь и возвращает пользователю acknowledgement «Объявление Циан принято в обработку».

Поля Cian:
- title, description, price;
- address, district, phone;
- rooms, area, floor, floors;
- deposit, prepayment, utilities;
- images_count, image_urls;
- access, reason, final_url.

Worker нормализует source=cian, total_floors из floors, финансовые поля раздельно и телефон в phone (дальше VK workflow использует owner_phone с fallback).

Если доступ не ok или не удалось определить реальный заголовок, результат становится diagnostic_only=True: отправляется диагностика, VK panels не запускаются.

## Chrome / Playwright

Текущая конфигурация Avito browser loader:
- Chrome executable: C:\Program Files\Google\Chrome\Application\chrome.exe;
- Avito persistent profile: D:\БОТ\AvitoParserProfile;
- headless=False, видимое окно Chrome;
- locale ru-RU;
- navigation wait_until=domcontentloaded;
- начальный navigation timeout 100000 ms;
- ожидание страницы/CAPTCHA до 300 секунд;
- Для Cian отдельный Chrome должен быть подготовлен отдельно; `fetch_cian_page()` не запускает Chrome и не выбирает его профиль.

Cian использует `fetch_cian_page(url, timeout_seconds=300)` и подключается к уже запущенному Chrome через CDP `http://127.0.0.1:9223`. Launcher добавлен в `feature/postgres-foundation` через интеграцию PR #95. Loader проверяет содержимое карточки и признаки CAPTCHA/challenge; HTTP 200 сам по себе не доказывает, что загружена карточка объявления. Если challenge не разрешён до timeout, вкладка остаётся открытой для ручного вмешательства.

Challenge handling — **только ручной**: пользователь проходит проверку в видимом Chrome. Loader не использует solver, автоматически не получает и не внедряет challenge cookies, не подменяет fingerprint и не маскирует автоматизацию.

Avito loader ожидает заголовок страницы объявления и признаки готовности. HTML и screenshot сохраняются для диагностики.

Для запуска отдельного видимого Cian Chrome используйте `start_cian_chrome.bat`. Он задаёт профиль `D:\БОТ\CianParserProfile` и CDP `127.0.0.1:9223`; Avito продолжает использовать `D:\БОТ\AvitoParserProfile`. Перед запуском нужно штатно закрыть Chrome, если он уже использует Cian profile. Наличие launcher в репозитории не подтверждает, что браузер запущен или endpoint доступен.

## CAPTCHA и профиль

- CAPTCHA не обходить автоматически.
- Допустимо только ручное прохождение в видимом Chrome.
- Не запускать два worker одновременно: они могут конфликтовать за один persistent Chrome profile.
- Если Chrome занят другим процессом, сначала разобраться, какой процесс использует профиль; не удалять lock/profile-файлы наугад.

## Cian CDP detach runtime verification — 2026-11-19

- Локальный Windows Task 014 подтвердил: после `connect_over_cdp()`, создания/закрытия только тестовой `about:blank` вкладки и `playwright.stop()` Chrome PID `24320` остался запущен, listener `127.0.0.1:9223` и CDP endpoint продолжили отвечать, ручная вкладка `about:blank` сохранилась.
- `browser.close()` и `context.close()` не вызывались; безопасными для этого сценария подтверждены только закрытие собственной вкладки и `playwright.stop()`.
- Это изолированный browser-lifecycle тест, не live Cian parse и не интеграция Worker.
- Важно: committed BAT launcher пока не подтверждён. Из-за кириллического пути он вывел ошибку; локальный временный workaround запустил Chrome, но тоже напечатал ложный ERROR после старта. Требуется отдельный repository fix и проверка launcher.
- Подробный отчёт: `docs/agent-tasks/reports/014-cian-cdp-detach-runtime-verification.md` (PR #97).

## Фото

- Worker передаёт максимум 10 фото.
- Cian: скачивание с проверкой HTTP, Content-Type image/* и непустого тела; фото обрабатывается crop_cian_photo(); ошибки отдельных фото логируются в logs/render_transfer.log.
- Avito: worker читает полученные parser photo streams и кодирует Base64.
- Проверять фактический счётчик фото на каждом реальном тесте; число найденных URL может отличаться от числа успешно скачанных фото.

## Логи

- logs/render_transfer.log — worker job events, parsing, ошибки фото, связь с Render.
- logs/avito_diagnostics.log — browser loader диагностика.
- avito_page.html / avito_page.png — диагностические артефакты Avito в рабочей директории.

Логи/HTML могут содержать URL, телефоны и другие данные объявлений; перед публикацией очищать их.

## Production test checkpoint — 2026-11-12

Cian проверен после deploy на двух реальных объявлениях:
- 16 000 ₽/мес., 41 м², этаж 5/10 — 9 фото, доставлено 9/9;
- 14 000 ₽/мес., 28 м², этаж 1/16 — 6 фото, доставлено 6/6.

Второй listing title содержал «студия», но поле комнат было выведено как «1-комнатная квартира». Это наблюдение для отдельной проверки нормализации комнат, не доказательство, на каком слое возникает преобразование.

Следующий тест — Avito. Перед ним пользователь должен выключить VPN; тест запускать только после явного подтверждения.


## Диагностика Cian / ServicePipe — 2026-11-14—2026-11-17

Свежие наблюдения и точные ограничения выводов вынесены в отдельный документ: [CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md](CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md).

Кратко:
- В отдельных попытках Chrome/Playwright получал пустую страницу вместо карточки; в консоли наблюдались ошибки CORS preflight и `net::ERR_FAILED` для ресурсов `servicepipe.tech`.
- В отдельном задании Worker получил `ECONNREFUSED 127.0.0.1:9223`. Это ошибка подключения к локальному CDP endpoint до загрузки страницы Cian; она не доказывает блокировку Cian.
- Обычный Chrome открыл главную страницу Cian, а одна проверенная карточка после challenge показала 404. Нельзя распространять этот результат на весь сайт.
- Пакет `servicepipe-solver` версии 0.1.0 был обнаружен в локальном venv, но расхождение между `pip show` и логом `servicepipe_solver_not_installed` не разрешено. Пакет не запускать и не использовать для автоматического прохождения защиты.
- CAPTCHA и challenge остаются только ручным действием в видимом Chrome. Не добавлять solver, fingerprint spoofing, автоматический proof-of-work или иные механизмы обхода.
- Пользователь подтвердил, что Avito в итоге работает; прежняя тревога по Avito была ложной. Не считать Avito-парсер сломанным.

Эти наблюдения не означают, что исходники изменены, CDP настроен, solver запущен или Render обновлён.


## Cian Tasks 006–009 — состояние на 2026-11-19

- Task 006 интегрирован в `feature/postgres-foundation` через PR #95: Cian challenge обрабатывается вручную; Cian-specific solver, cookie injection и fingerprint masking удалены. Автоматическое прохождение CAPTCHA не используется.
- Task 008 интегрирован через PR #95: `start_cian_chrome.bat` запускает видимый Chrome с отдельным профилем `D:\БОТ\CianParserProfile` и CDP, ограниченным `127.0.0.1:9223`. Профиль Avito остаётся отдельным.
- Task 009: целевые тесты `tests/test_cian_chrome_launcher.py` и `tests/test_cian_page_ready.py` — **7 passed**; `py_compile avito_parser_playwright.py` — успешно.
- Локальная проверка процессов Chrome завершилась отказом Windows в доступе к CIM/tasklist; безопасно подтвердить, свободен ли профиль, не удалось. Поэтому Chrome не запускался, launcher не исполнялся, listener 9223 и `/json/version` не проверялись.
- В `fetch_cian_page()` Playwright подключается к уже запущенному Chrome по CDP, создаёт отдельную страницу и закрывает её в обычном `finally`; при challenge/неготовой карточке выставляется `keep_page=True`. Сохранение Chrome и ручных вкладок после завершения Playwright client не доказано локальным экспериментом.

**Текущий вывод:** код, launcher и mock/static tests перенесены в feature branch, но browser lifecycle runtime verification остаётся открытой задачей. Не считать Task 009 подтверждением работающего CDP listener или безопасного detach.
