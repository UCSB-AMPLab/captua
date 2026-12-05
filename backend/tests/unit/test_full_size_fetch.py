"""Fetching a freed image's full-size file from the offsite copy for 24 hours, and who may.

The offsite copy is the local directory remote of
tests/unit/test_image_upload.py, read through OFFSITE_READ_REMOTE as a
restore reads it, so every copy is a real rclone call.

    python -m pytest tests/unit/test_full_size_fetch.py

Version: 0.5.0
"""

import hashlib
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.unit.test_image_upload import STEM, TENANT, _image, _run, _volume, remote  # noqa: F401
from tests.unit.test_offsite_free import _as, _free, _image_row, _set_status, read_remote  # noqa: F401
from tests.unit.test_reduced_preview import jpeg


@pytest.fixture(autouse=True)
def _no_fetches_left():
    from app.core import full_size_fetch

    full_size_fetch.fetches.clear()
    yield
    full_size_fetch.fetches.clear()


def _freed_volume(db, root, *, raw=False):
    """A volume with one image, uploaded, verified and freed: a JPEG, or a RAW with its preview."""
    vol = _volume(db)
    if raw:
        img = _image(db, vol, root, "f1.CR2", b"raw bytes", preview=jpeg(1800, 2400))
        from tests.unit.test_offsite_free import _capture_record
        _capture_record(db, root, img, {"captures/f1.CR2": b"raw bytes",
                                        "previews/f1_preview.jpg": (root / STEM / "previews" / "f1_preview.jpg").read_bytes()})
    else:
        img = _image(db, vol, root, "f2.jpg", jpeg())
    assert _run(db)["status"] == "done"
    _set_status(db, img, "in_review")
    result = _free(db, vol)
    assert result["refused"] == [], result
    return vol, img


