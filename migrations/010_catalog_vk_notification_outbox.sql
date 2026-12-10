-- Durable Telegram owner notifications for catalog VK delivery outcomes.
-- Apply explicitly after migrations 001-009; never run automatically at startup.

CREATE TABLE IF NOT EXISTS catalog_vk_notification_outbox (
    id UUID PRIMARY KEY,
    delivery_id UUID NOT NULL UNIQUE
        REFERENCES catalog_vk_outbox(id) ON DELETE RESTRICT,
    telegram_chat_id TEXT NOT NULL,
    message_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'sending', 'sent', 'error', 'unknown', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    lease_owner TEXT,
    lease_until TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sent_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_catalog_vk_notification_claim
    ON catalog_vk_notification_outbox(available_at, created_at, id)
    WHERE status IN ('pending', 'error');

CREATE INDEX IF NOT EXISTS idx_catalog_vk_notification_expired
    ON catalog_vk_notification_outbox(lease_until)
    WHERE status = 'sending';
