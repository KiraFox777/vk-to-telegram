-- Shared property catalog. Parsing history and editor drafts remain separate.
-- Apply explicitly after migrations 001–003.

CREATE TABLE IF NOT EXISTS properties (
    id UUID PRIMARY KEY,
    property_type TEXT,
    deal_type TEXT,
    country TEXT,
    region TEXT,
    city TEXT,
    district TEXT,
    address TEXT,
    normalized_address TEXT,
    rooms TEXT,
    area TEXT,
    floor TEXT,
    total_floors TEXT,
    attributes JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'archived', 'removed')),
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_properties_status_updated
    ON properties(status, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_properties_normalized_address
    ON properties(normalized_address)
    WHERE status = 'active' AND normalized_address IS NOT NULL;

CREATE TABLE IF NOT EXISTS source_listings (
    id UUID PRIMARY KEY,
    property_id UUID NOT NULL REFERENCES properties(id) ON DELETE CASCADE,
    platform TEXT NOT NULL
        CHECK (platform IN ('avito', 'cian', 'youla', 'vk', 'other')),
    source_url TEXT NOT NULL,
    normalized_url TEXT NOT NULL,
    external_id TEXT,
    title TEXT,
    description TEXT,
    price TEXT,
    currency TEXT,
    contact_phone TEXT,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'expired', 'removed', 'unknown')),
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    media_status TEXT NOT NULL DEFAULT 'none'
        CHECK (media_status IN ('none', 'pending_upload', 'ready', 'error')),
    vk_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (vk_status IN ('pending', 'sending', 'sent', 'error', 'unknown', 'blocked')),
    vk_error TEXT,
    vk_message_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (platform, normalized_url)
);

CREATE INDEX IF NOT EXISTS idx_source_listings_property
    ON source_listings(property_id, last_seen_at DESC);

CREATE INDEX IF NOT EXISTS idx_source_listings_vk_status
    ON source_listings(vk_status, updated_at DESC)
    WHERE vk_status IN ('pending', 'error', 'unknown', 'blocked');

CREATE TABLE IF NOT EXISTS property_media (
    id UUID PRIMARY KEY,
    property_id UUID NOT NULL REFERENCES properties(id) ON DELETE CASCADE,
    source_listing_id UUID REFERENCES source_listings(id) ON DELETE SET NULL,
    storage_provider TEXT NOT NULL,
    storage_key TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    size_bytes BIGINT NOT NULL CHECK (size_bytes > 0),
    checksum_sha256 TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ready'
        CHECK (status IN ('pending', 'ready', 'error')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (storage_provider, storage_key),
    UNIQUE (property_id, checksum_sha256)
);

CREATE INDEX IF NOT EXISTS idx_property_media_order
    ON property_media(property_id, sort_order);

CREATE TABLE IF NOT EXISTS property_events (
    id BIGSERIAL PRIMARY KEY,
    property_id UUID NOT NULL REFERENCES properties(id) ON DELETE CASCADE,
    actor_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    changes JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_property_events_property
    ON property_events(property_id, created_at DESC);
