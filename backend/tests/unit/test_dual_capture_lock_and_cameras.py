"""POST /cameras/capture/dual: an insert whose volume cannot be locked, and a camera not connected.

An insert (afterRecordId) locks the volume's records and then its row
(app.core.record_sequence.lock_volume_records) before the volume checks.
When records keep being added meanwhile the lock is refused: the session
is rolled back and the capture answered 409 with VOLUME_CHANGED_MESSAGE,
before any camera is asked or number taken. A capture that inserts
nothing does not lock.

After the refusals, each camera is asked whether it is connected, camera 0
first, and the asking stops at the first that is not: the capture answers
200 with success false and an error naming that camera, and nothing is
taken or stored.

The unit and the fake camera are those of test_capture_refusal_lens_af.py.

    python -m pytest tests/unit/test_dual_capture_lock_and_cameras.py

Version: 0.5.0
"""

import pytest

import capture.service as capture_service
from app.api import cameras_capture_checks
from tests.unit.test_capture_refusal_lens_af import lens  # noqa: F401  (fixture)
from tests.unit.test_capture_refusals_set_up import _counts, _dual, _ok
from tests.unit.test_testing_space_capture import backend, lookups, unit  # noqa: F401  (fixtures)


def _counter(unit):
    from app.models.volume import Volume
    unit.db.expire_all()
    return unit.db.get(Volume, unit.real_volume.id).capture_counter


@pytest.fixture
def rollbacks(lens, monkeypatch):
    calls = []
    real = lens.db.rollback

    def rollback():
        calls.append(1)
        return real()

    monkeypatch.setattr(lens.db, "rollback", rollback)
    return calls


# ---- the insert's lock ----------------------------------------------------

@pytest.mark.unit
def test_an_insert_whose_volume_keeps_changing_is_a_409_rolled_back_before_any_camera(lens, rollbacks, monkeypatch):
    from app.core.record_sequence import VOLUME_CHANGED_MESSAGE, VolumeChangedError
    locked = []

    def refused(db, volume_id):
        locked.append(volume_id)
        raise VolumeChangedError("records kept being added")

    monkeypatch.setattr(cameras_capture_checks, "lock_volume_records", refused)
    shots, counts, counter = list(lens.backend.requested), _counts(lens), _counter(lens)

    resp = _dual(lens, lens.real_volume.id, after_record_id=lens.real_record_id)

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == VOLUME_CHANGED_MESSAGE
    assert locked == [lens.real_volume.id]
    assert rollbacks == [1]
    assert lens.backend.requested == shots
    assert _counts(lens) == counts
    assert _counter(lens) == counter


@pytest.mark.unit
def test_a_dual_capture_that_inserts_nothing_locks_nothing(lens, monkeypatch):
    monkeypatch.setattr(cameras_capture_checks, "lock_volume_records", lambda db, cid: pytest.fail("the volume was locked"))

    _ok(_dual(lens, lens.real_volume.id))


# ---- the cameras' connection ----------------------------------------------

@pytest.mark.unit
@pytest.mark.parametrize("missing,named,asked", [
    ({0}, 0, [0]),
    ({1}, 1, [0, 1]),
    ({0, 1}, 0, [0]),
], ids=["camera_0", "camera_1", "both"])
def test_a_camera_not_connected_is_named_and_nothing_is_taken(lens, monkeypatch, missing, named, asked):
    shots, counts, counter = list(lens.backend.requested), _counts(lens), _counter(lens)
    seen = []
    real = capture_service.is_camera_connected

    # Only the asking after the refusals is recorded: the camera checks before it read the fake directly.
    def connected(idx):
        seen.append(idx)
        return idx not in missing and real(idx)

    monkeypatch.setattr(capture_service, "is_camera_connected", connected)

    resp = _dual(lens, lens.real_volume.id)

    assert resp.status_code == 200, resp.text
    assert resp.json()["success"] is False
    assert resp.json()["error"] == f"Camera {named} is not connected"
    assert seen == asked
    assert lens.backend.requested == shots
    assert _counts(lens) == counts
    assert _counter(lens) == counter
