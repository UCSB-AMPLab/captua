"""Quick scan, slice 4: a person copies their quick-scan pictures to a USB drive on the unit (NEH-354).

The copy is the testing volume's copy (app.core.usb_copy) with another
source: the session's pictures, read through the session's folder opened
with O_NOFOLLOW (app.core.quick_scan_usb.UsbSource), renumbered densely into
one folder named after the session's start, and each read back from the
drive after its pages were dropped from the cache, and compared with the
SHA-256 stored when it was taken. The pictures are removed from the unit
only after a copy that wrote and verified every picture and unmounted the
drive, and only while the session holds exactly the pictures copied.

A. The routes: the drive list, the start and the status, each answered
   with named fields only; another person's session or job is not found.
B. The copy: names, bytes, the folder, the verification, the removal and
   the log; a second copy of a session the drive already holds.
C. No removal after any failure: mount, full, write, read (a picture
   replaced by a symlink), verification, unmount, the storage override on
   the drive.
D. No removal when the session changed during the copy: a capture, a
   deletion, a capture in flight at the end.
E. The unit: one slot shared with the testing volumes' copies; a restart
   (and a camera-kind change, which restarts the backend) refused while a
   quick scan copy runs, and a copy refused while a restart is pending.
F. The unit's own screen: the drive list and the start of a copy answer
   only a request the kiosk's browser sends to the backend's loopback
   address directly (app.api.auth.request_is_local); a request through
   nginx, from any device, is refused with 403 `quick_scan_usb_unit_only`
   whatever forwarding or Host header it carries, and nothing is mounted,
   copied or removed. The status stays readable through nginx by the
   person who started the copy.

The drives, the helper and the clock are stood in for as in
tests/unit/test_testing_space_usb.py.

    python -m pytest tests/unit/test_quick_scan_usb.py

Version: 0.5.0
"""

import os
import threading

import pytest

from tests.unit.test_quick_scan import _capture, _logs, _start, _user, cams  # noqa: F401  (fixture)
from tests.unit.test_camera_kind import helper  # noqa: F401  (fixture)
from tests.unit.test_testing_space_usb import WAIT_SECONDS, drives  # noqa: F401  (fixture)

STATUS_KEYS = {"job_id", "state", "done", "total", "bytes_done", "bytes_total", "error", "folder", "drive",
               "unmounted", "verified", "removed", "kept"}


@pytest.fixture
def people(client, db_session):
    return {
        "operator": _user(db_session, "ana", "operator", quick_scan=True),
        "plain": _user(db_session, "beto", "operator"),
        "other": _user(db_session, "otto", "operator", quick_scan=True),
        "visitor": _user(db_session, "vera", "quick_scan"),
        "testing": _user(db_session, "u-testing", "testing"),
    }


def _session_with(client, h, captures=1, cameras="both"):
    """A session with `captures` captures, finished, so that another person may start one (app.core.camera_hold)."""
    sid = _start(client, h)["id"]
    for _ in range(captures):
        resp = _capture(client, h, sid, cameras=cameras)
        assert resp.status_code == 200, resp.text
    assert client.post("/quick-scan/session/finish", headers=h).status_code == 200
    return sid


def _kiosk(**kwargs):
    """A client on the unit's own screen: the kiosk's browser asking the backend at its loopback address directly."""
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app, client=("127.0.0.1", 50000), base_url="http://localhost:8000", **kwargs)


def _copy(client, h, sid, device="sda1"):
    """The copy, asked for on the unit's own screen (the `client` the test passes reads everything else)."""
    return _kiosk().post(f"/quick-scan/sessions/{sid}/usb-copy", headers=h, json={"device": device})


def _wait(job_id):
    from app.core import usb_copy_registry
    job = usb_copy_registry.usb_copies.wait(job_id, WAIT_SECONDS)
    assert job is not None and job.state in ("done", "failed"), job and job.to_dict()
    return job


def _run(client, h, sid):
    resp = _copy(client, h, sid)
    assert resp.status_code == 202, resp.text
    job = _wait(resp.json()["job_id"])
    status = client.get(f"/quick-scan/sessions/{sid}/usb-copy/status/{job.id}", headers=h)
    assert status.status_code == 200, status.text
    return status.json()


def _held(client, drives, h, sid):
    """A copy started and held at its free-space reading, after the mount: its job id."""
    drives.gate = threading.Event()
    resp = _copy(client, h, sid)
    assert resp.status_code == 202, resp.text
    assert drives.gate_reached.wait(WAIT_SECONDS)
    return resp.json()["job_id"]


