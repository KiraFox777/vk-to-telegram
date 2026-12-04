# Add Object — Stage 2 media and duplicate matching

Date: 2026-12-03  
Branch: `feature/add-object-stage2-media-and-duplicates-20261203`  
Base: `feature/postgres-foundation`  
Status: implementation in review preparation; migration not applied; no deployment.

## Scope

This block advances duplicate candidate matching and completes the storage-provider audit. It deliberately does not change the sequential VK photo delivery worker; bounded parallel upload remains a separate future performance change.

## Duplicate matching changes

- Address normalization now ignores common street-type words and abbreviations while preserving the meaningful address tokens and building numbers.
- Migration `008_property_duplicate_matching.sql` rebuilds the indexed normalized address key from the original address for existing rows, so legacy records use the same canonical key as new records.
- An active-address composite index supports the candidate lookup.
- Room matching now uses comparable categories: numeric room counts, studio, house, and room.
- Candidate lookup no longer returns after the old 25-row pre-filter cap; the bounded address candidate scan is raised to 500 before room/area/phone filtering.
- Candidate results include explicit match reasons (`area`, `phone`) as well as the score.
- Matching remains suggestion-only. No property is automatically merged or relinked; the user still confirms the candidate.
- Rejected candidate IDs continue to be excluded.

The scan is deliberately bounded at 500 address matches to avoid an unbounded query. If the catalog later contains unusually dense addresses with more than 500 active records, the next optimization should move the categorical/area filters into indexed SQL rather than increasing the limit indefinitely.

## Media storage audit

The existing `property_media` table is already defined by migration 004. Its schema has provider/key, MIME type, size, SHA-256, ordering, and status fields; a second media table is not needed.

The current repository does not establish a permanent object-storage provider:
- `requirements.txt` has no S3/R2/Cloudinary SDK or equivalent storage client.
- `.env.staging.example` has no object-storage endpoint, bucket, or credentials configuration.
- The Add Object outbox still persists Telegram photo file IDs and restores the photos from Telegram during VK delivery.
- No configured provider, bucket, durable upload adapter, or media-ingestion path was found in the repository tree.

Therefore permanent photo ingestion cannot safely be completed by guessing a provider or creating a paid resource. The correct next step is a provider decision based on access from Frankfurt Render and the user's operating environment, egress/download cost, free-tier limits, backup/export, and availability. Once chosen, implement a provider-neutral storage interface, idempotent upload by checksum/key, per-photo durable status, and populate the existing `property_media` table. Do not treat Telegram file IDs or Render's ephemeral filesystem as permanent storage.

## Validation and operational boundaries

- Added unit coverage for address aliases and room categories.
- Updated the strict read-only staging schema contract to expect the new active-address index.
- CI must pass on the exact PR head before merge.
- No database connection, SQL execution, migration, Render change/deploy, Worker run, VK write, or Telegram webhook change was performed.
- Frankfurt staging Auto Deploy remains OFF; production remains untouched.
