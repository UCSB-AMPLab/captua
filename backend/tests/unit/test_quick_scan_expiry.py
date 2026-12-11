"""Quick scan, slice 6: the pictures nobody collected are removed after 7 days of running time, or 24 hours after a download.

Captua counts how long it has been running while it kept each session's
pictures, on the monotonic clock, never the unit's clock: a unit has no
battery clock, starts as many days behind as it was switched off, and
steps forward when it reaches a time server. The time the backend was
not running is not counted, so pictures are kept longer, never removed
sooner.

A. The date shown: now plus the time left, the earliest date the pictures
   can be removed; 7 days from the last capture, which a deletion and a
   download do not move; 24 hours from a recorded download; a capture
   brings the 7 days back; a deletion after a download never brings the
   date forward.
B. The hourly run removes a session whose kept time has reached its term,
   through remove_session, and logs whose pictures, how many and why. It
   leaves one with a capture in flight, a ZIP being sent or a USB copy
   running (until the next run), one in `removing`, one on a root not in
   use (logged once), one whose folder is refused (logged once), and goes
   on past a session whose removal raised (logged once).
C. The clock: steps of the wall clock inside one life of the backend
   change nothing; a capture stamped days behind and a clock corrected
   afterwards remove nothing; a restart credits nothing, whatever the
   unit's clock reads then; running time adds up across lives.
D. Folders no row names: their pictures are removed once a record of
   them has accumulated 7 days of kept time, through the descriptor
   chain; the age of their files is not read. Anything else, a symlink, a
   folder not named like a session, a session's own folder, is left.
E. The scheduler starts and stops beside the testing material's, and the
   application takes the starting point of its accounting at start.
F. The migrations: `last_capture_at`, and the counters, the floor and the
   records of unnamed folders.
G. A ZIP being sent holds the session for the run; its count returns to
   zero however the stream ends.

    python -m pytest tests/unit/test_quick_scan_expiry.py

Version: 0.5.0
"""

import importlib.util
import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa

from tests.unit.test_quick_scan import (  # noqa: F401  (fixtures)
    _capture, _jpeg_bytes, _logs, _start, cams, people,
)

NOW = datetime(2026, 12, 5, 12, 0, 0)
SID_UNNAMED = "ab" * 16
HOUR = 3600
DAY = 24 * HOUR


class Clocks:
    """The two clocks expiry reads: `mono` (time.monotonic) and `wall` (the unit's clock, naive UTC)."""

    def __init__(self):
        self.mono = 10_000.0
        self.wall = NOW

    def advance(self, seconds, wall=True):
        self.mono += seconds
        if wall:
            self.wall += timedelta(seconds=seconds)


@pytest.fixture(autouse=True)
def clocks(monkeypatch):
    from app.core import quick_scan_expiry as qe
    c = Clocks()
    monkeypatch.setattr(qe, "_monotonic", lambda: c.mono)
    monkeypatch.setattr(qe, "_now", lambda: c.wall)
    qe._reset_for_tests()
    yield c
    qe._reset_for_tests()


def _row(db, sid):
    from app.models.quick_scan import QuickScanSession
    db.expire_all()
    return db.get(QuickScanSession, sid)


def _set(db, sid, **values):
    row = _row(db, sid)
    for name, value in values.items():
        setattr(row, name, value)
    db.commit()


def _with_db(fn):
    from app.core.db import SessionLocal
    db = SessionLocal()
    try:
        return fn(db)
    finally:
        db.close()


def _boot():
    """The backend starts: it takes the starting point of its accounting on the monotonic clock, and credits nothing."""
    from app.core import quick_scan_expiry as qe
    qe.start_accounting()


def _restart(clocks, off_seconds=0, wall=None):
    """The backend process ends, the unit is off `off_seconds`, and a new process starts with its own monotonic clock.

    `wall` is what the unit's clock reads at the start (default: the time
    that really passed). Nothing in memory survives.
    """
    from app.core import quick_scan_expiry as qe
    qe._reset_for_tests()
    clocks.mono = 50.0
    clocks.wall = wall if wall is not None else clocks.wall + timedelta(seconds=off_seconds)
    _boot()


def _run():
    """One run on a database session of its own, as the scheduler's thread runs it."""
    from app.core import quick_scan_expiry as qe
    return _with_db(qe.run)


def _folder(root, sid):
    return root / ".captua-quick-scan" / sid


def _session_with_pictures(client, people):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    return h, sid


def _shown(client, h):
    session = client.get("/quick-scan/session", headers=h).json()["session"]
    return datetime.fromisoformat(session["expires_at"]), session["expires_after"]


# ---------------------------------------------------------------------------
# A. The date shown
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_date_is_now_plus_the_time_left_and_a_deletion_does_not_move_it(client, db_session, people, cams,
                                                                            clocks):
    _boot()
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _shown(client, h) == (NOW + timedelta(days=7), "capture")
    clocks.advance(2 * HOUR)
    _run()
    assert _capture(client, h, sid).status_code == 200
    assert _shown(client, h) == (clocks.wall + timedelta(days=7), "capture")
    clocks.advance(3 * DAY)
    _run()
    assert client.delete(f"/quick-scan/sessions/{sid}/images/1", headers=h).status_code == 200
    assert _shown(client, h) == (clocks.wall + timedelta(days=4), "capture")
    # Between two runs the time already passed counts too.
    clocks.advance(HOUR)
    assert _shown(client, h) == (clocks.wall + timedelta(days=4) - timedelta(hours=1), "capture")


