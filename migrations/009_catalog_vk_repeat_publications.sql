-- Allow one durable outbox row per explicit publication intent.
-- Existing rows remain intact; each future user-confirmed repeat gets a new UUID.
ALTER TABLE catalog_vk_outbox
    DROP CONSTRAINT IF EXISTS catalog_vk_outbox_source_listing_id_key;

ALTER TABLE source_listings
    ADD COLUMN IF NOT EXISTS vk_sent_at TIMESTAMPTZ;

-- Legacy updated_at also changes on edits/status transitions, so do not
-- infer a publication time from it. Unknown historical timestamps stay NULL;
-- the first intentional repeat safely creates a fresh publication.

CREATE INDEX IF NOT EXISTS idx_catalog_vk_outbox_source_created
    ON catalog_vk_outbox(source_listing_id, created_at DESC);

-- Only one unfinished/ambiguous delivery intent may exist for a source URL.
-- Sent/error/blocked history rows remain unrestricted, allowing deliberate repeats.
CREATE UNIQUE INDEX IF NOT EXISTS uq_catalog_vk_outbox_source_active
    ON catalog_vk_outbox(source_listing_id)
    WHERE status IN ('pending', 'processing', 'sending', 'unknown');
