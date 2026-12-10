from pathlib import Path


def test_staging_driver_warmup_precedes_background_probe_and_is_staging_gated():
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
    assert function.index(staging_guard) < function.index("warm_database_drivers()")
    assert function.index("warm_database_drivers()") < function.index(
        "thread = threading.Thread"
    )
    assert function.index("thread = threading.Thread") < function.index("thread.start()")