@pytest.mark.unit
def test_a_download_makes_it_24_hours_and_a_capture_after_it_brings_the_7_days_back(client, db_session, people,
                                                                                   cams, clocks):
    _boot()
    h, sid = _session_with_pictures(client, people)
    clocks.advance(DAY)
    _run()
    assert client.get(f"/quick-scan/sessions/{sid}/download", headers=h).status_code == 200
    assert _shown(client, h) == (clocks.wall + timedelta(hours=24), "download")
    assert _capture(client, h, sid).status_code == 200
    assert _shown(client, h) == (clocks.wall + timedelta(days=7), "capture")


@pytest.mark.unit
def test_a_deletion_after_a_download_never_brings_the_date_forward(client, db_session, people, cams, clocks):
    """The verifier's probe: 7 days 5 hours kept, downloaded 18 hours ago; the person deletes a blurred picture."""
    _boot()
    h, sid = _session_with_pictures(client, people)
    clocks.advance(6 * DAY + 11 * HOUR)
    _run()
    assert client.get(f"/quick-scan/sessions/{sid}/download", headers=h).status_code == 200
    clocks.advance(18 * HOUR)
    _run()
    before, after_term = _shown(client, h)
    assert (before, after_term) == (clocks.wall + timedelta(hours=6), "download")
    assert client.delete(f"/quick-scan/sessions/{sid}/images/1", headers=h).status_code == 200
    after, _ = _shown(client, h)
    assert after >= before
    clocks.advance(60)
    assert _run()["expired"] == 0
    clocks.advance(6 * HOUR)
    assert _run()["expired"] == 1


# ---------------------------------------------------------------------------
# B. The hourly run
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_seven_days_of_kept_time_removes_the_session_and_logs_it(client, db_session, people, cams, clocks,
                                                                 override_projects_root):
    _boot()
    h, sid = _session_with_pictures(client, people)
    for _ in range(7 * 24 - 1):
        clocks.advance(HOUR)
        assert _run()["expired"] == 0
    clocks.advance(HOUR - 1)
    assert _run() == {"expired": 0, "skipped": 0, "unnamed": 0}
    clocks.advance(1)
    assert _run() == {"expired": 1, "skipped": 0, "unnamed": 0}
    assert _row(db_session, sid) is None
    assert not _folder(override_projects_root, sid).exists()
    [(actor, subject, detail)] = _logs(db_session, "quick_scan_expired")
    assert (actor, subject) == (None, "ana")
    assert detail.startswith("2 pictures, ") and "(7 days after the last capture)" in detail


@pytest.mark.unit
def test_a_session_with_no_picture_counts_from_its_start(client, db_session, people, cams, clocks):
    _boot()
    _start(client, people["operator"][1])
    clocks.advance(7 * DAY)
    assert _run()["expired"] == 1
    [(_, subject, detail)] = _logs(db_session, "quick_scan_expired")
    assert subject == "ana" and detail.startswith("0 pictures")


@pytest.mark.unit
def test_an_unconfirmed_download_is_removed_after_24_hours_of_kept_time(client, db_session, people, cams, clocks):
    _boot()
    h, sid = _session_with_pictures(client, people)
    assert client.get(f"/quick-scan/sessions/{sid}/download", headers=h).status_code == 200
    clocks.advance(DAY - 1)
    assert _run()["expired"] == 0
    clocks.advance(1)
    assert _run()["expired"] == 1
    [(_, subject, detail)] = _logs(db_session, "quick_scan_expired")
    assert subject == "ana" and "(24 hours after a download that was not confirmed)" in detail


@pytest.mark.unit
def test_expiry_does_not_compute_with_the_wall_clock_columns(client, db_session, people, cams, clocks):
    """Kept time decides, whatever the stamps say: old stamps with a young counter stay; the reverse goes."""
    _boot()
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, last_capture_at=NOW - timedelta(days=30), started_at=NOW - timedelta(days=31),
         last_activity_at=NOW - timedelta(days=30))
    clocks.advance(HOUR)
    assert _run()["expired"] == 0
    _set(db_session, sid, last_capture_at=NOW + timedelta(days=30), started_at=NOW + timedelta(days=30),
         kept_since_capture=7 * DAY)
    assert _run()["expired"] == 1


@pytest.mark.unit
def test_a_session_with_a_capture_in_flight_is_left_for_the_next_run(client, db_session, people, cams, clocks,
                                                                     override_projects_root):
    from app.core import quick_scan as qs
    _boot()
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, kept_since_capture=8 * DAY)
    qs.capture_started(sid)
    try:
        assert _run() == {"expired": 0, "skipped": 1, "unnamed": 0}
        row = _row(db_session, sid)
        assert row is not None and row.state == "open"
        assert (_folder(override_projects_root, sid) / "0001.jpg").exists()
        assert _logs(db_session, "quick_scan_expired") == []
    finally:
        qs.capture_ended(sid)
    assert _run()["expired"] == 1


