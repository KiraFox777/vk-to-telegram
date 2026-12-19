-- Durable Telegram management-card metadata for worker-delivered listings.
-- Apply explicitly after 001_initial_team_bot_schema.sql.

CREATE UNIQUE INDEX IF NOT EXISTS uq_listing_drafts_job
    ON listing_drafts(job_id)
    WHERE job_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_listing_drafts_status_updated
    ON listing_drafts(status, updated_at DESC);

