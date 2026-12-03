## Актуальная контрольная точка — 03.12.2026

Приватный репозиторий `KiraFox777/vk-to-telegram` остаётся основной рабочей базой. Его подтверждённый HEAD на момент документирования: `271b4f3574d385ac5ca120f55f72794f7716cb3e`.

Создан отдельный публичный репозиторий-витрина [`KiraFox777/KiraF-public`](https://github.com/KiraFox777/KiraF-public). Он содержит только 9 отобранных файлов и не является зеркалом приватного проекта. Секреты, значения env, внутренние service identifiers, browser profiles и рабочие datasets в публичную витрину не переносятся.

Документация, результаты аудита и следующий этап: [актуальная проектная контрольная точка](docs/project-context/README.md) и [handoff 03.12.2026](docs/project-context/SESSION_HANDOFF_2026-12-03_PUBLIC_REPO.md).

Все изменения приватного проекта — через отдельную feature/docs-ветку и PR. Не выполнять merge, deploy, migrations, live parsers, Worker loop или внешние Telegram/VK действия без отдельного разрешения.

---

# vk-to-telegram

Автоматизация обработки объявлений недвижимости с Youla, Avito и Cian, Telegram и VK.

## Актуальная контрольная точка — main интегрирован

На 20.11.2026 PR [#108](https://github.com/KiraFox777/vk-to-telegram/pull/108) успешно слит в `main` методом Merge commit. Текущий HEAD: `76cb4974aa35070a35b24db27152ec717fadcdc2`; сохранены оба родителя (прежний main и интеграционная ветка), а также main-only staging bootstrap workflow. CI #999 и #1000 прошли на PR HEAD до merge. Live staging/DB/API проверки и deploy не выполнялись; queue/auth flags выключены. Полный отчёт: [docs/project-context/POST_MERGE_MAIN_2026-11-20.md](docs/project-context/POST_MERGE_MAIN_2026-11-20.md).

## Важные правила

- Новые изменения — только в отдельных feature branches и PR.
- Не сливать PR, не применять миграции, не включать live flags и не делать deploy без отдельного разрешения.
- Production Render и production database не трогать без отдельного явного согласования.
- Не публиковать VK посты и не выполнять реальные внешние отправки в рамках тестов без отдельного разрешения.
- Секреты, токены и DATABASE_URL не помещать в Git или документацию.

