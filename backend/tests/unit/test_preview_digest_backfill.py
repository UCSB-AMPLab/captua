"""`python -m app.core.image_upload backfill-preview-digests <stem> [--apply]` (app.core.preview_digests).

For RAW previews captured before capture recorded their sha256: one
`preview_digest` record per preview, appended to the volume's manifest,
computed from the local file and checked against the offsite SHA1 where the
preview has been uploaded. A dry run unless `--apply`; existing lines are
never rewritten.

    python -m pytest tests/unit/test_preview_digest_backfill.py

Version: 0.5.0
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.unit.test_preview_digests import STEM, TENANT, _append, _lines, _sha1, _sha256, _write

class Vol:
    """A stemmed volume with RAW captures recorded without preview digests."""

    def __init__(self, db, root: Path, stem=STEM):
        from app.models.volume import Volume
        from app.models.project import Project

        self.db = db
        self.stem = stem
        self.dir = root / stem
        for sub in ("captures", "previews", "metadata"):
            (self.dir / sub).mkdir(parents=True, exist_ok=True)
        p = db.query(Project).filter(Project.name == "P").one_or_none()
        if p is None:
            p = Project(name="P")
            db.add(p)
            db.commit()
        self.col = Volume(name=stem, project_id=p.id, filename_stem=stem)
        db.add(self.col)
        db.commit()
        self.n = 0
        self.manifest = self.dir / "metadata" / "manifest.jsonl"

    def image(self, ext="cr2", preview=True, capture_id=True, current=True, status="approved"):
        from app.models.record import Record, RecordImage

        self.n += 1
        name = f"{self.stem}-img_{self.n:04d}_c0.{ext}"
        master = self.dir / "captures" / name
        data = _write(master, f"master {name}".encode())
        rec = Record(title=name, volume_id=self.col.id, status=status, sequence=self.n, capture_mode="single")
        self.db.add(rec)
        self.db.commit()
        cid = f"cap-{self.n}" if capture_id else None
        img = RecordImage(record_id=rec.id, capture_id=cid, role="single", filename=name,
                          file_path=str(master), format=ext, is_current=current)
        self.db.add(img)
        self.db.commit()
        if cid:
            _append(self.dir, {"capture_id": cid, "files": [
                {"role": "single", "relative_path": f"captures/{name}", "sha256": _sha256(data)}]})
        pdata = None
        if preview:
            pdata = _write(self.dir / "previews" / f"{Path(name).stem}_preview.jpg", f"preview {name}".encode())
        return img, pdata

    def preview_path(self, img) -> Path:
        return self.dir / "previews" / f"{Path(img.filename).stem}_preview.jpg"

    def offsite(self, img, data):
        from app.models.offsite_object import OffsiteObject
        now = datetime.now(timezone.utc)
        self.db.add(OffsiteObject(record_image_id=img.id, kind="preview",
                                  object_key=f"{TENANT}/{self.stem}/previews/{self.preview_path(img).name}",
                                  local_sha1=_sha1(data), uploaded_at=now, verified_at=now))
        self.db.commit()


@pytest.fixture
def vol(db_session, override_projects_root):
    return Vol(db_session, override_projects_root)


def _backfill(db, stem=STEM, apply=False):
    from app.core.preview_digests import backfill_preview_digests
    return backfill_preview_digests(db, stem, apply=apply)


@pytest.mark.unit
def test_a_dry_run_reports_and_writes_nothing(vol, db_session):
    img, data = vol.image()
    before = vol.manifest.read_bytes()
    report = _backfill(db_session)
    assert report["applied"] is False
    assert [e["image_id"] for e in report["backfilled"]] == [img.id]
    assert report["backfilled"][0]["sha256"] == _sha256(data)
    assert vol.manifest.read_bytes() == before


@pytest.mark.unit
def test_apply_appends_one_record_per_preview_and_rewrites_nothing(vol, db_session):
    current, cdata = vol.image()
    old, odata = vol.image(current=False)
    vol.image(ext="jpg", preview=False)  # not a RAW: nothing to do
    before = vol.manifest.read_bytes()

    report = _backfill(db_session, apply=True)

    after = vol.manifest.read_bytes()
    assert after.startswith(before)
    added = [json.loads(l) for l in after[len(before):].decode().splitlines()]
    assert sorted(r["image_id"] for r in added) == sorted([current.id, old.id])
    rec = next(r for r in added if r["image_id"] == current.id)
    p = vol.preview_path(current)
    assert rec["record_type"] == "preview_digest"
    assert rec["capture_id"] == current.capture_id
    assert rec["backfilled"] is True
    datetime.fromisoformat(rec["computed_at"])
    assert rec["files"] == [{"role": "single_preview", "relative_path": f"previews/{p.name}",
                             "bytes": len(cdata), "mimetype": "image/jpeg", "sha256": _sha256(cdata)}]
    assert report["applied"] is True and len(report["backfilled"]) == 2


@pytest.mark.unit
def test_after_a_backfill_the_index_holds_the_preview_digest(vol, db_session, override_projects_root):
    from app.core.integrity import build_fixity_index

    img, data = vol.image()
    _backfill(db_session, apply=True)
    index = build_fixity_index(override_projects_root.resolve())
    assert index.expected(img.capture_id, None, vol.preview_path(img).resolve()) == _sha256(data)


@pytest.mark.unit
def test_a_second_run_finds_nothing_to_do(vol, db_session):
    vol.image()
    _backfill(db_session, apply=True)
    before = vol.manifest.read_bytes()
    report = _backfill(db_session, apply=True)
    assert report["backfilled"] == [] and report["already_recorded"] == 1
    assert vol.manifest.read_bytes() == before


@pytest.mark.unit
def test_a_preview_recorded_at_capture_is_left_alone(vol, db_session):
    img, data = vol.image()
    _append(vol.dir, {"capture_id": img.capture_id, "files": [
        {"role": "single_preview", "relative_path": f"previews/{vol.preview_path(img).name}",
         "sha256": _sha256(data)}]})
    report = _backfill(db_session, apply=True)
    assert report["backfilled"] == [] and report["already_recorded"] == 1


@pytest.mark.unit
def test_an_uploaded_preview_whose_sha1_matches_is_backfilled(vol, db_session):
    img, data = vol.image()
    vol.offsite(img, data)
    report = _backfill(db_session, apply=True)
    assert [e["image_id"] for e in report["backfilled"]] == [img.id]
    assert report["backfilled"][0]["checked_against_offsite"] is True


@pytest.mark.unit
def test_an_uploaded_preview_whose_file_has_changed_is_reported_not_backfilled(vol, db_session):
    img, data = vol.image()
    vol.offsite(img, data)
    vol.preview_path(img).write_bytes(b"changed since the upload")
    before = vol.manifest.read_bytes()
    report = _backfill(db_session, apply=True)
    assert report["backfilled"] == []
    [entry] = report["sha1_differs"]
    assert entry["image_id"] == img.id
    assert entry["offsite_sha1"] == _sha1(data)
    assert entry["local_sha1"] == _sha1(b"changed since the upload")
    assert vol.manifest.read_bytes() == before


@pytest.mark.unit
def test_a_freed_preview_is_reported(vol, db_session):
    """record_images.preview_freed_at, set by freeing (app.core.offsite_free), as the row reads now."""
    from sqlalchemy import text

    img, _ = vol.image()
    image_id = img.id
    vol.preview_path(img).unlink()
    db_session.execute(text("UPDATE record_images SET preview_freed_at = :t, preview_freed_bytes = 10 "
                            "WHERE id = :id"), {"t": datetime.now(timezone.utc), "id": image_id})
    db_session.commit()
    report = _backfill(db_session, apply=True)
    assert [e["image_id"] for e in report["freed"]] == [image_id]
    assert report["backfilled"] == [] and report["missing"] == []


@pytest.mark.unit
def test_a_preview_freed_before_its_state_is_read_is_reported_freed(vol, db_session, monkeypatch):
    img, _ = vol.image()
    image_id = img.id
    vol.preview_path(img).unlink()
    _change_before_the_state_read(
        monkeypatch, db_session, image_id,
        "UPDATE record_images SET preview_freed_at = '2026-10-24 00:00:00', preview_freed_bytes = 10 "
        "WHERE id = :id")
    report = _backfill(db_session, apply=True)
    assert [e["image_id"] for e in report["freed"]] == [image_id]
    assert report["missing"] == []


@pytest.mark.unit
def test_a_freed_master_with_its_preview_on_the_card_is_backfilled(vol, db_session):
    from sqlalchemy import text

    img, data = vol.image()
    Path(img.file_path).unlink()
    db_session.execute(text("UPDATE record_images SET master_freed_at = :t, master_freed_bytes = 10 "
                            "WHERE id = :id"), {"t": datetime.now(timezone.utc), "id": img.id})
    db_session.commit()
    report = _backfill(db_session, apply=True)
    assert [e["sha256"] for e in report["backfilled"]] == [_sha256(data)]


@pytest.mark.unit
def test_a_missing_preview_file_is_reported(vol, db_session):
    img, _ = vol.image(preview=False)
    report = _backfill(db_session, apply=True)
    assert [e["image_id"] for e in report["missing"]] == [img.id]


@pytest.mark.unit
def test_an_image_with_no_capture_id_is_reported(vol, db_session):
    img, _ = vol.image(capture_id=False)
    report = _backfill(db_session, apply=True)
    assert [e["image_id"] for e in report["no_capture_id"]] == [img.id]
    assert report["backfilled"] == []


@pytest.mark.unit
def test_only_the_named_volume_is_backfilled(vol, db_session, override_projects_root):
    other = Vol(db_session, override_projects_root, stem="co-test-other")
    other.image()
    img, _ = vol.image()
    report = _backfill(db_session, apply=True)
    assert [e["image_id"] for e in report["backfilled"]] == [img.id]
    assert len(_lines(other.manifest)) == 1


@pytest.mark.unit
def test_an_unknown_stem_is_refused(db_session):
    with pytest.raises(ValueError):
        _backfill(db_session, stem="no-such-stem")


@pytest.mark.unit
def test_apply_is_logged(vol, db_session):
    from app.models.system_log import SystemLog
    vol.image()
    _backfill(db_session, apply=True)
    row = db_session.query(SystemLog).filter(SystemLog.action == "preview_digests_backfilled").one()
    assert row.subject == STEM and "backfilled=1" in row.detail


@pytest.mark.unit
def test_the_command_line(vol, db_session, capsys):
    from app.core.image_upload import main

    img, _ = vol.image()
    before = vol.manifest.read_bytes()
    assert main(["backfill-preview-digests", STEM]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["applied"] is False and [e["image_id"] for e in out["backfilled"]] == [img.id]
    assert vol.manifest.read_bytes() == before
    assert main(["backfill-preview-digests", STEM, "--apply"]) == 0
    assert len(_lines(vol.manifest)) == 2
    assert main(["backfill-preview-digests", "no-such-stem"]) == 2


# ---------------------------------------------------------------------------
# The row is read again before and after the hash, and only that read counts
# ---------------------------------------------------------------------------

def _change_before_the_state_read(monkeypatch, db, image_id, sql):
    """Run `sql` on the image's row, on another connection, just before the backfill first reads its state."""
    from sqlalchemy import text
    import app.core.image_upload_rows as iur

    real = iur._image_state
    done = []

    def change_then_read(session, iid):
        if iid == image_id and not done:
            done.append(iid)
            # On a connection of its own, as another process's write: the
            # backfill's session is not expired, so its objects stay stale.
            with db.get_bind().begin() as conn:
                conn.execute(text(sql), {"id": image_id})
        return real(session, iid)

    monkeypatch.setattr(iur, "_image_state", change_then_read)


