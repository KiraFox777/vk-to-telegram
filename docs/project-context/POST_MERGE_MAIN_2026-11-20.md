## Дополнение — staging Aiven integration после PR #110 (2026-11-20)

- После PR #110 проверен текущий `main` HEAD: `63e9e8bff509c853ed9226d4dda9875295dea40b`.
- Staging workflow run [#44645933286](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44645933286) завершился успешно: `integration` и `dispatch_diagnostics` jobs — success.
- Разрешённый staging Aiven target guard прошёл; `python database.py check` подтвердил соединение.
- Четыре набора integration tests: `tests/staging_postgres_integration.py` — 4 passed; `tests/staging_incoming_event_fencing.py` — 3 passed; `tests/staging_incoming_event_heartbeat.py` — 1 passed; `tests/staging_app_event_integration.py` — 2 passed. Итого 10 passed.
- Тесты использовали transaction rollback либо явную очистку уникальной heartbeat-записи. Workflow не запускал migrations. В webhook integration внешние parser/Telegram/VK эффекты stubbed.
- Это подтверждает staging PostgreSQL persistence/queue/event/webhook integration для текущего `main`; не подтверждает production, live Telegram/VK delivery, парсеры, Chrome, Worker loop или Render deployment.
- Queue/auth feature flags остаются выключенными. Публичный VK wall-post dedup риск не устранён.
- Подробности и ограничения: [STAGING_AIVEN_INTEGRATION_2026-11-20.md](STAGING_AIVEN_INTEGRATION_2026-11-20.md).

---

# Итоги интеграции в main — 2026-11-20

## Текущий источник истины

- PR [#108](https://github.com/KiraFox777/vk-to-telegram/pull/108) успешно слит в `main` методом **Merge commit**.
- Merge commit / текущий проверенный HEAD `main`: `76cb4974aa35070a35b24db27152ec717fadcdc2`.
- Родители merge-коммита:
  - прежний `main`: `980e07fceb0a522202394a6719e122a40a41d4d5`;
  - интеграционная ветка PR #108: `f35c9914aeeb90528b7940efed251c6c9350fdf1`.
- PR #108 закрыт как merged; merge подтверждён GitHub.
- CI #999 и #1000 прошли на точном PR HEAD `f35c9914...` (pytest + compile application/database modules). После merge отдельные workflow runs на merge SHA в момент проверки не обнаружены; не заявлять post-merge CI success без новой проверки.
- PR #108 включал 274 коммита, 66 файлов, +9,426 / -283 относительно базы PR. Интеграционный merge сохраняет обе линии истории и main-only staging bootstrap workflow.

## Что вошло в интеграцию

### Интеграция main и feature

- Создана отдельная интеграционная ветка `integration/main-preserving-20261120` от main.
- Создан merge commit с двумя родителями — main и `feature/postgres-foundation`; это сохранило изменения обеих веток без squash/rebase.
- Сохранён уникальный `.github/workflows/staging-initial-admin-bootstrap.yml` из main.
- Проверено, что более новые реализации feature содержат соответствующие улучшения main по delivery pipeline, Worker, Cian-тестам и staging workflow; PR #79 и старые Draft PR #97/#98 не использовались как источники интеграции.
- PR #35 оставлен отдельно открытым Draft, не интегрировался этим слиянием.

### Приватность webhook и Youla

- В `app.py` удалено логирование полного входящего Telegram webhook JSON; остаются только безопасные метаданные типа события и наличия message/callback.
- Удалено дублирующее определение `_is_youla_host`.
- Добавлен regression test `test_telegram_webhook_does_not_log_private_message_payload` в `tests/test_app_team_auth.py`: текст сообщения, update_id и sender ID не должны попадать в caplog.
- Ранее через PR #107 в feature вошло точечное улучшение устойчивости Youla delivery: подготовка VK и подготовка DB изолированы друг от друга; потеря claim входящего события не маскируется. Mock-тесты проверяют независимые сбои и потерю claim.
- PR #107 слит в feature commit `9218c8f54baf09e0e340a3ceffc23072b0a61488`; CI #936 прошёл. Его изменения вошли в интеграцию PR #108.

### Cian challenge timeout — предшествующая завершённая работа

- PR #104 merged: типизированная ошибка `CianPageNotReadyError` с диагностикой access/reason/url/title; Worker переводит challenge/unavailable в диагностический терминальный результат, не притворяясь успешным парсингом.
- PR #105 merged: документация политики Cian challenge timeout.
- PR #106 merged: regression tests подтверждают отсутствие скачивания фотографий после timeout ручной проверки и сохранение URL в диагностике missing listing.
- CI #905, #914 и post-merge #915 проходили на соответствующих контрольных точках.

## Архитектура и аудит

Статически проверены `team_worker_api.py`, `team_jobs.py`, `team_events.py`, `team_ingress.py`, `app.py`, `database.py`, SQL migrations и workflows.

Зафиксированные свойства реализации:
- Claim очереди использует атомарный выбор задач и `FOR UPDATE SKIP LOCKED`; истёкшие processing lease могут быть повторно захвачены.
- Истёкшие задачи в состоянии `sending` переводятся в `unknown`, а не отправляются повторно вслепую.
- Lease heartbeat и owner fencing защищают от завершения задачи устаревшим Worker.
- `complete_job` требует статус sending, правильного владельца и активную lease.
- Неоднозначный исход внешней доставки карантинируется в `unknown`; автоматическая повторная отправка не производится.
- Ingress закрывается fail-closed, если auth включён, а DB недоступна; Telegram допускает только private chat, VK проверяет соответствие sender и peer.
- История объявления сохраняется после подтверждённой доставки; ошибка сохранения истории не должна провоцировать повторную отправку.
- Эти выводы являются статическим аудитом и анализом mock/unit тестов, не доказательством работы в production.

## Проверки и что НЕ выполнялось

Успешные проверки:
- CI #999: https://github.com/KiraFox777/vk-to-telegram/actions/runs/44643860724
- CI #1000: https://github.com/KiraFox777/vk-to-telegram/actions/runs/44643867009
- Оба workflow завершились success на точном PR HEAD `f35c9914aeeb90528b7940efed251c6c9350fdf1`.

Не выполнялись:
- staging workflow dispatch;
- применение SQL migrations к реальной БД;
- подключение/проверка Aiven или Render PostgreSQL;
- live Telegram/VK API и реальные внешние отправки;
- запуск Avito/Cian/Youla парсеров, Chrome или Worker loop;
- Render deploy или изменение production services/configuration.

`TEAM_BOT_QUEUE_ENABLED` и `TEAM_BOT_AUTH_ENABLED` остаются выключенными. Само слияние кода не является разрешением на staging/production переключение.

## Оставшиеся риски и следующие шаги

1. Проверить CI на merge commit `76cb4974...` и зафиксировать результат.
2. Провести отдельную безопасную staging-проверку миграций и схемы PostgreSQL, не затрагивая production.
3. Проверить webhook ingress, queue lifecycle, lease expiry, unknown delivery и reconciliation в staging с mock/test endpoints.
4. Проверить работу локального Windows Worker только после отдельного планирования; не запускать его против активной очереди без разрешения.
5. Отдельно спланировать включение queue/auth flags после полного staging sign-off.
6. Сохранить VPN включённым при любой работе с Avito/Cian.
7. Не публиковать VK wall posts без отдельного подтверждения.

Известный риск, не исправленный в этой интеграции: дедупликация публичных VK wall-post публикаций использует process-local `PROCESSED_POSTS` / `UNCERTAIN_POSTS`; после перезапуска процесса состояние теряется. Durable dedup private ingress/team queue не покрывает публичные wall posts. Нужна отдельная задача с persistent idempotency storage и regression tests.

## Сохранение локальной среды

Защищённая Windows рабочая папка, локальные незакоммиченные изменения, Cian safety copy и Chrome profile не изменялись. В частности, не выполнялись переключение локальной ветки, reset/clean, запуск второго Chrome с тем же профилем, BAT-файлов или Worker loop. VPN не отключался.

## Документы, которые следует читать дальше

- [План Team Bot](TEAM_BOT_EXPANSION_PLAN.md)
- [Риски и TODO](RISKS_AND_TODO.md)
- [Changelog](CHANGELOG.md)
- [Отчёт готовности интеграции PR #108](MAIN_INTEGRATION_READINESS_2026-11-20.md) — исторический отчёт о подготовке; текущий результат merge описан в этом документе.

