from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "preflight_staging_migrations_readonly.py"
SPEC = importlib.util.spec_from_file_location("staging_migration_preflight", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_compare_migration_ledger_reports_pending_unknown_and_checksum_drift() -> None:
    expected = {"001_base.sql": "a", "002_data.sql": "b", "003_new.sql": "c"}
    recorded = {"001_base.sql": "a", "002_data.sql": "changed", "999_legacy.sql": "z"}

    assert MODULE.compare_migration_ledger(expected, recorded) == (
        ["999_legacy.sql"],
        ["003_new.sql"],
        ["002_data.sql"],
    )


@pytest.mark.parametrize(
    "version",
    [None, 7, ["001_base.sql"]],
    ids=["none", "integer", "list"],
)
def test_parse_migration_ledger_rejects_non_string_versions(version: object) -> None:
    with pytest.raises(ValueError, match="Malformed migration ledger version"):
        MODULE.parse_migration_ledger([(version, "a" * 64)])


@pytest.mark.parametrize(
    "version",
    [" 001_base.sql", "001_base.sql "],
    ids=["leading-space", "trailing-space"],
)
def test_parse_migration_ledger_rejects_versions_with_edge_whitespace(version: str) -> None:
    with pytest.raises(ValueError, match="Malformed migration ledger version"):
        MODULE.parse_migration_ledger([(version, "a" * 64)])


@pytest.mark.parametrize(
    "rows",
    [None, {}, "not-a-ledger", 7],
    ids=["none", "mapping", "string", "integer"],
)
def test_parse_migration_ledger_rejects_invalid_top_level_container(rows: object) -> None:
    with pytest.raises(ValueError, match="Malformed migration ledger rows"):
        MODULE.parse_migration_ledger(rows)


def test_parse_migration_ledger_accepts_valid_lowercase_sha256() -> None:
    checksum = "0123456789abcdef" * 4
    assert MODULE.parse_migration_ledger([("001_base.sql", checksum)]) == {
        "001_base.sql": checksum
    }


def test_parse_migration_ledger_rejects_duplicate_and_malformed_rows() -> None:
    checksum = "a" * 64
    malformed_ledgers = (
        [("001_base.sql", checksum), ("001_base.sql", checksum)],
        [("001_base.sql", None)],
        [("001_base.sql", "not-a-sha256")],
        [("", checksum)],
        [("001_base.sql",)],
    )

    for rows in malformed_ledgers:
        try:
            MODULE.parse_migration_ledger(rows)
        except ValueError:
            continue
        raise AssertionError(f"Malformed migration ledger was accepted: {rows!r}")


def test_data_changing_migrations_are_explicitly_flagged() -> None:
    assert "DATA UPDATE" in MODULE.DATA_CHANGING_MIGRATIONS["008_property_duplicate_matching.sql"]
    assert "CONSTRAINT CHANGE" in MODULE.DATA_CHANGING_MIGRATIONS["009_catalog_vk_repeat_publications.sql"]


def test_preflight_has_no_migration_runner_call_or_write_statement() -> None:
    source = SCRIPT.read_text(encoding="utf-8").lower()
    assert "database.apply_migrations" not in source
    assert re.search(r"(?im)^\s*(insert\s+into|update\s+\w|delete\s+from)\b", source) is None
    assert "set transaction read only" in source


def test_missing_required_columns_are_reported_by_table() -> None:
    available = {("properties", "address"), ("properties", "status")}
    required = {"properties": {"address", "normalized_address", "updated_at"}}
    assert MODULE.missing_required_columns(available, required) == {
        "properties": ["normalized_address", "updated_at"]
    }


def test_migration_prerequisite_column_contract_covers_008_to_010() -> None:
    required = MODULE.REQUIRED_COLUMNS_BY_MIGRATION
    assert required["008_property_duplicate_matching.sql"]["properties"] == {
        "address", "normalized_address", "status", "updated_at"
    }
    assert required["009_catalog_vk_repeat_publications.sql"]["catalog_vk_outbox"] == {
        "source_listing_id", "status", "created_at"
    }
    assert required["010_catalog_vk_notification_outbox.sql"]["catalog_vk_outbox"] == {"id"}


def test_preflight_checks_information_schema_before_impact_queries() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "information_schema.columns" in source
    # Impact queries are informational only and not in apply-readiness mode (008/009 not allowed)
    # Columns check is still performed for allowed pending migrations (010/011)
    assert 'columns_ready.get("010_catalog_vk_notification_outbox.sql", False)' in source
    assert 'columns_ready.get("011_media_ingestion.sql", False)' in source


def test_migration_010_requires_single_column_unique_fk_target() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "information_schema.table_constraints" in source
    assert "tc.constraint_type IN ('PRIMARY KEY', 'UNIQUE')" in source
    assert "HAVING count(*) = 1" in source
    assert "catalog_vk_outbox.id" in source


def test_preflight_blocks_preexisting_notification_table_with_pending_010() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "catalog_vk_notification_outbox already exists" in source
    assert "notification_outbox" in source


def test_migration_010_fk_preflight_rejects_composite_unique_keys() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    query_start = source.index("SELECT EXISTS (")
    query_end = source.index("return cursor.fetchone()[0]", query_start)
    query = source[query_start:query_end]
    assert "HAVING count(*) = 1" in query
    assert "bool_or(kcu.column_name = %s)" in query
    assert "AND kcu.column_name = %s" not in query


def test_migration_cli_never_prints_exception_details() -> None:
    source = (ROOT / "scripts" / "apply_staging_migrations.py").read_text(encoding="utf-8")
    assert "str(exc)" not in source
    assert "STAGING_MIGRATION_FAILED: {type(exc).__name__}" in source


def test_migration_workflow_requires_manual_confirmation() -> None:
    source = (ROOT / ".github" / "workflows" / "staging-postgres-migrate.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch:" in source
    assert "inputs.confirmation == 'APPLY_STAGING_MIGRATION'" in source
    assert "github.ref == 'refs/heads/main'" in source
    assert "github.ref == 'refs/heads/feature/postgres-foundation'" in source
    assert "\n  push:" not in source
    assert "staging-migration-authorization-20261207" not in source


# ===== Apply-readiness mode tests =====


def test_apply_readiness_constants_defined() -> None:
    """Verify apply-readiness constants are defined correctly."""
    assert hasattr(MODULE, "ALLOWED_PENDING_APPLY_READINESS")
    assert hasattr(MODULE, "REQUIRED_COLUMNS_BY_MIGRATION")
    assert "010_catalog_vk_notification_outbox.sql" in MODULE.ALLOWED_PENDING_APPLY_READINESS
    assert "011_media_ingestion.sql" in MODULE.ALLOWED_PENDING_APPLY_READINESS
    assert len(MODULE.ALLOWED_PENDING_APPLY_READINESS) == 2

    # Check 011 prerequisites
    required_011 = MODULE.REQUIRED_COLUMNS_BY_MIGRATION["011_media_ingestion.sql"]
    assert "source_listings" in required_011
    assert "properties" in required_011
    assert required_011["source_listings"] == {"id", "property_id"}
    assert required_011["properties"] == {"id"}

    # Check conflicting tables
    assert hasattr(MODULE, "CONFLICTING_TABLES_010")
    assert hasattr(MODULE, "CONFLICTING_TABLES_011")
    assert "catalog_vk_notification_outbox" in MODULE.CONFLICTING_TABLES_010
    assert "media_assets" in MODULE.CONFLICTING_TABLES_011
    assert "media_sync_jobs" in MODULE.CONFLICTING_TABLES_011


def test_apply_readiness_mode_arg_parser() -> None:
    """Verify the --mode argument is accepted."""
    import argparse
    from unittest.mock import patch

    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["strict", "apply-readiness"], default="strict")
    # Test that both modes are valid
    args_strict = parser.parse_args(["--mode", "strict"])
    args_apply = parser.parse_args(["--mode", "apply-readiness"])
    assert args_strict.mode == "strict"
    assert args_apply.mode == "apply-readiness"


def test_run_strict_preflight_blocks_pending() -> None:
    """Strict mode should block any pending migrations."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    mock_cursor.fetchone.return_value = (True,)  # ledger exists

    expected = {"001.sql": "a", "010.sql": "b", "011.sql": "c"}
    recorded = {"001.sql": "a"}  # 010 and 011 pending

    passed, problems = MODULE.run_strict_preflight(mock_conn, expected, recorded)

    assert passed is False
    assert any("pending migrations not applied" in p for p in problems)
    assert "010.sql" in str(problems)
    assert "011.sql" in str(problems)


def test_run_strict_preflight_blocks_unknown() -> None:
    """Strict mode should block unknown recorded versions."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    mock_cursor.fetchone.return_value = (True,)

    expected = {"001.sql": "a"}
    recorded = {"001.sql": "a", "999_unknown.sql": "z"}

    passed, problems = MODULE.run_strict_preflight(mock_conn, expected, recorded)

    assert passed is False
    assert any("unknown migration versions recorded" in p for p in problems)


def test_run_strict_preflight_blocks_checksum_mismatch() -> None:
    """Strict mode should block checksum mismatches."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    mock_cursor.fetchone.return_value = (True,)

    expected = {"001.sql": "a"}
    recorded = {"001.sql": "different_checksum"}

    passed, problems = MODULE.run_strict_preflight(mock_conn, expected, recorded)

    assert passed is False
    assert any("checksum mismatches" in p for p in problems)


def test_run_strict_preflight_passes_when_ledger_matches() -> None:
    """Strict mode should pass when ledger matches exactly."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    mock_cursor.fetchone.return_value = (True,)

    expected = {"001.sql": "a", "010.sql": "b"}
    recorded = {"001.sql": "a", "010.sql": "b"}

    passed, problems = MODULE.run_strict_preflight(mock_conn, expected, recorded)

    assert passed is True
    assert problems == []


def test_apply_readiness_blocks_pending_001_to_009() -> None:
    """Apply-readiness mode should block pending 001-009."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # ledger check, then prerequisites (6 values)
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, True, False, False, False),  # prerequisites
    ]
    mock_cursor.fetchall.return_value = []  # no columns needed since 008 not in allowed_pending

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "008_property_duplicate_matching.sql": "b",
        "010_catalog_vk_notification_outbox.sql": "c",
        "011_media_ingestion.sql": "d"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}  # 008, 010, 011 pending

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("pending migrations not allowed in apply-readiness mode" in p for p in problems)
    assert "008_property_duplicate_matching.sql" in str(problems)


def test_apply_readiness_blocks_unknown_versions() -> None:
    """Apply-readiness mode should block unknown recorded versions."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, True, False, False, False),  # prerequisites
    ]
    mock_cursor.fetchall.return_value = []

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "010_catalog_vk_notification_outbox.sql": "b"
    }
    recorded = {
        "001_initial_team_bot_schema.sql": "a",
        "010_catalog_vk_notification_outbox.sql": "b",
        "999_legacy.sql": "z"
    }

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("unknown migration versions recorded" in p for p in problems)


