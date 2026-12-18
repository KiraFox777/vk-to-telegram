# Avito и Cian: парсинг, Chrome, Playwright, фотографии

Дата актуализации: **2026-12-11**. Текущий кодовый источник — интеграционная ветка `fix/telegram-legacy-callback-idempotency`, PR #245 (Draft/Open/unmerged); исторические runtime checkpoints ниже не означают, что браузер или Worker сейчас запущены.


## Актуальное состояние Cian/Worker — 2026-12-11

- Cian loader по-прежнему подключается к уже запущенному Chrome через CDP и не запускает браузер самостоятельно. В code config staging CDP URL остаётся `http://127.0.0.1:9224`.
- Добавлено восстановление после ручного challenge в другой вкладке того же CDP browser context: loader должен сначала увидеть challenge marker в соседней Cian-вкладке, дождаться, пока эта вкладка станет ready, и один раз перезагрузить исходный URL с `wait_until=commit`. CAPTCHA не решается и не обходится автоматически.
- Важный runtime blocker: текущая конфигурация ожидает staging CDP port 9224, но фактическое соответствие активного Chrome process → user-data profile → port не подтверждено повторно. Не запускать staging Worker, пока read-only проверкой не подтверждено, что 9224 принадлежит именно staging Cian profile. Не закрывать и не перенаправлять Chrome profiles без отдельного согласия.
- Результаты CI не являются browser E2E: в этой сессии Chrome profiles не открывались, CAPTCHA не проходилась, Cian объявления не загружались, Worker не запускался.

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

### Synthetic HTML regression fixtures — 2026-12-04

- Фактический слой извлечения полей находится в `avito_parser.py`: `extract_price()`, `extract_description()`, `extract_address()`, `extract_coordinates()`, `extract_avito_characteristics()` и `extract_avito_photos()`.
- Добавлены только синтетические HTML fixtures в `tests/fixtures/avito/`; в них нет реальных объявлений, контактов или пользовательских данных.
- `tests/test_avito_parser_fixtures.py` фиксирует приоритет DOM/meta источников, JSON fallback для цены и адреса, отсутствие координат, фильтрацию характеристик, дедупликацию фото и сохранение порядка URL.
- В PR #185 исправлено декодирование JSON fallback-строк: обычная кириллица больше не проходит через `unicode_escape` и не превращается в mojibake; экранированные `\\uXXXX` остаются поддержаны. Добавлен отдельный regression test.
- В PR #187 извлечение `product:price:amount` переведено с regex на BeautifulSoup, поэтому порядок атрибутов `property` и `content` больше не влияет на результат; добавлен regression test.
- Production parser changes ограничены этими двумя локальными extraction helpers; browser/Worker/navigation flow не менялся. Загрузка изображений, Chrome/Playwright, сеть, Worker и внешние API тестами не вызываются.
- Fixtures покрывают текущие helper functions, но не гарантируют, что будущая реальная разметка Avito будет идентична синтетическим примерам.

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
- Playwright использует установленный Google Chrome через `channel="chrome"` по умолчанию; необязательные overrides: `AVITO_CHROME_EXECUTABLE_PATH` или `AVITO_CHROME_CHANNEL`;
- Avito persistent profile в production: `D:\БОТ\AvitoParserProfile`;
- headless=False, видимое окно Chrome;
- locale ru-RU;
- navigation wait_until=domcontentloaded;
- начальный navigation timeout 100000 ms;
- ожидание страницы/CAPTCHA до 300 секунд;
- Для Cian отдельный Chrome должен быть подготовлен отдельно; `fetch_cian_page()` не запускает Chrome и не выбирает его профиль.

Cian использует `fetch_cian_page(url, timeout_seconds=300)` и подключается к уже запущенному Chrome через CDP. В production endpoint по умолчанию — `http://127.0.0.1:9223`; staging задаёт `CIAN_CDP_URL=http://127.0.0.1:9224`. Loader проверяет содержимое карточки и признаки CAPTCHA/challenge; HTTP 200 сам по себе не доказывает, что загружена карточка объявления. Если challenge не разрешён до timeout, вкладка остаётся открытой для ручного вмешательства.

