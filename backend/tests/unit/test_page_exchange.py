"""This suite pins the exchange of a volume's page roles (POST /collections/{id}/exchange-pages).

An administrator corrects a volume captured with the cameras assigned to the
wrong pages: left and right are exchanged on every image of every record
(superseded versions and lone images included), on missing sides,
rejection sides, focal length warnings and the colour card shots of dual
sets, in one transaction. No file is renamed and no manifest line is
rewritten; one `role_exchange` line is appended, which the manifest's other
readers skip. A volume in review, or with a manifest that can still be sent
to Fisqua, is refused.

Version: 0.5.0
"""

import hashlib
import json
from datetime import datetime

import pytest

from tests.unit.test_volume_layout_by_stem import _tree, capture_settings  # noqa: F401

STEM = "xx-test-tomo-1"


def _as(client, role):
    from app.main import app
    from app.api.auth import get_current_user
    from app.models.user import User

    app.dependency_overrides[get_current_user] = lambda: User(
        username=role[:3], email=f"{role}@example.com", hashed_password="x", role=role, is_active=True)
    return client


def _volume(db, stem=STEM, name="Tomo 1"):
    from app.models.collection import Collection
    from app.models.project import Project

    project = Project(name=f"P {name}")
    db.add(project)
    db.commit()
    c = Collection(name=name, project_id=project.id, filename_stem=stem)
    db.add(c)
    db.commit()
    return c


def _record(db, vol, sequence, images, *, mode="dual", status="captured", missing_side=None, closed=None,
            root=None, warnings=None):
    """A record with an image per (role, number, is_current); files written under `<root>/<stem>/captures/`."""
    from app.models.record import Record, RecordImage

    rec = Record(title=f"r{sequence}", collection_id=vol.id, sequence=sequence, status=status,
                 capture_mode=mode, missing_side=missing_side, closed_reason=closed,
                 focal_length_warnings=warnings)
    db.add(rec)
    db.commit()
    for role, number, current in images:
        cam = {"left": 0, "right": 1, "single": 0}[role]
        name = f"{vol.filename_stem}-img_{number:04d}_c{cam}.jpg"
        path = root / vol.filename_stem / "captures" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = f"{name}".encode()
        path.write_bytes(data)
        cid = f"cap-{number}"
        db.add(RecordImage(record_id=rec.id, filename=name, file_path=str(path), role=role, format="jpg",
                           capture_id=cid, pair_id=f"{vol.filename_stem}-img_{number:04d}",
                           is_current=current))
        meta = root / vol.filename_stem / "metadata"
        meta.mkdir(parents=True, exist_ok=True)
        with open(meta / "manifest.jsonl", "a") as m:
            m.write(json.dumps({"capture_id": cid, "files": [
                {"role": role, "relative_path": f"captures/{name}",
                 "sha256": hashlib.sha256(data).hexdigest()}]}) + "\n")
    db.commit()
    return rec


def _roles(db, rec):
    from app.models.record import RecordImage

    db.expire_all()
    return sorted((i.filename, i.role, i.is_current)
                  for i in db.query(RecordImage).filter(RecordImage.record_id == rec.id))


def _colour_card(db, vol, mode, roles):
    from app.models.colour_card import ColourCardSet, ColourCardShot

    number = 1 + db.query(ColourCardSet).filter(ColourCardSet.collection_id == vol.id).count()
    s = ColourCardSet(collection_id=vol.id, number=number, outcome="taken", capture_mode=mode,
                      cameras=[{"camera_index": i, "hardware_id": f"hw{i}", "role": r, "settings": None}
                               for i, r in enumerate(roles)],
                      opened_at=datetime(2026, 12, 1), completed_at=datetime(2026, 12, 1))
    db.add(s)
    db.commit()
    for i, r in enumerate(roles):
        db.add(ColourCardShot(set_id=s.id, camera_index=i, hardware_id=f"hw{i}", role=r,
                              capture_id=f"cal-{s.id}-{i}", filename=f"cal{s.id}{i}.jpg",
                              file_path=f"/x/cal{s.id}{i}.jpg", sha256="0" * 64))
    db.commit()
    return s