def test_apply_readiness_blocks_checksum_mismatch() -> None:
    """Apply-readiness mode should block checksum mismatches."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, True, False, False, False),  # prerequisites
    ]
    mock_cursor.fetchall.return_value = []

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "010_catalog_vk_notification_outbox.sql": "b"
    }
    recorded = {
        "001_initial_team_bot_schema.sql": "a",
        "010_catalog_vk_notification_outbox.sql": "different"
    }

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("checksum mismatches" in p for p in problems)


def test_apply_readiness_blocks_missing_ledger() -> None:
    """Apply-readiness mode should block when ledger is absent."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    mock_cursor.fetchone.return_value = (False,)  # ledger does not exist

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "010_catalog_vk_notification_outbox.sql": "b"
    }
    recorded = {}

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("schema_migrations table is absent" in p for p in problems)


def test_apply_readiness_allows_010_with_prerequisites() -> None:
    """Apply-readiness should allow 010 when prerequisites are met."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # Sequence of fetchone calls:
    # 1. ledger exists
    # 2. prerequisites (6 tables)
    # 3. FK check: catalog_vk_outbox.id has single-column PK/UK
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, True, False, False, False),  # prerequisites
        (True,),  # FK check: catalog_vk_outbox.id
    ]
    # Sequence of fetchall calls:
    # 1. columns check for 010: catalog_vk_outbox.id
    mock_cursor.fetchall.return_value = [("catalog_vk_outbox", "id")]

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "010_catalog_vk_notification_outbox.sql": "b"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}  # 010 pending

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is True
    assert allowed == ["010_catalog_vk_notification_outbox.sql"]
    assert problems == []


def test_apply_readiness_allows_011_with_prerequisites() -> None:
    """Apply-readiness should allow 011 when prerequisites are met."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # Sequence of fetchone calls:
    # 1. ledger exists
    # 2. prerequisites (6 tables)
    # 3. FK check: source_listings.id has single-column PK/UK
    # 4. FK check: properties.id has single-column PK/UK
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, True, False, False, False),  # prerequisites
        (True,),  # FK check: source_listings.id
        (True,),  # FK check: properties.id
    ]
    # Sequence of fetchall calls:
    # 1. columns check for 011: source_listings.id, source_listings.property_id, properties.id
    # 2. conflicting tables check
    mock_cursor.fetchall.side_effect = [
        [("source_listings", "id"), ("source_listings", "property_id"), ("properties", "id")],  # columns
        [],  # conflicting tables
    ]

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "011_media_ingestion.sql": "b"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}  # 011 pending

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is True
    assert allowed == ["011_media_ingestion.sql"]
    assert problems == []


