"""Offline coverage for the recorded 010/011 table contract before staging apply."""
import hashlib
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from scripts.check_staging_schema_readonly import EXPECTED_COLUMNS
from scripts.preflight_staging_migrations_readonly import run_apply_readiness_preflight


LEDGER = {
    path.name: hashlib.sha256(path.read_bytes()).hexdigest()
    for path in sorted((Path(__file__).resolve().parents[1] / "migrations").glob("*.sql"))
}
NOTICE = "catalog_vk_notification_outbox"
TARGETS = (NOTICE, "media_assets", "media_sync_jobs")


def check(*, missing=(), drift=None, through=11):
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    recorded = {key: value for key, value in LEDGER.items() if int(key[:3]) <= through}
    tables = set({9: (), 10: (NOTICE,), 11: TARGETS}[through]) - set(missing)
    rows = [
        (table, column, kind, nullable)
        for table in sorted(tables)
        for column, (kind, nullable) in EXPECTED_COLUMNS[table].items()
    ]
    if drift == "hidden":
        rows = [row for row in rows if row[0] != "media_assets"]
    elif drift == "extra":
        rows.append(("media_assets", "unexpected", "text", "YES"))
    elif drift:
        target = next(row for row in rows if row[:2] == ("media_assets", "id"))
        rows.remove(target)
        if drift == "type":
            rows.append(("media_assets", "id", "text", "NO"))
        if drift == "nullable":
            rows.append(("media_assets", "id", "uuid", "YES"))
    cursor.fetchone.side_effect = [
        (True,), (True, True, True, *(t in tables for t in TARGETS)),
        (True,), (True,), (True,),
    ]

    def fetchall():
        sql = cursor.execute.call_args.args[0]
        if "data_type" in sql:
            assert "BASE TABLE" in sql and "public" in sql
            return rows
        if "information_schema.columns" in sql:
            return [
                ("catalog_vk_outbox", "id"), ("source_listings", "id"),
                ("source_listings", "property_id"), ("properties", "id"),
            ]
        return []  # No existing media tables when 011 is pending.

    cursor.fetchall.side_effect = fetchall
    result = run_apply_readiness_preflight(conn, LEDGER, recorded)
    assert cursor.execute.call_args_list[0].args[0] == "SET TRANSACTION READ ONLY"
    return result


@pytest.mark.parametrize("missing", [TARGETS, *((t,) for t in TARGETS)])
def test_recorded_migrations_require_their_tables(missing):
    ready, pending, problems = check(missing=missing)
    assert not ready and pending == []
    for table in missing:
        assert any(table in problem for problem in problems)


@pytest.mark.parametrize("drift", ["missing", "type", "nullable"])
def test_recorded_table_requires_matching_columns(drift):
    ready, _, problems = check(drift=drift)
    assert not ready
    assert any("media_assets.id" in problem for problem in problems)


def test_full_ledger_with_matching_tables_is_repeatable():
    assert check() == check() == (True, [], [])


@pytest.mark.parametrize("drift", ["hidden", "extra"])
def test_missing_visibility_and_unexpected_columns_block_apply(drift):
    ready, _, problems = check(drift=drift)
    assert not ready
    assert any("media_assets" in problem for problem in problems)


def test_apply_from_009_does_not_require_pending_targets():
    assert check(through=9) == (
        True, ["010_catalog_vk_notification_outbox.sql", "011_media_ingestion.sql"], [],
    )


def test_apply_from_010_validates_only_already_recorded_targets():
    assert check(through=10) == (True, ["011_media_ingestion.sql"], [])
    ready, _, problems = check(missing=[NOTICE], through=10)
    assert not ready
    assert any(NOTICE in problem for problem in problems)
