# Avito и Cian: парсинг, Chrome, Playwright, фотографии

Дата актуализации: **2026-12-05**. Описан код GitHub main после PR #30.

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

Текущая конфигурация browser loader:
- Chrome executable: C:\Program Files\Google\Chrome\Application\chrome.exe;
- Avito persistent profile: D:\БОТ\AvitoParserProfile;
- headless=False, видимое окно Chrome;
- locale ru-RU;
- navigation wait_until=domcontentloaded;
- начальный navigation timeout 100000 ms;
- ожидание страницы/CAPTCHA до 300 секунд;
- профили Avito и Cian не следует считать общими: для Cian предусмотрен отдельный `D:\БОТ\CianParserProfile`; не запускать два процесса Chrome с одним и тем же профилем.

Cian использует fetch_cian_page(url, timeout_seconds=300). Loader проверяет наличие h1 и содержимого body, а также признаки CAPTCHA/challenge. HTTP 200 сам по себе не доказывает, что загружена карточка объявления.

Avito loader ожидает заголовок страницы объявления и признаки готовности. HTML и screenshot сохраняются для диагностики.

## CAPTCHA и профиль

- CAPTCHA не обходить автоматически.
- Допустимо только ручное прохождение в видимом Chrome.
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


## Youla — production photo delivery fix, 2026-12-05

Причина исходного инцидента: Telegram отклонял отправку альбома по удалённым фото-URL (`WEBPAGE_CURL_FAILED`), хотя Youla-страница и извлечение ссылок на фото были успешны. Точная причина отказа CDN/запроса Telegram не установлена; не следует приписывать её конкретному CDN или считать, что проблема была в парсинге объявления.

Исправление в `youla_photo_delivery.py`: приложение само скачивает изображения последовательно (`stream=True`, блоки 64 KiB), сохраняет их во временный каталог и отправляет Telegram multipart-файлами. Лимиты: до 10 фото, 8 MiB на файл, 40 MiB суммарно. Временные файлы удаляются после отправки, постоянного кэша нет. При частичной ошибке отправляются доступные фото; если ни одного не осталось — текст. При явном отказе Telegram предусмотрен ограниченный текстовый fallback; при неоднозначном исходе автоматический повтор запрещён во избежание дублей.

**Реальная проверка:** PR #194 влит в `production-hotfix-base-20261205`, Render deploy commit `a07e196bad10c79100adfecd28abcb8ceca3a6ac` завершён. Пользователь подтвердил, что на production все 6 из 6 фотографий тестового объявления скачались и доставились. Mock-тесты также покрывают multipart upload, пропуск недоступного фото, явный отказ и защиту от повторной отправки при неоднозначном результате.

Границы: подтверждён один успешный production-сценарий с шестью фотографиями. Не заявляется проверка всех предельных размеров/частичных отказов на production, точное измерение RAM или причина конкретного CDN-сбоя.