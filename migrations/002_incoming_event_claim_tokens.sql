-- Fence incoming webhook claims so a stale worker cannot renew or finish
-- a newer claim for the same Telegram/VK event.
ALTER TABLE incoming_events
    ADD COLUMN IF NOT EXISTS claim_token UUID;

CREATE INDEX IF NOT EXISTS idx_incoming_events_processing_lease
    ON incoming_events(received_at)
    WHERE outcome = 'processing';
