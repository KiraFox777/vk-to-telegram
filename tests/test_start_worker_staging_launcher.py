from pathlib import Path


def test_staging_worker_launcher_selects_only_staging_env_file():
    script = Path(__file__).resolve().parents[1] / "start_worker_staging.bat"
    contents = script.read_text(encoding="utf-8").lower()
    assert "set \"worker_environment=staging\"" in contents
    assert "set \"worker_env_file=%~dp0.env.staging\"" in contents
    assert 'if not exist ".env.staging"' in contents
    assert "start_worker.bat" not in contents
    assert ".env\"" not in contents
