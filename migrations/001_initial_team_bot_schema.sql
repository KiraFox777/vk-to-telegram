-- Initial persistent storage schema for the internal team bot.
-- This migration is additive and is not applied automatically at application startup.

CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    role TEXT NOT NULL CHECK (role IN ('admin', 'moderator', 'user')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    display_name TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS user_identities (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    platform TEXT NOT NULL CHECK (platform IN ('telegram', 'vk')),
    platform_user_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (platform, platform_user_id),
    UNIQUE (user_id, platform)
);

CREATE INDEX IF NOT EXISTS idx_user_identities_user_id
    ON user_identities(user_id);

CREATE TABLE IF NOT EXISTS jobs (
    id UUID PRIMARY KEY,
    user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    source_platform TEXT NOT NULL CHECK (source_platform IN ('telegram', 'vk')),
    sender_platform_user_id TEXT NOT NULL,
    destination_platform TEXT NOT NULL CHECK (destination_platform IN ('telegram', 'vk')),
    destination_peer_id TEXT NOT NULL,
    original_message_id TEXT,
    external_event_key TEXT,
    source_url TEXT NOT NULL,
    source TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'processing', 'sending', 'done', 'error', 'unknown')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    lease_until TIMESTAMPTZ,
    lease_owner TEXT,
    result JSONB,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_jobs_claim
    ON jobs(status, created_at)
    WHERE status = 'pending';

CREATE INDEX IF NOT EXISTS idx_jobs_user_created
    ON jobs(user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_jobs_lease
    ON jobs(lease_until)
    WHERE status = 'processing';

CREATE INDEX IF NOT EXISTS idx_jobs_sending_lease
    ON jobs(lease_until)
    WHERE status = 'sending';

CREATE UNIQUE INDEX IF NOT EXISTS uq_jobs_external_event
    ON jobs(source_platform, external_event_key)
    WHERE external_event_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS incoming_events (
    platform TEXT NOT NULL CHECK (platform IN ('telegram', 'vk')),
    event_key TEXT NOT NULL,
    sender_platform_user_id TEXT,
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    processed_at TIMESTAMPTZ,
    outcome TEXT,
    PRIMARY KEY (platform, event_key)
);

CREATE TABLE IF NOT EXISTS listing_drafts (
    id UUID PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id UUID REFERENCES jobs(id) ON DELETE SET NULL,
    platform TEXT NOT NULL CHECK (platform IN ('telegram', 'vk')),
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_listing_drafts_user
    ON listing_drafts(user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS processed_listings (
    id BIGSERIAL PRIMARY KEY,
    source TEXT NOT NULL,
    listing_key TEXT NOT NULL,
    first_job_id UUID REFERENCES jobs(id) ON DELETE SET NULL,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (source, listing_key)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id BIGSERIAL PRIMARY KEY,
    actor_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    target_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_log_created
    ON audit_log(created_at DESC);
