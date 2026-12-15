"""
This module deals with the exceptions the CHDK backend raises, and the two
helpers that describe a failure: _name_failure, which names an exception for
a log line, and _is_gone_from_the_bus, which tells a device that has left USB
from other pyusb errors. The API layer catches SideConflictError,
ZoomFailedError and FocusFailedError by these names.

Its tests are in backend/tests/unit (test_chdk_side.py, test_chdk_zoom.py,
test_chdk_focus.py, test_chdk_whole_captures.py); run them with pytest from
backend/.

Version: 0.5.0
"""

import errno



class CameraMovedError(RuntimeError):
    """The body that held this index when the operation started no longer does.

    A rescan or a side assignment moves bodies between indices, and an
    operation that resolved an index before waiting for a lock would
    otherwise run on whichever body holds that index now. Filing the left
    page as the right one is a silent data error, so this is raised instead.
    """


class SideConflictError(RuntimeError):
    """The parity asked for is already another connected body's.

    Its own class because the route answers it with a 409 rather than a 500:
    nothing has gone wrong, the operator has asked for something that would
    leave two bodies shooting the same pages.
    """


def _name_failure(exc):
    """Name a failure for a log line and an error message.

    A PTP response code says exactly what the camera refused, and is the
    thing the bench needs in the line itself. Anything else - a pyusb
    transport error, a decode, a timeout - has no code, so its class name
    stands in.
    """
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return f"PTP 0x{code:04x}"
    return type(exc).__name__


class _BodyGoneError(RuntimeError):
    """An operation failed because its body has left the bus.

    The body has already been dropped when this is raised. `identity` is the
    body's hardware id, or None when it had none, so the caller can tell
    whether the body now at the index is the same camera.
    """

    identity = None


class _IdentityChangedError(RuntimeError):
    """The body locked for a retry is not the one the retry was meant for."""


class IncompleteCaptureError(RuntimeError):
    """The camera delivered a picture that is not whole, and it was not saved.

    The message says what was wrong and names the port. The capture is not
    retried: the operator has to see that it failed and take it again.
    """


class _ScriptStillRunningError(TimeoutError):
    """A script was still running on the camera when the wait for it ran out.

    A TimeoutError, so a capture reports it as a capture timeout and every
    operation evicts the body as it does for any other timeout.
    """


class ZoomFailedError(RuntimeError):
    """The camera did not take a requested zoom step.

    Raised by set_zoom_step for a wire failure, a timeout, a camera that
    reports another step afterwards, and a camera that reported no zoom
    steps. Its own class because the route answers it with a 502, and a
    camera that is not connected with a 404.
    """


class _ZoomNotConfirmedError(ZoomFailedError):
    """The camera answered after set_zoom and reported another step.

    The conversation completed, so the body is in a known state and need not
    be dropped for this alone; the step it reports is recorded on the body.
    """


class FocusFailedError(RuntimeError):
    """The camera did not lock, or unlock, its focus.

    Raised by lock_focus for a wire failure, a timeout, and a camera that
    answers get_focus() with no positive integer after the lock script, and
    by unlock_focus for a wire failure or a timeout. Its own class because
    the routes answer it with a 502, and a camera that is not connected with
    a 404.
    """


def _is_gone_from_the_bus(exc):
    """True for a pyusb error whose errno is ENODEV: the device is not there."""
    return getattr(exc, "errno", None) == errno.ENODEV
