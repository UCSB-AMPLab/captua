"""Quick scan expiry: the hourly removal of quick-scan pictures nobody collected.

This module deals with how long Captua keeps a quick scan session's
pictures on the unit when the person who took them does not collect them
(app.core.quick_scan), and with the folders under `.captua-quick-scan`
that no session's row names.

* Running time, not dates. A unit has no battery clock: switched off for
  N days, it starts N days behind (fake-hwclock restores the last time it
  saved) and steps forward only when it reaches a time server, which
  units with no network may not do for days; and a clock wrong in one
  life of the backend says nothing reliable about the next. So expiry
  reads and writes nothing about the unit's clock. It counts how long
  Captua has been running while it kept each session's pictures, in
  seconds, in counters on the session's row: `kept_since_capture` (from
  the last capture, or the start) and `kept_since_download` (from the
  recorded download, read only while `downloaded_at` is set).
  `last_capture_at`, `started_at` and `downloaded_at` stay as facts for
  the screen and the log.
* The accounting. Each run adds to every session's counters, to the
  floor (lowered) and to the records of unnamed folders the time passed on
  time.monotonic() since this process's previous accounting (account). A
  step of the unit's clock changes nothing. The time the backend is not
  running is not counted: the application takes a new starting point at
  each start (start_accounting) and credits nothing, so a unit that is
  off at night keeps its pictures longer than 7 calendar days. If the
  start's step does not run, the first run only takes its starting point.
  Only the sessions and unnamed folders on a root the unit uses at that
  run are credited: while an external drive is not mounted, its owner
  cannot reach the pictures, and that time does not count. The commit of
  the counters and the new starting point move together under the state
  lock that pending() takes, so no date shown counts a stretch twice.
* Events between two accountings. A capture sets `kept_since_capture`,
  and a recorded download `kept_since_download`, to minus the time
  already passed since the last accounting (pending), so the next
  accounting brings it to the time since the event, not to the time
  since the accounting before it.
* The two terms. A session is due when `kept_since_capture` reaches
  KEEP_DAYS (7) days or, while a download is recorded and not confirmed,
  when `kept_since_download` reaches KEEP_AFTER_DOWNLOAD_HOURS (24)
  hours, the 24 hours applying instead of the 7 days; and its floor
  (`keep_floor`) is spent. A deletion that clears a recorded download
  sets the floor to the time that was left under the 24 hours when that
  is more than the 7 days leave, so a deletion never brings the removal
  forward. A capture clears the floor. Nothing else makes a session due.
  time_left gives the time left and which term applies; the screen shows
  now plus that time as the earliest date the pictures can be removed.
* The hourly run (QuickScanExpiryScheduler, started and stopped by the
  application's lifespan beside the testing material's). After the
  accounting, each open session that is due is read again under its row
  lock and removed through app.core.quick_scan_removal.remove_session, as a
  person's own removal is: a session with a capture in flight is refused
  there (`quick_scan_capture_running`) and left for the next run; a
  capture that starts afterwards finds the session `removing` or gone when
  it reserves its numbers, and is refused. Left for the next run, too: a
  session with a ZIP being sent (app.core.quick_scan.streaming), one being
  copied to a USB drive (app.core.quick_scan.copying), one whose stored
  root is not a root the unit uses now, and one whose folder is refused
  (not where Captua keeps it); the last two are written to the system log
  the first time a run in this process leaves them
  (`quick_scan_expiry_root_unavailable`, `quick_scan_remove_refused`). A
  session in `removing` is not touched: its removal stopped part-way, and
  the next start opens it again (reopen_interrupted_removals). A session
  whose removal raises is left, its failure written once per process
  (`quick_scan_expiry_failed`), and the run goes on to the others and to
  the folders. Every removal writes `quick_scan_expired`, with the owner,
  the number of pictures, their size and which term ran out.
* Folders no row names. A database restored from a dump can leave session
  folders whose rows are gone. Their age cannot be measured on the
  unit's clock either, so each is recorded when a run first sees it
  (`quick_scan_unnamed_folders`), its record accumulates kept time as the
  sessions' counters do, and once it has 7 days the files in the folder
  named like a picture or a thumbnail are removed, through the same chain
  of folder descriptors as every other removal (app.core.quick_scan._Folder):
  the projects root, `.captua-quick-scan`, the folder and its thumbnails
  are each opened with O_NOFOLLOW, and only folders named like a session
  id (32 lowercase hex digits) are opened. Anything else is left and
  written to the backend's log; a folder that still holds something is
  kept. A record is dropped when a run does not see its folder, or a
  session row names it. Each removal writes `quick_scan_unnamed_removed`.

The stated limit. A picture is removed before 7 days (or 24 hours) of
running time only through a defect in this accounting itself: nothing
outside it moves a counter forward. What a crash or a power cut loses is
the running time since the last accounting, at most one interval (an
hour): the counters then hold less than the time that passed, which makes
a removal later, never earlier. One overcount is known and accepted: if
the database commits an accounting and the acknowledgement of that commit
is lost, the starting point is not moved, and the next run adds that
interval again, at most one interval (about an hour) more than passed.

A restore of the database from a dump older than a session's newest
pictures leaves those pictures with no rows: they are removed with the
session, as files no row names (app.core.quick_scan_removal._remove_orphans, run by
remove_session), when the session is collected, discarded or expires.

The clocks are `_monotonic` (time.monotonic), which the accounting reads,
and `_now` (the unit's clock, naive UTC, as the tables store), which only
turns the time left into a date to show (expires_at) and stamps when an
unnamed folder was first seen; both are replaced in the tests.

One backend process: the starting point of the accounting, the in-flight
mark and the counts this module reads are held in memory, as for the
requests beside it.

Version: 0.5.0
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import case
from sqlalchemy.orm import Session

from app.core import quick_scan as qs, quick_scan_removal
from app.core.audit import log_event
from app.core.paths import QUICK_SCAN_DIR, THUMBNAILS_DIR
from app.core.scheduler_control import StoppableWorker
from app.models.quick_scan import QuickScanSession, QuickScanUnnamedFolder

logger = logging.getLogger(__name__)

KEEP_DAYS = 7
KEEP_AFTER_DOWNLOAD_HOURS = 24
KEEP_SECONDS = KEEP_DAYS * 86400
KEEP_AFTER_DOWNLOAD_SECONDS = KEEP_AFTER_DOWNLOAD_HOURS * 3600
START_DELAY_SECONDS = 300
INTERVAL_SECONDS = 3600

# Why a session's pictures were removed, as the system log's detail says it.
WHY = {
    "capture": f"{KEEP_DAYS} days after the last capture",
    "download": f"{KEEP_AFTER_DOWNLOAD_HOURS} hours after a download that was not confirmed",
}
WHY_UNNAMED = f"no session names the folder, and Captua has kept it {KEEP_DAYS} days since it first saw it"

_SESSION_ID = re.compile(r"[0-9a-f]{32}")
_run_lock = threading.Lock()
_state_lock = threading.Lock()
# time.monotonic() at this process's last accounting; None until the first.
_last_mono: Optional[float] = None
# What a run wrote to the system log once in this process, by session id.
_root_unavailable_logged: set = set()
_folder_refused_logged: set = set()
_failure_logged: set = set()


def _now() -> datetime:
    """The unit's clock, naive UTC, as every timestamp of the tables is stored."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _monotonic() -> float:
    return time.monotonic()


