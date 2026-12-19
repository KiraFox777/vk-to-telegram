# KiraF — автоматизация объявлений и рабочих процессов

> **Для coding agents:** перед любой инженерной работой прочитайте [AGENTS.md](AGENTS.md) и выполните обязательный bootstrap.

KiraF объединяет обработку объявлений с Youla, Avito и Cian, доставку в Telegram, публикацию в VK и внутренние инструменты команды.

## С чего начать

1. [Инструкции агентам](AGENTS.md) — обязательный порядок начала работы, безопасность и итоговый отчёт.
2. [Правила документации](docs/DOCUMENTATION_RULES.md) — источники истины и требования к изменениям.
3. [Текущий handoff](docs/project-context/README.md) — состояние проекта, блокеры и безопасные следующие шаги.
4. [Карта проекта и готовности](docs/project-context/RELEASE_READINESS_AND_NAVIGATION.md) — навигация по подсистемам и release gates.
5. [Архитектура](docs/project-context/ARCHITECTURE.md) — компоненты и потоки данных.
6. [Риски и следующие задачи](docs/project-context/RISKS_AND_TODO.md) — открытые риски и ограничения.
7. [Git state](docs/project-context/GIT_STATE.md) — ветки, PR и правила работы с GitHub.

Тематические runbooks находятся в [docs/project-context](docs/project-context/), история изменений — в [CHANGELOG](docs/project-context/CHANGELOG.md), подробные результаты проверок — в [agent-tasks/reports](docs/agent-tasks/reports/).

## Текущее состояние

README — точка входа, а не источник изменчивых operational facts. Актуальные branch/PR HEAD, checks, staging и runtime status проверяйте в live GitHub и соответствующих источниках. Не переносите сюда старые SHA, CI totals, deployment snapshots или предположения о готовности.

## Безопасность

Не выполняйте merge, deploy/restart, изменение secrets/webhooks/configuration, migrations, staging/production DB или queue writes, запуск Worker, реальные Telegram/VK отправки или публикации без отдельного явного разрешения. Подробные ограничения и актуальные approval gates находятся в [handoff](docs/project-context/README.md) и [risk register](docs/project-context/RISKS_AND_TODO.md).

## Интеграционная работа (PR #245)

- Ветка: `fix/telegram-legacy-callback-idempotency`, base `main`.
- PR #245: **Draft / Open / unmerged**. Это не разрешение на merge или deployment.
- **Последний подтверждённый code/test checkpoint:** `0f02a7573ef3ba1b7de12af1030b2a6696864a2a` (2026-12-13). GitHub Actions run [49110505284](https://github.com/KiraFox777/vk-to-telegram/actions/runs/49110505284): **1034 passed, 11 skipped, 38 subtests passed**; `py_compile` success; `media-postgres` skipped. Windows-local execution и runtime acceptance не проверены.
- **Предыдущий code/test checkpoint:** `9aef3ee97e800e49233d9225d42bf1fd1fd3e34a` (2026-12-11). Push run [48876992651](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48876992651): **1029 passed, 11 skipped, 38 subtests passed**; PR run [48877004767](https://github.com/KiraFox777/vk-to-telegram/actions/runs/48877004767): disposable PostgreSQL 16 integration — **2 passed**.
- Live PR HEAD и HEAD ветки: docs-only commit(ы) поверх последнего code/test checkpoint; точный текущий HEAD всегда сверять в live PR #245 и GitHub Refs API.
- Подробная привязка CI к SHA и ограничениям — в [GIT_STATE.md](docs/project-context/GIT_STATE.md) и [CHANGELOG.md](docs/project-context/CHANGELOG.md).

**Источник текущего состояния:** live GitHub PR #245 и актуальный handoff. Число коммитов, текущий HEAD, количество файлов и CI проверяйте непосредственно в GitHub, а не по историческим снимкам.