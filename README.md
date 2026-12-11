# vk-to-telegram

## Актуальная инженерная контрольная точка — 2026-12-11

Проверено read-only по GitHub и Render. Это статус разработки, не разрешение на merge/deploy.

### GitHub / интеграция

- Текущий main: 271b4f3574d385ac5ca120f55f72794f7716cb3e.
- feature/postgres-foundation: a78efa7649266bb49379d45913e8228837d14243; сравнение с main — 177 commits ahead / 0 behind, 108 changed files. Это значительный незавершённый интеграционный объём; нельзя считать весь feature-код частью main/production.
- PostgreSQL foundation PR #35 был merged ранее на более старом feature HEAD. Последующие изменения feature branch требуют отдельного интеграционного review.
- Текущий стек webhook/idempotency PR #237–#244 открыт, Draft, unmerged; PR #244 HEAD 33b46b0394c0181520bb4cd7639d9d634fc8d8bc, CI success: 727 passed, 38 subtests, py_compile passed. Все PR остаются stacked; не переводить отдельные PR в main без проверки их предков.
- Более ранние незавершённые ветки включают Cian/Worker #208–#210 и catalog/VK outbox #215–#222, #225, #229–#236. Это отдельные незавершённые блоки; CI зелёный на PR не означает их интеграцию в main.
- [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245) — единый cumulative integration candidate из стека #208–#244 в main, 450 commits / 122 files, Draft, mergeable=true; CI run 48687820654 успешен (727 tests + 38 subtests, py_compile). PR #245 создан для полного review, не для немедленного merge.
- PR #211 — эта документационная ветка; она остаётся Draft и не слита.

### Что подтверждено

- Кодовые проверки текущего cumulative PR #244 проходят.
- PR #237–#244 охватывают legacy incoming-event quarantine, Telegram event-key scoping, NULL lease recovery, retryable webhook failures, durable VK wall/message-event idempotency и Telegram legacy callback idempotency.
- В Render workspace обнаружены четыре web services; отдельного Render background worker и Render Workflow нет.
- Staging Aiven migration workflow history подтверждает: migrations 007/008 применены 2026-12-07; migration 009 применена 2026-12-09; post-migration read-only audit показал 9 recorded, 0 pending, 0 unknown, 0 checksum mismatches. Это не включает migration 010, добавленную позднее в текущем PR stack; её не применять без нового отдельного разрешения.
- Staging webhook-owner и Frankfurt Worker API разделены на разные сервисы. Секретные значения не читались; общая физическая PostgreSQL identity через DATABASE_URL не доказана.
- Второй Telegram staging bot @KiraF_StagingBot создан ранее; фактическая актуальная webhook/secret/DB wiring и E2E readiness не подтверждены.
- Cian: удаление глобального Upgrade-Insecure-Requests устранило один подтверждённый CORS preflight дефект; первоначальное ServicePipe challenge/blank-page поведение окончательно не решено. CAPTCHA остаётся ручной.
- Основной локальный Worker обслуживает production. Не использовать его для staging и не останавливать/перенастраивать.

### Release blockers

1. Разобрать интеграционную границу main ↔ feature/postgres-foundation и составить один проверяемый integration plan для 177 commits / 108 files; не сливать автоматически.
2. Завершить review cumulative stacked PR chain #208–#244, включая catalog/outbox и webhook/idempotency изменения; проверить, какие предки должны войти в интеграционный PR.
3. Read-only доказать, что staging webhook-owner и Worker API используют одну и ту же staging Aiven defaultdb; не читать и не раскрывать значения секретов.
4. Staging Aiven workflow уже подтвердил migrations 001–009 в ledger на 2026-12-09; migration 010 остаётся pending в текущем PR stack. Read-only preflight и отдельное разрешение нужны до применения 010. PR #237–#244 используют incoming_events и claim_token из migrations 001/002.
5. Устранить/объяснить staging runtime pool/connectivity и webhook/callback timeout симптомы; не запускать Worker на неизвестной очереди.
6. Провести контролируемый staging E2E Avito/Cian/Youla → Telegram и отдельные VK workflows после прохождения DB/queue preflight. Для Avito/Cian VPN включён; CAPTCHA вручную; VK публикация только по отдельному подтверждению.
7. Проверить полный пользовательский цикл второго бота, роли/доступы, listing catalog/drafts, повторные действия, уведомления и восстановление после рестарта.
8. Синхронизировать документацию только после того, как соответствующий код действительно интегрирован.

### Безопасность

Никаких merge, deploy/restart, env/webhook mutation, migrations, DB/queue writes, Worker запусков, реальных Telegram/VK отправок или публикаций этим аудитом не выполнялось. Production runtime не трогать. Все секреты остаются вне Git и документации.

Подробные технические отчёты Cian/Render/Worker и результаты PR/CI находятся в docs/agent-tasks/reports/ и связанных PR.

---

Автоматизация обработки объявлений недвижимости с Youla, Avito и Cian, Telegram и VK.

## Актуальная контрольная точка — main интегрирован

На 20.11.2026 PR [#108](https://github.com/KiraFox777/vk-to-telegram/pull/108) успешно слит в `main` методом Merge commit. Текущий HEAD: `76cb4974aa35070a35b24db27152ec717fadcdc2`; сохранены оба родителя (прежний main и интеграционная ветка), а также main-only staging bootstrap workflow. CI #999 и #1000 прошли на PR HEAD до merge. Live staging/DB/API проверки и deploy не выполнялись; queue/auth flags выключены. Полный отчёт: [docs/project-context/POST_MERGE_MAIN_2026-11-20.md](docs/project-context/POST_MERGE_MAIN_2026-11-20.md).

## Важные правила

- Новые изменения — только в отдельных feature branches и PR.
- Не сливать PR, не применять миграции, не включать live flags и не делать deploy без отдельного разрешения.
- Production Render и production database не трогать без отдельного явного согласования.
- Не публиковать VK посты и не выполнять реальные внешние отправки в рамках тестов без отдельного разрешения.
- Секреты, токены и DATABASE_URL не помещать в Git или документацию.

