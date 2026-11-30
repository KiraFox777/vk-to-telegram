# Аудит жизненного цикла Cian Chrome/CDP

Дата: **2026-11-19**  
Репозиторий: `KiraFox777/vk-to-telegram`

| Назначение SHA | Ветка / состояние | SHA |
|---|---|---|
| База `main` | актуальный `main`; compare с base PR #68 — `identical` | `0b78ddbdc32cbd9b47a002fc2f30069ec9aa8974` |
| Проверяемая реализация после Task 006 | PR #68, `codex/task-006-cian-manual-only-loader-implementation`, open Draft, не слит | `77a3d4f44a6ce4a4e2dc28619e2241e6660eb1f0` |
| Источник задания | PR #69, open Draft, не слит | `74f71708b1022e63fc48f1690415b88b3701188c` |

Task 007 прочитан из единственного файла PR #69, поскольку его файл задания отсутствует в `main`. Аудит относится к коду PR #68, чтобы проверить независимую реализацию до её слияния. Изменения кода, тестов, конфигурации и документации не вносились.

## Подтверждено исходниками

### Вызовная цепочка

```text
app.telegram_webhook() (app.py)
  → для Cian вызывает enqueue(url, chat_id)
  → локальный avito_worker.py получает job через /worker/claim
  → process_job() выбирает Cian по hostname
  → parse_cian_listing(url)
  → fetch_cian_page(url)
  → CDP endpoint http://127.0.0.1:9223
  → browser.contexts[0] → context.new_page() → page.goto(url)
  → HTML и метаданные возвращаются в parse_cian_listing()
```

Основание: `app.py:1063–1092`; `avito_worker.py:79–87, 205–218, 249–279`; `avito_parser_playwright.py:494–554`.

### Chrome launch и профиль

В коде найден один вызов, который запускает браузер: Avito loader вызывает `p.chromium.launch_persistent_context()` с видимым Chrome и Avito profile (`avito_parser_playwright.py:63–78`). В его `finally` вызывается `context.close()` (`avito_parser_playwright.py:194–199`).

