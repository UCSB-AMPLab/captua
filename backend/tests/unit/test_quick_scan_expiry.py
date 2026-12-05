"""Quick scan, slice 6: the pictures nobody collected are removed after 7 days, or 24 hours after a download.

A. The date: 7 days after the last capture (or the start, before the
   first picture), which a deletion and a download do not move; 24 hours
   after a recorded download that was not confirmed; a capture or a
   deletion after the download brings the 7 days back. The session
   answers the date, which term applies and the unit's time zone.
B. The hourly run removes a session whose date is past through
   remove_session, and logs whose pictures, how many and why. It leaves a
   session before its date, one with a capture in flight (until the next
   run), one in `removing`, and one on a root the unit does not use now.
C. The clock: when now is earlier than a stored time, nothing is due;
   pictures are never removed before their date by the unit's clock.
D. Folders no row names: their pictures are removed once the newest file
   is more than 7 days old, through the descriptor chain; anything else,
   a symlink, a folder not named like a session, a session's own folder,
   is left.
E. The scheduler starts and stops beside the testing material's.
F. The migration that adds `last_capture_at`.

    python -m pytest tests/unit/test_quick_scan_expiry.py

Version: 0.5.0
"""

import importlib.util
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa

from tests.unit.test_quick_scan import (  # noqa: F401  (fixtures)
    _capture, _jpeg_bytes, _logs, _start, cams, people,
)

NOW = datetime(2026, 12, 5, 12, 0, 0)
SID_UNNAMED = "ab" * 16


def _row(db, sid):
    from app.models.quick_scan import QuickScanSession
    db.expire_all()
    return db.get(QuickScanSession, sid)


def _set(db, sid, **values):
    row = _row(db, sid)
    for name, value in values.items():
        setattr(row, name, value)
    db.commit()


def _run(now):
    """One run on a database session of its own, as the scheduler's thread runs it."""
    from app.core import quick_scan_expiry as qe
    from app.core.db import SessionLocal
    db = SessionLocal()
    try:
        return qe.run(db, now)
    finally:
        db.close()


def _folder(root, sid):
    return root / ".captua-quick-scan" / sid


def _session_with_pictures(client, people):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    return h, sid


# ---------------------------------------------------------------------------
# A. The date
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_date_is_7_days_after_the_last_capture_and_a_deletion_does_not_move_it(client, db_session, people,
                                                                                    cams):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    row = _row(db_session, sid)
    assert row.last_capture_at is None
    session = client.get("/quick-scan/session", headers=h).json()["session"]
    assert session["expires_after"] == "capture"
    assert datetime.fromisoformat(session["expires_at"]) == row.started_at + timedelta(days=7)
    assert _capture(client, h, sid).status_code == 200
    captured = _row(db_session, sid).last_capture_at
    assert captured is not None
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=3))
    assert client.delete(f"/quick-scan/sessions/{sid}/images/1", headers=h).status_code == 200
    assert _row(db_session, sid).last_capture_at == NOW - timedelta(days=3)
    session = client.get("/quick-scan/session", headers=h).json()["session"]
    assert datetime.fromisoformat(session["expires_at"]) == NOW + timedelta(days=4)
    assert session["time_zone"]


@pytest.mark.unit
def test_a_download_makes_it_24_hours_and_a_capture_after_it_brings_the_7_days_back(client, db_session, people,
                                                                                   cams):
    h, sid = _session_with_pictures(client, people)
    assert client.get(f"/quick-scan/sessions/{sid}/download", headers=h).status_code == 200
    downloaded = _row(db_session, sid).downloaded_at
    session = client.get("/quick-scan/session", headers=h).json()["session"]
    assert session["expires_after"] == "download"
    assert datetime.fromisoformat(session["expires_at"]) == downloaded + timedelta(hours=24)
    # The download does not move the 7 days' clock.
    assert _row(db_session, sid).last_capture_at <= downloaded
    assert _capture(client, h, sid).status_code == 200
    session = client.get("/quick-scan/session", headers=h).json()["session"]
    assert session["expires_after"] == "capture"
    assert datetime.fromisoformat(session["expires_at"]) == _row(db_session, sid).last_capture_at + timedelta(days=7)


