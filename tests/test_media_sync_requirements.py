from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _requirements(path):
    packages = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        package = line.split(";", 1)[0].split("[", 1)[0]
        name = package.split("=", 1)[0].split("<", 1)[0].split(">", 1)[0].strip()
        packages[name.lower().replace("_", "-")] = line
    return packages


def test_media_sync_requirements_include_all_worker_runtime_dependencies():
    full = _requirements(ROOT / "requirements.txt")
    media = _requirements(ROOT / "requirements-media-sync.txt")

    required = {"requests", "pillow", "psycopg", "psycopg-pool", "boto3"}
    assert required <= set(media)
    assert required <= set(full)


def test_media_sync_dependency_specs_match_the_main_runtime():
    full = _requirements(ROOT / "requirements.txt")
    media = _requirements(ROOT / "requirements-media-sync.txt")

    for package in {"requests", "pillow", "psycopg", "psycopg-pool", "boto3"}:
        assert media[package] == full[package]
