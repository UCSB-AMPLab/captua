"""
Errors shared by every camera backend.

A failure that the API layer has to recognise by class - rather than by
reading a message - cannot live in one backend's module, or the same
situation on another backend travels as a different class and is handled
differently. CaptureTimeoutError is the case that matters today: a stalled
capture becomes a 504 (app/api/cameras.py:_is_capture_timeout), and a DSLR
that never delivers a file and a CHDK body that never delivers its bytes are
the same event to the operator. The preview route
(app/api/cameras.py:get_camera_preview) answers 503 for PreviewFrameFailedError
and 404 for CameraNotConnectedError and every other RuntimeError.
CameraNotAnsweringError is answered 503 with the code camera_not_answering
by the preview and test-capture routes.

Backends may re-export from here for the sake of existing imports, but must
not define their own copy.

Version: 0.5.0
"""


class CaptureTimeoutError(RuntimeError):
    """No image arrived from the camera before the capture deadline."""


class CameraNotConnectedError(RuntimeError):
    """No body answers at this camera index, as of a look that completed."""


class CaptureFormatUnavailableError(RuntimeError):
    """A capture that must be taken in its configuration's format was refused before the shutter.

    Raised for a configuration with image_format_required set (a quick
    scan) when the backend could not read the camera's format or could not
    set the one required. Nothing was captured. app/api/quick_scan.py
    answers it 409 with the code quick_scan_format_unavailable.
    """


class CaptureFormatNotRestoredError(RuntimeError):
    """A capture refused before the shutter because its camera still holds the format of a quick scan.

    The camera's own format could not be written back after a capture that
    had to be JPEG, and has not been written back since, so a capture in
    another format would come out as JPEG. The message starts with the code
    `capture_format_not_restored: camera <index> `, which the capture screen
    matches in the `error` of a failed capture (capture-errors.ts); a dual
    capture's error carries it after the camera's prefix.
    """

    CODE = "capture_format_not_restored"

    def __init__(self, camera_index, held):
        self.camera_index = camera_index
        super().__init__(
            f"{self.CODE}: camera {camera_index} still holds JPEG from a quick scan picture: its "
            f"imageformat {held!r} could not be set back. Capture again; if this repeats, switch "
            "the camera off and on."
        )


class PreviewFrameFailedError(RuntimeError):
    """A connected body with a live session did not deliver this preview frame.

    Raised only where the backend knows the body is there and only the frame
    failed, so the next poll may succeed.
    """


class CameraNotAnsweringError(RuntimeError):
    """A camera's init has held the backend's init gate for too long and has not returned.

    Raised to a caller that would otherwise wait on that init: for the
    other body's open, and for any request that waits for the camera the
    hung init holds. camera_index is the camera whose init it is, or None
    when the backend does not know it. Nothing is restarted or abandoned:
    the operator switches the camera off and on, or restarts the unit.
    """

    def __init__(self, camera_index):
        self.camera_index = camera_index
        name = "This camera" if camera_index is None else f"Camera {camera_index}"
        super().__init__(
            f"{name} is not answering. Switch it off and on; "
            "if that does not help, restart the unit."
        )
