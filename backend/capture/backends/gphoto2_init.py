"""Opening a gphoto2 body: init gate, init back-off, USB reset and camera locks.

The python-gphoto2 module is imported here, and every gphoto2 module reads it
from here. A native init runs under one gate for the whole process
(_InitGate, _INIT_LOCK); a hung init is reported as CameraNotAnsweringError
(see GPhoto2Backend in gphoto2_backend for the rules). A failed init is
backed off per body (_check_init_backoff, _record_init_failure), and a Canon
body whose init fails with a transport error is reset and tried again
(_init_with_reset, _reset_usb). Long waits are logged (_wait_log), and each
camera index has its own lock (_CameraLock). The log lines keep the logger
name capture.backends.gphoto2_backend.

Its tests are among backend/tests/unit/test_gphoto2_*.py; run them from
backend/ with `python -m pytest tests/unit/test_gphoto2_*.py -m "not camera"`.

Version: 0.5.0
"""

import contextlib
import contextvars
import fcntl
import functools
import logging
import os
import re
import threading
import time
from collections import deque
from pathlib import Path

from .base import in_preview_request
from .errors import CameraNotAnsweringError
from .gphoto2_ports import _USB_PORT_RE
from . import camera_log_lines, usb_topology, gphoto2_ports


try:
    import gphoto2 as gp
    _GP_AVAILABLE = True
except ImportError:
    gp = None  # type: ignore[assignment]
    _GP_AVAILABLE = False


# The clock the routine-scan interval is measured on; a module-level name so
# tests can drive it.
_monotonic = time.monotonic


class _HungInit(tuple):
    """(index, owner, counted) of a holder whose init has not returned."""

    def __new__(cls, index, owner, counted):
        return super().__new__(cls, (index, owner, counted))

    index = property(lambda self: self[0])
    owner = property(lambda self: self[1])
    counted = property(lambda self: self[2])


def _in_counted_camera_work():
    return _unit_activity is not None and _unit_activity.in_camera_request()


class _InitGate:
    """FIFO admission prevents an opener's retry overtaking queued bodies."""

    def __init__(self):
        self._condition = threading.Condition()
        self._waiters = deque()
        self._active = False
        self._holder = None
        # The holder's admission (_init_wait_clock), thread, camera index,
        # whether it runs in counted camera work, and whether its native
        # init has returned; see hung().
        self._since = None
        self._owner = None
        self._index = None
        self._counted = False
        self._returned = False

    def acquire(self, blocking=True, timeout=-1):
        return self._acquire(blocking, timeout, None)[0]

    def acquire_for_port(self, port, timeout):
        return self._acquire(True, timeout, (_OPEN_HOLDER_LABELS.get().get(port), port))

    def _acquire(self, blocking, timeout, port):
        if not blocking and timeout != -1:
            raise ValueError("a nonblocking acquire cannot have a timeout")
        deadline = None if timeout < 0 else _init_wait_clock() + timeout
        ticket = object()
        with self._condition:
            if not blocking and (self._active or self._waiters):
                return False, self._holder
            self._waiters.append(ticket)
            try:
                while self._active or self._waiters[0] is not ticket:
                    remaining = None if deadline is None else deadline - _init_wait_clock()
                    if remaining is not None and remaining <= 0:
                        self._waiters.remove(ticket)
                        self._condition.notify_all()
                        return False, self._holder
                    self._condition.wait(remaining)
                self._waiters.popleft()
                self._active = True
                self._holder = port
                self._since = _init_wait_clock()
                self._owner = threading.get_ident()
                self._index = _OPEN_INDEX.get()
                self._counted = _in_counted_camera_work()
                self._returned = False
                return True, None
            except BaseException:
                if ticket in self._waiters:
                    self._waiters.remove(ticket)
                self._condition.notify_all()
                raise

    def release(self):
        with self._condition:
            if not self._active:
                raise RuntimeError("release of an unlocked init gate")
            self._active = False
            self._holder = None
            self._since = self._owner = self._index = None
            self._counted = self._returned = False
            self._condition.notify_all()

    def hung(self):
        """The holder, when it has held the gate _INIT_HUNG_S and its init has not returned; else None."""
        with self._condition:
            if (not self._active or self._returned or self._since is None
                    or _init_wait_clock() - self._since < _INIT_HUNG_S):
                return None
            return _HungInit(self._index, self._owner, self._counted)

    def note_returned(self):
        """The holder's native init has returned: it is no longer hung."""
        with self._condition:
            if self._active and self._owner == threading.get_ident():
                self._returned = True

    def locked(self):
        with self._condition:
            return self._active

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc_info):
        self.release()