def _on_drive(drives, device="sda1", name="STICK"):
    root = drives.base / name
    if not root.exists():
        root = drives.stash(device)
    if not root.exists():
        return {}
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _pictures(db, sid):
    """{seq: bytes} of the session's pictures on the unit, read from the rows' files."""
    from app.core import quick_scan as qs
    from app.models.quick_scan import QuickScanImage, QuickScanSession
    db.expire_all()
    session = db.get(QuickScanSession, sid)
    if session is None:
        return None
    rows = db.query(QuickScanImage).filter(QuickScanImage.session_id == sid).order_by(QuickScanImage.seq).all()
    return {r.seq: (qs.session_dir(session) / r.filename).read_bytes() for r in rows}


def _kept(status, code):
    assert status["state"] == "done" and status["error"] is None and status["removed"] is None, status
    assert status["kept"] == code, status


def _failed(status, code):
    assert status["state"] == "failed" and status["error"] == code, status
    assert status["removed"] is None, status


# ---------------------------------------------------------------------------
# A. The routes
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_drive_list_names_the_drives_with_named_fields_only(client, drives, people):
    h = people["operator"][1]
    resp = _kiosk().get("/quick-scan/usb-drives", headers=h)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"drives": [{"name": "sda1", "label": "STICK", "size": 16 * 10 ** 9, "fstype": "vfat",
                                       "free_bytes": None}], "active": None, "busy": False}


@pytest.mark.unit
def test_the_drive_list_names_ones_own_copy_and_only_says_busy_for_anothers(client, drives, cams, people):
    h, other = people["operator"][1], people["other"][1]
    sid = _session_with(client, h)
    job_id = _held(client, drives, h, sid)
    mine = _kiosk().get("/quick-scan/usb-drives", headers=h).json()
    assert mine["active"] == {"session_id": sid, "job_id": job_id} and mine["busy"] is True
    theirs = _kiosk().get("/quick-scan/usb-drives", headers=other).json()
    assert theirs == {"drives": theirs["drives"], "active": None, "busy": True}
    drives.gate.set()
    _wait(job_id)


@pytest.mark.unit
def test_the_status_is_answered_with_named_fields_only(client, drives, cams, people):
    h = people["operator"][1]
    sid = _session_with(client, h)
    status = _run(client, h, sid)
    assert set(status) == STATUS_KEYS


@pytest.mark.unit
def test_another_persons_session_and_job_are_not_found(client, drives, cams, people):
    h, other = people["operator"][1], people["other"][1]
    sid = _session_with(client, h)
    resp = _copy(client, other, sid)
    assert resp.status_code == 404 and resp.json()["detail"]["code"] == "not_found", resp.text
    job_id = _held(client, drives, h, sid)
    resp = client.get(f"/quick-scan/sessions/{sid}/usb-copy/status/{job_id}", headers=other)
    assert resp.status_code == 404, resp.text
    other_sid = _session_with(client, other)
    resp = client.get(f"/quick-scan/sessions/{other_sid}/usb-copy/status/{job_id}", headers=other)
    assert resp.status_code == 404, resp.text
    drives.gate.set()
    _wait(job_id)


@pytest.mark.unit
def test_a_session_with_no_pictures_is_refused(client, drives, people):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    resp = _copy(client, h, sid)
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "usb_empty", resp.text
    assert drives.calls == []


@pytest.mark.unit
def test_a_device_not_offered_is_refused(client, drives, cams, people):
    h = people["operator"][1]
    sid = _session_with(client, h)
    resp = _copy(client, h, sid, device="mmcblk0p2")
    assert resp.status_code == 422 and resp.json()["detail"]["code"] == "usb_not_eligible", resp.text
    assert drives.calls == []


@pytest.mark.unit
@pytest.mark.parametrize("who", ["plain", "visitor"])
def test_the_owner_copies_with_the_switch_off_and_the_quick_scan_only_account_copies(
        client, drives, cams, people, db_session, who):
    """An operator whose switch was turned off after taking pictures, and a quick-scan-only account."""
    from app.models.user import User
    user, h = people[who]
    if who == "plain":
        db_session.query(User).filter(User.id == user.id).update({User.quick_scan: True})
        db_session.commit()
    sid = _session_with(client, h)
    if who == "plain":
        db_session.query(User).filter(User.id == user.id).update({User.quick_scan: False})
        db_session.commit()
    assert _kiosk().get("/quick-scan/usb-drives", headers=h).status_code == 200
    status = _run(client, h, sid)
    assert status["state"] == "done" and status["removed"] == 2, status


@pytest.mark.unit
def test_the_testing_account_and_a_reviewer_reach_no_quick_scan_usb_route(client, drives, cams, people,
                                                                          db_session):
    reviewer = _user(db_session, "rita", "reviewer")[1]
    sid = _session_with(client, people["operator"][1])
    for h in (people["testing"][1], reviewer):
        assert _kiosk().get("/quick-scan/usb-drives", headers=h).status_code == 403
        assert _copy(client, h, sid).status_code == 403
        assert client.get(f"/quick-scan/sessions/{sid}/usb-copy/status/x", headers=h).status_code == 403


