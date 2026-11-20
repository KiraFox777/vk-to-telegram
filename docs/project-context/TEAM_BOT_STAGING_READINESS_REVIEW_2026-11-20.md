# Team-bot staging readiness review — 2026-11-20

## Scope and baseline

Read-only review of the team-bot implementation on `main` commit `e0b1641f86e55ef50ffd04dbaf6a36522ea005d4`, after PR #114 was merged. Reviewed the Telegram/VK ingress, access control, event idempotency, PostgreSQL job repository, worker API/client, delivery adapter, and focused tests.

No staging or production database was changed. No Render configuration/deploy, migrations, Telegram/VK API calls, live parsers, Chrome, or worker loop were run.

## Verified safeguards

- `TEAM_BOT_AUTH_ENABLED` and `TEAM_BOT_QUEUE_ENABLED` default to false.
- Queue mode fails closed if authorization is disabled.
- Telegram team identities are resolved against active DB users; VK private messages/callbacks reject group/system peer IDs.
- PostgreSQL job claims use `FOR UPDATE SKIP LOCKED`, worker ownership and expiring leases.
- Expired or ambiguous sends become `unknown`; automatic resend is suppressed.
- Youla remains on the server-side path, separate from the local Avito/Cian worker.
- The local worker's team mode uses the separate `/team-worker/*` API and renews its lease during processing/delivery.
- Focused tests cover ingress, access, queue transitions, lease fencing, worker API and mocked webhook integration.

## Blocking security finding: Telegram webhook origin was not authenticated

Before this branch, `/telegram` trusted `from.id` from the incoming JSON. The route had no check for Telegram's `X-Telegram-Bot-Api-Secret-Token` header. Therefore the numeric sender ID alone was not proof that Telegram originated the request. A forged HTTP request could potentially impersonate an allowlisted account and reach team commands/queue routing.

Telegram's official Bot API supports `setWebhook.secret_token`; when set, Telegram sends the configured value in `X-Telegram-Bot-Api-Secret-Token`. The token must be 1–256 characters from `A-Z a-z 0-9 _ -`. Source: https://core.telegram.org/bots/api#setwebhook

## Fix prepared on this branch

- Add validation for `TELEGRAM_WEBHOOK_SECRET` using Telegram's allowed character set and length.
- Compare the supplied header using constant-time `hmac.compare_digest`.
- If the secret is configured, reject missing/wrong headers with HTTP 401 for all Telegram webhook requests.
- If team auth or queue mode is enabled but the secret is absent/invalid, fail closed with HTTP 503 before identity lookup or business handlers.
- Preserve legacy behavior when both team flags are off and no webhook secret is configured.
- Add unit and route regression tests for invalid configuration, wrong/missing header, and fail-closed team mode.

PR [#115](https://github.com/KiraFox777/vk-to-telegram/pull/115) is open for review. Final tested PR HEAD: `b5aa42a02aeec74c8c310d7b5342191d75b3472f`. CI runs [#44653076054](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44653076054) and [#44653080023](https://github.com/KiraFox777/vk-to-telegram/actions/runs/44653080023) both passed: 291 tests + 20 subtests and py_compile. Earlier runs #44652761558 and #44652873228 exposed a missing test fixture and a missing pytest import; both were fixed. Earlier CI attempts exposed a missing route-test fixture and then a missing `pytest` import; both were corrected before the successful run. No merge has been performed.

Do not enable either feature flag until this change is merged and the webhook secret is configured in a dedicated staging environment and in Telegram's `setWebhook` request. Never store the secret in Git or project documents.

## Remaining rollout gates

1. Merge the webhook-origin guard only after CI passes and the exact PR head is reviewed.
2. Generate/store `TELEGRAM_WEBHOOK_SECRET` as a Render secret and configure Telegram `setWebhook.secret_token` through a separately approved operation. Do not disclose the value in logs or reports.
3. Confirm the configured target is the intended staging webhook/service; do not use the production Render service for a test.
4. Verify a real Telegram webhook arrives with the secret header and that a request without it is rejected. This requires explicit staging/external-operation approval; no such call was made in this review.
5. Reconfirm staging admin identity/role using the existing read-only check, then conduct a staged end-to-end rehearsal with external delivery/parsers disabled or mocked.
6. Only after these gates, prepare a separate queue/auth rollout and rollback plan. Keep both feature flags disabled until separately approved.

## Safety status

- `TEAM_BOT_AUTH_ENABLED`: remains disabled.
- `TEAM_BOT_QUEUE_ENABLED`: remains disabled.
- Aiven schema audit PASS remains valid for the checked commit and schema contract; it does not validate webhook authenticity or authorize rollout.
- No Render deploy/config changes, DB writes, migrations, parser/Chrome execution, Worker loop, real Telegram/VK API calls or VK wall posts were performed.
- VPN must remain enabled during any future Avito/Cian checks.
