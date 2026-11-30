# Аудит готовности Avito и Cian

Дата аудита: **2026-11-19**  
Репозиторий: `KiraFox777/vk-to-telegram`  
Проверенная ветка: `main`  
Точный HEAD: **`0b78ddbdc32cbd9b47a002fc2f30069ec9aa8974`**

## Область и источник задания

GitHub API подтвердил, что default branch — `main`. Сравнение текущего `main` с base SHA открытого PR #65 вернуло `identical` (0 коммитов впереди/позади), то есть проверенный main совпадал с `0b78ddbd…`.

Файл `docs/agent-tasks/inbox/005-avito-cian-readiness-audit.md` **отсутствует в main** (GitHub Contents API вернул 404). Поэтому текст задания прочитан из единственного изменённого файла открытого Draft PR #65. Сам PR оставлен без изменений.

Аудит основан на текущих файлах main и их тестах/документации. Локальный `git status` для managed checkout получить не удалось: Git сообщил, что операция должна выполняться внутри worktree, а Git metadata этого checkout недоступны. Источник истины для SHA и файлов — read-only ответы GitHub API; производственные файлы не менялись.

## Схема Avito

```text
Telegram message with URL
  → app.telegram_webhook()
  → resolve_url(): прямая ссылка Avito нормализуется до HTTPS;
    для redirect-ссылки Render проходит redirect-цепочку,
    но останавливается при переходе на Avito
  → enqueue(url, chat_id) в avito_queue.py (в памяти процесса)
  → локальный avito_worker.py: POST /worker/claim
  → process_job() по hostname → parse_avito_listing()
  → parse_avito() → fetch_avito_page() (видимый Chrome/Playwright)
  → извлечение полей и URL фотографий; скачивание/обрезка фотографий
  → Base64, не более 10 фото
  → POST /worker/complete/<job_id>
  → app.worker_complete(): Telegram текст/фото; при успехе — две VK-панели,
    если WORKER_VK_ACTIONS_ENABLED включён
```

## Схема Cian

```text
Telegram message with URL
  → app.telegram_webhook()
  → resolve_url(): прямая ссылка Cian нормализуется до HTTPS;
    redirect-цепочка прекращается до запроса карточки Cian на Render
  → enqueue(url, chat_id) в общей avito_queue.py
  → локальный avito_worker.py: POST /worker/claim
  → process_job() по hostname → parse_cian_listing()
  → fetch_cian_page(): Playwright подключается к Chrome CDP
    на 127.0.0.1:9223, создаёт вкладку, ждёт карточку/challenge
  → parse_cian_html(): поля объявления и image_urls
  → локальная загрузка/обрезка фото, Base64, до 10 фото
  → POST /worker/complete/<job_id>
  → app.worker_complete(): успешный результат или diagnostic_only в Telegram;
    VK-панели вызываются только для обычного успешного результата
```

## Компоненты и риски

