"""Quick scan expiry: the hourly removal of quick-scan pictures nobody collected.

This module deals with how long Captua keeps a quick scan session's
pictures on the unit when the person who took them does not collect them
(app.core.quick_scan), and with the folders under `.captua-quick-scan`
that no session's row names.

* The two terms. A session's pictures are kept KEEP_DAYS (7) days after its
  last capture (`last_capture_at`, or `started_at` before the first
  picture); a deletion or a download does not move that date. Once a
  download of every picture has been recorded (`downloaded_at`) and the
  person has not confirmed it, they are kept KEEP_AFTER_DOWNLOAD_HOURS (24)
  hours after that download instead of the 7 days, whether that date is
  earlier or later than the 7 days' date. A capture or a deletion clears
  `downloaded_at`, and the 7 days apply again. expires_at gives the date and which term applies; the
  quick scan screen and the administrator's list show it.
* The hourly run (QuickScanExpiryScheduler, started and stopped by the
  application's lifespan beside the testing material's). Each open session
  whose date is past is removed through app.core.quick_scan.remove_session,
  under its row lock, as a person's own removal is: a session with a
  capture in flight is refused there (`quick_scan_capture_running`) and
  left for the next run; a capture that starts afterwards finds the session
  `removing` or gone when it reserves its numbers, and is refused. A
  session in `removing` is not touched: its removal stopped part-way, and
  the next start of the backend opens it again
  (reopen_interrupted_removals). A session whose stored root is not a root
  the unit uses now (an external drive that is not mounted) is left until
  it is; the first time a run in this process leaves such a session,
  `quick_scan_expiry_root_unavailable` is written to the system log, once
  (the fact is held in memory, so a restart writes it once more). A
  session with a ZIP being sent (app.core.quick_scan.streaming) is left
  for the next run, and so is a session being copied to a USB drive
  (app.core.quick_scan.copying): a removal in the middle of the copy would
  make it fail on a picture it can no longer read. Every removal writes `quick_scan_expired` to the
  system log, with the owner, the number of pictures, their size and
  which term ran out.
* Folders no row names. A database restored from a dump can leave session
  folders whose rows are gone. Once the newest of such a folder's files is
  more than KEEP_DAYS old, the files in it named like a picture or a
  thumbnail are removed, through the same chain of folder descriptors as
  every other removal (app.core.quick_scan._Folder): the projects root,
  `.captua-quick-scan` and the folder are each opened with O_NOFOLLOW, and
  only folders named like a session id (32 lowercase hex digits) are
  opened. Anything else is left and written to the backend's log; a
  folder that still holds something is kept. Each such removal writes
  `quick_scan_unnamed_removed` to the system log, with the folder's name
  and how many pictures were removed.

The clock. The units have no battery clock: after a power cut a unit
starts at the last time it saved, up to an hour behind, and steps forward
when it reaches a time server. A date is due only when now is at or past
it. When now is earlier than a stored time (the clock is behind the time a
picture was stored), the elapsed time reads as negative and nothing is
removed; the pictures are kept longer, never removed sooner. A time stored
while the clock was behind is earlier than the true time by that much, so
once the clock is right again the pictures can be removed early by at most
that jump. The first run waits START_DELAY_SECONDS after the backend
starts, so a unit that reaches a time server at start has its clock right
before the first run. The clock is `_now` (naive UTC, as the tables
store), replaced in the tests.

One backend process: the in-flight mark this module relies on is held in
memory (app.core.quick_scan), as for the requests beside it.

Version: 0.5.0
"""

from __future__ import annotations

import logging
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core import quick_scan as qs
from app.core.audit import log_event
from app.core.paths import QUICK_SCAN_DIR, THUMBNAILS_DIR
from app.core.scheduler_control import StoppableWorker
from app.models.quick_scan import QuickScanSession

logger = logging.getLogger(__name__)

KEEP_DAYS = 7
KEEP_AFTER_DOWNLOAD_HOURS = 24
START_DELAY_SECONDS = 300
INTERVAL_SECONDS = 3600