# Back-off metadata never waits for the gate; native init acquires no backend locks.
# A native init that never returns keeps the gate until process exit;
# unplugging releases it only if the native call then returns. After
# _INIT_HUNG_S the camera is reported as not answering (NEH-418).
_init_wait_clock = time.monotonic
_INIT_HUNG_S = 30.0
# How often a wait for a camera lock checks whether its holder is hung.
_HUNG_LOCK_CHECK_S = 1.0
_INIT_LOCK = _InitGate()


def _stuck_camera_work():
    """1 while a counted request's init has held the gate _INIT_HUNG_S without returning, else 0."""
    hung = _INIT_LOCK.hung()
    return 1 if hung is not None and hung.counted else 0


def _init_returned():
    """The native init in this thread has returned. True when it ran in counted work and a restart is now pending."""
    if _unit_activity is None or not _INIT_LOCK._counted:
        return False
    return _unit_activity.resume_stuck_camera_work(_INIT_LOCK.note_returned)


try:
    from app.core import unit_activity as _unit_activity
except ImportError:  # the capture package used without the app
    _unit_activity = None
else:
    _unit_activity.set_stuck_camera_work_probe(_stuck_camera_work)
_INIT_BACKOFF_LOCK = threading.Lock()
_init_backoff = {}
_INIT_BACKOFF_S = 20.0
_INIT_SLOW_S = 1.0
_RESET_LOCK = threading.Lock()
_WAIT_LOG = logging.getLogger("capture.backends.gphoto2_backend")
_OPEN_POLICY = contextvars.ContextVar("gphoto2_open_policy", default=(None, True))
_OPEN_LABELS = contextvars.ContextVar("gphoto2_open_labels", default={})
_OPEN_HOLDER_LABELS = contextvars.ContextVar("gphoto2_holder_labels", default={})
# The camera index an open is for, as the gate records its holder.
_OPEN_INDEX = contextvars.ContextVar("gphoto2_open_index", default=None)
_RESET_CALL = contextvars.ContextVar("gphoto2_reset_call", default=None)
_recent_resets = {}
_reset_attempts = {}
_RESET_LIMIT = 2
_INIT_LOCK_WAIT_S = 5.0
_WAIT_INFO_THRESHOLD_S = 0.250
_CAMERA_LOCK_INFO_THRESHOLD_S = 10.0
_RESET_INTERVAL_S = 20.0
_STARTUP_INFO_THRESHOLD_S = 1.0


_usb_open, _usb_read, _usb_close = os.open, os.read, os.close
_usb_ioctl = fcntl.ioctl
_usb_sleep = time.sleep


@contextlib.contextmanager
def _wait_log(port, reason):
    start = time.monotonic()
    outcome = "ok"
    details = {}
    try:
        yield details
    except BaseException as exc:
        outcome = "failed"
        details.setdefault("error", repr(str(exc)))
        raise
    finally:
        elapsed = time.monotonic() - start
        if reason == "startup events":
            report = (outcome == "failed" or details.get("files", 0) > 0
                      or elapsed > _STARTUP_INFO_THRESHOLD_S)
        elif reason == "camera lock":
            report = outcome == "failed" or elapsed > _CAMERA_LOCK_INFO_THRESHOLD_S
        elif reason == "camera init":
            report = outcome == "failed" or details.get("held_s", elapsed) > _INIT_SLOW_S
        elif (reason in {"session close", "capture download/save", "captured file delete"}
              or reason.startswith(("identification ", "capture events", "trigger"))):
            report = outcome == "failed"
        else:
            report = (reason.startswith("USB ") or reason == "busy capture events"
                      or elapsed >= _WAIT_INFO_THRESHOLD_S)
        deferred = details.pop("_defer", None)
        if report:
            emit = functools.partial(_WAIT_LOG.info,
                "[gphoto2] %s: wait reason=%s duration=%.3fs outcome=%s%s%s",
                _journal_camera(port), reason, elapsed, outcome,
                "".join(f" {key}={value}" for key, value in details.items()),
                f" ({port})" if str(port).startswith("usb:") else "",
            )
            if deferred is None:
                emit()
            else:
                deferred.append(emit)