# ---------------------------------------------------------------------------
# B. The copy
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_copy_writes_the_pictures_renumbered_verifies_them_and_removes_them(client, drives, cams, people,
                                                                                db_session):
    from app.core import quick_scan as qs
    from app.models.quick_scan import QuickScanSession
    h = people["operator"][1]
    sid = _session_with(client, h, captures=2)
    assert client.delete(f"/quick-scan/sessions/{sid}/images/2", headers=h).status_code == 200
    pictures = _pictures(db_session, sid)
    assert sorted(pictures) == [1, 3, 4]
    folder = qs.folder_name(db_session.get(QuickScanSession, sid))
    directory = qs.session_dir(db_session.get(QuickScanSession, sid))
    status = _run(client, h, sid)
    size = sum(map(len, pictures.values()))
    assert status == {"job_id": status["job_id"], "state": "done", "done": 3, "total": 3, "bytes_done": size,
                      "bytes_total": size, "error": None, "folder": folder, "drive": "STICK", "unmounted": True,
                      "verified": True, "removed": 3, "kept": None}
    assert _on_drive(drives) == {f"{folder}/{folder}_{n:04d}.jpg": pictures[seq]
                                 for n, seq in enumerate(sorted(pictures), start=1)}
    assert client.get("/quick-scan/session", headers=h).json() == {"session": None}
    assert not directory.exists()
    assert [c[0] for c in drives.calls] == ["mount", "umount"]
    assert _logs(db_session, "quick_scan_collected_usb") == [("ana", "ana", "3 pictures, %d bytes, usb" % size)]
    assert [log[0] for log in _logs(db_session, "quick_scan_usb_copy_started")] == ["ana"]
    ended = _logs(db_session, "quick_scan_usb_copy_ended")
    assert len(ended) == 1 and "result done" in ended[0][2] and "removed 3" in ended[0][2], ended


@pytest.mark.unit
def test_each_picture_is_read_back_from_the_drive_after_its_pages_were_dropped(client, drives, cams, people,
                                                                               monkeypatch):
    """The drop is asked for on the written file after its fsync, and on the file opened again for the read."""
    from app.core import usb_copy
    events = []
    real_drop = usb_copy._drop_cache

    def drop(fd):
        events.append(("drop", os.fstat(fd).st_ino))
        return real_drop(fd)

    real_read = usb_copy._read_back

    def read_back(path, expected):
        events.append(("read", os.stat(path).st_ino))
        return real_read(path, expected)

    monkeypatch.setattr(usb_copy, "_drop_cache", drop)
    monkeypatch.setattr(usb_copy, "_read_back", read_back)
    h = people["operator"][1]
    sid = _session_with(client, h)
    assert _run(client, h, sid)["verified"] is True
    reads = [e for e in events if e[0] == "read"]
    assert len(reads) == 2
    for _kind, inode in reads:
        assert events.count(("drop", inode)) == 2, events


@pytest.mark.unit
def test_a_second_copy_to_a_drive_that_holds_the_folder_writes_a_folder_of_its_own(client, drives, cams, people,
                                                                                  db_session):
    from app.core import quick_scan as qs
    from app.models.quick_scan import QuickScanSession
    h = people["operator"][1]
    sid = _session_with(client, h, captures=1)
    folder = qs.folder_name(db_session.get(QuickScanSession, sid))
    stash = drives.stash("sda1")
    (stash / folder).mkdir(parents=True)
    (stash / folder / "kept.txt").write_bytes(b"earlier")
    status = _run(client, h, sid)
    assert status["state"] == "done" and status["folder"] == f"{folder}-2" and status["removed"] == 2, status
    assert (stash / folder / "kept.txt").read_bytes() == b"earlier"
    assert sorted(_on_drive(drives)) == [f"{folder}-2/{folder}_0001.jpg", f"{folder}-2/{folder}_0002.jpg",
                                         f"{folder}/kept.txt"]


# ---------------------------------------------------------------------------
# C. No removal after any failure
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_no_removal_when_the_drive_cannot_be_unmounted(client, drives, cams, people, db_session):
    h = people["operator"][1]
    sid = _session_with(client, h)
    before = _pictures(db_session, sid)
    drives.fail.add("umount")
    status = _run(client, h, sid)
    _failed(status, "usb_unmount")
    assert status["verified"] is True and status["unmounted"] is False
    assert _pictures(db_session, sid) == before
    assert _logs(db_session, "quick_scan_collected_usb") == []


@pytest.mark.unit
def test_no_removal_when_the_storage_override_lies_on_the_drive(client, drives, cams, people, db_session,
                                                                monkeypatch):
    from app.core import usb_copy
    h = people["operator"][1]
    sid = _session_with(client, h)
    before = _pictures(db_session, sid)
    monkeypatch.setattr(usb_copy, "_override_on", lambda mountpoint: True)
    _failed(_run(client, h, sid), "usb_unmount")
    assert _pictures(db_session, sid) == before


