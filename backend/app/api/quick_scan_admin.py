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
  owner reads it. Each call writes `quick_scan_opened_by_admin` to the
  system log, with who opened whose pictures: the Settings card calls it
  once each time an administrator opens a session.
* GET /sessions/{session_id}/admin/images/{seq}/thumbnail: no log line.
* GET /sessions/{session_id}/admin/images/{seq}/file: the full picture;
  each read writes `quick_scan_picture_opened_by_admin`, with who, whose
  and the picture's number.
* GET /sessions/{session_id}/admin/download: the session's pictures as a
  ZIP, streamed and built as the owner's (app.core.quick_scan.zip_stream),
  but a copy for recovery: downloaded_at is not set, the revision is not
  read, nothing is removed. Logged as `quick_scan_downloaded_by_admin`,
  with who, whose and how many pictures. Counted as a stream in progress
  (counted_stream), so the expiry run waits for it.

An administrator reading their own session through these routes writes no
log line: the log records one person's reading of another's pictures.
* DELETE /sessions/{session_id}/admin: removes the pictures; 409
  `quick_scan_capture_running` while a capture is in flight, 409
  `quick_scan_removing` while another removal runs. Logged as
  `quick_scan_deleted_by_admin`, the administrator as actor and the owner
  as subject.

Version: 0.5.0
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.auth import RoleChecker
from app.api.deps import get_db_dependency
from app.api.quick_scan import _file, _refusals
from app.core import quick_scan as qs
from app.core.audit import log_event
from app.models.quick_scan import QuickScanImage
from app.models.user import User

router = APIRouter()


def _log_reading(db: Session, admin: User, session, action: str, detail: str) -> None:
    """A reading of another person's pictures, written to the system log; nothing for the administrator's own.

    Written through a database session of its own: log_event commits, and a
    commit on the request's session would expire the rows a ZIP stream
    still reads after the request's session is closed.
    """
    from app.core.db import SessionLocal

    if session.owner_id is not None and session.owner_id == admin.id:
        return
    log_db = SessionLocal()
    try:
        log_event(log_db, level="INFO", category="access", action=action, actor=admin.username,
                  subject=session.owner_username, detail=detail)
    finally:
        log_db.close()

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
    summary = qs.session_summary(db, session)
    _log_reading(db, current_user, session, "quick_scan_opened_by_admin", f"{summary['count']} pictures")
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
    return _file(session, image, thumbnail=True)


@router.get("/sessions/{session_id}/admin/images/{seq}/file")
def get_file(session_id: str, seq: int, current_user: User = Depends(allow_admin),
             db: Session = Depends(get_db_dependency)):
    session, image = _image(db, session_id, seq)
    response = _file(session, image)
    _log_reading(db, current_user, session, "quick_scan_picture_opened_by_admin", f"picture {seq}")
    return response


@router.get("/sessions/{session_id}/admin/download")
def download(session_id: str, current_user: User = Depends(allow_admin),
             db: Session = Depends(get_db_dependency)):
    """The session's pictures as a ZIP, a copy for recovery: nothing on the session changes."""
    with _refusals():
        session = qs.any_session(db, session_id)
        count = db.query(QuickScanImage).filter(QuickScanImage.session_id == session.id).count()
        chunks = qs.zip_stream(session, record=False)
    name = qs.download_name(session)
    _log_reading(db, current_user, session, "quick_scan_downloaded_by_admin", f"{count} pictures")
    return StreamingResponse(qs.counted_stream(session_id, chunks), media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}"',
                                      "Cache-Control": "no-store"})


@router.delete("/sessions/{session_id}/admin")
def delete_session(session_id: str, current_user: User = Depends(allow_admin),
                   db: Session = Depends(get_db_dependency)):
    """The session's pictures are removed from the unit; logged with who deleted whose."""
    with _refusals():
        session = qs.any_session(db, session_id, lock=True)
        removed = qs.remove_session(db, session, "admin", current_user.username)
    return {"removed": removed}
