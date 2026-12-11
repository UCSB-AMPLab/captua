"""The volume layout migration's whole effect on real layouts, pinned before its functions were split (NEH-276).

Each test builds a layout under the per-test projects root, runs
migrate_volume_layout as a unit runs it, and compares everything the run
leaves with what the code left before the split, kept in
tests/fixtures/volume_layout_characterization/<name>.json: the report, every
file under the root with its bytes, every image row, the journal and the
other files in the data directory, and each line logged. The layouts reach
the branches the other volume layout tests leave out: rows outside the
storage or the projects root, a stem the model refuses, a row stored
through another spelling of its directory, freed masters and previews,
a `<stem>/` that holds a colour card's files and a stale `.part`, journals
replayed after rows, files and names changed under them, moves that fail,
the pending sidecars in every state the retry handles, and manifests that
cannot be read or written.

Paths are written `<root>` (the projects root), `<data>` (the data
directory) and `<tmp>` (the directory holding both), and the time a
relocation record carries `<time>`. With CAPTUA_WRITE_GOLDEN=1 the files
are written instead of compared: only for a change of behaviour that is
meant, never to make a refactor pass.

Version: 0.5.0
"""

import hashlib
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import text

from tests.unit.test_volume_layout_by_stem import STEMS, capture_settings, data_dir, legacy  # noqa: F401

