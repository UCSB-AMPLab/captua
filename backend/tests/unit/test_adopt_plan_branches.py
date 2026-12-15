"""The adoption plan's handling of shots and images the other plan tests do not reach.

A colour card shot with a JPEG master has a raw buffer and no preview; a
shot outside the source's `calibration/`, a shot missing from disk, a shot
or a shot's preview not named by the contract, and a new shot path or key
held by another row are each refused with their own detail. An image with no
thumbnail plans no thumbnail move; a file at an image's new thumbnail path,
and two images planned under one new name, collide. A unit with no tenant
plans no new key.

The volumes are those of tests/unit/test_adopt_apply.py, and the shots
those of tests/unit/test_adopt_colour_card.py.

    python -m pytest tests/unit/test_adopt_plan_branches.py

Version: 0.5.0
"""

import hashlib
from pathlib import Path

import pytest

from tests.unit.test_adopt_apply import _setup
from tests.unit.test_adopt_captures_plan import SRC, TGT, TENANT, _plan, own_data_dir, tenant  # noqa: F401
from tests.unit.test_adopt_colour_card import OPENED, _shot_renames, _with_shots


def _jpeg_shot(db, root, shot):
    """Make `shot` a JPEG master with a raw buffer beside it and no preview; its preview's row goes."""
    from app.models.colour_card import ColourCardObject

    folder = root / SRC / "calibration"
    Path(shot.file_path).unlink()
    Path(shot.preview_path).unlink()
    name = f"{SRC}-cal_01_c{shot.camera_index}.jpg"
    (folder / name).write_bytes(b"jpeg shot")
    (folder / f"{SRC}-cal_01_c{shot.camera_index}.raw").write_bytes(b"raw buffer bytes")
    shot.filename, shot.file_path = name, str(folder / name)
    shot.sha256 = hashlib.sha256(b"jpeg shot").hexdigest()
    shot.preview_filename = shot.preview_path = shot.preview_sha256 = None
    db.query(ColourCardObject).filter(ColourCardObject.shot_id == shot.id,
                                      ColourCardObject.kind == "preview").delete()
    db.commit()
    return folder / name


@pytest.mark.unit
def test_a_jpeg_shot_plans_its_raw_buffer_and_no_preview(db_session, override_projects_root, tenant):
    root = override_projects_root
    src, tgt, _, _, shots = _with_shots(db_session, root)
    master = _jpeg_shot(db_session, root, shots[0])

    plan = _plan(db_session, src, tgt)

    assert plan.refusals == [], plan.details
    r = _shot_renames(plan)[shots[0].id]
    assert (r.old_path, r.new_path) == (master, root / TGT / "calibration" / f"{TGT}-cal_01_c0.jpg")
    assert (r.old_preview_path, r.new_preview_path) == (None, None)
    assert r.old_raw_buffer_path == root / SRC / "calibration" / f"{SRC}-cal_01_c0.raw"
    assert r.new_raw_buffer_path == root / TGT / "calibration" / f"{TGT}-cal_01_c0.raw"
    assert r.new_keys == {"shot": f"{TENANT}/{TGT}/calibration/{TGT}-cal_01_c0.jpg"}
    other = _shot_renames(plan)[shots[1].id]
    assert plan.shot_bytes == (len(b"jpeg shot") + len(b"raw buffer bytes")
                               + other.old_path.stat().st_size + other.old_preview_path.stat().st_size)


@pytest.mark.unit
def test_without_a_tenant_no_new_key_is_planned(db_session, override_projects_root, tenant, monkeypatch):
    from app.core import config

    root = override_projects_root
    src, tgt, _, _, shots = _with_shots(db_session, root)
    monkeypatch.setattr(config.settings, "OFFSITE_TENANT", "")

    plan = _plan(db_session, src, tgt)

    assert plan.refusals == ["offsite_tenant_not_configured"]
    assert [r.new_keys for r in plan.shot_renames] == [{}, {}]
    assert plan.renames and all(r.new_keys == {} for r in plan.renames)


@pytest.mark.unit
def test_a_shot_outside_its_calibration_folder_is_refused(db_session, override_projects_root, tenant):
    root = override_projects_root
    src, tgt, _, _, shots = _with_shots(db_session, root)
    moved = root / SRC / "captures" / shots[0].filename
    Path(shots[0].file_path).rename(moved)
    shots[0].file_path = str(moved)
    db_session.commit()

    plan = _plan(db_session, src, tgt)

    assert plan.refusals == ["source_file_outside_own_folder"]
    assert plan.details["source_file_outside_own_folder"] == [{"shot_id": shots[0].id, "path": str(moved)}]
    assert sorted(_shot_renames(plan)) == sorted(s.id for s in shots)


@pytest.mark.unit
def test_a_shot_master_missing_from_disk_is_refused(db_session, override_projects_root, tenant):
    root = override_projects_root
    src, tgt, _, _, shots = _with_shots(db_session, root)
    Path(shots[0].file_path).unlink()

    plan = _plan(db_session, src, tgt)

    assert plan.refusals == ["source_file_missing"]
    assert plan.details["source_file_missing"] == [{"shot_id": shots[0].id, "kind": "colour_card_shot",
                                                    "path": shots[0].file_path}]