Challenge handling — **только ручной**: пользователь проходит проверку в видимом Chrome. Loader не использует solver, автоматически не получает и не внедряет challenge cookies, не подменяет fingerprint и не маскирует автоматизацию.

Avito loader ожидает заголовок страницы объявления и признаки готовности. HTML и screenshot по умолчанию не сохраняются. Для разовой диагностики нужно одновременно задать `AVITO_SAVE_PAGE_DIAGNOSTICS=1` и непустой `AVITO_DIAGNOSTICS_DIR`; файлы `avito_page.html` и `avito_page.png` создаются только внутри указанной директории. Одной переменной с директорией недостаточно — требуется явный opt-in.

### Изолированные staging Chrome profiles — 2026-12-07

- Staging Avito profile: `D:\KiraF-Staging\AvitoChromeProfile`.
- Staging Cian profile: `D:\KiraF-Staging\CianChromeProfile`.
- Staging Cian CDP: `http://127.0.0.1:9224`, loopback only.
- Один установленный Chrome используется с двумя отдельными постоянными user-data directories. Avito и Cian не должны одновременно использовать одну папку профиля.
- Локальный `.env.staging` должен содержать `AVITO_CHROME_USER_DATA_DIR=D:\KiraF-Staging\AvitoChromeProfile`, `CIAN_CHROME_USER_DATA_DIR=D:\KiraF-Staging\CianChromeProfile` и `CIAN_CDP_URL=http://127.0.0.1:9224`. Не выводить и не коммитить содержимое `.env.staging`; в Git хранится только безопасный шаблон `.env.staging.example`.
- Staging Cian launcher: `start_cian_chrome_staging.bat`. Он запускает видимый Chrome с Cian profile и портом 9224. `fetch_cian_page()` только подключается к уже запущенному Chrome по `CIAN_CDP_URL`; сам профиль выбирает launcher, не Playwright loader.
- Production остаётся отдельно: Avito profile `D:\БОТ\AvitoParserProfile`, Cian profile `D:\БОТ\CianParserProfile`, Cian CDP `127.0.0.1:9223`. Не копировать staging-изменения поверх production и не использовать production-профили для staging.
- 2026-12-07: staging Cian profile создан как отдельная копия действующего staging Avito profile после ручной авторизации пользователя на Cian в исходном профиле. Chrome был штатно закрыт перед копированием. Robocopy сообщил: 358 каталогов, 6 638 файлов, 0 ошибок; размер копии после создания — около 0,719 GB.
- Проверены `Local State`, `Default\Preferences`, `Default\Network\Cookies`, `Default\Login Data` и `Default\Local Storage\leveldb`. Старый путь `Default\Cookies` отсутствует — это нормально для используемой структуры Chrome, актуальная база находится в `Default\Network\Cookies`.
- Новая Cian-копия запущена с `--remote-debugging-port=9224`; `/json/version` вернул Chrome 157.0.8103.39 / Protocol 1.3. Пользователь подтвердил, что главная страница Cian открылась и авторизация сохранилась.
- Удалена только старая staging Avito backup-папка `D:\KiraF-Staging\AvitoChromeProfile.backup-20261207-135715` (около 85 MB) после проверки, что она не используется Chrome и новая Cian-копия существует. Текущий Avito staging profile, новый Cian staging profile и оба production profiles не удалялись и не изменялись.
- Этот checkpoint подтверждает создание профиля, сохранение Cian-сессии и доступность CDP endpoint. Он **не** подтверждает прохождение Cian объявления через Worker, `fetch_cian_page()`, парсер, загрузку фотографий или Telegram/VK delivery.
- В дальнейшем запускать Cian только с профилем `CianChromeProfile` и CDP 9224. Перед копированием/удалением/переносом профиля закрывать Chrome, который его использует. Не копировать один профиль, пока Chrome работает с ним.