@pytest.mark.unit
def test_no_removal_when_a_picture_on_the_drive_does_not_match(client, drives, cams, people, db_session,
                                                              monkeypatch):
    """The drive gives back other bytes than were written: the read-back's digest differs from the stored one."""
    from app.core import usb_copy
    h = people["operator"][1]
    sid = _session_with(client, h)
    before = _pictures(db_session, sid)
    real_drop = usb_copy._drop_cache

    # The file is spoiled through the written file's descriptor: the read-back then reads other bytes.
    def drop(fd):
        real_drop(fd)
        try:
            os.pwrite(fd, b"\x00\x00\x00\x00", 100)
        except OSError:
            pass  # the read-back's descriptor is read-only

    monkeypatch.setattr(usb_copy, "_drop_cache", drop)
    status = _run(client, h, sid)
    _failed(status, "usb_verify")
    assert status["verified"] is False and status["unmounted"] is True
    assert _pictures(db_session, sid) == before


@pytest.mark.unit
def test_no_removal_when_the_stored_digest_does_not_match_the_picture(client, drives, cams, people, db_session):
    from app.models.quick_scan import QuickScanImage
    h = people["operator"][1]
    sid = _session_with(client, h)
    before = _pictures(db_session, sid)
    db_session.query(QuickScanImage).filter(QuickScanImage.seq == 2).update({QuickScanImage.sha256: "0" * 64})
    db_session.commit()
    _failed(_run(client, h, sid), "usb_verify")
    assert _pictures(db_session, sid) == before


@pytest.mark.unit
def test_a_picture_replaced_by_a_symlink_is_not_copied_and_nothing_is_removed(client, drives, cams, people,
                                                                             db_session, tmp_path):
    from app.core import quick_scan as qs
    from app.models.quick_scan import QuickScanSession
    h = people["operator"][1]
    sid = _session_with(client, h)
    directory = qs.session_dir(db_session.get(QuickScanSession, sid))
    decoy = tmp_path / "decoy.jpg"
    decoy.write_bytes(b"not a picture of the session")
    (directory / "0002.jpg").unlink()
    (directory / "0002.jpg").symlink_to(decoy)
    status = _run(client, h, sid)
    _failed(status, "usb_read")
    assert decoy.read_bytes() == b"not a picture of the session"
    assert b"not a picture of the session" not in _on_drive(drives).values()
    assert (directory / "0001.jpg").is_file() and (directory / "0002.jpg").is_symlink()
    assert client.get("/quick-scan/session", headers=h).json()["session"]["count"] == 2
    assert [c[0] for c in drives.calls] == ["mount", "umount"]


@pytest.mark.unit
@pytest.mark.parametrize("how", ["mount", "full", "write"])
def test_no_removal_after_a_mount_full_or_write_failure(client, drives, cams, people, db_session, monkeypatch,
                                                       how):
    from app.core import usb_copy
    h = people["operator"][1]
    sid = _session_with(client, h)
    before = _pictures(db_session, sid)
    if how == "mount":
        drives.fail.add("mount")
    elif how == "full":
        drives.free = 0
    else:
        def broken(job, src, dest, expected=None):
            raise usb_copy._Failed(usb_copy.USB_WRITE)
        monkeypatch.setattr(usb_copy, "_copy_one", broken)
    status = _run(client, h, sid)
    _failed(status, {"mount": "usb_mount", "full": "usb_full", "write": "usb_write"}[how])
    assert status["verified"] is False
    assert _pictures(db_session, sid) == before


# ---------------------------------------------------------------------------
# D. No removal when the session changed during the copy
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_capture_during_the_copy_keeps_every_picture(client, drives, cams, people, db_session):
    h = people["operator"][1]
    sid = _session_with(client, h)
    job_id = _held(client, drives, h, sid)
    assert _capture(client, h, sid).status_code == 200
    drives.gate.set()
    _wait(job_id)
    status = client.get(f"/quick-scan/sessions/{sid}/usb-copy/status/{job_id}", headers=h).json()
    _kept(status, "quick_scan_changed_during_copy")
    assert status["verified"] is True and status["unmounted"] is True
    assert sorted(_pictures(db_session, sid)) == [1, 2, 3, 4]
    assert _logs(db_session, "quick_scan_collected_usb") == []


@pytest.mark.unit
def test_a_deletion_during_the_copy_keeps_every_other_picture(client, drives, cams, people, db_session):
    h = people["operator"][1]
    sid = _session_with(client, h)
    job_id = _held(client, drives, h, sid)
    assert client.delete(f"/quick-scan/sessions/{sid}/images/1", headers=h).status_code == 200
    drives.gate.set()
    _wait(job_id)
    status = client.get(f"/quick-scan/sessions/{sid}/usb-copy/status/{job_id}", headers=h).json()
    # The deleted picture's file is gone before the copy reaches it: the copy fails on it. Either way nothing
    # else is removed.
    assert status["removed"] is None, status
    assert status["error"] == "usb_read" or status["kept"] == "quick_scan_changed_during_copy", status
    assert sorted(_pictures(db_session, sid)) == [2]