def _reset_for_tests() -> None:
    global _last_mono
    with _state_lock:
        _last_mono = None
    _root_unavailable_logged.clear()
    _folder_refused_logged.clear()
    _failure_logged.clear()


def pending() -> float:
    """Seconds passed on time.monotonic() since this process's last accounting; 0 before the first."""
    with _state_lock:
        if _last_mono is None:
            return 0.0
        return max(0.0, _monotonic() - _last_mono)


# ---------------------------------------------------------------------------
# The accounting
# ---------------------------------------------------------------------------

def _roots_in_use(db: Session) -> list:
    """The stored roots of the sessions and unnamed folders that are a root the unit uses now, as stored."""
    from app.core.testing_space_files import _known_roots

    in_use = {os.path.realpath(str(root)) for root, problem in _known_roots() if problem is None}
    stored = {r for (r,) in db.query(QuickScanSession.root).distinct().all()}
    stored |= {r for (r,) in db.query(QuickScanUnnamedFolder.root).distinct().all()}
    return sorted(r for r in stored if os.path.realpath(r) in in_use)


def _add(db: Session, seconds: float) -> None:
    """Add `seconds` of kept time to the counters of the sessions and unnamed folders on a root in use; lower their floors.

    A session whose root the unit does not use now (an external drive that
    is not mounted) is not credited: its owner cannot reach the pictures
    meanwhile, so that time does not count toward their removal.
    """
    if seconds <= 0:
        return
    roots = _roots_in_use(db)
    if not roots:
        return
    (db.query(QuickScanSession).filter(QuickScanSession.root.in_(roots))
       .update({QuickScanSession.kept_since_capture: QuickScanSession.kept_since_capture + seconds,
                QuickScanSession.kept_since_download: QuickScanSession.kept_since_download + seconds,
                QuickScanSession.keep_floor: case((QuickScanSession.keep_floor > seconds,
                                                   QuickScanSession.keep_floor - seconds), else_=0.0)},
               synchronize_session=False))
    (db.query(QuickScanUnnamedFolder).filter(QuickScanUnnamedFolder.root.in_(roots))
       .update({QuickScanUnnamedFolder.kept: QuickScanUnnamedFolder.kept + seconds}, synchronize_session=False))


