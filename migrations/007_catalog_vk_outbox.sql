-- Durable queue for catalog -> VK delivery.
-- Apply explicitly after migrations 001-006; never run automatically at startup.

CREATE TABLE IF NOT EXISTS catalog_vk_outbox (
    id UUID PRIMARY KEY,
    source_listing_id UUID NOT NULL UNIQUE
        REFERENCES source_listings(id) ON DELETE CASCADE,
    property_id UUID NOT NULL
        REFERENCES properties(id) ON DELETE CASCADE,
    user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    telegram_chat_id TEXT NOT NULL,
    draft_id TEXT NOT NULL,
    payload JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'processing', 'sending', 'sent', 'partial', 'error', 'unknown', 'blocked')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    lease_owner TEXT,
    lease_until TIMESTAMPTZ,
    result JSONB NOT NULL DEFAULT '{}'::jsonb,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_catalog_vk_outbox_claim
    ON catalog_vk_outbox(created_at, id)
    WHERE status = 'pending';

CREATE INDEX IF NOT EXISTS idx_catalog_vk_outbox_retry
    ON catalog_vk_outbox(updated_at, created_at, id)
    WHERE status = 'error';

CREATE INDEX IF NOT EXISTS idx_catalog_vk_outbox_expired_lease
    ON catalog_vk_outbox(lease_until)
    WHERE status IN ('processing', 'sending');
