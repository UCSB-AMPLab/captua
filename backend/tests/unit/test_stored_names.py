"""The stored and sent names that keep the entity's old name, collection, after the rename to volume.

What the code calls a collection is renamed to volume in the database, the
API and the code. Some names written under the old one are stored on units
or sent to Fisqua, and stay as they are: the seven system log actions, the
`collection_id=` text in a system log row's detail, the volume-layout
journal's `collection_id` key, and the Fisqua fields `captuaCollectionId`
and `collectionId`. Each test here pins one of them with the literal value,
written as a unit running 0.4.x writes it, so a rename of the value fails
here before it reaches a unit. Fisqua's rename maps are pinned by
tests/unit/test_adopt_map.py, and the system log screen's labels for the
seven actions by frontend/src/lib/system-log.test.ts.

    python -m pytest tests/unit/test_stored_names.py

Version: 0.5.0
"""

import json

import pytest

from tests.unit.test_capture_manifest_export import _export, tenant, vol  # noqa: F401  (fixtures)
from tests.unit.test_fisqua_outbox import fisqua  # noqa: F401  (fixture)
from tests.unit.test_fisqua_queue import QueueTransport, _ok_ack, _qitem, _queue, _sync, _volumes, synced  # noqa: F401
from tests.unit.test_list_import import _as as _as_importer, _item, _list_with, _post, reports_root  # noqa: F401
from tests.unit.test_volume_layout_by_stem import (  # noqa: F401  (fixtures)
    _assert_migrated, _Crash, capture_settings, data_dir, legacy,
)


def _volume(db_session, stem="xx-test-007"):
    from app.models.volume import Volume
    from app.models.project import Project

    project = Project(name="Fondo")
    db_session.add(project)
    db_session.commit()
    volume = Volume(name="Tomo 7", project_id=project.id, filename_stem=stem)
    db_session.add(volume)
    db_session.commit()
    db_session.refresh(volume)
    return volume


def _log_row(db_session, action, detail):
    from datetime import datetime, timezone
    from app.models.system_log import SystemLog

    db_session.add(SystemLog(level="INFO", category="capture", action=action, actor="op",
                             subject="Tomo 7", detail=detail, created_at=datetime.now(timezone.utc)))
    db_session.commit()


# ---------------------------------------------------------------------------
# System log actions
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_seven_volume_actions_keep_their_stored_values():
    """Guards the rename: units hold rows with these actions, and the system log screen labels them by these values."""
    from app.core import stored_names as sn

    assert (sn.ACTION_VOLUME_CREATED, sn.ACTION_VOLUME_PROMOTED, sn.ACTION_VOLUME_RENAMED,
            sn.ACTION_VOLUME_TAKEN_BACK, sn.ACTION_VOLUME_DELETED, sn.ACTION_VOLUME_MOVED,
            sn.ACTION_VOLUMES_MOVED) == (
        "collection_created", "collection_promoted", "collection_renamed",
        "collection_taken_back", "collection_deleted", "collection_moved", "collections_moved")


@pytest.mark.unit
def test_creating_a_volume_logs_collection_created(client, db_session):
    """Guards the rename: the action written for a new volume is the 0.4.x value."""
    from app.main import app
    from app.api.auth import get_current_user
    from app.models.project import Project
    from app.models.system_log import SystemLog
    from app.models.user import User

    project = Project(name="Fondo")
    db_session.add(project)
    db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: User(
        username="adm", email="adm@example.com", hashed_password="x", role="admin", is_active=True)
    resp = client.post("/volumes/", json={"name": "Tomo 1", "project_id": project.id,
                                              "filename_stem": "xx-test-001"})
    assert resp.status_code in (200, 201), resp.text
    db_session.expire_all()
    assert db_session.query(SystemLog).filter(SystemLog.action == "collection_created").count() == 1


# ---------------------------------------------------------------------------
# The volume id in a system log row's detail
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_turn_event_written_by_0_4_is_found_for_its_volume(db_session):
    """Guards the rename: a full rescan's completion written by 0.4.x still counts, so the rescan earns no second turn."""
    from app.core.recapture_turn import RESCAN_COMPLETED_ACTION, has_event

    volume = _volume(db_session)
    _log_row(db_session, RESCAN_COMPLETED_ACTION, f"collection_id={volume.id} filename_stem=xx-test-007")

    assert has_event(db_session, RESCAN_COMPLETED_ACTION, volume.id)
    # The space after the id: volume 7's event is not volume 70's.
    assert not has_event(db_session, RESCAN_COMPLETED_ACTION, volume.id * 10)


@pytest.mark.unit
def test_the_turn_names_the_volume_of_a_completion_written_by_0_4(db_session):
    """Guards the rename: the turn reads the volume id out of a 0.4.x completion's detail."""
    from app.core.recapture_turn import COMPLETED_ACTION, turn

    volume = _volume(db_session)
    _log_row(db_session, COMPLETED_ACTION, f"collection_id={volume.id} filename_stem=xx-test-007")

    assert turn(db_session, pending=1) == {
        "state": "new", "unlockedBy": {"volumeId": volume.id, "name": "Tomo 7"}}