| Компонент | Текущее состояние и подтверждение | Риск |
|---|---|---|
| URL и входящий webhook | `app.py:resolve_url`, `telegram_webhook`: hostname Avito/Cian разбирается через URL parser; прямые ссылки не запрашиваются Render. Обе площадки кладутся в общую очередь. | Для Avito acknowledgement проверяет только HTTP status, а Cian проверяет также Telegram JSON `ok`; сбой подтверждения Avito может остаться незамеченным. |
| Очередь | `avito_queue.py:enqueue/claim/begin_send/complete/fail`: потокобезопасная `deque`/`dict`, состояния guarded lock. | Данные и задания не переживают перезапуск процесса; нет durable store или восстановления зависших `processing/sending`. Заявленная документацией архитектура — один процесс, но отказ/рестарт может терять работу. |
| Avito parser и браузер | `avito_worker.py:parse_avito_listing` → `avito_parser.py:parse_avito` → `avito_parser_playwright.py:fetch_avito_page`; открывает видимый Chrome с Avito profile, ждёт до 300 секунд. Parser сам скачивает фотографии; worker передаёт максимум 10. | Реальный браузерный путь и получение фотографий не проверялись. Тесты покрывают dispatch/маппинг worker, но не извлечение из реальной разметки, CAPTCHA и доставку. |
| Cian loader и антибот-поведение | `avito_parser_playwright.py:fetch_cian_page` подключается к CDP `127.0.0.1:9223`. В том же пути вызывается `_arm_cian_session()`, которая пытается импортировать и вызвать `servicepipe_solver.solve()`; до навигации внедряется скрипт, меняющий browser fingerprint-поля. | **P1:** поведение конфликтует с `CIAN_CDP_ARCHITECTURE.md` и `CIAN_SERVICEPIPE_DIAGNOSTICS_2026-11-17.md`, где запрещены автоматическое решение challenge, маскировка автоматизации и fingerprint spoofing; там допускается ручное прохождение в видимом Chrome. Не использовать Cian-путь до отдельного решения этого расхождения. |
| Запуск Cian Chrome/CDP | Loader требует уже доступный CDP на порту 9223. `start_worker.bat` запускает только Worker. `CIAN_CDP_ARCHITECTURE.md` говорит, что CDP ещё не реализован, хотя текущий код уже вызывает `connect_over_cdp`; файл описывает отдельный Chrome launcher как будущую работу. Диагностика от 17.11 фиксирует прежний `ECONNREFUSED 127.0.0.1:9223`. | **P1:** в репозитории не подтверждён штатный запуск выделенного Chrome/CDP и его правильного Cian profile; Worker может забирать задачу, а затем проваливаться до навигации. Предыдущая диагностика — историческое свидетельство, не повторная проверка окружения. |
| Cian parser и фото | `avito_worker.py:parse_cian_listing` → `cian_parser.py:parse_cian_html`; поля нормализуются, неподходящий доступ/заголовок даёт `diagnostic_only`. Фото скачиваются с проверкой HTTP, image Content-Type и тела; отдельно обрабатываются ошибки каждого фото. | Нет проверенной интеграции CDP → фактический HTML → URL фото → Telegram. Счётчик найденных URL и успешно переданных фото различается; точность на текущих карточках не проверялась. |
| Завершение и Telegram | `app.py:worker_complete` резервирует отправку, проверяет HTTP и Telegram JSON `ok`, обрабатывает текст/одиночное фото/альбом; diagnostic-only не вызывает VK. | **P2:** внешний сбой Telegram освобождает резерв только при явном отрицательном ответе. Любое исключение в общей ветке после `begin_send` оставляет `sending`; неопределённый timeout разумно не повторять автоматически, но локальные ошибки также могут блокировать задание. |
| VK-подготовка | После подтверждённой Telegram-доставки вызываются `send_prepare_message` и `send_database_prepare_message`. | **P2:** `complete(job_id, ...)` помечает job `done` до двух VK вызовов; ошибки панелей только логируются и не отражаются в статусе завершения/повтора. Это согласуется с документацией как известная граница, но полной доставкой считать нельзя. |
| Форматирование | `listing_format.py:filter_characteristics/format_rooms`; worker выдаёт согласованные поля Cian и Avito, включая раздельные deposit/prepayment. | Покрытие полей и подписи в конечном Telegram/VK результате неполное для всей цепочки; нужен отдельный контрактный тест между worker и обоими редакторами. |

## Покрытие тестами и пробелы

Тесты изучены статически; **ни один тест не запускался**.

| Критический участок | Имеющееся покрытие | Не покрыто |
|---|---|---|
| URL routing и host validation | `tests/test_worker_routing.py`: прямые ссылки и mocked `requests.get`; запрещённые hostname/credentials. | Весь webhook → enqueue на одной тестовой цепочке; обработка сбоя acknowledgement для Avito. |
| Очередь/статусы | `tests/test_avito_queue.py`: enqueue/claim/complete/fail, защита переходов и резерв отправки. | Рестарт процесса, потеря/зависание очереди и восстановление истёкших заданий. |
| Worker routing/result | `tests/test_avito_worker.py`: parser calls и Render post заменены mock; есть проверки Cian diagnostic и полей. | Реальные browser lifecycle, скачивание Avito/Cian фото, CDP недоступен/занят, end-to-end контракт. |
| Cian HTML parse | `tests/test_cian_parser.py`: статические HTML fixtures, поля, challenge/non-HTML и отклонение чужого URL. | Набор свежих обезличенных HTML fixtures, проверки разных вариантов image JSON-LD и телефона/финансовых полей. |
| Проверка готовности Cian | `tests/test_cian_page_ready.py`: FakePage для готовой карточки и активного challenge. | Вызовы `fetch_cian_page`, CDP attach/detach, таймауты, ручная CAPTCHA, solver/fingerprint-policy. |
| Worker API / Telegram/VK | `tests/test_worker_api.py`: Flask test client; HTTP responses и панели mock; проверяются отказ Telegram и отсутствие VK для diagnostics. | Полный multi-step failure/retry, в том числе VK fail после job `done`, malformed photo payload и все исключения после `begin_send`. |
| VK поля и Worker URL guard | `tests/test_vk_workflow_worker_fields.py`, `tests/test_worker_config.py`. | Сквозная проверка двух панелей на обоих источниках и выбранной конфигурации окружения. |