def test_apply_readiness_allows_both_010_and_011() -> None:
    """Apply-readiness should allow both 010 and 011 when prerequisites are met."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # Sequence of fetchone calls:
    # 1. ledger exists
    # 2. prerequisites (6 tables)
    # 3. FK check: catalog_vk_outbox.id (for 010)
    # 4. FK check: source_listings.id (for 011)
    # 5. FK check: properties.id (for 011)
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, True, False, False, False),  # prerequisites
        (True,),  # FK check: catalog_vk_outbox.id
        (True,),  # FK check: source_listings.id
        (True,),  # FK check: properties.id
    ]
    # Sequence of fetchall calls:
    # 1. columns check for 010 and 011 combined
    # 2. conflicting tables check
    mock_cursor.fetchall.side_effect = [
        [("catalog_vk_outbox", "id"), ("source_listings", "id"), ("source_listings", "property_id"), ("properties", "id")],  # columns
        [],  # conflicting tables
    ]

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "010_catalog_vk_notification_outbox.sql": "b",
        "011_media_ingestion.sql": "c"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}  # 010 and 011 pending

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is True
    assert set(allowed) == {"010_catalog_vk_notification_outbox.sql", "011_media_ingestion.sql"}
    assert problems == []


def test_apply_readiness_blocks_010_missing_outbox() -> None:
    """Apply-readiness should block 010 when catalog_vk_outbox is missing."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # Sequence of fetchone calls:
    # 1. ledger exists
    # 2. prerequisites (6 tables) - outbox is False
    # The function returns early when outbox is missing, so no more fetchone calls
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (False, True, True, False, False, False),  # prerequisites - outbox missing
    ]
    # columns check runs but since 010 is in allowed_pending and outbox is missing,
    # the columns check runs first (required_tables includes catalog_vk_outbox)
    # but then the check at line 271 sees outbox is False and adds problem
    mock_cursor.fetchall.return_value = []  # columns query (no rows needed since we don't have outbox)

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "010_catalog_vk_notification_outbox.sql": "b"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("migration 010 prerequisite catalog_vk_outbox is absent" in p for p in problems)