@pytest.mark.unit
def test_a_shot_not_named_by_the_contract_is_refused_and_not_planned(db_session, override_projects_root, tenant):
    root = override_projects_root
    src, tgt, _, _, shots = _with_shots(db_session, root)
    shots[1].filename = "another-name.CR2"
    db_session.commit()

    plan = _plan(db_session, src, tgt)

    assert plan.refusals == ["source_name_not_contract"]
    assert plan.details["source_name_not_contract"] == [{"shot_id": shots[1].id, "filename": "another-name.CR2"}]
    assert sorted(_shot_renames(plan)) == [shots[0].id]


@pytest.mark.unit
def test_a_shot_preview_not_named_by_the_contract_is_refused_and_still_planned(db_session, override_projects_root,
                                                                              tenant):
    root = override_projects_root
    src, tgt, _, _, shots = _with_shots(db_session, root)
    shots[1].preview_filename = "another_preview.jpg"
    db_session.commit()

    plan = _plan(db_session, src, tgt)

    assert plan.refusals == ["source_name_not_contract"]
    assert plan.details["source_name_not_contract"] == [{"shot_id": shots[1].id,
                                                         "filename": "another_preview.jpg"}]
    r = _shot_renames(plan)[shots[1].id]
    assert r.new_preview_path == root / TGT / "calibration" / f"{TGT}-cal_01_c1_preview.jpg"


@pytest.mark.unit
def test_a_new_shot_path_or_key_another_row_holds_collides(db_session, override_projects_root, tenant):
    from app.models.colour_card import ColourCardObject, ColourCardSet, ColourCardShot
    from app.models.volume import Volume

    root = override_projects_root
    src, tgt, _, _, shots = _with_shots(db_session, root)
    other = Volume(name="Otro", project_id=src.project_id, filename_stem="co-ahr-otro")
    db_session.add(other)
    db_session.commit()
    card_set = ColourCardSet(volume_id=other.id, number=1, outcome="taken", capture_mode="dual", cameras=[],
                             opened_at=OPENED, completed_at=OPENED, after_image_id=0)
    db_session.add(card_set)
    db_session.commit()
    new_master = root / TGT / "calibration" / f"{TGT}-cal_01_c0.CR2"
    new_preview = root / TGT / "calibration" / f"{TGT}-cal_01_c1_preview.jpg"
    holder = ColourCardShot(set_id=card_set.id, camera_index=0, capture_id="held", filename="x.CR2",
                            file_path=str(new_master), file_size=1, sha256="0" * 64,
                            preview_filename="y.jpg", preview_path=str(new_preview), captured_at=OPENED)
    db_session.add(holder)
    db_session.commit()
    key = f"{TENANT}/{TGT}/calibration/{TGT}-cal_01_c1.CR2"
    db_session.add(ColourCardObject(shot_id=holder.id, kind="shot", object_key=key, local_sha1="2" * 40,
                                    uploaded_at=OPENED, verified_at=OPENED))
    db_session.commit()

    plan = _plan(db_session, src, tgt)

    assert plan.details["new_name_collides"] == [
        {"shot_id": shots[0].id, "with": "colour_card_shot", "colour_card_shot_id": holder.id},
        {"shot_id": shots[1].id, "with": "colour_card_shot", "colour_card_shot_id": holder.id},
        {"shot_id": shots[1].id, "with": "offsite_key", "key": key}]
    assert "new_name_collides" in plan.refusals


@pytest.mark.unit
def test_an_image_with_no_thumbnail_plans_no_thumbnail_move(db_session, override_projects_root, tenant):
    root = override_projects_root
    src, tgt, images, _ = _setup(db_session, root)
    img = images[(2, 0)]
    Path(img.thumbnail_path).unlink()
    img.thumbnail_path = None
    db_session.commit()

    plan = _plan(db_session, src, tgt)

    assert plan.refusals == [], plan.details
    r = next(r for r in plan.renames if r.image_id == img.id)
    assert (r.old_thumbnail_path, r.new_thumbnail_path) == (None, None)
    assert plan.thumbnails_missing == []


@pytest.mark.unit
def test_a_file_at_a_new_thumbnail_path_collides(db_session, override_projects_root, tenant):
    root = override_projects_root
    src, tgt, images, plan = _setup(db_session, root)
    r = next(r for r in plan.renames if r.image_id == images[(2, 0)].id)
    r.new_thumbnail_path.parent.mkdir(parents=True, exist_ok=True)
    r.new_thumbnail_path.write_bytes(b"already here")

    plan = _plan(db_session, src, tgt)

    assert plan.refusals == ["new_name_collides"]
    assert plan.details["new_name_collides"] == [
        {"image_id": r.image_id, "with": "file", "path": str(r.new_thumbnail_path)}]


@pytest.mark.unit
def test_two_images_planned_under_one_new_name_collide(db_session, override_projects_root, tenant):
    from app.models.record import RecordImage

    root = override_projects_root
    src, tgt, images, _ = _setup(db_session, root)
    first = images[(3, 1)]
    twin = RecordImage(record_id=first.record_id, filename=first.filename, file_path=first.file_path,
                       capture_id=first.capture_id, file_size=first.file_size, format=first.format,
                       is_current=True, pair_id=first.pair_id)
    db_session.add(twin)
    db_session.commit()

    plan = _plan(db_session, src, tgt)

    assert {"image_id": twin.id, "with": "plan", "record_image_id": first.id} in plan.details["new_name_collides"]
    assert [d for d in plan.details["new_name_collides"] if d["with"] == "plan"] == [
        {"image_id": twin.id, "with": "plan", "record_image_id": first.id}]
