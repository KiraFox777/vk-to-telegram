import runpy
from pathlib import Path


AUDIT = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/check_staging_schema_readonly.py"))


def row(name, definition, table="media_assets", validated=True):
    return (name, "c", validated, definition, [], None, None, " ", table)


def test_postgres18_generated_names_keep_definitions_and_validation():
    checksum = row("media_assets_checksum_sha256_check", "CHECK checksum_sha256")
    ready = row("media_assets_check", "CHECK ready")
    canonical = AUDIT["canonical_constraint_rows"]([checksum, ready])
    assert [r[0] for r in canonical] == ["media_assets_check", "media_assets_check1"]
    assert canonical[0][1:] == checksum[1:8]
    assert canonical[1][1:] == ready[1:8]
    assert all(len(r) == 8 for r in canonical)


def test_legacy_or_other_table_names_are_preserved():
    rows = [row("media_assets_check", "CHECK checksum"),
            row("media_assets_check1", "CHECK ready"),
            row("media_assets_checksum_sha256_check", "CHECK checksum", table="other")]
    assert AUDIT["canonical_constraint_rows"](rows) == [r[:8] for r in rows]


def test_missing_or_unvalidated_checks_are_not_fabricated():
    checksum = row("media_assets_checksum_sha256_check", "CHECK checksum", validated=False)
    canonical = AUDIT["canonical_constraint_rows"]([checksum])
    assert len(canonical) == 1
    assert canonical[0][2] is False
    assert "media_assets_check1" not in {r[0] for r in canonical}
