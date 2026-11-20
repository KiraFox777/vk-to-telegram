"""Regression tests for the standalone staging schema audit entry point."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_schema_audit_can_import_database_from_outside_repository(tmp_path: Path) -> None:
    repository_root = Path(__file__).resolve().parents[1]
    audit_script = repository_root / "scripts" / "check_staging_schema_readonly.py"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import runpy, sys; runpy.run_path(sys.argv[1])",
            str(audit_script),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