class _CameraLock:
    """A per-index lock reports the time a caller waits for that camera.

    While it is held, the holding thread is bound to the index in log_lines,
    so the libgphoto2 lines that thread causes are kept for that camera.
    """

    def __init__(self, index, log_lines=None):
        self._lock = threading.Lock()
        self._index = index
        self._log_lines = log_lines
        # The thread that holds the lock, so a waiter can tell that it is
        # the init gate's hung holder (NEH-418).
        self._owner = None

    def acquire(self, blocking=True, timeout=-1):
        with _wait_log(f"camera {self._index}", "camera lock") as detail:
            acquired = self._acquire(blocking, timeout)
            detail["acquired"] = acquired
            if acquired:
                self._owner = threading.get_ident()
                if self._log_lines is not None:
                    self._log_lines.bind(self._index)
            return acquired

    def _acquire(self, blocking, timeout):
        """Wait in steps of _HUNG_LOCK_CHECK_S, raising CameraNotAnsweringError once the holder's init is hung."""
        if not blocking:
            return self._lock.acquire(False)
        deadline = None if timeout < 0 else _init_wait_clock() + timeout
        while True:
            hung = _INIT_LOCK.hung()
            if hung is not None and self._owner is not None and hung.owner == self._owner:
                raise CameraNotAnsweringError(self._index if hung.index is None else hung.index)
            step = _HUNG_LOCK_CHECK_S
            if deadline is not None:
                step = min(step, max(0.0, deadline - _init_wait_clock()))
            if self._lock.acquire(True, step):
                return True
            if deadline is not None and _init_wait_clock() >= deadline:
                return False

    def release(self):
        if self._log_lines is not None:
            self._log_lines.unbind(self._index)
        self._owner = None
        self._lock.release()

    def locked(self):
        return self._lock.locked()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc_info):
        self.release()


def _one_reset_call(method):
    @functools.wraps(method)
    def run(*args, **kwargs):
        if _RESET_CALL.get() is not None:
            return method(*args, **kwargs)
        token = _RESET_CALL.set(set())
        try:
            return method(*args, **kwargs)
        finally:
            _RESET_CALL.reset(token)
    return run


def _usb_attachment(port):
    """Socket, address, sysfs lifetime, vendor and product; None without sysfs."""
    name = usb_topology.from_gphoto2_port(port, sysfs_root=gphoto2_ports._SYSFS_USB_DEVICES)
    if name is None:
        return None
    base = Path(gphoto2_ports._SYSFS_USB_DEVICES) / name
    try:
        inode = base.stat().st_ino
        dev = int((base / "devnum").read_text())
        vendor = int((base / "idVendor").read_text(), 16)
        product = int((base / "idProduct").read_text(), 16)
        if base.stat().st_ino != inode or dev != int(port.rsplit(",", 1)[1]):
            return None
        return name, dev, inode, vendor, product
    except (OSError, ValueError):
        return None


def _port_at_socket(socket):
    base = Path(gphoto2_ports._SYSFS_USB_DEVICES) / socket
    try:
        bus = int((base / "busnum").read_text())
        dev = int((base / "devnum").read_text())
        return f"usb:{bus:03d},{dev:03d}"
    except (OSError, ValueError):
        return None


class _PortMoved(RuntimeError):
    def __init__(self, new_port, source_port=None):
        self.new_port = new_port
        label = _operator_camera(source_port or new_port)
        super().__init__(
            f"{label}: the camera reconnected. Wait and try again; "
            "if it repeats, switch the camera off and on."
        )


class _PortClaimedError(RuntimeError):
    """An in-flight claim prevents identification at this index."""

    def __init__(self, port, holder, label):
        self.port, self.holder = port, holder
        super().__init__(f"{label}: the camera is already in use. Wait and try again.")


class CaptureAttributionError(RuntimeError):
    """A startup object cannot safely become this capture's page."""


def _new_camera(model, port):
    abilities = gp.CameraAbilitiesList()
    # Bus-wide: these loads log about every driver and port, not this camera.
    with camera_log_lines.unattributed():
        abilities.load()
    cam = gp.Camera()
    try:
        cam.set_abilities(abilities[abilities.lookup_model(model)])
        ports = gp.PortInfoList()
        with camera_log_lines.unattributed():
            ports.load()
        cam.set_port_info(ports[ports.lookup_path(port)])
    except BaseException:
        # The traceback keeps this frame alive after the raise; the camera
        # is released here, inside unattributed(), so no later collection
        # destroys it under some other binding. The exception is not bound
        # to a name here, so the frame holds no reference back to it.
        with camera_log_lines.unattributed():
            cam = None
        raise
    return cam