Для production запуска отдельного видимого Cian Chrome используйте `start_cian_chrome.bat`. Он задаёт профиль `D:\БОТ\CianParserProfile` и CDP `127.0.0.1:9223`; Avito продолжает использовать `D:\БОТ\AvitoParserProfile`. Перед запуском нужно штатно закрыть Chrome, если он уже использует Cian profile. Наличие launcher в репозитории не подтверждает, что браузер запущен или endpoint доступен.

## CAPTCHA и профиль

- CAPTCHA не обходить автоматически.
- Допустимо только ручное прохождение в видимом Chrome.
- Пользовательский эксперимент 2026-12-07 подтвердил, что Cian challenge в конкретной сессии отображался как Yandex SmartCaptcha на маршруте `/cian-captcha/`; после ручного нажатия «Я не робот» сайт вернул пользователя к объявлению. Не делать из одного прохождения вывод, что CAPTCHA больше не появится.
- Раздельные профили нужны для независимых cookies/session storage и исключения конфликтов Chrome/Playwright. Нет подтверждения, что история Avito повышает доверие Cian или что копирование общего профиля устраняет CAPTCHA.
- Стабильный отдельный Cian profile, сохранённая сессия, постоянный сетевой маршрут и умеренная частота запросов — разумные условия для дальнейшего наблюдения, но не гарантия отсутствия CAPTCHA.
- Не запускать два worker одновременно: они могут конфликтовать за один persistent Chrome profile.
- Если Chrome занят другим процессом, сначала разобраться, какой процесс использует профиль; не удалять lock/profile-файлы наугад.

## Фото

