## Актуальное состояние cumulative integration — 2026-12-11

- Основная интеграционная ветка для review: `fix/telegram-legacy-callback-idempotency`, [PR #245](https://github.com/KiraFox777/vk-to-telegram/pull/245), Draft / Open / unmerged. Точный live HEAD проверять в GitHub; последний code-validation SHA `30fef771685f8cd3ef9911a0855595b0df578c10`; PR может содержать дополнительные docs-only commits.
- PR #245 содержит catalog/VK outbox reliability chain #215–#222, #225, #229–#236 и портированные критические части PR #205. PR #205 остаётся открытым отдельно и не был слит целиком.
- В #245 подтверждены: lease fencing/heartbeat/recovery, atomic outbox + source-listing + draft finalization, durable Telegram owner notification outbox, safe edit/new publication policy, lock-order hardening и catalog drainer wake-up handling.
- VK sender получает delivery ID/owner context от Worker и повторно использует текущий fenced claim; второй legacy source claim пропущен.
- Неоднозначные внешние результаты не отправляются повторно автоматически; истёкший `sending` -> `unknown`.
- Cross-source duplicate checks also use `source_listings.vk_sent_at IS NOT NULL` and non-empty `vk_message_ids`; this preserves legacy publication evidence when migration 009 leaves an unknown historical timestamp NULL.
- Explicit source relink locks the latest outbox intent first and is blocked for active/ambiguous or historically published sources, preventing stale outbox.property_id after relinking.
- Lease expiry/ownership checks in team_jobs/team_events use `clock_timestamp()` so lock waits cannot validate transaction-stale leases.
- All discovered Telegram API POST senders disable redirects; Cian challenge recovery may reload the original listing after manual resolution in another tab of the same CDP context.
- CI на code-validation commit: 761 passed, 10 skipped, 38 subtests passed; py_compile success (push 48790309858). PostgreSQL acceptance suite не запускалась против staging DB.
- Migration 010 ещё не применена; перед apply обязателен read-only preflight и отдельное разрешение. Этот checklist не разрешает migration, deploy, Worker start или live VK/Telegram delivery.

---

# Catalog VK outbox rollout checklist

Status: preparation only. This document does not authorize merge, migration, deployment, Worker start, webhook changes, or live delivery.

## Required code integration order

The catalog VK reliability stack is cumulative:

1. PR #208 → #209 → #210 (Cian diagnostics/navigation and local Worker lease/claim reliability).
2. PR #215 → #216 → #217 → #218 (catalog VK enqueue conflict, stale-finisher protection, live lease fencing, attempt accounting).
3. PR #219 → #220 → #221 (long-send heartbeat, expired processing recovery, transactional outbox/source/draft finalization).
4. PR #222 → #225 (Telegram acknowledgement classification and durable notification outbox).
5. PR #229 (restacked staging PostgreSQL driver warmup and staging poll-example alignment).
6. PR #230 → #231 → #232 → #234 → #235 → #236 (read-only migration preflight, NULL-safe duplicate detection, prerequisite-column and notification FK target validation, then catalog/outbox lock-order correction).

PR #213 (synchronous PostgreSQL driver warmup), #214 (allowlist `add_db` for persistent Telegram callback claims), and #212 (poll interval example) were sibling branches off #210 and were not ancestors of #225. Their relevant changes have been ported into #229/#225 so they are not lost when the cumulative stack is integrated. PR #227 remains a stale historical branch and is not the integration target. PR #223 and #224 were superseded and closed after their changes were ported into #225.

Do not merge a child before its parent. Do not treat GitHub's `mergeable=true` as proof that the full stack has passed integration or runtime acceptance.

## Database identity gate — mandatory before migration

The active staging database must be positively identified from both the Telegram webhook owner and Worker API service, using read-only queries and no credential output.

Expected staging target from the code guard:
- PostgreSQL host: `proba-postgres-test-proba-project.g.aivencloud.com`
- Port: `27922`
- Database: `defaultdb`
- TLS mode: `sslmode=require`

A separate Render PostgreSQL resource exists but is not the expected active staging database. Do not substitute it.

For each service, obtain a non-secret read-only fingerprint in a read-only transaction, for example:
```sql
BEGIN READ ONLY;
SELECT
  current_database(),
  current_schema(),
  inet_server_addr(),
  inet_server_port(),
  current_setting('server_version_num'),
  (SELECT oid FROM pg_database WHERE datname = current_database());
ROLLBACK;
```

Compare the fingerprint from both services. If they do not match, or the database endpoint cannot be established without exposing credentials, stop. Never print, paste, or log `DATABASE_URL`, passwords, tokens, or full connection strings.

## Pre-migration checks

- Confirm the exact target is the intended staging Aiven `defaultdb`, not production and not the unused Render PostgreSQL resource.
- Confirm webhook owner and Worker API share the same database identity.
- Run `scripts/preflight_staging_migrations_readonly.py --mode apply-readiness` against the approved staging target before migration. The apply-readiness mode allows ONLY migrations 010 and 011 as pending, requires the existing ledger, blocks unknown versions and checksum mismatches, validates prerequisites (catalog_vk_outbox for 010; source_listings and properties for 011), verifies FK target columns have single-column PK/UK constraints, and blocks conflicting tables (notification_outbox for 010; media_assets/media_sync_jobs for 011). Both tools are read-only and neither authorizes migration.
- Run `scripts/check_staging_schema_readonly.py` after migration for full schema contract audit.
- Confirm migrations 001–009 are present in the ledger with matching checksums and the `catalog_vk_outbox` table is valid.
- Review migration 010/011 checksum and SQL against the PR head.
- Confirm staging-only bot token and service credentials are present in their intended services without reading or displaying values.
- Keep `WORKER_VK_ACTIONS_ENABLED=false` for non-publishing staging validation until VK publication is separately approved.

## Migration 010

Migration `010_catalog_vk_notification_outbox.sql` creates an additive table and two indexes. It references `catalog_vk_outbox(id)` with `ON DELETE RESTRICT`, enforces one notification per delivery, and prevents deleting a parent delivery while its notification record exists. This preserves pending and ambiguous owner-notification history.

- It has **not** been applied.
- It must run only after migrations 001–009 are verified and the active database identity is confirmed.
- The repository's `scripts/apply_staging_migrations.py` is guarded for the exact staging Aiven target. It is not a production migration tool.
- Do not run `database.py migrate` or any generic migration command against an unverified environment.
- Do not run migrations at application startup.
- If a migration attempt fails, stop and inspect the migration ledger and schema read-only before any retry. Do not blindly rerun or edit an applied migration checksum.

Rollback policy: roll back application code if necessary, but retain the additive notification table and migration ledger once created. Do not drop the table after notifications have been written; that would destroy delivery/reconciliation history.

## Deployment and acceptance sequence (only after explicit approval)

1. Apply migration 010 only to the confirmed staging Aiven database using the staging-only guarded procedure. Production is explicitly out of scope for this checklist.
2. Run the read-only schema contract checker again; require a clean pass and migration checksum match.
3. Deploy the approved cumulative code stack to staging only, with Auto Deploy and production untouched.
4. Verify startup logs show database connection and driver warmup without secrets; verify webhook owner and Worker API still share the same database fingerprint.
5. Start only the isolated staging local Worker after inspecting queue counts and confirming there are no stale/ambiguous delivery rows requiring manual reconciliation.
6. Validate a non-publishing catalog save first. Confirm the Telegram draft, property, source listing, VK outbox state, and notification state are transactionally consistent.
7. Test notification delivery only with the staging bot and an explicitly approved test chat. Confirm Bot API `ok=true` is required for `sent`; confirm ambiguous outcomes become `unknown` and are never automatically resent.
8. Test VK publication only after a separate approval, with the dedicated staging VK target and duplicate-prevention checks.
9. Observe logs and read-only queue/schema snapshots through at least one restart/recovery cycle. Do not call `/team-worker/claim` as a health check; it mutates queue state.

## VK repeat-publication policy (migration 009)

- The sender reads source_listings.vk_sent_at and vk_message_ids under the current outbox lease.
- If the previous publication is less than 24 hours old, the sender edits the existing VK message IDs in place. It requires the same number of text chunks; otherwise it blocks for manual reconciliation rather than leaving stale chunks or creating a duplicate.
- A recent edit is blocked if photo restoration is partial, so the existing attachment set is not accidentally replaced with an incomplete set.
- An edit failure/timeout is unknown; never fall back to messages.send automatically.
- If the previous publication is older than 24 hours, a new VK publication is created. The new message IDs and vk_sent_at become the current source-listing publication metadata.
- If the previous publication state cannot be read, no external VK action is started.
- vk_sent_at is preserved by edits and only advanced by a confirmed new send with at least one message ID.

Opt-in PostgreSQL acceptance coverage is in tests/test_catalog_vk_postgres_acceptance.py. It creates an isolated schema and must only be run against a separately authorized test database; it is not part of ordinary CI and was not run against the live staging DB in this session.

## Known correctness boundaries

- Exactly-once external VK publication or Telegram notification cannot be guaranteed across a remote accept / database acknowledgement loss.
- An expired `sending` lease becomes `unknown`, not an automatic resend.
- Telegram notification failures do not change VK publication state and cannot trigger VK re-publication.
- A missing staging Telegram token leaves durable notices pending; it must not be interpreted as a successful notification.
- CAPTCHA/challenge resolution remains manual.
- Catalog saves that enqueue or retry VK delivery acquire the existing outbox row lock before the source-listing row lock, matching delivery finalization/recovery. Preserve this order in future transaction changes to avoid source/outbox deadlocks; the regression contract is `test_catalog_save_locks_existing_outbox_before_source_listing`.