@pytest.mark.unit
def test_a_deletion_after_every_picture_was_written_and_verified_keeps_the_others(client, drives, cams, people,
                                                                                db_session, monkeypatch):
    """Held just before the unmount, with every picture on the drive and verified: the revision has moved on."""
    from app.core import usb_copy
    h = people["operator"][1]
    sid = _session_with(client, h)
    reached, release = threading.Event(), threading.Event()
    real = usb_copy._override_on

    def held(mountpoint):
        reached.set()
        assert release.wait(WAIT_SECONDS)
        return real(mountpoint)

    monkeypatch.setattr(usb_copy, "_override_on", held)
    resp = _copy(client, h, sid)
    assert resp.status_code == 202, resp.text
    assert reached.wait(WAIT_SECONDS)
    assert client.delete(f"/quick-scan/sessions/{sid}/images/1", headers=h).status_code == 200
    release.set()
    job = _wait(resp.json()["job_id"])
    status = job.to_dict()
    _kept(status, "quick_scan_changed_during_copy")
    assert status["verified"] is True and status["done"] == 2
    assert sorted(_pictures(db_session, sid)) == [2]


@pytest.mark.unit
def test_a_capture_in_flight_when_the_copy_ends_keeps_every_picture(client, drives, cams, people, db_session):
    from app.core import quick_scan as qs
    h = people["operator"][1]
    sid = _session_with(client, h)
    before = _pictures(db_session, sid)
    job_id = _held(client, drives, h, sid)
    qs.capture_started(sid)
    try:
        drives.gate.set()
        _wait(job_id)
    finally:
        qs.capture_ended(sid)
    status = client.get(f"/quick-scan/sessions/{sid}/usb-copy/status/{job_id}", headers=h).json()
    _kept(status, "quick_scan_capture_running")
    assert _pictures(db_session, sid) == before
    assert client.get("/quick-scan/session", headers=h).json()["session"]["id"] == sid


@pytest.mark.unit
def test_the_expiry_run_leaves_a_session_being_copied_for_its_next_run(client, drives, cams, people, db_session):
    from app.core import quick_scan as qs
    from app.core import quick_scan_expiry as qe
    from app.core.db import SessionLocal
    from app.models.quick_scan import QuickScanSession
    h = people["operator"][1]
    sid = _session_with(client, h)
    row = db_session.get(QuickScanSession, sid)
    row.kept_since_capture = (qe.KEEP_DAYS + 1) * 86400
    db_session.commit()
    job_id = _held(client, drives, h, sid)
    assert qs.copying(sid)
    x = SessionLocal()
    try:
        assert qe.expire_sessions(x) == {"expired": 0, "skipped": 1}
    finally:
        x.close()
    assert _pictures(db_session, sid)
    drives.gate.set()
    job = _wait(job_id)
    assert job.to_dict()["removed"] == 2 and not qs.copying(sid)


@pytest.mark.unit
def test_the_copy_count_ends_with_a_copy_that_fails_or_never_starts(client, drives, cams, people, monkeypatch):
    from app.core import quick_scan as qs, usb_copy
    h = people["operator"][1]
    sid = _session_with(client, h)
    drives.fail.add("mount")
    _failed(_run(client, h, sid), "usb_mount")
    assert not qs.copying(sid)
    monkeypatch.setattr(usb_copy, "_start_thread", lambda target, args: (_ for _ in ()).throw(RuntimeError("no")))
    assert _kiosk(raise_server_exceptions=False).post(f"/quick-scan/sessions/{sid}/usb-copy", headers=h,
                                                      json={"device": "sda1"}).status_code == 500
    assert not qs.copying(sid)


@pytest.mark.unit
def test_an_administrators_delete_during_the_copy_is_not_held_and_nothing_else_is_removed(
        client, drives, cams, people, db_session):
    """As the owner's discard: the administrator chose to remove the pictures; the copy then finds them gone."""
    admin = _user(db_session, "jefa", "admin")[1]
    h = people["operator"][1]
    sid = _session_with(client, h)
    job_id = _held(client, drives, h, sid)
    resp = client.delete(f"/quick-scan/sessions/{sid}/admin", headers=admin)
    assert resp.status_code == 200, resp.text
    drives.gate.set()
    _wait(job_id)
    status = client.get(f"/quick-scan/sessions/{sid}/usb-copy/status/{job_id}", headers=h).json()
    assert status["removed"] is None, status
    assert status["error"] == "usb_read" or status["kept"] == "not_found", status
    assert _logs(db_session, "quick_scan_collected_usb") == []


