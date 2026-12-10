# vk-to-telegram

## Актуальная инженерная контрольная точка — 2026-12-10

Основная ветка `main` и незавершённый стек PR сейчас описывают разные стадии проекта. Не считать изменения PR #208–#210 частью production/main до их отдельного review и merge. Все три PR открыты, Draft и не слиты:
- [#208 — CIAN CDP navigation polling](https://github.com/KiraFox777/vk-to-telegram/pull/208), HEAD `83eb15f76dcae5dff874e252348b14ded9d35c35`;
- [#209 — CIAN diagnostics and polling snapshots](https://github.com/KiraFox777/vk-to-telegram/pull/209), HEAD `c6ed900dc7560fac02a1d71a6e0c7881edb9294d`;
- [#210 — Worker lease retry and CIAN stability](https://github.com/KiraFox777/vk-to-telegram/pull/210), HEAD `194563d5d92b78a222aea6893ba69a8fbecb043b`, base #209 branch.

На HEAD PR #210 подтверждён успешный тестовый workflow для последнего изменения кода (633 tests + 38 subtests, py_compile). Более поздний коммит добавил только документационное уточнение; его push CI на момент контрольной точки ещё выполнялся. Это результаты CI, а не live E2E.

Оператор подтвердил: сейчас запущен один локальный Worker и он обслуживает только production; по наблюдению оператора, тестовое Telegram-сообщение для обсуждаемой staging-задачи не отправлялось. Production Worker не останавливать и не перенастраивать.

Staging queue ранее показывала одну задачу `processing` с истёкшим lease. Не сбрасывать её и не запускать staging Worker без актуальной read-only проверки записи, lease owner и результата доставки. Отсутствие замеченного сообщения снижает неопределённость, но не заменяет проверку состояния очереди.

**Database topology не подтверждена:** staging validator в коде ориентирован на Aiven `defaultdb`; Render inventory отдельно содержит Free PostgreSQL resource `vk-to-telegram-staging-pg`. Значения `DATABASE_URL` не читались. Free plan не доказывает, что сервисы используют один и тот же физический экземпляр БД. Не менять DB target и не раскрывать credentials.

Render read-only аудит ранее зафиксировал PostgreSQL pool checkout timeouts у Frankfurt Worker API и Free-service idle spin-down. Это разные наблюдения; первопричина Aiven connectivity не установлена. Никаких deploy/restart/env/webhook/DB/queue mutations в рамках аудита не выполнялось.

Следующий безопасный шаг: read-only сверка текущей staging job/lease и конфигурационной идентичности webhook-owner и Worker API; затем ревью стека PR в порядке #208 → #209 → #210. Staging E2E требует отдельного безопасного окна и не должен использовать production Worker.

Полный журнал Worker/CI/Render и уточнений оператора: [отчёт PR #210](https://github.com/KiraFox777/vk-to-telegram/blob/fix/worker-lease-retry-cian-stability/docs/agent-tasks/reports/017-worker-lease-retry-and-cian-stability-2026-12-10.md).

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