GOLDEN = Path(__file__).resolve().parent.parent / "fixtures" / "volume_layout_characterization"
FREED = datetime(2026, 11, 1)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _Snap:
    """Collects the state after each run of one test and compares it with, or writes, the golden file."""

    def __init__(self, name, db, root: Path, data: Path, caplog):
        self.name, self.db, self.root, self.data, self.caplog = name, db, root, data, caplog
        self.states = []
        self.tmp = root.parent

    def norm(self, value):
        if isinstance(value, str):
            for path, mark in ((self.root, "<root>"), (self.data, "<data>"), (self.tmp, "<tmp>")):
                value = value.replace(str(path.resolve()), mark).replace(str(path), mark)
            return re.sub(r'"relocated_at": "[^"]*"', '"relocated_at": "<time>"', value)
        if isinstance(value, dict):
            return {self.norm(str(k)): self.norm(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.norm(v) for v in value]
        return value

    def _files(self, base: Path) -> dict:
        out = {}
        for p in sorted(base.rglob("*")):
            if p.is_file():
                text = p.read_bytes().decode("utf-8", errors="replace")
                if p.name == "volume-layout.missing-records":
                    memo = json.loads(text)
                    memo["fingerprint"] = [entry[0] for entry in memo.get("fingerprint", [])]
                    text = json.dumps(memo, sort_keys=True)
                out[str(p.relative_to(base))] = text
            elif p.is_dir() and not any(p.iterdir()):
                out[str(p.relative_to(base)) + "/"] = None
        return out

    def take(self, label: str, report=None, error=None):
        from app.models.record import RecordImage

        self.db.expire_all()
        rows = [[i.id, i.file_path, i.filename, i.thumbnail_path, i.capture_id]
                for i in self.db.query(RecordImage).order_by(RecordImage.id).all()]
        log = [[r.levelname, r.name, r.getMessage()] for r in self.caplog.records]
        self.caplog.clear()
        self.states.append(self.norm({"label": label, "report": report, "error": error, "rows": rows,
                                      "files": self._files(self.root), "data": self._files(self.data),
                                      "log": log}))

    def check(self):
        path = GOLDEN / f"{self.name}.json"
        got = json.loads(json.dumps(self.states))
        if os.environ.get("CAPTUA_WRITE_GOLDEN") == "1":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(got, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
            return
        expected = json.loads(path.read_text(encoding="utf-8"))
        assert len(got) == len(expected)
        for g, e in zip(got, expected):
            for key in ("label", "error", "report", "rows", "files", "data", "log"):
                assert g[key] == e[key], f"{g['label']}: {key}"


@pytest.fixture
def snap(request, db_session, override_projects_root, data_dir, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    s = _Snap(request.node.name.removeprefix("test_"), db_session, override_projects_root, data_dir, caplog)
    yield s
    s.check()


def _run(vl, db, snap, label, **kw):
    try:
        report = vl.migrate_volume_layout(db, **kw)
    except Exception as e:  # pinned as the exception's type and message
        db.rollback()
        snap.take(label, error=f"{type(e).__name__}: {e}")
        return None
    snap.take(label, report=report)
    return report


def _volume(db, project, stem, name=None):
    from app.models.volume import Volume

    c = Volume(name=name or stem, project_id=project.id, filename_stem=stem)
    db.add(c)
    db.commit()
    return c


def _image(db, volume, path: Path, data=None, thumb=None, capture_id=None, **kw):
    from app.models.record import Record, RecordImage

    rec = Record(title="r", volume_id=volume.id, status="captured", capture_mode="single")
    db.add(rec)
    db.commit()
    if data is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    img = RecordImage(record_id=rec.id, filename=path.name, file_path=str(path), thumbnail_path=thumb,
                      capture_id=capture_id, format=path.suffix.lstrip(".").lower(), role="single", **kw)
    db.add(img)
    db.commit()
    return img


def _freed(**kw):
    out = {"master_freed_at": FREED, "master_freed_bytes": 1}
    if kw.get("preview"):
        out.update(preview_freed_at=FREED, preview_freed_bytes=1)
    return out


# ---------------------------------------------------------------------------
# The legacy layout: dry run, run, second run
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_legacy_layout_with_a_clash_a_buffer_and_freed_masters(db_session, legacy, snap):
    """The legacy layout, plus a capture whose name is taken in the target, a JPEG with its `.raw` buffer, and freed masters."""
    import app.core.volume_layout as vl
    from app.models.record import RecordImage

    root = legacy["root"]
    shared = legacy["shared"]
    i2 = db_session.get(RecordImage, legacy["i2"].id)
    i2.capture_id = "cap-0002"
    db_session.commit()
    (root / "proj" / "metadata" / "manifest.jsonl").write_text(
        json.dumps({"capture_id": "cap-0002", "files": [
            {"relative_path": "fondo_a/images/main/IMG_0002.jpg", "sha256": _sha(b"bytes of IMG_0002.jpg")}]}) + "\n"
        + json.dumps({"capture_id": "cap-f1", "files": [
            {"relative_path": "fondo_a/images/main/F1.CR2", "sha256": _sha(b"freed one")}]}) + "\n")
    target = root / STEMS["a2"] / "captures"
    target.mkdir(parents=True)
    (target / "IMG_0002.jpg").write_bytes(b"unrelated")
    # A JPEG with its `.raw` buffer.
    _image(db_session, legacy["a1"], shared / "J1.jpg", b"jpeg one")
    (shared / "J1.raw").write_bytes(b"buffer one")
    # A freed RAW master whose preview was kept, and one whose preview was freed too.
    (shared / "F1_preview.jpg").write_bytes(b"kept preview")
    _image(db_session, legacy["a1"], shared / "F1.CR2", capture_id="cap-f1", **_freed())
    _image(db_session, legacy["a1"], shared / "F2.CR2", **_freed(preview=True))

    _run(vl, db_session, snap, "dry run", dry_run=True)
    _run(vl, db_session, snap, "run")
    _run(vl, db_session, snap, "second run")


# ---------------------------------------------------------------------------
# Planning: rows it passes over, and a `<stem>/` that holds a colour card
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_rows_the_plan_passes_over_and_a_stem_dir_with_a_colour_card(db_session, capture_settings, snap):
    import app.core.volume_layout as vl
    from app.models.colour_card import ColourCardSet, ColourCardShot
    from app.models.project import Project

    root = snap.root
    proj = Project(name="Proj")
    db_session.add(proj)
    db_session.commit()
    vol = _volume(db_session, proj, "xx-test-c1", "Uno")
    main = root / "proj" / "uno" / "images" / "main"
    # Outside every storage root, and inside the data directory but not the projects root.
    _image(db_session, vol, Path(f"{root}/../elsewhere/out.jpg"))
    _image(db_session, vol, Path(f"{root}/../data/uploads/up.jpg"), b"upload")
    # Already in its captures/, stored through another spelling of the directory.
    _image(db_session, vol, Path(f"{root}/xx-test-c1/captures/../captures/same.jpg"), b"same")
    # A freed RAW master whose preview was freed too: nothing on disk.
    _image(db_session, vol, main / "P1.CR2", capture_id=None, **_freed(preview=True))
    # A page to move, with a thumbnail.
    (root / "proj" / "uno" / "images" / "thumbnails").mkdir(parents=True)
    (root / "proj" / "uno" / "images" / "thumbnails" / "m1_thumb.jpg").write_bytes(b"thumb m1")
    _image(db_session, vol, main / "M1.jpg", b"m1",
           thumb=str(root / "proj" / "uno" / "images" / "thumbnails" / "m1_thumb.jpg"))
    # The target holds a JPEG colour card shot and its `.raw` buffer, a stale manifest
    # part, a writer's temporary file and generated thumbnails no row owns.
    card = ColourCardSet(volume_id=vol.id, number=1, outcome="taken", capture_mode="single", cameras=[],
                         opened_at=FREED, completed_at=FREED, after_image_id=0)
    db_session.add(card)
    db_session.commit()
    cal = root / "xx-test-c1" / "calibration"
    cal.mkdir(parents=True)
    (cal / "card_c0.jpg").write_bytes(b"card")
    (cal / "card_c0.raw").write_bytes(b"card buffer")
    db_session.add(ColourCardShot(set_id=card.id, camera_index=0, capture_id="k0", filename="card_c0.jpg",
                                  file_path=str(cal / "card_c0.jpg"), sha256=_sha(b"card"), captured_at=FREED))
    db_session.commit()
    (root / "xx-test-c1" / "metadata").mkdir()
    (root / "xx-test-c1" / "metadata" / "manifest.jsonl.part").write_text("{}\n")
    (root / "xx-test-c1" / "captures" / "same.part.jpg").write_bytes(b"temp")
    (root / "xx-test-c1" / "thumbnails").mkdir()
    (root / "xx-test-c1" / "thumbnails" / f"{'a' * 32}_thumb.jpg").write_bytes(b"generated")
    (root / "xx-test-c1" / "thumbnails" / "img999_1600.jpg").write_bytes(b"reduced")
    # A volume whose stem the model's pattern refuses, written past the database's check.
    bad = _volume(db_session, proj, "xx-test-bad", "Mala")
    _image(db_session, bad, root / "proj" / "mala" / "images" / "main" / "B1.jpg", b"b1")
    db_session.execute(text("PRAGMA ignore_check_constraints = 1"))
    db_session.execute(text("UPDATE volumes SET filename_stem = :s WHERE id = :i"), {"s": "b" * 28, "i": bad.id})
    db_session.commit()
    db_session.execute(text("PRAGMA ignore_check_constraints = 0"))

    _run(vl, db_session, snap, "dry run", dry_run=True)
    _run(vl, db_session, snap, "run")


# ---------------------------------------------------------------------------
# A journal replayed after the rows, the files and the names changed under it
# ---------------------------------------------------------------------------

def _entry(img, volume, src: Path, dst: Path, **kw) -> dict:
    e = {"image_id": img.id, "record_id": img.record_id, "collection_id": volume.id, "capture_id": img.capture_id,
         "file_path": img.file_path, "filename": img.filename, "adopt": False, "from": str(src), "to": str(dst),
         "sidecar_from": None, "sidecar_to": None, "raw_from": None, "raw_to": None, "thumb_from": None,
         "thumb_to": None, "thumb_clear": None, "freed": False, "preview_freed": False}
    e.update(kw)
    return e


@pytest.mark.unit
def test_a_journal_replayed_over_changed_rows_files_and_names(db_session, capture_settings, snap, monkeypatch):
    import app.core.volume_layout as vl
    import app.core.volume_layout_journal as vlj
    from app.models.project import Project
    from app.models.record import RecordImage

    root = snap.root.resolve()
    proj = Project(name="Proj")
    db_session.add(proj)
    db_session.commit()
    vol = _volume(db_session, proj, "xx-test-j1", "Jota")
    main = root / "proj" / "jota" / "images" / "main"
    thumbs = root / "proj" / "jota" / "images" / "thumbnails"
    thumbs.mkdir(parents=True)
    cap = root / "xx-test-j1" / "captures"
    tdir = root / "xx-test-j1" / "thumbnails"
    (root / "proj" / "metadata").mkdir(parents=True)
    entries = []

    # A row changed since the plan.
    a = _image(db_session, vol, main / "A.jpg", b"a")
    entries.append(_entry(a, vol, main / "A.jpg", cap / "A.jpg"))
    db_session.get(RecordImage, a.id).file_path = str(main / "A-elsewhere.jpg")
    # An adoption whose file is gone.
    b = _image(db_session, vol, main / "B.jpg")
    entries.append(_entry(b, vol, main / "B.jpg", cap / "B.jpg", adopt=True))
    # An adoption whose thumbnail candidate is there, and one whose thumbnail is cleared.
    c = _image(db_session, vol, main / "C.jpg", thumb=str(thumbs / "c_t.jpg"))
    (cap / "C.jpg").parent.mkdir(parents=True, exist_ok=True)
    (cap / "C.jpg").write_bytes(b"c")
    tdir.mkdir(parents=True)
    (tdir / "c_t.jpg").write_bytes(b"thumb c")
    entries.append(_entry(c, vol, main / "C.jpg", cap / "C.jpg", adopt=True, thumb_from=str(thumbs / "c_t.jpg"),
                          thumb_to=str(tdir / "c_t.jpg")))
    d = _image(db_session, vol, main / "D.jpg", thumb=str(thumbs / "d_t.jpg"))
    (cap / "D.jpg").write_bytes(b"d")
    entries.append(_entry(d, vol, main / "D.jpg", cap / "D.jpg", adopt=True, thumb_clear="missing"))
    # A freed master whose file is back.
    e = _image(db_session, vol, main / "E.CR2", b"e back", **_freed())
    entries.append(_entry(e, vol, main / "E.CR2", cap / "E.CR2", freed=True))
    # A master gone from both its old and its new path.
    f = _image(db_session, vol, main / "F.jpg")
    entries.append(_entry(f, vol, main / "F.jpg", cap / "F.jpg"))
    # A master whose move fails.
    g = _image(db_session, vol, main / "G.jpg", b"g")
    entries.append(_entry(g, vol, main / "G.jpg", cap / "G.jpg"))
    # A master that moves, its thumbnail's move failing; one whose thumbnail is gone from both paths.
    h = _image(db_session, vol, main / "H.jpg", b"h", thumb=str(thumbs / "h_t.jpg"))
    (thumbs / "h_t.jpg").write_bytes(b"thumb h")
    entries.append(_entry(h, vol, main / "H.jpg", cap / "H.jpg", thumb_from=str(thumbs / "h_t.jpg"),
                          thumb_to=str(tdir / "h_t.jpg")))
    i = _image(db_session, vol, main / "I.jpg", b"i", thumb=str(thumbs / "i_t.jpg"))
    entries.append(_entry(i, vol, main / "I.jpg", cap / "I.jpg", thumb_from=str(thumbs / "i_t.jpg"),
                          thumb_to=str(tdir / "i_t.jpg")))
    # A JPEG with its buffer whose name was taken after the plan: both get the suffixed name.
    k = _image(db_session, vol, main / "K.jpg", b"k", capture_id="cap-k")
    (main / "K.raw").write_bytes(b"k buffer")
    (cap / "K.jpg").write_bytes(b"taken late")
    entries.append(_entry(k, vol, main / "K.jpg", cap / "K.jpg", raw_from=str(main / "K.raw"),
                          raw_to=str(cap / "K.raw")))
    (root / "proj" / "metadata" / "manifest.jsonl").write_text(json.dumps(
        {"capture_id": "cap-k", "files": [{"relative_path": "jota/images/main/K.jpg", "sha256": _sha(b"k")}]}) + "\n")
    # Two freed RAW masters with freed previews: the first's name taken after the plan, then the second.
    m = _image(db_session, vol, main / "M.CR2", **_freed(preview=True))
    (cap / "M.CR2").write_bytes(b"taken late")
    entries.append(_entry(m, vol, main / "M.CR2", cap / "M.CR2", freed=True, preview_freed=True))
    n = _image(db_session, vol, main / "N.CR2", **_freed(preview=True))
    entries.append(_entry(n, vol, main / "N.CR2", cap / "N.CR2", freed=True, preview_freed=True))
    db_session.commit()
    vlj.write_layout_journal({"version": vlj.JOURNAL_VERSION, "root": str(root), "collection_id": vol.id,
                             "entries": entries})

    real = vl._move

    def failing(src, dst):
        if Path(src).name in ("G.jpg", "h_t.jpg"):
            raise OSError(5, "Input/output error")
        real(src, dst)

    monkeypatch.setattr(vl, "_move", failing)
    _run(vl, db_session, snap, "dry run", dry_run=True)
    _run(vl, db_session, snap, "replay")


@pytest.mark.unit
def test_a_freed_rename_whose_relocation_record_cannot_be_written(db_session, capture_settings, snap, monkeypatch):
    import app.core.volume_layout as vl
    import capture.manifestHandler as mh
    from app.models.project import Project

    root = snap.root.resolve()
    proj = Project(name="Proj")
    db_session.add(proj)
    db_session.commit()
    vol = _volume(db_session, proj, "xx-test-r1", "Erre")
    main = root / "proj" / "erre" / "images" / "main"
    cap = root / "xx-test-r1" / "captures"
    cap.mkdir(parents=True)
    (cap / "R.jpg").write_bytes(b"taken")
    (root / "proj" / "metadata").mkdir(parents=True)
    (root / "proj" / "metadata" / "manifest.jsonl").write_text(json.dumps(
        {"capture_id": "cap-r", "files": [{"relative_path": "erre/images/main/R.jpg", "sha256": _sha(b"r")}]}) + "\n")
    _image(db_session, vol, main / "R.jpg", capture_id="cap-r", **_freed())
    _image(db_session, vol, main / "S.jpg", b"s")

    def refused(*a, **kw):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(mh, "append_relocation_record", refused)
    _run(vl, db_session, snap, "run")


@pytest.mark.unit
def test_a_journal_for_another_root(db_session, legacy, snap):
    import app.core.volume_layout as vl
    import app.core.volume_layout_journal as vlj

    vlj.write_layout_journal({"version": vlj.JOURNAL_VERSION, "root": "/media/other", "collection_id": 1,
                             "entries": []})
    _run(vl, db_session, snap, "run")


# ---------------------------------------------------------------------------
# The pending sidecars
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_pending_sidecars_in_every_state(db_session, capture_settings, snap):
    import app.core.volume_layout as vl
    import app.core.volume_layout_journal as vlj
    from app.models.project import Project

    root = snap.root.resolve()
    proj = Project(name="Proj")
    db_session.add(proj)
    db_session.commit()
    vol = _volume(db_session, proj, "xx-test-s1", "Ese")
    cap = root / "xx-test-s1" / "captures"
    prev = root / "xx-test-s1" / "previews"
    old = root / "proj" / "ese" / "images" / "main"
    old.mkdir(parents=True)
    entries = []

    def pending(img, frm, to, master=None, **kw):
        entries.append({"image_id": img.id if img is not None else 999, "master": master or (img and img.file_path),
                        "from": str(frm), "to": str(to), **kw})

    # Moved.
    a = _image(db_session, vol, cap / "A.CR2", b"a")
    (old / "A_preview.jpg").write_bytes(b"pa")
    pending(a, old / "A_preview.jpg", prev / "A_preview.jpg")
    # Its row is gone.
    (old / "Z_preview.jpg").write_bytes(b"pz")
    pending(None, old / "Z_preview.jpg", prev / "Z_preview.jpg", master=str(cap / "Z.CR2"))
    # Its master is not on disk.
    b = _image(db_session, vol, cap / "B.CR2")
    (old / "B_preview.jpg").write_bytes(b"pb")
    pending(b, old / "B_preview.jpg", prev / "B_preview.jpg")
    # A raw buffer that is now another row's master.
    c = _image(db_session, vol, cap / "C.jpg", b"c")
    _image(db_session, vol, old / "C.raw", b"c raw")
    pending(c, old / "C.raw", cap / "C.raw", kind="raw")
    # The master was renamed: the sidecar follows; and one renamed to a master of the other kind.
    d = _image(db_session, vol, cap / "D2.CR2", b"d")
    (old / "D_preview.jpg").write_bytes(b"pd")
    pending(d, old / "D_preview.jpg", prev / "D_preview.jpg", master=str(cap / "D.CR2"))
    e = _image(db_session, vol, cap / "E.jpg", b"e")
    (old / "E_preview.jpg").write_bytes(b"pe")
    pending(e, old / "E_preview.jpg", prev / "E_preview.jpg", master=str(cap / "E.CR2"))
    # Gone from its old path: at its destination, and nowhere.
    f = _image(db_session, vol, cap / "F.CR2", b"f")
    prev.mkdir(parents=True, exist_ok=True)
    (prev / "F_preview.jpg").write_bytes(b"pf")
    pending(f, old / "F_preview.jpg", prev / "F_preview.jpg")
    g = _image(db_session, vol, cap / "G.CR2", b"g")
    pending(g, old / "G_preview.jpg", prev / "G_preview.jpg")
    # A destination outside the root, and one whose name is taken.
    h = _image(db_session, vol, cap / "H.CR2", b"h")
    (old / "H_preview.jpg").write_bytes(b"ph")
    pending(h, old / "H_preview.jpg", root.parent / "outside" / "H_preview.jpg")
    i = _image(db_session, vol, cap / "I.CR2", b"i")
    (old / "I_preview.jpg").write_bytes(b"pi")
    (prev / "i_PREVIEW.jpg").write_bytes(b"taken")
    pending(i, old / "I_preview.jpg", prev / "I_preview.jpg")
    vlj._write_pending_sidecars(entries)

    _run(vl, db_session, snap, "dry run", dry_run=True)
    _run(vl, db_session, snap, "run")
    _run(vl, db_session, snap, "second run")


# ---------------------------------------------------------------------------
# Copying records into a volume's manifest, and repairing it
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_manifests_that_cannot_be_read_or_written(db_session, capture_settings, snap, monkeypatch):
    import app.core.volume_layout as vl
    import app.core.volume_layout_manifests as vlm
    import app.core.volume_layout_journal as vlj
    import capture.manifestHandler as mh
    from app.models.project import Project

    root = snap.root.resolve()
    proj = Project(name="Proj")
    db_session.add(proj)
    db_session.commit()
    # A migrated volume whose own manifest cannot be read.
    v1 = _volume(db_session, proj, "xx-test-m1", "Uno")
    _image(db_session, v1, root / "xx-test-m1" / "captures" / "A.jpg", b"a", capture_id="cap-a")
    (root / "xx-test-m1" / "metadata" / "manifest.jsonl").mkdir(parents=True)
    # A migrated volume missing a record that another manifest holds, whose copy cannot be written.
    v2 = _volume(db_session, proj, "xx-test-m2", "Dos")
    _image(db_session, v2, root / "xx-test-m2" / "captures" / "B.jpg", b"b", capture_id="cap-b")
    (root / "proj" / "metadata").mkdir(parents=True)
    (root / "proj" / "metadata" / "manifest.jsonl").write_text(json.dumps(
        {"capture_id": "cap-b", "files": [{"relative_path": "dos/images/main/B.jpg", "sha256": _sha(b"b")}]}) + "\n")
    # Another manifest that cannot be read.
    (root / "broken" / "metadata" / "manifest.jsonl").mkdir(parents=True)

    def refused(*a, **kw):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(mh, "append_manifest_lines", refused)
        _run(vl, db_session, snap, "dry run", dry_run=True)
        _run(vl, db_session, snap, "run")
    _run(vl, db_session, snap, "run with writes")

    copies = vlm._records_to_copy(root, {v2.id: (root / "xx-test-m2", set())})
    assert copies == {v2.id: []}
    with pytest.raises(vlj.VolumeLayoutError, match="The manifest .* is unreadable"):
        vlm._records_to_copy(root, {v1.id: (root / "xx-test-m1", {"cap-a"})})