def _wait(client, image_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/records/images/{image_id}/full-size").json()
        if body["state"] != "fetching":
            return body
        time.sleep(0.05)
    raise AssertionError("the fetch did not finish")


def _temp(root: Path) -> Path:
    return root.resolve() / ".captua-full-size"


@pytest.mark.unit
def test_an_operator_fetches_a_freed_jpeg_for_a_day_and_the_volume_stays_freed(
        read_remote, client, db_session, override_projects_root):
    vol, img = _freed_volume(db_session, override_projects_root)
    master_bytes = (read_remote.root / TENANT / STEM / "captures" / "f2.jpg").read_bytes()
    _as("operator")

    before = client.get(f"/records/images/{img.id}/full-size").json()
    assert before["state"] == "none" and before["can_fetch"] is True and before["refusal"] is None
    assert client.get(f"/records/images/{img.id}/full-size/file").status_code == 404

    response = client.post(f"/records/images/{img.id}/full-size")
    assert response.status_code == 202, response.text
    body = _wait(client, img.id)

    assert body["state"] == "ready", body
    assert body["bytes"] == len(master_bytes)
    fetched = client.get(f"/records/images/{img.id}/full-size/file")
    assert fetched.status_code == 200 and fetched.content == master_bytes
    assert fetched.headers["content-type"] == "image/jpeg"
    # Outside the volume's folder; the volume and the row are as the free left them.
    assert [p.name for p in _temp(override_projects_root).iterdir()] == [
        f"img{img.id}-capture-{_sha1(master_bytes)}.jpg"]
    assert not (override_projects_root / STEM / "captures" / "f2.jpg").exists()
    row = _image_row(db_session, img.id)
    assert row.master_freed_at is not None and row.master_freed_bytes == len(master_bytes)
    # The image routes that read the volume still answer as for a freed file.
    assert client.get(f"/records/images/{img.id}/preview").status_code == 410
    from app.models.system_log import SystemLog
    db_session.expire_all()
    events = db_session.query(SystemLog).filter(SystemLog.action == "image_full_size_fetched").all()
    assert len(events) == 1 and events[0].actor == "operator" and events[0].subject == f"image {img.id}"


@pytest.mark.unit
def test_a_raw_image_fetches_its_preview_and_not_the_raw(read_remote, client, db_session, override_projects_root):
    vol, img = _freed_volume(db_session, override_projects_root, raw=True)
    preview = (read_remote.root / TENANT / STEM / "previews" / "f1_preview.jpg").read_bytes()
    calls_before = len(read_remote.calls("copyto"))
    _as("admin")

    assert client.post(f"/records/images/{img.id}/full-size").status_code == 202
    assert _wait(client, img.id)["state"] == "ready"

    copies = read_remote.calls("copyto")[calls_before:]
    assert len(copies) == 1 and copies[0][1].endswith(f"{TENANT}/{STEM}/previews/f1_preview.jpg")
    fetched = client.get(f"/records/images/{img.id}/full-size/file")
    assert fetched.content == preview
    assert "f1_preview.jpg" in fetched.headers["content-disposition"]


@pytest.mark.unit
def test_a_copy_that_does_not_match_the_recorded_checksum_is_discarded(
        read_remote, client, db_session, override_projects_root):
    vol, img = _freed_volume(db_session, override_projects_root)
    read_remote.put(f"{TENANT}/{STEM}/captures/f2.jpg", b"not the same bytes")
    _as("operator")

    client.post(f"/records/images/{img.id}/full-size")
    body = _wait(client, img.id)

    assert body["state"] == "failed" and body["error"]["code"] == "sha1_differs"
    assert list(_temp(override_projects_root).iterdir()) == []
    assert client.get(f"/records/images/{img.id}/full-size/file").status_code == 404


@pytest.mark.unit
def test_a_copy_that_fails_is_reported(read_remote, client, db_session, override_projects_root):
    vol, img = _freed_volume(db_session, override_projects_root)
    read_remote.set_modes("copy-fails")
    _as("operator")

    client.post(f"/records/images/{img.id}/full-size")

    assert _wait(client, img.id)["error"]["code"] == "copy_failed"


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_reviewer_may_read_the_state_but_not_fetch(read_remote, client, db_session, override_projects_root):
    vol, img = _freed_volume(db_session, override_projects_root)
    _as("reviewer")

    body = client.get(f"/records/images/{img.id}/full-size").json()

    assert body["can_fetch"] is False and body["refusal"] == "role"
    assert client.post(f"/records/images/{img.id}/full-size").status_code == 403


@pytest.mark.unit
def test_an_image_on_the_card_is_not_fetched(read_remote, client, db_session, override_projects_root):
    vol = _volume(db_session)
    img = _image(db_session, vol, override_projects_root, "f2.jpg", jpeg())
    _run(db_session)
    _as("admin")

    response = client.post(f"/records/images/{img.id}/full-size")

    assert response.status_code == 409 and response.json()["detail"]["code"] == "on_card"


@pytest.mark.unit
@pytest.mark.parametrize("code", ["no_read_remote", "off_in_this_mode", "offsite_held"])
def test_refused_without_a_readable_offsite_copy(code, read_remote, client, db_session, override_projects_root,
                                                 monkeypatch, tmp_path):
    from app.core import config, offsite_hold, unit_mode

    vol, img = _freed_volume(db_session, override_projects_root)
    if code == "no_read_remote":
        monkeypatch.setattr(config.settings, "OFFSITE_READ_REMOTE", "")
    elif code == "off_in_this_mode":
        monkeypatch.setattr(unit_mode, "offsite_on", lambda db: False)
    else:
        monkeypatch.setattr(offsite_hold, "is_held", lambda: True)
    _as("operator")

    assert client.get(f"/records/images/{img.id}/full-size").json()["refusal"] == code
    response = client.post(f"/records/images/{img.id}/full-size")

    assert response.status_code == 409 and response.json()["detail"]["code"] == code
    assert not _temp(override_projects_root).exists() or list(_temp(override_projects_root).iterdir()) == []


@pytest.mark.unit
def test_refused_below_the_storage_reserve(read_remote, client, db_session, override_projects_root, monkeypatch):
    from app.core import config

    vol, img = _freed_volume(db_session, override_projects_root)
    monkeypatch.setattr(config.settings, "STORAGE_RESERVE_GB", 10 ** 6)
    _as("operator")

    response = client.post(f"/records/images/{img.id}/full-size")

    assert response.status_code == 507 and response.json()["detail"]["code"] == "storage_reserve"


@pytest.mark.unit
def test_a_tiff_is_not_fetched(db_session, override_projects_root):
    from app.core import full_size_fetch

    vol = _volume(db_session)
    img = _image(db_session, vol, override_projects_root, "f3.tif", b"tiff")

    assert full_size_fetch.refusal(db_session, img, "admin") == "not_displayable"


# ---------------------------------------------------------------------------
# After 24 hours, and in the storage figures
# ---------------------------------------------------------------------------

def _fetched(client, img):
    client.post(f"/records/images/{img.id}/full-size")
    assert _wait(client, img.id)["state"] == "ready"


@pytest.mark.unit
def test_after_24_hours_it_is_not_shown_and_the_sweep_removes_it(
        read_remote, client, db_session, override_projects_root):
    from app.core import full_size_fetch

    vol, img = _freed_volume(db_session, override_projects_root)
    _as("operator")
    _fetched(client, img)
    master_bytes = (read_remote.root / TENANT / STEM / "captures" / "f2.jpg").read_bytes()
    path = _temp(override_projects_root) / f"img{img.id}-capture-{_sha1(master_bytes)}.jpg"
    old = time.time() - full_size_fetch.TTL_SECONDS - 1
    os.utime(path, (old, old))

    assert client.get(f"/records/images/{img.id}/full-size/file").status_code == 404
    assert client.get(f"/records/images/{img.id}/full-size").json()["state"] == "none"
    assert full_size_fetch.sweep() == 1
    assert not path.exists()


@pytest.mark.unit
def test_the_sweep_keeps_a_fresh_file_and_a_running_fetchs_staging_file_but_not_at_startup(override_projects_root):
    from app.core import full_size_fetch

    directory = _temp(override_projects_root)
    directory.mkdir()
    fresh = directory / "img1-capture.jpg"
    fresh.write_bytes(b"x")
    staging = directory / ".img2-capture.jpg.0123abcd.part"
    staging.write_bytes(b"x")

    assert full_size_fetch.sweep() == 0
    assert full_size_fetch.sweep(at_startup=True) == 1
    assert fresh.exists() and not staging.exists()


@pytest.mark.unit
def test_the_storage_figures_count_the_temporary_files(read_remote, client, db_session, override_projects_root,
                                                       monkeypatch):
    from app.core import config

    monkeypatch.setattr(config.settings, "STORAGE_RESERVE_GB", 0)
    vol, img = _freed_volume(db_session, override_projects_root)
    _as("operator")
    assert client.get("/system/storage").json()["temporary_full_size"] == {"files": 0, "bytes": 0}

    _fetched(client, img)

    size = next(_temp(override_projects_root).iterdir()).stat().st_size
    assert client.get("/system/storage").json()["temporary_full_size"] == {"files": 1, "bytes": size}


@pytest.mark.unit
def test_deleting_the_image_removes_its_temporary_file(read_remote, client, db_session, override_projects_root):
    vol, img = _freed_volume(db_session, override_projects_root)
    _as("admin")
    _fetched(client, img)
    _set_status(db_session, img, "captured")

    assert client.delete(f"/records/images/{img.id}").status_code == 200

    assert list(_temp(override_projects_root).iterdir()) == []


@pytest.mark.unit
def test_the_integrity_scan_does_not_read_the_temporary_files_as_images(override_projects_root):
    from app.core.integrity import _iter_image_files

    directory = _temp(override_projects_root)
    directory.mkdir()
    (directory / "img1-capture.jpg").write_bytes(b"x")

    assert list(_iter_image_files(override_projects_root.resolve())) == []


@pytest.mark.unit
def test_startup_sweeps_the_temporary_files(backend_root):
    text = (backend_root / "app" / "main.py").read_text()
    assert "full_size_fetch.sweep(at_startup=True)" in text


# ---------------------------------------------------------------------------
# A cached copy belongs to the image it was fetched for, not only to its id
# ---------------------------------------------------------------------------

def _sha1(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def _restore_drops(db, img):
    """What a database restore from an earlier dump does to the image: its rows are gone, its files are not."""
    from sqlalchemy import text

    image_id = img.id
    db.execute(text("DELETE FROM offsite_objects WHERE record_image_id = :i"), {"i": image_id})
    db.execute(text("DELETE FROM record_images WHERE id = :i"), {"i": image_id})
    db.commit()
    db.expire_all()
    return image_id


def _new_freed_row(db, image_id, record_id, root, stem, name, data, *, offsite_key=None):
    """Another image given the same id after the restore: freed, with a verified offsite object of other bytes."""
    from app.models.offsite_object import OffsiteObject
    from app.models.record import RecordImage

    master = root / stem / "captures" / name
    master.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    img = RecordImage(id=image_id, record_id=record_id, filename=name, file_path=str(master), format="JPG",
                      master_freed_at=now, master_freed_bytes=len(data))
    db.add(img)
    db.commit()
    if offsite_key is not None:
        db.add(OffsiteObject(record_image_id=image_id, kind="capture", object_key=offsite_key,
                             local_sha1=_sha1(data), uploaded_at=now, verified_at=now))
        db.commit()
    db.refresh(img)
    return img


@pytest.mark.unit
def test_a_cached_copy_of_an_earlier_image_with_the_same_id_is_not_served(
        read_remote, client, db_session, override_projects_root):
    vol, img = _freed_volume(db_session, override_projects_root)
    record_id = img.record_id
    _as("operator")
    _fetched(client, img)
    earlier = client.get(f"/records/images/{img.id}/full-size/file").content
    image_id = _restore_drops(db_session, img)
    # After the restore another page is captured, freed and given the same id.
    other = jpeg(1700, 2300)
    assert other != earlier
    key = f"{TENANT}/{STEM}/captures/f9.jpg"
    read_remote.put(key, other)
    new = _new_freed_row(db_session, image_id, record_id, override_projects_root, STEM, "f9.jpg", other,
                         offsite_key=key)
    assert new.id == image_id

    assert client.get(f"/records/images/{image_id}/full-size/file").status_code == 404
    assert client.get(f"/records/images/{image_id}/full-size").json()["state"] == "none"
    assert list(_temp(override_projects_root).iterdir()) == []

    assert client.post(f"/records/images/{image_id}/full-size").status_code == 202
    assert _wait(client, image_id)["state"] == "ready"
    fetched = client.get(f"/records/images/{image_id}/full-size/file")
    assert fetched.status_code == 200 and fetched.content == other


@pytest.mark.unit
def test_a_start_does_not_take_an_earlier_images_cached_copy_for_its_own(
        read_remote, client, db_session, override_projects_root):
    vol, img = _freed_volume(db_session, override_projects_root)
    record_id = img.record_id
    _as("operator")
    _fetched(client, img)
    image_id = _restore_drops(db_session, img)
    other = jpeg(1700, 2300)
    key = f"{TENANT}/{STEM}/captures/f9.jpg"
    read_remote.put(key, other)
    _new_freed_row(db_session, image_id, record_id, override_projects_root, STEM, "f9.jpg", other, offsite_key=key)
    calls_before = len(read_remote.calls("copyto"))

    body = client.post(f"/records/images/{image_id}/full-size").json()

    assert body["state"] in ("fetching", "ready")
    assert _wait(client, image_id)["state"] == "ready"
    assert len(read_remote.calls("copyto")) == calls_before + 1


@pytest.mark.unit
def test_a_cached_copy_whose_digest_matches_is_served_without_a_fetch(
        read_remote, client, db_session, override_projects_root):
    vol, img = _freed_volume(db_session, override_projects_root)
    master_bytes = (read_remote.root / TENANT / STEM / "captures" / "f2.jpg").read_bytes()
    _as("operator")
    _fetched(client, img)
    calls_before = len(read_remote.calls("copyto"))

    for _ in range(2):
        fetched = client.get(f"/records/images/{img.id}/full-size/file")
        assert fetched.status_code == 200 and fetched.content == master_bytes
    again = client.post(f"/records/images/{img.id}/full-size")

    assert again.status_code == 202 and again.json()["state"] == "ready"
    assert len(read_remote.calls("copyto")) == calls_before
    assert [p.name for p in _temp(override_projects_root).iterdir()] == [
        f"img{img.id}-capture-{_sha1(master_bytes)}.jpg"]


@pytest.mark.unit
def test_the_testing_account_is_not_served_an_archival_page_cached_under_its_images_id(
        read_remote, client, db_session, override_projects_root):
    from app.models.collection import Collection
    from app.models.project import Project
    from app.models.record import Record

    vol, img = _freed_volume(db_session, override_projects_root)
    _as("operator")
    _fetched(client, img)
    image_id = _restore_drops(db_session, img)
    # The testing account captures after the restore; its image takes the archival image's id.
    project = Project(name="captua-testing--Pruebas", testing=True)
    db_session.add(project)
    db_session.commit()
    stem = "captua-testing-pruebas-1"
    tvol = Collection(name="Tomo de prueba", filename_stem=stem, project_id=project.id, kept_on_unit=True)
    db_session.add(tvol)
    db_session.commit()
    rec = Record(title="prueba", collection_id=tvol.id, capture_mode="single")
    db_session.add(rec)
    db_session.commit()
    testing_img = _new_freed_row(db_session, image_id, rec.id, override_projects_root, stem, "t1.jpg", jpeg(900, 1200))
    assert testing_img.id == image_id
    _as("testing")

    response = client.get(f"/records/images/{image_id}/full-size/file")

    assert response.status_code == 404
    assert client.get(f"/records/images/{image_id}/full-size").json()["state"] == "none"
    assert list(_temp(override_projects_root).iterdir()) == []
