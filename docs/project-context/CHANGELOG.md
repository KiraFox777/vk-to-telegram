## 2026-12-04 — Avito synthetic HTML fixtures для parser extraction

- Добавлены два искусственных HTML-примера без реальных объявлений или персональных данных: основной DOM layout и fallback JSON/meta layout.
- Добавлен `tests/test_avito_parser_fixtures.py`: проверки цены, описания, адреса, координат, характеристик и фото URL (включая deduplication и порядок).
- Production parser не менялся. Тесты вызывают только функции извлечения из `avito_parser.py`; они не запускают Chrome/Playwright, загрузку фотографий, сеть, Worker или внешние API.
- Изменения подготовлены в отдельной ветке `feature/avito-html-fixtures-20261204`, основанной на diagnostics opt-in checkpoint `ab717911...`. CI и локальная Windows-проверка ожидают выполнения.

---

## 2026-12-04 — Avito page diagnostics теперь opt-in

- Убрано безусловное сохранение `avito_page.html` и `avito_page.png` в рабочую директорию после загрузки объявления.
- Сохранение разрешено только при одновременном явном включении `AVITO_SAVE_PAGE_DIAGNOSTICS=1` (также принимаются true/yes/on) и заданной `AVITO_DIAGNOSTICS_DIR`; файлы создаются только в этой директории.
- Добавлены mock-based regression tests для выключенного режима, неполной конфигурации и сохранения в заданный каталог.
- Обновлены инструкции Avito/Cian и локальной настройки. CAPTCHA flow, navigation, Chrome launch options и `resolve_avito_chrome_profile()` не менялись.
- Chrome/Playwright, Avito/Cian, Worker, Render, DB и внешние API не запускались; runtime/E2E не проверялись.

---

## 2026-12-04 — переносимая конфигурация Chrome для Avito

- Убран жёсткий Windows executable path из `avito_parser_playwright.py`. По умолчанию Playwright использует установленный Google Chrome через `channel="chrome"`, сохраняя видимый браузер и существующий persistent profile.
- Добавлена необязательная переменная `AVITO_CHROME_EXECUTABLE_PATH` для явного пути к браузеру; она имеет приоритет над channel. `AVITO_CHROME_CHANNEL` позволяет выбрать другой установленный Playwright browser channel.
- Добавлены regression tests для default channel, explicit executable, alternate channel и отсутствия machine-specific Windows path.
- Подробности: [AVITO_CHROME_PORTABLE_LAUNCH_2026-12-04.md](AVITO_CHROME_PORTABLE_LAUNCH_2026-12-04.md).
- Chrome/Playwright, Avito/Cian, Worker, Render, DB и внешние API не запускались. Runtime/E2E не подтверждены.

---

## 2026-12-04 — Avito/Cian отвязаны от district resolver в Youla

- Добавлен общий `district_resolver.py`: алгоритм извлечения улицы и приоритеты районных правил перенесены из `youla_parser.py` без намеренного изменения поведения; JSON-справочники загружаются при первом непустом запросе.
- Вынесена чистая нормализация ключей обученных правил в `district_rule_keys.py`; `district_learning.py` использует её без зависимости resolver от DB-модуля.
- Avito и Cian импортируют общий resolver напрямую. В Youla оставлены совместимые `get_district_by_address` и `set_learned_district_rules`; setter синхронизирует обученный snapshot с общим resolver. Поддержана прежняя подмена `youla_parser._LEARNED_DISTRICT_RULES` в тестах.
- Добавлены regression tests для curated exact rule, special house rule, learned exact fallback и отсутствия импорта районной логики из Youla в Avito/Cian.
- Код: commit [1866be9](https://github.com/KiraFox777/vk-to-telegram/commit/1866be99a13d8d826cd200579cde30a2c8c29255), branch `feature/avito-parser-decoupling-20261204-clean`. GitHub Actions [Python tests #47338917703](https://github.com/KiraFox777/vk-to-telegram/actions/runs/47338917703) — success, включая шаг компиляции.
- Локальные Windows-тесты пользователем ещё не запускались; Render, Worker, Chrome/Playwright, Avito и Cian не запускались. Это code/CI validation, не E2E.
- Следующие отдельные этапы: убрать жёсткий Windows Chrome path в `avito_parser_playwright.py`; сделать Avito page dumps opt-in; добавить synthetic HTML fixtures для Avito.

---

## 2026-12-01 — staging E2E Avito → PostgreSQL queue → local Worker → Telegram пройден

- На staging Render `vk-to-telegram-test` подключён второй Telegram-бот `@KiraF_StagingBot`, а локальный Worker запущен из отдельной clone `D:\БОТ\GITgabClone\KiraF-Staging\vk-to-telegram-staging` через `start_worker_staging.bat`.
- Пользователь отправил один и тот же Avito URL дважды. Сервер создал два самостоятельных queue jobs; локальный Worker забрал и завершил оба. Render logs подтвердили два `AVITO QUEUED`, два успешных claim и два completion HTTP 200; затем очередь стала пустой.
- Пользователь предоставил Telegram export: два ack о принятии и два результата объявления с 10 фотографиями. E2E считается успешно пройденным.
- Staging DB — Aiven `proba-postgres-test/defaultdb`; Render PostgreSQL connector к этой БД неприменим. Прямой SQL-аудит статусов именно этих двух job после E2E не выполнялся — не утверждать обратное.
- PR #124 фиксирует 362 tests + 33 subtests и compile checks. PR #124 на контрольной точке остаётся открытым; его код не считать слитым в production main.
- Copilot участвовал в coding workflow; GitHub PR/commit metadata не содержит достоверной построчной атрибуции agent vs ручных изменений. В handoff зафиксированы проверяемый scope PR и CI, без выдуманного авторства.
- Уточнено продуктовое решение: одна кнопка «Добавить объект» должна запускать сохранение и в общей PostgreSQL базе недвижимости, и в VK «Домики 3.0». Нужны независимые статусы, идемпотентность и обработка частичного/неизвестного результата.
- Полный handoff: [STAGING_E2E_AND_HANDOFF_2026-12-01.md](STAGING_E2E_AND_HANDOFF_2026-12-01.md). Production bot, Render, DB и local clone не изменялись.

---
