# Риски и следующие задачи

> Здесь перечислены действующие блокеры и безопасный порядок их закрытия. Старые аудиты и записи об устранённых дефектах сохранены в истории и тематических отчётах; они не должны выглядеть как новые задачи.

## Критические staging blockers

### 1. Ротация staging Aiven credential
- В PR #205 ранее засветился staging `DATABASE_URL` в pytest output.
- Считать credential скомпрометированным, пока ротация не подтверждена.
- Не использовать старое значение, не выводить его и не копировать в issue/logs/docs.
- Обновление зависимых secret stores — только в согласованном безопасном процессе и с отдельным разрешением.

### 2. Доказательство DB/queue identity
- Read-only подтвердить, что Frankfurt webhook-owner и Worker API используют одну ожидаемую staging PostgreSQL database/queue.
- Не путать Aiven staging PostgreSQL и отдельный Render Free PostgreSQL resource.
- Не читать и не раскрывать значения секретов.
- Пока identity не доказана, не запускать staging Worker и не выполнять queue/DB writes.

### 3. Staging migrations 010 и 011
- Последняя известная подтверждённая staging ledger содержала 001–009.
- Применение 010 и 011 на staging не подтверждено.
- Сначала read-only preflight: target identity, ledger, checksums, pending/unknown migrations.
- Любое применение — только после отдельного явного разрешения. Auto-migrations не включать.

### 4. Chrome/CDP ownership isolation
- Не подтверждена фактическая связка staging CDP port ↔ Chrome user-data-dir/profile.
- Локальный staging Worker на ПК пользователя выключен.
- Не запускать его до read-only подтверждения изоляции staging-профиля от production browser и доказательства DB/queue identity.
- Не останавливать, не перенастраивать и не использовать production Worker/profile.

## Cloud.ru Stage 3

- Код media ingestion, PostgreSQL models/queue, Cloud.ru adapter, Telegram server-side ingest и orphan planner присутствуют в PR #245.
- Orphan planner read-only: fail-closed валидация S3 listing metadata, object size и pagination tokens; delete operations отсутствуют.
- `media_sync_executor.py` имеет standalone CLI и guarded opt-in entry внутри существующего Frankfurt Acceptance Web Service. `MEDIA_SYNC_EXECUTOR_ENABLED` по умолчанию OFF.
- Embedded thread не является гарантированно постоянно работающим consumer: Frankfurt Free Web Service может засыпать.
- Private Cloud.ru bucket/credentials и live PUT/HEAD acceptance не подтверждены.
- Не создавать Render Background Worker и не запускать executor. Сначала отдельный согласованный design/runtime plan после закрытия credential и DB identity blockers.
- Возможные orphan objects после неуспешной фиксации job требуют отдельного безопасного lifecycle design. Planner сам ничего не удаляет; удаление запрещено без отдельного разрешения.

## Второй Telegram bot

- Процесс приложения использует один `TG_BOT_TOKEN` и один `TELEGRAM_WEBHOOK_SECRET`; боты должны быть изолированы по service environment.
- В коде есть строгая identity/routing проверка для Frankfurt acceptance target.
- Полный актуальный webhook/secret/DB wiring, права/роли, duplicate handling и restart recovery E2E не подтверждены.
- Не менять webhook/secrets и не отправлять реальные сообщения без отдельного разрешения.

## Прочие staging acceptance

После закрытия предыдущих зависимостей потребуются контролируемые проверки:
- Avito/Cian/Youla → PostgreSQL queue → Worker → Telegram.
- VK Catalog/outbox и уведомления без реальной публикации либо по отдельному согласованию.
- Поведение после рестарта, истечения lease и восстановления неизвестного внешнего исхода.
- PostgreSQL pool/connectivity и webhook/callback timeouts на точной staging identity.

## Приоритетный порядок

1. Подтвердить ротацию скомпрометированного Aiven credential.
2. Read-only доказать DB/queue identity webhook owner и Worker API.
3. Выполнить read-only preflight migrations 010/011; запросить отдельное разрешение до apply.
4. Подтвердить Chrome/CDP profile isolation.
5. Согласовать Cloud.ru bucket, credentials и безопасный consumer execution plan.
6. Отдельно согласовать и выполнить staging E2E для media, второго бота и основных listing flows.
7. Подготовить rollout/rollback checklist с точными SHA, migration state и approval gates.

## Стоп-условия

Без отдельного разрешения запрещены:
- merge PR #245 или снятие Draft;
- Render changes, deploy/restart, secrets/env/webhook mutation;
- staging/production migrations и DB/queue writes;
- запуск local Worker или media executor;
- Cloud.ru PUT/DELETE и любые реальные Telegram/VK sends или публикации;
- изменение production runtime, Chrome profiles и пользовательских файлов.

Если blocker нельзя безопасно доказать read-only, зафиксировать неизвестность и перейти к другой независимой безопасной задаче. Не пытаться обходить runtime gates.
