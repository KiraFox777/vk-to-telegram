# Staging Render deploy — 19.11.2026

## Deploy result

- Service: `vk-to-telegram-test`
- Render service ID: `srv-dbv15mgm7kps739u5lh0`
- Workspace: `tea-d90iij68bjmc7398j0tg`
- URL: https://vk-to-telegram-test.onrender.com
- Branch: `feature/postgres-foundation`
- Deployed commit: `ee15f954f2e470f4785ca6568f1f722b8b266d07`
- Render deploy: `dep-dbv38r6tlv9c73fm38mg`
- Final deploy status: `live`
- Build completed successfully.
- Start command remained `gunicorn app:app --timeout 240`.
- Gunicorn started and listened on `0.0.0.0:10000`.
- Auto Deploy remains OFF; no service settings or environment variables were changed.

## Database target and scope

- The user confirmed that the test service's `DATABASE_URL` targets the staging Aiven host `proba-postgres-test-proba-project.g.aivencloud.com`, port `27922`, database `defaultdb`, with `sslmode=require`.
- The password was redacted by the user before sharing. No password or secret value was requested, read, or stored in this document.
- Staging migrations 001 and 002 had already been applied to this staging database in earlier guarded workflows. This deploy did not run migrations.
- The deploy did not touch production Render, production DB, production environment variables, live parsers, or Telegram/VK delivery.

## Verification limits

- Render reported the deploy as live and logs confirmed Gunicorn startup/listening.
- Render's startup probe sent `HEAD /` and `GET /`; the application returned HTTP 405 for both. The application source defines `GET /health`, but this session could not independently complete an external HTTP request to `/health` (the web fetch and local network request were unavailable). Therefore, do not describe the public HTTP health endpoint as independently verified.
- No database connection was initiated by the deploy itself; PostgreSQL access is lazy in the application. The staging database target was confirmed from the user's Render environment inspection, but live app-to-database connectivity after deployment remains a separate verification item.
- No webhook was sent, no parser was run, and no external message was delivered.

## Next safe checks

1. Verify `GET /health` from a client that can reach the Render URL; expected response is JSON with `status: ok`.
2. Perform a separately controlled, non-delivery staging DB connectivity check using the app's database layer or existing guarded test workflow. Do not use production credentials.
3. Keep real Telegram/VK sends and Avito/Cian parsers disabled until separately approved E2E testing.

