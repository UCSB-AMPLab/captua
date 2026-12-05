"""The parent checks of POST /collections/ and PATCH /collections/{id}, and DELETE's refusals of a non-empty volume.

POST: a parent volume that does not exist is a 404. PATCH: a volume cannot be its
own parent (400), a parent that does not exist is a 404, and a parent
inside the volume's own subtree is a 400, at any depth. DELETE: a volume
that still holds sub-volumes or records is a 409 naming both counts; a
directory the disk refuses to remove is a 500, logged at ERROR, and the
row stays.

The projects and volumes are built as test_volume_change_log.py builds
them.

    python -m pytest tests/unit/test_collection_parent_refusals.py

Version: 0.5.0
"""

import logging

import pytest

from tests.unit.test_volume_change_log import _project, _volume, operator  # noqa: F401  (fixture)


# ---- POST ----------------------------------------------------------------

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