def _volume_with_everything(db, root):
    from app.models.record import RecordRejection

    vol = _volume(db)
    pair = _record(db, vol, 1, [("left", 1, False), ("right", 1, False), ("left", 3, True), ("right", 3, True)],
                   root=root, warnings=[{"kind": "pair", "left": 50, "right": 35},
                                        {"kind": "volume", "role": "left", "start": 35, "now": 50}])
    db.add(RecordRejection(record_id=pair.id, predefined_reason="blur", side="left"))
    db.add(RecordRejection(record_id=pair.id, predefined_reason="glare", side="both"))
    open_missing = _record(db, vol, 2, [("right", 2, True)], missing_side="left", root=root)
    closed_missing = _record(db, vol, 3, [("left", 4, True)], missing_side="right",
                             closed="foliation_skip", status="approved", root=root)
    single = _record(db, vol, 4, [("single", 5, True)], mode="single", root=root)
    placeholder = _record(db, vol, 5, [], missing_side="both", root=root)
    dual_set = _colour_card(db, vol, "dual", ["left", "right"])
    single_set = _colour_card(db, vol, "single", ["single"])
    db.commit()
    return vol, pair, open_missing, closed_missing, single, placeholder, dual_set, single_set


@pytest.mark.unit
def test_an_exchange_swaps_every_role_of_the_volume_and_renames_no_file(
        client, db_session, capture_settings, override_projects_root):
    from app.models.colour_card import ColourCardSet, ColourCardShot
    from app.models.record import Record, RecordRejection
    from app.models.system_log import SystemLog

    root = override_projects_root
    vol, pair, open_missing, closed_missing, single, placeholder, dual_set, single_set = \
        _volume_with_everything(db_session, root)
    other = _volume(db_session, stem="xx-test-tomo-2", name="Tomo 2")
    other_rec = _record(db_session, other, 1, [("left", 1, True), ("right", 1, True)], root=root)
    manifest = root / STEM / "metadata" / "manifest.jsonl"
    manifest_before = manifest.read_bytes()
    files_before = {k: v for k, v in _tree(root).items() if not k.endswith("manifest.jsonl")}

    plan = _as(client, "admin").get(f"/collections/{vol.id}/exchange-pages")
    assert plan.status_code == 200, plan.text
    assert plan.json() == {"collection_id": vol.id, "records": 3, "images": 6, "colour_card_shots": 2,
                           "refusal": None}

    resp = _as(client, "admin").post(f"/collections/{vol.id}/exchange-pages")

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"collection_id": vol.id, "records": 3, "images": 6, "colour_card_shots": 2,
                           "manifest_annotated": True, "manifest_error": None}
    assert _roles(db_session, pair) == [
        (f"{STEM}-img_0001_c0.jpg", "right", False), (f"{STEM}-img_0001_c1.jpg", "left", False),
        (f"{STEM}-img_0003_c0.jpg", "right", True), (f"{STEM}-img_0003_c1.jpg", "left", True)]
    assert _roles(db_session, open_missing) == [(f"{STEM}-img_0002_c1.jpg", "left", True)]
    assert _roles(db_session, closed_missing) == [(f"{STEM}-img_0004_c0.jpg", "right", True)]
    assert _roles(db_session, single) == [(f"{STEM}-img_0005_c0.jpg", "single", True)]
    assert _roles(db_session, other_rec) == [(f"xx-test-tomo-2-img_0001_c0.jpg", "left", True),
                                             (f"xx-test-tomo-2-img_0001_c1.jpg", "right", True)]
    assert db_session.get(Record, open_missing.id).missing_side == "right"
    assert db_session.get(Record, closed_missing.id).missing_side == "left"
    assert db_session.get(Record, closed_missing.id).status == "approved"
    assert db_session.get(Record, placeholder.id).missing_side == "both"
    assert sorted(r.side for r in db_session.query(RecordRejection)) == ["both", "right"]
    assert db_session.get(Record, pair.id).focal_length_warnings == [
        {"kind": "pair", "left": 35, "right": 50}, {"kind": "volume", "role": "right", "start": 35, "now": 50}]
    shots = {s.set_id: s.role for s in db_session.query(ColourCardShot).filter(ColourCardShot.camera_index == 0)}
    assert shots == {dual_set.id: "right", single_set.id: "single"}
    assert [c["role"] for c in db_session.get(ColourCardSet, dual_set.id).cameras] == ["right", "left"]
    assert [c["role"] for c in db_session.get(ColourCardSet, single_set.id).cameras] == ["single"]

    # No file renamed or rewritten; the manifest only grew by one line.
    assert {k: v for k, v in _tree(root).items() if not k.endswith("manifest.jsonl")} == files_before
    after = manifest.read_bytes()
    assert after.startswith(manifest_before)
    added = after[len(manifest_before):].decode().splitlines()
    assert len(added) == 1
    line = json.loads(added[0])
    assert line["record_type"] == "role_exchange"
    assert line["exchanged_by"] == "adm"
    assert (line["records"], line["images"], line["colour_card_shots"]) == (3, 6, 2)
    assert len(line["image_ids"]) == 6 and len(line["colour_card_shot_ids"]) == 2
    assert "capture_id" not in line

    entry = db_session.query(SystemLog).filter(SystemLog.action == "pages_exchanged").one()
    assert (entry.level, entry.category, entry.actor, entry.subject) == ("INFO", "activity", "adm", "Tomo 1")
    assert entry.detail == "records=3 images=6 colour_card_shots=2 manifest_line=written"