@pytest.mark.unit
def test_a_capture_that_reserves_after_the_run_set_removing_is_refused(client, db_session, people, cams,
                                                                       monkeypatch):
    from app.core import quick_scan as qs, quick_scan_removal
    from app.core.db import SessionLocal
    from app.models.quick_scan import QuickScanSession
    _boot()
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, kept_since_capture=8 * DAY)
    refusals = []
    real = quick_scan_removal._remove_files

    def capture_arrives(folder, image, left):
        x = SessionLocal()
        try:
            with pytest.raises(qs.QuickScanRefused) as refused:
                qs.reserve_numbers(x, x.get(QuickScanSession, sid), 1)
            refusals.append(refused.value.code)
        finally:
            x.close()
        return real(folder, image, left)

    monkeypatch.setattr(quick_scan_removal, "_remove_files", capture_arrives)
    assert _run()["expired"] == 1
    assert refusals and set(refusals) == {"quick_scan_removing"}


@pytest.mark.unit
def test_a_session_left_removing_is_not_touched(client, db_session, people, cams, override_projects_root):
    _boot()
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, kept_since_capture=30 * DAY, state="removing")
    assert _run() == {"expired": 0, "skipped": 0, "unnamed": 0}
    assert _row(db_session, sid).state == "removing"
    assert (_folder(override_projects_root, sid) / "0001.jpg").exists()


@pytest.mark.unit
def test_a_session_on_a_root_not_in_use_is_left_and_logged_once_per_process(client, db_session, people, cams,
                                                                            tmp_path, clocks):
    _boot()
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, kept_since_capture=30 * DAY, root=str(tmp_path / "unmounted"))
    assert _run() == {"expired": 0, "skipped": 1, "unnamed": 0}
    clocks.advance(HOUR)
    assert _run()["skipped"] == 1
    assert _row(db_session, sid) is not None
    assert _logs(db_session, "quick_scan_remove_refused") == []
    [(actor, subject, detail)] = _logs(db_session, "quick_scan_expiry_root_unavailable")
    assert (actor, subject) == (None, "ana") and sid in detail and "unmounted" in detail


@pytest.mark.unit
def test_a_refused_session_folder_is_logged_once_per_process(client, db_session, people, cams, clocks,
                                                             override_projects_root, tmp_path):
    """The verifier's probe: the session's folder replaced by a symlink; three runs, one log line."""
    _boot()
    h, sid = _session_with_pictures(client, people)
    folder = _folder(override_projects_root, sid)
    decoy = tmp_path / "decoy"
    folder.rename(decoy)
    os.symlink(decoy, folder)
    _set(db_session, sid, kept_since_capture=8 * DAY)
    for _ in range(3):
        assert _run()["skipped"] == 1
        clocks.advance(HOUR)
    assert len(_logs(db_session, "quick_scan_remove_refused")) == 1
    assert (decoy / "0001.jpg").exists() and _row(db_session, sid) is not None


@pytest.mark.unit
def test_one_failing_session_does_not_stop_the_others_or_the_sweep(client, db_session, people, cams, clocks,
                                                                   monkeypatch, override_projects_root):
    """The verifier's probe: the first removal raises; the second session goes, the sweep runs, one log line."""
    from app.core import quick_scan_removal
    from app.core import quick_scan_expiry as qe
    _boot()
    ana = people["operator"][1]
    a = _start(client, ana)["id"]
    assert _capture(client, ana, a).status_code == 200
    assert client.post("/quick-scan/session/finish", headers=ana).status_code == 200
    otto = people["other"][1]
    b = _start(client, otto)["id"]
    assert _capture(client, otto, b, cameras="left").status_code == 200
    unnamed = _unnamed(override_projects_root)
    _run()
    _set(db_session, a, kept_since_capture=8 * DAY)
    _set(db_session, b, kept_since_capture=8 * DAY)
    real = quick_scan_removal.remove_session

    def flaky(db, session, *args, **kw):
        if session.id == a:
            raise RuntimeError("database went away")
        return real(db, session, *args, **kw)

    monkeypatch.setattr(quick_scan_removal, "remove_session", flaky)
    clocks.advance(7 * DAY)
    out = qe.quick_scan_expiry_scheduler.tick()
    assert out == {"expired": 1, "skipped": 1, "unnamed": 1}
    assert _row(db_session, a) is not None and _row(db_session, b) is None
    assert not unnamed.exists()
    clocks.advance(HOUR)
    assert qe.quick_scan_expiry_scheduler.tick()["skipped"] == 1
    [(actor, subject, detail)] = _logs(db_session, "quick_scan_expiry_failed")
    assert (actor, subject) == (None, "ana") and "database went away" in detail


@pytest.mark.unit
def test_every_owner_is_decided_on_their_own_kept_time(client, db_session, people, cams):
    _boot()
    ana_h, ana_sid = _session_with_pictures(client, people)
    assert client.post("/quick-scan/session/finish", headers=ana_h).status_code == 200
    otto_h = people["other"][1]
    otto_sid = _start(client, otto_h)["id"]
    assert _capture(client, otto_h, otto_sid, cameras="left").status_code == 200
    _set(db_session, ana_sid, kept_since_capture=7 * DAY + HOUR)
    _set(db_session, otto_sid, kept_since_capture=7 * DAY - HOUR)
    assert _run()["expired"] == 1
    assert _row(db_session, ana_sid) is None and _row(db_session, otto_sid) is not None


@pytest.mark.unit
def test_the_run_reads_each_session_under_its_row_lock():
    """SQLite takes no row locks; the statement PostgreSQL receives is read instead."""
    from sqlalchemy.dialects import postgresql
    from app.core import quick_scan_expiry as qe
    from app.core.db import SessionLocal
    db = SessionLocal()
    try:
        sql = str(qe._locked(db, "a" * 32).statement.compile(dialect=postgresql.dialect())).upper()
    finally:
        db.close()
    assert "FOR UPDATE" in sql


