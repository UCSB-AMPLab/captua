#!/usr/bin/env python3
"""
Smoke test for GET /volumes/{id}/hierarchy.

The endpoint returns a volume with its nested children and a per-volume
record count. The count query must filter on a column that exists; one that
does not makes the endpoint return 500 on every call.
Run with: python -m pytest tests/unit/test_volumes_hierarchy.py

Version: 0.1.0-beta
"""

import pytest


def _reader():
    from app.models.user import User
    return User(username="reader", email="r@example.com",
                hashed_password="x", role="reviewer", is_active=True)


@pytest.fixture
def read_client(client, db_session):
    from app.main import app
    # volumes_access.py binds its own allow_read_only RoleChecker instance;
    # override that exact object.
    import app.api.volumes_access as volumes_access
    app.dependency_overrides[volumes_access.allow_read_only] = lambda: _reader()
    yield client


@pytest.mark.unit
def test_hierarchy_returns_200_with_record_count(read_client, db_session):
    from app.models.project import Project
    from app.models.volume import Volume
    from app.models.record import Record

    proj = Project(name="P")
    db_session.add(proj)
    db_session.commit()
    col = Volume(name="C", project_id=proj.id)
    db_session.add(col)
    db_session.commit()
    db_session.add(Volume(name="child", parent_volume_id=col.id))
    for i in range(3):
        db_session.add(Record(title=f"r{i}", volume_id=col.id, capture_mode="single"))
    db_session.commit()

    resp = read_client.get(f"/volumes/{col.id}/hierarchy")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["record_count"] == 3
    assert len(body["child_volumes"]) == 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
