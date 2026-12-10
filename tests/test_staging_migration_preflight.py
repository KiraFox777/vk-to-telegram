from __future__ import annotations

import importlib.util
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "preflight_staging_migrations_readonly.py"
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


def test_data_changing_migrations_are_explicitly_flagged() -> None:
    assert "DATA UPDATE" in MODULE.DATA_CHANGING_MIGRATIONS["008_property_duplicate_matching.sql"]
    assert "CONSTRAINT CHANGE" in MODULE.DATA_CHANGING_MIGRATIONS["009_catalog_vk_repeat_publications.sql"]


def test_preflight_has_no_migration_runner_call_or_write_statement() -> None:
    source = SCRIPT.read_text(encoding="utf-8").lower()
    assert "database.apply_migrations" not in source
    assert "insert into" not in source
    assert "update " not in source
    assert "delete from" not in source
    assert "set transaction read only" in source