# ---------------------------------------------------------------------------
# C. The clock
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_capture_stamped_days_behind_and_a_clock_corrected_afterwards_remove_nothing(
        client, db_session, people, cams, clocks, monkeypatch, override_projects_root):
    """The verifier's probe, as an assertion: off 10 days, offline, a capture, then the clock reaches a server."""
    from app.core import quick_scan as qs
    behind = NOW - timedelta(days=10)
    clocks.wall = behind
    _boot()
    real_utcnow = qs.utcnow
    monkeypatch.setattr(qs, "utcnow", lambda: behind)
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    monkeypatch.setattr(qs, "utcnow", real_utcnow)
    # chrony reaches a server: the clock steps ten days forward; the next run comes five minutes later.
    clocks.wall = NOW
    clocks.advance(5 * 60)
    assert _run()["expired"] == 0
    assert _row(db_session, sid) is not None
    assert (_folder(override_projects_root, sid) / "0001.jpg").exists()
    # And a restart afterwards credits nothing.
    clocks.advance(HOUR)
    _run()
    _restart(clocks, off_seconds=DAY)
    assert _run()["expired"] == 0


@pytest.mark.unit
def test_steps_of_the_wall_clock_inside_one_life_change_nothing(client, db_session, people, cams, clocks):
    _boot()
    h, sid = _session_with_pictures(client, people)
    clocks.wall += timedelta(days=30)
    clocks.advance(HOUR)
    assert _run()["expired"] == 0
    clocks.wall -= timedelta(days=60)
    clocks.advance(HOUR)
    assert _run()["expired"] == 0
    assert abs(_row(db_session, sid).kept_since_capture - 2 * HOUR) < 1


@pytest.mark.unit
@pytest.mark.parametrize("wall", ["behind", "correct", "years ahead"])
def test_a_restart_credits_nothing_whatever_the_clock_reads(client, db_session, people, cams, clocks, wall):
    """A session at 6 days 23 hours of running time before a restart is not due after it."""
    _boot()
    h, sid = _session_with_pictures(client, people)
    clocks.advance(6 * DAY + 23 * HOUR)
    assert _run()["expired"] == 0
    at_stop = clocks.wall
    start_wall = {"behind": at_stop - timedelta(days=10), "correct": at_stop + timedelta(days=3),
                  "years ahead": at_stop + timedelta(days=3 * 365)}[wall]
    _restart(clocks, wall=start_wall)
    assert _run()["expired"] == 0
    assert _row(db_session, sid).kept_since_capture == pytest.approx(6 * DAY + 23 * HOUR)
    clocks.advance(HOUR - 1)
    assert _run()["expired"] == 0
    clocks.advance(1)
    assert _run()["expired"] == 1


@pytest.mark.unit
def test_a_life_with_a_stale_clock_then_a_start_with_the_right_time_removes_nothing(client, db_session, people,
                                                                                   cams, clocks):
    """A unit offline for a whole life with its clock ten days behind, then started with the right time."""
    _restart(clocks, wall=NOW - timedelta(days=10))
    h, sid = _session_with_pictures(client, people)
    clocks.advance(5 * HOUR)
    assert _run()["expired"] == 0
    _restart(clocks, off_seconds=12 * HOUR, wall=NOW + timedelta(days=1))
    assert _run()["expired"] == 0
    assert _row(db_session, sid).kept_since_capture == pytest.approx(5 * HOUR)
    clocks.advance(HOUR)
    assert _run()["expired"] == 0


@pytest.mark.unit
def test_seven_days_of_running_time_across_several_lives_removes(client, db_session, people, cams, clocks):
    """The counter persists; each life of the backend adds its own running time, and nothing for the time off."""
    _boot()
    h, sid = _session_with_pictures(client, people)
    for _ in range(6):
        clocks.advance(DAY)
        assert _run()["expired"] == 0
        _restart(clocks, off_seconds=2 * DAY)
    clocks.advance(DAY - 1)
    assert _run()["expired"] == 0
    assert _row(db_session, sid).kept_since_capture == pytest.approx(7 * DAY - 1)
    clocks.advance(1)
    assert _run()["expired"] == 1


@pytest.mark.unit
def test_without_the_start_the_first_run_only_takes_its_starting_point(client, db_session, people, cams, clocks):
    """A start whose accounting step did not run: the first run adds nothing, the next adds its running time."""
    h, sid = _session_with_pictures(client, people)
    clocks.advance(HOUR)
    assert _run()["expired"] == 0
    assert _row(db_session, sid).kept_since_capture == 0
    clocks.advance(HOUR)
    _run()
    assert _row(db_session, sid).kept_since_capture == pytest.approx(HOUR)


@pytest.mark.unit
def test_expiry_writes_and_reads_nothing_about_the_units_clock():
    """No accounting row of the unit's clock: the model and the module have none."""
    import inspect
    from app.core import quick_scan_expiry as qe
    from app.models import quick_scan as models
    assert not hasattr(models, "QuickScanAccounting")
    assert not hasattr(qe, "START_CREDIT_CAP") and not hasattr(qe, "account_at_start")
    source = inspect.getsource(qe.account) + inspect.getsource(qe.start_accounting) + inspect.getsource(qe.due)
    assert "_now(" not in source