@pytest.mark.unit
def test_an_image_deleted_before_its_state_is_read_is_reported(vol, db_session, monkeypatch):
    img, _ = vol.image()
    image_id = img.id
    before = vol.manifest.read_bytes()
    _change_before_the_state_read(monkeypatch, db_session, image_id, "DELETE FROM record_images WHERE id = :id")
    report = _backfill(db_session, apply=True)
    assert report["backfilled"] == []
    assert [e["image_id"] for e in report["changed"]] == [image_id]
    assert vol.manifest.read_bytes() == before


@pytest.mark.unit
def test_an_image_moved_out_before_its_state_is_read_is_reported(vol, db_session, monkeypatch, override_projects_root):
    other = Vol(db_session, override_projects_root, stem="co-test-other")
    img, _ = vol.image()
    before = vol.manifest.read_bytes()
    _change_before_the_state_read(
        monkeypatch, db_session, img.id,
        f"UPDATE records SET volume_id = {other.col.id} "
        "WHERE id = (SELECT record_id FROM record_images WHERE id = :id)")
    report = _backfill(db_session, apply=True)
    assert report["backfilled"] == []
    assert [e["image_id"] for e in report["changed"]] == [img.id]
    assert vol.manifest.read_bytes() == before


@pytest.mark.unit
def test_the_path_and_capture_id_come_from_the_fresh_row(vol, db_session, monkeypatch):
    """A row renamed before its state is read is backfilled at its new name, under its current capture id."""
    img, data = vol.image()
    new_master = vol.dir / "captures" / f"{STEM}-img_0099_c0.cr2"
    vol.preview_path(img).rename(vol.dir / "previews" / f"{STEM}-img_0099_c0_preview.jpg")
    _change_before_the_state_read(
        monkeypatch, db_session, img.id,
        f"UPDATE record_images SET file_path = '{new_master}', capture_id = 'cap-fresh' WHERE id = :id")
    report = _backfill(db_session, apply=True)
    [entry] = report["backfilled"]
    assert entry["relative_path"] == f"previews/{STEM}-img_0099_c0_preview.jpg"
    rec = _lines(vol.manifest)[-1]
    assert rec["capture_id"] == "cap-fresh"
    assert rec["files"][0]["relative_path"] == f"previews/{STEM}-img_0099_c0_preview.jpg"
    assert rec["files"][0]["sha256"] == _sha256(data)


