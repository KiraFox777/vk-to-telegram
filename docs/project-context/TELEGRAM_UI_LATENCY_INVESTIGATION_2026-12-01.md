# Telegram UI latency: staging findings and remediation (2026-12-01)

## Purpose

This document records what has already been achieved in the KiraF staging project, what was learned while investigating Telegram navigation latency, and the concrete issue currently being corrected. The scope is the Telegram interface path (Telegram callback -> Render webhook -> PostgreSQL -> Telegram Bot API). Avito parsing, the local Windows server, and the local Worker are not involved in editor navigation callbacks.

## What has been achieved

- Staging has an isolated Render service, isolated staging database, and a dedicated test bot path. Production is a separate service and must not be changed during this work.
- The staging PostgreSQL schema was checked read-only against the repository contract: all expected tables/columns, constraints, indexes, and migration checksums matched; no pending or unknown migrations were found.
- The first Avito end-to-end staging test succeeded: the bot accepted a listing, the local Worker processed it, parsed the listing data, and delivered eight photos as a Telegram album with a separate control card. This validated the ingestion/worker path, not Telegram editor navigation speed.
- The unified listing control card and persistent editor workflow have been implemented, including field editing, photo actions, database-only add, and explicit VK publication confirmation.
- Callback handling was previously optimized to acknowledge button callbacks early, atomically validate the Telegram control message and claim callback IDs, set/clear pending edit state in the same claim transaction, reuse per-thread Telegram HTTP sessions, and emit timing logs.
- PostgreSQL connection pooling is enabled only in staging. Production/local Worker connection behavior remains separate.
- CI passed for the earlier callback critical-path changes, and staging was manually deployed with Auto Deploy kept OFF.

## What we encountered

The user observed that navigation in the staging Telegram bot (for example, opening the editor and returning with «Назад») remained dramatically slower than the established production bot. Both services run on Render under comparable conditions, so the difference must not be attributed to Render Free or the local Worker without measurements.

The current callback path was inspected in `app.py`, `team_ingress.py`, `team_access.py`, `listing_drafts.py`, and `telegram_listing_callbacks.py`.

### Confirmed implementation defect

The listing callback route in `app.py` opened a PostgreSQL connection and called `authorize_telegram_update(data, connection=db)`, but then exited the connection context before calling `handle_listing_callback()`. The handler call did not pass its supported `connection` argument. Consequently, `claim_listing_callback()` opened a second connection for the same click.

This contradicted the route's own comment, which described the intended short shared-connection path. It caused an avoidable second PostgreSQL connection checkout and connection setup on each navigation callback.

### Other latency factors to measure, not assume

- `answerCallbackQuery` is submitted to a bounded two-thread executor. The actual HTTP request is timed, but queue wait time before a worker starts is not yet measured.
- The visible screen change still requires a separate Telegram `editMessageText` HTTP request after the callback claim.
- PostgreSQL claim time, Telegram edit time, callback-ack queue wait, and total webhook time must be measured independently before choosing further concurrency or framework changes.
- A full migration to asyncio or unrestricted parallel update handling is not an automatic fix. Stateful editor flows require ordering/locking; concurrency must be bounded and tested.

## Current remediation

Commit `0842c4294caba59dfb40da40fac28b361b140927` changes the listing callback route to pass the already-open connection into `handle_listing_callback(connection=db)` and keeps the handler call within that connection context. The callback claim therefore reuses the same PostgreSQL connection as user authorization instead of opening a second one.

A regression test was added in `tests/test_telegram_listing_callbacks.py` to verify that a supplied connection reaches `claim_listing_callback()`.

The callback acknowledgement executor now also records `TELEGRAM_CALLBACK_ACK_QUEUE_WAIT` separately from `TELEGRAM_CALLBACK_ACK`. This distinguishes time spent waiting for one of the two executor threads from the actual Telegram Bot API request duration.

This is a targeted code correction, not yet proof that the perceived latency is solved. The connection is held for the duration of the handler, including the subsequent Telegram edit request; after staging measurement, we should consider a cleaner two-phase design that completes authorization + claim and releases the DB connection before making the Telegram API request, if that materially improves pool occupancy or latency.

## Next verification steps

1. Run the callback test suite and the full CI workflow.
2. Deploy manually to the staging Render service only; keep Auto Deploy OFF.
3. Compare repeated «Редактировать» -> «Назад» navigation against the current production bot under similar warm conditions.
4. Collect separate timings for:
   - webhook receive to callback route;
   - callback acknowledgement queue wait and HTTP duration;
   - user authorization query;
   - atomic draft/callback claim;
   - Telegram `editMessageText`;
   - total webhook duration.
5. If the measured bottleneck remains, implement only the next evidence-based change. Do not introduce broad concurrency before validating state ownership, callback de-duplication, and pending-field ordering.

## Architecture references reviewed

- Telegram Bot API: `answerCallbackQuery` and `editMessageText` are separate operations; acknowledging the callback does not itself update the message: https://core.telegram.org/bots/api
- python-telegram-bot concurrency documentation explains sequential update handling and warns that parallel update processing can be unsafe for stateful handlers; connection-pool sizing must match concurrency: https://docs.python-telegram-bot.org/en/stable/telegram.ext.application.html and https://docs.python-telegram-bot.org/en/stable/telegram.ext.applicationbuilder.html
- The practical implication for KiraF is to keep navigation callbacks short, separate quick UI transitions from long-running jobs, reuse bounded HTTP/DB connections, and preserve explicit per-draft concurrency control rather than simply increasing thread counts.

## Safety boundary

All changes in this investigation target `feature/postgres-foundation` and staging only. Do not modify the production Render service, production webhook, production bot token, or production database. Do not enable staging Auto Deploy; staging deployment remains manual.
