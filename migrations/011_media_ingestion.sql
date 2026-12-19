-- Durable media registry and retryable Cloud.ru synchronization queue.
-- Apply explicitly after migrations 001-010; never run automatically at startup.

CREATE TABLE IF NOT EXISTS media_assets (
    id UUID PRIMARY KEY,
    source_platform TEXT NOT NULL
        CHECK (source_platform IN ('avito', 'cian', 'youla', 'telegram', 'vk', 'manual')),
    source_ref_key TEXT NOT NULL,
    source_reference JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_listing_id UUID REFERENCES source_listings(id) ON DELETE SET NULL,
    property_id UUID REFERENCES properties(id) ON DELETE SET NULL,
    draft_id TEXT,
    local_spool_ref TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0 CHECK (sort_order >= 0),
    media_version INTEGER NOT NULL DEFAULT 1 CHECK (media_version > 0),
    original_filename TEXT,
    mime_type TEXT,
    size_bytes BIGINT CHECK (size_bytes IS NULL OR size_bytes > 0),
    checksum_sha256 TEXT,
    storage_provider TEXT,
    storage_key TEXT,
    status TEXT NOT NULL DEFAULT 'source_pending'
        CHECK (status IN (
            'source_pending', 'upload_pending', 'uploading', 'verify_pending',
            'ready', 'retry_wait', 'failed_permanent', 'source_unavailable'
        )),
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ready_at TIMESTAMPTZ,
    UNIQUE (source_platform, source_ref_key, media_version),
    CHECK (checksum_sha256 IS NULL OR checksum_sha256 ~ '^[0-9a-f]{64}$'),
    CHECK (
        status <> 'ready'
        OR (
            storage_provider IS NOT NULL AND storage_key IS NOT NULL
            AND size_bytes IS NOT NULL AND checksum_sha256 IS NOT NULL
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_media_assets_property
    ON media_assets(property_id, created_at, id)
    WHERE property_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_media_assets_source_draft
    ON media_assets(source_platform, draft_id, id)
    WHERE draft_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_media_assets_listing
    ON media_assets(source_listing_id, created_at, id)
    WHERE source_listing_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_media_assets_status
    ON media_assets(status, updated_at, id)
    WHERE status IN ('source_pending', 'upload_pending', 'uploading', 'verify_pending', 'retry_wait');

CREATE TABLE IF NOT EXISTS media_sync_jobs (
    id UUID PRIMARY KEY,
    media_asset_id UUID NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    operation TEXT NOT NULL CHECK (operation IN ('ingest_source', 'upload_object', 'verify_object', 'restore_object')),
    idempotency_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'leased', 'retry_wait', 'succeeded', 'dead_letter')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 8 CHECK (max_attempts BETWEEN 1 AND 20),
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    lease_owner TEXT,
    lease_until TIMESTAMPTZ,
    last_error TEXT,
    result JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    CHECK (
        (status = 'leased' AND lease_owner IS NOT NULL AND lease_until IS NOT NULL)
        OR status <> 'leased'
    )
);

CREATE INDEX IF NOT EXISTS idx_media_sync_jobs_claim
    ON media_sync_jobs(next_attempt_at, created_at, id)
    WHERE status IN ('pending', 'retry_wait');

CREATE INDEX IF NOT EXISTS idx_media_sync_jobs_expired_lease
    ON media_sync_jobs(lease_until, created_at, id)
    WHERE status = 'leased';

CREATE INDEX IF NOT EXISTS idx_media_sync_jobs_asset
    ON media_sync_jobs(media_asset_id, created_at DESC);
