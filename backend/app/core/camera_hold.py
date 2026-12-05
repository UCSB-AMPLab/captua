"""The camera hold: one person at a time works with the unit's pair of cameras while someone quick scans.

A unit has one pair of cameras. A quick scan (app.core.quick_scan) and a
volume's camera work cannot share them: a capture, a colour card shot, a
focus or zoom move, a calibration or a rescan by one person would change
what the other is photographing. This module keeps them apart in both
directions.

**The hold.** Taking pictures holds the cameras; nothing else does. A
quick scan session holds them for its owner while all of these are true:

* it is open (`state = 'open'`), not finished (`finished_at IS NULL`), and
  has an owner (a session whose account was deleted holds nothing);
* its `hold_activity_at`, set when the session is started and when a
  capture passes this module's checks (`take`), is less than
  HOLD_IDLE_MINUTES old. Deleting a picture, downloading or reading them
  does not renew it; `last_activity_at` keeps its other uses;
* that time is not before this process started (`_started`) and not later
  than now.

While another person holds them:

* every route that drives a camera for a volume, or changes what the
  holder's next picture uses, refuses the caller with 409
  `quick_scan_holds_cameras`, carrying the holder's username and the time
  until which the session holds the cameras unless the holder takes
  another picture (`until`, UTC). These routes carry `volume_camera_work`
  as a dependency: every route of app.api.cameras counted as camera work
  (app.core.unit_activity), the three colour card POSTs of
  app.api.colour_card, DELETE /cameras/focus-lock/{i}, POST
  /cameras/side/{i}, PUT /cameras/roles (which body a quick scan reads as
  the left camera and which as the right), PUT /cameras/{i}/orientation,
  POST /cameras/calibrate/white-balance/manual and the writes of the
  camera settings rows (POST /cameras/, PUT and DELETE
  /cameras/settings/{id}). The dependency runs before the route's role
  check, its body and its handler, so the refusal comes before any camera
  is read and before a capture's chain of refusals. One exception: a
  volume capture whose client_capture_id already has a stored result is
  answered from it (`capture_replay`), since the page exists and a 409
  would lead the operator to capture it again;
* starting a quick scan session, or capturing in one, is refused the same
  way, since two quick scans cannot share the cameras either.

The holder's own work is never refused: the check compares accounts, so the
same person on the unit's screen and on a phone is one person, and an
operator who quick scans between pages decides for themself.

The holder gives up the hold with POST /quick-scan/session/finish
(`finish`); their pictures stay for collection, and with their next capture
they take the hold again. An administrator releases every hold with POST
/quick-scan/hold/release (`release`); the pictures stay too, and the
released person takes the hold again with their next picture.

Reads that drive no camera (the device list, the set-up, the capabilities,
the status routes) are not refused. Nor is the live preview, GET
/cameras/preview/{i}, by decision: the plan refuses the camera-busy routes,
and the preview is not one of them (app.core.unit_activity explains why);
the quick scan screen shows the holder's panes through it, and the other
person's preview keeps showing what the cameras see.

**The other way.** Camera work for a volume is noted only once the route
has admitted the request: its role check passed and its body validated,
that is, when its handler is entered (`CameraWorkRoute` wraps the handler
of every route that carries `volume_camera_work`). A request answered 403
or 422 notes nothing. The note is kept per account while the handler runs
and with the time it ended. Starting a quick scan session, or capturing in
one, is refused with 409 `cameras_in_use`, carrying that person's
username, while another person's camera work is running, however long it
runs, or ended in the last YIELD_MINUTES. The live preview is not counted:
watching is not working.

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

**A start of the backend ends every hold.** A hold taken before this
process started holds nothing, nor does one whose time is later than now.
After an unclean power cut the unit's clock can run up to an hour behind
the time a hold was taken; a hold read from the database alone would then
refuse an operator for that long, with nobody able to release it. The
holder's next picture takes the hold again in the ordinary way. The note
of camera work is kept in this process only and is empty after a start:
in the first YIELD_MINUTES after one, someone can start a quick scan
although another person did camera work just before. Captua does not
restart while camera work is in progress (app.core.unit_activity), so no
request is cut. One backend process, as for app.core.unit_activity:
nothing here is shared between processes.

The clock is `_now` (naive UTC, as the tables store), replaced in the
tests, as is `_started`.

Version: 0.5.0
"""

