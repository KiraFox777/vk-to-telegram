# vk-to-telegram

Автоматизация обработки объявлений недвижимости с Youla, Avito и Cian, Telegram и VK.

## Актуальная интеграционная контрольная точка

На 20.11.2026 подготовлен Draft [PR #108](https://github.com/KiraFox777/vk-to-telegram/pull/108) для интеграции feature/postgres-foundation в main. Последняя проверенная версия интеграционной ветки прошла GitHub Actions #985 (pytest + py_compile). PR не слит; main не изменялась. Перед продолжением сначала читать [отчёт готовности интеграции](docs/project-context/MAIN_INTEGRATION_READINESS_2026-11-20.md) и [навигацию по документации](docs/project-context/README.md).

## Важные правила

- Новые изменения — только в отдельных feature branches и PR.
- Не сливать PR, не применять миграции, не включать live flags и не делать deploy без отдельного разрешения.
- Production Render и production database не трогать без отдельного явного согласования.
- Не публиковать VK посты и не выполнять реальные внешние отправки в рамках тестов без отдельного разрешения.
- Секреты, токены и DATABASE_URL не помещать в Git или документацию.