# ---------------------------------------------------------------------------
# B. The hourly run
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_session_7_days_after_its_last_capture_is_removed_and_logged(client, db_session, people, cams,
                                                                       override_projects_root):
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=7), last_activity_at=NOW - timedelta(days=1))
    assert _run(NOW - timedelta(seconds=1)) == {"expired": 0, "skipped": 0, "unnamed": 0}
    assert _row(db_session, sid) is not None
    assert _run(NOW) == {"expired": 1, "skipped": 0, "unnamed": 0}
    assert _row(db_session, sid) is None
    assert not _folder(override_projects_root, sid).exists()
    [(actor, subject, detail)] = _logs(db_session, "quick_scan_expired")
    assert (actor, subject) == (None, "ana")
    assert detail.startswith("2 pictures, ") and "(7 days after the last capture)" in detail
    assert client.get("/quick-scan/session", headers=h).json() == {"session": None}


@pytest.mark.unit
def test_a_session_with_no_picture_counts_from_its_start(client, db_session, people, cams):
    sid = _start(client, people["operator"][1])["id"]
    _set(db_session, sid, started_at=NOW - timedelta(days=7))
    assert _run(NOW)["expired"] == 1
    [(_, subject, detail)] = _logs(db_session, "quick_scan_expired")
    assert subject == "ana" and detail.startswith("0 pictures")


@pytest.mark.unit
def test_an_unconfirmed_download_is_removed_24_hours_after_it(client, db_session, people, cams):
    h, sid = _session_with_pictures(client, people)
    assert client.get(f"/quick-scan/sessions/{sid}/download", headers=h).status_code == 200
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=1), downloaded_at=NOW - timedelta(hours=23, minutes=59))
    assert _run(NOW)["expired"] == 0
    assert _run(NOW + timedelta(minutes=1))["expired"] == 1
    [(_, subject, detail)] = _logs(db_session, "quick_scan_expired")
    assert subject == "ana" and "(24 hours after a download that was not confirmed)" in detail


@pytest.mark.unit
def test_a_session_with_a_capture_in_flight_is_left_for_the_next_run(client, db_session, people, cams,
                                                                     override_projects_root):
    from app.core import quick_scan as qs
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=8))
    qs.capture_started(sid)
    try:
        assert _run(NOW) == {"expired": 0, "skipped": 1, "unnamed": 0}
        row = _row(db_session, sid)
        assert row is not None and row.state == "open"
        assert (_folder(override_projects_root, sid) / "0001.jpg").exists()
        assert _logs(db_session, "quick_scan_expired") == []
    finally:
        qs.capture_ended(sid)
    assert _run(NOW)["expired"] == 1


@pytest.mark.unit
def test_a_capture_that_reserves_after_the_run_set_removing_is_refused(client, db_session, people, cams,
                                                                       monkeypatch):
    """The run decides under the row lock; a capture that marks itself after the check finds the session removing."""
    from app.core import quick_scan as qs
    from app.core.db import SessionLocal
    from app.models.quick_scan import QuickScanSession
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=8))
    refusals = []
    real = qs._remove_files

    def capture_arrives(folder, image, left):
        # Between the state change and the unlinks: a capture of this session reserves now.
        x = SessionLocal()
        try:
            with pytest.raises(qs.QuickScanRefused) as refused:
                qs.reserve_numbers(x, x.get(QuickScanSession, sid), 1)
            refusals.append(refused.value.code)
        finally:
            x.close()
        return real(folder, image, left)

    monkeypatch.setattr(qs, "_remove_files", capture_arrives)
    assert _run(NOW)["expired"] == 1
    assert refusals and set(refusals) == {"quick_scan_removing"}


@pytest.mark.unit
def test_a_session_left_removing_is_not_touched(client, db_session, people, cams, override_projects_root):
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=30), state="removing")
    assert _run(NOW) == {"expired": 0, "skipped": 0, "unnamed": 0}
    assert _row(db_session, sid).state == "removing"
    assert (_folder(override_projects_root, sid) / "0001.jpg").exists()