def _commit(db: Session) -> None:
    db.commit()


def start_accounting() -> None:
    """At the application's start, before any request: take this process's starting point on time.monotonic().

    Nothing is credited for the time the backend was not running, and
    nothing is read or written about the unit's clock.
    """
    global _last_mono
    with _state_lock:
        _last_mono = _monotonic()


def account(db: Session) -> float:
    """Add the time passed on time.monotonic() since this process's last accounting; the seconds added. Commits.

    Before any starting point in this process (the start's step did not
    run), only the starting point is taken: nothing is added.
    """
    global _last_mono
    mono = _monotonic()
    with _state_lock:
        previous = _last_mono
    elapsed = 0.0 if previous is None else max(0.0, mono - previous)
    _add(db, elapsed)
    # The commit and the new starting point move together under the state
    # lock, which pending() takes too: no reader adds the time passed since
    # the old starting point to counters that already hold it. Only the
    # commit is done under the lock; the UPDATE took its row locks before.
    with _state_lock:
        _commit(db)
        _last_mono = mono
    return elapsed


# ---------------------------------------------------------------------------
# The terms
# ---------------------------------------------------------------------------

def time_left(session: QuickScanSession) -> tuple[float, str]:
    """Seconds left before the session's pictures can be removed, never below 0, and which term applies.

    `download` while a download is recorded (24 hours from it), else
    `capture` (7 days from the last capture or the start); never less than
    the floor a deletion left. Counts the time passed since the last
    accounting.
    """
    passed = pending()
    if session.downloaded_at is not None:
        left, term = KEEP_AFTER_DOWNLOAD_SECONDS - (session.kept_since_download + passed), "download"
    else:
        left, term = KEEP_SECONDS - (session.kept_since_capture + passed), "capture"
    return max(0.0, left, session.keep_floor - passed), term


def expires_at(session: QuickScanSession) -> tuple[datetime, str]:
    """The earliest time on the unit's clock the pictures can be removed (now plus the time left), and the term."""
    left, term = time_left(session)
    return _now() + timedelta(seconds=left), term


def due(session: QuickScanSession) -> Optional[str]:
    """Which term ran out (a key of WHY), or None while the session is kept."""
    left, term = time_left(session)
    return term if left <= 0 else None


def floor_for_deletion(session: QuickScanSession) -> Optional[float]:
    """The floor a deletion leaves when it clears a recorded download, as of the last accounting; None for none.

    Called before the deletion clears `downloaded_at`, on the row read
    under its lock: the time left under the 24 hours, when it is more than
    the 7 days would leave once the download is cleared.
    """
    if session.downloaded_at is None:
        return None
    passed = pending()
    before = KEEP_AFTER_DOWNLOAD_SECONDS - (session.kept_since_download + passed)
    after = KEEP_SECONDS - (session.kept_since_capture + passed)
    if before <= after:
        return None
    return max(session.keep_floor, before + passed)


