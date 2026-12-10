"""Static startup ordering guard for the staging PostgreSQL driver probe."""
import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_staging_dependency_probe_warms_drivers_before_starting_thread():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_start_staging_dependency_probe"
    )

    warm_calls = [
        node for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "warm_database_drivers"
    ]
    thread_start_calls = [
        node for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "start"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "thread"
    ]

    assert len(warm_calls) == 1
    assert len(thread_start_calls) == 1
    assert warm_calls[0].lineno < thread_start_calls[0].lineno
