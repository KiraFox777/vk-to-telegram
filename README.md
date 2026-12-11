# KiraF — автоматизация объявлений и рабочих процессов

> **Для coding agents:** перед любой работой сначала прочитайте [AGENTS.md](AGENTS.md). Это обязательная точка входа; затем следуйте bootstrap-порядку из него.

KiraF объединяет обработку объявлений с Youla, Avito и Cian, доставку в Telegram, публикацию в VK и внутренние инструменты команды.

## С чего начать

0. [Инструкции агентам](AGENTS.md) и [правила документации](docs/DOCUMENTATION_RULES.md) — обязательное чтение перед инженерной работой.

1. [Карта проекта и готовности](docs/project-context/RELEASE_READINESS_AND_NAVIGATION.md) — маршрут по системе и документации.
2. [Текущий handoff](docs/project-context/README.md) — что реализовано, проверено, заблокировано и как продолжать.
3. [Архитектура](docs/project-context/ARCHITECTURE.md) — компоненты, очереди и потоки данных.
4. [Риски и следующие задачи](docs/project-context/RISKS_AND_TODO.md) — открытые блокеры и порядок их закрытия.
5. [Git state](docs/project-context/GIT_STATE.md) — ветки, PR и правила работы с GitHub.

Тематические runbooks находятся в [docs/project-context](docs/project-context/), история изменений — в [CHANGELOG](docs/project-context/CHANGELOG.md), подробные проверки — в [agent-tasks/reports](docs/agent-tasks/reports/).

## Текущее состояние разработки

- Интеграционная работа ведётся в [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245), ветка `fix/telegram-legacy-callback-idempotency`, base `main`.
- PR намеренно остаётся **Draft / Open / unmerged**. Это не разрешение на merge или deployment.
- Live PR HEAD: `54c6bbbbef7ad1654a5ca13cb459115bde2a5262` (последний commit — docs-only); последний code/test checkpoint: `33e4d2177b92af8b6ddd179f605fda3e3a23b7f8`.
- Python CI на проверенном docs-only SHA: **1027 passed, 11 skipped, 38 subtests passed**; `py_compile` для application, database и scripts modules успешен. Push run [48874831852](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48874831852); в нём `media-postgres` skipped. Отдельный PR run [48874842991](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48874842991) на том же SHA успешно выполнил оба job.
- На code/test checkpoint Python и disposable PostgreSQL integration CI успешны: run [48869799423](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48869799423). Подробная привязка CI к SHA и ограничениям — в [GIT_STATE.md](docs/project-context/GIT_STATE.md).

## Важные ограничения

- Не выполнять merge, deploy/restart, миграции, изменение secrets/webhooks, DB/queue writes, запуск Worker или реальные Telegram/VK отправки без отдельного явного разрешения.
- Frankfurt Render Web Services — используемая staging-инфраструктура. Не создавать Render Background Worker.
- Локальный staging Worker на ПК выключен. Не запускать его до подтверждения staging DB/queue identity и изоляции Chrome/CDP.
- Ранее раскрытый staging Aiven credential считать скомпрометированным до подтверждённой ротации.
- Cloud.ru Stage 3 и полный сценарий второго Telegram bot остаются runtime-incomplete.

**Источник текущего состояния:** live GitHub PR #245 и актуальный handoff. Число коммитов, текущий HEAD, количество файлов и CI проверяйте непосредственно в GitHub, а не по историческим снимкам.
