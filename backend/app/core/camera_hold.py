"""The camera hold: one person at a time works with the unit's pair of cameras while someone quick scans.

A unit has one pair of cameras. A quick scan (app.core.quick_scan) and a
volume's camera work cannot share them: a capture, a colour card shot, a
focus or zoom move, a calibration or a rescan by one person would change
what the other is photographing. This module keeps them apart in both
directions.

**The hold rests on a table in this process, timed on the monotonic
clock.** Taking pictures holds the cameras; nothing else does, not even
starting a session. The table (`_holds`) maps a session to its owner and
to the time, on `time.monotonic()`, of its last capture that passed the
checks that can refuse with no picture taken (the camera set-up, a camera
missing, the root changed): `take`, called in the capture route just
before the reservation. A person stopped by the camera set-up therefore
holds nothing, and the operator who comes to fix it is not refused. A
session holds the cameras for its owner while all of these are true:

* its entry is less than HOLD_IDLE_MINUTES old on the monotonic clock.
  Deleting a picture, downloading or reading them does not renew it;
* its row is open (`state = 'open'`), not finished (`finished_at IS
  NULL`), and still its owner's: a session whose account was deleted, or
  that a removal has taken, holds nothing;
* its owner can still take a quick scan picture: the account is active,
  and the capture route's role check admits it (may_take_pictures): a
  quick-scan-only account, or an administrator or operator whose quick
  scan switch is on. A person deactivated, made a reviewer, or whose
  switch an administrator turned off mid-scan holds nothing. The database
  confirms these; it holds no time of the hold. Each route that takes
  the right away (quick scan switched off, a role change to a role that
  cannot take pictures, deactivation, deletion of the account) takes the
  owner's entries out of the table after its commit (forget_owner), so a
  person switched off and on again before anyone asks for the cameras
  holds nothing until their next picture. A change made any other way is
  caught by the first reading that finds such a session on behalf of
  another person: it takes the entry out of the table (holder), with the
  same result.

Finishing, an administrator's release, and a removal of the session take
its entry out; a removal does so as it marks the session `removing`, so a
removal that stops part-way leaves the session holding nothing until its
next picture. The table is empty when the backend starts, so a hold lasts
at most HOLD_IDLE_MINUTES after the last picture within this process's
life, and the holder's next picture after a start takes it again. The wall
clock plays no part: a unit with no battery clock can boot up to an hour
behind and be stepped by NTP, and a step in either direction changes no
hold. `finished_at` stays in the database: it is what the screen shows
after Finish.

While another person holds them:

* every route that drives a camera for a volume, or changes what the
  holder's next picture uses, refuses the caller with 409
  `quick_scan_holds_cameras`, carrying the holder's username and the time
  until which the session holds the cameras unless the holder takes
  another picture (`until`, UTC: the monotonic remainder stated on the
  wall clock at the time of the answer). These routes carry `volume_camera_work`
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
username, while another person's camera work is running (for at most
RUNNING_LIMIT_MINUTES from its start, so a request that never returns does
not refuse quick scans until a restart), or ended in the last
YIELD_MINUTES. Both are timed on the same monotonic clock. A capture
answered from its stored result (`capture_replay`) is no camera work: it
is neither counted nor noted. The live preview is not counted: watching is
not working.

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
the two shots one after the other. A capture refused after `take` (its
numbers full, its folder refused, the reserve, the camera) leaves the hold
taken, since the person is at the cameras.

**Known and accepted.** No further verification of the hold is planned;
these are known and accepted: two quick scans whose captures pass their
checks at the same instant can both take the hold; a volume request that
runs longer than RUNNING_LIMIT_MINUTES no longer refuses a quick scan; an
administrator's release frees every hold, and the released person takes
the cameras back with their next picture; the set of held routes is
written by hand, as the set of counted camera routes is; an operator who
is refused has no action of their own, and the hold ends by itself at most
HOLD_IDLE_MINUTES after the holder's last picture.

**One process.** The note of camera work is kept in this process too and
is empty after a start: in the first YIELD_MINUTES after one, someone can
start a quick scan although another person did camera work just before.
Captua does not restart while camera work is in progress
(app.core.unit_activity), so no request is cut. One backend process, as
for app.core.unit_activity: nothing here is shared between processes.

The monotonic clock is `_monotonic`, and the wall clock (for finished_at
and a refusal's `until`) is `_now`; both are replaced in the tests.

Version: 0.5.0
"""

