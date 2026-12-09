-- Allow one durable outbox row per explicit publication intent.
-- Existing rows remain intact; each future user-confirmed repeat gets a new UUID.
ALTER TABLE catalog_vk_outbox
    DROP CONSTRAINT IF EXISTS catalog_vk_outbox_source_listing_id_key;

ALTER TABLE source_listings
    ADD COLUMN IF NOT EXISTS vk_sent_at TIMESTAMPTZ;

-- Backfill the best available historical send time. For legacy rows updated_at
-- may also reflect later status changes, so this is conservative metadata only.
UPDATE source_listings
SET vk_sent_at = updated_at
WHERE vk_status = 'sent' AND vk_message_ids IS NOT NULL
  AND jsonb_typeof(vk_message_ids) = 'array'
  AND jsonb_array_length(vk_message_ids) > 0
  AND vk_sent_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_catalog_vk_outbox_source_created
    ON catalog_vk_outbox(source_listing_id, created_at DESC);
