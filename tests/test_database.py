import sys
import traceback
from types import SimpleNamespace

import pytest

import database


STAGING_DATABASE_URL = (
    "postgresql://test-user:fake-password@"
    "proba-postgres-test-proba-project.g.aivencloud.com:27922/"
    "defaultdb?sslmode=require"
)


@pytest.fixture(autouse=True)
def clear_environment_markers(monkeypatch):
    for key in ("RENDER", "RENDER_SERVICE_ID", "WORKER_ENVIRONMENT"):
        monkeypatch.delenv(key, raising=False)


def install_fake_psycopg(monkeypatch, connect):
    class FakePsycopgError(Exception):
        pass

    monkeypatch.setitem(
        sys.modules,
        "psycopg",
        SimpleNamespace(connect=connect, Error=FakePsycopgError),
    )
    return FakePsycopgError


def test_database_is_not_required_for_current_application(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert database.get_database_url() == ""
    assert database.is_database_configured() is False


def test_database_url_is_read_from_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@example.test/db")

    assert database.get_database_url() == "postgresql://user:pass@example.test/db"
    assert database.is_database_configured() is True


def test_connect_fails_clearly_when_database_is_not_configured(monkeypatch):
    monkeypatch.setenv("WORKER_ENVIRONMENT", "production")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="DATABASE_URL is not configured"):
        database.connect()


def test_connect_rejects_non_postgresql_url(monkeypatch):
    monkeypatch.setenv("WORKER_ENVIRONMENT", "production")
    monkeypatch.setenv("DATABASE_URL", "https://example.test/database")

    with pytest.raises(RuntimeError, match="must use postgres"):
        database.connect()