from __future__ import annotations

import contextvars
import functools
import inspect
import threading
import time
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
# Running camera work refuses a quick scan for at most this long: a request that never returns must not
# refuse quick scans until a restart.
RUNNING_LIMIT_MINUTES = 10

HOLDS_CAMERAS = "quick_scan_holds_cameras"
CAMERAS_IN_USE = "cameras_in_use"

# The roles whose camera work this module refuses; any other role is answered by the route's own check.
CAMERA_ROLES = ("admin", "operator", "testing")

# Every time below is a reading of this clock, in seconds. It is never stepped, so a change of the
# wall clock changes nothing here. Replaced in the tests.
_monotonic = time.monotonic

_lock = threading.Lock()
# The hold: session id -> (owner's account id, owner's username, when the session started or last took a picture).
_holds: dict[str, tuple[int, str, float]] = {}
# Who did camera work last, by account id: (username, when it began or ended).
_work: dict[int, tuple[str, float]] = {}
# Camera work running now, by account id: (username, when each running request began).
_running: dict[int, tuple[str, list[float]]] = {}
# The client_capture_id of the request, lower case, read by capture_replay; None for any other request.
_replay_id: contextvars.ContextVar = contextvars.ContextVar("camera_hold_replay_id", default=None)


def _now() -> datetime:
    """The wall clock, naive UTC; used only to write finished_at and to state `until` in a refusal."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _utc_iso(value: datetime) -> str:
    return value.replace(tzinfo=timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# The hold
# ---------------------------------------------------------------------------

def _remaining(session_id: str) -> Optional[float]:
    """Seconds the session still holds the cameras for, on the monotonic clock; None when it holds nothing."""
    with _lock:
        entry = _holds.get(session_id)
    if entry is None:
        return None
    left = HOLD_IDLE_MINUTES * 60 - (_monotonic() - entry[2])
    return left if left > 0 else None


def may_take_pictures():
    """The SQL form of the capture route's role check: whether an account may take a quick scan picture.

    The rule is app.api.quick_scan.allow_quick_scan, a RoleChecker
    (app.api.auth.RoleChecker.admits) on POST
    /quick-scan/sessions/{session_id}/capture: a quick-scan-only account
    (its role is the capability, its switch is never read), or an account
    whose role is in the check's roles (administrator, operator) with its
    quick scan switch on. An administrator needs the switch as an operator
    does. The roles and the switch are read from that check, not copied;
    tests/unit/test_camera_hold.py compares this expression with the check
    for every role and both values of the switch, and fails if they differ.
    """
    from sqlalchemy import and_, or_, true

    from app.api.quick_scan import allow_quick_scan
    from app.core.space_routes import QUICK_SCAN_ROLE

    switch = User.quick_scan.is_(True) if allow_quick_scan.needs_quick_scan else true()
    return or_(User.role == QUICK_SCAN_ROLE, and_(User.role.in_(allow_quick_scan.allowed_roles), switch))


def _confirmed(db: Session, session_id: str, owner_id: int) -> Optional[QuickScanSession]:
    """The session's row while it is open, not finished, still its owner's, and its owner can still quick scan.

    The owner's account is active and may take a quick scan picture now
    (may_take_pictures): a person deactivated, made a reviewer, or whose
    quick scan an administrator switched off mid-scan holds nothing. None
    otherwise.
    """
    return (db.query(QuickScanSession)
              .join(User, User.id == QuickScanSession.owner_id)
              .filter(QuickScanSession.id == session_id, QuickScanSession.state == "open",
                      QuickScanSession.finished_at.is_(None), QuickScanSession.owner_id == owner_id,
                      User.is_active.is_(True), may_take_pictures())
              .populate_existing().first())


def holder(db: Session, user: Optional[User] = None) -> Optional[QuickScanSession]:
    """The session that holds the cameras for someone other than `user`, the latest to take a picture; None if none does.

    The table decides the timing; the database only confirms that the
    session is still open, unfinished and its owner's, and that the owner
    can still take a quick scan picture (_confirmed).
    """
    now = _monotonic()
    with _lock:
        live = sorted(((at, sid, owner) for sid, (owner, _, at) in _holds.items()
                       if now - at < HOLD_IDLE_MINUTES * 60 and (user is None or owner != user.id)),
                      reverse=True)
    for at, sid, owner in live:
        session = _confirmed(db, sid, owner)
        if session is not None:
            return session
        # Found without its right to hold: the entry goes, unless a picture
        # was taken since it was read. A hold that came back when the owner
        # was switched on again could meet the hold of a person who started
        # a quick scan in between, and each would be refused by the other's.
        with _lock:
            entry = _holds.get(sid)
            if entry is not None and entry[0] == owner and entry[2] == at:
                del _holds[sid]
    return None


def holds(session: QuickScanSession) -> bool:
    """Whether this session holds the cameras now, as far as the table and the session's own row tell."""
    with _lock:
        entry = _holds.get(session.id)
    return (entry is not None and _remaining(session.id) is not None and session.state == "open"
            and session.finished_at is None and session.owner_id is not None and session.owner_id == entry[0])


