# Public release audit — parser dependency review — 03.12.2026

## Итог первого прохода

**Avito, Cian и Youla parser modules пока не переносить в публичный `KiraF-public`.** Они не являются независимыми файлами: связаны через общий worker, локальный Chrome/Playwright, address resolver и внутренние JSON datasets. Без рефакторинга и повторной проверки публикация отдельных файлов даст неполный или неработающий пример и раскроет лишние operational details.

Проверка выполнена read-only по текущему приватному `main` на SHA `271b4f3574d385ac5ca120f55f72794f7716cb3e`. Файлы повторно получены из GitHub; код и конфигурация не изменялись.

## Dependency map

### Youla

`youla_parser.py` imports:
- `district_house_rules.py`
- `address_utils.py`
- `listing_format.py`
- standard library + `requests` + `beautifulsoup4`

Критически важно: при импорте модуль немедленно читает два файла из директории проекта:
- `address_districts_streets.json`
- `address_districts_final.json`

Без этих datasets импорт модуля не является самодостаточным. Эти рабочие address datasets пока не прошли отдельную privacy/data review и не должны публиковаться автоматически.

### Avito

`avito_parser.py` imports:
- `avito_parser_playwright.py`
- `youla_parser.py`
- `address_utils.py`
- `listing_format.py`
- `requests`, `Pillow`, `beautifulsoup4`

Транзитивно Avito зависит от двух Youla address JSON datasets. `avito_parser_playwright.py`:
- импортирует Playwright и использует persistent Chrome context;
- читает `AVITO_CHROME_USER_DATA_DIR`;
- содержит fallback на локальный Windows Chrome profile path и hardcoded Chrome executable path;
- создаёт относительную папку `logs` и FileHandler при импорте;
- пишет диагностические HTML/log files;
- содержит ручное ожидание CAPTCHA (видимый браузер, ручное решение), а не автоматический обход.

Этот модуль также содержит Cian CDP logic и читает `CIAN_CDP_URL`. Поэтому публикация Playwright helper как «только Avito» раскроет сразу две browser integration paths и локальные operational assumptions.

### Cian

Текущий runtime flow в `avito_worker.py`:
- `fetch_cian_page()` из `avito_parser_playwright.py`;
- затем `parse_cian_html()` и `crop_cian_photo()` из `cian_parser.py`.

`cian_parser.py` imports:
- `youla_parser.get_district_by_address`;
- `address_utils.normalize_street_name`;
- `requests`, `Pillow`, `beautifulsoup4`.

Следовательно, даже HTML-only parser зависит при импорте от Youla и address JSON datasets. В модуле есть обычный HTTP probe `probe_cian_listing()`, но worker runtime использует Playwright HTML flow. Docstring в начале `cian_parser.py` описывает модуль как одноразовую HTTP-диагностику из Render; это не соответствует полностью текущему использованию `parse_cian_html()` в Worker. Это документальное расхождение, не исправлять в рамках public-release audit без отдельной code task и тестов.

### Worker/configuration

`avito_worker.py` связывает parser modules с Render endpoints, dotenv, worker authentication, queue modes и operational logging. `worker_config.py` содержит:
- production/staging Render URLs;
- production/staging Chrome profile paths;
- CDP port constraints;
- environment validation and worker isolation rules.

Эти файлы не предназначены для публичного копирования без специальной безопасной демонстрационной версии. Секретные значения в проверенных фрагментах не требовались и не извлекались; сами operational URLs/paths/IDs не являются токенами, но раскрывают внутреннюю топологию и должны оставаться закрытыми.

## Security / privacy observations

- В проверенных parser files не выявлен явный секрет или токен по выполненному целевому поиску.
- Есть локальные Windows paths, Chrome profile assumptions, local CDP endpoints, log file names, browser behavior and operational integration details.
- Youla parser imports internal address datasets at module import time.
- Cian parser transitively imports the same datasets.
- Playwright helper has import-time filesystem side effects (log directory/file setup).
- CAPTCHA handling is manual; do not alter this into automated bypass. Public docs/code must not suggest bypassing access controls.
- This is a scoped source review, not a complete historical Git audit, dependency vulnerability scan, or certification.

## Decision matrix

| Candidate | Decision | Reason |
|---|---|---|
| `address_utils.py` | Already public | Shared helper; content SHA matched private source |
| `listing_format.py` | Already public | Shared helper; content SHA matched private source |
| `district_house_rules.py` | Already public | Shared helper; content SHA matched private source |
| `youla_parser.py` | Hold back | Imports internal address JSON datasets at import |
| `avito_parser.py` | Hold back | Depends on Playwright helper and Youla/address chain |
| `avito_parser_playwright.py` | Hold back | Local Chrome paths, profiles, CDP, logs, CAPTCHA workflow; dual Avito/Cian role |
| `cian_parser.py` | Hold back | Imports Youla/address dataset chain; stale module description |
| `avito_worker.py` | Do not publish | Internal orchestration, auth, queue and Render integration |
| `worker_config.py` | Do not publish unchanged | Internal URLs, profile paths, CDP and deployment guards |
| Address JSON datasets | Hold back | Need independent data/privacy review and explicit approval |

## Recommended next work

1. Keep all parser/worker/config files private for now.
2. Consider decoupling address resolution behind an injected function/interface so parser modules can be tested without importing `youla_parser.py` and loading private JSON datasets.
3. Consider moving Playwright configuration, log setup and browser profile selection out of module import scope into explicit runtime configuration. Keep CAPTCHA manual.
4. Update `cian_parser.py` module documentation in a separate code PR to describe both HTTP probe and Playwright HTML parsing responsibilities accurately.
5. Build a small synthetic demo/test fixture using fictional addresses and local HTML samples if a public parser showcase is still desired. Do not copy real address datasets or customer/listing captures.
6. Only after refactor, dependency-complete tests, and a fresh targeted scan decide whether any parser component can be released.

## Operational boundary

No parser was executed. No browser/Chrome was launched. No Worker was started. No Render, database, Telegram, VK, Youla, Avito or Cian external request was made. No secrets or environment variable values were read. No code/config/data file was changed.
