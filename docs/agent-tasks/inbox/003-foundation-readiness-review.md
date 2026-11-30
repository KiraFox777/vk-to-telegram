# 003 — PostgreSQL foundation readiness review after incoming-event hardening

## Цель

Независимо оценить готовность PostgreSQL foundation к следующему безопасному staging-этапу. Не начинать новый инфраструктурный рефакторинг и не менять production flow.

## Контекст

- Основная feature-ветка: `feature/postgres-foundation`.
- Большой draft PR #35: PostgreSQL foundation в `main`; пока не слит.
- PR #61: `fix/incoming-event-sending-state` → `feature/postgres-foundation`; CI заявлен как 233 passed, 20 subtests passed, но PR ещё открыт и не слит.
- Ветка PR #61 основана на feature foundation; проверь фактическую актуальность base/head и совместимость diff с текущей feature-веткой.
- В staging Aiven ранее применены миграции 001 и 002. Существуют rollback-safe PostgreSQL tests, staging Python heartbeat test и staging Flask webhook integration tests.
- Staging Render `vk-to-telegram-test` ранее был развёрнут на более старом commit `ee15f954f2e470f4785ca6568f1f722b8b266d07`; Auto Deploy OFF. После этого деплой не считать обновлённым.
- Production Render/DB не трогать.

## Задание

1. Прочитай актуальные `AGENTS.md`, `docs/project-context/PROJECT_STATUS_2026-11-19_CURRENT.md`, `README.md`, `docs/project-context/ARCHITECTURE.md`, `docs/project-context/RISKS_AND_TODO.md`, `docs/project-context/TEAM_BOT_EXPANSION_PLAN.md` и связанные migration/staging workflow docs.
2. Проверь актуальные Git refs, PR #35, PR #61, CI runs и diff. Не полагайся только на старые handoff-документы.
3. Для PR #61 проверь:
   - соответствует ли его base текущей feature-ветке;
   - нет ли конфликтов или пропущенных более поздних foundation commits;
   - совместимы ли `team_events.py`, `app.py`, миграции 001/002 и staging Flask integration tests;
   - нет ли повторной доставки/потери события в переходах `processing → sending → done/unknown`;
   - корректно ли ведёт себя heartbeat при terminal finish, потере claim, transient DB error и завершении процесса.
4. Для PR #35 составь краткую карту готовности: что реализовано и проверено; что ещё не проверено; какие feature flags остаются выключенными; какие зависимости нужны для staging-only проверки.
5. Составь минимальный безопасный следующий план. Раздели:
   - обязательные исправления до merge PR #61 в feature;
   - действия после merge PR #61, но до staging deploy;
   - отдельные действия, требующие явного разрешения (миграции, deploy, внешние отправки);
   - что остаётся за пределами этого этапа (production, реальные парсеры, Cian safety work).
6. Если найдёшь дефекты, не исправляй их в рамках этого аудита. Приведи конкретные файлы/функции/строки и предложи отдельные узкие задачи.

## Ограничения — обязательны

- Не merge PR #61, #35, #58, #59 или #60.
- Не менять код приложения, миграции, workflows, secrets, Render settings или env.
- Не запускать миграции, deploy, worker, парсеры, staging/production DB или Telegram/VK API.
- Не менять и не трогать локальную Cian safety-копию, backup-файлы и stash.
- Не делать reset, clean, force-push, rebase с переписыванием опубликованной истории.
- Не считать unit tests доказательством live integration.
- Можно запускать только локальные read-only проверки и unit tests без внешних подключений, если окружение уже готово; не устанавливать зависимости.
- Не включать feature flags и не отправлять реальные сообщения.

## Отчёт

Создай `docs/agent-tasks/reports/003-foundation-readiness-review.md` с:
- проверенными branch/commit SHA и PR URLs;
- точным CI статусом и количеством тестов;
- findings по severity (P0/P1/P2), с файлами и строками;
- таблицей «проверено / не проверено»;
- рекомендуемым следующим действием;
- явным подтверждением, что merge/deploy/migrations/external APIs не выполнялись.

Не открывай PR с изменениями приложения. Открой отдельный Draft PR только с отчётом в `feature/postgres-foundation`. В ответе укажи SHA отчётного commit и ссылку на PR.