# ---------------------------------------------------------------------------
# D. Folders no row names
# ---------------------------------------------------------------------------

def _unnamed(root, sid=SID_UNNAMED, extra=()):
    folder = _folder(root, sid)
    (folder / "thumbnails").mkdir(parents=True)
    for name in ("0001.jpg", "0002.jpg"):
        (folder / name).write_bytes(_jpeg_bytes())
    (folder / "thumbnails" / "0001.jpg").write_bytes(_jpeg_bytes())
    for name in extra:
        (folder / name).write_bytes(b"other")
    return folder


def _age_files(folder, days):
    when = (NOW - timedelta(days=days) - datetime(1970, 1, 1)).total_seconds()
    for path in sorted(Path(folder).rglob("*"), reverse=True) + [Path(folder)]:
        os.utime(path, (when, when), follow_symlinks=False)


@pytest.mark.unit
def test_a_folder_no_row_names_goes_after_7_days_of_kept_time_and_is_logged(client, db_session, clocks,
                                                                            override_projects_root):
    _boot()
    folder = _unnamed(override_projects_root)
    # Files dated a month ago: their age is not read.
    _age_files(folder, 30)
    assert _run()["unnamed"] == 0
    clocks.advance(7 * DAY - 1)
    assert _run()["unnamed"] == 0
    assert (folder / "0001.jpg").exists()
    clocks.advance(1)
    assert _run()["unnamed"] == 1
    assert not folder.exists()
    [(actor, subject, detail)] = _logs(db_session, "quick_scan_unnamed_removed")
    assert (actor, subject) == (None, SID_UNNAMED)
    assert detail.startswith("2 pictures, 1 thumbnails") and "no session names the folder" in detail
    from app.models.quick_scan import QuickScanUnnamedFolder
    db_session.expire_all()
    assert db_session.query(QuickScanUnnamedFolder).count() == 0


@pytest.mark.unit
def test_the_record_of_a_folder_that_went_away_is_dropped(client, db_session, clocks, override_projects_root):
    import shutil
    from app.models.quick_scan import QuickScanUnnamedFolder
    _boot()
    folder = _unnamed(override_projects_root)
    _run()
    db_session.expire_all()
    assert db_session.query(QuickScanUnnamedFolder).count() == 1
    shutil.rmtree(folder)
    clocks.advance(HOUR)
    _run()
    db_session.expire_all()
    assert db_session.query(QuickScanUnnamedFolder).count() == 0


@pytest.mark.unit
def test_anything_but_a_picture_is_left_and_keeps_its_folder(client, db_session, clocks, override_projects_root):
    _boot()
    folder = _unnamed(override_projects_root, extra=("notes.txt", "0003.jpg.part"))
    _run()
    clocks.advance(7 * DAY)
    assert _run()["unnamed"] == 1
    assert sorted(p.name for p in folder.iterdir()) == ["0003.jpg.part", "notes.txt"]
    [(_, _, detail)] = _logs(db_session, "quick_scan_unnamed_removed")
    assert "2 file(s) left on the unit" in detail


@pytest.mark.unit
def test_the_unnamed_log_detail_is_exact(client, db_session, clocks, override_projects_root):
    from app.core.quick_scan_expiry import WHY_UNNAMED
    _boot()
    _unnamed(override_projects_root, extra=("notes.txt",))
    _run()
    clocks.advance(7 * DAY)
    assert _run()["unnamed"] == 1
    [(_, _, detail)] = _logs(db_session, "quick_scan_unnamed_removed")
    assert detail == f"2 pictures, 1 thumbnails, folder {SID_UNNAMED} ({WHY_UNNAMED}); 1 file(s) left on the unit"


@pytest.mark.unit
def test_a_thumbnails_entry_that_is_not_a_folder_is_left_and_the_pictures_go(client, db_session, clocks,
                                                                            override_projects_root):
    from app.models.quick_scan import QuickScanUnnamedFolder
    _boot()
    folder = _folder(override_projects_root, SID_UNNAMED)
    folder.mkdir(parents=True)
    (folder / "0001.jpg").write_bytes(_jpeg_bytes())
    (folder / "thumbnails").write_bytes(b"a file, not a folder")
    _run()
    clocks.advance(7 * DAY)
    assert _run()["unnamed"] == 1
    assert sorted(p.name for p in folder.iterdir()) == ["thumbnails"]
    [(_, _, detail)] = _logs(db_session, "quick_scan_unnamed_removed")
    assert detail.startswith("1 pictures, 0 thumbnails, ") and detail.endswith("; 1 file(s) left on the unit")
    db_session.expire_all()
    assert db_session.query(QuickScanUnnamedFolder).count() == 1


@pytest.mark.unit
def test_an_empty_unnamed_folder_is_removed_without_a_log_line_or_a_count(client, db_session, clocks,
                                                                         override_projects_root):
    from app.models.quick_scan import QuickScanUnnamedFolder
    _boot()
    folder = _folder(override_projects_root, SID_UNNAMED)
    (folder / "thumbnails").mkdir(parents=True)
    _run()
    clocks.advance(7 * DAY)
    assert _run()["unnamed"] == 0
    assert not folder.exists()
    assert _logs(db_session, "quick_scan_unnamed_removed") == []
    db_session.expire_all()
    assert db_session.query(QuickScanUnnamedFolder).count() == 0


