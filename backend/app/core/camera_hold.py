"""The camera hold: one person at a time works with the unit's pair of cameras while someone quick scans.

A unit has one pair of cameras. A quick scan (app.core.quick_scan) and a
volume's camera work cannot share them: a capture, a colour card shot, a
focus or zoom move, a calibration or a rescan by one person would change
what the other is photographing. This module keeps them apart in both
directions.

**The hold.** A quick scan session holds the cameras for its owner while it
is open (`state = 'open'`), not finished (`finished_at IS NULL`), and its
last activity (its start, a capture or a deletion) is less than
HOLD_IDLE_MINUTES old. While another person holds them:

* every route that drives a camera for a volume refuses the caller with 409
  `quick_scan_holds_cameras`, carrying the holder's username and the time
  until which the session holds the cameras unless the holder works again
  (`until`, UTC). These routes
  carry `volume_camera_work` as a dependency: every route of
  app.api.cameras counted as camera work (app.core.unit_activity), the
  three colour card POSTs of app.api.colour_card, the two camera writes
  that are not counted, DELETE /cameras/focus-lock/{i} and POST
  /cameras/side/{i}, and PUT /cameras/roles, which changes which body a
  quick scan reads as the left camera and which as the right;
* starting a quick scan session, or capturing in one, is refused the same
  way, since two quick scans cannot share the cameras either.

The holder's own work is never refused: the check compares accounts, so the
same person on the unit's screen and on a phone is one person, and an
operator who quick scans between pages decides for themself.

The holder gives up the hold with POST /quick-scan/session/finish
(`finish`); their pictures stay for collection, and with their next capture
they take the hold again. An administrator releases anyone's hold with POST
/quick-scan/hold/release (`release`); the pictures stay too.

Reads that drive no camera (the device list, the set-up, the capabilities,
the status routes) are not refused. Nor is the live preview, GET
/cameras/preview/{i}, by decision: the plan refuses the camera-busy routes,
and the preview is not one of them (app.core.unit_activity explains why);
the quick scan screen shows the holder's panes through it, and the other
person's preview keeps showing what the cameras see.

**The other way.** `volume_camera_work` also notes, in memory, who did
camera work and when (`note_camera_work`). Starting a quick scan session,
or capturing in one, is refused with 409 `cameras_in_use`, carrying that
person's username, while someone else did camera work in the last
YIELD_MINUTES. The live preview is not counted: watching is not working.

**Who is refused.** The roles that can do camera work: administrators,
operators and the testing account (whose routes app.api.space.enforce_space
has already admitted). A reviewer is left to the route's own role check,
so it is answered 403 there and is never told who holds the cameras. A
quick-scan-only account (role `quick_scan`) holds the cameras as any quick
scanner does, and finishes; it reaches no volume camera route, so this
module never has its camera work to refuse. The testing account never
holds the cameras: the quick scan routes do not admit it.

**Not atomic, by decision.** The hold is checked when a request starts; it
is not a lock. A volume request that passed the check a moment before
someone started a quick scan runs to its end, so one request can overlap
the first quick scan picture. The backends' per-camera locks still take
the two shots one after the other.

**A restart.** The hold is read from the database on every check, so it
holds across a restart of the backend, with the same end. The record of
recent camera work is held in this process only and is empty after a
restart: in the first YIELD_MINUTES after one, someone can start a quick
scan although another person did camera work just before. This is
acceptable because Captua does not restart while camera work is in progress
(app.core.unit_activity), and a restart takes about a minute, so no capture
is cut; and the other person's next camera request is then refused by the
new hold with the holder's name, so each of them is told about the other
rather than both working the cameras at once. One backend
process, as for app.core.unit_activity: nothing here is shared between
processes.

The clock is `_now` (naive UTC, as the tables store), replaced in the tests.

Version: 0.5.0
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.auth import get_current_user
from app.api.deps import get_db_dependency
from app.core.audit import log_event
from app.models.quick_scan import QuickScanSession
from app.models.user import User

HOLD_IDLE_MINUTES = 10
YIELD_MINUTES = 5

HOLDS_CAMERAS = "quick_scan_holds_cameras"
CAMERAS_IN_USE = "cameras_in_use"

# The roles whose camera work this module refuses; any other role is answered by the route's own check.
CAMERA_ROLES = ("admin", "operator", "testing")

_lock = threading.Lock()
# Who did camera work last, by account id: (username, when, naive UTC).
_work: dict[int, tuple[str, datetime]] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _utc_iso(value: datetime) -> str:
    return value.replace(tzinfo=timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# The hold
# ---------------------------------------------------------------------------

def _holding(db: Session):
    """The sessions that hold the cameras now: open, not finished, active in the last HOLD_IDLE_MINUTES."""
    since = _now() - timedelta(minutes=HOLD_IDLE_MINUTES)
    return (db.query(QuickScanSession)
              .filter(QuickScanSession.state == "open", QuickScanSession.finished_at.is_(None),
                      QuickScanSession.last_activity_at > since))


def holder(db: Session, user: Optional[User] = None) -> Optional[QuickScanSession]:
    """The session that holds the cameras for someone other than `user`, the most recently active; None if none does."""
    query = _holding(db)
    if user is not None:
        query = query.filter((QuickScanSession.owner_id.is_(None)) | (QuickScanSession.owner_id != user.id))
    return query.order_by(QuickScanSession.last_activity_at.desc()).populate_existing().first()


def hold_until(session: QuickScanSession) -> datetime:
    """The time until which the session holds the cameras, unless its owner works again."""
    return session.last_activity_at + timedelta(minutes=HOLD_IDLE_MINUTES)


def holds(session: QuickScanSession) -> bool:
    """Whether this session holds the cameras now."""
    return (session.state == "open" and session.finished_at is None
            and hold_until(session) > _now())


def hold_summary(session: QuickScanSession) -> dict:
    """`finished_at`, and `hold_until` (UTC) while the session holds the cameras, else null."""
    return {
        "finished_at": session.finished_at.isoformat() if session.finished_at is not None else None,
        "hold_until": _utc_iso(hold_until(session)) if holds(session) else None,
    }


def _held_refusal(session: QuickScanSession) -> HTTPException:
    until = hold_until(session)
    return HTTPException(status_code=409, detail={
        "code": HOLDS_CAMERAS,
        "message": (f"{session.owner_username} is using the cameras for a quick scan. You can capture when "
                    f"they finish, or after {HOLD_IDLE_MINUTES} minutes without a picture from them."),
        "username": session.owner_username,
        "until": _utc_iso(until),
    })


def refuse_while_another_holds(db: Session, user: User) -> None:
    """409 `quick_scan_holds_cameras` while a session of someone other than `user` holds the cameras."""
    held = holder(db, user)
    if held is not None:
        raise _held_refusal(held)


# ---------------------------------------------------------------------------
# Camera work for a volume
# ---------------------------------------------------------------------------

def note_camera_work(user: User) -> None:
    """Note that `user` is doing camera work now."""
    with _lock:
        _work[user.id] = (user.username, _now())


def other_camera_work(user: User) -> Optional[str]:
    """The username of someone other than `user` who did camera work in the last YIELD_MINUTES, the latest; else None."""
    since = _now() - timedelta(minutes=YIELD_MINUTES)
    with _lock:
        recent = [(when, name) for uid, (name, when) in _work.items() if uid != user.id and when > since]
    return max(recent)[1] if recent else None


def volume_camera_work(user: User = Depends(get_current_user), db: Session = Depends(get_db_dependency)) -> None:
    """The dependency of every route that drives a camera for a volume: refused during another person's hold, else noted.

    FastAPI resolves the caller and the database session once per request,
    so this shares them with the route's own role check and handler.
    """
    if user.role not in CAMERA_ROLES:
        return
    refuse_while_another_holds(db, user)
    note_camera_work(user)


# ---------------------------------------------------------------------------
# A quick scan
# ---------------------------------------------------------------------------

def refuse_a_quick_scan(db: Session, user: User) -> None:
    """Before a session starts or a capture: 409 while another person holds the cameras or did camera work lately.

    `quick_scan_holds_cameras` while another person's session holds them;
    otherwise `cameras_in_use`, with the username, while another person did
    camera work in the last YIELD_MINUTES.
    """
    refuse_while_another_holds(db, user)
    other = other_camera_work(user)
    if other is not None:
        raise HTTPException(status_code=409, detail={
            "code": CAMERAS_IN_USE,
            "message": f"{other} is capturing a volume. Try again in a few minutes.",
            "username": other,
        })


def take(db: Session, session: QuickScanSession) -> None:
    """A capture in a finished session takes the hold again: finished_at is cleared and committed."""
    if session.finished_at is None:
        return
    (db.query(QuickScanSession).filter(QuickScanSession.id == session.id)
       .update({QuickScanSession.finished_at: None}, synchronize_session=False))
    db.commit()
    db.expire(session)


def finish(db: Session, session: QuickScanSession) -> None:
    """The owner finished taking pictures: the session no longer holds the cameras; the pictures stay for collection."""
    (db.query(QuickScanSession).filter(QuickScanSession.id == session.id)
       .update({QuickScanSession.finished_at: _now()}, synchronize_session=False))
    db.commit()
    db.expire(session)


def release(db: Session, actor: str) -> list[str]:
    """An administrator releases every hold; logged per holder as `quick_scan_hold_released`. The usernames released."""
    held = _holding(db).populate_existing().all()
    now = _now()
    for session in held:
        session.finished_at = now
    db.commit()
    released = [session.owner_username for session in held]
    for name in released:
        log_event(db, level="INFO", category="capture", action="quick_scan_hold_released", actor=actor,
                  subject=name)
    return released


def _reset_for_tests() -> None:
    with _lock:
        _work.clear()