@pytest.mark.unit
def test_a_second_exchange_restores_the_roles(client, db_session, capture_settings, override_projects_root):
    vol = _volume(db_session)
    rec = _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)], root=override_projects_root)
    before = _roles(db_session, rec)

    assert _as(client, "admin").post(f"/collections/{vol.id}/exchange-pages").status_code == 200
    assert _roles(db_session, rec) != before
    assert _as(client, "admin").post(f"/collections/{vol.id}/exchange-pages").status_code == 200
    assert _roles(db_session, rec) == before


@pytest.mark.unit
@pytest.mark.parametrize("role", ["operator", "reviewer"])
def test_only_an_administrator_may_exchange_or_ask(client, db_session, capture_settings, override_projects_root,
                                                  role):
    vol = _volume(db_session)
    rec = _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)], root=override_projects_root)
    before = _roles(db_session, rec)

    assert _as(client, role).get(f"/collections/{vol.id}/exchange-pages").status_code == 403
    assert _as(client, role).post(f"/collections/{vol.id}/exchange-pages").status_code == 403
    assert _roles(db_session, rec) == before


def _outbox(db, vol, state):
    import uuid

    from app.models.fisqua import FisquaOutbox

    row = FisquaOutbox(collection_id=vol.id, manifest_id=str(uuid.uuid4()), stem=vol.filename_stem, state=state,
                       attempts=0, delivered_at=datetime(2026, 12, 1) if state == "delivered" else None,
                       refusal="fisqua" if state == "refused" else None)
    db.add(row)
    db.commit()
    return row


