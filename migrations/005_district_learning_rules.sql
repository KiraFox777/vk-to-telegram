-- Manual district corrections from the Telegram listing editor.
-- Static address and street dictionaries remain authoritative and are never overwritten.
CREATE TABLE IF NOT EXISTS district_learning_rules (
    id BIGSERIAL PRIMARY KEY,
    rule_type TEXT NOT NULL CHECK (rule_type IN ('address', 'street')),
    normalized_key TEXT NOT NULL,
    district TEXT NOT NULL,
    source_address TEXT NOT NULL,
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (rule_type, normalized_key)
);

CREATE INDEX IF NOT EXISTS idx_district_learning_rules_district
    ON district_learning_rules(district);
