# vk-to-telegram

Автоматизация обработки объявлений недвижимости с Youla, Avito и Cian, Telegram и VK.

## Историческая контрольная точка — интеграция PR #108 (20.11.2026)

На 20.11.2026 PR [#108](https://github.com/KiraFox777/vk-to-telegram/pull/108) успешно слит в `main` методом Merge commit. Текущий HEAD: `76cb4974aa35070a35b24db27152ec717fadcdc2`; сохранены оба родителя (прежний main и интеграционная ветка), а также main-only staging bootstrap workflow. CI #999 и #1000 прошли на PR HEAD до merge. Live staging/DB/API проверки и deploy не выполнялись; queue/auth flags выключены. Полный отчёт: [docs/project-context/POST_MERGE_MAIN_2026-11-20.md](docs/project-context/POST_MERGE_MAIN_2026-11-20.md).

## Актуальная документация проекта

Текущая навигация, handoff и контрольная точка на 11.12.2026 находятся в [docs/project-context/README.md](docs/project-context/README.md). Исторический агрегированный `PROJECT_CONTEXT_V1.md` сохранён для истории и больше не является единственным источником актуального состояния.

## Важные правила

- Новые изменения — только в отдельных feature branches и PR.
- Не сливать PR, не применять миграции, не включать live flags и не делать deploy без отдельного разрешения.
- Production Render и production database не трогать без отдельного явного согласования.
- Не публиковать VK посты и не выполнять реальные внешние отправки в рамках тестов без отдельного разрешения.
- Секреты, токены и DATABASE_URL не помещать в Git или документацию.