@pytest.mark.unit
@pytest.mark.parametrize("setup", ["in_review", "waiting_for_upload", "ready", "failed", "sending"])
def test_a_volume_in_review_is_refused_and_nothing_changes(client, db_session, capture_settings,
                                                           override_projects_root, setup):
    from app.models.system_log import SystemLog

    root = override_projects_root
    vol = _volume(db_session)
    rec = _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)],
                  status="in_review" if setup == "in_review" else "captured", root=root)
    if setup != "in_review":
        _outbox(db_session, vol, setup)
    before = _roles(db_session, rec)
    manifest_before = (root / STEM / "metadata" / "manifest.jsonl").read_bytes()

    plan = _as(client, "admin").get(f"/collections/{vol.id}/exchange-pages")
    resp = _as(client, "admin").post(f"/collections/{vol.id}/exchange-pages")

    assert plan.json()["refusal"]["code"] == "volume_in_review"
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == {
        "code": "volume_in_review",
        "message": "This volume is in review. Withdraw it from review first, then exchange its pages "
                   "and send it again."}
    assert _roles(db_session, rec) == before
    assert (root / STEM / "metadata" / "manifest.jsonl").read_bytes() == manifest_before
    assert db_session.query(SystemLog).filter(SystemLog.action == "pages_exchanged").count() == 0


@pytest.mark.unit
@pytest.mark.parametrize("state", ["delivered", "refused", "superseded", "withdrawn"])
def test_a_volume_whose_manifests_are_history_is_exchanged(client, db_session, capture_settings,
                                                           override_projects_root, state):
    """A delivered volume that was withdrawn from review is the case the action exists for."""
    vol = _volume(db_session)
    rec = _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)], status="approved",
                  root=override_projects_root)
    _outbox(db_session, vol, state)

    resp = _as(client, "admin").post(f"/collections/{vol.id}/exchange-pages")

    assert resp.status_code == 200, resp.text
    assert [r for _, r, _ in _roles(db_session, rec)] == ["right", "left"]


@pytest.mark.unit
def test_camera_work_on_the_unit_refuses_the_exchange(client, db_session, capture_settings,
                                                      override_projects_root):
    from app.core import unit_activity

    vol = _volume(db_session)
    rec = _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)], root=override_projects_root)
    before = _roles(db_session, rec)

    with unit_activity.tracking(unit_activity.CAMERA):
        resp = _as(client, "admin").post(f"/collections/{vol.id}/exchange-pages")

    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "capture_running"
    assert _roles(db_session, rec) == before


@pytest.mark.unit
@pytest.mark.parametrize("action", ["free", "restore"])
def test_a_free_or_restore_of_the_volume_refuses_the_exchange(client, db_session, capture_settings,
                                                              override_projects_root, monkeypatch, action):
    from app.core.offsite_free import offsite_jobs

    vol = _volume(db_session)
    rec = _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)], root=override_projects_root)
    before = _roles(db_session, rec)
    monkeypatch.setattr(offsite_jobs, "active", lambda a: [{"collection_id": vol.id, "job_id": "j",
                                                            "state": "running"}] if a == action else [])

    resp = _as(client, "admin").post(f"/collections/{vol.id}/exchange-pages")

    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "offsite_job_running"
    assert _roles(db_session, rec) == before


@pytest.mark.unit
def test_an_adoption_of_the_volume_refuses_the_exchange(client, db_session, capture_settings,
                                                        override_projects_root, monkeypatch):
    from app.core import adopt_journal

    vol = _volume(db_session)
    rec = _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)], root=override_projects_root)
    before = _roles(db_session, rec)
    monkeypatch.setattr(adopt_journal, "running", lambda: {"kind": "adoption", "source_id": vol.id,
                                                           "target_id": vol.id + 100})

    resp = _as(client, "admin").post(f"/collections/{vol.id}/exchange-pages")

    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "adoption_running"
    assert _roles(db_session, rec) == before


@pytest.mark.unit
def test_an_export_of_the_volume_refuses_the_exchange(client, db_session, capture_settings,
                                                      override_projects_root):
    from app.core.export_jobs import export_jobs

    vol = _volume(db_session)
    rec = _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)], root=override_projects_root)
    before = _roles(db_session, rec)

    with export_jobs.hold_for_reading([vol.id]):
        resp = _as(client, "admin").post(f"/collections/{vol.id}/exchange-pages")

    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "volume_held"
    assert _roles(db_session, rec) == before


