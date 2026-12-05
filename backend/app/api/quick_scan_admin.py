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
  once each time an administrator opens a session, and reads the
  thumbnails and pictures it lists without a log line each.
* GET /sessions/{session_id}/admin/images/{seq}/thumbnail and /file.
* DELETE /sessions/{session_id}/admin: removes the pictures; 409
  `quick_scan_capture_running` while a capture is in flight, 409
  `quick_scan_removing` while another removal runs. Logged as
  `quick_scan_deleted_by_admin`, the administrator as actor and the owner
  as subject.

Version: 0.5.0
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.auth import RoleChecker
from app.api.deps import get_db_dependency
from app.api.quick_scan import _file, _refusals
from app.core import quick_scan as qs
from app.core.audit import log_event
from app.models.quick_scan import QuickScanImage
from app.models.user import User

router = APIRouter()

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
    log_event(db, level="INFO", category="access", action="quick_scan_opened_by_admin",
              actor=current_user.username, subject=session.owner_username,
              detail=f"{summary['count']} pictures")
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
    return _file(session, image)


@router.delete("/sessions/{session_id}/admin")
def delete_session(session_id: str, current_user: User = Depends(allow_admin),
                   db: Session = Depends(get_db_dependency)):
    """The session's pictures are removed from the unit; logged with who deleted whose."""
    with _refusals():
        session = qs.any_session(db, session_id, lock=True)
        removed = qs.remove_session(db, session, "admin", current_user.username)
    return {"removed": removed}
