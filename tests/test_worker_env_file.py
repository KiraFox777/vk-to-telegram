from worker_config import resolve_worker_env_file
import pytest


def test_staging_requires_an_explicit_dotenv_file():
    with pytest.raises(ValueError, match="WORKER_ENV_FILE"):
        resolve_worker_env_file({"WORKER_ENVIRONMENT": "staging"})


def test_staging_accepts_only_existing_env_staging_file(tmp_path):
    env_file = tmp_path / ".env.staging"
    env_file.write_text("WORKER_ENVIRONMENT=staging\n", encoding="utf-8")
    resolved = resolve_worker_env_file(
        {"WORKER_ENVIRONMENT": "staging", "WORKER_ENV_FILE": ".env.staging"},
        project_dir=tmp_path,
    )
    assert resolved == env_file.resolve()


def test_staging_refuses_production_dotenv_fallback(tmp_path):
    (tmp_path / ".env").write_text("RENDER_SERVICE_URL=https://vk-to-telegram-1.onrender.com\n", encoding="utf-8")
    with pytest.raises(ValueError, match="dedicated .env.staging"):
        resolve_worker_env_file(
            {"WORKER_ENVIRONMENT": "staging", "WORKER_ENV_FILE": ".env"},
            project_dir=tmp_path,
        )


def test_selected_missing_env_file_fails_closed(tmp_path):
    with pytest.raises(ValueError, match="does not exist"):
        resolve_worker_env_file(
            {"WORKER_ENVIRONMENT": "staging", "WORKER_ENV_FILE": ".env.staging"},
            project_dir=tmp_path,
        )


def test_legacy_production_worker_can_keep_default_dotenv_behavior():
    assert resolve_worker_env_file({"WORKER_ENVIRONMENT": "production"}) is None



def test_production_mode_cannot_select_staging_dotenv(tmp_path):
    env_file = tmp_path / ".env.staging"
    env_file.write_text("WORKER_ENVIRONMENT=staging\n", encoding="utf-8")
    with pytest.raises(ValueError, match="only be selected in staging mode"):
        resolve_worker_env_file(
            {"WORKER_ENVIRONMENT": "production", "WORKER_ENV_FILE": ".env.staging"},
            project_dir=tmp_path,
        )