def _operator_camera(port):
    return _OPEN_LABELS.get().get(port, "This camera")


def _journal_camera(port):
    if str(port).startswith("usb:"):
        return _operator_camera(port)
    return port


def _backoff_key(port, attachment):
    return attachment[0] if attachment is not None else port


def _prune_init_backoff(now):
    for key, (_, until, _) in list(_init_backoff.items()):
        if now >= until:
            del _init_backoff[key]


class _PreviewInitPaused(RuntimeError):
    """Human labels are rendered after the init gate has been released."""

    def __init__(self, label, remaining, error):
        super().__init__("Preview startup is paused")
        self.label, self.remaining, self.error = label, remaining, error

    def __str__(self):
        label = str(self.label) if self.label is not None else None
        return (
            f"{label or 'This camera'}: preview startup is paused for {self.remaining:.1f}s. "
            f"Wait and try again, or switch {label or 'this camera'} off and on."
        )


def _check_init_backoff(port, attachment):
    """Expiry or a changed USB attachment admits another native attempt."""
    now = _monotonic()
    key = _backoff_key(port, attachment)
    with _INIT_BACKOFF_LOCK:
        _prune_init_backoff(now)
        entry = _init_backoff.get(key)
        if entry is not None and entry[0] != attachment:
            del _init_backoff[key]
            entry = None
    if entry is not None:
        _, until, error = entry
        raise _PreviewInitPaused(_OPEN_LABELS.get().get(port), until - now, error)


def _record_init_failure(port, attachment, exc, held_s):
    if held_s <= _INIT_SLOW_S:
        return
    now = _monotonic()
    error = f"{type(exc).__name__}: {exc}"
    with _INIT_BACKOFF_LOCK:
        _prune_init_backoff(now)
        # Text retains the error without retaining its native session or traceback.
        _init_backoff[_backoff_key(port, attachment)] = (
            attachment, now + _INIT_BACKOFF_S, error
        )
    return True


def _clear_init_failure(port, attachment):
    key = _backoff_key(port, attachment)
    with _INIT_BACKOFF_LOCK:
        entry = _init_backoff.get(key)
        if entry is not None and entry[0] == attachment:
            del _init_backoff[key]


_TRANSPORT_INIT_ERRORS = (-1, -7, -10)


def _init_error_code(exc):
    """The libgphoto2 code of an init error, from its attribute or its "[-N]" text; None when it has neither."""
    code = getattr(exc, "code", None)
    if code is None:
        match = re.match(r"\s*\[(-\d+)\]", str(exc))
        code = int(match[1]) if match else None
    return code


def _resets_used_up(port):
    """True when the body on `port` sits in a USB socket that has had _RESET_LIMIT resets since a body there last opened."""
    attachment = _usb_attachment(port)
    if attachment is None:
        return False
    with _RESET_LOCK:
        return _reset_attempts.get(attachment[0], 0) >= _RESET_LIMIT


def _init_camera(model, port, expected, may_reset):
    """Open the body on `port`, resetting it at most as _init_with_reset allows.

    A transport init error (-1, -7 or -10) on a body that is still on
    `port` and whose socket's resets are used up (_resets_used_up) is
    raised as CameraNotAnsweringError for the open's index (_OPEN_INDEX):
    Captua does not reset that body again, and the operator switches it
    off and on. A successful init clears the socket's count.
    """
    try:
        return _init_with_reset(model, port, expected, may_reset)
    except gp.GPhoto2Error as exc:
        if _init_error_code(exc) not in _TRANSPORT_INIT_ERRORS or not _resets_used_up(port):
            raise
        raise CameraNotAnsweringError(_OPEN_INDEX.get()) from exc