def hold_summary(session: QuickScanSession) -> dict:
    """`finished_at`: what the screen shows after Finish. No screen reads how long the hold lasts."""
    return {"finished_at": session.finished_at.isoformat() if session.finished_at is not None else None}


def _held_refusal(session: QuickScanSession) -> HTTPException:
    # `until` is the monotonic remainder stated on the wall clock at the time of the answer.
    left = _remaining(session.id) or 0
    until = _now() + timedelta(seconds=left)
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


def begin_camera_work(user: User) -> Optional[float]:
    """`user`'s camera work begins: counted as running, and noted now. The token end_camera_work takes back."""
    if not _counts(user):
        return None
    began = _monotonic()
    with _lock:
        _, running = _running.get(user.id, (user.username, []))
        _running[user.id] = (user.username, running + [began])
        _work[user.id] = (user.username, began)
    return began


def end_camera_work(user: User, began: Optional[float]) -> None:
    """`user`'s camera work that began at `began` ends: no longer running, and noted with the time it ended."""
    if began is None or not _counts(user):
        return
    with _lock:
        name, running = _running.get(user.id, (user.username, []))
        running = list(running)
        if began in running:
            running.remove(began)
        if running:
            _running[user.id] = (name, running)
        else:
            _running.pop(user.id, None)
        _work[user.id] = (user.username, _monotonic())


def other_camera_work(user: User) -> Optional[str]:
    """The username of someone other than `user` whose camera work runs (begun in the last RUNNING_LIMIT_MINUTES)
    or ended in the last YIELD_MINUTES; else None."""
    now = _monotonic()
    with _lock:
        running = [name for uid, (name, began) in _running.items()
                   if uid != user.id and any(now - b < RUNNING_LIMIT_MINUTES * 60 for b in began)]
        if running:
            return running[0]
        recent = [(when, name) for uid, (name, when) in _work.items()
                  if uid != user.id and now - when < YIELD_MINUTES * 60]
    return max(recent)[1] if recent else None


async def capture_replay(request: Request) -> None:
    """A volume capture's dependency, before the hold's: reads the client_capture_id of the body, if any.

    The id is put in lower case, as the capture's model does, so the stored
    row is found whatever case the client sends. An async dependency runs in
    the request's own task, so what it sets reaches the sync dependencies and
    the handler after it (as unit_activity.camera_request does). The body
    FastAPI has already read is read again from its cache.
    """
    try:
        body = await request.json()
    except Exception:
        return
    cid = body.get("client_capture_id") if isinstance(body, dict) else None
    _replay_id.set(cid.lower() if isinstance(cid, str) else None)


