# Архивный снимок: корневой README

> Сохранён без смысловой переработки из состояния PR #245 на 2026-12-11, до реорганизации документации. Содержимое может включать устаревшие SHA, CI, статусы и runtime-наблюдения. **Не использовать как текущий источник истины.** Для актуального состояния читать [корневой README](../../../README.md), [единый handoff](../README.md), [Git state](../GIT_STATE.md) и [риски](../RISKS_AND_TODO.md). Исторические утверждения имеют силу только на дату исходной записи.

---

# vk-to-telegram

## Текущая инженерная контрольная точка — 2026-12-11

**Рабочая интеграционная ветка:** `fix/telegram-legacy-callback-idempotency`.  
**Главный PR:** [#245](https://github.com/KiraFox777/vk-to-telegram/pull/245) → `main`, Draft / Open / не слит, GitHub `mergeable=true`. Интеграционная ветка включает `main` (0 behind); число коммитов и точный текущий HEAD читать live из PR. Последний функциональный commit: `36c3c7b67dd29af29242fee5c8e00c3767411510`; test-only commits: `81c90a71b337fe90a5a53d5e6077a9115f388d74`, `14bbd4f6f3a8611e867645fabefc77773e19a655`; текущий validated HEAD — `14bbd4f6f3a8611e867645fabefc77773e19a655`; в PR 143 изменённых файла. `main` — baseline `520cefa6468d58c83ef8972c2b5b9bd1fdc32329`. Stage 3 media ingestion интегрирован в эту ветку.

**Карта проекта и Release Readiness:** [RELEASE_READINESS_AND_NAVIGATION.md](docs/project-context/RELEASE_READINESS_AND_NAVIGATION.md) — быстрый порядок чтения, Git-карта, навигация по подсистемам, матрица готовности и план выхода на RC.

**Единый актуальный handoff:** [docs/project-context/README.md](docs/project-context/README.md). Там описаны ветки/PR по отдельности, что сделано, CI, текущие задачи, release blockers и правила продолжения. Следом читать [GIT_STATE.md](docs/project-context/GIT_STATE.md), [RISKS_AND_TODO.md](docs/project-context/RISKS_AND_TODO.md), [ARCHITECTURE.md](docs/project-context/ARCHITECTURE.md) и [CATALOG_VK_ROLLOUT_CHECKLIST.md](docs/project-context/CATALOG_VK_ROLLOUT_CHECKLIST.md).

**Последняя интеграционная проверка:** HEAD `14bbd4f6f3a8611e867645fabefc77773e19a655` — **967 passed, 11 skipped, 38 subtests**, `py_compile` passed (Python run [48826811337](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48826811337)). Предшествующий функциональный commit `36c3c7b67dd29af29242fee5c8e00c3767411510` также прошёл Python CI (**965 passed, 11 skipped, 38 subtests**) и disposable PostgreSQL 16 migration/media integration (**2 passed**, run [48825875218](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48825875218)); миграции 001–011 применялись только к disposable CI PostgreSQL. Это code/CI validation, не staging acceptance; Cloud.ru, Aiven и Render resources не трогались.

**Последние исправления:** local media uploader закрывает HTTP-ответы Cloud.ru PUT даже при ошибках; добавлена регрессионная проверка закрытия. VK outbox не переписывает исторические `error` rows при повторном enqueue; новая публикационная попытка получает новый UUID. Owner notice создаётся только для финального результата: retryable error не занимает notification slot, поздний успех может доставить success notice. VK API POST-вызовы не следуют redirects, чтобы не пересылать токен на другой host. Все найденные Telegram POST-вызовы в app.py, vk_workflow.py, vk_database.py и Worker wrappers отключают redirects; 3xx в классифицируемых delivery paths переводится в unknown, а подтверждённый JSON rejection сохраняет прежнюю семантику. Все изменения покрыты regression tests. Дополнительно исправлена неверная Telegram-диагностика Add Object: автоматический retry обещается только пока attempts меньше лимита 3; исчерпанный/неизвестный бюджет и сбой создания outbox требуют ручной проверки, а отсутствие outbox row больше не описывается как автоматически повторяемая задача. Team Worker heartbeat interval ограничен 60 секундами при 120-секундном `sending` lease, даже если env задан выше. Cian/Avito queue ack теперь не выдаёт ложное сообщение об ошибке после enqueue; unhandled pre-enqueue failures возвращают 503. В затронутых логах исключён вывод текста exception с Bot API token URL. Все 22 Telegram POST-вызова в `telegram_listing_callbacks.py` централизованы: redirects запрещены, HTTP 3xx трактуется как unconfirmed. VK `message_new` authorization/DB outages и unhandled pre-enqueue failures теперь возвращают retryable 503; committed enqueue безопасно повторяется по event key. После перехода VK Youla в `sending` неопределённый исход остаётся `unknown` и подтверждается без replay.

**Cian challenge resolution в другой вкладке того же browser context и exact acceptance Render service identity validation добавлены. Lease fencing в team_jobs/team_events использует clock_timestamp(); PostgreSQL drivers warmed up before request dispatch without opening a DB connection. Catalog duplicate guards also honor historical vk_sent_at even after a later repeat attempt ends in error. Source relinking is serialized against the latest outbox intent and blocked while delivery is active/ambiguous or historically published. Legacy duplicate guards also use non-empty vk_message_ids when migration 009 leaves vk_sent_at unknown. Это не является runtime acceptance. Staging blockers остаются:** миграции 010 и 011 не подтверждены как применённые на staging; DB identity webhook-owner/Worker не подтверждена; staging Worker/CDP mapping и полный E2E не проверены. Не выполнялись merge/deploy/restart, env/webhook mutation, migrations, live DB/queue writes, Worker start или внешние Telegram/VK отправки.

---

## Исторический снимок инженерной контрольной точки — 2026-12-11

> Этот снимок предшествует последнему исправлению VK outbox. Для текущего состояния использовать [единый handoff](docs/project-context/README.md) и актуальный PR #245.



Проверено read-only по GitHub и Render. Это статус разработки, не разрешение на merge, migration или deployment.

### GitHub / интеграция

- Текущий main: 271b4f3574d385ac5ca120f55f72794f7716cb3e.
- feature/postgres-foundation: a78efa7649266bb49379d45913e8228837d14243; отдельное сравнение с main ранее показывало 177 commits ahead / 0 behind / 108 changed files. Эта ветка не считается автоматически интегрированной в main или production.
- [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245) — cumulative integration candidate стека #208–#244 и последующих согласованных исправлений: 500+ commits ahead / 0 behind, 123 changed files, Draft, unmerged; точный branch head и ancestry PR #245 отслеживаются в самом PR. Последний CI: **745 passed, 10 skipped, 38 subtests passed; py_compile passed** (push run 48773740855; PR-triggered runs 48773750525 и 48773753252 также успешны). Это автоматическая проверка кода, не staging/production acceptance.
- 10 skipped включают opt-in PostgreSQL acceptance tests, которые создают/удаляют изолированную схему. Они не запускались против staging Aiven в этой сессии, поскольку это реальные DB writes и требует отдельного разрешения.
- PR #208–#210 охватывают Cian/Worker; #215–#222, #225, #229–#236 — catalog/VK outbox; #237–#244 — webhook/idempotency. Их ancestry представлена в PR #245, но весь 123-file diff требует review до интеграции.
- PR #205 остаётся открытым отдельно. В #245 перенесены атомарный переход outbox/source-listing в sending, reuse уже полученного outbox lease без повторного legacy claim, PostgreSQL acceptance suite и безопасная политика повторной VK-публикации/редактирования. Ветка #205 не сливалась целиком; оставшиеся уникальные изменения требуют отдельной сверки.
- PR #211 — отдельная документационная ветка; она остаётся Draft и не слита.

### Что подтверждено

- NULL lease recovery: processing может быть безопасно reclaimed; sending с отсутствующим lease переводится в unknown; неизвестный внешний результат автоматически не отправляется повторно.
- Диагностический вывод Telegram webhook теперь корректно очищает Bot API URL/token и управляющие символы; регрессионный тест закрывает ранее найденную ошибку переэкранированных regex.
- VK outbox sender повторно использует live claim, уже полученный Worker-ом; второй legacy source claim не выполняется.
- Повторная VK-публикация менее чем через 24 часа редактирует существующие сообщения при совпадающем числе текстовых частей и успешной подготовке фотографий. При неоднозначном результате, несовпадении частей или неполной подготовке фотографий повторная публикация блокируется. После 24 часов создаётся новая публикация.
- Миграции staging Aiven 001–009 подтверждены в ledger; read-only audit показывал 9 recorded, 0 pending, 0 unknown и 0 checksum mismatches. Migration 010 добавлена позднее в PR #245 и остаётся unapplied. Manual migration workflow после интеграции доступен с main, но требует отдельного typed confirmation и проверки точного staging Aiven target.
- В Render workspace ранее обнаружены четыре web services; отдельного Render background worker и Render Workflow нет. Парсер Worker запускается отдельным локальным процессом из-за контролируемых Chrome-профилей и ручного Cian CAPTCHA; в PostgreSQL queue mode он опрашивает /catalog-vk/process-next, а Render web service выполняет fenced outbox шаги.
- Staging webhook-owner и Frankfurt Worker API — разные сервисы. Фактическое совпадение их DATABASE_URL на одной Aiven DB не подтверждено; значения секретов не читались.
- Второй Telegram staging bot @KiraF_StagingBot создан ранее, но актуальная webhook/secret/DB wiring и полный E2E readiness не подтверждены.
- Cian ServicePipe challenge/blank-page поведение окончательно не решено. CAPTCHA остаётся ручной.
- Основной локальный Worker обслуживает production. Не использовать его для staging и не останавливать/перенастраивать. Отдельный staging local Worker с изолированными Chrome-профилями должен быть запущен и проверен отдельно; его текущая активность не подтверждена. Конфигурация ожидает Cian CDP port 9224, но прежняя browser-аудит-сессия связывала 9224 с primary profile и 9231 с тестовым профилем; фактическое соответствие порта и user-data-dir не подтверждено. До read-only проверки не запускать staging Worker.

### Release blockers

1. Завершить line-level review полного 123-file diff PR #245 и подтвердить, что все нужные main-only workflows/bootstrap и текущие runtime paths сохранены.
2. Read-only доказать, что staging webhook-owner и Worker API используют одну staging Aiven defaultdb; не читать и не раскрывать значения секретов.
3. Провести read-only preflight migration 010 и получить отдельное разрешение до её применения. Не применять миграции автоматически.
4. Устранить/объяснить staging PostgreSQL pool/connectivity и webhook/callback timeout симптомы; не запускать Worker на неизвестной очереди.
5. Подготовить и отдельно согласовать запуск изолированного staging Worker; в текущем Render inventory отдельного background worker нет.
6. Провести контролируемый staging E2E Avito/Cian/Youla → Telegram, каталог/черновики/уведомления и восстановление после рестарта. VK публикации — только после отдельного подтверждения; CAPTCHA вручную.
7. Проверить полный пользовательский цикл второго бота, роли/доступы, повторные действия, уведомления и restart recovery.
8. После закрытия blockers подготовить единый staging и production rollout checklist с точными SHA, migration state и rollback-планом.

### Безопасность

Никаких merge, deploy/restart, env/webhook mutation, migrations, DB/queue writes, Worker запусков, реальных Telegram/VK отправок или публикаций этим этапом не выполнялось. Production runtime не трогали. Секреты остаются вне Git и документации.

Подробные технические отчёты Cian/Render/Worker и результаты PR/CI находятся в docs/agent-tasks/reports/ и связанных PR.

---

Автоматизация обработки объявлений недвижимости с Youla, Avito и Cian, Telegram и VK.

## Актуальная контрольная точка — main интегрирован

На 20.11.2026 PR [#108](https://github.com/KiraFox777/vk-to-telegram/pull/108) успешно слит в `main` методом Merge commit. Текущий HEAD: `76cb4974aa35070a35b24db27152ec717fadcdc2`; сохранены оба родителя (прежний main и интеграционная ветка), а также main-only staging bootstrap workflow. CI #999 и #1000 прошли на PR HEAD до merge. Live staging/DB/API проверки и deploy не выполнялись; queue/auth flags выключены. Полный отчёт: [docs/project-context/POST_MERGE_MAIN_2026-11-20.md](docs/project-context/POST_MERGE_MAIN_2026-11-20.md).

## Актуальная контрольная точка — редактор завершён, 2026-12-02

Telegram-редактор завершён и визуально принят пользователем. Активный тестовый endpoint — [Frankfurt staging](https://vk-to-telegram-test-fra.onrender.com), deploy LIVE на commit `715f0bf8357a3bff0c3633c1a0560cd047a25d6f`; Auto Deploy OFF. Итоговый UX, расположение кнопок, логика полей, решение задержек, Render inventory и безопасный план очистки: [EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md](docs/project-context/EDITOR_COMPLETION_AND_FRANKFURT_CHECKPOINT_2026-12-02.md).

Следующий этап — staging acceptance единого действия `➕ Добавить объект`: сохранение/обновление PostgreSQL property catalog и передача в VK `Домики 3.0` с идемпотентностью и обработкой частичного/неизвестного результата. Это не production rollout. Oregon Render ресурсы пока не удалять: их зависимости ещё нужно проверить.

## Актуальная контрольная точка — staging E2E 2026-12-01

Успешно проверен реальный поток второго Telegram-бота: Avito → PostgreSQL team queue → отдельный локальный staging Worker → Telegram (два задания, два результата с фотографиями). Подробности, локальные пути, структура проекта, Copilot/PR context и следующий этап: [STAGING_E2E_AND_HANDOFF_2026-12-01.md](docs/project-context/STAGING_E2E_AND_HANDOFF_2026-12-01.md).

Следующий этап — одна кнопка «Добавить объект», которая сохраняет объект одновременно в общей PostgreSQL базе недвижимости и в VK «Домики 3.0». Двойное действие должно быть идемпотентным и устойчивым к частичному сбою. Редакторская клавиатура, callback flows и сохранение полей реализованы в PR #150–#163 и приняты пользователем 2026-12-02.

## Важные правила

- Новые изменения — только в отдельных feature branches и PR.
- Не сливать PR, не применять миграции, не включать live flags и не делать deploy без отдельного разрешения.
- Production Render и production database не трогать без отдельного явного согласования.
- Не публиковать VK посты и не выполнять реальные внешние отправки в рамках тестов без отдельного разрешения.
- Секреты, токены и DATABASE_URL не помещать в Git или документацию.

