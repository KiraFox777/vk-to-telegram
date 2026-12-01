# vk-to-telegram

Автоматизация обработки объявлений недвижимости с Youla, Avito и Cian, Telegram и VK.

## Актуальная контрольная точка — main интегрирован

На 20.11.2026 PR [#108](https://github.com/KiraFox777/vk-to-telegram/pull/108) успешно слит в `main` методом Merge commit. Текущий HEAD: `76cb4974aa35070a35b24db27152ec717fadcdc2`; сохранены оба родителя (прежний main и интеграционная ветка), а также main-only staging bootstrap workflow. CI #999 и #1000 прошли на PR HEAD до merge. Live staging/DB/API проверки и deploy не выполнялись; queue/auth flags выключены. Полный отчёт: [docs/project-context/POST_MERGE_MAIN_2026-11-20.md](docs/project-context/POST_MERGE_MAIN_2026-11-20.md).

## Актуальная контрольная точка — staging E2E 2026-12-01

Успешно проверен реальный поток второго Telegram-бота: Avito → PostgreSQL team queue → отдельный локальный staging Worker → Telegram (два задания, два результата с фотографиями). Подробности, локальные пути, структура проекта, Copilot/PR context и следующий этап: [STAGING_E2E_AND_HANDOFF_2026-12-01.md](docs/project-context/STAGING_E2E_AND_HANDOFF_2026-12-01.md).

Следующий этап — одна кнопка «Добавить объект», которая сохраняет объект одновременно в общей PostgreSQL базе недвижимости и в VK «Домики 3.0». Двойное действие должно быть идемпотентным и устойчивым к частичному сбою. Кнопки ещё не подключены к новой queue delivery path.

## Важные правила

- Новые изменения — только в отдельных feature branches и PR.
- Не сливать PR, не применять миграции, не включать live flags и не делать deploy без отдельного разрешения.
- Production Render и production database не трогать без отдельного явного согласования.
- Не публиковать VK посты и не выполнять реальные внешние отправки в рамках тестов без отдельного разрешения.
- Секреты, токены и DATABASE_URL не помещать в Git или документацию.

