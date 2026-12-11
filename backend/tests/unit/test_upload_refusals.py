"""POST /records/{id}/images: what it refuses, in which order, and what a failure leaves.

The refusals that come before any file is written: a record that does not
exist (404), an excluded record (409, pinned in
test_upload_into_stem_layout.py), a record outside every volume or in a
volume without a stem (409, ibid.), a content type that is not an image
(400) and a declared size over the cap (413). The type is checked before
the size. A body over the cap that declares no size is refused while it is
streamed (413), and its partial file unlinked; a save that fails otherwise
is a 500, logged, with its file unlinked. A thumbnail that cannot be made
is logged at WARNING under the name the client sent, and the upload is
stored without one. A commit that fails unlinks the file and its thumbnail
and is a 500; a file or a thumbnail that cannot be unlinked then is logged
at WARNING with its path, and the answer is the same 500. An upload whose name has no image suffix
is stored under the suffix of its content type.

The volume and the record are those of test_upload_in_manifest.py.

    python -m pytest tests/unit/test_upload_refusals.py

Version: 0.5.0
"""

import logging

import pytest

from tests.unit.test_upload_in_manifest import (  # noqa: F401  (fixtures)
    STEM, _jpeg, _record, _records_data_dir, volume,
)
from tests.unit.test_volume_layout_by_stem import _as_admin, capture_settings, data_dir  # noqa: F401


def _captures(root):
    d = root / STEM / "captures"
    return sorted(p.name for p in d.iterdir()) if d.exists() else []


def _images(db):
    from app.models.record import RecordImage
    db.expire_all()
    return db.query(RecordImage).count()


@pytest.mark.unit
def test_a_missing_record_is_a_404(client, db_session, capture_settings, override_projects_root, volume):
    resp = _as_admin(client).post("/records/999999/images", files={"file": ("p.jpg", _jpeg(), "image/jpeg")})

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Record not found"


@pytest.mark.unit
def test_a_content_type_that_is_not_an_image_is_refused_before_anything_is_written(
        client, db_session, capture_settings, override_projects_root, volume):
    rec = _record(db_session, volume)

    resp = _as_admin(client).post(f"/records/{rec.id}/images", files={"file": ("p.pdf", b"%PDF", "application/pdf")})

    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"].startswith("Invalid file type. Allowed: ")
    assert _captures(override_projects_root) == []
    assert _images(db_session) == 0


@pytest.mark.unit
def test_a_declared_size_over_the_cap_is_refused_before_anything_is_written(
        client, db_session, capture_settings, override_projects_root, volume, monkeypatch):
    from app.api import records_images
    rec = _record(db_session, volume)
    monkeypatch.setattr(records_images.settings, "MAX_UPLOAD_BYTES", 10)

    resp = _as_admin(client).post(f"/records/{rec.id}/images", files={"file": ("p.jpg", _jpeg(), "image/jpeg")})

    assert resp.status_code == 413, resp.text
    assert resp.json()["detail"] == "File too large. Maximum size is 10 bytes"
    assert _captures(override_projects_root) == []
    assert _images(db_session) == 0


@pytest.mark.unit
def test_the_type_is_checked_before_the_size(client, db_session, capture_settings, override_projects_root, volume,
                                             monkeypatch):
    from app.api import records_images
    rec = _record(db_session, volume)
    monkeypatch.setattr(records_images.settings, "MAX_UPLOAD_BYTES", 1)

    resp = _as_admin(client).post(f"/records/{rec.id}/images", files={"file": ("p.pdf", b"%PDF", "application/pdf")})

    assert resp.status_code == 400, resp.text


@pytest.mark.unit
def test_a_body_over_the_cap_is_refused_while_streamed_and_its_partial_file_unlinked(
        client, db_session, capture_settings, override_projects_root, volume, monkeypatch):
    from app.api import records_images
    rec = _record(db_session, volume)

    def too_large(src, dest, max_bytes):
        dest.write_bytes(b"partial")
        raise records_images._UploadTooLarge()

    monkeypatch.setattr(records_images, "_save_upload_capped", too_large)

    resp = _as_admin(client).post(f"/records/{rec.id}/images", files={"file": ("p.jpg", _jpeg(), "image/jpeg")})

    assert resp.status_code == 413, resp.text
    assert resp.json()["detail"] == f"File too large. Maximum size is {records_images.settings.MAX_UPLOAD_BYTES} bytes"
    assert _captures(override_projects_root) == []


@pytest.mark.unit
def test_a_save_that_fails_is_a_500_and_its_file_unlinked(client, db_session, capture_settings,
                                                          override_projects_root, volume, monkeypatch, caplog):
    from app.api import records_images
    rec = _record(db_session, volume)

    def fails(src, dest, max_bytes):
        dest.write_bytes(b"partial")
        raise OSError("no space")

    monkeypatch.setattr(records_images, "_save_upload_capped", fails)

    with caplog.at_level(logging.ERROR, logger="app.api.records"):
        resp = _as_admin(client).post(f"/records/{rec.id}/images", files={"file": ("p.jpg", _jpeg(), "image/jpeg")})

    assert resp.status_code == 500, resp.text
    assert resp.json()["detail"] == "Failed to save file"
    assert _captures(override_projects_root) == []
    assert any("Failed to save uploaded file: no space" in r.getMessage() for r in caplog.records)