# ---------------------------------------------------------------------------
# The sessions
# ---------------------------------------------------------------------------

def _locked(db: Session, sid: str):
    """The session's row, read afresh under its row lock (FOR UPDATE on PostgreSQL)."""
    return (db.query(QuickScanSession).filter(QuickScanSession.id == sid)
              .with_for_update().populate_existing())


def _log_once(db: Session, logged: set, sid: str, *, level: str, action: str, subject: Optional[str],
              detail: str) -> None:
    if sid in logged:
        return
    logged.add(sid)
    log_event(db, level=level, category="capture", action=action, actor=None, subject=subject,
              detail=detail[:500])


def _expire_one(db: Session, sid: str) -> str:
    """Decide one session under its row lock: `expired`, `skipped` or `kept`."""
    session = _locked(db, sid).first()
    why = due(session) if session is not None and session.state == "open" else None
    if why is None:
        db.rollback()
        return "kept"
    owner, root = session.owner_username, session.root
    if qs._known_root(session) is None:
        db.rollback()
        logger.info(f"Quick scan {sid} is due, but its root {root} is not in use now; left")
        _log_once(db, _root_unavailable_logged, sid, level="WARN", action="quick_scan_expiry_root_unavailable",
                  subject=owner, detail=f"session {sid}: its pictures are on {root}, which the unit does not use "
                                        "now; they are removed once it does")
        return "skipped"
    for busy, what in ((qs.streaming, "a ZIP of it is being sent"),
                       (qs.copying, "it is being copied to a USB drive")):
        if busy(sid):
            db.rollback()
            logger.info(f"Quick scan {sid} is due, and {what}; left for the next run")
            return "skipped"
    try:
        qs._Folder(session).close()
    except qs.QuickScanRefused as refused:
        db.rollback()
        logger.info(f"Quick scan {sid} is due, and its folder is refused ({refused.code}); left")
        _log_once(db, _folder_refused_logged, sid, level="WARN", action="quick_scan_remove_refused",
                  subject=owner, detail=refused.code)
        return "skipped"
    try:
        quick_scan_removal.remove_session(db, session, "expired", None, WHY[why])
    except qs.QuickScanRefused as refused:
        db.rollback()
        logger.info(f"Quick scan {sid} is due and was left this run ({refused.code})")
        return "skipped"
    return "expired"


def expire_sessions(db: Session) -> dict:
    """Remove every open session that is due; {"expired": n, "skipped": n}.

    Each session is read again under its row lock, so a capture committed
    since the list was read resets its counter before it is decided. A
    session whose decision raises is left, its failure written to the
    system log once per process, and the run goes on.
    """
    ids = [sid for (sid,) in db.query(QuickScanSession.id).filter(QuickScanSession.state == "open").all()]
    db.rollback()
    counts = {"expired": 0, "skipped": 0}
    for sid in ids:
        try:
            outcome = _expire_one(db, sid)
        except Exception as exc:
            logger.exception(f"Quick scan {sid}: the expiry of this session raised")
            db.rollback()
            owner = db.query(QuickScanSession.owner_username).filter(QuickScanSession.id == sid).scalar()
            db.rollback()
            _log_once(db, _failure_logged, sid, level="ERR", action="quick_scan_expiry_failed", subject=owner,
                      detail=f"session {sid}: {type(exc).__name__}: {exc}")
            outcome = "skipped"
        if outcome != "kept":
            counts[outcome] += 1
    return counts


# ---------------------------------------------------------------------------
# Folders no row names
# ---------------------------------------------------------------------------

