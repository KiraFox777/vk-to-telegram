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


def test_migration_009_conflict_query_excludes_null_source_ids() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    query_start = source.index("SELECT count(*) FROM (")
    query_end = source.index(") AS duplicate_active_sources", query_start)
    query = source[query_start:query_end]
    assert "source_listing_id IS NOT NULL" in query
    assert "status IN ('pending', 'processing', 'sending', 'unknown')" in query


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
    assert source.index("information_schema.columns") < source.index("IMPACT migration_008_candidate_rows")
    assert 'columns_ready.get("008_property_duplicate_matching.sql", False)' in source
    assert 'columns_ready.get("009_catalog_vk_repeat_publications.sql", False)' in source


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
    query_end = source.index("if not cursor.fetchone()[0]:", query_start)
    query = source[query_start:query_end]
    assert "HAVING count(*) = 1" in query
    assert "bool_or(kcu.column_name = 'id')" in query
    assert "AND kcu.column_name = 'id'" not in query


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
