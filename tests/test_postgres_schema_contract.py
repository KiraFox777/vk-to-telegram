"""Static contract checks between PostgreSQL repositories and the initial schema.

These checks do not replace a live PostgreSQL integration test. They catch schema
drift in CI without requiring staging credentials or touching a real database.
"""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = (ROOT / "migrations" / "001_initial_team_bot_schema.sql").read_text(
    encoding="utf-8"
)
def _table_body(table_name):
    marker = f"create table if not exists {table_name.lower()}"
    start = SCHEMA.lower().index(marker)
    opening = SCHEMA.index("(", start)
    closing = SCHEMA.index("\n);", opening)
    return " ".join(SCHEMA[opening + 1 : closing].lower().split())


def _index_definition(index_name):
    marker = f"index if not exists {index_name.lower()}"
    start = SCHEMA.lower().index(marker)
    end = SCHEMA.index(";", start)
    return " ".join(SCHEMA[start:end].lower().split())


def test_jobs_schema_contains_repository_columns_and_statuses():
    jobs = _table_body("jobs")
    required_columns = {
        "id uuid primary key",
        "user_id bigint",
        "source_platform text",
        "sender_platform_user_id text",
        "destination_platform text",
        "destination_peer_id text",
        "external_event_key text",
        "source_url text",
        "status text",
        "attempts integer",
        "lease_until timestamptz",
        "lease_owner text",
        "result jsonb",
        "error text",
        "completed_at timestamptz",
    }
    for column in required_columns:
        assert column in jobs

    for status in ("pending", "processing", "sending", "done", "error", "unknown"):
        assert f"'{status}'" in jobs


def test_duplicate_event_conflict_target_has_matching_partial_unique_index():
    index = _index_definition("uq_jobs_external_event")
    assert "on jobs(source_platform, external_event_key)" in index
    assert "where external_event_key is not null" in index


def test_claim_and_recovery_queries_have_supporting_indexes():
    claim_index = _index_definition("idx_jobs_claim")
    processing_lease_index = _index_definition("idx_jobs_lease")
    sending_lease_index = _index_definition("idx_jobs_sending_lease")

    assert "on jobs(status, created_at)" in claim_index
    assert "where status = 'pending'" in claim_index
    assert "on jobs(lease_until)" in processing_lease_index
    assert "where status = 'processing'" in processing_lease_index
    assert "on jobs(lease_until)" in sending_lease_index
    assert "where status = 'sending'" in sending_lease_index


def test_access_and_audit_schema_support_repository_queries():
    users = _table_body("users")
    identities = _table_body("user_identities")
    audit = _table_body("audit_log")

    assert "role text not null" in users
    assert "is_active boolean not null" in users
    assert "unique (platform, platform_user_id)" in identities
    assert "unique (user_id, platform)" in identities
    assert "actor_user_id bigint" in audit
    assert "target_user_id bigint" in audit
    assert "details jsonb" in audit


def test_incoming_event_claim_token_migration_fences_heartbeat_updates():
    migration = (
        ROOT / "migrations" / "002_incoming_event_claim_tokens.sql"
    ).read_text(encoding="utf-8").lower()

    assert "alter table incoming_events" in migration
    assert "add column if not exists claim_token uuid" in migration
    assert "idx_incoming_events_processing_lease" in migration
    assert "where outcome = 'processing'" in migration



def test_migration_versions_are_unique_and_catalog_migrations_are_ordered():
    migrations = sorted((ROOT / "migrations").glob("[0-9][0-9][0-9]_*.sql"))
    versions = [path.name[:3] for path in migrations]
    assert len(versions) == len(set(versions))
    assert [path.name for path in migrations] == [
        "001_initial_team_bot_schema.sql",
        "002_incoming_event_claim_tokens.sql",
        "003_listing_draft_job_index.sql",
        "004_property_catalog.sql",
        "005_district_learning_rules.sql",
        "006_property_foreigners_allowed.sql",
        "007_catalog_vk_outbox.sql",
        "008_property_duplicate_matching.sql",
        "009_catalog_vk_repeat_publications.sql",
        "010_catalog_vk_notification_outbox.sql",
        "011_media_ingestion.sql",
    ]


def test_property_catalog_schema_keeps_media_as_external_storage_metadata():
    migration = (
        ROOT / "migrations" / "004_property_catalog.sql"
    ).read_text(encoding="utf-8").lower()
    for table in ("properties", "source_listings", "property_media", "property_events"):
        assert f"create table if not exists {table}" in migration
    assert "unique (platform, normalized_url)" in migration
    assert "normalized_address text" in migration
    assert "storage_provider text not null" in migration
    assert "storage_key text not null" in migration
    assert "checksum_sha256 text not null" in migration
    assert "base64" not in migration
    assert "bytea" not in migration