def _remove_unnamed(db: Session, base: int, name: str) -> tuple[bool, bool]:
    """Remove the pictures and thumbnails of one folder no row names; (anything removed, the folder gone).

    The folder and its thumbnails folder are opened with O_NOFOLLOW through
    `.captua-quick-scan`'s descriptor; only regular files named like a
    picture are unlinked (app.core.quick_scan's _unlink_in); anything else
    is left, logged, and keeps its folder.
    """
    try:
        folder = os.open(name, qs._NOFOLLOW_DIR, dir_fd=base)
    except OSError as exc:
        logger.warning(f"Quick scan: {QUICK_SCAN_DIR}/{name} is not a folder Captua opens ({exc!r}); left")
        return False, False
    thumbnails = None
    gone = False
    left: list = []
    counts = {"": 0, THUMBNAILS_DIR: 0}
    try:
        try:
            thumbnails = qs._Folder._open(THUMBNAILS_DIR, folder)
        except OSError as exc:
            left.append(f"{THUMBNAILS_DIR}: not a folder Captua opens ({exc!r})")
        _unlink_unnamed_pictures(folder, thumbnails, left, counts)
        gone = _rmdir_unnamed(base, folder, name)
    finally:
        if thumbnails is not None:
            os.close(thumbnails)
        os.close(folder)
    for entry in left:
        logger.warning(f"Quick scan: {QUICK_SCAN_DIR}/{name}: left on the unit: {entry}")
    if not counts[""] and not counts[THUMBNAILS_DIR]:
        return False, gone
    detail = f"{counts['']} pictures, {counts[THUMBNAILS_DIR]} thumbnails, folder {name} ({WHY_UNNAMED})"
    if left:
        detail += f"; {len(left)} file(s) left on the unit"
    log_event(db, level="INFO", category="capture", action="quick_scan_unnamed_removed", actor=None,
              subject=name, detail=detail)
    return True, gone


def _unlink_unnamed_pictures(folder: int, thumbnails: Optional[int], left: list, counts: dict) -> None:
    """Unlink the files named like a picture in the folder and its thumbnails folder, counted by where they were.

    Anything else, and a file _unlink_in does not remove, is appended to `left`.
    """
    for parent, where in ((folder, ""), (thumbnails, THUMBNAILS_DIR)):
        if parent is None:
            continue
        for entry in sorted(os.listdir(parent)):
            if where == "" and entry == THUMBNAILS_DIR:
                continue
            if not qs._PICTURE_NAME.fullmatch(entry):
                left.append(f"{where}/{entry}: not a file of a session's")
            elif qs._unlink_in(parent, entry, left, where) == "removed":
                counts[where] += 1


def _rmdir_unnamed(base: int, folder: int, name: str) -> bool:
    """Remove the thumbnails folder, then the folder, each only when empty; whether the folder is gone."""
    gone = False
    for parent, child in ((folder, THUMBNAILS_DIR), (base, name)):
        try:
            os.rmdir(child, dir_fd=parent)
            gone = child == name
        except OSError:
            pass
    return gone


def _unnamed_seen(root) -> list:
    """The names of the session-like folders under `<root>/.captua-quick-scan`, read through the descriptor chain."""
    try:
        root_fd = os.open(str(root), qs._DIR_FLAGS)
    except OSError:
        return []
    try:
        try:
            base = qs._Folder._open(QUICK_SCAN_DIR, root_fd)
        except OSError as exc:
            logger.warning(f"Quick scan: {root}/{QUICK_SCAN_DIR} is not opened ({exc!r}); left")
            return []
        if base is None:
            return []
        try:
            names = []
            for name in sorted(os.listdir(base)):
                if _SESSION_ID.fullmatch(name):
                    names.append(name)
                else:
                    logger.warning(f"Quick scan: {root}/{QUICK_SCAN_DIR}/{name} is not named like a session; left")
            return names
        finally:
            os.close(base)
    finally:
        os.close(root_fd)


def _with_base(root, fn):
    root_fd = os.open(str(root), qs._DIR_FLAGS)
    try:
        base = qs._Folder._open(QUICK_SCAN_DIR, root_fd)
        if base is None:
            return False, False
        try:
            return fn(base)
        finally:
            os.close(base)
    finally:
        os.close(root_fd)


