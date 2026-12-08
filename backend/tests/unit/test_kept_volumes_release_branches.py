"""Releasing a kept volume: what is read again under the locks.

test_kept_on_unit.py covers the release's refusals before the locks, its
retries and its lock order. This file pins the two answers given from the
rows read under the locks: a volume deleted meanwhile (None, nothing
changed) and one released meanwhile (409 not_kept_on_unit).

    python -m pytest tests/unit/test_kept_volumes_release_branches.py

Version: 0.5.0
"""

import pytest

from tests.unit.test_kept_on_unit import _kept, _plain_volume


def _locks_then(monkeypatch, change):
    """_lock_in_id_order as it is, with `change(locked)` applied to the rows it answers."""
    from app.core import kept_volumes

    real = kept_volumes._lock_in_id_order

    def lock(db, ids, share=()):
        locked = real(db, ids, share=share)
        change(locked)
        return locked

    monkeypatch.setattr(kept_volumes, "_lock_in_id_order", lock)


@pytest.mark.unit
def test_a_volume_gone_by_the_locks_is_not_found_and_nothing_changes(db_session, monkeypatch):
    from app.core import kept_volumes
    from app.models.system_log import SystemLog

    volume = _plain_volume(db_session, "Kept", "xx-test-k1", kept=True)
    volume_id = volume.id
    _locks_then(monkeypatch, lambda locked: locked.pop(volume_id, None))
    assert kept_volumes.release(db_session, volume_id, "boss") is None
    assert _kept(db_session, volume_id) is True
    assert db_session.query(SystemLog).filter(SystemLog.action == "volume_released_from_unit").count() == 0


@pytest.mark.unit
def test_a_volume_released_by_the_locks_is_refused_as_not_kept(db_session, monkeypatch):
    from app.core import kept_volumes

    volume = _plain_volume(db_session, "Kept", "xx-test-k1", kept=True)
    volume_id = volume.id

    def released(locked):
        locked[volume_id].kept_on_unit = False

    _locks_then(monkeypatch, released)
    with pytest.raises(kept_volumes.KeepRefused) as refused:
        kept_volumes.release(db_session, volume_id, "boss")
    assert (refused.value.status, refused.value.code) == (409, "not_kept_on_unit")
    assert _kept(db_session, volume_id) is True
