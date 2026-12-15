"""Quick scan: a capture in flight against a removal, the download's revision, FIFOs, and the capture's own folder.

A. A capture in flight and a removal exclude each other. The capture
   route marks the session while it runs; collected and discard answer 409
   `quick_scan_capture_running` while the mark is there, and a reservation
   on a session being removed answers 409 `quick_scan_removing`.
B. The download is recorded only while the session's revision is the one
   read when the ZIP began, even when two activities share a timestamp.
C. A picture's name that holds a FIFO is answered 404 at once.
D. The capture opens its folder through the same descriptors as removal,
   and refuses before the shutter when it cannot.

    python -m pytest tests/unit/test_quick_scan_in_flight.py

Version: 0.5.0
"""

import os
import shutil
import threading
from pathlib import Path

import pytest

from tests.unit.test_quick_scan import (  # noqa: F401  (fixtures)
    _capture, _jpeg_bytes, _start, cams, people,
)


def _folder(root, sid):
    return root / ".captua-quick-scan" / sid


def _row(db, sid):
    from app.models.quick_scan import QuickScanSession
    db.expire_all()
    return db.get(QuickScanSession, sid)


def _x_session(ana, sid):
    """A second database session holding the owner's session, as a capture running in another request does."""
    from app.core import quick_scan as qs
    from app.core.db import SessionLocal
    from app.models.user import User
    x = SessionLocal()
    return x, qs.owned_session(x, x.get(User, ana.id), sid)


# ---------------------------------------------------------------------------
# A. A capture in flight and a removal
# ---------------------------------------------------------------------------

@pytest.mark.unit
@pytest.mark.parametrize("route", ["collected", "discard"])
def test_a_removal_waits_for_a_capture_in_flight_which_then_stores_its_picture(
        client, db_session, people, cams, override_projects_root, route):
    """The verifier's sequence: a capture reserved its number and the camera wrote the file; the person confirms."""
    from app.core import quick_scan as qs
    h, ana = people["operator"][1], people["operator"][0]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    assert client.get(f"/quick-scan/sessions/{sid}/download", headers=h).status_code == 200
    qs.capture_started(sid)
    try:
        x, sess = _x_session(ana, sid)
        seqs, capture_no = qs.reserve_numbers(x, sess, 1)
        out = qs.session_dir(sess) / qs.picture_name(seqs[0])
        out.write_bytes(_jpeg_bytes())
        resp = client.post(f"/quick-scan/sessions/{sid}/{route}", headers=h)
        assert resp.status_code == 409, resp.text
        assert resp.json()["detail"]["code"] == "quick_scan_capture_running"
        assert out.read_bytes() == _jpeg_bytes()
        assert _row(db_session, sid).state == "open"
        qs.store_picture(x, sess, seqs[0], capture_no, "left", out, None)
        qs.touch(x, sess)
        x.commit()
        x.close()
    finally:
        qs.capture_ended(sid)
    assert client.get("/quick-scan/session", headers=h).json()["session"]["count"] == 3
    assert client.get(f"/quick-scan/sessions/{sid}/download", headers=h).status_code == 200
    assert client.post(f"/quick-scan/sessions/{sid}/collected", headers=h).status_code == 200


@pytest.mark.unit
def test_a_reservation_on_a_session_being_removed_is_refused(client, db_session, people, cams):
    from app.core import quick_scan as qs
    from app.core.db import SessionLocal
    from app.models.quick_scan import QuickScanSession
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    row = _row(db_session, sid)
    row.state = "removing"
    db_session.commit()
    x = SessionLocal()
    try:
        with pytest.raises(qs.QuickScanRefused) as refused:
            qs.reserve_numbers(x, x.get(QuickScanSession, sid), 1)
    finally:
        x.close()
    assert (refused.value.status, refused.value.code) == (409, "quick_scan_removing")
    assert _row(db_session, sid).next_seq == 1


