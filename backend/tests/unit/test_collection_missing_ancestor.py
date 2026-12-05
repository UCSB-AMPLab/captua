"""PATCH /collections/{id} over a chain of parent volumes with a row missing.

Two walks up the parent chain read one row per step: the circular check of
a re-parent (_refuse_a_parent_inside_the_volume) and the un-nesting of a
null parent (_unnest). On PostgreSQL the foreign key on
parent_collection_id, ON DELETE CASCADE, leaves no volume whose parent row
is missing; the test database (SQLite, foreign keys not enforced) can hold
one, and these tests write one to see what each walk does with it.

The circular check stops at the missing row: the chain above it cannot
lead back to the volume, and the re-parent is made. The un-nesting reads
the missing row as None and raises AttributeError, a 500 with nothing
changed.

The projects and volumes are built as test_volume_change_log.py builds
them.

    python -m pytest tests/unit/test_collection_missing_ancestor.py

Version: 0.5.0
"""

import pytest

from tests.unit.test_volume_change_log import _project, _volume, operator  # noqa: F401  (fixture)

MISSING = 999998


def _chain(db):
    """A top-level volume, a middle volume whose parent row is then missing, and a volume under the middle one."""
    import sqlalchemy as sa
    p = _project(db, "P")
    top = _volume(db, "Top", p)
    middle = _volume(db, "Middle", parent=top)
    low = _volume(db, "Low", parent=middle)
    db.execute(sa.text("UPDATE collections SET parent_collection_id = :missing WHERE id = :id"),
               {"missing": MISSING, "id": middle.id})
    db.commit()
    db.expire_all()
    return p, middle, low


def _place(db, volume_id):
    from app.models.collection import Collection
    db.expire_all()
    row = db.get(Collection, volume_id)
    return row.project_id, row.parent_collection_id


@pytest.mark.unit
def test_the_circular_check_stops_at_a_missing_ancestor_and_the_reparent_is_made(operator, db_session):
    p, middle, low = _chain(db_session)
    other = _volume(db_session, "Other", p)

    resp = operator.patch(f"/collections/{other.id}", json={"parent_collection_id": low.id})

    assert resp.status_code == 200, resp.text
    assert resp.json()["parent_collection_id"] == low.id
    assert _place(db_session, other.id) == (None, low.id)


@pytest.mark.unit
def test_un_nesting_a_volume_whose_chain_has_a_missing_row_is_a_500_and_changes_nothing(db_session, operator):
    """Defect A as reported: the walk in _unnest reads the missing row as None, and `root.id` raises."""
    from fastapi.testclient import TestClient
    from app.main import app
    _, middle, low = _chain(db_session)

    resp = TestClient(app, raise_server_exceptions=False).patch(f"/collections/{low.id}",
                                                               json={"parent_collection_id": None})

    assert resp.status_code == 500, resp.text
    assert _place(db_session, low.id) == (None, middle.id)


@pytest.mark.unit
def test_un_nesting_raises_attribute_error_on_the_missing_row(operator, db_session):
    _, _, low = _chain(db_session)

    with pytest.raises(AttributeError, match="'NoneType' object has no attribute 'id'"):
        operator.patch(f"/collections/{low.id}", json={"parent_collection_id": None})