@pytest.mark.unit
def test_a_folder_a_session_row_names_after_the_read_is_left(client, db_session, clocks, override_projects_root,
                                                            monkeypatch):
    from app.core import quick_scan_expiry as qse
    _boot()
    folder = _unnamed(override_projects_root)
    _run()
    clocks.advance(7 * DAY)
    real_seen = qse._unnamed_seen

    def seen_then_named(root):
        names = real_seen(root)
        from app.models.quick_scan import QuickScanSession
        db_session.add(QuickScanSession(id=SID_UNNAMED, owner_username="ana", root=str(root)))
        db_session.commit()
        return names

    monkeypatch.setattr(qse, "_unnamed_seen", seen_then_named)
    assert qse.remove_unnamed_folders(db_session) == 0
    assert (folder / "0001.jpg").exists()


@pytest.mark.unit
def test_an_oserror_on_one_folder_is_logged_and_left(client, db_session, clocks, override_projects_root,
                                                     monkeypatch, caplog):
    import logging
    from app.core import quick_scan_expiry as qse
    _boot()
    folder = _unnamed(override_projects_root)
    _run()
    clocks.advance(7 * DAY)

    def fail(root, fn):
        raise OSError("no such thing")

    monkeypatch.setattr(qse, "_with_base", fail)
    with caplog.at_level(logging.WARNING, logger="app.core.quick_scan_expiry"):
        assert qse.remove_unnamed_folders(db_session) == 0
    assert (folder / "0001.jpg").exists()
    assert any(r.getMessage().endswith(f"/.captua-quick-scan/{SID_UNNAMED} could not be removed "
                                       f"(OSError('no such thing')); left") for r in caplog.records)


@pytest.mark.unit
def test_a_folder_not_named_like_a_session_and_a_symlinked_folder_are_left(client, db_session, clocks,
                                                                           override_projects_root, tmp_path):
    _boot()
    other = _unnamed(override_projects_root, sid="not-a-session")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "0001.jpg").write_bytes(b"keep me")
    link = _folder(override_projects_root, "cd" * 16)
    link.symlink_to(outside, target_is_directory=True)
    _run()
    clocks.advance(8 * DAY)
    assert _run()["unnamed"] == 0
    assert (other / "0001.jpg").exists()
    assert (outside / "0001.jpg").read_bytes() == b"keep me"
    assert link.is_symlink()


@pytest.mark.unit
def test_a_thumbnails_folder_that_is_a_symlink_is_not_followed(client, db_session, clocks, override_projects_root,
                                                               tmp_path):
    """The verifier's probe: `thumbnails` of an unnamed folder points elsewhere."""
    _boot()
    base = _folder(override_projects_root, "cd" * 16)
    base.mkdir(parents=True)
    (base / "0001.jpg").write_bytes(b"x")
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    (decoy / "0001.jpg").write_bytes(b"keep")
    os.symlink(decoy, base / "thumbnails")
    _run()
    clocks.advance(8 * DAY)
    _run()
    assert (decoy / "0001.jpg").read_bytes() == b"keep"
    assert (base / "thumbnails").is_symlink()


@pytest.mark.unit
def test_a_quick_scan_folder_that_is_a_symlink_is_not_followed(client, db_session, clocks, override_projects_root,
                                                               tmp_path):
    _boot()
    outside = tmp_path / "elsewhere"
    _unnamed(outside)
    (override_projects_root / ".captua-quick-scan").symlink_to(outside / ".captua-quick-scan",
                                                               target_is_directory=True)
    _run()
    clocks.advance(8 * DAY)
    assert _run()["unnamed"] == 0
    assert (_folder(outside, SID_UNNAMED) / "0001.jpg").exists()


@pytest.mark.unit
def test_a_sessions_own_folder_is_never_taken_for_one_no_row_names(client, db_session, people, cams, clocks,
                                                                    override_projects_root):
    _boot()
    h, sid = _session_with_pictures(client, people)
    _run()
    clocks.advance(6 * DAY)
    assert _run() == {"expired": 0, "skipped": 0, "unnamed": 0}
    assert (_folder(override_projects_root, sid) / "0001.jpg").exists()


@pytest.mark.unit
def test_a_session_in_removing_keeps_its_folder_named(client, db_session, people, cams, clocks,
                                                       override_projects_root):
    _boot()
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, state="removing")
    _run()
    clocks.advance(8 * DAY)
    assert _run()["unnamed"] == 0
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

    def broken(db):
        raise RuntimeError("disk gone")

    monkeypatch.setattr(qe, "account", broken)
    assert qe.QuickScanExpiryScheduler().tick() is None
    [(actor, _, detail)] = _logs(db_session, "quick_scan_expiry_failed")
    assert actor is None and "disk gone" in detail




