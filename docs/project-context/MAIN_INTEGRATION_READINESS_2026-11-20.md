> **Итоговый статус (обновлено после слияния 2026-11-20):** исторический план ниже выполнен. PR #108 merged методом Merge commit. Текущий main HEAD: `76cb4974aa35070a35b24db27152ec717fadcdc2`; родители — `980e07fceb0a522202394a6719e122a40a41d4d5` и `f35c9914aeeb90528b7940efed251c6c9350fdf1`. CI #999/#1000 прошли на PR HEAD до merge. Для актуального статуса, ограничений и следующих шагов см. [POST_MERGE_MAIN_2026-11-20.md](POST_MERGE_MAIN_2026-11-20.md). Остальной текст документа — снимок состояния на этапе подготовки PR, не текущий статус.

---

# Интеграция feature/postgres-foundation → main — 2026-11-20

## Текущая контрольная точка

| Ref | SHA | Состояние |
|---|---|---|
| main | 980e07fceb0a522202394a6719e122a40a41d4d5 | Не изменён |
| feature/postgres-foundation | 316a553d747f09303c41ae629248246b4918ce9b | Источник интеграции |
| integration/main-preserving-20261120 | 8f961818a62ed5043bbef9c09c9ef1f13240a211 (актуальный HEAD; последние commits — только документационные) | Подготовленная интеграционная ветка |
| merge commit | 840168c287cde08fa5c2e1d97d68c48e0bfaf38c | Родители: main + feature |

PR #108: https://github.com/KiraFox777/vk-to-telegram/pull/108
- открыт как Draft, base main, head integration/main-preserving-20261120;
- GitHub сообщает mergeable=true;
- 273 commits, 66 changed files, 9,425 additions, 283 deletions;
- GitHub Actions run #997 завершился success на документационном HEAD 46fd9a77006f9353ffa9dd2ba510e13161b994fb: pytest и py_compile прошли.
- Последний полный code/test checkpoint ce0e591f694564a381ff046298a39da9da41a9da также прошёл run #985.
- Privacy regression test в tests/test_app_team_auth.py прошёл в run #961.
- CI run #997: https://github.com/KiraFox777/vk-to-telegram/actions/runs/44643755382

PR #35 остаётся открытым Draft с head feature/postgres-foundation и mergeable=false. Он больше не является рекомендуемой интеграционной веткой; PR #108 — проверяемый кандидат, потому что его ветка содержит merge commit с обоими родителями и GitHub сообщает mergeable=true. PR #35 пока не закрывался.

## Как подготовлено объединённое дерево

1. Создана отдельная ветка integration/main-preserving-20261120 от точного main SHA 980e07fceb0a522202394a6719e122a40a41d4d5.
2. Создан настоящий Git merge commit 840168c287cde08fa5c2e1d97d68c48e0bfaf38c с двумя родителями:
   - main: 980e07fceb0a522202394a6719e122a40a41d4d5;
   - feature: 316a553d747f09303c41ae629248246b4918ce9b.
3. В основу дерева взято актуальное дерево feature, а уникальный main-only файл .github/workflows/staging-initial-admin-bootstrap.yml сохранён из main. Другие main-only workflow, тесты и задачи доставки проверены: feature уже содержит соответствующие более полные/новые версии. Поэтому bootstrap — единственный уникальный файл main, который нужно отдельно добавить к feature tree.
4. Сравнение main → integration показывает ожидаемый набор изменений; сравнение feature → integration показывает 9 путей: сохранённый bootstrap workflow; обновлённый README; две правки app.py; regression test приватности; и актуализированные документы проекта. Кодовая разница ограничена удалением дублирующего helper и безопасной заменой полного Telegram webhook log.

## Дополнительные улучшения в app.py

- Удалено второе дублирующее определение _is_youla_host; осталось одно.
- Удалено логирование полного JSON Telegram webhook update. Оно могло раскрывать текст сообщений, данные отправителей и другие поля update в логах. Вместо этого логируются только тип события и наличие message/callback.
- Секреты и значения токенов не читались и не выводились.

## Проверка main-only изменений (52 commits)

Все 52 коммита main-only — наша работа за предыдущие два дня, не считать их посторонними.
- Улучшения доставки Task 010–013 уже присутствуют в feature; основные helper-функции доставки сравнивались, webhook/Worker feature развиты дальше.
- PR #79 — устаревший staging snapshot, переносить его не нужно.
- Feature staging integration workflow новее и содержит расширенную проверку event fencing/heartbeat.
- Уникальный guarded initial-admin bootstrap workflow сохранён без изменения из main.
- Тесты Worker/Cian feature расширяют main и включают свежую диагностику Cian challenge timeout.
- Публичный VK wall delivery остаётся отдельным legacy контуром; process-local dedup/uncertain state не переживает рестарт. Это известный долг, не блокер для включения закрытой team queue.

## Основные компоненты интеграции

- app.py: Telegram/VK webhook, server-side Youla, optional team auth/queue, durable incoming-event claims и fencing.
- PostgreSQL foundation: database.py, team_access.py, team_commands.py, team_events.py, team_ingress.py, team_jobs.py, team_vk_adapter.py, team_worker_api.py, listing_history.py.
- migrations/001_initial_team_bot_schema.sql и migrations/002_incoming_event_claim_tokens.sql.
- Local Worker: legacy API сохранён; optional team queue, worker identity, lease heartbeat и ownership checks.
- Cian: manual challenge timeout превращается в терминальную диагностическую запись; solver/автоматическое прохождение challenge не используется.
- Staging workflow guards и read-only admin/bootstrap tools сохранены.

## Оставшиеся риски и ограничения

1. Успешный CI #966 подтверждает unit/mock тесты и compile, но не подтверждает живую PostgreSQL/Aiven интеграцию, миграции, реальные Telegram/VK private dialogs, Render deploy или работу локального Chrome/Worker.
2. TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED должны оставаться выключенными до отдельного staging verification и отдельного согласия.
3. Миграции 001/002 не запускались в рамках интеграции.
4. Не гарантируется exactly-once для legacy in-memory public VK wall flow.
5. Не выполнялся runtime smoke test локального Cian Chrome/CDP.
6. Telegram/VK webhook и delivery logging не должны включать тела событий, секреты или персональные данные.

## Следующие шаги

1. Просмотреть PR #108 и его diff/CI.
2. Проверить полные результаты тестов и возможные предупреждения/покрытие на GitHub Actions.
3. Провести отдельный code review ключевых участков app.py, Worker, PostgreSQL queue/auth, migrations и workflow guards.
4. После review обновить PR description и попросить отдельное подтверждение пользователя перед merge в main.
5. После merge — отдельно планировать staging verification. Не запускать миграции, live API, Worker loop, парсеры или Render deployment без отдельного разрешения.

## Границы выполненной работы

- Изменялась только ветка integration/main-preserving-20261120 и открывался Draft PR #108.
- main не менялась и PR #108 не сливался.
- Не было deploy, миграций, обращений к Aiven/Render DB, staging workflow dispatch, live Telegram/VK API, Chrome, парсеров или Worker loop.
- TEAM_BOT_AUTH_ENABLED и TEAM_BOT_QUEUE_ENABLED не включались.
- VPN для Avito/Cian должен оставаться включённым.
- Локальные незакоммиченные изменения, защищённые Cian backups и Chrome profile не трогались.
