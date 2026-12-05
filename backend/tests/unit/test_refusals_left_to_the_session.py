"""Two refusals that answer without rolling the session back, and what a later request sees.

PUT /projects/{id} with a new name sets the project's fields before it
moves the tree; a move refused (409, the directory exists) or failed (500)
raises without a rollback. POST /records/{id}/images takes the volume's
next capture number (an UPDATE of the counter) before the file is
streamed; a body found over the cap while streaming answers 413 without a
rollback, where the storage-reserve refusal just before it rolls back.

In both, the change stays in the request's session, unflushed (the
project's name) or uncommitted (the counter), until the session dependency
(app.core.db.get_db) closes the session, which rolls the transaction back.
These tests give each request its own session, closed when the request
ends, as get_db does, instead of the shared session of the client
fixture: the change is still pending when the session is closed, and
nothing of it is committed or seen by a later request.

    python -m pytest tests/unit/test_refusals_left_to_the_session.py

Version: 0.5.0
"""

import pytest

from tests.unit.test_relocation_rollback import _as_operator, capture_settings, layout  # noqa: F401  (fixtures)
from tests.unit.test_upload_in_manifest import (  # noqa: F401  (fixtures)
    STEM, _jpeg, _record, _records_data_dir, volume,
)
from tests.unit.test_volume_layout_by_stem import _as_admin, data_dir  # noqa: F401  (fixture)


@pytest.fixture
def closed_at_close(client, db_session):
    """Each request gets its own session, closed when the request ends; what each session held at close is kept."""
    from app.api.deps import get_db_dependency
    from app.core.db import SessionLocal
    from app.main import app
    from app.models.collection import Collection
    from app.models.project import Project

    seen = []

    def per_request():
        session = SessionLocal()
        rollbacks = []
        real_rollback = session.rollback
        session.rollback = lambda: (rollbacks.append(1), real_rollback())[1]
        try:
            yield session
        finally:
            seen.append({
                "rollbacks": len(rollbacks),
                "dirty_project_names": sorted(o.name for o in session.dirty if isinstance(o, Project)),
                "in_transaction": session.in_transaction(),
                "counters": dict(session.query(Collection.id, Collection.capture_counter).all())
                if session.in_transaction() else {},
            })
            session.close()

    app.dependency_overrides[get_db_dependency] = per_request
    return seen


def _fresh(model, row_id):
    """The row as a new session reads it: what is committed."""
    from app.core.db import SessionLocal
    session = SessionLocal()
    try:
        return session.get(model, row_id)
    finally:
        session.close()


# ---- B: a rename whose tree move fails -------------------------------------

@pytest.mark.unit
@pytest.mark.parametrize("error,status", [(FileExistsError("there"), 409), (OSError("disk"), 500)])
def test_a_failed_tree_move_leaves_the_new_name_unflushed_and_a_later_request_sees_the_old(
        client, db_session, layout, closed_at_close, monkeypatch, error, status):
    from app.api import projects
    from app.models.project import Project
    project_id = layout["proj"].id

    def move(old_root, new_root):
        raise error

    monkeypatch.setattr(projects, "move_project_tree", move)
    api = _as_operator(client)

    resp = api.put(f"/projects/{project_id}", json={"name": "renamed"})

    assert resp.status_code == status, resp.text
    (held,) = closed_at_close
    # Not rolled back by the route: the new name is still set when the session is closed.
    assert held["rollbacks"] == 0
    assert held["dirty_project_names"] == ["renamed"]
    assert _fresh(Project, project_id).name == "proj"
    later = api.get(f"/projects/{project_id}")
    assert later.status_code == 200, later.text
    assert later.json()["name"] == "proj"


# ---- C: an upload over the cap found while streaming -----------------------

@pytest.mark.unit
def test_an_upload_over_the_cap_leaves_its_number_uncommitted_and_a_later_upload_takes_it(
        client, db_session, capture_settings, override_projects_root, volume, closed_at_close, monkeypatch):
    from app.api import records
    from app.models.collection import Collection
    rec = _record(db_session, volume)
    counter = _fresh(Collection, volume.id).capture_counter
    real_save = records._save_upload_capped

    def too_large(src, dest, max_bytes):
        dest.write_bytes(b"partial")
        raise records._UploadTooLarge()

    monkeypatch.setattr(records, "_save_upload_capped", too_large)
    api = _as_admin(client)

    resp = api.post(f"/records/{rec.id}/images", files={"file": ("p.jpg", _jpeg(), "image/jpeg")})

    assert resp.status_code == 413, resp.text
    (held,) = closed_at_close
    # Not rolled back by the route: the raised counter is still in the open transaction at close.
    assert held["rollbacks"] == 0
    assert held["in_transaction"] is True
    assert held["counters"][volume.id] == counter + 1
    assert _fresh(Collection, volume.id).capture_counter == counter

    monkeypatch.setattr(records, "_save_upload_capped", real_save)
    later = api.post(f"/records/{rec.id}/images", files={"file": ("p.jpg", _jpeg(), "image/jpeg")})

    assert later.status_code == 200, later.text
    assert later.json()["filename"] == f"{STEM}-img_{counter + 1:04d}_c0.jpg"
    assert _fresh(Collection, volume.id).capture_counter == counter + 1
