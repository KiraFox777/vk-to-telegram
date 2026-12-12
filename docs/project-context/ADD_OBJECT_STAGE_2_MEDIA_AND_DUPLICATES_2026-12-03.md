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

The provider decision is already made in the canonical project documents: **Cloud.ru Evolution Object Storage** is the selected first provider. The repository audit found that the implementation is not configured yet:
- `requirements.txt` has no S3-compatible SDK/storage adapter.
- `.env.staging.example` has no object-storage endpoint, bucket, or credentials configuration.
- The Add Object outbox still persists Telegram photo file IDs and restores photos from Telegram during VK delivery.
- No durable upload adapter, media-ingestion queue, or code that populates `property_media` with actual objects was found.
- The user previously confirmed that no Cloud.ru account/bucket had been created at that time. No resource was created by this audit.

The remaining work is implementation and safe configuration, not provider selection. The source-specific architecture, proposed server-originated media exception, presigned upload contract, durable job lifecycle, migration direction, and phased implementation plan are recorded in [Stage 3: unified media ingestion](ADD_OBJECT_STAGE_3_MEDIA_INGESTION_2026-12-03.md).

## Validation and operational boundaries

- Added unit coverage for address aliases and room categories.
- Updated the strict read-only staging schema contract to expect the new active-address index.
- CI must pass on the exact PR head before merge.
- No database connection, SQL execution, migration, Render change/deploy, Worker run, VK write, or Telegram webhook change was performed.
- Frankfurt staging Auto Deploy remains OFF; production remains untouched.