## История Cian: PR #26

GitHub показывает PR #26 как **open, draft, unmerged**; base у него старый (`1a757a0…`), head `751416f…`. Описание предлагает отдельные Cian queue/worker и отдельную браузерную схему. Текущий main использует общий `avito_queue.py` и `avito_worker.py` с dispatch по hostname. PR проверен только как история; он не сливался и не переносился в рамках аудита.

## Выполненные проверки и результаты

1. Получены метаданные репозитория: default branch `main`.
2. Сверены PR #65 и текущий `main`: PR base SHA `0b78ddbdc32cbd9b47a002fc2f30069ec9aa8974`; compare с `main` — `identical`, 0 ahead/behind. Этот SHA принят точным main HEAD на дату аудита.
3. Попытка получить задание из `main`: **404, файла нет**. Получен changed-file list и patch PR #65: только `docs/agent-tasks/inbox/005-avito-cian-readiness-audit.md`.
4. Прочитаны текущие parser/worker/queue/webhook/formatting файлы, связанные unit tests, README и документы `docs/project-context/`, включая архитектуру, Avito/Cian, CDP и диагностику ServicePipe.
5. Получена метаинформация PR #26: он открыт как Draft и не слит.
6. Запуск тестов, компиляции, Worker, парсеров, браузера, БД, webhook, внешних API и production/staging проверок **не выполнялся**. Это статический аудит; выполнение приложений/тестов не требовалось. Значения `.env` и секретов не читались.
7. Safety-copy, backup, stash, архивы и patch не открывались и не менялись; production и staging не затрагивались.

## Приоритетные проблемы

1. **P1 — Cian automation расходится с установленным manual-only ограничением.** Автоматическое получение/внедрение ServicePipe cookies и fingerprint-masking скрипт вызываются до открытия карточки. Текущие проектные документы запрещают такую автоматизацию.
2. **P1 — не подтверждён воспроизводимый запуск Cian CDP.** Код требует endpoint `127.0.0.1:9223`, но основной Worker launcher запускает только Worker; CDP-документ отстаёт от кода, а диагностика 17.11 описывает отказ подключения.
3. **P1/P2 — очередь недолговечна.** Render restart/process replacement может терять pending/processing jobs; recovery/lease отсутствует.
4. **P2 — завершение job не отражает результат VK-панелей и исключения могут оставить job в `sending`.**
5. **P2 — асимметрия acknowledgements.** Cian enqueue acknowledgement проверяет Telegram JSON `ok`, Avito — только HTTP code.
6. **Покрытие** не доказывает готовность реального браузерного и доставочного цикла. Тестовые моки подтверждают локальные ветви кода, но не CDP, источники страниц, реальные фото или end-to-end.

## Минимальный порядок исправления

1. Отдельной маленькой задачей привести Cian к явно разрешённой ручной модели: отключить автоматический solver/cookie injection и fingerprint-masking, оставить видимый Chrome и ручное прохождение; обновить соответствующий тест/документацию.
2. Отдельно закрыть CDP readiness: один документированный способ запуска выделенного Chrome с отдельным Cian profile и loopback-only портом, понятная ошибка до claim/навигации, тесты на недоступный endpoint без реального объявления.
3. Затем добавить узкие тесты на исключения `worker_complete`, фиксацию результата двух VK actions и симметричный Telegram acknowledgement.
4. Рассматривать durable queue/recovery только отдельной ограниченной задачей, если требования эксплуатации включают переживание restart/нескольких процессов; большой перенос БД для этого аудита не нужен.

### Следующее ограниченное задание

**Task 006:** «Согласовать Cian loader с manual-only ограничением: удалить вызов ServicePipe solver/cookie injection и fingerprint-masking из Cian пути; сохранить видимый Chrome и ожидание ручного прохождения; обновить статические unit tests и docs. Не запускать реальные объявления, solver, worker, API, CDP Chrome или deploy; изменения — только Cian loader, соответствующие тесты и документация».

## Что не запускалось

Не запускались тесты или компиляция; Avito и Cian парсеры, Worker, webhook, Chrome/Playwright, DB, миграции, реальные объявления, Telegram/VK API и production/staging/deploy. В частности, нельзя трактовать покрытие тестами или исторические Cian результаты из документов как новую runtime-верификацию.

**Подтверждение границ:** Cian safety-copy, его локальные незакоммиченные изменения, backup/stash, архивы/patch не затронуты. Production/staging и внешние системы не затронуты.