@pytest.mark.unit
def test_a_session_on_a_root_not_in_use_is_left_with_no_log_line(client, db_session, people, cams, tmp_path):
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=30), root=str(tmp_path / "unmounted"))
    assert _run(NOW) == {"expired": 0, "skipped": 1, "unnamed": 0}
    assert _row(db_session, sid) is not None
    assert _logs(db_session, "quick_scan_remove_refused") == []


@pytest.mark.unit
def test_every_owner_is_decided_on_its_own_date(client, db_session, people, cams):
    ana_h, ana_sid = _session_with_pictures(client, people)
    assert client.post("/quick-scan/session/finish", headers=ana_h).status_code == 200
    otto_h = people["other"][1]
    otto_sid = _start(client, otto_h)["id"]
    assert _capture(client, otto_h, otto_sid, cameras="left").status_code == 200
    _set(db_session, ana_sid, last_capture_at=NOW - timedelta(days=7, hours=1))
    _set(db_session, otto_sid, last_capture_at=NOW - timedelta(days=6, hours=23))
    assert _run(NOW)["expired"] == 1
    assert _row(db_session, ana_sid) is None and _row(db_session, otto_sid) is not None


# ---------------------------------------------------------------------------
# C. The clock
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_clock_behind_the_stored_times_removes_nothing(client, db_session, people, cams):
    """After a power cut the unit starts up to an hour behind: the stored times are then in its future."""
    from app.core import quick_scan_expiry as qe
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, last_capture_at=NOW + timedelta(hours=1), started_at=NOW + timedelta(hours=1))
    assert qe.due(_row(db_session, sid), NOW) is None
    assert _run(NOW)["expired"] == 0
    # A download recorded by a clock that was right, read by a clock an hour behind.
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=2), downloaded_at=NOW + timedelta(minutes=30))
    assert qe.due(_row(db_session, sid), NOW) is None
    assert _run(NOW)["expired"] == 0
    # Once the clock is right, the date is counted from the stored time and no sooner.
    assert _run(NOW + timedelta(minutes=30, hours=24) - timedelta(seconds=1))["expired"] == 0
    assert _run(NOW + timedelta(minutes=30, hours=24))["expired"] == 1


@pytest.mark.unit
def test_the_scheduler_reads_the_clock_seam(client, db_session, people, cams, monkeypatch):
    from app.core import quick_scan_expiry as qe
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=7))
    monkeypatch.setattr(qe, "_now", lambda: NOW - timedelta(minutes=1))
    assert qe.QuickScanExpiryScheduler().tick()["expired"] == 0
    monkeypatch.setattr(qe, "_now", lambda: NOW)
    assert qe.QuickScanExpiryScheduler().tick()["expired"] == 1


# ---------------------------------------------------------------------------
# D. Folders no row names
# ---------------------------------------------------------------------------

def _unnamed(root, sid=SID_UNNAMED, age_days=8, extra=()):
    folder = _folder(root, sid)
    (folder / "thumbnails").mkdir(parents=True)
    for name in ("0001.jpg", "0002.jpg"):
        (folder / name).write_bytes(_jpeg_bytes())
    (folder / "thumbnails" / "0001.jpg").write_bytes(_jpeg_bytes())
    for name in extra:
        (folder / name).write_bytes(b"other")
    _age(folder, age_days)
    return folder


def _age(folder, days):
    when = (NOW - timedelta(days=days) - datetime(1970, 1, 1)).total_seconds()
    for path in sorted(Path(folder).rglob("*"), reverse=True) + [Path(folder)]:
        os.utime(path, (when, when), follow_symlinks=False)


@pytest.mark.unit
def test_an_old_folder_no_row_names_has_its_pictures_removed_and_logged(client, db_session, override_projects_root):
    folder = _unnamed(override_projects_root)
    assert _run(NOW) == {"expired": 0, "skipped": 0, "unnamed": 1}
    assert not folder.exists()
    [(actor, subject, detail)] = _logs(db_session, "quick_scan_unnamed_removed")
    assert (actor, subject) == (None, SID_UNNAMED)
    assert detail.startswith("2 pictures, 1 thumbnails") and "no session names the folder" in detail


