"""The administrator's quick scan routes, mounted at /quick-scan: every person's uncollected pictures.

This module deals with what an administrator sees and does with other
people's quick scan sessions (app.core.quick_scan): the list of every
session on the unit, the pictures of one, and its deletion. A person whose
account was deactivated, whose role is now reviewer, or whose account was
deleted cannot reach their own pictures; this is how they are
recovered or removed. The view is read-only apart from deleting the whole
session.

Every route is the administrator's only (RoleChecker(["admin"])); app.core.
space_routes admits neither the quick-scan-only account nor the testing
account to any of them. Pictures are read through the same descriptor
chain as the owner's routes (app.core.quick_scan.open_picture), and a
session is deleted through remove_session under its row lock, with the
same refusal of a session with a capture in flight.

* GET /sessions: every session, with its owner's username (kept when the
  account is deleted, when `owner_id` is null), dates, number of pictures,
  size, state and the date its pictures are removed if nobody collects
  them; with the totals. No picture is named.
* GET /sessions/{session_id}/admin: one session and its pictures, as its
  owner reads it. Each call writes `quick_scan_opened_by_admin`, with who
  opened whose pictures: the Settings card calls it once each time an
  administrator opens a session.
* GET /sessions/{session_id}/admin/images/{seq}/thumbnail: no line of its
  own.
* GET /sessions/{session_id}/admin/images/{seq}/file: the full picture;
  each read writes `quick_scan_picture_opened_by_admin`, with who, whose
  and the picture's number.
* GET /sessions/{session_id}/admin/download: the session's pictures as a
  ZIP, streamed and built as the owner's (app.core.quick_scan_download.zip_stream),
  but a copy for recovery: downloaded_at is not set, the revision is not
  read, nothing is removed. Logged as `quick_scan_downloaded_by_admin`,
  with who, whose and how many pictures. Counted as a stream in progress
  (counted_stream), so the expiry run waits for it.
* DELETE /sessions/{session_id}/admin: removes the pictures; 409
  `quick_scan_capture_running` while a capture is in flight, 409
  `quick_scan_removing` while another removal runs. Logged as
  `quick_scan_deleted_by_admin`, the administrator as actor and the owner
  as subject.

The privacy log. No read of another person's session goes without an
opening line: the thumbnail, the full picture and the ZIP first write
`quick_scan_opened_by_admin` when this administrator has none for the
session in the last OPENING_SECONDS (10 minutes, on time.monotonic(), held
in this process's memory). Each line is written and committed before
anything is served; when it cannot be committed, the read is refused with
500 `quick_scan_log_failed` and nothing is served. An administrator
reading their own session through these routes writes no line: the owner
is compared by account id, so an administrator who took the username of a
deleted owner is logged like anyone else.

Version: 0.5.0
"""

from __future__ import annotations

import logging
import threading
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.auth import RoleChecker
from app.api.deps import get_db_dependency
from app.api.quick_scan import _file, _refusals
from app.core import quick_scan as qs, quick_scan_download, quick_scan_removal
from app.models.quick_scan import QuickScanImage
from app.models.user import User

router = APIRouter()
logger = logging.getLogger(__name__)


LOG_FAILED = "quick_scan_log_failed"
LOG_FAILED_MESSAGE = "Captua could not record this reading in the system log, so it served nothing. Try again."
# How long an opening line covers an administrator's further reads of one session.
OPENING_SECONDS = 600

# (administrator id, session id) -> time.monotonic() of the last opening line written.
_opened: dict = {}
_opened_lock = threading.Lock()


def _monotonic() -> float:
    return time.monotonic()


def _reset_for_tests() -> None:
    with _opened_lock:
        _opened.clear()


def _own(admin: User, session) -> bool:
    """Whether the administrator owns the session: compared by account id, never by username."""
    return session.owner_id is not None and session.owner_id == admin.id


def _log_or_refuse(admin: User, session, action: str, detail: str) -> None:
    """Write and commit one reading of another person's pictures, or refuse the read with 500 `quick_scan_log_failed`.

    Written through a database session of its own, before anything is
    served: a commit on the request's session would expire the rows a ZIP
    stream still reads, and a read whose line cannot be committed is not
    served. app.core.audit.log_event, which swallows a failure, is not used.
    """
    from app.core.db import SessionLocal
    from app.models.system_log import SystemLog

    log_db = SessionLocal()
    try:
        log_db.add(SystemLog(level="INFO", category="access", action=action, actor=admin.username[:150],
                             subject=session.owner_username[:300], detail=detail[:500]))
        log_db.commit()
    except Exception:
        logger.exception(f"Quick scan {session.id}: the reading by {admin.username} could not be logged")
        try:
            log_db.rollback()
        except Exception:
            pass
        raise HTTPException(status_code=500, detail={"code": LOG_FAILED, "message": LOG_FAILED_MESSAGE}) from None
    finally:
        log_db.close()


