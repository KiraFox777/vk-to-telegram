import logging
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def capture_logger_state(logger):
    return tuple(logger.handlers), logger.level, logger.propagate


def restore_test_logger_state(logger, state):
    original_handlers, original_level, original_propagate = state
    for handler in tuple(logger.handlers):
        if handler not in original_handlers:
            logger.removeHandler(handler)
            handler.close()
    logger.handlers[:] = original_handlers
    logger.setLevel(original_level)
    logger.propagate = original_propagate


def prepare_mock_worker_environment(monkeypatch, worker):
    monkeypatch.setattr(worker, "resolve_worker_env_file", lambda: None)
    monkeypatch.setattr(worker, "load_dotenv", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(worker, "validate_worker_environment", lambda: None)
    monkeypatch.setattr(worker, "resolve_render_url", lambda: object())
    monkeypatch.setattr(
        worker.os,
        "getenv",
        lambda key, default=None: {
            "LOCAL_SERVER_SECRET": "unit-test-only",
            "AVITO_WORKER_POLL_SECONDS": "2",
            "TEAM_BOT_QUEUE_ENABLED": "true",
            "TEAM_BOT_WORKER_ID": "unit-test-worker",
        }.get(key, default),
    )
    monkeypatch.setattr(
        worker, "sys", SimpleNamespace(stdout=object(), stderr=object())
    )


def prepare_temporary_logger_states(tmp_path):
    loggers = (
        logging.getLogger("render_transfer"),
        logging.getLogger("avito_diagnostics"),
    )
    original_states = tuple(capture_logger_state(logger) for logger in loggers)
    test_handlers = []
    for logger, filename in zip(
        loggers, ("existing-render-transfer.log", "existing-diagnostics.log")
    ):
        handler = logging.FileHandler(tmp_path / filename, encoding="utf-8")
        logger.addHandler(handler)
        logger.setLevel(logging.WARNING)
        logger.propagate = True
        test_handlers.append(handler)
    return loggers, original_states, test_handlers


def test_worker_and_parser_import_without_runtime_configuration_or_side_effects():
    script = r"""
import logging
import socket
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import dotenv
import playwright.sync_api
import requests

logging.getLogger("render_transfer")
logging.getLogger("avito_diagnostics")
target_loggers = {"render_transfer", "avito_diagnostics"}
logger_state = {
    name: (
        logging.getLogger(name).level,
        logging.getLogger(name).propagate,
        tuple(logging.getLogger(name).handlers),
    )
    for name in target_loggers
}

def blocked(*_args, **_kwargs):
    raise AssertionError("Import attempted a forbidden side effect")

original_logger_setattr = logging.Logger.__setattr__
original_set_level = logging.Logger.setLevel
original_add_handler = logging.Logger.addHandler

def guarded_logger_setattr(self, name, value):
    if getattr(self, "name", None) in target_loggers and name == "propagate":
        blocked()
    original_logger_setattr(self, name, value)

def guarded_set_level(self, level):
    if getattr(self, "name", None) in target_loggers:
        blocked()
    original_set_level(self, level)

def guarded_add_handler(self, handler):
    if getattr(self, "name", None) in target_loggers:
        blocked()
    original_add_handler(self, handler)

with ExitStack() as stack:
    stack.enter_context(patch.object(dotenv, "load_dotenv", side_effect=blocked))
    stack.enter_context(patch.object(Path, "mkdir", side_effect=blocked))
    stack.enter_context(patch.object(logging, "FileHandler", side_effect=blocked))
    stack.enter_context(
        patch.object(requests.sessions.Session, "request", side_effect=blocked)
    )
    stack.enter_context(patch.object(socket.socket, "connect", side_effect=blocked))
    stack.enter_context(
        patch.object(socket.socket, "connect_ex", side_effect=blocked)
    )
    stack.enter_context(
        patch.object(
            playwright.sync_api, "sync_playwright", side_effect=blocked
        )
    )

    import worker_config

    stack.enter_context(
        patch.object(worker_config, "resolve_worker_env_file", side_effect=blocked)
    )
    stack.enter_context(
        patch.object(
            worker_config, "validate_worker_environment", side_effect=blocked
        )
    )
    stack.enter_context(
        patch.object(worker_config, "resolve_render_url", side_effect=blocked)
    )

    import database

    stack.enter_context(patch.object(database, "connect", side_effect=blocked))

    with ExitStack() as logger_stack:
        logger_stack.enter_context(
            patch.object(logging.Logger, "setLevel", guarded_set_level)
        )
        logger_stack.enter_context(
            patch.object(logging.Logger, "addHandler", guarded_add_handler)
        )
        logger_stack.enter_context(
            patch.object(logging.Logger, "__setattr__", guarded_logger_setattr)
        )

        import avito_worker
        import avito_parser_playwright

    import team_worker_api

assert avito_worker._WORKER_INITIALIZED is False
assert avito_worker.RENDER_URL is None
assert logger_state == {
    name: (
        logging.getLogger(name).level,
        logging.getLogger(name).propagate,
        tuple(logging.getLogger(name).handlers),
    )
    for name in target_loggers
}
"""
    env = {
        key: os.environ[key]
        for key in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP")
        if key in os.environ
    }
    env["PYTHONPATH"] = str(PROJECT_ROOT)

    completed = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert completed.returncode == 0, (
        f"Import safety subprocess failed:\n{completed.stdout}\n{completed.stderr}"
    )


def test_main_stops_on_invalid_configuration_before_logging_or_polling(monkeypatch):
    worker = worker_module()
    events = []
    monkeypatch.setattr(
        worker, "load_dotenv",
        lambda *_args, **_kwargs: events.append("dotenv"),
    )
    monkeypatch.setattr(worker, "resolve_worker_env_file", lambda: None)

    def reject_configuration():
        events.append("validate")
        raise ValueError("invalid worker configuration")

    monkeypatch.setattr(worker, "validate_worker_environment", reject_configuration)
    monkeypatch.setattr(
        worker,
        "resolve_render_url",
        lambda: pytest.fail("Render URL resolution must follow validation"),
    )
    monkeypatch.setattr(
        worker,
        "setup_worker_logging",
        lambda: pytest.fail("logging must not start before validation"),
    )
    monkeypatch.setattr(
        worker,
        "setup_playwright_logging",
        lambda: pytest.fail("parser logging must not start before validation"),
    )
    monkeypatch.setattr(
        worker,
        "poll_catalog_vk_delivery",
        lambda: pytest.fail("polling must not start after failed validation"),
    )

    with pytest.raises(SystemExit, match="invalid worker configuration"):
        worker.main()

    assert events == ["dotenv", "validate"]


def test_initialize_worker_orders_validation_logging_and_runtime_settings(monkeypatch):
    worker = worker_module()
    events = []
    selected_file = object()
    render_url = object()
    runtime_keys = []

    for name in (
        "RENDER_URL",
        "WORKER_SECRET",
        "POLL_SECONDS",
        "TEAM_QUEUE_MODE",
        "WORKER_INSTANCE_ID",
        "_WORKER_INITIALIZED",
    ):
        monkeypatch.setattr(worker, name, getattr(worker, name))

    monkeypatch.setattr(worker, "sys", SimpleNamespace(stdout=object(), stderr=object()))
    monkeypatch.setattr(
        worker,
        "resolve_worker_env_file",
        lambda: events.append("select dotenv") or selected_file,
    )
    def fake_load_dotenv(*args, **kwargs):
        assert kwargs["dotenv_path"] is selected_file
        assert kwargs["override"] is True
        events.append("load dotenv")

    monkeypatch.setattr(worker, "load_dotenv", fake_load_dotenv)
    monkeypatch.setattr(
        worker,
        "validate_worker_environment",
        lambda: events.append("validate"),
    )
    monkeypatch.setattr(
        worker,
        "resolve_render_url",
        lambda: events.append("resolve Render URL") or render_url,
    )
    monkeypatch.setattr(
        worker,
        "setup_worker_logging",
        lambda: events.append("worker logging")
        if worker._WORKER_INITIALIZED is False
        else pytest.fail("initialized flag must remain false during logging"),
    )
    monkeypatch.setattr(
        worker,
        "setup_playwright_logging",
        lambda: events.append("parser logging")
        if worker._WORKER_INITIALIZED is False
        else pytest.fail("initialized flag must remain false during logging"),
    )

    def fake_getenv(key, default=None):
        if not runtime_keys:
            events.append("runtime settings")
        runtime_keys.append(key)
        assert worker._WORKER_INITIALIZED is False
        assert "worker logging" not in events
        assert "parser logging" not in events
        if key == "LOCAL_SERVER_SECRET":
            return "unit-test-only"
        if key == "AVITO_WORKER_POLL_SECONDS":
            return "2"
        if key == "TEAM_BOT_QUEUE_ENABLED":
            return "false"
        return default

    monkeypatch.setattr(worker.os, "getenv", fake_getenv)

    worker.initialize_worker()

    assert events == [
        "select dotenv",
        "load dotenv",
        "validate",
        "resolve Render URL",
        "runtime settings",
        "worker logging",
        "parser logging",
    ]
    assert runtime_keys == [
        "LOCAL_SERVER_SECRET",
        "AVITO_WORKER_POLL_SECONDS",
        "TEAM_BOT_QUEUE_ENABLED",
        "TEAM_BOT_WORKER_ID",
        "LOCAL_MEDIA_SPOOL_ENABLED",
        "LOCAL_MEDIA_UPLOAD_ENABLED",
        "LOCAL_MEDIA_UPLOAD_POLL_SECONDS",
        "LOCAL_MEDIA_SPOOL_DIR",
        "LOCAL_MEDIA_SPOOL_MAX_BYTES",
        "LOCAL_MEDIA_SPOOL_MIN_FREE_BYTES",
    ]
    assert worker.RENDER_URL is render_url
    assert worker.LOCAL_MEDIA_SPOOL_MAX_BYTES == 10 * 1024 ** 3
    assert worker.LOCAL_MEDIA_SPOOL_MIN_FREE_BYTES == 2 * 1024 ** 3
    assert worker._WORKER_INITIALIZED is True
    assert worker.LOCAL_MEDIA_SPOOL_ENABLED is False
    assert worker.LOCAL_MEDIA_UPLOAD_ENABLED is False


@pytest.mark.parametrize(
    ("secret", "poll_interval", "expected_error"),
    [
        ("", "2", "LOCAL_SERVER_SECRET"),
        ("unit-test-only", "not-an-integer", "AVITO_WORKER_POLL_SECONDS"),
    ],
)
def test_invalid_runtime_settings_fail_before_logging(
    monkeypatch, secret, poll_interval, expected_error
):
    worker = worker_module()
    logger = worker.transfer_logger
    original_handlers = tuple(logger.handlers)
    original_level = logger.level
    original_propagate = logger.propagate
    monkeypatch.setattr(worker, "RENDER_URL", None)
    monkeypatch.setattr(worker, "WORKER_SECRET", "")
    monkeypatch.setattr(worker, "POLL_SECONDS", 2)
    monkeypatch.setattr(worker, "TEAM_QUEUE_MODE", False)
    monkeypatch.setattr(worker, "WORKER_INSTANCE_ID", None)
    monkeypatch.setattr(worker, "resolve_worker_env_file", lambda: None)
    monkeypatch.setattr(worker, "load_dotenv", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(worker, "validate_worker_environment", lambda: None)
    monkeypatch.setattr(worker, "resolve_render_url", lambda: object())

    def fake_getenv(key, default=None):
        if key == "LOCAL_SERVER_SECRET":
            return secret
        if key == "AVITO_WORKER_POLL_SECONDS":
            return poll_interval
        return default

    monkeypatch.setattr(worker.os, "getenv", fake_getenv)
    monkeypatch.setattr(
        worker,
        "setup_worker_logging",
        lambda: pytest.fail("invalid runtime settings must fail before logging"),
    )
    monkeypatch.setattr(
        worker,
        "setup_playwright_logging",
        lambda: pytest.fail("invalid runtime settings must fail before logging"),
    )
    monkeypatch.setattr(worker, "_WORKER_INITIALIZED", False)

    with pytest.raises(SystemExit, match=expected_error):
        worker.initialize_worker()

    assert worker._WORKER_INITIALIZED is False
    assert worker.RENDER_URL is None
    assert worker.WORKER_SECRET == ""
    assert worker.POLL_SECONDS == 2
    assert worker.TEAM_QUEUE_MODE is False
    assert worker.WORKER_INSTANCE_ID is None
    assert tuple(logger.handlers) == original_handlers
    assert logger.level == original_level
    assert logger.propagate is original_propagate


def test_worker_logging_failure_rolls_back_both_loggers(
    monkeypatch, tmp_path
):
    worker = worker_module()
    loggers, original_states, baseline_handlers = (
        prepare_temporary_logger_states(tmp_path)
    )
    snapshots = tuple(capture_logger_state(logger) for logger in loggers)
    monkeypatch.setattr(worker, "_WORKER_INITIALIZED", False)
    prepare_mock_worker_environment(monkeypatch, worker)
    created_handlers = []
    failure = RuntimeError("worker logging setup failed")

    def fail_during_worker_logging():
        worker.transfer_logger.setLevel(logging.ERROR)
        worker.transfer_logger.propagate = False
        handler = logging.FileHandler(
            tmp_path / "new-worker-handler.log", encoding="utf-8"
        )
        created_handlers.append(handler)
        worker.transfer_logger.addHandler(handler)
        raise failure

    monkeypatch.setattr(
        worker, "setup_worker_logging", fail_during_worker_logging
    )
    monkeypatch.setattr(
        worker,
        "setup_playwright_logging",
        lambda: pytest.fail("Playwright setup must not follow Worker setup failure"),
    )

    try:
        with pytest.raises(RuntimeError) as exc_info:
            worker.initialize_worker()

        assert exc_info.value is failure
        assert tuple(capture_logger_state(logger) for logger in loggers) == snapshots
        assert created_handlers[0].stream is None
        assert all(handler.stream is not None for handler in baseline_handlers)
        assert worker._WORKER_INITIALIZED is False
    finally:
        for logger, state in zip(loggers, original_states):
            restore_test_logger_state(logger, state)


def test_worker_formatter_failure_closes_pending_handler_and_rolls_back(
    monkeypatch, tmp_path
):
    worker = worker_module()
    loggers, original_states, baseline_handlers = (
        prepare_temporary_logger_states(tmp_path)
    )
    snapshots = tuple(capture_logger_state(logger) for logger in loggers)
    monkeypatch.setattr(worker, "_WORKER_INITIALIZED", False)
    monkeypatch.setattr(worker, "LOG_DIR", tmp_path / "worker-logs")
    prepare_mock_worker_environment(monkeypatch, worker)
    created_handlers = []
    close_counts = {}
    failure = RuntimeError("worker formatter failed")
    original_set_formatter = logging.FileHandler.setFormatter
    original_close = logging.FileHandler.close

    def fail_formatter(handler, formatter):
        created_handlers.append(handler)
        raise failure

    def count_close(handler):
        if handler in created_handlers:
            close_counts[id(handler)] = close_counts.get(id(handler), 0) + 1
        original_close(handler)

    monkeypatch.setattr(
        logging.FileHandler, "setFormatter", fail_formatter
    )
    monkeypatch.setattr(logging.FileHandler, "close", count_close)

    try:
        with pytest.raises(RuntimeError) as exc_info:
            worker.initialize_worker()

        assert exc_info.value is failure
        assert len(created_handlers) == 1
        assert created_handlers[0].stream is None
        assert close_counts == {id(created_handlers[0]): 1}
        assert created_handlers[0] not in worker.transfer_logger.handlers
        assert tuple(capture_logger_state(logger) for logger in loggers) == snapshots
        assert all(handler.stream is not None for handler in baseline_handlers)
        assert worker._WORKER_INITIALIZED is False
    finally:
        monkeypatch.setattr(
            logging.FileHandler, "setFormatter", original_set_formatter
        )
        for logger, state in zip(loggers, original_states):
            restore_test_logger_state(logger, state)


def test_playwright_logging_failure_rolls_back_both_loggers_and_runtime_state(
    monkeypatch, tmp_path
):
    import avito_parser_playwright as parser

    worker = worker_module()
    diagnostics_logger = parser.logger
    loggers, original_states, baseline_handlers = (
        prepare_temporary_logger_states(tmp_path)
    )
    snapshots = tuple(capture_logger_state(logger) for logger in loggers)
    monkeypatch.setattr(worker, "_WORKER_INITIALIZED", False)
    monkeypatch.setattr(worker, "RENDER_URL", "prior-test-url")
    monkeypatch.setattr(worker, "WORKER_SECRET", "prior-test-secret")
    monkeypatch.setattr(worker, "POLL_SECONDS", 17)
    monkeypatch.setattr(worker, "TEAM_QUEUE_MODE", True)
    monkeypatch.setattr(worker, "WORKER_INSTANCE_ID", "prior-test-worker")
    runtime_state = (
        worker.RENDER_URL,
        worker.WORKER_SECRET,
        worker.POLL_SECONDS,
        worker.TEAM_QUEUE_MODE,
        worker.WORKER_INSTANCE_ID,
    )
    prepare_mock_worker_environment(monkeypatch, worker)
    created_handlers = []
    failure = RuntimeError("Playwright logging setup failed")

    def setup_worker_logging_with_temporary_file():
        worker.transfer_logger.setLevel(logging.ERROR)
        worker.transfer_logger.propagate = False
        handler = logging.FileHandler(
            tmp_path / "new-worker-handler.log", encoding="utf-8"
        )
        created_handlers.append(handler)
        worker.transfer_logger.addHandler(handler)

    def fail_during_playwright_logging():
        diagnostics_logger.setLevel(logging.CRITICAL)
        diagnostics_logger.propagate = False
        handler = logging.FileHandler(
            tmp_path / "new-playwright-handler.log", encoding="utf-8"
        )
        created_handlers.append(handler)
        diagnostics_logger.addHandler(handler)
        raise failure

    monkeypatch.setattr(
        worker, "setup_worker_logging", setup_worker_logging_with_temporary_file
    )
    monkeypatch.setattr(
        worker, "setup_playwright_logging", fail_during_playwright_logging
    )

    try:
        with pytest.raises(RuntimeError) as exc_info:
            worker.initialize_worker()

        assert exc_info.value is failure
        assert tuple(capture_logger_state(logger) for logger in loggers) == snapshots
        assert len(created_handlers) == 2
        assert all(handler.stream is None for handler in created_handlers)
        assert all(handler.stream is not None for handler in baseline_handlers)
        assert worker._WORKER_INITIALIZED is False
        assert (
            worker.RENDER_URL,
            worker.WORKER_SECRET,
            worker.POLL_SECONDS,
            worker.TEAM_QUEUE_MODE,
            worker.WORKER_INSTANCE_ID,
        ) == runtime_state
    finally:
        for logger, state in zip(loggers, original_states):
            restore_test_logger_state(logger, state)


def test_parser_formatter_failure_closes_pending_handler_and_restores_logger(
    monkeypatch, tmp_path
):
    import avito_parser_playwright as parser

    loggers, original_states, baseline_handlers = (
        prepare_temporary_logger_states(tmp_path)
    )
    snapshots = tuple(capture_logger_state(logger) for logger in loggers)
    monkeypatch.setattr(parser, "LOG_DIR", tmp_path / "parser-logs")
    created_handlers = []
    close_counts = {}
    failure = RuntimeError("parser formatter failed")
    original_set_formatter = logging.FileHandler.setFormatter
    original_close = logging.FileHandler.close

    def fail_formatter(handler, formatter):
        created_handlers.append(handler)
        raise failure

    def count_close(handler):
        if handler in created_handlers:
            close_counts[id(handler)] = close_counts.get(id(handler), 0) + 1
        original_close(handler)

    monkeypatch.setattr(
        logging.FileHandler, "setFormatter", fail_formatter
    )
    monkeypatch.setattr(logging.FileHandler, "close", count_close)

    try:
        with pytest.raises(RuntimeError) as exc_info:
            parser.setup_logging()

        assert exc_info.value is failure
        assert len(created_handlers) == 1
        assert created_handlers[0].stream is None
        assert close_counts == {id(created_handlers[0]): 1}
        assert created_handlers[0] not in parser.logger.handlers
        assert tuple(capture_logger_state(logger) for logger in loggers) == snapshots
        assert all(handler.stream is not None for handler in baseline_handlers)
    finally:
        monkeypatch.setattr(
            logging.FileHandler, "setFormatter", original_set_formatter
        )
        for logger, state in zip(loggers, original_states):
            restore_test_logger_state(logger, state)


def test_parser_add_handler_failure_rolls_back_even_if_remove_raises(
    monkeypatch, tmp_path
):
    import avito_parser_playwright as parser

    loggers, original_states, baseline_handlers = (
        prepare_temporary_logger_states(tmp_path)
    )
    snapshots = tuple(capture_logger_state(logger) for logger in loggers)
    monkeypatch.setattr(parser, "LOG_DIR", tmp_path / "parser-logs")
    created_handlers = []
    close_counts = {}
    failure = RuntimeError("parser addHandler failed")
    cleanup_failure = RuntimeError("parser removeHandler failed")
    original_add_handler = parser.logger.addHandler
    original_remove_handler = parser.logger.removeHandler
    original_close = logging.FileHandler.close

    def add_then_fail(handler):
        original_add_handler(handler)
        if isinstance(handler, logging.FileHandler):
            created_handlers.append(handler)
            raise failure

    def remove_then_fail(handler):
        if handler in created_handlers:
            raise cleanup_failure
        original_remove_handler(handler)

    def count_close(handler):
        if handler in created_handlers:
            close_counts[id(handler)] = close_counts.get(id(handler), 0) + 1
        original_close(handler)

    monkeypatch.setattr(parser.logger, "addHandler", add_then_fail)
    monkeypatch.setattr(parser.logger, "removeHandler", remove_then_fail)
    monkeypatch.setattr(logging.FileHandler, "close", count_close)

    try:
        with pytest.raises(RuntimeError) as exc_info:
            parser.setup_logging()

        assert exc_info.value is failure
        assert exc_info.value is not cleanup_failure
        assert len(created_handlers) == 1
        assert created_handlers[0].stream is None
        assert close_counts == {id(created_handlers[0]): 1}
        assert created_handlers[0] not in parser.logger.handlers
        assert tuple(capture_logger_state(logger) for logger in loggers) == snapshots
        assert all(handler.stream is not None for handler in baseline_handlers)
    finally:
        for logger, state in zip(loggers, original_states):
            restore_test_logger_state(logger, state)


def test_worker_add_handler_failure_removes_and_closes_new_handler(
    monkeypatch, tmp_path
):
    worker = worker_module()
    loggers, original_states, baseline_handlers = (
        prepare_temporary_logger_states(tmp_path)
    )
    snapshots = tuple(capture_logger_state(logger) for logger in loggers)
    monkeypatch.setattr(worker, "_WORKER_INITIALIZED", False)
    monkeypatch.setattr(worker, "LOG_DIR", tmp_path / "worker-logs")
    prepare_mock_worker_environment(monkeypatch, worker)
    created_handlers = []
    close_counts = {}
    failure = RuntimeError("worker addHandler failed")
    original_add_handler = worker.transfer_logger.addHandler
    original_close = logging.FileHandler.close

    def add_then_fail(handler):
        original_add_handler(handler)
        if isinstance(handler, logging.FileHandler):
            created_handlers.append(handler)
            raise failure

    def count_close(handler):
        if handler in created_handlers:
            close_counts[id(handler)] = close_counts.get(id(handler), 0) + 1
        original_close(handler)

    monkeypatch.setattr(worker.transfer_logger, "addHandler", add_then_fail)
    monkeypatch.setattr(logging.FileHandler, "close", count_close)

    try:
        with pytest.raises(RuntimeError) as exc_info:
            worker.initialize_worker()

        assert exc_info.value is failure
        assert len(created_handlers) == 1
        assert created_handlers[0].stream is None
        assert close_counts == {id(created_handlers[0]): 1}
        assert created_handlers[0] not in worker.transfer_logger.handlers
        assert tuple(capture_logger_state(logger) for logger in loggers) == snapshots
        assert all(handler.stream is not None for handler in baseline_handlers)
        assert worker._WORKER_INITIALIZED is False
    finally:
        for logger, state in zip(loggers, original_states):
            restore_test_logger_state(logger, state)


def test_worker_filehandler_constructor_failure_restores_state(
    monkeypatch, tmp_path
):
    worker = worker_module()
    loggers, original_states, baseline_handlers = (
        prepare_temporary_logger_states(tmp_path)
    )
    snapshots = tuple(capture_logger_state(logger) for logger in loggers)
    monkeypatch.setattr(worker, "_WORKER_INITIALIZED", False)
    monkeypatch.setattr(worker, "LOG_DIR", tmp_path / "worker-logs")
    prepare_mock_worker_environment(monkeypatch, worker)
    failure = RuntimeError("FileHandler constructor failed")
    original_file_handler = logging.FileHandler

    class FailingFileHandler(original_file_handler):
        def __init__(self, *_args, **_kwargs):
            raise failure

    monkeypatch.setattr(worker.logging, "FileHandler", FailingFileHandler)

    try:
        with pytest.raises(RuntimeError) as exc_info:
            worker.initialize_worker()

        assert exc_info.value is failure
        assert tuple(capture_logger_state(logger) for logger in loggers) == snapshots
        assert all(handler.stream is not None for handler in baseline_handlers)
        assert worker._WORKER_INITIALIZED is False
    finally:
        for logger, state in zip(loggers, original_states):
            restore_test_logger_state(logger, state)


def test_setup_worker_logging_is_idempotent_and_uses_temporary_directory(
    monkeypatch, tmp_path
):
    worker = worker_module()
    logger = worker.transfer_logger
    original_handlers = list(logger.handlers)
    original_level = logger.level
    original_propagate = logger.propagate
    monkeypatch.setattr(worker, "LOG_DIR", tmp_path / "worker-logs")

    try:
        for handler in original_handlers:
            logger.removeHandler(handler)

        worker.setup_worker_logging()
        worker.setup_worker_logging()

        file_handlers = [
            handler for handler in logger.handlers
            if getattr(handler, "_avito_worker_file_handler", False)
        ]
        assert len(file_handlers) == 1
        assert isinstance(file_handlers[0], logging.FileHandler)
        assert Path(file_handlers[0].baseFilename).parent == tmp_path / "worker-logs"
    finally:
        for handler in list(logger.handlers):
            if handler not in original_handlers:
                logger.removeHandler(handler)
                if isinstance(handler, logging.FileHandler):
                    handler.close()
        for handler in original_handlers:
            logger.addHandler(handler)
        logger.setLevel(original_level)
        logger.propagate = original_propagate

    assert tuple(logger.handlers) == tuple(original_handlers)
    assert logger.level == original_level
    assert logger.propagate is original_propagate


def test_parser_setup_logging_reuses_existing_handler_for_same_path(
    monkeypatch, tmp_path
):
    import avito_parser_playwright as parser

    logger = parser.logger
    original_state = capture_logger_state(logger)
    log_dir = tmp_path / "parser-logs"
    log_dir.mkdir()
    expected_path = log_dir / "avito_diagnostics.log"
    monkeypatch.setattr(parser, "LOG_DIR", log_dir)
    existing_handler = logging.FileHandler(expected_path, encoding="utf-8")

    try:
        for handler in tuple(logger.handlers):
            logger.removeHandler(handler)
        logger.addHandler(existing_handler)

        parser.setup_logging()
        parser.setup_logging()

        matching_handlers = [
            handler for handler in logger.handlers
            if isinstance(handler, logging.FileHandler)
            and os.path.normcase(os.path.abspath(handler.baseFilename))
            == os.path.normcase(os.path.abspath(expected_path))
        ]
        assert matching_handlers == [existing_handler]
        assert existing_handler in logger.handlers
        assert existing_handler.stream is not None
    finally:
        restore_test_logger_state(logger, original_state)

    assert capture_logger_state(logger) == original_state
    assert existing_handler.stream is None


def test_parser_marker_on_other_path_does_not_suppress_target_handler(
    monkeypatch, tmp_path
):
    import avito_parser_playwright as parser

    logger = parser.logger
    original_state = capture_logger_state(logger)
    log_dir = tmp_path / "parser-logs"
    log_dir.mkdir()
    old_handler = logging.FileHandler(tmp_path / "old.log", encoding="utf-8")
    old_handler._avito_parser_file_handler = True
    monkeypatch.setattr(parser, "LOG_DIR", log_dir)

    try:
        for handler in tuple(logger.handlers):
            logger.removeHandler(handler)
        logger.addHandler(old_handler)

        parser.setup_logging()
        after_first_setup = capture_logger_state(logger)
        parser.setup_logging()

        target_path = os.path.normcase(os.path.abspath(log_dir / "avito_diagnostics.log"))
        target_handlers = [
            handler for handler in logger.handlers
            if isinstance(handler, logging.FileHandler)
            and os.path.normcase(os.path.abspath(handler.baseFilename)) == target_path
        ]
        assert capture_logger_state(logger) == after_first_setup
        assert len(target_handlers) == 1
        assert old_handler in logger.handlers
        assert old_handler.stream is not None
        assert old_handler.baseFilename == os.path.abspath(tmp_path / "old.log")
        assert logger.level == logging.INFO
        assert logger.propagate is False
    finally:
        restore_test_logger_state(logger, original_state)

    assert capture_logger_state(logger) == original_state


def test_setup_worker_logging_reuses_existing_handler_for_same_path(
    monkeypatch, tmp_path
):
    worker = worker_module()
    logger = worker.transfer_logger
    original_handlers = list(logger.handlers)
    original_level = logger.level
    original_propagate = logger.propagate
    log_dir = tmp_path / "worker-logs"
    log_dir.mkdir()
    expected_path = log_dir / "render_transfer.log"
    monkeypatch.setattr(worker, "LOG_DIR", log_dir)
    existing_handler = logging.FileHandler(expected_path, encoding="utf-8")

    try:
        for handler in original_handlers:
            logger.removeHandler(handler)
        logger.addHandler(existing_handler)

        worker.setup_worker_logging()

        matching_handlers = [
            handler for handler in logger.handlers
            if isinstance(handler, logging.FileHandler)
            and os.path.normcase(os.path.abspath(handler.baseFilename))
            == os.path.normcase(os.path.abspath(expected_path))
        ]
        assert matching_handlers == [existing_handler]
        assert existing_handler in logger.handlers
        assert existing_handler.stream is not None
    finally:
        for handler in list(logger.handlers):
            if handler not in original_handlers:
                logger.removeHandler(handler)
                if isinstance(handler, logging.FileHandler):
                    handler.close()
        for handler in original_handlers:
            logger.addHandler(handler)
        logger.setLevel(original_level)
        logger.propagate = original_propagate

    assert tuple(logger.handlers) == tuple(original_handlers)
    assert logger.level == original_level
    assert logger.propagate is original_propagate
    assert existing_handler.stream is None


def test_worker_marker_on_other_path_does_not_suppress_target_handler(
    monkeypatch, tmp_path
):
    worker = worker_module()
    logger = worker.transfer_logger
    original_state = capture_logger_state(logger)
    log_dir = tmp_path / "worker-logs"
    log_dir.mkdir()
    old_handler = logging.FileHandler(tmp_path / "old.log", encoding="utf-8")
    old_handler._avito_worker_file_handler = True
    monkeypatch.setattr(worker, "LOG_DIR", log_dir)

    try:
        for handler in tuple(logger.handlers):
            logger.removeHandler(handler)
        logger.addHandler(old_handler)

        worker.setup_worker_logging()
        after_first_setup = capture_logger_state(logger)
        worker.setup_worker_logging()

        target_path = os.path.normcase(os.path.abspath(log_dir / "render_transfer.log"))
        target_handlers = [
            handler for handler in logger.handlers
            if isinstance(handler, logging.FileHandler)
            and os.path.normcase(os.path.abspath(handler.baseFilename)) == target_path
        ]
        assert capture_logger_state(logger) == after_first_setup
        assert len(target_handlers) == 1
        assert old_handler in logger.handlers
        assert old_handler.stream is not None
        assert old_handler.baseFilename == os.path.abspath(tmp_path / "old.log")
        assert logger.level == logging.INFO
        assert logger.propagate is False
    finally:
        restore_test_logger_state(logger, original_state)

    assert capture_logger_state(logger) == original_state

def test_parser_standalone_main_configures_logging_before_input(monkeypatch):
    import builtins
    import avito_parser_playwright as parser

    events = []
    monkeypatch.setattr(
        parser, "setup_logging", lambda: events.append("logging")
    )
    monkeypatch.setattr(
        builtins, "input", lambda _prompt: events.append("input") or ""
    )
    monkeypatch.setattr(
        parser,
        "fetch_avito_page",
        lambda _url: pytest.fail("empty input must not start browser/network work"),
    )

    parser.main()

    assert events == ["logging", "input"]


def test_network_helpers_fail_closed_before_successful_initialization(monkeypatch):
    worker = worker_module()
    monkeypatch.setattr(worker, "_WORKER_INITIALIZED", False)
    monkeypatch.setattr(worker, "RENDER_URL", None)
    monkeypatch.setattr(worker, "WORKER_SECRET", "")
    monkeypatch.setattr(
        worker.requests, "get",
        lambda *_args, **_kwargs: pytest.fail("get must not access the network"),
    )
    monkeypatch.setattr(
        worker.requests, "post",
        lambda *_args, **_kwargs: pytest.fail("post must not access the network"),
    )

    with pytest.raises(RuntimeError, match="not initialized"):
        worker.get("/worker/claim")
    with pytest.raises(RuntimeError, match="not initialized"):
        worker.post("/worker/claim")


def worker_module():
    import avito_worker

    return avito_worker