@pytest.mark.unit
def test_a_failed_commit_logs_a_file_it_cannot_unlink(client, db_session, capture_settings, override_projects_root,
                                                     volume, monkeypatch, caplog):
    from pathlib import Path
    rec = _record(db_session, volume)
    real_commit, real_unlink = db_session.commit, Path.unlink

    def failing_commit():
        raise RuntimeError("disk full at commit")

    def unlink(self, missing_ok=False):
        if self.parent.name == "captures":
            raise OSError("busy")
        return real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(db_session, "commit", failing_commit)
    monkeypatch.setattr(Path, "unlink", unlink)

    with caplog.at_level(logging.WARNING, logger="app.api.records"):
        resp = _as_admin(client).post(f"/records/{rec.id}/images", files={"file": ("p.jpg", _jpeg(), "image/jpeg")})

    monkeypatch.setattr(db_session, "commit", real_commit)
    assert resp.status_code == 500, resp.text
    assert resp.json()["detail"] == "Failed to save image record"
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(m.startswith("Upload not recorded and its file could not be unlinked, left on disk: ")
               and m.endswith(": busy") for m in warnings), warnings
    assert _captures(override_projects_root) == [f"{STEM}-img_0001_c0.jpg"]


@pytest.mark.unit
def test_a_thumbnail_that_cannot_be_made_is_logged_and_the_upload_stored_without_one(
        client, db_session, capture_settings, override_projects_root, volume, monkeypatch, caplog):
    from app.api import records_images
    from app.models.record import RecordImage
    rec = _record(db_session, volume)

    def fails(file_path, thumbnails_dir):
        raise OSError("cannot decode")

    monkeypatch.setattr(records_images, "generate_thumbnail", fails)

    with caplog.at_level(logging.WARNING, logger="app.api.records"):
        resp = _as_admin(client).post(f"/records/{rec.id}/images", files={"file": ("p.jpg", _jpeg(), "image/jpeg")})

    assert resp.status_code == 200, resp.text
    assert (resp.json()["filename"], resp.json()["thumbnail_path"]) == (f"{STEM}-img_0001_c0.jpg", None)
    db_session.expire_all()
    (row,) = db_session.query(RecordImage).all()
    assert (row.record_id, row.filename, row.thumbnail_path) == (rec.id, f"{STEM}-img_0001_c0.jpg", None)
    assert _captures(override_projects_root) == [f"{STEM}-img_0001_c0.jpg"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert "Failed to generate thumbnail for p.jpg: cannot decode" in warnings, warnings


@pytest.mark.unit
def test_a_failed_commit_logs_a_thumbnail_it_cannot_unlink(client, db_session, capture_settings,
                                                          override_projects_root, volume, monkeypatch, caplog):
    from app.api import records_images
    rec = _record(db_session, volume)
    real_commit = db_session.commit
    thumbnails = []

    def failing_commit():
        raise RuntimeError("disk full at commit")

    def delete_thumbnail(path):
        thumbnails.append(path)
        raise OSError("busy")

    monkeypatch.setattr(db_session, "commit", failing_commit)
    monkeypatch.setattr(records_images, "delete_thumbnail", delete_thumbnail)

    with caplog.at_level(logging.WARNING, logger="app.api.records"):
        resp = _as_admin(client).post(f"/records/{rec.id}/images", files={"file": ("p.jpg", _jpeg(), "image/jpeg")})

    monkeypatch.setattr(db_session, "commit", real_commit)
    assert resp.status_code == 500, resp.text
    assert resp.json()["detail"] == "Failed to save image record"
    (thumbnail,) = thumbnails
    assert thumbnail and thumbnail.endswith(".jpg")
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert (f"Upload not recorded and its thumbnail could not be unlinked, left on disk: {thumbnail}: busy"
            in warnings), warnings
    assert not any("its file could not be unlinked" in m for m in warnings), warnings
    assert _captures(override_projects_root) == []
    assert _images(db_session) == 0
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert any(r.getMessage() == "Failed to persist image record: disk full at commit" and r.exc_info
               for r in errors), [r.getMessage() for r in errors]


@pytest.mark.unit
@pytest.mark.parametrize("name,ctype,suffix", [
    ("scan.TIFF", "image/tiff", ".tiff"),
    ("scan.bin", "image/png", ".png"),
])
def test_an_upload_is_stored_under_its_own_suffix_or_its_types(client, db_session, capture_settings,
                                                               override_projects_root, volume, name, ctype, suffix):
    rec = _record(db_session, volume)

    resp = _as_admin(client).post(f"/records/{rec.id}/images", files={"file": (name, _jpeg(), ctype)})

    assert resp.status_code == 200, resp.text
    assert resp.json()["filename"] == f"{STEM}-img_0001_c0{suffix}"