from __future__ import annotations

import contextvars
import functools
import inspect
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, HTTPException, Request
from fastapi.routing import APIRoute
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
# Who did camera work last, by account id: (username, when it began or ended, naive UTC).
_work: dict[int, tuple[str, datetime]] = {}
# Camera work running now, by account id: (username, how many requests).
_running: dict[int, tuple[str, int]] = {}
# The client_capture_id of the request, read by capture_replay; None for any other request.
_replay_id: contextvars.ContextVar = contextvars.ContextVar("camera_hold_replay_id", default=None)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# When this process started: a hold taken before it holds nothing.
_started: datetime = _now()


def _utc_iso(value: datetime) -> str:
    return value.replace(tzinfo=timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# The hold
# ---------------------------------------------------------------------------

def _holding(db: Session):
    """The sessions that hold the cameras now (see the module's header)."""
    now = _now()
    since = now - timedelta(minutes=HOLD_IDLE_MINUTES)
    return (db.query(QuickScanSession)
              .filter(QuickScanSession.state == "open", QuickScanSession.finished_at.is_(None),
                      QuickScanSession.owner_id.isnot(None),
                      QuickScanSession.hold_activity_at.isnot(None),
                      QuickScanSession.hold_activity_at > since,
                      QuickScanSession.hold_activity_at <= now,
                      QuickScanSession.hold_activity_at >= _started))


def holder(db: Session, user: Optional[User] = None) -> Optional[QuickScanSession]:
    """The session that holds the cameras for someone other than `user`, the latest to take a picture; None if none does."""
    query = _holding(db)
    if user is not None:
        query = query.filter(QuickScanSession.owner_id != user.id)
    return query.order_by(QuickScanSession.hold_activity_at.desc()).populate_existing().first()


def hold_until(session: QuickScanSession) -> datetime:
    """The time until which the session holds the cameras, unless its owner takes another picture."""
    return session.hold_activity_at + timedelta(minutes=HOLD_IDLE_MINUTES)


def holds(session: QuickScanSession) -> bool:
    """Whether this session holds the cameras now."""
    at = session.hold_activity_at
    if session.state != "open" or session.finished_at is not None or session.owner_id is None or at is None:
        return False
    now = _now()
    return _started <= at <= now and hold_until(session) > now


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
                    f"they finish, or once they have gone {HOLD_IDLE_MINUTES} minutes without taking a picture."),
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

def _counts(user) -> bool:
    return user is not None and getattr(user, "role", None) in CAMERA_ROLES


def begin_camera_work(user: User) -> None:
    """`user`'s camera work begins: counted as running, and noted now."""
    if not _counts(user):
        return
    with _lock:
        _, running = _running.get(user.id, (user.username, 0))
        _running[user.id] = (user.username, running + 1)
        _work[user.id] = (user.username, _now())


def end_camera_work(user: User) -> None:
    """`user`'s camera work ends: no longer running, and noted with the time it ended."""
    if not _counts(user):
        return
    with _lock:
        _, running = _running.get(user.id, (user.username, 1))
        if running <= 1:
            _running.pop(user.id, None)
        else:
            _running[user.id] = (user.username, running - 1)
        _work[user.id] = (user.username, _now())


def other_camera_work(user: User) -> Optional[str]:
    """The username of someone other than `user` whose camera work runs now, or ended in the last YIELD_MINUTES; else None."""
    since = _now() - timedelta(minutes=YIELD_MINUTES)
    with _lock:
        running = [name for uid, (name, _) in _running.items() if uid != user.id]
        if running:
            return running[0]
        recent = [(when, name) for uid, (name, when) in _work.items() if uid != user.id and when > since]
    return max(recent)[1] if recent else None


