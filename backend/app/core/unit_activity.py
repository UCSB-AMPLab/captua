"""Work in progress on the unit that a restart, or a change of its storage credential, must not cut off.

Three kinds are counted, under one lock:

* CAMERA: every route in app/api/cameras.py that takes a picture or holds
  a camera for more than a moment holds `tracked` as a dependency, so the
  count is raised while each request runs and lowered when it ends,
  however it ends: POST /capture, /capture/dual, /test-capture/{i} (the
  test picture and the focus check), /focus/{i}, /focus-lock/{i},
  /settings/{i} (zoom moves), /calibrate, /calibrate/white-balance and
  /rescan, and PUT /dslr/{i}/settings. The live preview (GET /preview/{i})
  is not counted: the card polls it every few hundred milliseconds for as
  long as the preview is open, so counting it would keep pairing refused
  while anyone watches it, and a restart in the middle of one frame loses
  only that frame. Quick reads are not counted either.
* OFFSITE_JOB: a volume's free or restore (app.core.offsite_free), counted
  from the moment its job is reserved until its thread ends. Restore runs
  rclone with the unit's credential; free deletes local files after
  checking the remote copies, and is never interrupted.
* FILE_COPY: a quick scan's copy to a USB drive (app.core.usb_copy with
  app.core.quick_scan_usb.UsbSource), counted from the moment its job takes
  the unit's copy slot until its thread ends, the removal of the copied
  pictures included. A restart in the middle would leave the drive
  mounted and the pictures on the unit with a copy that was never
  verified. POST /system/power (restart and shut down) and a change of
  the camera kind refuse while it is counted (409 `usb_copy_running`). It
  drives no camera and is not camera work. A testing
  volume's copy is not counted (it never was): a restart cuts it, as
  app.core.usb_copy's header says.

**One mechanism.** Work in progress prevents a restart, and a pending
restart prevents new work:

* reserve_restart() succeeds only when nothing of any kind is counted,
  and marks a restart pending; while it is pending every new camera
  request, offsite job and quick scan USB copy is refused. The caller releases it
  (release_restart) when the restart does not happen; it also lapses after
  RESTART_RESERVATION_SECONDS, so a restart that never comes cannot refuse
  work for good.
* block_offsite_jobs() is set by pairing from the moment a payload is
  collected (app.core.fisqua_pairing_service.apply_link), so no offsite job
  starts while the credential may be replaced; it is lifted only when the
  attempt ends with nothing written. After a link it holds until the
  process restarts.

A refusal answers 503 with detail code `backend_restarting` and a
Retry-After, on the camera routes and the offsite job routes alike.

**A camera that does not answer (NEH-418).** A Canon body's native init
can fail to return; the request it runs in then never ends, and its
count would refuse every restart until the process exits. The camera
routes also depend on `camera_request`, which marks the request's context,
so a backend can tell that an init runs inside counted work. A backend
registers a probe (set_stuck_camera_work_probe) that answers how many
counted requests are inside an init that has not returned within its
limit (the gphoto2 backend: 0 or 1, since one body is opened at a time).
in_progress(CAMERA) and reserve_restart leave those out. Every other
counted request still refuses the restart: the probe counts only a request
that is itself stuck, and such a request cannot leave while its init has
not returned. When the init does return, the backend calls
resume_stuck_camera_work under this module's lock: the probe stops
counting it, and if a restart was reserved meanwhile the backend refuses
to hand the camera back, so no capture starts under a pending restart.

One backend process, as for the schedulers: nothing here is shared
between processes.

Version: 0.5.0
"""

import contextvars
import threading
import time
from contextlib import contextmanager
from typing import Callable, Iterator, Optional

CAMERA = "camera"
OFFSITE_JOB = "offsite_job"
FILE_COPY = "file_copy"
KINDS = (CAMERA, OFFSITE_JOB, FILE_COPY)

_lock = threading.Condition()
_counts = {kind: 0 for kind in KINDS}
_restart_until: Optional[float] = None
_offsite_blocked = False
_clock = time.monotonic
RESTART_RESERVATION_SECONDS = 120
RETRY_AFTER_SECONDS = 60
BACKEND_RESTARTING = "backend_restarting"
REFUSAL_MESSAGE = "Restarting Captua, which takes about a minute. Try again after that."
# True in the context of a counted camera request (camera_request).
_camera_request = contextvars.ContextVar("unit_activity_camera_request", default=False)
# Counted camera requests stuck in an init that has not returned; None: none can be.
_stuck_camera_work: Optional[Callable[[], int]] = None


class Refused(Exception):
    """New work is not admitted now: a restart is pending, or offsite jobs are blocked."""

    code = BACKEND_RESTARTING