@pytest.mark.unit
def test_a_folder_no_row_names_is_kept_until_its_newest_file_is_7_days_old(client, db_session,
                                                                            override_projects_root):
    folder = _unnamed(override_projects_root, age_days=8)
    newest = (NOW - timedelta(days=6, hours=23) - datetime(1970, 1, 1)).total_seconds()
    os.utime(folder / "thumbnails" / "0001.jpg", (newest, newest))
    assert _run(NOW)["unnamed"] == 0
    assert (folder / "0001.jpg").exists()
    assert _run(NOW + timedelta(hours=1))["unnamed"] == 1


@pytest.mark.unit
def test_a_folder_dated_in_the_clocks_future_is_kept(client, db_session, override_projects_root):
    folder = _unnamed(override_projects_root, age_days=-1)
    assert _run(NOW)["unnamed"] == 0
    assert (folder / "0001.jpg").exists()


@pytest.mark.unit
def test_anything_but_a_picture_is_left_and_keeps_its_folder(client, db_session, override_projects_root):
    folder = _unnamed(override_projects_root, extra=("notes.txt", "0003.jpg.part"))
    assert _run(NOW)["unnamed"] == 1
    assert sorted(p.name for p in folder.iterdir()) == ["0003.jpg.part", "notes.txt"]
    [(_, _, detail)] = _logs(db_session, "quick_scan_unnamed_removed")
    assert "2 file(s) left on the unit" in detail


@pytest.mark.unit
def test_a_folder_not_named_like_a_session_and_a_symlinked_folder_are_left(client, db_session,
                                                                           override_projects_root, tmp_path):
    other = _unnamed(override_projects_root, sid="not-a-session")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "0001.jpg").write_bytes(b"keep me")
    link = _folder(override_projects_root, "cd" * 16)
    link.symlink_to(outside, target_is_directory=True)
    _age(outside, 30)
    assert _run(NOW)["unnamed"] == 0
    assert (other / "0001.jpg").exists()
    assert (outside / "0001.jpg").read_bytes() == b"keep me"
    assert link.is_symlink()


@pytest.mark.unit
def test_a_quick_scan_folder_that_is_a_symlink_is_not_followed(client, db_session, override_projects_root, tmp_path):
    outside = tmp_path / "elsewhere"
    _unnamed(outside)
    (override_projects_root / ".captua-quick-scan").symlink_to(outside / ".captua-quick-scan",
                                                               target_is_directory=True)
    assert _run(NOW)["unnamed"] == 0
    assert (_folder(outside, SID_UNNAMED) / "0001.jpg").exists()


@pytest.mark.unit
def test_a_sessions_own_folder_is_never_taken_for_one_no_row_names(client, db_session, people, cams,
                                                                    override_projects_root):
    h, sid = _session_with_pictures(client, people)
    _age(_folder(override_projects_root, sid), 30)
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=1))
    assert _run(NOW) == {"expired": 0, "skipped": 0, "unnamed": 0}
    assert (_folder(override_projects_root, sid) / "0001.jpg").exists()


@pytest.mark.unit
def test_a_session_in_removing_keeps_its_folder_named(client, db_session, people, cams, override_projects_root):
    h, sid = _session_with_pictures(client, people)
    _age(_folder(override_projects_root, sid), 30)
    _set(db_session, sid, state="removing", last_capture_at=NOW - timedelta(days=1))
    assert _run(NOW)["unnamed"] == 0
    assert (_folder(override_projects_root, sid) / "0001.jpg").exists()


# ---------------------------------------------------------------------------
# E. The scheduler
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_scheduler_starts_and_stops_as_the_others_do(monkeypatch):
    from app.core import quick_scan_expiry as qe
    from app.core.scheduler_control import StoppableWorker
    scheduler = qe.QuickScanExpiryScheduler()
    assert isinstance(scheduler, StoppableWorker)
    monkeypatch.setattr(qe, "START_DELAY_SECONDS", 3600)
    assert scheduler.start() is True and scheduler.is_running()
    assert scheduler.start() is True
    scheduler.stop()
    assert not scheduler.is_running()