async def capture_replay(request: Request) -> None:
    """A volume capture's dependency, before the hold's: reads the client_capture_id of the body, if any.

    An async dependency runs in the request's own task, so what it sets
    reaches the sync dependencies after it (as unit_activity.camera_request
    does). The body FastAPI has already read is read again from its cache.
    """
    try:
        body = await request.json()
    except Exception:
        return
    cid = body.get("client_capture_id") if isinstance(body, dict) else None
    _replay_id.set(cid if isinstance(cid, str) else None)


def _stored_capture(db: Session, user: User) -> bool:
    """Whether the request is a capture whose client_capture_id has a stored result in the caller's space."""
    cid = _replay_id.get()
    if not cid:
        return False
    from app.core import capture_requests

    return capture_requests.find(db, cid, capture_requests.space_of(user)) is not None


def volume_camera_work(user: User = Depends(get_current_user), db: Session = Depends(get_db_dependency)) -> None:
    """The dependency of every route that drives a camera for a volume: refused during another person's hold.

    It runs before the route's role check, body and handler, so the refusal
    comes first. It notes nothing: CameraWorkRoute notes the work once the
    handler is entered. A capture with a stored result is not refused
    (capture_replay): the route answers it from what it stored.
    """
    if user.role not in CAMERA_ROLES:
        return
    if _stored_capture(db, user):
        return
    refuse_while_another_holds(db, user)


def _working(endpoint):
    """The handler, counted as `current_user`'s camera work from when it is entered until it returns or raises."""
    if "current_user" not in inspect.signature(endpoint).parameters:
        raise TypeError(f"{endpoint.__name__} carries the camera hold but takes no current_user")

    @functools.wraps(endpoint)
    def run(*args, **kwargs):
        user = kwargs.get("current_user")
        begin_camera_work(user)
        try:
            return endpoint(*args, **kwargs)
        finally:
            end_camera_work(user)

    run._camera_work = True
    return run


class CameraWorkRoute(APIRoute):
    """A route whose handler is counted as camera work when it carries `volume_camera_work`.

    The handler is wrapped (functools.wraps, so FastAPI reads its own
    signature), and only once: a router that includes this route builds it
    again with the wrapped handler.
    """

    def __init__(self, path: str, endpoint, **kwargs):
        dependencies = kwargs.get("dependencies") or []
        if (any(getattr(d, "dependency", None) is volume_camera_work for d in dependencies)
                and not getattr(endpoint, "_camera_work", False)):
            endpoint = _working(endpoint)
        super().__init__(path, endpoint, **kwargs)


# ---------------------------------------------------------------------------
# A quick scan
# ---------------------------------------------------------------------------

def refuse_a_quick_scan(db: Session, user: User) -> None:
    """Before a session starts or a capture: 409 while another person holds the cameras or did camera work lately.

    `quick_scan_holds_cameras` while another person's session holds them;
    otherwise `cameras_in_use`, with the username, while another person's
    camera work runs or ended in the last YIELD_MINUTES.
    """
    refuse_while_another_holds(db, user)
    other = other_camera_work(user)
    if other is not None:
        raise HTTPException(status_code=409, detail={
            "code": CAMERAS_IN_USE,
            "message": f"{other} is using the cameras. Try again in a few minutes.",
            "username": other,
        })


def take(db: Session, session: QuickScanSession) -> None:
    """A capture that passed its checks takes the hold: hold_activity_at is now, finished_at cleared; committed.

    The session is not expired here: a removal may have deleted its row
    meanwhile, and the reservation that follows answers that with 404
    (app.core.quick_scan.reserve_numbers); the capture's touch expires it
    once its pictures are stored.
    """
    session_id = session.id
    (db.query(QuickScanSession).filter(QuickScanSession.id == session_id)
       .update({QuickScanSession.hold_activity_at: _now(), QuickScanSession.finished_at: None},
               synchronize_session=False))
    db.commit()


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
        _running.clear()
