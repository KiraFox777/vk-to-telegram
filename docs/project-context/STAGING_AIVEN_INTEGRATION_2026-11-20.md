# Staging Aiven integration — 2026-11-20

## Run and source revision

- GitHub Actions: [run #44645933286](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44645933286).
- Repository: `KiraFox777/vk-to-telegram`.
- The workflow checked out `main`; the verified main HEAD at dispatch was `63e9e8bff509c853ed9226d4dda9875295dea40b` (merge commit for PR #110).
- Both workflow jobs completed successfully: `integration` and `dispatch_diagnostics`.
- The diagnostics job is a no-secret/no-database-access dispatch-input diagnostic; the integration job performed the staging checks.

## Staging target and connectivity

- The workflow's explicit database-target guard passed and reported the approved staging Aiven `defaultdb` target. Credentials were masked; no connection string is recorded here.
- `python database.py check` completed successfully.
- No production database was targeted.

## Test results

| Test suite | Result |
|---|---:|
| `tests/staging_postgres_integration.py` — PostgreSQL job lifecycle | 4 passed |
| `tests/staging_incoming_event_fencing.py` — incoming-event claim fencing | 3 passed |
| `tests/staging_incoming_event_heartbeat.py` — real Python heartbeat against PostgreSQL | 1 passed |
| `tests/staging_app_event_integration.py` — Flask Telegram/VK webhook integration | 2 passed |
| **Total** | **10 passed** |

All four pytest commands returned success. The target-guard, database connectivity, checkout, dependency setup, and cleanup steps also completed successfully.

## Safety and scope

- PostgreSQL lifecycle/fencing tests use transaction rollback; the heartbeat test uses an explicit cleanup path for its unique test row.
- The workflow did not run database migrations.
- Flask webhook integration uses stubs for parser and external Telegram/VK effects. No real Telegram/VK messages were sent.
- No Render deploy, production DB operation, live parser, Chrome session, local Worker loop, or public VK wall post was run.
- `TEAM_BOT_QUEUE_ENABLED` and `TEAM_BOT_AUTH_ENABLED` remain disabled.
- This run validates the selected staging PostgreSQL integration paths. It is not production verification, live external-delivery E2E, or approval to enable flags.

## Non-blocking runner warnings

The logs include upstream Node.js 20 deprecation warnings for GitHub Actions dependencies and a Python dependency deprecation warning for `punycode`. They did not fail the workflow and are separate from application test results.

## Next steps

1. Preserve queue/auth flags as disabled.
2. Review the staging schema/migration state read-only before any migration action.
3. Treat any migration, Render deployment, flag activation, or live Telegram/VK/Avito/Cian action as a separate approval boundary.
4. Keep the known public VK wall-post process-local dedup risk visible; this staging run did not address it.