def _write_opening(db: Session, admin: User, session) -> None:
    """The opening line (`quick_scan_opened_by_admin`), and the time it was written; nothing for one's own session."""
    if _own(admin, session):
        return
    count = db.query(QuickScanImage).filter(QuickScanImage.session_id == session.id).count()
    _log_or_refuse(admin, session, "quick_scan_opened_by_admin", f"{count} pictures")
    with _opened_lock:
        _opened[(admin.id, session.id)] = _monotonic()


def _ensure_opening(db: Session, admin: User, session) -> None:
    """Before any other read: the opening line, unless one was written for this administrator and session lately.

    "Lately" is OPENING_SECONDS on time.monotonic(), held in this
    process's memory.
    """
    if _own(admin, session):
        return
    with _opened_lock:
        at = _opened.get((admin.id, session.id))
    if at is not None and _monotonic() - at < OPENING_SECONDS:
        return
    _write_opening(db, admin, session)


allow_admin = RoleChecker(["admin"])


@router.get("/sessions")
def list_sessions(current_user: User = Depends(allow_admin), db: Session = Depends(get_db_dependency)):
    return qs.sessions_list(db)


@router.get("/sessions/{session_id}/admin")
def open_session(session_id: str, current_user: User = Depends(allow_admin),
                 db: Session = Depends(get_db_dependency)):
    """One session and its pictures; logged with who opened whose."""
    with _refusals():
        session = qs.any_session(db, session_id)
    _write_opening(db, current_user, session)
    summary = qs.session_summary(db, session)
    return {**summary, "owner_id": session.owner_id, "owner_username": session.owner_username}


def _image(db: Session, session_id: str, seq: int):
    with _refusals():
        session = qs.any_session(db, session_id)
    image = (db.query(QuickScanImage)
               .filter(QuickScanImage.session_id == session.id, QuickScanImage.seq == seq).first())
    if image is None:
        raise HTTPException(status_code=404, detail={"code": qs.NOT_FOUND, "message": qs.NOT_FOUND_MESSAGE})
    return session, image


@router.get("/sessions/{session_id}/admin/images/{seq}/thumbnail")
def get_thumbnail(session_id: str, seq: int, current_user: User = Depends(allow_admin),
                  db: Session = Depends(get_db_dependency)):
    session, image = _image(db, session_id, seq)
    _ensure_opening(db, current_user, session)
    return _file(session, image, thumbnail=True)


@router.get("/sessions/{session_id}/admin/images/{seq}/file")
def get_file(session_id: str, seq: int, current_user: User = Depends(allow_admin),
             db: Session = Depends(get_db_dependency)):
    session, image = _image(db, session_id, seq)
    _ensure_opening(db, current_user, session)
    if not _own(current_user, session):
        _log_or_refuse(current_user, session, "quick_scan_picture_opened_by_admin", f"picture {seq}")
    return _file(session, image)


@router.get("/sessions/{session_id}/admin/download")
def download(session_id: str, current_user: User = Depends(allow_admin),
             db: Session = Depends(get_db_dependency)):
    """The session's pictures as a ZIP, a copy for recovery: nothing on the session changes."""
    with _refusals():
        session = qs.any_session(db, session_id)
        count = db.query(QuickScanImage).filter(QuickScanImage.session_id == session.id).count()
        chunks = quick_scan_download.zip_stream(session, record=False)
    name = quick_scan_download.download_name(session)
    try:
        _ensure_opening(db, current_user, session)
        if not _own(current_user, session):
            _log_or_refuse(current_user, session, "quick_scan_downloaded_by_admin", f"{count} pictures")
    except HTTPException:
        chunks.close()
        raise
    return StreamingResponse(quick_scan_download.counted_stream(session_id, chunks), media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}"',
                                      "Cache-Control": "no-store"})


@router.delete("/sessions/{session_id}/admin")
def delete_session(session_id: str, current_user: User = Depends(allow_admin),
                   db: Session = Depends(get_db_dependency)):
    """The session's pictures are removed from the unit; logged with who deleted whose."""
    with _refusals():
        session = qs.any_session(db, session_id, lock=True)
        removed = quick_scan_removal.remove_session(db, session, "admin", current_user.username)
    return {"removed": removed}
