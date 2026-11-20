# Подготовка интеграции feature/postgres-foundation → main — 2026-11-20

## Контрольные refs

Репозиторий: KiraFox777/vk-to-telegram.

| Ref | SHA | Роль |
|---|---|---|
| main | 980e07fceb0a522202394a6719e122a40a41d4d5 | Текущая основная ветка на момент аудита |
| feature/postgres-foundation | 9218c8f54baf09e0e340a3ceffc23072b0a61488 | Интеграционная ветка после PR #107 |
| merge base | fe2cdb9b8991ed04965bd6ccac73cd6db5ff27e2 | Общая база |

GitHub compare main...feature/postgres-foundation:
- status: diverged;
- feature ahead: 230 commits;
- feature behind: 52 commits;
- 76 changed files в diff относительно общей базы.
Это не fast-forward. Нельзя делать merge вслепую или массово разрешать конфликты в пользу одной стороны.

## PR #107 — завершённый промежуточный этап

- PR #107 merged в feature/postgres-foundation методом squash.
- Merge commit: 9218c8f54baf09e0e340a3ceffc23072b0a61488.
- Состав: 12 commits, 8 files, 441 additions, 35 deletions.
- GitHub Actions run #936: success; tests и compile application/database modules прошли.
- PR #107 не затрагивал main, Render, базы, live APIs, парсеры или production.

## PR #35 — текущая точка интеграции в main

Существующий PR #35:
- открыт, Draft;
- base: main;
- head: feature/postgres-foundation;
- head SHA совпадает с текущей feature SHA на момент проверки;
- 230 commits, 76 files, 10,850 additions, 602 deletions;
- GitHub сообщает mergeable=false.

Следовательно, PR #35 нельзя считать готовым к слиянию. mergeable=false — блокирующий сигнал GitHub; перед новым PR или merge нужно получить конкретный conflict report и разобрать конфликты. Успешный CI отдельных feature-коммитов не доказывает корректность объединённого дерева.

На merge commit PR #107 не было workflow runs или commit statuses, отображённых GitHub при этой проверке. Это не отменяет успешный run #936 на исходном PR #107 head, но и не является полной проверкой нового объединённого дерева.

## Основные группы изменений feature относительно общей базы

### 1. Приложение и доставка

- app.py: крупная переработка webhook и маршрутизации; optional team auth/queue, durable incoming-event claims/fencing, сохранение прямого Youla server-side пути.
- Youla и Telegram/VK delivery safeguards должны сохранять поведение unknown/ambiguous outcome: неоднозначную отправку нельзя автоматически повторять.
- Публичный VK wall path остаётся отдельным legacy контуром; process-local dedup/uncertain state не переживает рестарт.

### 2. PostgreSQL team foundation

Новые модули: database.py, team_access.py, team_commands.py, team_events.py, team_ingress.py, team_jobs.py, team_vk_adapter.py, team_worker_api.py, listing_history.py; миграции 001 и 002.

Включение TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED остаётся отдельным rollout-решением. Наличие кода и успешных mock-тестов не означает, что production flags можно включить.

### 3. Worker / Cian

- Feature Worker сохраняет legacy API и добавляет optional PostgreSQL queue, Worker identity, lease heartbeat/ownership checks.
- Cian challenge timeout классифицируется как терминальная диагностическая ошибка; автоматический обход CAPTCHA/challenge не добавляется.
- Cian Chrome/CDP lifecycle и локальные изменения требуют отдельного безопасного runtime подтверждения; локальную защищённую копию и незакоммиченные изменения не трогать.

### 4. Тесты и workflows

Feature добавляет team auth/queue/event fencing/heartbeat/listing history/Worker tests и staging integration tests. Staging workflows guarded; повторно запускать staging integration, migrations или bootstrap без отдельного разрешения нельзя.

### 5. Документация

В feature есть архитектурные планы, статусы, handoff, отчёты Task 010–014 и аудит main/feature. При объединении нужно сохранять актуальные документы, не заменяя их старыми версиями из main.

## 52 main-only commits: результат предыдущего аудита

Все 52 main-only commits рассматривались как наша работа за два дня, а не как подозрительные внешние изменения. По предыдущей сверке:
- delivery changes Tasks 010–013 уже представлены в feature; ключевые функции доставки сравнивались и совпадали, feature webhook/Worker развиты дальше;
- PR #79 основан на устаревшем staging snapshot и не должен сливаться;
- feature staging integration workflow содержит больше проверок, чем старая версия main;
- guarded initial-admin bootstrap workflow есть только в main; bootstrap уже был выполнен. Сохранить сам workflow как административный инструмент, если он не конфликтует с текущей структурой;
- тестовые ожидания Worker/Cian из main не должны заменять расширенные feature tests.

Отдельный отчёт: ../agent-tasks/reports/main-feature-integration-audit-2026-11-20.md.

## Обязательные этапы до merge в main

1. Получить актуальный merge/conflict report для PR #35 и проверить конкретные конфликтующие пути. GitHub сейчас сообщает mergeable=false.
2. Разобрать критические файлы по смыслу, а не выбирать целиком main или feature: app.py, avito_worker.py, tests/test_avito_worker.py, tests/test_worker_api.py, avito_parser_playwright.py, tests/test_cian_parser.py, tests/test_cian_page_ready.py, workflows и project docs.
3. Убедиться, что 52 main commits не теряются: сохранить staging admin workflows, безопасные delivery fixes и тесты там, где они не дублируются/не превосходятся feature.
4. Подготовить отдельную integration branch от актуального main или обновить выделенную ветку после явного плана; не менять локальную защищённую рабочую копию и не переключать её ветку.
5. Разрешать конфликты только узкими изменениями. Не делать force-push, reset, clean и массовый checkout одной стороны.
6. Прогнать полный mock/unit CI на результирующем дереве; отдельно убедиться, что все новые модули и migrations попали в итоговый diff.
7. Live staging DB checks, миграции, реальные Telegram/VK диалоги, Worker loop, парсеры и Render deploy — отдельные этапы с отдельным подтверждением.
8. Только после review результирующего diff и зелёного CI запросить отдельное подтверждение пользователя на merge в main.

## Безопасность и текущий запрет

- В рамках этого этапа выполнены только read-only GitHub проверки и обновление документации в feature branch.
- main не менялась; PR #35 не переводился из Draft и не сливался.
- Нет deploy, DB migrations, staging workflow run, live parsers, Chrome, Worker loop, Telegram/VK API calls.
- TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED остаются выключенными.
- VPN для Avito/Cian должен оставаться включённым.
- Не читать и не публиковать секреты; не трогать локальные uncommitted changes, protected Cian backups или Chrome profile.
