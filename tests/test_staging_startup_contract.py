from pathlib import Path


def test_database_driver_warmup_runs_at_import_before_any_background_probe():
    source = (Path(__file__).resolve().parents[1] / "app.py").read_text(
        encoding="utf-8"
    )
    app_start = source.index("app = Flask(__name__)")
    first_route_or_probe = source.index("def _telegram_queue_event_key")
    startup = source[app_start:first_route_or_probe]

    assert startup.index("app.register_blueprint(team_worker_api)") < startup.index(
        "warm_database_drivers()"
    )
    assert "warm_database_drivers()" not in source[
        source.index("def _start_staging_dependency_probe():"):
        source.index("\n\n_start_staging_dependency_probe()")
    ]


def test_staging_dependency_probe_is_staging_gated_and_backgrounded():
    source = (Path(__file__).resolve().parents[1] / "app.py").read_text(
        encoding="utf-8"
    )
    marker = "def _start_staging_dependency_probe():"
    assert marker in source
    function = source.split(marker, 1)[1].split(
        "\n\n_start_staging_dependency_probe()", 1
    )[0]

    staging_guard = 'if resolve_database_environment() != "staging":\n            return'
    assert staging_guard in function
    assert function.index(staging_guard) < function.index("thread = threading.Thread")
    assert function.index("thread = threading.Thread") < function.index("thread.start()")