@pytest.mark.unit
def test_the_application_starts_and_stops_it_beside_the_testing_expiry():
    import inspect
    from app import main
    src = inspect.getsource(main.lifespan)
    assert "quick_scan_expiry_scheduler.start()" in src and "quick_scan_expiry_scheduler.stop()" in src
    assert src.index("testing_expiry_scheduler.start()") < src.index("quick_scan_expiry_scheduler.start()")


@pytest.mark.unit
def test_one_run_at_a_time(db_session):
    from app.core import quick_scan_expiry as qe
    assert qe._run_lock.acquire(blocking=False)
    try:
        assert qe.QuickScanExpiryScheduler().tick() == {"status": "busy"}
    finally:
        qe._run_lock.release()


@pytest.mark.unit
def test_a_failed_run_is_logged(db_session, monkeypatch):
    from app.core import quick_scan_expiry as qe

    def broken(db, now=None):
        raise RuntimeError("disk gone")

    monkeypatch.setattr(qe, "expire_sessions", broken)
    assert qe.QuickScanExpiryScheduler().tick() is None
    [(actor, _, detail)] = _logs(db_session, "quick_scan_expiry_failed")
    assert actor is None and "disk gone" in detail


# ---------------------------------------------------------------------------
# F. The migration
# ---------------------------------------------------------------------------

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REVISION = "d3f7a1c5e9b2"


def _migration(revision):
    [path] = (BACKEND_ROOT / "alembic" / "versions").glob(f"{revision}_*.py")
    spec = importlib.util.spec_from_file_location(f"m_{revision}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _apply(engine, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            fn()


@pytest.mark.unit
def test_the_migration_follows_the_quick_scan_revision():
    mod = _migration(REVISION)
    assert (mod.revision, mod.down_revision) == (REVISION, "a9c3e5f7b2d4")


@pytest.mark.unit
def test_the_migration_adds_last_capture_at_from_the_newest_picture_and_drops_it(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    md = sa.MetaData()
    sa.Table("users", md, sa.Column("id", sa.Integer, primary_key=True),
             sa.Column("username", sa.String(150), nullable=False, unique=True),
             sa.Column("role", sa.String(50), nullable=False),
             sa.CheckConstraint("role IN ('admin','operator','reviewer','testing')", name="check_user_role"))
    md.create_all(engine)
    _apply(engine, _migration("a9c3e5f7b2d4").upgrade)
    session = ("INSERT INTO quick_scan_sessions (id, owner_id, owner_username, root, started_at, last_activity_at, "
               "next_seq, state) VALUES (:id, NULL, 'ana', '/r', '2026-12-01 10:00:00', '2026-12-04 10:00:00', 1, "
               ":state)")
    image = ("INSERT INTO quick_scan_images (session_id, seq, capture_no, side, filename, size, sha256, created_at) "
             "VALUES (:s, :seq, 1, 'left', '0001.jpg', 1, 'x', :at)")
    with engine.begin() as conn:
        conn.execute(sa.text(session), {"id": "a" * 32, "state": "open"})
        conn.execute(sa.text(session), {"id": "b" * 32, "state": "removing"})
        conn.execute(sa.text(image), {"s": "a" * 32, "seq": 1, "at": "2026-12-02 09:00:00"})
        conn.execute(sa.text(image), {"s": "a" * 32, "seq": 2, "at": "2026-12-03 09:00:00"})
    _apply(engine, _migration(REVISION).upgrade)
    with engine.begin() as conn:
        got = dict(conn.execute(sa.text("SELECT id, last_capture_at FROM quick_scan_sessions")).all())
    assert str(got["a" * 32]).startswith("2026-12-03 09:00:00") and got["b" * 32] is None
    _apply(engine, _migration(REVISION).downgrade)
    assert "last_capture_at" not in {c["name"] for c in sa.inspect(engine).get_columns("quick_scan_sessions")}


@pytest.mark.unit
def test_the_model_has_the_column():
    from app.models.quick_scan import QuickScanSession
    assert QuickScanSession.__table__.c.last_capture_at.nullable is True


# ---------------------------------------------------------------------------
# G. Rulings of 5 December: a root not in use is logged once; a ZIP being
#    sent holds the session for the run, and its count returns to zero
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_session_on_a_root_not_in_use_is_logged_once_per_process(client, db_session, people, cams, tmp_path):
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=30), root=str(tmp_path / "unmounted"))
    assert _run(NOW)["skipped"] == 1
    assert _run(NOW + timedelta(hours=1))["skipped"] == 1
    [(actor, subject, detail)] = _logs(db_session, "quick_scan_expiry_root_unavailable")
    assert (actor, subject) == (None, "ana") and sid in detail and "unmounted" in detail