def _init_with_reset(model, port, expected, may_reset):
    """One reset at most, bound to a descriptor opened before the failing init.

    The descriptor pins the kernel device across address reuse. Sysfs lifetime
    and socket checks reject a replacement before opening that descriptor.
    A reset follows only a transport init error, never a configuration error.
    """
    may_reset = may_reset and not in_preview_request()
    attachment = _usb_attachment(port)
    # Back-off throttles previews only; reset-capable opens follow the reset cooldown alone.
    if not may_reset:
        _check_init_backoff(port, attachment)
    fd = None
    if may_reset and expected is not None and expected[3] == 0x04a9:
        fd = _open_reset_descriptor(port, expected)
    try:
        try:
            cam = _init_once(model, port, attachment, may_reset=may_reset)
            if expected is not None:
                with _RESET_LOCK:
                    _reset_attempts.pop(expected[0], None)
            return cam
        except gp.GPhoto2Error as exc:
            code = _init_error_code(exc)
            # -7 I/O and -10 timeout are transport failures. A Canon body whose
            # bulk endpoint failed answers -1 (PTP General Error at open session)
            # until it is reset; -1 gets the same bounded reset as the others.
            if code not in _TRANSPORT_INIT_ERRORS:
                raise
            if fd is None:
                _WAIT_LOG.info(
                    "[gphoto2] %s: USB reset unavailable; no validated descriptor for init error %s",
                    port, code,
                )
                raise
            socket = expected[0]
            refused, exhausted = _claim_reset(socket)
            if refused:
                _WAIT_LOG.info(
                    "[gphoto2] %s: USB reset suppressed reason=%s; switch the camera off and on, then try again",
                    port, "two-attempt limit" if exhausted else "call/cooldown",
                )
                raise
            _WAIT_LOG.info("[gphoto2] %s: USB reset reason=init error %s socket=%s", port, code, socket)
            _reset_usb(port, fd, exc)
            return _init_after_reset(model, port, attachment, socket, exc)
    finally:
        if fd is not None:
            try:
                _usb_close(fd)
            except OSError as exc:
                _WAIT_LOG.warning("[gphoto2] %s: USB descriptor close failed: %s", port, exc)


def _open_reset_descriptor(port, expected):
    """A descriptor on the device node of the Canon body `expected` at `port`, or None.

    None when the port is not a USB address, the body there is not
    `expected`, its device descriptor does not name expected's vendor and
    product, or the open or read fails; a descriptor opened is closed again
    in each of those cases.
    """
    match = _USB_PORT_RE.fullmatch(port)
    if not (match and _usb_attachment(port) == expected):
        return None
    fd = None
    try:
        fd = _usb_open(f"/dev/bus/usb/{match[1]}/{match[2]}", os.O_RDWR)
        descriptor = _usb_read(fd, 18)
        valid = (len(descriptor) == 18
                 and int.from_bytes(descriptor[8:10], "little") == expected[3]
                 and int.from_bytes(descriptor[10:12], "little") == expected[4]
                 and _usb_attachment(port) == expected)
        if not valid:
            _usb_close(fd)
            fd = None
    except OSError:
        if fd is not None:
            _usb_close(fd)
        fd = None
    return fd


def _claim_reset(socket):
    """Count a reset of `socket` unless it is refused; (refused, exhausted).

    Refused when the socket's resets are used up (exhausted), it was reset
    within _RESET_INTERVAL_S, or this call (_RESET_CALL) has reset it.
    Only recent socket attempts remain in the rate table.
    """
    now = _monotonic()
    in_call = _RESET_CALL.get()
    with _RESET_LOCK:
        for key, at in list(_recent_resets.items()):
            if now - at >= _RESET_INTERVAL_S:
                del _recent_resets[key]
        exhausted = _reset_attempts.get(socket, 0) >= _RESET_LIMIT
        refused = (exhausted or socket in _recent_resets
                   or (in_call is not None and socket in in_call))
        if not refused:
            _recent_resets[socket] = now
            _reset_attempts[socket] = _reset_attempts.get(socket, 0) + 1
            if in_call is not None:
                in_call.add(socket)
    return refused, exhausted


def _reset_usb(port, fd, exc):
    """Reset the device on `fd` and wait for it to settle; raise `exc` from an OSError the reset raises."""
    try:
        with _wait_log(port, "USB reset ioctl"):
            _usb_ioctl(fd, 0x5514, 0)
    except OSError as reset_error:
        _WAIT_LOG.warning("[gphoto2] %s: USB reset refused: %s", port, reset_error)
        try:
            raise exc from reset_error
        finally:
            # This frame is on exc's traceback; holding exc here would keep
            # the error and every frame under it alive until a cyclic collection.
            del exc
    with _wait_log(port, "USB reset settle"):
        _usb_sleep(2.0)


