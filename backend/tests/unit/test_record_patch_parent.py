"""PATCH /records/{id}: the record's parent, and the sequence a record moved into a volume takes.

A record belongs to a project or to a volume, never both: a body naming
both is a 400, and a body naming one clears the
other. A record moved into another volume takes the sequence after the
highest there. A body that names the parent the record already has is no
move: a record handed over for review may be sent it, as it may be
retitled, while a real move of such a record is refused (409).

The volumes and records are those of test_record_move_offsite.py, with
nothing stored offsite.

    python -m pytest tests/unit/test_record_patch_parent.py

Version: 0.5.0
"""

import pytest

from tests.unit.test_record_move_offsite import _setup, admin  # noqa: F401  (fixture)


def _stored(db, rec):
    db.expire_all()
    return db.get(type(rec), rec.id)


@pytest.mark.unit
def test_a_body_naming_both_parents_is_a_400(admin, db_session):
    a, _, rec, _ = _setup(db_session, stored=False)

    resp = admin.patch(f"/records/{rec.id}", json={"project_id": a.project_id, "collection_id": a.id})

    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "A record cannot belong to both a project and a collection"


@pytest.mark.unit
def test_a_project_clears_the_volume(admin, db_session):
    a, _, rec, _ = _setup(db_session, stored=False)

    resp = admin.patch(f"/records/{rec.id}", json={"project_id": a.project_id})

    assert resp.status_code == 200, resp.text
    stored = _stored(db_session, rec)
    assert (stored.project_id, stored.collection_id) == (a.project_id, None)


@pytest.mark.unit
def test_a_volume_clears_the_project_and_gives_the_next_sequence_there(admin, db_session):
    a, b, rec, other = _setup(db_session, stored=False)
    other.collection_id, other.sequence = b.id, 7
    db_session.commit()

    resp = admin.patch(f"/records/{rec.id}", json={"collection_id": b.id})

    assert resp.status_code == 200, resp.text
    stored = _stored(db_session, rec)
    assert (stored.project_id, stored.collection_id, stored.sequence) == (None, b.id, 8)


@pytest.mark.unit
def test_the_same_volume_keeps_the_records_sequence(admin, db_session):
    a, _, rec, _ = _setup(db_session, stored=False)
    rec.sequence = 5
    db_session.commit()

    resp = admin.patch(f"/records/{rec.id}", json={"collection_id": a.id})

    assert resp.status_code == 200, resp.text
    assert _stored(db_session, rec).sequence == 5


@pytest.mark.unit
def test_a_record_in_review_may_be_sent_its_own_parent_but_not_moved(admin, db_session):
    a, b, rec, _ = _setup(db_session, stored=False)
    rec.status = "in_review"
    db_session.commit()

    same = admin.patch(f"/records/{rec.id}", json={"collection_id": a.id, "title": "folio 2"})
    moved = admin.patch(f"/records/{rec.id}", json={"collection_id": b.id})

    assert same.status_code == 200, same.text
    assert moved.status_code == 409, moved.text
    assert _stored(db_session, rec).collection_id == a.id


@pytest.mark.unit
def test_a_missing_record_is_a_404(admin, db_session):
    resp = admin.patch("/records/999999", json={"title": "x"})

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Record not found"