@pytest.mark.unit
def test_a_manifest_that_cannot_be_written_leaves_the_exchange_done_and_says_so(
        client, db_session, capture_settings, override_projects_root, monkeypatch):
    import capture.manifestHandler as mh
    from app.models.system_log import SystemLog

    vol = _volume(db_session)
    rec = _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)], root=override_projects_root)

    def fail(root, payload):
        raise OSError(30, "Read-only file system")
    monkeypatch.setattr(mh, "append_role_exchange_record", fail)

    resp = _as(client, "admin").post(f"/collections/{vol.id}/exchange-pages")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["manifest_annotated"] is False
    assert "Read-only file system" in body["manifest_error"]
    assert [r for _, r, _ in _roles(db_session, rec)] == ["right", "left"]
    entry = db_session.query(SystemLog).filter(SystemLog.action == "pages_exchanged").one()
    assert entry.level == "WARN"
    assert entry.detail.startswith("records=1 images=2 colour_card_shots=0 manifest_line=not_written (")


@pytest.mark.unit
def test_a_volume_without_a_stem_is_exchanged_and_its_entry_says_no_line_was_written(
        client, db_session, capture_settings, override_projects_root):
    from app.models.collection import Collection
    from app.models.project import Project
    from app.models.record import Record, RecordImage
    from app.models.system_log import SystemLog

    project = Project(name="Legacy project")
    db_session.add(project)
    db_session.commit()
    vol = Collection(name="Legacy", project_id=project.id)
    db_session.add(vol)
    db_session.commit()
    rec = Record(title="r", collection_id=vol.id, sequence=1, status="captured", capture_mode="dual")
    db_session.add(rec)
    db_session.commit()
    db_session.add(RecordImage(record_id=rec.id, filename="a.jpg", file_path="/x/a.jpg", role="left", format="jpg"))
    db_session.commit()

    resp = _as(client, "admin").post(f"/collections/{vol.id}/exchange-pages")

    assert resp.status_code == 200, resp.text
    assert resp.json()["manifest_annotated"] is False
    assert resp.json()["manifest_error"] == "no file name stem"
    assert _roles(db_session, rec) == [("a.jpg", "right", True)]
    entry = db_session.query(SystemLog).filter(SystemLog.action == "pages_exchanged").one()
    assert entry.detail.endswith("manifest_line=not_written (no file name stem)")


@pytest.mark.unit
def test_an_unknown_volume_is_404(client, db_session):
    assert _as(client, "admin").post("/collections/999/exchange-pages").status_code == 404
    assert _as(client, "admin").get("/collections/999/exchange-pages").status_code == 404


@pytest.mark.unit
def test_the_manifest_readers_skip_the_role_exchange_line(client, db_session, capture_settings,
                                                          override_projects_root):
    """The export bag, the startup repair, rebuild and adoption read capture records only; fixity reads paths."""
    from capture.manifestHandler import is_capture_record
    from app.core.capture_naming import manifest_capture_numbers
    from app.core.integrity import build_fixity_index, capture_record_lines

    root = override_projects_root
    vol = _volume(db_session)
    _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)], root=root)
    manifest = root / STEM / "metadata" / "manifest.jsonl"
    index_before = build_fixity_index(root)
    lines_before = capture_record_lines(root, {"cap-1"}, volume_root=root / STEM)
    numbers_before = manifest_capture_numbers(manifest, STEM)

    assert _as(client, "admin").post(f"/collections/{vol.id}/exchange-pages").status_code == 200

    line = json.loads(manifest.read_text().splitlines()[-1])
    assert line["record_type"] == "role_exchange"
    assert is_capture_record(line) is False
    index = build_fixity_index(root)
    assert (index.by_path, index.by_name, index.captured, index.previews) == (
        index_before.by_path, index_before.by_name, index_before.captured, index_before.previews)
    assert capture_record_lines(root, {"cap-1"}, volume_root=root / STEM) == lines_before
    assert manifest_capture_numbers(manifest, STEM) == numbers_before
