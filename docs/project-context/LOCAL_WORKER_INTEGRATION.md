# Интеграция Avito + Cian через общий локальный worker

Дата актуализации: **2026-11-12**.

## Итоговый статус

**Влито и развёрнуто.**

- PR [#30 — Integrate shared Avito and Cian local worker](https://github.com/KiraFox777/vk-to-telegram/pull/30) — merged.
- Commit: [59df5d564c122fd878674dd1c1fbad315cc9bc07](https://github.com/KiraFox777/vk-to-telegram/commit/59df5d564c122fd878674dd1c1fbad315cc9bc07).
- Render service vk-to-telegram-1 развернул этот commit; статус LIVE.
- Реальный Cian E2E тест после deploy: два объявления подряд обработаны; 9/9 и 6/6 фотографий переданы; сообщения о подготовке VK и отправка в VK database workflow прошли.
- Avito E2E на production после merge ещё не завершён.

## Что было до интеграции

Ранее маршруты Avito и Cian отличались:
- Avito уже использовал очередь и локальный worker.
- Cian обрабатывался непосредственно в Render webhook через HTTP/requests и фото-отправку.
- В worker существовала подготовка Cian parser/Playwright, но Telegram-вход Cian ещё не был полностью переведён на этот worker path.

Это создавало две разные схемы загрузки объявлений.

## Как выполнена интеграция

### 1. Общий вход в очередь на Render

В app.py:
- добавлены строгие проверки parsed hostname для cian.ru и avito.ru (включая поддомены);
- проверяются HTTP/HTTPS и отсутствие user/password в URL;
- прямые listing URLs Avito/Cian не запрашиваются самим Render для разрешения редиректа;
- HTTP-ссылка на поддерживаемый сайт нормализуется к HTTPS;
- редиректы на Avito/Cian обнаруживаются и передаются worker без загрузки самой страницы объявления на Render;
- Telegram webhook ставит обе категории объявлений в общий avito_queue.enqueue(url, chat_id);
- Cian больше не вызывает probe_cian_listing() в webhook и не скачивает listing/photos на Render.

### 2. Общая очередь

Файл avito_queue.py:
- создаёт job с UUID, URL, chat_id, временем создания и статусом pending;
- хранит jobs в памяти процесса Render в dict/deque под Lock;
- enqueue() добавляет pending;
- claim() атомарно выдаёт pending job и переводит её в processing;
- begin_send() резервирует processing job для внешней доставки;
- release_send() снимает резерв только при подтверждённом отказе внешнего API;
- complete() принимает только sending job и переводит в done;
- fail() допускает error только из pending/processing, не перезаписывая sending/done/error.

### 3. Локальный worker и маршрутизация парсеров

Файл avito_worker.py:
- читает .env;
- проверяет RENDER_SERVICE_URL через worker_config.resolve_render_url();
- проверяет наличие LOCAL_SERVER_SECRET;
- опрашивает POST /worker/claim с интервалом AVITO_WORKER_POLL_SECONDS (по умолчанию 2 сек.; допустимый диапазон 1–3 сек.);
- определяет источник по parsed hostname;
- Avito: parse_avito_listing() → parse_avito();
- Cian: parse_cian_listing() → fetch_cian_page() (visible Chrome + Playwright) → parse_cian_html();
- формирует общую структуру результата;
- сериализует фотографии в Base64, максимум 10;
- отправляет результат на POST /worker/complete/<job_id>;
- при ошибке обработки отправляет POST /worker/fail/<job_id>.

### 4. Конфигурационные предохранители

Файл worker_config.py:
- требует явно заданный RENDER_SERVICE_URL;
- разрешает удалённые адреса только по HTTPS;
- разрешает HTTP только для loopback адресов;
- отклоняет URL с credentials, query или fragment;
- блокирует production Render URL, если явно не задан ALLOW_PRODUCTION_WORKER=true.

Это сделано, чтобы worker не подключался к production молча при локальной диагностике или тесте.

### 5. Завершение job и защита отправки

В app.py:
- worker endpoints защищены X-Local-Secret;
- /worker/complete/<job_id> получает job и резервирует отправку через begin_send();
- если job уже не в допустимом состоянии, endpoint отвечает 409 до внешней отправки;
- Telegram response проверяется по HTTP и Telegram JSON ok;
- подтверждённый отказ Telegram позволяет освободить резерв через release_send();
- при неоднозначном timeout резерв не освобождается автоматически, потому что Telegram мог принять сообщение и ответ потеряться;
- diagnostic-only результат отправляется как диагностика и не запускает VK panels;
- VK wall и VK database handlers вызываются независимо; ошибка одной панели не должна подменять другую.

### 6. Данные VK и отображение

В vk_workflow.py и vk_database.py:
- переносится телефон собственника: канонический owner_phone, fallback на прежнее phone;
- контакт сообщества VK_PHONE остаётся отдельным полем и не подменяется телефоном собственника;
- передаются площадь, этаж, этажность;
- отдельно передаются deposit, prepayment, utilities;
- в VK database исправлена подпись залога (не смешивается с предоплатой);
- цена нормализуется: удаляются пробелы/NBSP-разделители тысяч и суффиксы руб., руб./мес., ₽; итоговый формат wall workflow — 💎 18000 ₽.

### 7. Тесты и CI

Добавлены:
- tests/test_avito_queue.py;
- tests/test_avito_worker.py;
- tests/test_cian_parser.py;
- tests/test_vk_workflow_worker_fields.py;
- tests/test_worker_api.py;
- tests/test_worker_config.py;
- tests/test_worker_routing.py;
- .github/workflows/tests.yml.

CI устанавливает Python 3.11, зависимости из requirements.txt, pytest, запускает pytest -q и py_compile для app.py, avito_queue.py, avito_worker.py.

## Результаты проверки

### Автоматические проверки
- PR #30 CI завершился успешно.
- Итог тестов из CI: 52 passed и 20 subtests passed.
- Компиляция worker modules прошла.
- В PR были исправлены тесты нормализации цены/полей VK до успешного CI.

### Production Cian E2E — 2026-11-12

Два реальных объявления Cian из Пензы:
1. 1-комнатная квартира, 16 000 ₽/мес., 41 м², этаж 5/10 — 9 фото, доставлено 9/9.
2. Студия, 14 000 ₽/мес., 28 м², этаж 1/16 — 6 фото, доставлено 6/6.

В обоих случаях:
- Telegram сообщил о принятии ссылки в обработку;
- пришли данные карточки и фото;
- пользователь получил VK action prompts;
- лог бота сообщил об отправке в VK database workflow.

Это подтверждает работу цепочки на этих двух объявлениях. Это не означает, что был опубликован пост на публичную стену VK: такого подтверждения в логах теста нет.

## Что ещё проверить

- Провести реальный Avito E2E тест на одном объявлении, предварительно выключив VPN и получив подтверждение пользователя.
- Отдельно проверить классификацию студии: во втором Cian объявлении заголовок был «студия», а нормализованное поле комнат в Telegram показало «1-комнатная квартира». Проверить, где формируется эта метка.
- Проверить отказ/пропуск отдельных фотографий и диагностический сценарий challenge.
- Проверить VK wall workflow отдельно от database workflow, не выполняя публикацию без явного согласия пользователя.

## Неизменные ограничения

- Youla не переписывалась в этой интеграции.
- CAPTCHA — только ручное решение в видимом Chrome.
- Не запускать два worker на одном persistent Chrome profile.
- Не менять очередь на Redis/DB без отдельного решения.
- Не публиковать пост автоматически.
- Не раскрывать секреты из .env.


## Актуализация 2026-11-19 — защита Telegram delivery outcome

Tasks 010–013 и интеграция PR #80 усилили отправку результата из Worker:

- Фото/альбом могут иметь одну текстовую fallback-попытку только после подтверждённого отказа или `ConnectTimeout`.
- `ReadTimeout`, общий `ConnectionError`, некорректный ответ и другие неоднозначные исходы не запускают fallback или автоматический повтор: Telegram мог уже принять сообщение.
- Для legacy Worker неоднозначная доставка возвращается как терминальный `unknown`; локальный Worker не сообщает ложный успех и не запускает повтор.
- В PostgreSQL team Worker тот же исход сохраняется в job как `unknown`; администратор сверяет фактическую доставку вручную.
- Это не меняет разделение площадок: Avito/Cian используют локальный Worker, Youla остаётся на серверном пути Render.

CI интеграции PR #80: 265 passed, 20 subtests passed, compile check успешен. Реальная отправка в Telegram/VK и production E2E этим CI не подтверждаются. См. [TELEGRAM_DELIVERY_RELIABILITY.md](TELEGRAM_DELIVERY_RELIABILITY.md).


## 2026-11-30 — staging isolation for the second Telegram bot

- WORKER_ENV_FILE selects .env.staging explicitly. In staging mode, absence of the selected file is fatal; load_dotenv() must not fall back to .env.
- Staging config pins the Render endpoint to vk-to-telegram-test, requires PostgreSQL team queue mode and a distinct local worker secret/ID.
- Avito and Cian profiles are isolated from the existing production profiles. Staging Cian uses loopback CDP port 9224; production remains on 9223.
- The example file contains placeholders only. It is not a real secret file.
- No local Windows files, existing .env, Chrome profiles, Worker processes, or Render/Aiven settings are modified by the GitHub PR.
