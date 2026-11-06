# Avito и Cian: парсинг, Chrome, Playwright, фотографии

## Avito

### Путь вызовов

`avito_worker.py` → `parse_avito(url)` из `avito_parser.py` → `fetch_avito_page(url)` из `avito_parser_playwright.py`.

### Извлекаемые данные

В изученной локальной версии `parse_avito()` извлекались:
- заголовок;
- цена;
- описание;
- адрес и район;
- координаты;
- характеристики;
- комнаты и площадь;
- залог;
- этаж и этажность;
- конечная URL;
- фотографии.

Парсер загружает найденные фотографии через `requests`, тайм-аут 30 секунд, обрабатывает каждую фотографию и сохраняет её в результирующем списке. Сам `parse_avito()` не ограничивал список первыми 10 фото. Worker кодировал до 10 фото в Base64, а Render отправлял до 10.

**Не переносить ограничение 10 фотографий внутрь парсера без решения пользователя.**

### Playwright loader Avito

В изученной версии:
- Playwright запускает установленный Google Chrome;
- используется persistent context и постоянный профиль;
- `headless=False`, браузер видимый;
- локаль `ru-RU`;
- навигация с `wait_until="domcontentloaded"`, timeout 100000 мс;
- ожидание готовности страницы — до 300 секунд;
- CAPTCHA проверяется по title/url/body;
- при CAPTCHA предусмотрено время для ручного решения;
- HTML и screenshot сохраняются в рабочей папке;
- context закрывается в `finally`.

Указанный в исходнике Chrome:
`C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe`.

В старом выводе PowerShell профиль отображался с повреждённой кириллицей. Не считать путь повреждённым, пока файл не прочитан как UTF-8 напрямую.

## Cian

### Два уровня парсинга

В `cian_parser.py`:
- `probe_cian_listing(url)` — HTTP запрос через requests;
- `parse_cian_html(html, url, status_code, content_type)` — разбор HTML, полученного другим способом;
- оба используют общий `_parse_cian_response()`;
- `crop_cian_photo()` обрабатывает фотографии.

Поля:
- title;
- description;
- price;
- address;
- district;
- phone;
- rooms;
- area;
- floor;
- floors;
- deposit;
- prepayment;
- utilities;
- images_count;
- image_urls;
- access;
- reason.

### Cian через локальный Chrome

В изученной версии `avito_parser_playwright.py` функция `fetch_cian_page(url, timeout_seconds=300)`:
- открывает Cian через видимый persistent Chrome;
- использует тот же профиль, что Avito;
- ожидает `domcontentloaded`;
- сохраняет HTTP status и Content-Type;
- ожидает заголовок h1 и достаточно текста body;
- отслеживает CAPTCHA/challenge;
- возвращает HTML, title, final URL, status и content type;
- закрывает context в `finally`.

В worker `parse_cian_listing()`:
1. вызывает `fetch_cian_page()`;
2. передаёт HTML в `parse_cian_html()`;
3. формирует нормализованный результат;
4. если `access != "ok"` или нет title, возвращает `diagnostic_only=True`;
5. иначе скачивает до 10 фотографий и кодирует их Base64.

### Важные нюансы Cian

- HTTP 200 не гарантирует, что получена карточка объявления.
- В worker проверяется наличие заголовка, но отсутствие цены/адреса само по себе в изученном коде не блокировало результат.
- Телефон извлекается по маркеру `offerPhone` и нормализуется до 11 цифр.
- Финансовые поля зависят от текстовых меток/DOM.
- Изображения зависят от JSON-LD и meta fallback; если URL не найден, `images_count` может быть 0.
- Challenge/blocked/неполный результат должен оставаться диагностическим и не создавать VK drafts.

Это возможные точки отказа при изменении разметки, а не доказательство текущей поломки.

## Совместный профиль Chrome

Avito и Cian используют один persistent Chrome profile. Не запускать несколько worker-процессов одновременно с одним профилем: возможен конфликт блокировки профиля.

CAPTCHA не обходить автоматическими средствами. Допустим только предусмотренный ручной сценарий в видимом Chrome.

## Фото и лимиты

- Avito parser собирает фотографии; worker ограничивает передачу первыми 10.
- Cian worker в изученной версии скачивает до 10 фото.
- Render completion отправляет до 10 фото.
- Ошибка отдельной фотографии в парсере может быть залогирована и пропущена.
- Проверять реальные ответы Telegram/VK и тип/размер изображений при разрешённом тестировании.

## Не путать версии

Эти детали относятся к локальному снимку, который пользователь показывал в разговоре. GitHub main может не содержать локальные файлы `avito_worker.py` и `avito_parser.py`. Всегда сверять источник, прежде чем менять парсер.
