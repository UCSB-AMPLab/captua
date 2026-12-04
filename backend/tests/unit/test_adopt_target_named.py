"""Which volume an emptied volume's captures were moved into (NEH-424).

An adoption (app.core.adopt_apply) writes the target's id on the source with
captures_adopted_at, in the same transaction. The volume read returns the
target as `captures_adopted_into`: its id, name and reference code, or, once
the target has been deleted, its id with `deleted` true. A volume closed by
an adoption made before the target was recorded reads null. The refusal of
a capture into the closed volume (`captures_adopted_away`) carries the same
object as `into`.

    python -m pytest tests/unit/test_adopt_target_named.py

Version: 0.5.0
"""

from datetime import datetime

import pytest
from fastapi import HTTPException

from tests.unit.test_adopt_apply import _setup
from tests.unit.test_adopt_captures_plan import own_data_dir, tenant  # noqa: F401
from tests.unit.test_offsite_free import _as


@pytest.fixture
def empty_bucket(monkeypatch):
    from app.core import adopt_apply

    monkeypatch.setattr(adopt_apply, "bucket_keys_under_stem", lambda tenant, stem: [])


def _adopted(client, db_session, root):
    src, tgt, _, _ = _setup(db_session, root)
    _as("admin")
    r = client.post(f"/collections/{src.id}/adopt-into/{tgt.id}")
    assert r.status_code == 200, r.text
    db_session.expire_all()
    return src, tgt


@pytest.mark.unit
def test_the_adoption_records_its_target_and_the_volume_read_names_it(
        client, db_session, override_projects_root, tenant, empty_bucket):
    src, tgt = _adopted(client, db_session, override_projects_root)

    expected = {"id": tgt.id, "name": tgt.name, "external_id": tgt.external_id, "deleted": False}
    assert client.get(f"/collections/{src.id}").json()["captures_adopted_into"] == expected
    listed = {c["id"]: c for c in client.get("/collections/").json()}
    assert listed[src.id]["captures_adopted_into"] == expected
    assert listed[tgt.id]["captures_adopted_into"] is None


@pytest.mark.unit
def test_a_deleted_target_reads_as_deleted(client, db_session, override_projects_root, tenant):
    from tests.unit.test_adopt_captures_plan import _volume

    src = _volume(db_session, "Hecho a mano", "xx-hand-001",
                  captures_adopted_at=datetime(2026, 11, 20), captures_adopted_into_id=987654)
    _as("admin")

    body = client.get(f"/collections/{src.id}").json()

    assert body["captures_adopted_into"] == {"id": 987654, "name": None, "external_id": None, "deleted": True}


@pytest.mark.unit
def test_a_volume_closed_before_the_target_was_recorded_reads_null(
        client, db_session, override_projects_root, tenant):
    from tests.unit.test_adopt_captures_plan import _volume

    src = _volume(db_session, "Hecho a mano", "xx-hand-002", captures_adopted_at=datetime(2026, 11, 20))
    _as("admin")

    body = client.get(f"/collections/{src.id}").json()

    assert body["captures_adopted_at"] is not None and body["captures_adopted_into"] is None


@pytest.mark.unit
def test_the_refusal_of_a_capture_names_the_target(client, db_session, override_projects_root, tenant, empty_bucket):
    from app.core.adopt_journal import refuse_if_adopted_away

    src, tgt = _adopted(client, db_session, override_projects_root)

    with pytest.raises(HTTPException) as refused:
        refuse_if_adopted_away(db_session, [tgt.id, src.id])

    assert refused.value.status_code == 409
    assert refused.value.detail["code"] == "captures_adopted_away"
    assert refused.value.detail["into"] == {"id": tgt.id, "name": tgt.name, "external_id": tgt.external_id,
                                            "deleted": False}


@pytest.mark.unit
def test_the_refusal_without_a_recorded_target_carries_no_name(db_session, override_projects_root, tenant):
    from app.core.adopt_journal import refuse_if_adopted_away
    from tests.unit.test_adopt_captures_plan import _volume

    src = _volume(db_session, "Hecho a mano", "xx-hand-003", captures_adopted_at=datetime(2026, 11, 20))

    with pytest.raises(HTTPException) as refused:
        refuse_if_adopted_away(db_session, [src.id])

    assert refused.value.detail["code"] == "captures_adopted_away" and refused.value.detail["into"] is None
