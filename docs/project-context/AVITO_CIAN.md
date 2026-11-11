# Avito и Cian: парсинг, Chrome, Playwright, фотографии

Дата актуализации: **2026-11-12**. Описан код GitHub main после PR #30.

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
- persistent profile: D:\БОТ\AvitoParserProfile;
- headless=False, видимое окно Chrome;
- locale ru-RU;
- navigation wait_until=domcontentloaded;
- начальный navigation timeout 100000 ms;
- ожидание страницы/CAPTCHA до 300 секунд;
- общий профиль используется обоими сайтами.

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
