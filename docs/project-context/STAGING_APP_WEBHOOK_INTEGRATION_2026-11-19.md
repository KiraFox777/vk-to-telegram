# Staging Flask webhook integration — результат 19.11.2026

## Итог

Staging-only workflow `Staging PostgreSQL integration tests` run [#44419801119](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44419801119) завершился со статусом **Success**.

- Event: `workflow_dispatch`.
- Branch: `test/staging-app-event-integration`.
- Tested commit: `bdc3b7cafcb0283b4fb02d436bb193b477fc694e`.
- Оба workflow jobs завершились успешно: `integration` и `dispatch_diagnostics`.
- Target guard подтвердил staging Aiven target; PostgreSQL connectivity check прошёл.
- Успешно завершились шаги базовых PostgreSQL job integration tests, incoming-event fencing integration tests, Python heartbeat integration test и Flask webhook integration against staging PostgreSQL.

## Что проверялось на уровне приложения

В шаге **Run Flask webhook integration against staging PostgreSQL (external effects stubbed)** выполнены Flask webhook integration tests для Telegram `/telegram` и VK `/` route.

Согласно реализации PR [#53](https://github.com/KiraFox777/vk-to-telegram/pull/53):
- реальные `claim_incoming_event`, `ensure_incoming_event_claim`, heartbeat thread и `finish_incoming_event` работают с staging PostgreSQL;
- повторная доставка одного и того же event проверяется вторым HTTP request; ожидается ровно одна обработка;
- парсер, Telegram HTTP и VK delivery заменены заглушками;
- уникальные тестовые строки удаляются в `finally`, heartbeat threads останавливаются.

## Границы результата

- Это подтверждает Flask webhook → PostgreSQL claim/heartbeat/finish flow на staging для тестовых Telegram/VK webhook requests.
- Внешние Telegram/VK API и публикации не вызывались; парсеры не запускались.
- Не выполнялись Render deploy, production DB migrations, production rollout или live Avito/Cian/Youla flows.
- Успешный staging test не доказывает длительную нагрузочную устойчивость, реальный 60-секундный cadence под нагрузкой, доставку реальных сообщений или корректность production rollout.
- Тесты staging используют отдельные уникальные event keys и cleanup; если workflow будет аварийно прерван до блока cleanup, необходимо проверить staging таблицу на оставшиеся тестовые UUID перед повторным ручным запуском.

## Следующий шаг

1. Обновить актуальную контрольную точку, CHANGELOG и RISKS_AND_TODO с результатом run #44419801119.
2. Продолжать проверку только в feature/test branches и через PR в `feature/postgres-foundation`.
3. Отдельно спланировать rollout приложения на staging Render; не включать production, реальные парсеры или внешнюю доставку без отдельного подтверждения.
