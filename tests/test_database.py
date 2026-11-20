import pytest

import database


def test_database_is_not_required_for_current_application(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert database.get_database_url() == ""
    assert database.is_database_configured() is False


def test_database_url_is_read_from_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@example.test/db")

    assert database.get_database_url() == "postgresql://user:pass@example.test/db"
    assert database.is_database_configured() is True


def test_connect_fails_clearly_when_database_is_not_configured(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="DATABASE_URL is not configured"):
        database.connect()


def test_connect_rejects_non_postgresql_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "https://example.test/database")

    with pytest.raises(RuntimeError, match="must use postgres"):
        database.connect()
