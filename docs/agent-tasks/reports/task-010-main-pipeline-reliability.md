# Task 010 — надёжность обработки и доставки объявлений

## Путь сообщения

- Telegram update поступает в `/telegram`. Ранее обработчик искал только буквальный URL в `message.text`; URL скрытой Telegram-ссылки (`text_link`) и ссылки в подписи к фото не попадал в парсер.
- Cian и Avito после проверки домена ставятся в очередь. Worker выбирает парсер по hostname, отправляет результат в `/worker/complete/<job_id>`, где результат форматируется и отправляется в исходный Telegram chat. Для этих маршрутов уже есть mock-тесты парсера, очереди и доставки.
- Youla обрабатывается непосредственно в webhook. Выбор парсера проверял подстроку `youla.ru` во всём URL, поэтому совпадение в чужом домене или query string могло направить ссылку не тому парсеру. Прямой Youla URL также зря запрашивался resolver-ом до загрузки самим parser-ом.
- VK `wall_post_new` уходит через `send_to_tg` в Telegram-канал. Callback помечал запись обработанной до отправки; ошибки Telegram скрывались, а VK получал `ok`. Отклонённые/пустые media groups могли оставить запись без текста и без фото.

## Что изменено

- Извлечение URL теперь поддерживает Telegram `text_link` и `caption_entities`, сохраняя прежнюю обработку видимых URL.
- Youla маршрутизируется по hostname `youla.ru`/его поддоменам с проверкой схемы и credentials; прямые ссылки нормализуются в HTTPS и пропускают лишний redirect probe.
- Прямой Youla-ответ отправляет одно фото через `sendPhoto`, а при отказе фото/альбома повторяет отправку карточки текстом в исходный chat. VK delivery также проверяет HTTP и Telegram `ok`; одиночный снимок отправляется как `sendPhoto`, отказ альбома и отсутствие скачанных фото сохраняют текстовую доставку. Текст экранируется для HTML parse mode.
- VK callback помечает пост обработанным только после подтверждённого ответа Telegram; при отказе возвращает 503, чтобы событие не считалось успешно доставленным.
- Добавлены mock-регрессии на скрытые и caption URL, Youla host routing, end-to-end Telegram chat id, одно фото и text fallback в Telegram, повтор VK callback после отказа, дедупликацию после успеха и fallback после отказа фото.

## Проверка

Python: `D:\БОТ\GITgabClone\vk-to-telegram-main\.venv\Scripts\python.exe`, Python 3.14.6. Зависимости не устанавливались.

- Целевые: `pytest -q tests/test_listing_pipeline.py tests/test_worker_routing.py tests/test_avito_worker.py tests/test_worker_api.py` — **36 passed, 17 subtests passed**.
- Полный default suite: `pytest -q` — **69 passed, 20 subtests passed**.
- Запуск сделан на временной копии checkout, потому что импорт worker пишет в `logs`, а выделенный source worktree read-only. Копия исключала `.git`, `.venv`, `.env*`, логи, backup/safety-файлы и архивы; её тестовые кэш и bytecode были перенаправлены в отдельный временный каталог, затем временная копия удалена.
- Локальный snapshot `main` отставал от GitHub `main` в двух уже существующих assertions. Во временной копии для полного прогона они были приведены к текущим ожиданиям GitHub `main`; эти синхронизации не включены в PR.
- Выполнялись только mock/unit-тесты. Worker loop, реальные парсеры, Chrome, сайты, CAPTCHA и внешние API не запускались. БД и окружения не затрагивались.