def _init_after_reset(model, port, attachment, socket, exc):
    """The body at `socket` once reset: opened again at `port`, or _PortMoved naming its new address.

    The socket is looked at 17 times, half a second apart. The first time
    the body is at `port` it is opened once more; when that succeeds the
    socket's count is cleared and the camera returned. Raises the retry's
    init error, else `exc`, when the body neither opened nor moved.
    """
    retry_error = exc
    retried = False
    new_port = None
    with _wait_log(port, "USB socket reappearance"):
        for step in range(17):
            current = _port_at_socket(socket)
            if current and current != port:
                _WAIT_LOG.info("[gphoto2] %s: USB reset new address=%s socket=%s", port, current, socket)
                new_port = current
                break
            if current == port and not retried:
                retried = True
                try:
                    cam = _init_once(model, port, attachment, may_reset=True)
                except gp.GPhoto2Error as err:
                    retry_error = err
                else:
                    with _RESET_LOCK:
                        _reset_attempts.pop(socket, None)
                    _WAIT_LOG.info("[gphoto2] %s: USB reset recovered body", port)
                    return cam
            if step < 16:
                _usb_sleep(0.5)
    if new_port is not None:
        raise _PortMoved(new_port, port)
    raise retry_error


def _refuse_init_lock(port, holder, detail):
    """Raise the refusal of an init whose wait for the init lock timed out; `detail` is the wait's log detail.

    CameraNotAnsweringError for a holder whose init is hung; otherwise a
    RuntimeError naming the holder, or a generic one when it is unknown.
    """
    hung = _INIT_LOCK.hung()
    if hung is not None:
        detail["holder"] = "not answering"
        raise CameraNotAnsweringError(hung.index)
    if holder is None or holder[0] is None:
        raise RuntimeError("The cameras are busy starting. Wait and try again.")
    label, address = holder
    detail["holder"] = f"{label} ({address})"
    waiting = _OPEN_LABELS.get().get(port, "This camera")
    if waiting == "the other camera":
        waiting = "This camera"
    raise RuntimeError(
        f"{waiting} is waiting for {label} to finish starting. "
        f"Switch {label} off and on, then wait and try again; "
        "if it repeats, ask the administrator."
    )


def _take_init_lock(port, pending):
    """Take the init lock for `port`, or raise _refuse_init_lock's refusal; the wait's journal lines go to `pending`."""
    with _wait_log(port, "init lock") as detail:
        acquired, holder = _INIT_LOCK.acquire_for_port(port, _INIT_LOCK_WAIT_S)
        detail["acquired"] = acquired
        if not acquired:
            _refuse_init_lock(port, holder, detail)
        detail["_defer"] = pending


def _emit_deferred(pending):
    """Write the journal lines an init deferred until the init lock was released, in order."""
    for emit in pending:
        emit()


def _init_once(model, port, attachment, may_reset=False):
    if not may_reset:
        _check_init_backoff(port, attachment)
    pending = []
    _take_init_lock(port, pending)
    started = _monotonic()
    paused = False
    # The failure's text: holding the exception itself in this frame would
    # make a cycle (exception, traceback, frame) the garbage collector frees
    # later, under whatever binding its thread then has.
    failure = None
    cam = None
    initialized = handed_back = False
    try:
        # A queued preview observes a slow failure recorded by the preceding owner.
        if not may_reset:
            _check_init_backoff(port, attachment)
        try:
            with _wait_log(port, "camera init") as detail:
                detail["_defer"] = pending
                try:
                    cam = _new_camera(model, port)
                    cam.init()
                    initialized = True
                finally:
                    held_s = _monotonic() - started
                    detail["held_s"] = held_s
                    restart_pending = _init_returned()
                if restart_pending:
                    # Counted work whose init was left out of the count while
                    # it was hung; a restart reserved meanwhile wins.
                    raise RuntimeError(_unit_activity.REFUSAL_MESSAGE)
        except BaseException as exc:
            if not initialized:
                paused = _record_init_failure(port, attachment, exc, held_s)
                # Released here, inside unattributed(): the traceback keeps
                # this frame alive after the raise.
                with camera_log_lines.unattributed():
                    cam = None
            failure = str(exc)
            raise
        _clear_init_failure(port, attachment)
        handed_back = True
        return cam
    finally:
        _INIT_LOCK.release()
        # Diagnostic role reads and journal writes never hold the init gate.
        try:
            _emit_deferred(pending)
            if paused:
                _WAIT_LOG.info(
                    "[gphoto2] %s: preview init back-off held=%.3fs interval=%gs error=%r (%s)",
                    _journal_camera(port), held_s, _INIT_BACKOFF_S, failure, port,
                )
        except BaseException:
            handed_back = False
            raise
        finally:
            if initialized and not handed_back:
                with camera_log_lines.unattributed():
                    try:
                        cam.exit()
                    except BaseException:
                        pass
                    cam = None
