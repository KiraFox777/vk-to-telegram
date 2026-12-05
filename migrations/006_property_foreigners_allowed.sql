-- Persist the foreigners-allowed flag as a first-class searchable property attribute.
ALTER TABLE properties
    ADD COLUMN IF NOT EXISTS foreigners_allowed BOOLEAN;

CREATE INDEX IF NOT EXISTS idx_properties_foreigners_allowed
    ON properties(foreigners_allowed, updated_at DESC)
    WHERE status = 'active' AND foreigners_allowed IS NOT NULL;
