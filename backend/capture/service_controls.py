"""
This module holds the camera controls the capture service passes to the
backend: whether the lens reads AF (lens_reads_af), the Pi cameras' focus,
live controls and digital zoom (get_focus, set_focus, set_camera_controls,
apply_zoom), and CHDK's stepped optical zoom and focus lock (apply_zoom_step,
lock_focus, unlock_focus). The backend and the connection check are read
from capture.service.

Its tests are in backend/tests/unit (test_camera_settings_route.py,
test_capture_refusal_lens_af.py, test_chdk_focus.py); run them with pytest
from backend/.

Version: 0.5.0
"""

from typing import Optional

from . import service
from .service_log import subprocess_logger


def lens_reads_af(camera_index: int) -> Optional[bool]:
    """Whether the lens of *camera_index* reads AF now; None when that cannot be told.

    The backend's own reading (CameraBackend.lens_reads_af). None for a
    backend that cannot tell (CHDK, the Pi cameras), for a backend without
    the reading, for any answer that is not a bool, and when the backend or
    the reading fails: the capture routes then refuse nothing (NEH-335).
    """
    try:
        reading = getattr(service.get_backend(), "lens_reads_af", None)
        answer = reading(camera_index) if callable(reading) else None
    except Exception as exc:
        subprocess_logger.warning(f"Camera {camera_index}: the focus mode could not be read ({exc!r})")
        return None
    return answer if isinstance(answer, bool) else None


# ---------------------------------------------------------------------------
# Focus helpers
# ---------------------------------------------------------------------------

def get_focus(camera_index: int) -> float:
    """Return the current lens position (dioptres) for *camera_index*.

    Reads the value from the running Picamera2 instance's metadata if
    available, otherwise falls back to 0.0 (infinity).

    Raises RuntimeError if the active backend does not support focus control.
    """
    backend = service.get_backend()

    if not backend.get_capabilities().get("focus_control", False):
        raise RuntimeError(
            f"{backend.get_backend_name()} backend does not support focus control"
        )

    # picamera2 backend exposes the cached instance
    if hasattr(backend, "_cameras") and camera_index in backend._cameras:
        picam2 = backend._cameras[camera_index]
        try:
            meta = picam2.capture_metadata()
            # LensPosition is available when AF is in use (may be None otherwise)
            pos = meta.get("LensPosition")
            if pos is not None:
                return float(pos)
        except Exception:
            pass

    return 0.0


def set_focus(camera_index: int, lens_position: float) -> float:
    """Set the lens to *lens_position* dioptres on *camera_index*.

    Switches the camera to manual AF mode and applies the controls.
    Returns the applied lens_position.

    Raises RuntimeError if the camera is not connected or the backend does
    not support manual focus control.
    """
    if not service.is_camera_connected(camera_index):
        raise RuntimeError(f"Camera {camera_index} is not connected")

    backend = service.get_backend()

    if not backend.get_capabilities().get("focus_control", False):
        raise RuntimeError(
            f"{backend.get_backend_name()} backend does not support manual focus"
        )

    # Clamp to a reasonable range (0 = infinity, 10 = ~10 cm)
    pos = max(0.0, min(10.0, float(lens_position)))

    if hasattr(backend, "apply_controls"):
        backend.apply_controls(camera_index, {
            "AfMode": 0,        # 0 = Manual AF mode
            "LensPosition": pos,
        })
    else:
        raise RuntimeError("Current camera backend does not support manual focus")

    return pos


def set_camera_controls(camera_index: int, controls: dict) -> None:
    """Apply arbitrary picamera2 controls to *camera_index* live.

    *controls* should use picamera2 control names directly
    (e.g. ``{'AeEnable': False, 'ExposureTime': 125}``).

    Raises RuntimeError if the camera is not available or the backend does not
    support live control updates.
    """
    if not service.is_camera_connected(camera_index):
        raise RuntimeError(f"Camera {camera_index} is not connected")

    backend = service.get_backend()
    if not backend.get_capabilities().get("live_controls", False):
        raise RuntimeError(
            f"{backend.get_backend_name()} backend does not support live control updates"
        )

    backend.apply_controls(camera_index, controls)


def apply_zoom(camera_index: int, zoom_factor: float) -> None:
    """Apply ScalerCrop-based digital zoom to the camera preview stream.

    *zoom_factor* 1.0 restores the full sensor field of view.
    Values > 1.0 crop towards the centre of the sensor.

    Raises RuntimeError if the camera is unavailable or the backend does not
    support zoom (e.g. subprocess backend).
    """
    if not service.is_camera_connected(camera_index):
        raise RuntimeError(f"Camera {camera_index} is not connected")

    backend = service.get_backend()
    if not backend.get_capabilities().get("zoom", False):
        raise RuntimeError(
            f"{backend.get_backend_name()} backend does not support digital zoom"
        )

    backend.apply_zoom(camera_index, zoom_factor)


def apply_zoom_step(camera_index: int, step: int) -> int:
    """Move the optical zoom of *camera_index* to *step*, and store it.

    Only a backend that reports the "zoom_steps" capability (CHDK) has
    stepped optical zoom; it validates the step against the camera's own
    range, confirms it, and stores it per body.

    Returns the step the camera confirmed.

    Raises ValueError for a step outside the camera's range, and
    RuntimeError if the camera is unavailable, the backend has no stepped
    zoom, or the camera did not confirm the step.
    """
    if not service.is_camera_connected(camera_index):
        raise RuntimeError(f"Camera {camera_index} is not connected")

    backend = service.get_backend()
    if not backend.get_capabilities().get("zoom_steps", False):
        raise RuntimeError(
            f"{backend.get_backend_name()} backend does not support stepped optical zoom"
        )

    return backend.set_zoom_step(camera_index, step)


def _focus_lock_backend(camera_index: int):
    """The backend, once the camera is connected and the backend can lock focus."""
    if not service.is_camera_connected(camera_index):
        raise RuntimeError(f"Camera {camera_index} is not connected")

    backend = service.get_backend()
    if not backend.get_capabilities().get("focus_lock", False):
        raise RuntimeError(
            f"{backend.get_backend_name()} backend does not support focus lock"
        )
    return backend


def lock_focus(camera_index: int) -> int:
    """Autofocus *camera_index* once, lock the focus, and store the distance.

    Only a backend that reports the "focus_lock" capability (CHDK) can do
    this; it reads the distance back from the camera and stores it per body.

    Returns the distance in mm the camera reported.

    Raises RuntimeError if the camera is unavailable, the backend has no
    focus lock, or the camera did not confirm the lock.
    """
    return _focus_lock_backend(camera_index).lock_focus(camera_index)


def unlock_focus(camera_index: int) -> None:
    """Release the focus lock of *camera_index* and clear its stored distance.

    The camera then autofocuses on every picture. Raises as lock_focus does.
    """
    _focus_lock_backend(camera_index).unlock_focus(camera_index)