def _stored_capture(db: Optional[Session], user: User) -> bool:
    """Whether the request is a capture whose client_capture_id has a stored result in the caller's space."""
    cid = _replay_id.get()
    if not cid or db is None or user is None:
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
    """The handler, counted as `current_user`'s camera work from when it is entered until it returns or raises.

    A replay of a stored capture is answered from what was stored and uses
    no camera: it is neither counted nor noted.
    """
    if inspect.iscoroutinefunction(inspect.unwrap(endpoint)) or inspect.iscoroutinefunction(endpoint):
        raise TypeError(f"{endpoint.__name__} carries the camera hold, so it must be a plain function: the count "
                        f"of running camera work would be raised and lowered before a coroutine's body runs")
    if "current_user" not in inspect.signature(endpoint).parameters:
        raise TypeError(f"{endpoint.__name__} carries the camera hold but takes no current_user")

    @functools.wraps(endpoint)
    def run(*args, **kwargs):
        user = kwargs.get("current_user")
        if _stored_capture(kwargs.get("db"), user):
            return endpoint(*args, **kwargs)
        began = begin_camera_work(user)
        try:
            return endpoint(*args, **kwargs)
        finally:
            end_camera_work(user, began)

    run._camera_work = True
    return run


class CameraWorkRoute(APIRoute):
    """A route whose handler is counted as camera work when it carries `volume_camera_work`.

    The handler is wrapped (functools.wraps, so FastAPI reads its own
    signature), and only once: a router that includes this route builds it
    again with the wrapped handler. A coroutine handler is refused when the
    route is registered.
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
    camera work runs (for at most RUNNING_LIMIT_MINUTES) or ended in the last
    YIELD_MINUTES.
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
    """A capture that passed its checks takes the hold: the table holds it from now. Starting a session does not.

    A finished session is unfinished first (committed). The session is not
    expired here: a removal may have deleted its row meanwhile, and the
    reservation that follows answers that with 404
    (app.core.quick_scan.reserve_numbers); the capture's touch expires it
    once its pictures are stored.
    """
    session_id, owner_id, owner = session.id, session.owner_id, session.owner_username
    if session.finished_at is not None:
        (db.query(QuickScanSession).filter(QuickScanSession.id == session_id)
           .update({QuickScanSession.finished_at: None}, synchronize_session=False))
        db.commit()
    if owner_id is None:
        return
    with _lock:
        _holds[session_id] = (owner_id, owner, _monotonic())


def forget(session_id: str) -> None:
    """The session no longer holds the cameras: it was finished, released or removed."""
    with _lock:
        _holds.pop(session_id, None)


def forget_owner(user_id: int) -> None:
    """No session of this account holds the cameras any longer: the account lost the right to take a picture.

    Called after their commit by the routes that take that right away
    (app.api.auth): quick scan switched off, a role that cannot take
    pictures, deactivation, deletion of the account.
    """
    with _lock:
        for sid in [sid for sid, (owner, _, _) in _holds.items() if owner == user_id]:
            del _holds[sid]


def finish(db: Session, session: QuickScanSession) -> None:
    """The owner finished taking pictures: the session no longer holds the cameras; the pictures stay for collection."""
    forget(session.id)
    (db.query(QuickScanSession).filter(QuickScanSession.id == session.id)
       .update({QuickScanSession.finished_at: _now()}, synchronize_session=False))
    db.commit()
    db.expire(session)


def release(db: Session, actor: str) -> list[str]:
    """An administrator releases every hold; logged per holder as `quick_scan_hold_released`. The usernames released.

    Each session that held the cameras is marked finished, as Finish does,
    and every entry of the table is removed.
    """
    now = _monotonic()
    with _lock:
        entries = list(_holds.items())
        _holds.clear()
    held = [session for sid, (owner, _, at) in entries if now - at < HOLD_IDLE_MINUTES * 60
            for session in [_confirmed(db, sid, owner)] if session is not None]
    finished = _now()
    for session in held:
        session.finished_at = finished
    db.commit()
    released = [session.owner_username for session in held]
    for name in released:
        log_event(db, level="INFO", category="capture", action="quick_scan_hold_released", actor=actor,
                  subject=name)
    return released


def _reset_for_tests() -> None:
    with _lock:
        _holds.clear()
        _work.clear()
        _running.clear()