@pytest.mark.unit
def test_an_image_changed_while_its_preview_is_hashed_is_reported(vol, db_session, monkeypatch):
    from sqlalchemy import text
    import app.core.image_upload_keys as iuk

    img, _ = vol.image()
    real = iuk.stable_digests

    def hash_then_move(path):
        out = real(path)
        db_session.execute(text("UPDATE record_images SET file_path = 'elsewhere.cr2' WHERE id = :id"),
                           {"id": img.id})
        db_session.commit()
        return out

    monkeypatch.setattr(iuk, "stable_digests", hash_then_move)
    report = _backfill(db_session, apply=True)
    assert report["backfilled"] == []
    assert [e["image_id"] for e in report["changed"]] == [img.id]


# ---------------------------------------------------------------------------
# Outcomes the tests above do not reach
# ---------------------------------------------------------------------------

def _outcomes(report) -> dict:
    """Image ids per reported list, and the count of those already recorded."""
    keys = ("backfilled", "no_capture_id", "freed", "missing", "outside_volume",
            "unreadable", "changed", "sha1_differs")
    return {**{k: [e["image_id"] for e in report[k]] for k in keys},
            "already_recorded": report["already_recorded"]}


def _only(key, ids, already=0) -> dict:
    out = {k: [] for k in ("backfilled", "no_capture_id", "freed", "missing", "outside_volume",
                           "unreadable", "changed", "sha1_differs")}
    out[key] = ids
    out["already_recorded"] = already
    return out