- Worker передаёт максимум 10 фото.
- Cian: скачивание с проверкой HTTP, Content-Type image/* и непустого тела; фото обрабатывается crop_cian_photo(); ошибки отдельных фото логируются в logs/render_transfer.log.
- Avito: worker читает полученные parser photo streams и кодирует Base64.
- Проверять фактический счётчик фото на каждом реальном тесте; число найденных URL может отличаться от числа успешно скачанных фото.

## Логи

- logs/render_transfer.log — worker job events, parsing, ошибки фото, связь с Render.
- logs/avito_diagnostics.log — browser loader диагностика.
- `avito_page.html` / `avito_page.png` — создаются только при явном opt-in через `AVITO_SAVE_PAGE_DIAGNOSTICS=1` и заданный `AVITO_DIAGNOSTICS_DIR`; автоматического сохранения в рабочую директорию нет.

Логи/HTML могут содержать URL, телефоны и другие данные объявлений; перед публикацией очищать их. Диагностическую директорию хранить локально и не добавлять в Git.

## Production test checkpoint — 2026-11-12

Cian проверен после deploy на двух реальных объявлениях:
- 16 000 ₽/мес., 41 м², этаж 5/10 — 9 фото, доставлено 9/9;
- 14 000 ₽/мес., 28 м², этаж 1/16 — 6 фото, доставлено 6/6.

Второй listing title содержал «студия», но поле комнат было выведено как «1-комнатная квартира». Это наблюдение для отдельной проверки нормализации комнат, не доказательство, на каком слое возникает преобразование.

Следующий тест — Avito. VPN должен оставаться включённым; любые реальные проверки запускать только после отдельного явного подтверждения.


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


## Cian launcher — Windows runtime verification (2026-11-19)

После PR #99 (`fix: make Cian Chrome launcher Unicode-safe`, merge commit `e200026567f2d865123ca739eedf97f4f10481cf`) выполнена отдельная проверка BAT на Windows:

- Для проверки получена точная версия `start_cian_chrome.bat` из `feature/postgres-foundation` (blob `48381eb815feaee6de6d31947c220e95127871a8`) и сохранена под отдельным именем `start_cian_chrome_pr99_test.bat`; локальные защищённые файлы не перезаписывались.
- Статические проверки тестового файла: ASCII-only, Unicode path construction, loopback CDP и порт 9223 — все пройдены.
- После штатного закрытия ранее работавшего Chrome launcher был запущен. `GET http://127.0.0.1:9223/json/version` вернул Browser `Chrome/157.0.8103.39`, Protocol-Version `1.3`.
- Это подтверждает запуск Chrome launcher-ом и доступность CDP endpoint на loopback в данном Windows окружении.

Ограничения результата:
- Это не тест Cian Worker, `fetch_cian_page()`, реальной карточки объявления, challenge flow или доставки результата.
- Это не заменяет Task 014: Playwright detach runtime проверялся отдельно и подтвердил сохранение Chrome/ручной вкладки в конкретном эксперименте, но не весь путь парсера.
- Реальные объявления не обрабатывались; Worker и внешние Telegram/VK API не запускались.
- После успешной проверки Chrome оставлен работающим. Не запускать второй Chrome с тем же профилем; перед следующим запуском штатно закрыть его.


## Diagnostic-only results in the team queue

При HTTP 200 парсер ЦИАН возвращает `invalid_page`, если в HTML отсутствуют цена, адрес, площадь, этаж, телефон, залог, предоплата и непустой блок описания объявления. Заголовка, картинки для предпросмотра или общего описания сайта недостаточно. Worker в таком случае возвращает диагностику до загрузки фотографий. Это эвристика для пустых страниц. Она может отклонить настоящее объявление, у которого видны только заголовок и фотографии.

Cian parser results with `diagnostic_only=true` are not treated as successfully parsed listings. The PostgreSQL team-worker API sends a warning containing the failure reason, access state and source URL through the user's original Telegram/VK destination. If that warning is confirmed delivered, the queue job completes, but the URL is not added to successful listing history. If delivery is ambiguous, the job remains `unknown` and is not automatically resent.

This path is covered by mock-only tests in PR #101. It does not verify a live Cian challenge, browser session, real Worker or external message delivery.


## Cian manual challenge timeout handling (PR #104)

The Cian loader raises the typed `CianPageNotReadyError` only when its explicit page-readiness wait expires. It carries an access classification, reason and URL:

- Active challenge markers at timeout produce `access=challenge`.
- No challenge markers and no recognized listing content produce `access=unavailable`.
- `parse_cian_listing()` converts this typed readiness timeout into `diagnostic_only=true`; the Worker sends it through the existing completion route. After confirmed warning delivery the job completes without successful listing history. Ambiguous delivery remains `unknown` and is not resent automatically.
- Other browser/network/parser exceptions are not converted by this handler and retain the existing Worker failure/retry behavior.
- The timed-out Cian page is still retained for manual inspection/resolution; this change does not close or relaunch Chrome.

PR #104 CI passed (Python tests and compile). Mock tests cover challenge classification, non-challenge missing content and Worker conversion. No live browser, listing, queue, DB or external messaging was exercised. Queue/auth flags remain disabled.


## Cian CDP detach runtime verification — Task 014 (2026-11-19)

- В контролируемом Windows-эксперименте `playwright.stop()` после `chromium.connect_over_cdp()` не завершил Chrome PID `24320`, не закрыл исходную ручную вкладку `about:blank` и не отключил CDP endpoint `127.0.0.1:9223`.
- Скрипт закрыл только созданную им тестовую вкладку; `browser.close()` и `context.close()` не вызывались. Chrome оставили работающим.
- Это подтверждает только проверенный сценарий detach для использованной версии Chrome/Playwright. Это не Worker E2E, не тест реальной карточки Cian и не подтверждение всей цепочки парсинга.
- В отчёте Task 014 также записана неудачная первоначальная попытка запуска BAT и временный локальный workaround. При этом отдельная проверка PR #99 ранее подтвердила запуск точного репозиторного launcher. Перед изменением BAT необходимо сверить фактически использованный в Task 014 blob/версию; не считать отчёт доказательством дефекта текущего PR #99 launcher.
- Подробности и ограничения: [Task 014 report](../agent-tasks/reports/014-cian-cdp-detach-runtime-verification.md). Задание и отчёт перенесены отдельной интеграционной веткой.


## 2026-11-30 — отдельные staging профили для второго Telegram-бота

- В main production Avito loader использует D:\БОТ\AvitoParserProfile, а Cian loader подключается к http://127.0.0.1:9223; production launcher start_cian_chrome.bat использует D:\БОТ\CianParserProfile.
- В подготовленном staging PR эти значения становятся configurable через AVITO_CHROME_USER_DATA_DIR и CIAN_CDP_URL, сохраняя прежние production defaults.
- Новый start_cian_chrome_staging.bat использует D:\KiraF-Staging\CianChromeProfile и loopback port 9224; staging Avito profile: D:\KiraF-Staging\AvitoChromeProfile.
- Для Avito/Cian staging запускать только при включённом VPN. CAPTCHA/anti-bot challenge остаётся ручным действием в видимом Chrome; solver/fingerprint spoofing не добавлять.
- Реальные Chrome/Worker/parser E2E этим кодовым PR не запускаются.


## Avito characteristics section boundary — 2026-12-06

- Исправлена граница извлечения характеристик: заголовок раздела больше не забирает первый `ul`, относящийся к следующему заголовку, если в текущем разделе списка нет.
- Добавлен regression test в `tests/test_avito_parser_fixtures.py`, проверяющий, что характеристика остаётся привязана к фактическому разделу («О доме»), а не ошибочно записывается в предыдущий («О квартире»).
- Изменение ограничено HTML extraction helper; навигация, Chrome/Playwright, загрузка фотографий, Worker, сеть, Render, БД и внешние API не затрагиваются.
- Проверка реальной разметки Avito и browser E2E этим изменением не заявляются; CI должен подтвердить unit/regression suite перед merge.


## Avito JSON description fallback — 2026-12-06

- Запасное извлечение поля `description` теперь допускает пробелы и переносы между именем JSON-поля и двоеточием, как разрешает JSON.
- Добавлен regression test для HTML без основного description-блока и meta description, где JSON содержит перенос строки перед двоеточием.
- Изменение ограничено regex fallback и fixture test; browser/Worker/network/Render/DB не затрагиваются. Реальная разметка Avito и browser E2E не проверялись.


## Cian CDP live diagnostics — 2026-12-10

- В PR #208/#209 Cian loader использует bounded `wait_until="commit"` navigation и отдельный polling готовности; `commit` не считается признаком готовности объявления.
- В тестах Chrome 157 / Playwright 1.62 после ручного прохождения challenge получен полный HTML объявления (примерно 395–470 KB, 1.2–3.4 секунды). Первичная загрузка в отдельных профилях оставалась пустой до ручного refresh/challenge; это поведение пока не объяснено полностью.
- Из глобальных page headers удалён `Upgrade-Insecure-Requests: 1`, поскольку Cian telemetry preflight явно отклонял этот заголовок через `Access-Control-Allow-Headers`. Добавлен regression assertion в `tests/test_cian_page_ready.py`.
- Это устраняет подтверждённую ошибку одного telemetry preflight, но не является доказательством полного исправления ServicePipe challenge. Chromium feature flag не доказан как root cause/fix.
- CAPTCHA остаётся ручной. Нет solver, cookie injection, fingerprint spoofing, Worker E2E, production changes или deploy.
- Полная матрица профилей и следующий план: [Task 015 — Cian live diagnostics and CORS header](../agent-tasks/reports/015-cian-cdp-live-tests-and-cors-header-2026-12-10.md).


## Cian navigation status accuracy — 2026-12-10

- `fetch_cian_page()` no longer substitutes HTTP `200` when `page.goto()` timed out and returned no main-document response. It returns status `0` as an explicit unknown sentinel; `parse_cian_html()` classifies this as `http_error` rather than a confirmed successful listing.
- A focused regression assertion covers this timeout path. This prevents a false success classification; it does not resolve the initial ServicePipe challenge.
- The latest validation must be read from the GitHub Actions run attached to the current PR head, not inferred from earlier green runs.


## Cian manual-refresh response capture — 2026-12-10

- The loader now records the latest HTTP response for the main frame's document.
- If the initial `page.goto(wait_until="commit")` times out and the user manually refreshes Chrome, the response event can provide the actual HTTP status for the ready listing.
- If no main-document response was observed, status remains 0 (unknown); it is never fabricated as HTTP 200.
- Regression test: `test_cian_fetch_uses_main_document_response_after_manual_refresh`.
- This fixes status classification after manual recovery; it does not resolve the initial ServicePipe challenge.