@pytest.mark.unit
def test_a_session_discarded_during_the_copy_is_reported_and_nothing_else_is_removed(client, drives, cams,
                                                                                    people, db_session):
    h = people["operator"][1]
    sid = _session_with(client, h)
    job_id = _held(client, drives, h, sid)
    assert client.post(f"/quick-scan/sessions/{sid}/discard", headers=h).status_code == 200
    drives.gate.set()
    _wait(job_id)
    status = client.get(f"/quick-scan/sessions/{sid}/usb-copy/status/{job_id}", headers=h).json()
    assert status["removed"] is None, status
    assert status["error"] == "usb_read" or status["kept"] == "not_found", status


# ---------------------------------------------------------------------------
# E. The unit
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_one_slot_for_quick_scan_and_testing_volume_copies(client, drives, cams, people):
    from types import SimpleNamespace
    from app.core import usb_copy, usb_copy_registry
    h = people["operator"][1]
    sid = _session_with(client, h)
    job_id = _held(client, drives, h, sid)
    volume = SimpleNamespace(id=1, testing=True)
    with pytest.raises(usb_copy.UsbRefused) as busy:
        usb_copy_registry.usb_copies.start(None, volume, "sda1", "admin")
    assert busy.value.code == "usb_copy_busy"
    other = _session_with(client, people["other"][1])
    resp = _copy(client, people["other"][1], other)
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "usb_copy_busy", resp.text
    assert usb_copy_registry.usb_copies.active() == {"volume_id": None, "job_id": job_id}
    drives.gate.set()
    _wait(job_id)


@pytest.mark.unit
def test_a_restart_is_refused_while_a_quick_scan_copy_runs(client, drives, cams, people):
    from app.core import unit_activity
    h = people["operator"][1]
    sid = _session_with(client, h)
    job_id = _held(client, drives, h, sid)
    assert unit_activity.in_progress(unit_activity.FILE_COPY)
    assert unit_activity.reserve_restart() is False
    drives.gate.set()
    _wait(job_id)
    assert not unit_activity.in_progress(unit_activity.FILE_COPY)
    assert unit_activity.reserve_restart() is True
    unit_activity.release_restart()


@pytest.mark.unit
def test_a_camera_kind_change_is_refused_while_a_quick_scan_copy_runs(client, drives, cams, people, db_session,
                                                                      monkeypatch, helper):
    """A change of the camera kind restarts the backend: refused with a code of its own, nothing stored or run."""
    from app.core import camera_kind
    from tests.unit.test_camera_kind import _effect
    admin = _user(db_session, "jefa", "admin")[1]
    _effect(monkeypatch, "picamera2")
    h = people["operator"][1]
    sid = _session_with(client, h)
    job_id = _held(client, drives, h, sid)
    resp = client.put("/system/camera-kind", headers=admin, json={"kind": "chdk"})
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "usb_copy_running", resp.text
    assert camera_kind.stored_choice() is None and helper.runs == []
    drives.gate.set()
    _wait(job_id)


@pytest.mark.unit
def test_no_copy_starts_while_a_restart_is_pending(client, drives, cams, people):
    from app.core import unit_activity, usb_copy_registry
    h = people["operator"][1]
    sid = _session_with(client, h)
    assert unit_activity.reserve_restart() is True
    resp = _copy(client, h, sid)
    assert resp.status_code == 503 and resp.json()["detail"]["code"] == "backend_restarting", resp.text
    assert usb_copy_registry.usb_copies.running() is None and drives.calls == []
    assert not unit_activity.in_progress(unit_activity.FILE_COPY)


@pytest.mark.unit
def test_a_thread_that_cannot_start_releases_the_slot_and_the_count(client, drives, cams, people, monkeypatch):
    from app.core import unit_activity, usb_copy, usb_copy_registry
    h = people["operator"][1]
    sid = _session_with(client, h)

    def no_thread(target, args):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(usb_copy, "_start_thread", no_thread)
    resp = _kiosk(raise_server_exceptions=False).post(
        f"/quick-scan/sessions/{sid}/usb-copy", headers=h, json={"device": "sda1"})
    assert resp.status_code == 500
    assert usb_copy_registry.usb_copies.running() is None
    assert not unit_activity.in_progress(unit_activity.FILE_COPY)


@pytest.mark.unit
def test_the_copy_drives_no_camera_and_holds_none(client, drives, cams, people):
    """A copy is not camera work: another person may take pictures while it runs once the hold is released."""
    from app.core import unit_activity
    h = people["operator"][1]
    sid = _session_with(client, h)
    configs = len(cams.configs)
    job_id = _held(client, drives, h, sid)
    assert not unit_activity.in_progress(unit_activity.CAMERA)
    drives.gate.set()
    _wait(job_id)
    assert len(cams.configs) == configs


# ---------------------------------------------------------------------------
# F. The unit's own screen
# ---------------------------------------------------------------------------

