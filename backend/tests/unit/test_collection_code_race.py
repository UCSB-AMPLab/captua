"""PATCH /collections/{id} in fisqua mode when the volume's row changes between the unlocked read and the lock.

A change of filename_stem or external_id is checked twice: on the row read
without a lock, before Fisqua is asked (_check_new_codes_before_the_lock),
and again on the row read under the lock (_code_override_under_the_lock).
A volume that does not exist at the first read is asked nothing of Fisqua
and answered 404 by the locked read. When another request commits a
change to the row between the two reads, the second check answers on the
committed row: a stem the body clears, which the row has gained meanwhile,
is a 422 `stem_required`; a code that equalled the stored one at the first
read and differs from the committed one is a 403 `volumes_from_fisqua`
from an operator; and from an admin it is checked with Fisqua now, unless
Captua keeps the volume on the unit. Each refusal rolls the session back,
leaves the committed row as it is and logs nothing.

The change in between is committed by a wrapper around the first check, in
the session the request uses, so the locked read loads the committed row.

    python -m pytest tests/unit/test_collection_code_race.py

Version: 0.5.0
"""

import pytest

from tests.unit.test_capture_manifest_export import _as
from tests.unit.test_unit_mode import _detail, _logs, _project, _unit, _volume


@pytest.fixture
def lookups(monkeypatch):
    """The Fisqua check: each call's codes kept; with `refuse`, a call with a code is refused (422 unknown_reference_code)."""
    from app.core import unit_mode

    class Lookups(list):
        refuse = False

    asked = Lookups()

    def check(db, codes):
        asked.append(list(codes))
        if asked.refuse and codes:
            raise unit_mode.CodeRefused(422, "unknown_reference_code", "Fisqua does not know this code.",
                                        list(codes)[0])

    monkeypatch.setattr(unit_mode, "check_reference_codes", check)
    return asked


@pytest.fixture
def rollbacks(db_session, monkeypatch):
    calls = []
    real = db_session.rollback

    def rollback():
        calls.append(1)
        return real()

    monkeypatch.setattr(db_session, "rollback", rollback)
    return calls


def _changed_before_the_lock(monkeypatch, db_session, volume_id, **committed):
    """Commit *committed* to the volume's row right after the unlocked check, as another request would."""
    from app.api import collections
    from app.models.collection import Collection
    real = collections._check_new_codes_before_the_lock

    def check_then_change(*args, **kwargs):
        checked = real(*args, **kwargs)
        row = db_session.get(Collection, volume_id)
        for name, value in committed.items():
            setattr(row, name, value)
        db_session.commit()
        return checked

    monkeypatch.setattr(collections, "_check_new_codes_before_the_lock", check_then_change)


def _stored(db_session, volume_id):
    from app.models.collection import Collection
    db_session.expire_all()
    row = db_session.get(Collection, volume_id)
    return row.filename_stem, row.external_id, row.kept_on_unit


def _no_change_logged(db_session):
    assert _logs(db_session, "volume_code_override") == []
    assert _logs(db_session, "collection_renamed") == []


# ---- the row missing before the lock --------------------------------------

@pytest.mark.unit
def test_a_volume_missing_at_the_unlocked_read_is_a_404_and_fisqua_is_not_asked(client, db_session, lookups):
    _unit(db_session, "fisqua")

    resp = _as(client, "admin").patch("/collections/999999", json={"filename_stem": "xx-test-101"})

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Collection 999999 not found"
    assert lookups == []


# ---- the row changed between the reads ------------------------------------

@pytest.mark.unit
def test_a_stem_gained_before_the_lock_and_cleared_by_the_body_is_a_422_rolled_back(
        client, db_session, lookups, rollbacks, monkeypatch):
    _unit(db_session, "fisqua")
    vol = _volume(db_session, _project(db_session, "P"), stem=None)
    _changed_before_the_lock(monkeypatch, db_session, vol.id, filename_stem="xx-test-700")

    resp = _as(client, "admin").patch(f"/collections/{vol.id}", json={"filename_stem": None})

    _detail(resp, 422, "stem_required")
    assert rollbacks == [1]
    assert _stored(db_session, vol.id) == ("xx-test-700", None, False)
    assert lookups == [[]]
    _no_change_logged(db_session)


@pytest.mark.unit
def test_an_operators_code_that_differs_only_under_the_lock_is_a_403_rolled_back(
        client, db_session, lookups, rollbacks, monkeypatch):
    _unit(db_session, "fisqua")
    vol = _volume(db_session, _project(db_session, "P"), stem="xx-test-100")
    _changed_before_the_lock(monkeypatch, db_session, vol.id, filename_stem="xx-test-101")

    resp = _as(client, "operator").patch(f"/collections/{vol.id}", json={"filename_stem": "xx-test-100"})

    _detail(resp, 403, "volumes_from_fisqua")
    assert rollbacks == [1]
    assert _stored(db_session, vol.id) == ("xx-test-101", None, False)
    _no_change_logged(db_session)


@pytest.mark.unit
def test_an_admins_code_that_differs_only_under_the_lock_is_checked_with_fisqua_and_a_refusal_rolled_back(
        client, db_session, lookups, rollbacks, monkeypatch):
    _unit(db_session, "fisqua")
    vol = _volume(db_session, _project(db_session, "P"), stem="xx-test-100")
    _changed_before_the_lock(monkeypatch, db_session, vol.id, filename_stem="xx-test-101")
    lookups.refuse = True

    resp = _as(client, "admin").patch(f"/collections/{vol.id}", json={"filename_stem": "xx-test-100"})

    detail = _detail(resp, 422, "unknown_reference_code")
    assert detail["referenceCode"] == "xx-test-100"
    assert lookups == [[], ["xx-test-100"]]
    assert rollbacks == [1]
    assert _stored(db_session, vol.id) == ("xx-test-101", None, False)
    _no_change_logged(db_session)


@pytest.mark.unit
def test_an_admins_code_that_fisqua_knows_under_the_lock_is_saved_and_logged(
        client, db_session, lookups, rollbacks, monkeypatch):
    _unit(db_session, "fisqua")
    vol = _volume(db_session, _project(db_session, "P"), stem="xx-test-100")
    _changed_before_the_lock(monkeypatch, db_session, vol.id, filename_stem="xx-test-101")

    resp = _as(client, "admin").patch(f"/collections/{vol.id}", json={"filename_stem": "xx-test-100"})

    assert resp.status_code == 200, resp.text
    assert lookups == [[], ["xx-test-100"]]
    assert rollbacks == []
    assert _stored(db_session, vol.id) == ("xx-test-100", None, False)
    (log,) = _logs(db_session, "volume_code_override")
    assert "stem 'xx-test-101' -> 'xx-test-100'" in log.detail


@pytest.mark.unit
def test_a_volume_kept_on_the_unit_before_the_lock_is_not_checked_with_fisqua(
        client, db_session, lookups, rollbacks, monkeypatch):
    _unit(db_session, "fisqua")
    vol = _volume(db_session, _project(db_session, "P"), stem="xx-test-100")
    _changed_before_the_lock(monkeypatch, db_session, vol.id, filename_stem="xx-test-101", kept_on_unit=True)
    lookups.refuse = True

    resp = _as(client, "admin").patch(f"/collections/{vol.id}", json={"filename_stem": "xx-test-100"})

    assert resp.status_code == 200, resp.text
    assert lookups == [[]]
    assert rollbacks == []
    assert _stored(db_session, vol.id) == ("xx-test-100", None, True)
    assert len(_logs(db_session, "volume_code_override")) == 1
