"""
This module holds the live preview of the capture service: the frame the
frontend polls for (capture_preview_frame), the fixed per-camera temp file it
is taken through and the per-camera lock on that file, and the flush of stale
preview files from /tmp (flush_preview_tmp). The backend and the connection
check are read from capture.service.

Its tests are in backend/tests/unit (test_dual_capture_and_preview_frame_pins.py,
test_preview_stream_config.py, test_gphoto2_preview_scope.py,
test_gphoto2_preview_retry.py, test_captua_names.py,
test_camera_not_answering_routes.py, test_camera_hold.py); run them with
pytest from backend/.

Version: 0.5.0
"""

from pathlib import Path
import threading

# Fixed temp-file paths for live preview frames (one per camera).
# Using stable names rather than mkstemp prevents unbounded accumulation when
# the process is killed before the finally-block cleanup runs.
_PREVIEW_TMP_DIR = Path("/tmp")
_PREVIEW_PREFIX = "captua_preview_c"
# The earlier name of these files. A unit updated from an earlier release can
# still have such files in /tmp, so the flush removes them too.
_OLD_PREVIEW_PREFIX = "dtk_preview_c"

# Per-camera locks so concurrent polling requests serialise writes to the
# shared fixed-path temp file.
_preview_locks: dict = {}
_preview_locks_mutex = threading.Lock()

def _get_preview_lock(camera_index: int) -> threading.Lock:
    """Return (creating if necessary) the per-camera lock for preview writes."""
    with _preview_locks_mutex:
        if camera_index not in _preview_locks:
            _preview_locks[camera_index] = threading.Lock()
        return _preview_locks[camera_index]

from . import service
from .camera import CameraConfig, IMG_SIZES
from .backends.base import preview_request
from .backends.errors import CameraNotConnectedError
from .backends import Picamera2Backend
from .service_log import subprocess_logger


def _small_preview_config(camera_index: int) -> CameraConfig:
    """The standalone capture a preview falls back to on a backend with
    neither a native preview nor a lores stream (rpicam subprocess)."""
    return CameraConfig(
        camera_index=camera_index,
        img_size=(1280, 720),
        autofocus_on_capture=False,  # Skip AF cycle for live preview
        timeout=0,                   # No AE stabilisation wait
        denoise_frames=0,            # No temporal denoise warmup
        quality=75,                  # Smaller payload for polling
        encoding="jpg",
        raw=False,
    )


def _preview_attempt_failed(backend, camera_index: int, attempt: int, exc: Exception) -> None:
    """Log a failed preview attempt and reset the backend's camera; raise on the second.

    Called while `exc` is being handled, so the RuntimeError raised for the
    second attempt is chained to it.
    """
    subprocess_logger.warning(
        f"Preview capture failed for camera {camera_index} "
        f"(attempt {attempt + 1}/2): {exc}"
    )
    # Evict the cached camera instance so the next attempt (or the
    # next polling cycle) gets a clean Picamera2 object.
    if hasattr(backend, "reset_camera"):
        backend.reset_camera(camera_index)
    if attempt == 1:
        raise RuntimeError(
            f"Preview capture failed for camera {camera_index}: {exc}"
        ) from exc


def _take_preview_frame(backend, camera_index: int, is_picamera2: bool, img_size: tuple,
                        tmp_path: Path, preview_config: CameraConfig) -> bytes:
    """Take a preview frame through tmp_path, twice at most; the caller holds the camera's lock.

    picamera2 saves the lores stream of the still's configuration at
    img_size; any other backend takes preview_config's small capture. The
    file at tmp_path is removed after every attempt.
    """
    for attempt in range(2):
        try:
            if is_picamera2:
                return backend.capture_preview(
                    camera_index, img_size=img_size, tmp_path=tmp_path
                )
            backend.capture_image(tmp_path, preview_config)
            data = tmp_path.read_bytes()
            return data
        except Exception as exc:
            _preview_attempt_failed(backend, camera_index, attempt, exc)
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass


@preview_request()
def capture_preview_frame(camera_index: int, resolution: str = "medium") -> bytes:
    """
    Capture a live preview frame and return JPEG bytes.

    Not saved to the project directory - intended for live preview polling
    from the frontend. Uses a stable per-camera temp path (rather than
    mkstemp) that is removed after each call, so at most one file per camera
    can ever be left in /tmp, and only if the process dies mid-call.

    On picamera2 the frame is the second ("lores") stream of the still's own
    configuration at ``resolution``: same sensor mode, same ScalerCrop, so the
    preview's field of view is the capture's and nothing is reconfigured
    between a poll and a capture of the same size. No autofocus cycle, no AE
    stabilisation wait, no denoise warmup, and JPEG quality 75 for a smaller
    polling payload.

    Args:
        camera_index: Camera index (0 or 1).
        resolution: Key into IMG_SIZES ("low", "medium", "high") naming the
            still whose configuration the preview rides on. Backends with
            their own native preview (gphoto2) pick their own size and ignore
            this.

    Returns:
        JPEG bytes of the preview frame.

    Raises:
        ValueError: If ``resolution`` is not a known IMG_SIZES key.
        CameraNotConnectedError: If the camera is not connected.
        RuntimeError: If capture fails; PreviewFrameFailedError when the
            backend reports a connected body whose frame failed.
    """
    img_size = IMG_SIZES.get(resolution)
    if img_size is None:
        raise ValueError(
            f"Unknown resolution '{resolution}'; expected one of {sorted(IMG_SIZES)}"
        )

    if not service.is_camera_connected(camera_index):
        raise CameraNotConnectedError(f"Camera {camera_index} is not connected")

    backend = service.get_backend()

    is_picamera2 = isinstance(backend, Picamera2Backend)

    # If the backend has a native preview implementation (e.g. gphoto2), use it
    # directly. Its signature takes no size, so it is called as the base class
    # declares it.
    if not is_picamera2:
        try:
            return backend.capture_preview(camera_index)
        except NotImplementedError:
            pass  # fall through to the generic capture_image path

    # Fixed per-camera path - overwrites the same file each poll cycle.
    # A per-camera lock serialises concurrent requests so two tabs never
    # race on the same path.
    tmp_path = _PREVIEW_TMP_DIR / f"{_PREVIEW_PREFIX}{camera_index}.jpg"
    lock = _get_preview_lock(camera_index)
    preview_config = _small_preview_config(camera_index)

    with lock:
        return _take_preview_frame(
            backend, camera_index, is_picamera2, img_size, tmp_path, preview_config)


def flush_preview_tmp() -> int:
    """
    Delete all stale preview temp files from /tmp.

    Useful when the server was previously killed without running cleanup,
    leaving behind captua_preview_c*.jpg or dtk_preview_c*.jpg files.  Safe
    to call at any time;
    files in active use are simply recreated on the next polling cycle.

    Returns:
        Number of files deleted.
    """
    count = 0
    stale = [
        f
        for prefix in (_PREVIEW_PREFIX, _OLD_PREVIEW_PREFIX)
        for f in _PREVIEW_TMP_DIR.glob(f"{prefix}*.jpg")
    ]
    for f in stale:
        try:
            f.unlink(missing_ok=True)
            subprocess_logger.info(f"Flushed stale preview temp file: {f}")
            count += 1
        except Exception as e:
            subprocess_logger.warning(f"Could not remove preview temp file {f}: {e}")
    return count