def _zip_chunks_of(db_session, sid, record=True):
    from app.core import quick_scan as qs
    return qs.counted_stream(sid, qs.zip_stream(_row(db_session, sid), chunk_size=16, record=record))


@pytest.mark.unit
def test_a_session_with_a_zip_being_sent_is_left_for_the_next_run(client, db_session, people, cams):
    import asyncio
    from app.core import quick_scan as qs
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=8))

    async def scenario():
        stream = _zip_chunks_of(db_session, sid)
        await stream.__anext__()
        assert qs.streaming(sid)
        assert _run(NOW) == {"expired": 0, "skipped": 1, "unnamed": 0}
        async for _ in stream:
            pass
        assert not qs.streaming(sid)

    asyncio.run(scenario())
    assert _row(db_session, sid) is not None
    assert _run(NOW + timedelta(days=2))["expired"] == 1


@pytest.mark.unit
def test_the_count_returns_to_zero_when_a_stream_fails_or_is_abandoned(client, db_session, people, cams,
                                                                       override_projects_root):
    import asyncio
    from app.core import quick_scan as qs
    h, sid = _session_with_pictures(client, people)

    async def abandoned():
        stream = _zip_chunks_of(db_session, sid, record=False)
        await stream.__anext__()
        assert qs.streaming(sid)
        await stream.aclose()
        assert not qs.streaming(sid)

    async def cancelled():
        stream = _zip_chunks_of(db_session, sid, record=False)
        started = asyncio.Event()

        async def consume():
            async for _ in stream:
                started.set()
                await asyncio.sleep(3600)

        task = asyncio.create_task(consume())
        await started.wait()
        assert qs.streaming(sid)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await stream.aclose()
        assert not qs.streaming(sid)

    async def failed():
        stream = _zip_chunks_of(db_session, sid, record=False)
        await stream.__anext__()
        (_folder(override_projects_root, sid) / "0002.jpg").unlink()
        with pytest.raises(qs.QuickScanRefused):
            async for _ in stream:
                pass
        assert not qs.streaming(sid)

    asyncio.run(abandoned())
    asyncio.run(cancelled())
    asyncio.run(failed())


@pytest.mark.unit
def test_a_client_that_disconnects_mid_download_leaves_no_stream_counted(client, db_session, people, cams):
    """Through the application: Starlette cancels the body's task on http.disconnect, and the finally runs."""
    import asyncio
    from app.core import quick_scan as qs
    from app.main import app
    h, sid = _session_with_pictures(client, people)
    seen = []

    async def scenario():
        gone = asyncio.Event()

        async def receive():
            await gone.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.body" and message.get("body"):
                seen.append(qs.streaming(sid))
                gone.set()
                await asyncio.sleep(0.2)

        token = h["Authorization"].encode()
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
                 "scheme": "http", "path": f"/quick-scan/sessions/{sid}/download",
                 "raw_path": f"/quick-scan/sessions/{sid}/download".encode(), "query_string": b"",
                 "root_path": "", "headers": [(b"host", b"testserver"), (b"authorization", token)],
                 "client": ("192.168.1.20", 5000), "server": ("testserver", 80)}
        await app(scope, receive, send)

    asyncio.run(scenario())
    assert seen and seen[0] is True
    assert not qs.streaming(sid)
    assert _row(db_session, sid).downloaded_at is None