def remove_unnamed_folders(db: Session) -> int:
    """Record, age and remove the session folders no row names, on every root the unit can read; how many removed.

    The roots are those app.core.testing_space's _known_roots gives with no
    problem. A folder seen for the first time is recorded with no kept
    time; one whose record has KEEP_SECONDS is removed; the record of a
    folder a run does not see, or that a session row names, is dropped.
    """
    from app.core.testing_space_files import _known_roots

    named = {sid for (sid,) in db.query(QuickScanSession.id).all()}
    records = {r.id: r for r in db.query(QuickScanUnnamedFolder).all()}
    seen = _unnamed_on_roots(_known_roots(), named)
    passed = pending()
    for name in set(records) - set(seen):
        db.delete(records.pop(name))
    for name, root in seen.items():
        if name not in records:
            db.add(QuickScanUnnamedFolder(id=name, root=str(root), kept=-passed, first_seen_at=_now()))
    db.commit()
    removed = 0
    for name, record in records.items():
        if record.kept + passed < KEEP_SECONDS:
            continue
        # A row made since the names were read names it now: it is a session's folder.
        if db.query(QuickScanSession.id).filter(QuickScanSession.id == name).first() is not None:
            db.rollback()
            continue
        if _remove_unnamed_on(db, seen[name], name):
            removed += 1
    return removed


def _unnamed_on_roots(roots, named: set) -> dict:
    """Each session-like folder no row in `named` names, on the roots without a problem: its name and its first root."""
    seen: dict = {}
    for root, problem in roots:
        if problem is not None:
            continue
        for name in _unnamed_seen(root):
            if name not in named:
                seen.setdefault(name, root)
    return seen


def _remove_unnamed_on(db: Session, root, name: str) -> bool:
    """_remove_unnamed for one folder on `root`, its record deleted once the folder is gone; whether anything went.

    An OSError is logged and leaves the folder and its record.
    """
    anything = False
    try:
        anything, gone = _with_base(root, lambda base: _remove_unnamed(db, base, name))
        if gone:
            db.query(QuickScanUnnamedFolder).filter(QuickScanUnnamedFolder.id == name).delete()
            db.commit()
    except OSError as exc:
        logger.warning(f"Quick scan: {root}/{QUICK_SCAN_DIR}/{name} could not be removed ({exc!r}); left")
    return anything


def run(db: Session) -> dict:
    """One run: the accounting, the sessions that are due, then the folders no row names.

    {"expired", "skipped", "unnamed"}. A failure of one session does not
    stop the others (expire_sessions); a failure of the folders' step is
    logged and reported as 0 removed.
    """
    account(db)
    result = expire_sessions(db)
    try:
        result["unnamed"] = remove_unnamed_folders(db)
    except Exception:
        logger.exception("Quick scan: the removal of folders no session names raised")
        db.rollback()
        result["unnamed"] = 0
    return result


class QuickScanExpiryScheduler(StoppableWorker):
    """The hourly run, in a daemon thread, as the unit's other schedulers run.

    Started and stopped by the application's lifespan (app.main); tests
    never enter the lifespan, so it never runs under them unless a test
    starts it. One run at a time: a tick while another runs answers
    {"status": "busy"}.
    """

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="quick-scan-expiry", daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        # A worker still alive is kept, so worker_alive() never reports a live thread as gone.
        if thread is not None and not thread.is_alive() and self._thread is thread:
            self._thread = None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _loop(self) -> None:
        if self._stop.wait(START_DELAY_SECONDS):
            return
        while True:
            self.tick()
            if self._stop.wait(INTERVAL_SECONDS):
                return

    def tick(self) -> Optional[dict]:
        """One run on its own database session. A failure is logged to the system log and answered None."""
        from app.core.db import SessionLocal

        if not _run_lock.acquire(blocking=False):
            return {"status": "busy"}
        db = SessionLocal()
        try:
            return run(db)
        except Exception as exc:
            logger.exception("The scheduled removal of expired quick-scan pictures raised")
            db.rollback()
            log_event(db, level="ERR", category="system", action="quick_scan_expiry_failed", actor=None,
                      subject=None, detail=f"{type(exc).__name__}: {exc}"[:500])
            return None
        finally:
            db.close()
            _run_lock.release()


# Module-level singleton, as for the other schedulers: one backend process.
quick_scan_expiry_scheduler = QuickScanExpiryScheduler()