def test_readonly_staging_audit_covers_property_catalog_and_new_indexes():
    import ast

    audit_path = ROOT / "scripts" / "check_staging_schema_readonly.py"
    audit_source = audit_path.read_text(encoding="utf-8")
    tree = ast.parse(audit_source)
    constants = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in {
                "EXPECTED_COLUMNS", "EXPECTED_INDEXES", "EXPECTED_CONSTRAINTS",
            }:
                constants[target.id] = ast.literal_eval(node.value)

    assert {"properties", "source_listings", "property_media", "property_events"} <= set(
        constants["EXPECTED_COLUMNS"]
    )
    assert "district_learning_rules" in constants["EXPECTED_COLUMNS"]
    assert "catalog_vk_outbox" in constants["EXPECTED_COLUMNS"]
    assert {"media_assets", "media_sync_jobs"} <= set(constants["EXPECTED_COLUMNS"])
    assert "catalog_vk_notification_outbox" in constants["EXPECTED_COLUMNS"]
    assert {
        "uq_listing_drafts_job",
        "idx_listing_drafts_status_updated",
        "idx_properties_status_updated",
        "idx_properties_normalized_address",
        "idx_properties_foreigners_allowed",
        "idx_source_listings_property",
        "idx_source_listings_vk_status",
        "idx_property_media_order",
        "idx_property_events_property",
        "idx_district_learning_rules_district",
        "idx_catalog_vk_outbox_claim", "idx_catalog_vk_outbox_retry",
        "idx_catalog_vk_outbox_expired_lease",
        "idx_media_assets_property", "idx_media_assets_source_draft", "idx_media_assets_listing",
        "idx_media_assets_status", "idx_media_sync_jobs_claim",
        "idx_media_sync_jobs_expired_lease", "idx_media_sync_jobs_asset",
        "idx_catalog_vk_outbox_source_created",
        "uq_catalog_vk_outbox_source_active",
        "idx_catalog_vk_notification_claim", "idx_catalog_vk_notification_expired",
    } <= constants["EXPECTED_INDEXES"]
    assert {
        "district_learning_rules_pkey",
        "district_learning_rules_created_by_fkey",
        "source_listings_pkey",
        "property_media_pkey",
        "property_events_pkey",
        "source_listings_platform_normalized_url_key",
        "catalog_vk_outbox_pkey",
        "catalog_vk_outbox_status_check", "catalog_vk_outbox_attempts_check",
        "catalog_vk_notification_outbox_pkey",
        "catalog_vk_notification_outbox_delivery_id_key",
        "catalog_vk_notification_outbox_delivery_id_fkey",
        "catalog_vk_notification_outbox_status_check",
        "catalog_vk_notification_outbox_attempts_check",
    } <= constants["EXPECTED_CONSTRAINTS"]


def test_district_learning_migration_keeps_curated_rules_separate():
    migration = (
        ROOT / "migrations" / "005_district_learning_rules.sql"
    ).read_text(encoding="utf-8").lower()
    assert "create table if not exists district_learning_rules" in migration
    assert "rule_type text not null" in migration
    assert "normalized_key text not null" in migration
    assert "district text not null" in migration
    assert "unique (rule_type, normalized_key)" in migration
    assert "references users(id) on delete set null" in migration
    assert "source_address" not in migration


def test_foreigners_eligibility_migration_adds_searchable_boolean_column():
    migration = (
        ROOT / "migrations" / "006_property_foreigners_allowed.sql"
    ).read_text(encoding="utf-8").lower()
    assert "add column if not exists foreigners_allowed boolean" in migration
    assert "idx_properties_foreigners_allowed" in migration
    assert "where status = 'active' and foreigners_allowed is not null" in migration


def test_catalog_vk_outbox_migration_has_durable_lease_and_recovery_states():
    migration = (
        ROOT / "migrations" / "007_catalog_vk_outbox.sql"
    ).read_text(encoding="utf-8").lower()
    assert "create table if not exists catalog_vk_outbox" in migration
    assert "source_listing_id uuid not null unique" in migration
    assert "lease_owner text" in migration
    assert "lease_until timestamptz" in migration
    assert "'processing'" in migration
    assert "'sending'" in migration
    assert "'partial'" in migration
    assert "'unknown'" in migration
    assert "references source_listings(id) on delete cascade" in migration
    assert "idx_catalog_vk_outbox_claim" in migration
    assert "idx_catalog_vk_outbox_retry" in migration
    assert "idx_catalog_vk_outbox_expired_lease" in migration



def test_media_ingestion_schema_has_durable_assets_jobs_and_no_binary_columns():
    migration = (
        ROOT / "migrations" / "011_media_ingestion.sql"
    ).read_text(encoding="utf-8").lower()
    for table in ("media_assets", "media_sync_jobs"):
        assert f"create table if not exists {table}" in migration
    for fragment in (
        "source_ref_key text not null",
        "source_reference jsonb not null",
        "local_spool_ref text",
        "sort_order integer not null",
        "checksum_sha256 text",
        "storage_provider text",
        "storage_key text",
        "lease_owner text",
        "lease_until timestamptz",
    ):
        assert fragment in migration
    for state in (
        "source_pending", "upload_pending", "uploading", "verify_pending",
        "ready", "retry_wait", "failed_permanent", "source_unavailable",
        "pending", "leased", "succeeded", "dead_letter",
    ):
        assert f"'{state}'" in migration
    assert "bytea" not in migration
    assert "large object" not in migration
    assert "idx_media_sync_jobs_claim" in migration
    assert "idx_media_sync_jobs_expired_lease" in migration
    assert "idx_media_assets_source_draft" in migration



def test_catalog_vk_notification_outbox_schema_is_durable_and_lease_fenced():
    migration = (
        ROOT / "migrations" / "010_catalog_vk_notification_outbox.sql"
    ).read_text(encoding="utf-8").lower()
    assert "create table if not exists catalog_vk_notification_outbox" in migration
    assert "delivery_id uuid not null unique" in migration
    assert "references catalog_vk_outbox(id) on delete restrict" in migration
    assert "status in ('pending', 'sending', 'sent', 'error', 'unknown', 'failed')" in migration
    assert "attempts integer not null default 0" in migration
    assert "idx_catalog_vk_notification_claim" in migration
    assert "idx_catalog_vk_notification_expired" in migration

def test_catalog_vk_notification_outbox_prevents_cascading_parent_deletion():
    migration = (
        ROOT / "migrations" / "010_catalog_vk_notification_outbox.sql"
    ).read_text(encoding="utf-8").lower()
    assert "references catalog_vk_outbox(id) on delete restrict" in migration
    assert "on delete cascade" not in migration
    assert "delivery_id uuid not null unique" in migration