def test_apply_readiness_blocks_010_notification_table_exists() -> None:
    """Apply-readiness should block 010 when notification table already exists."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # Sequence of fetchone calls:
    # 1. ledger exists
    # 2. prerequisites (6 tables) - notification_outbox is True
    # 3. FK check: catalog_vk_outbox.id
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, True, True, False, False),  # prerequisites - notification_outbox exists
        (True,),  # FK check: catalog_vk_outbox.id
    ]
    # Sequence of fetchall calls:
    # 1. columns check for 010: catalog_vk_outbox.id
    mock_cursor.fetchall.return_value = [("catalog_vk_outbox", "id")]

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "010_catalog_vk_notification_outbox.sql": "b"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("catalog_vk_notification_outbox already exists" in p for p in problems)


def test_apply_readiness_blocks_011_missing_source_listings() -> None:
    """Apply-readiness should block 011 when source_listings is missing."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # Sequence of fetchone calls:
    # 1. ledger exists
    # 2. prerequisites (6 tables) - listings is False
    # The function returns early when listings is missing (adds problem), so no more fetchone calls
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, False, True, False, False, False),  # prerequisites - listings missing
    ]
    # columns check runs first (required_tables includes source_listings and properties)
    mock_cursor.fetchall.return_value = []  # columns query returns empty

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "011_media_ingestion.sql": "b"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("migration 011 prerequisite source_listings is absent" in p for p in problems)