@pytest.mark.unit
def test_a_jpeg_master_is_not_considered(vol, db_session):
    vol.image(ext="jpg", preview=False)
    assert _outcomes(_backfill(db_session)) == _only("backfilled", [])


@pytest.mark.unit
def test_an_image_whose_fresh_path_is_no_longer_raw_is_reported_changed(vol, db_session, monkeypatch):
    img, _ = vol.image()
    _change_before_the_state_read(
        monkeypatch, db_session, img.id,
        f"UPDATE record_images SET file_path = '{vol.dir / 'captures' / 'x.jpg'}' WHERE id = :id")
    assert _outcomes(_backfill(db_session)) == _only("changed", [img.id])


@pytest.mark.unit
def test_a_master_outside_the_storage_roots_is_reported_outside_the_volume(vol, db_session, tmp_path):
    img, _ = vol.image()
    outside = tmp_path / "elsewhere" / "captures" / "x.cr2"
    outside.parent.mkdir(parents=True)
    outside.write_bytes(b"x")
    img.file_path = str(outside)
    db_session.commit()
    report = _backfill(db_session)
    assert _outcomes(report) == _only("outside_volume", [img.id])
    assert "path" not in report["outside_volume"][0]


@pytest.mark.unit
def test_a_preview_in_another_volume_is_reported_outside_the_volume(vol, db_session, override_projects_root):
    other = Vol(db_session, override_projects_root, stem="co-test-other")
    img, _ = vol.image()
    name = Path(img.filename).name
    (other.dir / "captures" / name).write_bytes(b"m")
    (other.dir / "previews" / f"{Path(name).stem}_preview.jpg").write_bytes(b"p")
    img.file_path = str(other.dir / "captures" / name)
    db_session.commit()
    report = _backfill(db_session)
    assert _outcomes(report) == _only("outside_volume", [img.id])
    assert report["outside_volume"][0]["path"].endswith(f"co-test-other/previews/{Path(name).stem}_preview.jpg")


