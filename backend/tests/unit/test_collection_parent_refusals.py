"""The parent checks of POST /collections/ and PATCH /collections/{id}, and DELETE's refusals of a non-empty volume.

POST: with projects shown, a volume that names both a project and a parent
volume is a 400, and a project or a parent volume that does not exist is a
404; nothing is created. PATCH: a volume cannot be its own parent (400), a
parent that does not exist is a 404, and a parent inside the volume's own
subtree is a 400, at any depth. DELETE: a volume that still holds
sub-volumes or records is a 409 naming both counts; a volume whose
directory still holds a file another volume's record points at is a 409,
and the row and the file stay; a directory the disk refuses to remove is a
500, logged at ERROR, and the row stays.

The projects and volumes are built as test_volume_change_log.py builds
them.

    python -m pytest tests/unit/test_collection_parent_refusals.py

Version: 0.5.0
"""

import logging

import pytest

from tests.unit.test_unit_mode import _unit
from tests.unit.test_volume_change_log import _project, _volume, operator  # noqa: F401  (fixture)


def _volume_count(db):
    from app.models.collection import Collection
    db.expire_all()
    return db.query(Collection).count()


# ---- POST ----------------------------------------------------------------

@pytest.mark.unit
def test_a_new_volume_naming_both_a_project_and_a_parent_is_a_400(operator, db_session):
    _unit(db_session, "offline", projects_enabled=True)
    p = _project(db_session, "P")
    parent = _volume(db_session, "Parent", p)

    resp = operator.post("/collections/", json={"name": "N", "filename_stem": "xx-new-1",
                                                "project_id": p.id, "parent_collection_id": parent.id})

    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "Cannot specify both project_id and parent_collection_id"
    assert _volume_count(db_session) == 1


@pytest.mark.unit
def test_a_new_volume_in_a_missing_project_is_a_404(operator, db_session):
    _unit(db_session, "offline", projects_enabled=True)

    resp = operator.post("/collections/", json={"name": "N", "filename_stem": "xx-new-1", "project_id": 999999})

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Project 999999 not found"
    assert _volume_count(db_session) == 0


@pytest.mark.unit
def test_a_new_volume_under_a_missing_parent_is_a_404(operator, db_session):
    resp = operator.post("/collections/", json={"name": "N", "filename_stem": "xx-new-1",
                                                "parent_collection_id": 999999})

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Parent collection 999999 not found"


# ---- PATCH ---------------------------------------------------------------

@pytest.mark.unit
def test_a_volume_cannot_be_its_own_parent(operator, db_session):
    p = _project(db_session, "P")
    v = _volume(db_session, "V", p)

    resp = operator.patch(f"/collections/{v.id}", json={"parent_collection_id": v.id})

    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "Collection cannot be its own parent"


@pytest.mark.unit
def test_a_missing_new_parent_is_a_404(operator, db_session):
    p = _project(db_session, "P")
    v = _volume(db_session, "V", p)

    resp = operator.patch(f"/collections/{v.id}", json={"parent_collection_id": 999999})

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Parent collection 999999 not found"


@pytest.mark.unit
@pytest.mark.parametrize("depth", [1, 3])
def test_a_parent_inside_the_volumes_own_subtree_is_a_400(operator, db_session, depth):
    p = _project(db_session, "P")
    top = _volume(db_session, "Top", p)
    below = top
    for i in range(depth):
        below = _volume(db_session, f"Below {i}", parent=below)

    resp = operator.patch(f"/collections/{top.id}", json={"parent_collection_id": below.id})

    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "Cannot create circular collection hierarchy"
    db_session.expire_all()
    assert (db_session.get(type(top), top.id).parent_collection_id, db_session.get(type(top), top.id).project_id) \
        == (None, p.id)


@pytest.mark.unit
def test_a_missing_volume_is_a_404(operator, db_session):
    resp = operator.patch("/collections/999999", json={"description": "d"})

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Collection 999999 not found"


# ---- DELETE --------------------------------------------------------------

@pytest.mark.unit
def test_a_volume_with_sub_volumes_and_records_is_not_deleted(operator, db_session):
    from app.models.record import Record
    p = _project(db_session, "P")
    v = _volume(db_session, "V", p)
    _volume(db_session, "Sub", parent=v)
    db_session.add_all([Record(title=f"r{i}", collection_id=v.id, capture_mode="single") for i in range(2)])
    db_session.commit()

    resp = operator.delete(f"/collections/{v.id}")

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == ("Cannot delete a non-empty collection: 1 sub-collection(s) and 2 record(s) "
                                     "remain. Move or delete them first.")


@pytest.mark.unit
def test_a_directory_holding_another_volumes_file_is_not_emptied(operator, db_session):
    from app.core.storage_ops import collection_root_dir
    from app.models.collection import Collection
    from app.models.record import Record, RecordImage
    p = _project(db_session, "P")
    v = _volume(db_session, "V", p)
    other = _volume(db_session, "Other", p)
    col_dir = collection_root_dir(db_session, v)
    kept = col_dir / "images" / "main" / "page.jpg"
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"jpeg")
    rec = Record(title="r", collection_id=other.id, capture_mode="single")
    db_session.add(rec)
    db_session.commit()
    db_session.add(RecordImage(record_id=rec.id, filename=kept.name, file_path=str(kept), format="jpg"))
    db_session.commit()

    resp = operator.delete(f"/collections/{v.id}")

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == ("Collection directory still holds files referenced by other records. "
                                     "Move those records first.")
    db_session.expire_all()
    assert db_session.get(Collection, v.id) is not None
    assert kept.read_bytes() == b"jpeg"


@pytest.mark.unit
def test_a_directory_the_disk_refuses_to_remove_is_a_500_and_the_row_stays(operator, db_session, monkeypatch,
                                                                         caplog, tmp_path):
    from app.api import collections
    p = _project(db_session, "P")
    v = _volume(db_session, "V", p)
    monkeypatch.setattr(collections, "collection_root_dir", lambda db, c: tmp_path)

    def refuses(path):
        raise OSError("read-only file system")

    monkeypatch.setattr(collections, "remove_empty_dirs", refuses)

    with caplog.at_level(logging.ERROR, logger="app.api.collections"):
        resp = operator.delete(f"/collections/{v.id}")

    assert resp.status_code == 500, resp.text
    assert resp.json()["detail"] == "Failed to remove collection files from disk"
    assert any(f"Failed to remove collection directory {tmp_path}: read-only file system" in r.getMessage()
               for r in caplog.records)
    db_session.expire_all()
    assert db_session.get(type(v), v.id) is not None