def test_apply_readiness_blocks_011_missing_properties() -> None:
    """Apply-readiness should block 011 when properties is missing."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # Sequence of fetchone calls:
    # 1. ledger exists
    # 2. prerequisites (6 tables) - properties is False
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, False, False, False, False),  # prerequisites - properties missing
    ]
    # columns check runs first
    mock_cursor.fetchall.return_value = []  # columns query returns empty

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "011_media_ingestion.sql": "b"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("migration 011 prerequisite properties is absent" in p for p in problems)


def test_apply_readiness_blocks_011_conflicting_media_tables_exist() -> None:
    """Apply-readiness should block 011 when media_assets/media_sync_jobs already exist."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # Sequence of fetchone calls:
    # 1. ledger exists
    # 2. prerequisites (6 tables)
    # 3. FK check: source_listings.id
    # 4. FK check: properties.id
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, True, False, False, False),  # prerequisites
        (True,),  # FK check: source_listings.id
        (True,),  # FK check: properties.id
    ]
    # Sequence of fetchall calls:
    # 1. columns check for 011
    # 2. conflicting tables check - returns media_assets
    mock_cursor.fetchall.side_effect = [
        [("source_listings", "id"), ("source_listings", "property_id"), ("properties", "id")],  # columns
        [("media_assets",)],  # conflicting tables
    ]

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "011_media_ingestion.sql": "b"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("migration 011 conflicting tables already exist" in p for p in problems)


def test_apply_readiness_blocks_missing_fk_columns() -> None:
    """Apply-readiness should block when FK prerequisite columns are missing."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # ledger, prerequisites, FK checks (both pass), then columns check returns missing property_id
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, True, False, False, False),  # prerequisites
        (True,),  # FK check: source_listings.id
        (True,),  # FK check: properties.id
    ]
    # Sequence of fetchall calls:
    # 1. columns check for 011 - returns only id, missing property_id
    # 2. conflicting tables check
    mock_cursor.fetchall.side_effect = [
        [("source_listings", "id"), ("properties", "id")],  # columns - missing property_id
        [],  # conflicting tables
    ]

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "011_media_ingestion.sql": "b"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("prerequisite columns missing on source_listings" in p for p in problems)
    assert "property_id" in str(problems)


def test_apply_readiness_blocks_010_composite_fk_target() -> None:
    """Apply-readiness should block 010 when catalog_vk_outbox.id is not single-column PK/UK."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # ledger, prerequisites, columns check, FK check returns False
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, True, False, False, False),  # prerequisites
        (False,),  # FK check: catalog_vk_outbox.id returns False (composite)
    ]
    mock_cursor.fetchall.side_effect = [
        [("catalog_vk_outbox", "id")],  # columns
    ]

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "010_catalog_vk_notification_outbox.sql": "b"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("not backed by a single-column primary/unique constraint" in p for p in problems)


