# Session handoff — 03.12.2026

## Цель текущего этапа

Поддерживать отдельную публичную витрину KiraF, не раскрывая внутреннюю инфраструктуру и не меняя приватный рабочий процесс.

## Репозитории и подтверждённые точки

| Назначение | Репозиторий | Видимость | Подтверждённая точка |
|---|---|---|---|
| Основная разработка | `KiraFox777/vk-to-telegram` | Private | main `271b4f3574d385ac5ca120f55f72794f7716cb3e` |
| Публичная витрина | `KiraFox777/KiraF-public` | Public | main `c190dc7efdb65ec886a2897046bbb4f46bba39a0` |

Приватный репозиторий — единственный source of truth. Публичный repo — ручная curated-публикация, не зеркало.

## Что опубликовано

1. `README.md`
2. `LICENSE` — proprietary license
3. `.gitignore`
4. `requirements.txt`
5. `SECURITY.md`
6. `docs/architecture-overview.md`
7. `address_utils.py`
8. `listing_format.py`
9. `district_house_rules.py`

Три Python helper-файла сверены с приватным источником по SHA. После публикации все 9 файлов повторно загружены и просмотрены. Целевой поиск известных шаблонов GitHub/Telegram/Slack/AWS tokens, private-key markers, DB URL credentials, внутренних Render/Cloud/Aiven доменов и Windows local paths не дал совпадений.

**Граница доказанного:** это не скан всей истории Git, не статический анализ всего проекта и не гарантия отсутствия любых уязвимостей. Не утверждать обратное.

## Лицензия

Текущая LICENSE запрещает общее использование, копирование, изменение, распространение и коммерциализацию без письменного разрешения. Она не является open-source лицензией. В качестве правообладателя указано `KiraFox777`; перед дальнейшим юридическим закреплением подтвердить, что это корректное имя правообладателя, либо заменить его на юридическое имя/компанию по решению владельца.

## Следующий этап: dependency-first parser audit

Проверять последовательно, без публикации файлов до завершения review:

- `youla_parser.py`
- `avito_parser.py`
- `avito_parser_playwright.py`
- `cian_parser.py`
- связанные helper modules и data files, которые реально требуются импортами.

Для каждого файла проверить:
- imports и транзитивные зависимости;
- environment variable names (не значения);
- URL, hostnames, service IDs и endpoint details;
- локальные абсолютные пути и browser profile paths;
- персональные/клиентские данные и внутренние datasets;
- антибот/CAPTCHA поведение и внешние side effects;
- достаточность тестов и возможность безопасной изолированной публикации.

Не переносить parser module отдельно от нужных зависимостей. Если dependency graph слишком тесно связан с приватной инфраструктурой, оставить код закрытым или подготовить отдельный безопасный демонстрационный пример.

## Пока не публиковать

- `address_districts_final.json` и другие рабочие address datasets — требуется отдельная оценка и решение.
- `worker_config.py`, `.env.staging.example`, любые env-файлы.
- Render URLs/IDs, Aiven host/port, Windows local paths, Chrome profiles и operational notes.
- Приватные docs, diagnostic captures, logs, customer/listing data, screenshots и binaries.
- Любые секреты или значения env. Секреты в GitHub не добавлять — это постоянное правило.

## Правила безопасности и эксплуатации

- Не менять visibility приватного репозитория.
- Не сливать PR #172/#173 и не менять их состояние без отдельного разрешения.
- Не трогать production Render или production DB.
- Не трогать основной Oregon staging service; Frankfurt staging Auto Deploy остаётся OFF.
- Не читать `.env` или `.env.staging`, не получать и не раскрывать Render env values.
- Не запускать локальный Windows Worker и production launchers.
- Не менять Telegram webhook, не отправлять сообщения/посты VK и не вызывать внешние API без отдельного разрешения.
- Не выполнять миграции, deploy, paid resource creation или billing changes.
- Не удалять backups, artifacts или локальные копии без подтверждения целостности и отдельного плана.

## Рабочий процесс

1. Read-only inspect конкретного файла и зависимостей.
2. Зафиксировать риски и решение: publish / sanitize / hold back.
3. Подготовить только минимальный dependency-complete набор.
4. Выполнить целевые проверки содержимого и тестов.
5. Публиковать последовательно, сверять SHA и повторно сканировать опубликованный набор.
6. Документировать точный scope проверки и ограничения.

## Статус документации

Эта запись создана в отдельной ветке `docs/project-status-public-repo-20261203`. PR должен быть проверен; merge не выполнялся. Никакой код, deploy, DB, Render, Worker, parser или внешняя интеграция в рамках этой документальной работы не запускались.


## First-pass parser dependency audit (read-only)

- Результат: `youla_parser.py`, `avito_parser.py`, `avito_parser_playwright.py`, `cian_parser.py`, `avito_worker.py` и `worker_config.py` пока не публиковать.
- Youla parser загружает `address_districts_streets.json` и `address_districts_final.json` прямо при импорте. Cian parser импортирует Youla resolver и транзитивно требует те же datasets.
- Avito parser зависит от Playwright helper и Youla/address chain. Playwright helper содержит local Chrome/profile assumptions, env names `AVITO_CHROME_USER_DATA_DIR` и `CIAN_CDP_URL`, import-time log directory/FileHandler side effects и ручной CAPTCHA workflow.
- Текущий Cian Worker flow использует `fetch_cian_page` + `parse_cian_html`/photo crop. Docstring `cian_parser.py` описывает только старый HTTP diagnostic path и требует отдельного документального исправления в code PR.
- Подробная карта зависимостей, решений и безопасного плана: [PUBLIC_RELEASE_AUDIT_2026-12-03.md](PUBLIC_RELEASE_AUDIT_2026-12-03.md).
- Аудит был read-only: parser/Chrome/Worker не запускались, внешние сервисы не вызывались, env values/secrets не читались.
