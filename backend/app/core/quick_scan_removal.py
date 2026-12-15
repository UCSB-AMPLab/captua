"""Removing a quick scan's pictures from the unit.

remove_picture removes one picture and remove_session a whole session,
under the session's row lock: each row's picture and thumbnail through the
descriptor chain (_remove_files, app.core.quick_scan._unlink_in), then the
files named like a picture that no row names (_remove_orphans) and the
empty folders. remove_session refuses a session with a capture in flight
(`quick_scan_capture_running`) and records how the pictures left the unit
in the system log (REMOVAL_ACTIONS). reopen_interrupted_removals, called at
start, reopens the sessions whose removal stopped part way.

The rules are in app.core.quick_scan. This module logs under
app.core.quick_scan.

Its tests are in backend/tests/unit (test_quick_scan*.py,
test_camera_hold.py); run them with pytest from backend/.

Version: 0.5.0
"""

from __future__ import annotations

import logging
import os
from typing import Optional

from sqlalchemy.orm import Session

from app.core.audit import log_event
from app.core.paths import THUMBNAILS_DIR
from app.models.quick_scan import QuickScanImage, QuickScanSession
from app.core.quick_scan import (
    CAPTURE_RUNNING, CAPTURE_RUNNING_MESSAGE, NOT_FOUND, QuickScanRefused, REMOVE_FAILED,
    REMOVE_FAILED_MESSAGE, _Folder, _PICTURE_NAME, _unlink_in, capture_running, picture_name_of,
    touch,
)

logger = logging.getLogger("app.core.quick_scan")


# ---------------------------------------------------------------------------
# Removal
# ---------------------------------------------------------------------------


def _remove_files(folder: _Folder, image: QuickScanImage, left: list) -> str:
    """Unlink a picture and its thumbnail; the master's outcome (`removed`, `missing` or `left`)."""
    outcome = _unlink_in(folder.session, picture_name_of(image), left, "")
    _unlink_in(folder.thumbnails, picture_name_of(image, thumbnail=True), left, THUMBNAILS_DIR)
    return outcome


def _remove_orphans(folder: _Folder, left: list) -> int:
    """Unlink, in the session's folder and its thumbnails folder, the regular files named like a picture.

    Called once every row's files are removed, so no row names them. No
    capture can be writing then: a removal refuses a session with a capture
    in flight (`quick_scan_capture_running`), and a reservation refuses a
    session being removed, so these are files a capture wrote before its
    process stopped. Anything else is appended to `left` and kept, and so
    is its folder.
    """
    removed = 0
    for parent, where in ((folder.session, ""), (folder.thumbnails, THUMBNAILS_DIR)):
        if parent is None:
            continue
        for name in sorted(os.listdir(parent)):
            if where == "" and name == THUMBNAILS_DIR:
                continue
            if _PICTURE_NAME.fullmatch(name) and _unlink_in(parent, name, left, where) == "removed":
                removed += 1
            elif not _PICTURE_NAME.fullmatch(name):
                left.append(f"{where}/{name}: not a file of the session's")
    return removed


def _remove_empty_folders(folder: _Folder, session: QuickScanSession) -> None:
    """rmdir the thumbnails folder and the session's folder, each through its parent's descriptor, if empty."""
    for parent, name in ((folder.session, THUMBNAILS_DIR), (folder.base, session.id)):
        if parent is None:
            continue
        try:
            os.rmdir(name, dir_fd=parent)
        except OSError:
            pass


def _refused(db: Session, session: QuickScanSession, refused: QuickScanRefused, actor: str) -> None:
    logger.warning(f"Quick scan {session.id}: removal refused ({refused.code})")
    log_event(db, level="WARN", category="capture", action="quick_scan_remove_refused", actor=actor,
              subject=session.owner_username, detail=refused.code)


def remove_picture(db: Session, session: QuickScanSession, seq: int, actor: str) -> None:
    """Remove one picture's files and row; 404 when the session has no picture of this number. Commits."""
    image = (db.query(QuickScanImage)
               .filter(QuickScanImage.session_id == session.id, QuickScanImage.seq == seq).first())
    if image is None:
        raise QuickScanRefused(404, NOT_FOUND, "This quick scan has no picture with this number.")
    left: list = []
    try:
        with _Folder(session) as folder:
            _remove_files(folder, image, left)
    except QuickScanRefused as refused:
        db.rollback()
        _refused(db, session, refused, actor)
        raise
    except OSError as exc:
        db.rollback()
        logger.warning(f"Could not remove quick scan picture {seq} of {session.id}: {exc}")
        raise QuickScanRefused(500, REMOVE_FAILED, REMOVE_FAILED_MESSAGE)
    for entry in left:
        logger.warning(f"Quick scan {session.id}: left on the unit: {entry}")
    # A deletion clears a recorded download, and the 7 days apply again; when
    # they leave less time than the 24 hours did, the floor keeps the 24
    # hours' end, so a deletion never brings the removal forward
    # (app.core.quick_scan_expiry). Read under the row lock the route took.
    from app.core.quick_scan_expiry import floor_for_deletion

    floor = floor_for_deletion(session)
    db.delete(image)
    touch(db, session)
    if floor is not None:
        (db.query(QuickScanSession).filter(QuickScanSession.id == session.id)
           .update({QuickScanSession.keep_floor: floor}, synchronize_session=False))
    db.commit()