Cian loader не вызывает `launch()`/ `launch_persistent_context()`: он подключается к уже работающему браузеру по hardcoded URL `http://127.0.0.1:9223`, выбирает первый context из `browser.contexts` и создаёт в нём страницу (`avito_parser_playwright.py:494–523, 507–509)). В Cian коде нет `user_data_dir`, имени профиля, запуска Chrome или проверки профиля.

В репозитории не найдено `start_cian_chrome.bat` или другого Cian Chrome launcher. В корне найдены только `start_worker.bat`, `stop_worker.bat`, `start_server.bat`, `stop_server.bat`; `start_worker.bat:17–18` запускает только `avito_worker.py`. GUI в `desktop_app.py:26–37, 500–546` управляет только `local_server.py` и `avito_worker.py`; запуска Chrome он не описывает. Вызов `subprocess.run` в `desktop_app.py:77–83` используется для чтения процессов, а не для старта Chrome.

Следовательно, репозиторий не определяет, кто фактически запускает Cian Chrome и какой профиль у этого процесса. `D:\БОТ\CianParserProfile` встречается как ранее согласованный/целевой путь в документации, но не передаётся loader-у и не подтверждает профиль, используемый endpoint.

### Управление страницей и процессами

- На обычном успешном пути функция закрывает созданную страницу в `finally` (`avito_parser_playwright.py:624–633`), затем выходит из `with sync_playwright()`.
- Когда readiness loop заканчивается без готовой страницы, выставляется `keep_page = True` и поднимается `RuntimeError` (`avito_parser_playwright.py:566–598`). При коротком HTML также выставляется `keep_page = True` (`602–604`). В этих двух ветках явный `page.close()` пропускается.
- Если ошибка возникает при `page.goto()` (`549–554`) до выставления `keep_page`, значение остаётся False и loader пытается закрыть страницу.
- В Cian функции нет явных `browser.close()` или `context.close()`. При выходе из блока `sync_playwright()` заканчивается область клиента Playwright.

Сам исходник не доказывает, сохраняются ли внешний Chrome process, context и вкладки после завершения Playwright context manager. Аналогично пропуск `page.close()` после challenge timeout доказывает лишь отсутствие явного закрытия страницы в этом участке функции; он не доказывает, что вкладка фактически переживёт выход клиента.

Worker обрабатывает Cian и Avito в одном последовательном цикле (`avito_worker.py:249–279`), то есть этот цикл сам не запускает параллельные jobs. Однако loader не проверяет профиль или владельца CDP endpoint и не имеет защиты от внешнего Chrome/Worker процесса с тем же профилем. Возможность конфликта между независимыми процессами кодом не исключена. Состояние реального компьютера не проверялось.

## Описано в документации

- `docs/project-context/CIAN_CDP_ARCHITECTURE.md:7, 35–53` корректно оговаривает, что loader подключается к endpoint, не задаёт профиль и не запускает Chrome; launcher не подтверждён.
- Там же `:80–102` добавление отдельного launcher с Cian profile и loopback-only CDP описано как будущий этап, а не сделанный факт.
- `docs/project-context/CIAN_CDP_ARCHITECTURE.md:104–129` прямо говорит, что безопасность detach не подтверждена и её нельзя предполагать.
- `docs/project-context/AVITO_CIAN.md:45–57` также говорит, что Cian Chrome готовится отдельно, loader не выбирает профиль и launcher не подтверждён.
- `docs/project-context/README.md:76–77` обозначает Cian profile как целевую схему и требует проверить его перед запуском.

Есть противоречивые старые записи: `PROJECT_CONTEXT_V1.md:1039–1041, 1214–1221` и `docs/project-context/LOCAL_SETUP.md:67, 81–88` называют Avito profile общим для Cian/Avito. Это не подтверждается текущим Cian кодом и расходится с более новыми Cian документами.

Есть также расхождение по timeout: документация CDP (`CIAN_CDP_ARCHITECTURE.md:136–145`) описывает начальный timeout навигации 100000 мс, тогда как код Cian использует `timeout_seconds * 1000` при значении по умолчанию 300 секунд (`avito_parser_playwright.py:494, 549–554`). Кроме того, readiness timeout сохраняет страницу только на уровне явного `page.close()`; ошибка самой навигации идёт по ветке с попыткой закрыть её.

## Неизвестно без локальной проверки

- Слушает ли на компьютере пользователя процесс Chrome адрес `127.0.0.1:9223`.
- Кто и с какими аргументами запускает этот процесс.
- Какой Chrome profile использует подключённый endpoint.
- Закрывает ли завершение используемой версии Playwright-клиента внешний browser/context или оставляет их активными.
- Сохраняется ли challenge-вкладка после timeout и выхода из `sync_playwright()`.
- Есть ли одновременно другой Chrome/Worker, использующий тот же профиль.

Ни один из этих выводов нельзя считать доказанным только наличием `connect_over_cdp()` или документации о целевой конфигурации.

## Приоритеты и безопасный следующий шаг

1. **P1 — запуск и profile binding не воспроизводимы из репозитория.** Добавить отдельную документированную команду запуска Cian Chrome с отдельным Cian profile и CDP, привязанным только к `127.0.0.1:9223`; не запускать браузер из Worker.
2. **P1 — сохранение внешнего Chrome не подтверждено.** В отдельной будущей задаче определить lifecycle используемой версии Playwright. Если будет разрешён runtime эксперимент, ограничить его пустой локальной страницей и проверкой PID/ручной вкладки; не открывать Cian/Avito объявление и не подключаться к production.
3. **P2 — убрать неоднозначность timeout и профилей в документации.** Согласовать старые записи `PROJECT_CONTEXT_V1.md`/`LOCAL_SETUP.md` с более новым Cian CDP документом и описать отдельно navigation timeout и readiness timeout.
4. Сохранить текущую границу: Avito запускает собственный loader/profile; изменения CDP должны оставаться Cian-specific.

### Следующее bounded-задание

**Task 008:** «Спроектировать и добавить отдельный Cian Chrome launcher с Cian profile и loopback-only CDP; обновить только относящиеся к Cian docs и безопасные статические тесты конфигурации. Не запускать browser, Worker, реальные объявления, сеть, solver, API, БД, Render или deploy. Lifecycle Playwright проверить только в отдельной задаче с явным ограничением runtime теста».

## Выполненные и не выполненные проверки

Выполнено read-only:

- Получены GitHub metadata PR #69 и PR #68; PR #68 подтверждён open Draft/unmerged на head SHA `77a3d4f…`.
- Сравнение текущего `main` с base PR #68 вернуло `identical`; main HEAD — `0b78ddbd…`.
- Прочитаны `app.py`, `avito_worker.py`, `avito_parser.py`, `avito_parser_playwright.py`, `desktop_app.py`, BAT launch scripts и относящиеся к профилям/CDP документы.
- Выполнен статический поиск по Python, BAT/CMD/PowerShell, Markdown и workflow-файлам для `launch_persistent_context`, `connect_over_cdp`, `9223`, Chrome/Chromium, профилей, subprocess и launcher names.

Не запускались:

- `pytest`, любые тесты и компиляция;
- Chrome/Chromium/Playwright, Worker, парсеры и реальные объявления;
- запросы или проверки `127.0.0.1:9223`, сканирование портов и любые сетевые проверки;
- Telegram/VK API, DB, Render, staging/production, миграции или deploy.

Значения env/секретов не читались. Safety-copy, backup, stash, архивы, локальные пользовательские изменения и PR #68 не изменялись. Этот файл — единственный допустимый результат аудита.
