-- FomBot delivery V2 schema (SQLite / Cloudflare D1 compatible).
-- Apply only to a separately provisioned test database after provider approval.
-- Never store VK secrets, access_key, web_view_token, bot tokens or raw credentials.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS callback_events (
    event_row_id TEXT PRIMARY KEY,
    group_id TEXT NOT NULL,
    event_id TEXT,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    received_at INTEGER NOT NULL DEFAULT (unixepoch()),
    processed_at INTEGER,
    processing_result TEXT,
    UNIQUE (group_id, event_id)
);
CREATE INDEX IF NOT EXISTS idx_callback_events_received ON callback_events(received_at);

CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    pipeline TEXT NOT NULL,
    dedupe_key TEXT NOT NULL,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('RECEIVED','PENDING','PROCESSING','COMPLETED','FAILED')),
    attempt_count INTEGER NOT NULL DEFAULT 0,
    available_at INTEGER NOT NULL DEFAULT (unixepoch()),
    lease_owner TEXT,
    lease_until INTEGER,
    last_error_code TEXT,
    last_error TEXT,
    created_at INTEGER NOT NULL DEFAULT (unixepoch()),
    updated_at INTEGER NOT NULL DEFAULT (unixepoch()),
    UNIQUE (pipeline, dedupe_key)
);
CREATE INDEX IF NOT EXISTS idx_jobs_claim ON jobs(status, available_at, created_at);

CREATE TABLE IF NOT EXISTS deliveries (
    delivery_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE RESTRICT,
    destination TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PENDING','SENDING','SENT','FAILED','UNKNOWN')),
    attempt_count INTEGER NOT NULL DEFAULT 0,
    chat_id TEXT,
    message_ids_json TEXT,
    lease_owner TEXT,
    lease_until INTEGER,
    started_at INTEGER,
    sent_at INTEGER,
    last_error_code TEXT,
    last_error TEXT,
    created_at INTEGER NOT NULL DEFAULT (unixepoch()),
    updated_at INTEGER NOT NULL DEFAULT (unixepoch()),
    UNIQUE (job_id, destination)
);
CREATE INDEX IF NOT EXISTS idx_deliveries_claim ON deliveries(status, created_at);
CREATE INDEX IF NOT EXISTS idx_deliveries_job ON deliveries(job_id);

CREATE TABLE IF NOT EXISTS job_attempts (
    attempt_id TEXT PRIMARY KEY,
    job_id TEXT REFERENCES jobs(job_id) ON DELETE RESTRICT,
    delivery_id TEXT REFERENCES deliveries(delivery_id) ON DELETE RESTRICT,
    attempt_number INTEGER NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('STARTED','SENT','FAILED','UNKNOWN')),
    started_at INTEGER NOT NULL DEFAULT (unixepoch()),
    finished_at INTEGER,
    http_status INTEGER,
    telegram_error_code INTEGER,
    retry_after_seconds INTEGER,
    error_class TEXT,
    response_summary_json TEXT,
    UNIQUE (delivery_id, attempt_number)
);
CREATE INDEX IF NOT EXISTS idx_attempts_delivery ON job_attempts(delivery_id, attempt_number);

CREATE TABLE IF NOT EXISTS listing_aliases (
    alias_id TEXT PRIMARY KEY,
    canonical_listing_key TEXT NOT NULL,
    platform TEXT NOT NULL,
    external_id TEXT NOT NULL,
    normalized_url TEXT,
    created_at INTEGER NOT NULL DEFAULT (unixepoch()),
    UNIQUE (platform, external_id)
);
CREATE INDEX IF NOT EXISTS idx_listing_aliases_canonical ON listing_aliases(canonical_listing_key);