# The system log's action for each way a session's pictures leave the unit (remove_session's `how`).
REMOVAL_ACTIONS = {
    "download": "quick_scan_collected",
    "discard": "quick_scan_discarded",
    "expired": "quick_scan_expired",
    "admin": "quick_scan_deleted_by_admin",
    "usb": "quick_scan_collected_usb",
}


def remove_session(db: Session, session: QuickScanSession, how: str, actor: Optional[str],
                   why: Optional[str] = None) -> int:
    """Remove every picture of the session and its rows, log it, and return how many pictures were removed.

    The folder is opened first (_Folder): a stored root that is not a
    configured root, or a folder that is not where Captua keeps it, refuses
    the removal with nothing unlinked, the session open and the refusal
    logged (`quick_scan_remove_refused`). A session with a capture in flight
    is refused 409 `quick_scan_capture_running`, before its state changes.
    Then the session is marked `removing`, so no capture or deletion runs
    beside the removal, and each
    picture's files are unlinked through the folder's descriptors. A file
    that cannot be removed stops the removal: the pictures still there keep
    their rows, the session is open again, and 500
    `quick_scan_remove_failed` is raised. Once every row's files are gone,
    the files named like a picture that no row names are removed too
    (_remove_orphans). The log line counts the pictures removed, those whose
    file was already missing, the orphans, and the files left; anything
    left keeps the folder. `how` is `download` (a confirmed download,
    `quick_scan_collected`), `usb` (a verified copy to a USB drive,
    `quick_scan_collected_usb`, from remove_after_usb_copy), `discard`
    (`quick_scan_discarded`), `expired` (`quick_scan_expired`, by
    app.core.quick_scan_expiry, with no actor) or `admin`
    (`quick_scan_deleted_by_admin`, the administrator as actor); `why`,
    when given, ends the log line's detail.
    """
    try:
        folder = _Folder(session)
    except QuickScanRefused as refused:
        db.rollback()
        _refused(db, session, refused, actor)
        raise
    with folder:
        # Under the session's row lock the route took: with no capture in
        # flight now, any capture that marks itself later finds `removing`
        # when it reserves (reserve_numbers) and is refused.
        if capture_running(session.id):
            raise QuickScanRefused(409, CAPTURE_RUNNING, CAPTURE_RUNNING_MESSAGE)
        session.state = "removing"
        db.commit()
        # From here the session holds the cameras no longer, even if the removal stops (app.core.camera_hold).
        from app.core import camera_hold
        camera_hold.forget(session.id)
        images = (db.query(QuickScanImage).filter(QuickScanImage.session_id == session.id)
                    .order_by(QuickScanImage.seq).all())
        size, left = 0, []
        counts = {"removed": 0, "missing": 0, "left": 0}
        for image in images:
            try:
                outcome = _remove_files(folder, image, left)
            except OSError as exc:
                logger.warning(f"Could not remove quick scan picture {image.seq} of {session.id}: {exc}")
                session.state = "open"
                db.commit()
                raise QuickScanRefused(500, REMOVE_FAILED, REMOVE_FAILED_MESSAGE)
            counts[outcome] += 1
            if outcome == "removed":
                size += image.size
            db.delete(image)
            db.flush()
        try:
            orphans = _remove_orphans(folder, left)
        except OSError as exc:
            logger.warning(f"Quick scan {session.id}: could not remove the files no row names: {exc}")
            orphans = 0
        for entry in left:
            logger.warning(f"Quick scan {session.id}: left on the unit: {entry}")
        _remove_empty_folders(folder, session)
    owner, removed_id = session.owner_username, session.id
    db.delete(session)
    db.commit()
    # A removed session holds the cameras no longer (app.core.camera_hold).
    from app.core import camera_hold
    camera_hold.forget(removed_id)
    action = REMOVAL_ACTIONS[how]
    detail = _removal_detail(counts, size, how, why, orphans, left)
    log_event(db, level="INFO", category="capture", action=action, actor=actor, subject=owner, detail=detail)
    return counts["removed"]


def _removal_detail(counts: dict, size: int, how: str, why: Optional[str], orphans: int, left: list) -> str:
    """remove_session's log detail: pictures, bytes and `how`, then `why`, and the missing, orphan and left counts."""
    detail = f"{counts['removed']} pictures, {size} bytes, {how}"
    if why:
        detail += f" ({why})"
    if counts["missing"]:
        detail += f"; {counts['missing']} missing"
    if orphans:
        detail += f"; {orphans} orphan file(s) removed"
    if left:
        detail += f"; {len(left)} file(s) left on the unit"
    return detail


def reopen_interrupted_removals(db: Session) -> int:
    """At start: every session left `removing` by a stop is open again; how many there were.

    No removal can be running when the application starts, so a session in
    `removing` is one whose removal stopped part-way; its pictures still
    there keep their rows, and the person collects or removes them again.
    """
    reopened = (db.query(QuickScanSession).filter(QuickScanSession.state == "removing")
                  .update({QuickScanSession.state: "open"}, synchronize_session=False))
    db.commit()
    if reopened:
        logger.warning(f"Quick scan: {reopened} session(s) whose removal stopped part-way are open again")
    return reopened
