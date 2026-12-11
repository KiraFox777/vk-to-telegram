import base64
import hashlib
import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from local_media_spool import (
    SpoolConflictError,
    SpoolError,
    atomic_restore_file,
    iter_job_manifests,
    load_job_manifest,
    persist_job_photos,
    spool_capacity_snapshot,
    update_photo_upload_state,
    set_job_draft_id,
)


def _png_bytes(color=(12, 34, 56)):
    stream = io.BytesIO()
    Image.new("RGB", (3, 2), color).save(stream, format="PNG")
    return stream.getvalue()


def _b64(data):
    return base64.b64encode(data).decode("ascii")


def test_persist_job_photos_writes_relative_manifest_and_verified_file(tmp_path):
    raw = _png_bytes()
    manifest = persist_job_photos(
        worker_job_id="team-job:123",
        source_platform="avito",
        photo_payloads=[_b64(raw)],
        root=tmp_path,
    )

    assert manifest["manifest_version"] == 1
    assert manifest["worker_job_id"] == "team-job:123"
    assert len(manifest["photos"]) == 1
    photo = manifest["photos"][0]
    assert photo["relative_path"].startswith("jobs/")
    assert not photo["relative_path"].startswith("/")
    assert "\\" not in photo["relative_path"]
    assert photo["mime_type"] == "image/png"
    assert photo["size_bytes"] == len(raw)
    assert photo["checksum_sha256"] == hashlib.sha256(raw).hexdigest()
    assert photo["upload_state"] == "pending"
    assert (tmp_path / photo["relative_path"]).read_bytes() == raw
    persisted = json.loads((tmp_path / "jobs" / __import__("hashlib").sha256(b"team-job:123").hexdigest()[:32] / "manifest.json").read_text())
    assert "tmp_path" not in json.dumps(persisted)


def test_persist_is_idempotent_and_preserves_upload_state(tmp_path):
    raw = _png_bytes()
    first = persist_job_photos(
        worker_job_id="job-1", source_platform="cian",
        photo_payloads=[raw], root=tmp_path,
    )
    update_photo_upload_state(
        "job-1", 0, "registered", root=tmp_path, asset_id="11111111-1111-4111-8111-111111111111",
    )
    second = persist_job_photos(
        worker_job_id="job-1", source_platform="cian",
        photo_payloads=[_b64(raw)], root=tmp_path,
    )
    assert second["photos"][0]["asset_id"] == "11111111-1111-4111-8111-111111111111"
    assert second["photos"][0]["upload_state"] == "registered"
    assert load_job_manifest("job-1", root=tmp_path)["photos"][0]["checksum_sha256"] == first["photos"][0]["checksum_sha256"]


def test_job_draft_link_is_persisted_and_immutable(tmp_path):
    persist_job_photos(
        worker_job_id="job-draft-link", source_platform="avito",
        photo_payloads=[_png_bytes()], root=tmp_path,
    )
    linked = set_job_draft_id("job-draft-link", "draft-123", root=tmp_path)
    assert linked["draft_id"] == "draft-123"
    with pytest.raises(SpoolConflictError):
        set_job_draft_id("job-draft-link", "draft-456", root=tmp_path)


def test_retry_state_persists_bounded_backoff_metadata(tmp_path):
    persist_job_photos(
        worker_job_id="job-retry", source_platform="cian",
        photo_payloads=[_png_bytes()], root=tmp_path,
    )
    updated = update_photo_upload_state(
        "job-retry", 0, "retry_wait", root=tmp_path,
        last_error_category="storage_unavailable",
    )
    photo = updated["photos"][0]
    assert photo["retry_attempts"] == 1
    assert photo["next_attempt_at"] is not None
    recovered = persist_job_photos(
        worker_job_id="job-retry", source_platform="cian",
        photo_payloads=[_png_bytes()], root=tmp_path,
    )
    assert recovered["photos"][0]["retry_attempts"] == 1


def test_changed_photo_requires_new_media_version(tmp_path):
    persist_job_photos(
        worker_job_id="job-2", source_platform="avito",
        photo_payloads=[_png_bytes()], root=tmp_path,
    )
    with pytest.raises(SpoolConflictError):
        persist_job_photos(
            worker_job_id="job-2", source_platform="avito",
            photo_payloads=[_png_bytes((90, 80, 70))], root=tmp_path,
        )