@pytest.mark.unit
def test_a_turn_event_is_written_in_the_0_4_format(db_session):
    """Guards the rename: rows written now are found by the same patterns as the rows already on units."""
    from app.core.recapture_turn import COMPLETED_ACTION, record_event
    from app.models.system_log import SystemLog

    volume = _volume(db_session)
    record_event(db_session, COMPLETED_ACTION, volume, "op")
    db_session.commit()

    row = db_session.query(SystemLog).filter(SystemLog.action == COMPLETED_ACTION).one()
    assert row.detail == f"collection_id={volume.id} filename_stem=xx-test-007"


@pytest.mark.unit
def test_raising_the_capture_counter_logs_the_volume_in_the_0_4_format(db_session):
    """Guards the rename: the detail of capture_counter_raised opens with the 0.4.x text."""
    from app.core.capture_counter import RAISE_ACTION, raise_capture_counter
    from app.models.system_log import SystemLog

    volume = _volume(db_session)
    raise_capture_counter(db_session, "xx-test-007", 5, apply=True)

    row = db_session.query(SystemLog).filter(SystemLog.action == RAISE_ACTION).one()
    assert row.detail == f"collection_id={volume.id} from=0 to=5"


# ---------------------------------------------------------------------------
# The volume-layout journal
# ---------------------------------------------------------------------------

# A 0.4.x journal's batch keys and entry keys.
_BATCH_KEYS_0_4 = {"version", "root", "collection_id", "entries"}
_ENTRY_KEYS_0_4 = {
    "image_id", "record_id", "collection_id", "capture_id", "file_path", "filename", "adopt", "from", "to",
    "sidecar_from", "sidecar_to", "raw_from", "raw_to", "thumb_from", "thumb_to", "thumb_clear", "freed",
    "preview_freed",
}


def _as_written_by_0_4(d: dict, keys: set) -> dict:
    """`d` with the one key a 0.4.x journal does not have renamed to collection_id, the key 0.4.x wrote."""
    unknown = set(d) - keys
    assert len(unknown) <= 1, unknown
    out = dict(d)
    for k in unknown:
        out["collection_id"] = out.pop(k)
    assert set(out) == keys
    return out


@pytest.mark.unit
def test_a_journal_left_pending_by_0_4_is_completed_at_start(db_session, legacy, monkeypatch):
    """Guards the rename: a volume-layout journal with the 0.4.x key collection_id is replayed at start.

    The batch is interrupted at its first move, which leaves the journal
    pending; the journal is then written back with 0.4.x's keys, whatever
    keys this release wrote, and the start-up migration completes it.
    """
    import app.core.volume_layout as vl
    import app.core.volume_layout_journal as vlj

    real_move = vl._move

    def crash(src, dst):
        raise _Crash()

    monkeypatch.setattr(vl, "_move", crash)
    with pytest.raises(_Crash):
        vl.migrate_volume_layout(db_session)
    db_session.rollback()
    monkeypatch.setattr(vl, "_move", real_move)

    pending = vlj.read_layout_journal()
    old = _as_written_by_0_4(pending, _BATCH_KEYS_0_4)
    old["entries"] = [_as_written_by_0_4(e, _ENTRY_KEYS_0_4) for e in pending["entries"]]
    vlj._journal_file().write_text(json.dumps(old))

    vl.migrate_volume_layout_at_startup(db_session)

    assert vlj.read_layout_journal() is None
    _assert_migrated(db_session, legacy)


# ---------------------------------------------------------------------------
# Fisqua
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_capture_manifest_names_the_volume_captuaCollectionId(client, vol):
    """Guards the rename: Fisqua reads the unit's volume id from captuaCollectionId (exchange contract)."""
    vol.record()
    resp = _export(client, vol.col)
    assert resp.status_code == 200, resp.text
    [volume] = resp.json()["volumes"]
    assert volume["captuaCollectionId"] == vol.col.id
    assert "captuaVolumeId" not in volume


@pytest.mark.unit
def test_the_list_import_report_names_each_volume_captuaCollectionId(client, db_session, reports_root):
    """Guards the rename: the import report gives each new volume's id as captuaCollectionId."""
    _as_importer("op", "admin")
    resp = _post(client, _list_with([_item()]))
    assert resp.status_code == 200, resp.text
    [created] = resp.json()["volumes"]
    assert created["captuaCollectionId"] == _volumes(db_session)["xx-test-901"].id


@pytest.mark.unit
def test_the_queue_acknowledgement_names_the_volume_collectionId(synced, db_session):
    """Guards the rename: the queue acknowledgement gives each applied item's volume as collectionId, not volumeId."""
    item = _qitem()
    transport = QueueTransport(queues=[_queue([item])], acks=[_ok_ack()])
    _sync(db_session, transport)

    [ack] = transport.acks_sent
    assert ack["applied"] == [{"itemId": item["itemId"], "collectionId": _volumes(db_session)["xx-test-901"].id}]
