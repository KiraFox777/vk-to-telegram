# История документации

## 2026-11-06 — первая модульная структура

Создана папка `docs/project-context/` на отдельной ветке `docs/project-context-2026-11-06`.

Созданы:
- README.md;
- ARCHITECTURE.md;
- AVITO_CIAN.md;
- QUEUE_WORKER.md;
- VK_WORKFLOWS.md;
- LOCAL_SETUP.md;
- GIT_STATE.md;
- RISKS_AND_TODO.md;
- CHANGELOG.md.

Основание:
- локальные исходники и PowerShell outputs, предоставленные пользователем в разговоре;
- read-only чтение `PROJECT_CONTEXT_V1.md` в GitHub main;
- read-only чтение GitHub metadata и main HEAD.

Это документация, не изменение исходного кода. Существующий `PROJECT_CONTEXT_V1.md` не переписывался. Main не изменялся.

Следующее обновление должно указывать:
- дату;
- ветку и commit;
- какие исходники фактически перепроверены;
- какие утверждения изменились;
- какие проверки реально выполнялись;
- что НЕ запускалось и НЕ публиковалось.