def test_changed_photo_count_requires_new_media_version(tmp_path):
    persist_job_photos(
        worker_job_id="job-3", source_platform="avito",
        photo_payloads=[_png_bytes()], root=tmp_path,
    )
    with pytest.raises(SpoolConflictError):
        persist_job_photos(
            worker_job_id="job-3", source_platform="avito",
            photo_payloads=[], root=tmp_path,
        )



def test_manifest_cannot_reference_another_job_directory(tmp_path):
    manifest = persist_job_photos(
        worker_job_id="job-4b", source_platform="cian",
        photo_payloads=[_png_bytes()], root=tmp_path,
    )
    import hashlib
    job_dir = tmp_path / "jobs" / hashlib.sha256(b"job-4b").hexdigest()[:32]
    other_dir = tmp_path / "jobs" / hashlib.sha256(b"other-job").hexdigest()[:32]
    other_dir.mkdir(parents=True)
    (other_dir / "photo-00.png").write_bytes(_png_bytes())
    manifest["photos"][0]["relative_path"] = f"{other_dir.relative_to(tmp_path).as_posix()}/photo-00.png"
    (job_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(SpoolError):
        load_job_manifest("job-4b", root=tmp_path)

def test_manifest_rejects_symlinked_photo_path_even_when_target_is_inside_root(tmp_path):
    import hashlib
    manifest = persist_job_photos(
        worker_job_id="job-symlink", source_platform="avito",
        photo_payloads=[_png_bytes()], root=tmp_path,
    )
    job_dir = tmp_path / "jobs" / hashlib.sha256(b"job-symlink").hexdigest()[:32]
    other_dir = tmp_path / "jobs" / hashlib.sha256(b"job-target").hexdigest()[:32]
    other_dir.mkdir(parents=True)
    (other_dir / "photo-00.png").write_bytes(_png_bytes())
    original = job_dir / "photo-00.png"
    original.unlink()
    original.symlink_to(other_dir / "photo-00.png")
    with pytest.raises(SpoolError):
        load_job_manifest("job-symlink", root=tmp_path)


def test_manifest_discovery_recovers_after_restart(tmp_path):
    persist_job_photos(
        worker_job_id="job-4", source_platform="cian",
        photo_payloads=[_png_bytes()], root=tmp_path,
    )
    found = list(iter_job_manifests(root=tmp_path))
    assert len(found) == 1
    assert found[0]["worker_job_id"] == "job-4"


@pytest.mark.parametrize("unsafe", [
    "../outside.jpg", "/tmp/outside.jpg", r"C:\\outside.jpg",
    r"jobs\\..\\outside.jpg", "jobs/../outside.jpg",
])
def test_manifest_path_traversal_is_rejected(tmp_path, unsafe):
    manifest = persist_job_photos(
        worker_job_id="job-5", source_platform="avito",
        photo_payloads=[_png_bytes()], root=tmp_path,
    )
    path = tmp_path / "jobs" / __import__("hashlib").sha256(b"job-5").hexdigest()[:32] / "manifest.json"
    manifest["photos"][0]["relative_path"] = unsafe
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(SpoolError):
        load_job_manifest("job-5", root=tmp_path)


def test_atomic_restore_verifies_before_promoting_file(tmp_path):
    raw = _png_bytes()
    relative = "restored/photo.png"
    target = atomic_restore_file(
        relative_path=relative,
        chunks=[raw[:5], raw[5:]],
        expected_size=len(raw),
        expected_sha256=hashlib.sha256(raw).hexdigest(),
        root=tmp_path,
    )
    assert target.read_bytes() == raw


def test_atomic_restore_does_not_replace_destination_on_checksum_failure(tmp_path):
    target = tmp_path / "restored" / "photo.png"
    target.parent.mkdir()
    target.write_bytes(b"old verified file")
    raw = _png_bytes()
    with pytest.raises(SpoolError):
        atomic_restore_file(
            relative_path="restored/photo.png",
            chunks=[raw],
            expected_size=len(raw),
            expected_sha256="0" * 64,
            root=tmp_path,
        )
    assert target.read_bytes() == b"old verified file"
    assert list(target.parent.glob("*.restore")) == []


def test_atomic_restore_rejects_oversized_stream(tmp_path):
    with pytest.raises(SpoolError):
        atomic_restore_file(
            relative_path="restored/photo.png",
            chunks=[b"x" * 10],
            expected_size=5,
            expected_sha256=hashlib.sha256(b"x" * 5).hexdigest(),
            root=tmp_path,
        )


def test_invalid_base64_and_non_image_are_rejected(tmp_path):
    with pytest.raises(SpoolError):
        persist_job_photos(
            worker_job_id="job-6", source_platform="avito",
            photo_payloads=["%%%"], root=tmp_path,
        )
    with pytest.raises(SpoolError):
        persist_job_photos(
            worker_job_id="job-7", source_platform="avito",
            photo_payloads=[b"not an image"], root=tmp_path,
        )


def test_manifest_update_rejects_unknown_photo_and_invalid_state(tmp_path):
    persist_job_photos(
        worker_job_id="job-8", source_platform="avito",
        photo_payloads=[_png_bytes()], root=tmp_path,
    )
    with pytest.raises(SpoolError):
        update_photo_upload_state("job-8", 4, "ready", root=tmp_path)
    with pytest.raises(SpoolError):
        update_photo_upload_state("job-8", 0, "unknown", root=tmp_path)


def test_restore_cannot_replace_spool_manifest(tmp_path):
    persist_job_photos(
        worker_job_id="job-restore-manifest", source_platform="avito",
        photo_payloads=[_png_bytes()], root=tmp_path,
    )
    with pytest.raises(SpoolError):
        atomic_restore_file(
            relative_path=f"jobs/{hashlib.sha256(b'job-restore-manifest').hexdigest()[:32]}/manifest.json",
            chunks=[_png_bytes()],
            expected_size=len(_png_bytes()),
            expected_sha256=hashlib.sha256(_png_bytes()).hexdigest(),
            root=tmp_path,
        )


def test_relative_spool_root_is_rejected():
    with pytest.raises(SpoolError):
        persist_job_photos(
            worker_job_id="job-relative", source_platform="avito",
            photo_payloads=[], root="relative-spool",
        )



def test_spool_capacity_snapshot_reports_usage_pending_age_and_free_disk(monkeypatch, tmp_path):
    raw = _png_bytes()
    persist_job_photos(
        worker_job_id="capacity-pending",
        source_platform="avito",
        photo_payloads=[raw],
        root=tmp_path,
    )
    monkeypatch.setattr(
        "local_media_spool.shutil.disk_usage",
        lambda _path: SimpleNamespace(total=10_000_000, used=1_000_000, free=9_000_000),
    )

    snapshot = spool_capacity_snapshot(
        root=tmp_path,
        incoming_bytes=100,
        max_bytes=5_000_000,
        min_free_bytes=1_000_000,
    )

    assert snapshot["allowed"] is True
    assert snapshot["total_bytes"] >= len(raw)
    assert snapshot["pending_bytes"] == len(raw)
    assert snapshot["manifest_count"] == 1
    assert snapshot["oldest_pending_age_seconds"] >= 0
    assert snapshot["free_bytes"] == 9_000_000

    update_photo_upload_state(
        "capacity-pending", 0, "ready", root=tmp_path,
        asset_id="11111111-1111-4111-8111-111111111111",
    )
    ready_snapshot = spool_capacity_snapshot(
        root=tmp_path, max_bytes=5_000_000, min_free_bytes=1_000_000,
    )
    assert ready_snapshot["pending_bytes"] == 0
    assert ready_snapshot["total_bytes"] >= len(raw)


def test_spool_capacity_snapshot_blocks_high_water_and_low_free_disk(monkeypatch, tmp_path):
    persist_job_photos(
        worker_job_id="capacity-full",
        source_platform="cian",
        photo_payloads=[_png_bytes()],
        root=tmp_path,
    )
    monkeypatch.setattr(
        "local_media_spool.shutil.disk_usage",
        lambda _path: SimpleNamespace(total=10_000, used=9_500, free=500),
    )

    snapshot = spool_capacity_snapshot(
        root=tmp_path,
        incoming_bytes=100,
        max_bytes=1,
        min_free_bytes=1_000,
    )

    assert snapshot["allowed"] is False
    assert snapshot["reason"] == "spool_high_water,disk_free_low"
    assert snapshot["total_bytes"] > 1