@pytest.mark.unit
def test_the_mark_is_cleared_after_a_failed_and_after_a_refused_capture(client, db_session, people, cams):
    from app.core import quick_scan as qs
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    cams.fail = {0}
    assert _capture(client, h, sid).status_code == 500
    assert qs.capture_running(sid) is False
    cams.fail = set()
    cams.raw = True
    assert _capture(client, h, sid).status_code == 409
    assert qs.capture_running(sid) is False
    cams.raw = False
    assert _capture(client, h, sid).status_code == 200
    assert qs.capture_running(sid) is False
    assert client.post(f"/quick-scan/sessions/{sid}/discard", headers=h).status_code == 200


@pytest.mark.unit
def test_the_mark_is_cleared_after_a_capture_refused_for_its_format(client, db_session, people, cams, monkeypatch):
    import capture.service as capture_service
    from app.core import quick_scan as qs
    from capture.backends.errors import CaptureFormatUnavailableError

    def refused(configs, output_paths, stagger_ms=20):
        raise CaptureFormatUnavailableError("the camera's format could not be set to JPEG")

    h = people["operator"][1]
    sid = _start(client, h)["id"]
    monkeypatch.setattr(capture_service, "quick_scan_capture", refused)
    resp = _capture(client, h, sid)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "quick_scan_format_unavailable"
    assert qs.capture_running(sid) is False
    assert client.post(f"/quick-scan/sessions/{sid}/discard", headers=h).status_code == 200


@pytest.mark.unit
def test_two_captures_in_flight_keep_the_mark_until_both_end(client, db_session, people, cams):
    from app.core import quick_scan as qs
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    qs.capture_started(sid)
    qs.capture_started(sid)
    try:
        qs.capture_ended(sid)
        assert qs.capture_running(sid) is True
        assert client.post(f"/quick-scan/sessions/{sid}/discard", headers=h).status_code == 409
    finally:
        qs.capture_ended(sid)
    assert qs.capture_running(sid) is False
    assert client.post(f"/quick-scan/sessions/{sid}/discard", headers=h).status_code == 200


@pytest.mark.unit
def test_a_picture_gone_before_it_is_stored_is_a_failed_capture(client, db_session, people, cams, monkeypatch):
    from app.core import quick_scan as qs
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    real = qs.store_picture

    def vanished(db, session, seq, capture_no, side, master, client_capture_id):
        Path(master).unlink()
        return real(db, session, seq, capture_no, side, master, client_capture_id)

    monkeypatch.setattr(qs, "store_picture", vanished)
    resp = _capture(client, h, sid, cameras="left")
    assert resp.status_code == 500
    assert resp.json()["detail"]["code"] == "quick_scan_capture_failed"
    assert qs.capture_running(sid) is False


@pytest.mark.unit
def test_a_capture_that_loses_the_race_with_a_removal_is_not_found_and_leaves_no_folder(
        client, db_session, people, cams, override_projects_root, monkeypatch):
    """The verifier's X4: the discard completes while the capture is in its camera set-up checks."""
    import app.api.quick_scan as api
    from fastapi.testclient import TestClient
    from app.core import quick_scan as qs
    from app.main import app
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    real = api._sides_and_indices

    def discard_meanwhile(raw_devices, cameras):
        out = real(raw_devices, cameras)
        assert client.post(f"/quick-scan/sessions/{sid}/discard", headers=h).status_code == 200
        return out

    monkeypatch.setattr(api, "_sides_and_indices", discard_meanwhile)
    shots = len(cams.configs)
    resp = TestClient(app, raise_server_exceptions=False).post(
        f"/quick-scan/sessions/{sid}/capture", headers=h, json={"cameras": "left"})
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "not_found"
    assert not _folder(override_projects_root, sid).exists()
    assert len(cams.configs) == shots
    assert qs.capture_running(sid) is False


@pytest.mark.unit
def test_a_reservation_on_a_removed_session_is_not_found(client, db_session, people, cams,
                                                         override_projects_root):
    """The verifier's X3: the capture read the session open, then a removal deleted it."""
    from app.core import quick_scan as qs
    h, ana = people["operator"][1], people["operator"][0]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    x, sess = _x_session(ana, sid)
    try:
        _ = (sess.id, sess.root)
        assert client.post(f"/quick-scan/sessions/{sid}/discard", headers=h).status_code == 200
        with pytest.raises(qs.QuickScanRefused) as refused:
            qs.reserve_numbers(x, sess, 1)
    finally:
        x.close()
    assert (refused.value.status, refused.value.code) == (404, "not_found")
    assert not _folder(override_projects_root, sid).exists()