@pytest.mark.unit
def test_the_application_takes_the_starting_point_of_its_accounting_at_start():
    """Before the scheduler and before any request, so the running time before the first run counts."""
    import inspect
    from app import main
    src = inspect.getsource(main.lifespan)
    assert "start_accounting()" in src
    assert src.index("start_accounting()") < src.index("quick_scan_expiry_scheduler.start()")
    assert src.index("start_accounting()") < src.index("yield")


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
def test_the_migration_adds_last_capture_at_from_the_newest_picture_or_the_last_activity_and_drops_it(tmp_path):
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
        conn.execute(sa.text(session), {"id": "c" * 32, "state": "open"})
        conn.execute(sa.text(image), {"s": "a" * 32, "seq": 1, "at": "2026-12-02 09:00:00"})
        conn.execute(sa.text(image), {"s": "a" * 32, "seq": 2, "at": "2026-12-03 09:00:00"})
        # A picture older than the session's last activity (a deletion since): the later of the two.
        conn.execute(sa.text(image), {"s": "c" * 32, "seq": 1, "at": "2026-12-02 09:00:00"})
    _apply(engine, _migration(REVISION).upgrade)
    with engine.begin() as conn:
        got = dict(conn.execute(sa.text("SELECT id, last_capture_at FROM quick_scan_sessions")).all())
    assert str(got["a" * 32]).startswith("2026-12-04 10:00:00")
    assert str(got["c" * 32]).startswith("2026-12-04 10:00:00") and got["b" * 32] is None
    _apply(engine, _migration(REVISION).downgrade)
    assert "last_capture_at" not in {c["name"] for c in sa.inspect(engine).get_columns("quick_scan_sessions")}


@pytest.mark.unit
def test_the_model_has_the_column():
    from app.models.quick_scan import QuickScanSession
    assert QuickScanSession.__table__.c.last_capture_at.nullable is True



KEPT_REVISION = "ece9d464c1db"


def _kept_engine(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'k.db'}")
    md = sa.MetaData()
    sa.Table("users", md, sa.Column("id", sa.Integer, primary_key=True),
             sa.Column("username", sa.String(150), nullable=False, unique=True),
             sa.Column("role", sa.String(50), nullable=False),
             sa.CheckConstraint("role IN ('admin','operator','reviewer','testing')", name="check_user_role"))
    md.create_all(engine)
    _apply(engine, _migration("a9c3e5f7b2d4").upgrade)
    _apply(engine, _migration(REVISION).upgrade)
    return engine


@pytest.mark.unit
def test_the_kept_time_migration_follows_the_last_capture_one_on_the_one_line_of_revisions():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    mod = _migration(KEPT_REVISION)
    assert (mod.revision, mod.down_revision) == (KEPT_REVISION, REVISION)
    script = ScriptDirectory.from_config(Config(str(BACKEND_ROOT / "alembic.ini")))
    [head] = script.get_heads()
    assert KEPT_REVISION in {r.revision for r in script.walk_revisions(base="base", head=head)}


@pytest.mark.unit
def test_the_kept_time_migration_starts_existing_counters_at_zero_and_adds_no_clock_table(tmp_path):
    mod = _migration(KEPT_REVISION)
    engine = _kept_engine(tmp_path)
    row = ("INSERT INTO quick_scan_sessions (id, owner_id, owner_username, root, started_at, last_activity_at, "
           "last_capture_at, downloaded_at, next_seq, state) VALUES (:id, NULL, 'ana', '/r', :started, :started, "
           ":captured, :downloaded, 1, 'open')")
    with engine.begin() as conn:
        conn.execute(sa.text(row), {"id": "a" * 32, "started": NOW - timedelta(days=3),
                                    "captured": NOW - timedelta(days=2), "downloaded": NOW - timedelta(hours=5)})
        conn.execute(sa.text(row), {"id": "b" * 32, "started": NOW - timedelta(days=40), "captured": None,
                                    "downloaded": None})
    _apply(engine, mod.upgrade)
    with engine.begin() as conn:
        got = {r[0]: r[1:] for r in conn.execute(sa.text(
            "SELECT id, kept_since_capture, kept_since_download, keep_floor FROM quick_scan_sessions")).all()}
    assert got == {"a" * 32: (0, 0, 0), "b" * 32: (0, 0, 0)}
    tables = set(sa.inspect(engine).get_table_names())
    assert "quick_scan_unnamed_folders" in tables and "quick_scan_accounting" not in tables
    _apply(engine, mod.downgrade)
    columns = {c["name"] for c in sa.inspect(engine).get_columns("quick_scan_sessions")}
    assert not {"kept_since_capture", "kept_since_download", "keep_floor"} & columns
    assert "quick_scan_unnamed_folders" not in set(sa.inspect(engine).get_table_names())


# ---------------------------------------------------------------------------
# G. A ZIP being sent
# ---------------------------------------------------------------------------

def _zip_chunks_of(db_session, sid, record=True):
    from app.core import quick_scan_download
    return quick_scan_download.counted_stream(sid, quick_scan_download.zip_stream(_row(db_session, sid), chunk_size=16, record=record))


@pytest.mark.unit
def test_a_session_with_a_zip_being_sent_is_left_for_the_next_run(client, db_session, people, cams):
    import asyncio
    from app.core import quick_scan as qs
    _boot()
    h, sid = _session_with_pictures(client, people)
    _set(db_session, sid, kept_since_capture=8 * DAY)

    async def scenario():
        stream = _zip_chunks_of(db_session, sid, record=False)
        await stream.__anext__()
        assert qs.streaming(sid)
        assert _run() == {"expired": 0, "skipped": 1, "unnamed": 0}
        async for _ in stream:
            pass
        assert not qs.streaming(sid)

    asyncio.run(scenario())
    assert _row(db_session, sid) is not None
    assert _run()["expired"] == 1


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