# What nginx (nginx.conf, location /api/) sends on: a peer on the Docker
# bridge, the client's Host, X-Real-IP and X-Forwarded-For. A client can put
# any of these in its own request; nginx overwrites X-Real-IP and appends to
# X-Forwarded-For, and the peer stays the bridge.
NGINX_PEER = ("172.30.0.2", 41000)
FORGED = [
    {},
    {"Host": "localhost"},
    {"Host": "127.0.0.1:8000"},
    {"X-Real-IP": "127.0.0.1"},
    {"X-Forwarded-For": "127.0.0.1"},
    {"Forwarded": "for=127.0.0.1"},
    {"Host": "localhost", "X-Real-IP": "127.0.0.1", "X-Forwarded-For": "127.0.0.1"},
]


def _through_nginx():
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app, client=NGINX_PEER, base_url="http://captua.local")


def _unit_only(resp):
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"]["code"] == "quick_scan_usb_unit_only", resp.text


@pytest.mark.unit
@pytest.mark.parametrize("forged", FORGED, ids=lambda h: ",".join(f"{k}={v}" for k, v in h.items()) or "none")
@pytest.mark.parametrize("where", ["nginx", "testclient"])
def test_a_request_not_from_the_units_own_screen_is_refused_and_nothing_is_copied(
        client, drives, cams, people, db_session, forged, where):
    h = people["operator"][1]
    sid = _session_with(client, h)
    before = _pictures(db_session, sid)
    remote = _through_nginx() if where == "nginx" else client
    if where == "nginx":
        forged = {"X-Real-IP": "192.168.10.77", "X-Forwarded-For": "192.168.10.77", **forged}
    _unit_only(remote.get("/quick-scan/usb-drives", headers={**h, **forged}))
    _unit_only(remote.post(f"/quick-scan/sessions/{sid}/usb-copy", headers={**h, **forged}, json={"device": "sda1"}))
    assert drives.calls == [] and drives.lsblk_calls == 0
    assert _pictures(db_session, sid) == before
    assert _logs(db_session, "quick_scan_usb_copy_started") == []


@pytest.mark.unit
def test_a_loopback_request_through_a_proxy_on_the_unit_is_refused(client, drives, cams, people):
    """A loopback peer that names a client in a forwarding header is a proxy, not the kiosk's browser."""
    h = people["operator"][1]
    sid = _session_with(client, h)
    _unit_only(_kiosk().post(f"/quick-scan/sessions/{sid}/usb-copy", json={"device": "sda1"},
                             headers={**h, "X-Forwarded-For": "192.168.10.77"}))
    _unit_only(_kiosk().get("/quick-scan/usb-drives", headers={**h, "Host": "captua.local"}))
    assert drives.calls == []


@pytest.mark.unit
def test_the_status_of_ones_own_copy_is_readable_from_another_device(client, drives, cams, people):
    h = people["operator"][1]
    sid = _session_with(client, h)
    resp = _copy(client, h, sid)
    assert resp.status_code == 202, resp.text
    job = _wait(resp.json()["job_id"])
    status = _through_nginx().get(f"/quick-scan/sessions/{sid}/usb-copy/status/{job.id}",
                                  headers={**h, "X-Real-IP": "192.168.10.77"})
    assert status.status_code == 200 and status.json()["removed"] == 2, status.text


@pytest.mark.unit
def test_the_kiosk_page_may_send_the_two_requests_with_its_session_cookie(client, drives, people):
    """Credentialed CORS from http://localhost, for these two routes only, with the CSRF header allowed."""
    k = _kiosk()
    for method, path in (("GET", "/quick-scan/usb-drives"), ("POST", f"/quick-scan/sessions/{'a' * 32}/usb-copy")):
        pre = k.options(path, headers={"Origin": "http://localhost", "Access-Control-Request-Method": method,
                                       "Access-Control-Request-Headers": "content-type,x-requested-with"})
        assert pre.status_code == 200, pre.text
        assert pre.headers["access-control-allow-origin"] == "http://localhost"
        assert pre.headers["access-control-allow-credentials"] == "true"
    h = people["operator"][1]
    got = k.get("/quick-scan/usb-drives", headers={**h, "Origin": "http://localhost"})
    assert got.status_code == 200, got.text
    assert got.headers["access-control-allow-origin"] == "http://localhost"
    assert got.headers["access-control-allow-credentials"] == "true"
    for origin in ("http://captua.local", "http://evil.example"):
        other = k.options("/quick-scan/usb-drives", headers={"Origin": origin, "Access-Control-Request-Method": "GET"})
        assert other.headers.get("access-control-allow-origin") != origin