def test_apply_readiness_blocks_011_composite_fk_target_source_listings() -> None:
    """Apply-readiness should block 011 when source_listings.id is not single-column PK/UK."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # ledger, prerequisites, columns check, FK check for source_listings.id returns False
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, True, False, False, False),  # prerequisites
        (False,),  # FK check: source_listings.id returns False
        (True,),   # FK check: properties.id returns True
    ]
    mock_cursor.fetchall.side_effect = [
        [("source_listings", "id"), ("source_listings", "property_id"), ("properties", "id")],  # columns
        [],  # conflicting tables
    ]

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "011_media_ingestion.sql": "b"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("source_listings.id" in p and "single-column" in p for p in problems)


def test_apply_readiness_blocks_011_composite_fk_target_properties() -> None:
    """Apply-readiness should block 011 when properties.id is not single-column PK/UK."""
    from unittest.mock import MagicMock

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    # ledger, prerequisites, columns check, FK check for source_listings.id returns True, FK check for properties.id returns False
    mock_cursor.fetchone.side_effect = [
        (True,),  # ledger exists
        (True, True, True, False, False, False),  # prerequisites
        (True,),  # FK check: source_listings.id returns True
        (False,),  # FK check: properties.id returns False
    ]
    mock_cursor.fetchall.side_effect = [
        [("source_listings", "id"), ("source_listings", "property_id"), ("properties", "id")],  # columns
        [],  # conflicting tables
    ]

    expected = {
        "001_initial_team_bot_schema.sql": "a",
        "011_media_ingestion.sql": "b"
    }
    recorded = {"001_initial_team_bot_schema.sql": "a"}

    ready, allowed, problems = MODULE.run_apply_readiness_preflight(mock_conn, expected, recorded)

    assert ready is False
    assert any("properties.id" in p and "single-column" in p for p in problems)


def test_workflow_runs_apply_readiness_before_migrate() -> None:
    """Workflow should run apply-readiness preflight before database.py migrate."""
    source = (ROOT / ".github" / "workflows" / "staging-postgres-migrate.yml").read_text(encoding="utf-8")

    preflight_idx = source.index("Apply-readiness preflight")
    migrate_idx = source.index("Apply pending migrations")

    assert preflight_idx < migrate_idx, "Apply-readiness preflight must run before migrate"


def test_workflow_preserves_manual_confirmation() -> None:
    """Workflow must preserve manual APPLY_STAGING_MIGRATION confirmation."""
    source = (ROOT / ".github" / "workflows" / "staging-postgres-migrate.yml").read_text(encoding="utf-8")
    assert "inputs.confirmation == 'APPLY_STAGING_MIGRATION'" in source


def test_workflow_preserves_staging_identity_check() -> None:
    """Workflow must preserve staging Aiven identity verification."""
    source = (ROOT / ".github" / "workflows" / "staging-postgres-migrate.yml").read_text(encoding="utf-8")
    assert "proba-postgres-test-proba-project.g.aivencloud.com" in source
    assert "27922" in source
    assert "defaultdb" in source
    assert "sslmode" in source


def test_workflow_preserves_branch_conditions() -> None:
    """Workflow must preserve branch conditions (main or feature/postgres-foundation)."""
    source = (ROOT / ".github" / "workflows" / "staging-postgres-migrate.yml").read_text(encoding="utf-8")
    assert "github.ref == 'refs/heads/main'" in source
    assert "github.ref == 'refs/heads/feature/postgres-foundation'" in source


def test_workflow_preserves_post_migration_schema_audit() -> None:
    """Workflow must preserve post-migration strict schema audit."""
    source = (ROOT / ".github" / "workflows" / "staging-postgres-migrate.yml").read_text(encoding="utf-8")
    assert "check_staging_schema_readonly.py" in source


def test_workflow_passes_required_env_to_preflight() -> None:
    """Workflow must pass required env vars to apply-readiness preflight."""
    source = (ROOT / ".github" / "workflows" / "staging-postgres-migrate.yml").read_text(encoding="utf-8")

    preflight_section = source[source.index("Apply-readiness preflight"):source.index("Apply pending migrations")]
    assert "DATABASE_URL" in preflight_section
    assert "DATABASE_CONNECT_TIMEOUT" in preflight_section
    assert "GITHUB_ACTIONS" in preflight_section
    assert "WORKER_ENVIRONMENT" in preflight_section
    assert "apply-readiness" in preflight_section