def test_missing_environment_markers_fail_before_driver(monkeypatch):
    calls = []
    install_fake_psycopg(
        monkeypatch,
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:fake-password@db.example.invalid/db")

    with pytest.raises(RuntimeError, match="WORKER_ENVIRONMENT is required"):
        database.connect()
    assert calls == []


def test_unknown_local_environment_fails_before_driver(monkeypatch):
    calls = []
    install_fake_psycopg(
        monkeypatch,
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    monkeypatch.setenv("WORKER_ENVIRONMENT", "qa")
    monkeypatch.setenv("DATABASE_URL", STAGING_DATABASE_URL)

    with pytest.raises(RuntimeError, match="production or staging"):
        database.connect()
    assert calls == []


def test_staging_connect_accepts_approved_database_before_driver(monkeypatch):
    calls = []
    connection = object()
    install_fake_psycopg(
        monkeypatch,
        lambda url, **kwargs: calls.append((url, kwargs)) or connection,
    )
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dbv15mgm7kps739u5lh0")
    monkeypatch.setenv("DATABASE_URL", STAGING_DATABASE_URL)

    assert database.connect() is connection
    assert calls == [(STAGING_DATABASE_URL, {"connect_timeout": 5})]


@pytest.mark.parametrize(
    "database_url",
    [
        "postgresql://user:fake-password@production.example.invalid:27922/"
        "defaultdb?sslmode=require",
        "postgresql://user:fake-password@"
        "proba-postgres-test-proba-project.g.aivencloud.com:27922/"
        "production?sslmode=require",
        "postgresql://user:fake-password@"
        "proba-postgres-test-proba-project.g.aivencloud.com:5432/"
        "defaultdb?sslmode=require",
        "postgresql://user:fake-password@"
        "proba-postgres-test-proba-project.g.aivencloud.com:27922/defaultdb",
    ],
)
def test_staging_rejects_wrong_database_target_before_driver(
    monkeypatch, database_url
):
    calls = []
    install_fake_psycopg(
        monkeypatch,
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dbv15mgm7kps739u5lh0")
    monkeypatch.setenv("DATABASE_URL", database_url)

    with pytest.raises(RuntimeError):
        database.connect()
    assert calls == []


def test_staging_missing_database_url_fails_before_driver(monkeypatch):
    calls = []
    install_fake_psycopg(
        monkeypatch,
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dbv15mgm7kps739u5lh0")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="DATABASE_URL is not configured"):
        database.connect()
    assert calls == []


def test_unknown_render_service_fails_before_driver(monkeypatch):
    calls = []
    install_fake_psycopg(
        monkeypatch,
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-unknown")
    monkeypatch.setenv("DATABASE_URL", STAGING_DATABASE_URL)

    with pytest.raises(RuntimeError, match="Unknown Render service identity"):
        database.connect()
    assert calls == []


def test_render_and_worker_environment_conflict_fails_before_driver(monkeypatch):
    calls = []
    install_fake_psycopg(
        monkeypatch,
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dbv15mgm7kps739u5lh0")
    monkeypatch.setenv("WORKER_ENVIRONMENT", "production")
    monkeypatch.setenv("DATABASE_URL", STAGING_DATABASE_URL)

    with pytest.raises(RuntimeError, match="conflicts"):
        database.connect()
    assert calls == []


def test_production_service_keeps_legacy_connection_behavior(monkeypatch):
    calls = []
    legacy_url = "postgresql://legacy-user:legacy-password@db.example.invalid/legacy"
    connection = object()
    install_fake_psycopg(
        monkeypatch,
        lambda url, **kwargs: calls.append((url, kwargs)) or connection,
    )
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-d90ja4btqb8s73ft58a0")
    monkeypatch.setenv("DATABASE_URL", legacy_url)

    assert database.connect() is connection
    assert calls == [(legacy_url, {"connect_timeout": 5})]


@pytest.mark.parametrize("error_kind", ["psycopg", "runtime", "value"])
def test_staging_connection_errors_do_not_expose_credentials(monkeypatch, error_kind):
    secret = "fake-password-do-not-leak"
    database_url = STAGING_DATABASE_URL.replace("fake-password", secret)
    fake_psycopg_error = install_fake_psycopg(monkeypatch, lambda *args, **kwargs: None)

    error_types = {
        "psycopg": fake_psycopg_error,
        "runtime": RuntimeError,
        "value": ValueError,
    }

    def fail_connect(*args, **kwargs):
        raise error_types[error_kind](f"connection failed for {database_url}")

    monkeypatch.setitem(
        sys.modules,
        "psycopg",
        SimpleNamespace(connect=fail_connect, Error=fake_psycopg_error),
    )
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dbv15mgm7kps739u5lh0")
    monkeypatch.setenv("DATABASE_URL", database_url)

    with pytest.raises(RuntimeError) as error:
        database.connect()
    assert secret not in str(error.value)
    assert database_url not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__
    assert secret not in "".join(traceback.format_exception(error.value))


def test_production_connection_error_does_not_expose_credentials(monkeypatch):
    secret = "fake-production-password"
    database_url = (
        f"postgresql://user:{secret}@production.example.invalid/production"
    )
    install_fake_psycopg(
        monkeypatch,
        lambda *args, **kwargs: (_ for _ in ()).throw(
            RuntimeError(f"connection failed for {database_url}")
        ),
    )
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-d90ja4btqb8s73ft58a0")
    monkeypatch.setenv("DATABASE_URL", database_url)

    with pytest.raises(RuntimeError, match="PostgreSQL connection failed") as error:
        database.connect()
    assert secret not in "".join(traceback.format_exception(error.value))


@pytest.mark.parametrize("exception_type", [KeyboardInterrupt, SystemExit])
def test_staging_connection_does_not_swallow_process_control_exceptions(
    monkeypatch, exception_type
):
    def interrupt(*args, **kwargs):
        raise exception_type()

    install_fake_psycopg(monkeypatch, interrupt)
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dbv15mgm7kps739u5lh0")
    monkeypatch.setenv("DATABASE_URL", STAGING_DATABASE_URL)

    with pytest.raises(exception_type):
        database.connect()

def test_staging_pool_reuses_connections_and_returns_them(monkeypatch):
    calls = {"created": [], "returned": []}

    class FakeConnection:
        def __init__(self):
            self.info = SimpleNamespace(transaction_status=0)
            self.commits = 0
            self.rollbacks = 0

        def commit(self):
            self.commits += 1
            self.info.transaction_status = 0

        def rollback(self):
            self.rollbacks += 1
            self.info.transaction_status = 0

    class FakePool:
        def __init__(self, **kwargs):
            calls["pool_kwargs"] = kwargs
            self.connection = FakeConnection()
            calls["created"].append(self.connection)

        def open(self, wait=False):
            calls["wait"] = wait

        def getconn(self, timeout=None):
            calls["timeout"] = timeout
            return self.connection

        def putconn(self, connection):
            calls["returned"].append(connection)

        def close(self):
            calls["pool_closed"] = True

    install_fake_psycopg(monkeypatch, lambda *args, **kwargs: None)
    monkeypatch.setitem(
        sys.modules, "psycopg_pool", SimpleNamespace(ConnectionPool=FakePool)
    )
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dbv15mgm7kps739u5lh0")
    monkeypatch.setenv("DATABASE_URL", STAGING_DATABASE_URL)
    monkeypatch.setenv("DATABASE_POOL_ENABLED", "true")
    monkeypatch.setattr(database, "_connection_pool", None)
    monkeypatch.setattr(database, "_connection_pool_url", None)

    with database.connect() as connection:
        connection.info.transaction_status = 2

    assert calls["wait"] is True
    assert calls["pool_kwargs"]["min_size"] == 1
    assert calls["pool_kwargs"]["max_size"] == 4
    assert calls["created"] == calls["returned"]
    assert calls["created"][0].commits == 1

    second = database.connect()
    second.close()
    assert len(calls["created"]) == 1
    assert len(calls["returned"]) == 2



def test_staging_pool_checkout_error_redacts_dsn_from_logs(monkeypatch, caplog):
    secret_url = STAGING_DATABASE_URL

    class FakePool:
        def getconn(self, timeout=None):
            raise RuntimeError(f"pool checkout failed for {secret_url}")

    install_fake_psycopg(monkeypatch, lambda *args, **kwargs: None)
    monkeypatch.setitem(
        sys.modules, "psycopg_pool", SimpleNamespace(ConnectionPool=object)
    )
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-dbv15mgm7kps739u5lh0")
    monkeypatch.setenv("DATABASE_URL", secret_url)
    monkeypatch.setenv("DATABASE_POOL_ENABLED", "true")
    monkeypatch.setattr(database, "_connection_pool", FakePool())
    monkeypatch.setattr(database, "_connection_pool_url", secret_url)

    with pytest.raises(RuntimeError, match="Staging PostgreSQL pool is unavailable") as error:
        database.connect()

    assert error.value.__cause__ is None
    assert secret_url not in caplog.text
    assert "fake-password" not in caplog.text
    assert "error_type=RuntimeError" in caplog.text


def test_staging_pool_can_be_closed_cleanly(monkeypatch):
    class FakePool:
        def __init__(self):
            self.closed = 0

        def close(self):
            self.closed += 1

    pool = FakePool()
    monkeypatch.setattr(database, "_connection_pool", pool)
    monkeypatch.setattr(database, "_connection_pool_url", STAGING_DATABASE_URL)

    database.close_connection_pool()

    assert pool.closed == 1
    assert database._connection_pool is None
    assert database._connection_pool_url is None


def test_staging_pool_shutdown_failure_does_not_escape(monkeypatch, caplog):
    class FakePool:
        def close(self):
            raise RuntimeError(f"fake close failure for {STAGING_DATABASE_URL}")

    monkeypatch.setattr(database, "_connection_pool", FakePool())
    monkeypatch.setattr(database, "_connection_pool_url", STAGING_DATABASE_URL)

    database.close_connection_pool()

    assert database._connection_pool is None
    assert database._connection_pool_url is None
    assert "STAGING_DB_POOL_CLOSE_FAILED" in caplog.text
    assert STAGING_DATABASE_URL not in caplog.text
    assert "fake-password" not in caplog.text
    assert "error_type=RuntimeError" in caplog.text


@pytest.mark.parametrize("pool_enabled,expected_imports", [
    ("false", ["psycopg"]),
    ("true", ["psycopg", "psycopg_pool"]),
])
def test_warm_database_drivers_imports_staging_drivers_synchronously(
    monkeypatch, pool_enabled, expected_imports
):
    imported = []
    fake_psycopg = SimpleNamespace()
    fake_pool = SimpleNamespace(ConnectionPool=object)
    real_import = __import__

    def tracked_import(name, *args, **kwargs):
        if name in {"psycopg", "psycopg_pool"}:
            imported.append(name)
            return fake_psycopg if name == "psycopg" else fake_pool
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", tracked_import)
    monkeypatch.setattr(database, "resolve_database_environment", lambda: "staging")
    monkeypatch.setenv("DATABASE_POOL_ENABLED", pool_enabled)

    database.warm_database_drivers()

    assert imported == expected_imports


def test_warm_database_drivers_does_not_import_pool_outside_staging(monkeypatch):
    imported = []
    fake_psycopg = SimpleNamespace()
    real_import = __import__

    def tracked_import(name, *args, **kwargs):
        if name in {"psycopg", "psycopg_pool"}:
            imported.append(name)
            return fake_psycopg
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", tracked_import)
    monkeypatch.setattr(database, "resolve_database_environment", lambda: "production")
    monkeypatch.setenv("DATABASE_POOL_ENABLED", "true")

    database.warm_database_drivers()

    assert imported == ["psycopg"]