# ---------------------------------------------------------------------------
# B. The download's revision
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_capture_with_the_same_timestamp_during_a_stream_leaves_the_download_unrecorded(
        client, db_session, people, cams, monkeypatch):
    from datetime import datetime
    from app.core import quick_scan as qs, quick_scan_download
    monkeypatch.setattr(qs, "utcnow", lambda: datetime(2026, 12, 4, 12, 0, 0))
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    stream = quick_scan_download.zip_stream(_row(db_session, sid), chunk_size=16)
    next(stream)
    assert _capture(client, h, sid).status_code == 200
    assert _row(db_session, sid).last_activity_at == datetime(2026, 12, 4, 12, 0, 0)
    for _ in stream:
        pass
    assert _row(db_session, sid).downloaded_at is None
    assert client.post(f"/quick-scan/sessions/{sid}/collected", headers=h).status_code == 409


@pytest.mark.unit
def test_every_capture_and_deletion_raises_the_revision(client, db_session, people, cams):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _row(db_session, sid).revision == 0
    assert _capture(client, h, sid).status_code == 200
    assert _row(db_session, sid).revision == 1
    assert client.delete(f"/quick-scan/sessions/{sid}/images/1", headers=h).status_code == 200
    assert _row(db_session, sid).revision == 2


# ---------------------------------------------------------------------------
# C. A FIFO in a picture's place
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_fifo_in_a_pictures_place_is_answered_404_at_once(client, db_session, people, cams,
                                                            override_projects_root):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    master = _folder(override_projects_root, sid) / "0001.jpg"
    master.unlink()
    os.mkfifo(master)
    out = {}
    worker = threading.Thread(target=lambda: out.setdefault(
        "resp", client.get(f"/quick-scan/sessions/{sid}/images/1/file", headers=h)), daemon=True)
    worker.start()
    worker.join(5)
    hung = worker.is_alive()
    if hung:
        os.close(os.open(master, os.O_WRONLY | os.O_NONBLOCK))
        worker.join(5)
    assert not hung, "the file route blocked on a FIFO"
    assert out["resp"].status_code == 404
    assert client.get(f"/quick-scan/sessions/{sid}/images/2/file", headers=h).status_code == 200


# ---------------------------------------------------------------------------
# D. The capture's own folder
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_capture_refuses_a_session_folder_replaced_by_a_symlink_before_the_shutter(
        client, db_session, people, cams, override_projects_root, tmp_path):
    from app.core import quick_scan as qs
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    folder = _folder(override_projects_root, sid)
    shutil.rmtree(folder)
    decoys = tmp_path / "archive"
    (decoys / "thumbnails").mkdir(parents=True)
    names = ("0001.jpg", "0003.jpg", "0003.cr2", "0003_preview.jpg", "thumbnails/0003.jpg")
    for name in names:
        (decoys / name).write_bytes(b"ARCHIVAL")
    folder.symlink_to(decoys, target_is_directory=True)
    cams.raw = True
    shots = len(cams.configs)
    resp = _capture(client, h, sid)
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "quick_scan_folder_refused"
    assert len(cams.configs) == shots
    assert all((decoys / name).read_bytes() == b"ARCHIVAL" for name in names)
    assert qs.capture_running(sid) is False


@pytest.mark.unit
def test_a_refused_capture_removes_only_its_own_files_through_the_folder(client, db_session, people, cams,
                                                                        override_projects_root):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    folder = _folder(override_projects_root, sid)
    (folder / "00031.jpg").write_bytes(b"not this capture's")
    cams.raw = True
    assert _capture(client, h, sid).status_code == 409
    assert sorted(p.name for p in folder.iterdir() if p.is_file()) == ["0001.jpg", "0002.jpg", "00031.jpg"]
