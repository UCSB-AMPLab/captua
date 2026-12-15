"""
Errors shared by every camera backend.

A failure that the API layer has to recognise by class - rather than by
reading a message - cannot live in one backend's module, or the same
situation on another backend travels as a different class and is handled
differently. CaptureTimeoutError is the case that matters today: a stalled
capture becomes a 504 (app/api/cameras_preview.py:_is_capture_timeout), and a DSLR
that never delivers a file and a CHDK body that never delivers its bytes are
the same event to the operator. The preview route
(app/api/cameras_preview.py:get_camera_preview) answers 503 for PreviewFrameFailedError
and 404 for CameraNotConnectedError and every other RuntimeError.
CameraNotAnsweringError is answered 503 with the code camera_not_answering
by the preview, test-capture and page capture routes. LensNotSetError and
FocusCalibrationError carry the codes the page capture routes and the focus
calibration route answer beside their error (NEH-500).
CaptureFormatNotSetError carries the code the page capture routes and the
colour card shot answer for a capture whose stored format could not be set
(NEH-475).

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
    scan). `reason` says why: NOT_CHOSEN when the camera does not hold the
    required format and the body has no stored format the camera could be
    set back to (no identity, or no format stored and none the camera holds
    that Captua adopts); UNAVAILABLE when the camera's format could not be
    read or the camera refused the required one. Nothing was captured.
    app/api/quick_scan.py answers 409 with the code
    quick_scan_format_not_chosen or quick_scan_format_unavailable.
    """

    NOT_CHOSEN = "not_chosen"
    UNAVAILABLE = "unavailable"

    def __init__(self, message, reason=UNAVAILABLE):
        super().__init__(message)
        self.reason = reason


class CaptureFormatNotSetError(RuntimeError):
    """Captua could not put a camera in the capture format stored for its body; nothing was captured.

    Raised before the shutter for a capture with stored_format_required set
    (a page, a retake, a colour card shot). `code` is NOT_SET when the
    camera refused the stored format, BODY_UNKNOWN when the body answered a
    serial but its identity is ambiguous, so the format stored for it could
    not be read. The text names the camera only; `reason`, the technical cause, is
    for the log. The page capture routes answer it with its code and the
    camera's index beside the error, the colour card shot with a 409
    carrying the same.
    """

    NOT_SET = "capture_format_not_set"
    BODY_UNKNOWN = "capture_format_body_unknown"

    _TEXT = {
        NOT_SET: "Captua could not set camera {i} to its stored capture format",
        BODY_UNKNOWN: "Captua could not identify camera {i}, so its stored capture format could not be read",
    }

    def __init__(self, code, camera_index, reason):
        self.code = code
        self.camera_index = camera_index
        self.reason = reason
        super().__init__(self._TEXT[code].format(i=camera_index))


class PreviewFrameFailedError(RuntimeError):
    """A connected body with a live session did not deliver this preview frame.

    Raised only where the backend knows the body is there and only the frame
    failed, so the next poll may succeed.
    """


class LensNotSetError(RuntimeError):
    """Captua could not set a camera's lens before a capture or during a focus calibration.

    Raised when the lens control could not be read or written, or when a
    camera has a stored lens position and no lens control. Nothing was
    captured. The text names the camera only; `reason`, the technical
    cause, is for the log. The page capture routes and the calibration
    route answer it with the code focus_lens_not_set.
    """

    code = "focus_lens_not_set"

    def __init__(self, camera_index, reason):
        self.camera_index = camera_index
        self.reason = reason
        super().__init__(f"Captua could not set the focus of camera {camera_index}")


class FocusCalibrationError(RuntimeError):
    """A focus calibration that found no position to store; nothing was stored.

    `code` is NO_SHARP_POSITION when no lens position gave a distinctly
    sharper picture, NO_LENS_CONTROL for a camera without a lens control.
    The calibration route answers it with that code.
    """

    NO_SHARP_POSITION = "focus_no_sharp_position"
    NO_LENS_CONTROL = "focus_no_lens_control"

    _TEXT = {
        NO_SHARP_POSITION: "No lens position gave a distinctly sharper picture on camera {i}",
        NO_LENS_CONTROL: "Camera {i} has no lens control to calibrate",
    }

    def __init__(self, code, camera_index):
        self.code = code
        self.camera_index = camera_index
        super().__init__(self._TEXT[code].format(i=camera_index))


class CameraNotAnsweringError(RuntimeError):
    """A camera gives no answer the backend can act on.

    Raised in two cases. A camera's init has held the backend's init gate
    for too long and has not returned: raised to a caller that would
    otherwise wait on that init, for the other body's open, and for any
    request that waits for the camera the hung init holds. Or a body's
    init has failed with a transport error after the backend has used up
    the USB resets it allows for that body (gphoto2, NEH-499): raised to
    the open of that body. camera_index is the camera concerned, or None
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