# Why a session's pictures were removed, as the system log's detail says it.
WHY = {
    "capture": f"{KEEP_DAYS} days after the last capture",
    "download": f"{KEEP_AFTER_DOWNLOAD_HOURS} hours after a download that was not confirmed",
}
WHY_UNNAMED = f"no session names the folder, and its newest file is more than {KEEP_DAYS} days old"

_SESSION_ID = re.compile(r"[0-9a-f]{32}")
_run_lock = threading.Lock()


def _now() -> datetime:
    """Now, naive UTC, as every timestamp of the tables is stored."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def expires_at(session: QuickScanSession) -> tuple[datetime, str]:
    """When the session's pictures are removed if nobody collects them, and which term applies.

    `download`: 24 hours after a recorded download that was not confirmed.
    `capture`: 7 days after the last capture, or after the start before the
    first picture.
    """
    if session.downloaded_at is not None:
        return session.downloaded_at + timedelta(hours=KEEP_AFTER_DOWNLOAD_HOURS), "download"
    since = session.last_capture_at or session.started_at
    return since + timedelta(days=KEEP_DAYS), "capture"


def due(session: QuickScanSession, now: datetime) -> Optional[str]:
    """Which term ran out (a key of WHY), or None while the session is kept. Never due while now is before its date."""
    when, after = expires_at(session)
    return after if now >= when else None


def expire_sessions(db: Session, now: Optional[datetime] = None) -> dict:
    """Remove every open session whose date is past; {"expired": n, "skipped": n}.

    Each session is read again under its row lock, so a capture committed
    since the list was read moves its date before it is decided. Skipped:
    a session with a capture in flight, one on a root the unit does not use
    now, and one whose removal was refused or failed (remove_session logs
    those); each is tried again at the next run.
    """
    now = now or _now()
    ids = [sid for (sid,) in db.query(QuickScanSession.id).filter(QuickScanSession.state == "open").all()]
    db.rollback()
    expired = skipped = 0
    for sid in ids:
        session = (db.query(QuickScanSession).filter(QuickScanSession.id == sid)
                     .with_for_update().populate_existing().first())
        why = due(session, now) if session is not None and session.state == "open" else None
        if why is None:
            db.rollback()
            continue
        if qs._known_root(session) is None:
            owner, root = session.owner_username, session.root
            db.rollback()
            logger.info(f"Quick scan {sid} is due, but its root {root} is not in use now; left")
            _log_root_unavailable_once(db, sid, owner, root)
            skipped += 1
            continue
        if qs.streaming(sid):
            db.rollback()
            logger.info(f"Quick scan {sid} is due, and a ZIP of it is being sent; left for the next run")
            skipped += 1
            continue
        if qs.copying(sid):
            db.rollback()
            logger.info(f"Quick scan {sid} is due, and it is being copied to a USB drive; left for the next run")
            skipped += 1
            continue
        try:
            qs.remove_session(db, session, "expired", None, WHY[why])
        except qs.QuickScanRefused as refused:
            db.rollback()
            logger.info(f"Quick scan {sid} is due and was left this run ({refused.code})")
            skipped += 1
            continue
        expired += 1
    return {"expired": expired, "skipped": skipped}


# The sessions whose skip for a root not in use was written to the system log in this process.
_root_unavailable_logged: set = set()


def _log_root_unavailable_once(db: Session, sid: str, owner: str, root: str) -> None:
    """One system log line per session, the first time a run in this process leaves it for its root."""
    if sid in _root_unavailable_logged:
        return
    _root_unavailable_logged.add(sid)
    log_event(db, level="WARN", category="capture", action="quick_scan_expiry_root_unavailable", actor=None,
              subject=owner, detail=f"session {sid}: its pictures are on {root}, which the unit does not use now; "
                                    "they are removed once it does"[:500])


def _utc(timestamp: float) -> datetime:
    return datetime.fromtimestamp(timestamp, timezone.utc).replace(tzinfo=None)


def _newest(folder: int, thumbnails: Optional[int]) -> datetime:
    """The newest modification time of the two folders and of every entry in them, read through their descriptors."""
    times = [os.fstat(folder).st_mtime]
    for parent in (folder, thumbnails):
        if parent is None:
            continue
        times.append(os.fstat(parent).st_mtime)
        for name in os.listdir(parent):
            try:
                times.append(os.stat(name, dir_fd=parent, follow_symlinks=False).st_mtime)
            except OSError:
                pass
    return _utc(max(times))


def _remove_unnamed(db: Session, base: int, name: str, now: datetime) -> bool:
    """Remove the pictures and thumbnails of one folder no row names, when its newest file is old enough.

    True when anything was removed. The folder and its thumbnails folder are
    opened with O_NOFOLLOW through `.captua-quick-scan`'s descriptor; only
    regular files named like a picture are unlinked (app.core.quick_scan's
    _unlink_in); anything else is left, logged, and keeps its folder.
    """
    try:
        folder = os.open(name, qs._NOFOLLOW_DIR, dir_fd=base)
    except OSError as exc:
        logger.warning(f"Quick scan: {QUICK_SCAN_DIR}/{name} is not a folder Captua opens ({exc!r}); left")
        return False
    thumbnails = None
    try:
        try:
            thumbnails = qs._Folder._open(THUMBNAILS_DIR, folder)
        except OSError as exc:
            logger.warning(f"Quick scan: {QUICK_SCAN_DIR}/{name}/{THUMBNAILS_DIR} is not opened ({exc!r}); left")
        if now - _newest(folder, thumbnails) < timedelta(days=KEEP_DAYS):
            return False
        # A row made since the list was read names it now: it is a session's folder.
        if db.query(QuickScanSession.id).filter(QuickScanSession.id == name).first() is not None:
            db.rollback()
            return False
        left: list = []
        counts = {"": 0, THUMBNAILS_DIR: 0}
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
        for parent, child in ((folder, THUMBNAILS_DIR), (base, name)):
            try:
                os.rmdir(child, dir_fd=parent)
            except OSError:
                pass
    finally:
        if thumbnails is not None:
            os.close(thumbnails)
        os.close(folder)
    for entry in left:
        logger.warning(f"Quick scan: {QUICK_SCAN_DIR}/{name}: left on the unit: {entry}")
    if not counts[""] and not counts[THUMBNAILS_DIR]:
        return False
    detail = f"{counts['']} pictures, {counts[THUMBNAILS_DIR]} thumbnails, folder {name} ({WHY_UNNAMED})"
    if left:
        detail += f"; {len(left)} file(s) left on the unit"
    log_event(db, level="INFO", category="capture", action="quick_scan_unnamed_removed", actor=None,
              subject=name, detail=detail)
    return True


def remove_unnamed_folders(db: Session, now: Optional[datetime] = None) -> int:
    """Remove the old pictures of the session folders no row names, on every root the unit can read; how many folders.

    The roots are those app.core.testing_space's _known_roots gives with no
    problem (the default root, and the storage override's while it is
    usable). The names of every session row, whatever its state, are read
    first; a folder named by none of them is a candidate.
    """
    from app.core.testing_space import _known_roots

    now = now or _now()
    named = {sid for (sid,) in db.query(QuickScanSession.id).all()}
    db.rollback()
    removed = 0
    for root, problem in _known_roots():
        if problem is not None:
            continue
        try:
            root_fd = os.open(str(root), qs._DIR_FLAGS)
        except OSError:
            continue
        try:
            try:
                base = qs._Folder._open(QUICK_SCAN_DIR, root_fd)
            except OSError as exc:
                logger.warning(f"Quick scan: {root}/{QUICK_SCAN_DIR} is not opened ({exc!r}); left")
                continue
            if base is None:
                continue
            try:
                for name in sorted(os.listdir(base)):
                    if not _SESSION_ID.fullmatch(name):
                        logger.warning(f"Quick scan: {root}/{QUICK_SCAN_DIR}/{name} is not named like a session; left")
                        continue
                    if name not in named and _remove_unnamed(db, base, name, now):
                        removed += 1
            finally:
                os.close(base)
        finally:
            os.close(root_fd)
    return removed


def run(db: Session, now: Optional[datetime] = None) -> dict:
    """One run: the expired sessions, then the folders no row names. {"expired", "skipped", "unnamed"}."""
    now = now or _now()
    result = expire_sessions(db, now)
    result["unnamed"] = remove_unnamed_folders(db, now)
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
            return run(db, _now())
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