# ---------------------------------------------------------------------------
# G. Round 2: the drive's mount, every restart path, the revision guard
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_drive_mounted_through_fuse_is_not_written_and_nothing_is_removed(client, drives, cams, people, db_session,
                                                                         monkeypatch):
    """lsblk says exfat for a drive exfat-fuse mounted; the kernel's mount table says fuseblk: refused before writing."""
    from app.core import usb_drives
    real = usb_drives._read_mount_table

    def fuse_table():
        return "\n".join(line.replace(" vfat ", " fuseblk ") if line.startswith("/dev/sda1 ") else line
                         for line in real().splitlines()) + "\n"

    monkeypatch.setattr(usb_drives, "_read_mount_table", fuse_table)
    h = people["operator"][1]
    sid = _session_with(client, h)
    before = _pictures(db_session, sid)
    status = _run(client, h, sid)
    _failed(status, "usb_unverifiable")
    assert status["unmounted"] is True and status["done"] == 0
    assert _on_drive(drives) == {}
    assert [c[0] for c in drives.calls] == ["mount", "umount"]
    assert _pictures(db_session, sid) == before


@pytest.mark.unit
@pytest.mark.parametrize("fstype", ["vfat", "exfat"])
def test_a_drive_mounted_by_the_kernel_driver_is_written(client, drives, cams, people, monkeypatch, fstype):
    from app.core import usb_drives
    real = usb_drives._read_mount_table
    monkeypatch.setattr(usb_drives, "_read_mount_table", lambda: real().replace(" vfat ", f" {fstype} "))
    h = people["operator"][1]
    sid = _session_with(client, h)
    assert _run(client, h, sid)["removed"] == 2


@pytest.mark.unit
@pytest.mark.parametrize("action", ["reboot", "poweroff"])
def test_power_is_refused_while_a_quick_scan_copy_runs(client, drives, cams, people, monkeypatch, action):
    import app.api.system_camera_kind as system_camera_kind
    import app.api.system_power as system_power
    monkeypatch.setattr(system_power.shutil, "which", lambda name: "/usr/bin/sudo")
    monkeypatch.setattr(system_power.os.path, "exists", lambda p: True)
    ran = []
    monkeypatch.setattr(system_power, "_run_power_action", lambda a: ran.append(a))
    h = people["operator"][1]
    sid = _session_with(client, h)
    job_id = _held(client, drives, h, sid)
    resp = client.post("/system/power", headers=h, json={"action": action})
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == {"code": "usb_copy_running",
                                     "message": system_camera_kind._CAMERA_KIND_REFUSALS["usb_copy_running"]}
    assert ran == []
    drives.gate.set()
    _wait(job_id)
    resp = client.post("/system/power", headers=h, json={"action": action})
    assert resp.status_code == 200 and ran == [action], resp.text


@pytest.mark.unit
def test_the_restart_after_pairing_is_not_made_while_a_quick_scan_copy_runs(client, drives, cams, people,
                                                                          monkeypatch):
    from app.core import fisqua_pairing_policy, system_helper
    runs = []
    monkeypatch.setattr(system_helper, "supports", lambda verb: True)
    monkeypatch.setattr(system_helper, "run", lambda verb: runs.append(verb) or True)
    h = people["operator"][1]
    sid = _session_with(client, h)
    job_id = _held(client, drives, h, sid)
    assert fisqua_pairing_policy.restart_after_link() == "restart_needed"
    assert runs == []
    drives.gate.set()
    _wait(job_id)


@pytest.mark.unit
def test_a_picture_taken_and_deleted_during_the_copy_keeps_the_others_though_the_rows_are_as_copied(
        client, drives, cams, people, db_session):
    """The rows are the ones copied again, with their digests; only the revision tells that the session changed."""
    h = people["operator"][1]
    sid = _session_with(client, h)
    job_id = _held(client, drives, h, sid)
    assert _capture(client, h, sid).status_code == 200
    for seq in (3, 4):
        assert client.delete(f"/quick-scan/sessions/{sid}/images/{seq}", headers=h).status_code == 200
    assert sorted(_pictures(db_session, sid)) == [1, 2]
    drives.gate.set()
    _wait(job_id)
    status = client.get(f"/quick-scan/sessions/{sid}/usb-copy/status/{job_id}", headers=h).json()
    _kept(status, "quick_scan_changed_during_copy")
    assert sorted(_pictures(db_session, sid)) == [1, 2]


@pytest.mark.unit
def test_remove_after_usb_copy_refuses_another_revision_with_the_same_rows(client, cams, people, db_session):
    from app.core import quick_scan_usb
    from app.models.quick_scan import QuickScanImage, QuickScanSession
    user, h = people["operator"]
    sid = _session_with(client, h)
    db_session.expire_all()
    row = db_session.get(QuickScanSession, sid)
    copied = {i.seq: i.sha256 for i in db_session.query(QuickScanImage).filter(QuickScanImage.session_id == sid)}
    assert quick_scan_usb.remove_after_usb_copy(db_session, sid, user.id, row.revision - 1, copied, "ana") == \
        (None, "quick_scan_changed_during_copy")
    assert sorted(_pictures(db_session, sid)) == [1, 2]
    db_session.expire_all()
    row = db_session.get(QuickScanSession, sid)
    assert quick_scan_usb.remove_after_usb_copy(db_session, sid, user.id, row.revision, copied, "ana") == (2, None)