@pytest.mark.unit
def test_a_preview_whose_bytes_change_while_read_is_reported_unreadable(vol, db_session, monkeypatch):
    import app.core.image_upload_keys as iuk

    img, _ = vol.image()
    monkeypatch.setattr(iuk, "stable_digests", lambda path: None)
    before = vol.manifest.read_bytes()
    report = _backfill(db_session, apply=True)
    assert _outcomes(report) == _only("unreadable", [img.id])
    assert vol.manifest.read_bytes() == before


@pytest.mark.unit
def test_a_preview_replaced_by_another_file_while_read_is_reported_unreadable(vol, db_session, monkeypatch):
    import app.core.image_upload_keys as iuk

    img, _ = vol.image()
    real = iuk.stable_digests

    def hash_then_replace(path):
        out = real(path)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(path.read_bytes())
        tmp.replace(path)
        return out

    monkeypatch.setattr(iuk, "stable_digests", hash_then_replace)
    assert _outcomes(_backfill(db_session)) == _only("unreadable", [img.id])


@pytest.mark.unit
def test_a_preview_that_cannot_be_stat_ed_is_reported_unreadable(vol, db_session, monkeypatch):
    import app.core.image_upload_keys as iuk

    img, _ = vol.image()
    preview = vol.preview_path(img)

    real = iuk.stable_digests

    def hash_then_remove(path):
        out = real(path)
        preview.unlink()
        return out

    monkeypatch.setattr(iuk, "stable_digests", hash_then_remove)
    assert _outcomes(_backfill(db_session)) == _only("unreadable", [img.id])


@pytest.mark.unit
def test_the_report_and_log_line_of_a_mixed_volume(vol, db_session):
    """Every list in one run, in image order, and the counts in the logged detail."""
    from app.models.system_log import SystemLog

    ok, _ = vol.image()
    gone, _ = vol.image(preview=False)
    nocap, _ = vol.image(capture_id=False)
    report = _backfill(db_session, apply=True)
    assert _outcomes(report) == {**_only("backfilled", [ok.id]), "missing": [gone.id],
                                 "no_capture_id": [nocap.id]}
    assert set(report) == {"stem", "applied", "backfilled", "already_recorded", "no_capture_id", "freed",
                           "missing", "outside_volume", "unreadable", "changed", "sha1_differs"}
    assert set(report["backfilled"][0]) == {"image_id", "record_id", "current", "path", "relative_path",
                                            "sha256", "bytes", "checked_against_offsite"}
    [log] = db_session.query(SystemLog).filter(SystemLog.action == "preview_digests_backfilled").all()
    assert log.detail == ("backfilled=1 already_recorded=0 sha1_differs=0 freed=0 missing=1 "
                          "unreadable=0 changed=0")