# ---------------------------------------------------------------------------
# H. Verification, round 2: a root not in use is not credited; the date
#    shown never moves earlier during a run; a capture's and a start's
#    counter starts at minus the time already passed
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_time_with_the_drive_away_is_not_counted(client, db_session, people, cams, clocks, tmp_path):
    """The verifier's probe turned around: 8 days with the drive away, then back: not due; due after 7 counted days."""
    _boot()
    h, sid = _session_with_pictures(client, people)
    real_root = _row(db_session, sid).root
    _set(db_session, sid, root=str(tmp_path / "unmounted"))
    for _ in range(8):
        clocks.advance(DAY)
        assert _run()["expired"] == 0
    assert _row(db_session, sid).kept_since_capture == 0
    _set(db_session, sid, root=real_root)
    clocks.advance(60)
    assert _run()["expired"] == 0
    clocks.advance(7 * DAY - 61)
    assert _run()["expired"] == 0
    clocks.advance(1)
    assert _run()["expired"] == 1


@pytest.mark.unit
def test_only_the_sessions_on_a_root_in_use_are_credited(client, db_session, people, cams, clocks, tmp_path):
    _boot()
    ana_h, ana = _session_with_pictures(client, people)
    assert client.post("/quick-scan/session/finish", headers=ana_h).status_code == 200
    otto_h = people["other"][1]
    otto = _start(client, otto_h)["id"]
    _set(db_session, otto, root=str(tmp_path / "unmounted"))
    clocks.advance(HOUR)
    _run()
    assert _row(db_session, ana).kept_since_capture == pytest.approx(HOUR)
    assert _row(db_session, otto).kept_since_capture == 0


@pytest.mark.unit
def test_a_capture_starts_its_counter_at_minus_the_time_already_passed(client, db_session, people, cams, clocks):
    """A capture 30 minutes after the last accounting: an hour later the counter holds the hour, not 90 minutes."""
    _boot()
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    _run()
    clocks.advance(30 * 60)
    assert _capture(client, h, sid).status_code == 200
    clocks.advance(HOUR)
    _run()
    assert _row(db_session, sid).kept_since_capture == pytest.approx(HOUR)


@pytest.mark.unit
def test_a_start_starts_its_counter_at_minus_the_time_already_passed(client, db_session, people, cams, clocks):
    _boot()
    _run()
    clocks.advance(30 * 60)
    sid = _start(client, people["operator"][1])["id"]
    clocks.advance(HOUR)
    _run()
    assert _row(db_session, sid).kept_since_capture == pytest.approx(HOUR)


@pytest.mark.unit
def test_a_capture_that_read_its_time_before_an_accounting_committed_is_not_overcounted(
        client, db_session, people, cams, clocks, monkeypatch):
    """The verifier's R2-1 as an assertion: the capture reads the time passed, an accounting commits, the capture writes."""
    from app.core import quick_scan_expiry as qe
    _boot()
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    clocks.advance(30 * 60)
    real = qe.pending
    fired = []

    def pending_then_account():
        value = real()
        if not fired:
            fired.append(value)
            clocks.advance(5)
            _with_db(qe.account)
        return value

    monkeypatch.setattr(qe, "pending", pending_then_account)
    assert _capture(client, h, sid).status_code == 200
    monkeypatch.setattr(qe, "pending", real)
    capture_mono = clocks.mono - 5
    clocks.advance(HOUR)
    _run()
    assert _row(db_session, sid).kept_since_capture <= clocks.mono - capture_mono + 1


def _in_the_window(clocks, monkeypatch, reader):
    """Run an accounting in a thread and call `reader` while it has committed and not yet moved its starting point.

    The reader starts once the commit is done and is given time to read
    the counters before the accounting goes on; its answer is returned.
    """
    import threading
    import time
    from app.core import quick_scan_expiry as qe
    committed, reading = threading.Event(), threading.Event()
    real_commit = qe._commit
    out = {}

    def commit_then_wait(db):
        real_commit(db)
        committed.set()
        reading.wait(5)
        time.sleep(0.3)

    monkeypatch.setattr(qe, "_commit", commit_then_wait)
    run = threading.Thread(target=lambda: _with_db(qe.account))

    def read():
        committed.wait(5)
        reading.set()
        out["value"] = reader()

    reader_thread = threading.Thread(target=read)
    run.start()
    reader_thread.start()
    run.join(10)
    reader_thread.join(10)
    monkeypatch.setattr(qe, "_commit", real_commit)
    return out["value"]


@pytest.mark.unit
def test_the_date_shown_never_moves_earlier_during_a_run(client, db_session, people, cams, clocks, monkeypatch):
    """The verifier's R2-2: between the accounting's commit and its new starting point."""
    _boot()
    h, sid = _session_with_pictures(client, people)
    clocks.advance(50 * 60)
    before, _ = _shown(client, h)
    during, _ = _in_the_window(clocks, monkeypatch, lambda: _shown(client, h))
    after, _ = _shown(client, h)
    assert during >= before - timedelta(seconds=1)
    assert after >= before - timedelta(seconds=1)


@pytest.mark.unit
def test_a_capture_during_a_run_is_not_overcounted(client, db_session, people, cams, clocks, monkeypatch):
    """The verifier's R2-2, the capture: taken between the accounting's commit and its new starting point."""
    _boot()
    h, sid = _session_with_pictures(client, people)
    clocks.advance(50 * 60)
    assert _in_the_window(clocks, monkeypatch, lambda: _capture(client, h, sid).status_code) == 200
    capture_mono = clocks.mono
    clocks.advance(HOUR)
    _run()
    assert _row(db_session, sid).kept_since_capture <= clocks.mono - capture_mono + 1