def _pending_locked() -> bool:
    return _restart_until is not None and _clock() < _restart_until


def enter(kind: str, *, refuse: bool = True) -> None:
    """Count one piece of work. Refused (Refused) while a restart is pending, and for an offsite job while those are blocked."""
    with _lock:
        if refuse and (_pending_locked() or (kind == OFFSITE_JOB and _offsite_blocked)):
            raise Refused()
        _counts[kind] += 1


def leave(kind: str) -> None:
    with _lock:
        _counts[kind] -= 1
        _lock.notify_all()


@contextmanager
def tracking(kind: str = CAMERA) -> Iterator[None]:
    """Count work for the duration of the block, without refusal."""
    enter(kind, refuse=False)
    try:
        yield
    finally:
        leave(kind)


def tracked() -> Iterator[None]:
    """The camera routes' dependency: refused with 503 while a restart is pending, else counted for the request."""
    from fastapi import HTTPException

    try:
        enter(CAMERA)
    except Refused:
        raise HTTPException(status_code=503, detail={"code": BACKEND_RESTARTING, "message": REFUSAL_MESSAGE},
                            headers={"Retry-After": str(RETRY_AFTER_SECONDS)}) from None
    try:
        yield
    finally:
        leave(CAMERA)


async def camera_request() -> None:
    """The camera routes' second dependency: marks the request's context as counted camera work.

    An async dependency runs in the request's own task, so the mark reaches
    the route, which FastAPI runs in a worker thread with a copy of that
    context; `tracked`, a sync dependency, runs in a thread of its own and
    could not set it.
    """
    _camera_request.set(True)


def in_camera_request() -> bool:
    """True inside a request that camera_request marked."""
    return _camera_request.get()


def set_stuck_camera_work_probe(probe: Optional[Callable[[], int]]) -> None:
    """Register the backend's count of counted requests stuck in an init that has not returned."""
    global _stuck_camera_work
    with _lock:
        _stuck_camera_work = probe


def resume_stuck_camera_work(mark_returned: Callable[[], None]) -> bool:
    """Call mark_returned under the lock reservations are taken under; True if a restart is pending.

    A backend calls it when an init that ran in counted work returns, so
    that no reservation can be taken between the probe's last count of it
    and the check of whether one was.
    """
    with _lock:
        mark_returned()
        return _pending_locked()


def _count_locked(kind: str) -> int:
    count = _counts[kind]
    if kind == CAMERA and count > 0 and _stuck_camera_work is not None:
        count -= min(count, max(0, _stuck_camera_work()))
    return count


def in_progress(kind: Optional[str] = None) -> bool:
    """Is work of `kind` (any kind when None) counted? A counted request stuck in a hung camera init is not."""
    with _lock:
        return any(_count_locked(k) > 0 for k in ((kind,) if kind else KINDS))


def wait_idle(kind: str, timeout: float) -> bool:
    """Wait at most `timeout` seconds for no work of `kind`. True when none is counted."""
    with _lock:
        _lock.wait_for(lambda: _counts[kind] == 0, timeout=max(0.0, timeout))
        return _counts[kind] == 0


def reserve_restart() -> bool:
    """Mark a restart pending if no work is counted and none is pending. False otherwise, with nothing changed."""
    global _restart_until
    with _lock:
        if any(_count_locked(kind) for kind in KINDS) or _pending_locked():
            return False
        _restart_until = _clock() + RESTART_RESERVATION_SECONDS
        return True


@contextmanager
def no_restart_reserved() -> Iterator[None]:
    """Hold the lock reservations are taken under, for the block; Refused if a restart is reserved.

    Nothing can reserve a restart while the block runs, so a write made in
    it cannot land during a reserved restart. The lock is re-entrant: the
    block may call reserve_restart, release_restart and in_progress.
    Keep the block short; camera work waits on the same lock to start and end.
    """
    with _lock:
        if _pending_locked():
            raise Refused()
        yield


def release_restart() -> None:
    global _restart_until
    with _lock:
        _restart_until = None


def restart_pending() -> bool:
    with _lock:
        return _pending_locked()


def block_offsite_jobs() -> None:
    global _offsite_blocked
    with _lock:
        _offsite_blocked = True


def unblock_offsite_jobs() -> None:
    global _offsite_blocked
    with _lock:
        _offsite_blocked = False


def offsite_jobs_blocked() -> bool:
    with _lock:
        return _offsite_blocked


def _reset_for_tests() -> None:
    global _restart_until, _offsite_blocked
    with _lock:
        _restart_until = None
        _offsite_blocked = False
        for kind in KINDS:
            _counts[kind] = 0
        _lock.notify_all()
