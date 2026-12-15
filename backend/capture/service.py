"""
The capture service: the camera backend this unit is configured for, and the
captures taken through it.

This module holds the choice and construction of the backend
(_BACKEND_CONSTRUCTORS, assert_camera_backend_configured, driver_for,
get_backend and the process-wide _backend under _backend_lock,
shutdown_backend), the connection check (is_camera_connected), the camera's
model, and the captures: a page from one camera (capture_image,
single_capture_image), a pair from two in parallel (dual_capture_image), a
colour card shot, a quick scan, and the dashboard's test capture
(test_capture_bytes). The rest of the service is in sibling modules:

  service_log       the capture_service log and picamera2's routed into it
  service_files     file names, the paths a backend reports, the EXIF
                    rotation, and the capture with the body's rotation
  service_preview   the live preview frame and the flush of its temp files
  service_controls  lens AF reading, focus, live controls, zoom, focus lock

Its tests are in backend/tests/unit (test_backend_selection_guard.py,
test_dual_capture_and_preview_frame_pins.py, test_quick_scan.py and others
that import capture.service); run them with pytest from backend/.

Version: 0.5.0
"""

import sys
from pathlib import Path
import time
import threading
import tempfile
import shutil
import concurrent.futures
import contextvars
from typing import Optional

backend_dir = Path(__file__).parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from .camera import CameraConfig
from .backends.base import CaptureResult
from .backends.errors import (
    CameraNotAnsweringError, CaptureFormatNotSetError, CaptureFormatUnavailableError,
    LensNotSetError,
)
from .manifestHandler import generate_manifest_record, append_manifest_record
from .backends import (
    CameraBackend,
    ChdkBackend,
    GPhoto2Backend,
    Picamera2Backend,
    RpicamBackend,
)
from .project_manager import capture_manifest_root, ensure_volume_dirs, image_output_dir, projects_root
from .service_log import subprocess_logger
from .service_files import (
    _capture_paths, _capture_with_body_rotation, _image_of, _rotate_capture_files, image_filename,
)

from app.core.config import settings
from app.core.capture_naming import capture_filename_index, capture_name_taken, files_carrying  # noqa: F401 (re-exported)
from app.core.paths import is_raw_suffix, preview_sidecar_of

class UnknownCameraBackend(RuntimeError):
    """CAMERA_BACKEND names a backend this build cannot serve."""


# The backends this build has, and the ONE place the list exists. Both the
# dispatch and the startup assertion read this mapping, so a backend cannot be
# added to one list and forgotten in a conditional elsewhere.
_BACKEND_CONSTRUCTORS = {
    "picamera2": Picamera2Backend,
    "subprocess": RpicamBackend,
    "gphoto2": GPhoto2Backend,
    "chdk": ChdkBackend,
}
KNOWN_CAMERA_BACKENDS = tuple(sorted(_BACKEND_CONSTRUCTORS))


def canonical_backend_name(value: str) -> str:
    """The one definition of how a CAMERA_BACKEND value is read.

    What is shared here is the RULE, not the source. If the startup assertion
    tolerated surrounding whitespace while camera_registry.py did a bare
    `.lower()`, `" gphoto2 "` would pass startup and then select the
    picamera2 path, so a DSLR rig would detect no cameras -- a worse failure
    than the one the tolerance prevents.

    It deliberately does NOT read `settings` itself. There are two live
    settings objects in a test run: conftest.py's set_camera_backend fixture
    calls importlib.reload(app.core.config), which rebinds that module's
    `settings` while every module holding `from app.core.config import
    settings` keeps the one it imported. Existing tests patch both --
    test_chdk_wiring.py patches this module's, the registry's tests patch
    config's -- so a function that picked one of them would silently move
    which object a caller consults. Each site reads its own object, and they
    agree because they normalise the same way.
    """
    if value is None:
        return ""
    return value.strip().lower()


def assert_camera_backend_configured() -> str:
    """Return the configured backend's canonical name, or refuse.

    There is no fallback. Defaulting to another backend (RpicamBackend, say)
    gives a backend that is neither the one configured nor the one intended.
    On a DSLR rig that yields no cameras and presents as a hardware fault, on
    the machine furthest from help, so a typo in one line of .env would be
    indistinguishable from a dead camera (NEH-268).

    Called from the application's lifespan, after camera_kind.apply_at_startup
    has set an unknown explicit value aside (NEH-405), as well as from the
    dispatch below.
    The dispatch alone is not enough: the backend is constructed lazily on the
    first capture, so a check that lived only here would let the service start,
    answer /health, and fail at the moment someone tried to photograph
    something.
    """
    if settings.CAMERA_BACKEND is None:
        # Unset and not yet resolved: the backend is being built without the
        # lifespan (a hardware test, a script). The same order of choice is
        # applied here, and writes the kind to this `settings`.
        from app.core import camera_kind

        camera_kind.apply_at_startup()
    configured = canonical_backend_name(settings.CAMERA_BACKEND)
    if configured not in _BACKEND_CONSTRUCTORS:
        # The RAW value, from THE SAME object the check above read. A freshly
        # imported `settings` can be the other live instance, whose value
        # would name a backend nobody configured.
        raise UnknownCameraBackend(
            f"CAMERA_BACKEND is set to {settings.CAMERA_BACKEND!r}, which is not "
            f"a backend this build has. Valid values: "
            f"{', '.join(KNOWN_CAMERA_BACKENDS)}. Correct it in .env. No other "
            f"backend is built in its place, because a fallback to another "
            f"backend presents as a dead camera."
        )
    return configured


def driver_for(value) -> str:
    """The driver a CAMERA_BACKEND value is served by: its canonical name, except for picamera2.

    Pi cameras are driven by picamera2 where it can be imported, and by
    rpicam-still ("subprocess") where it cannot and rpicam-still is present
    (Trixie, NEH-455). The kind stays picamera2; camera_kind.pi_camera_driver
    is the one place that decides. With neither, it is picamera2, whose
    driver fails as before, saying that picamera2 cannot be imported. Reads
    no settings, so each caller passes the value from its own object
    (canonical_backend_name explains why).
    """
    configured = canonical_backend_name(value)
    if configured == "picamera2":
        from app.core import camera_kind

        return camera_kind.pi_camera_driver() or configured
    return configured


def get_camera_backend() -> CameraBackend:
    """
    Get the configured camera backend instance.
    
    Returns:
        CameraBackend: The active camera backend implementation.
    """
    return _BACKEND_CONSTRUCTORS[driver_for(assert_camera_backend_configured())](subprocess_logger)

# Global backend instance (lazy initialization)
_backend: Optional[CameraBackend] = None
_backend_lock = threading.Lock()

def get_backend() -> CameraBackend:
    """Get or initialize the global camera backend.

    The lock covers the whole check-and-construct so two first callers on the
    thread pool cannot each build their own instance. Stays lazy: nothing is
    constructed until the first call, and a failed construction leaves the
    global unset so the next call retries.
    """
    global _backend
    with _backend_lock:
        if _backend is None:
            _backend = get_camera_backend()
            subprocess_logger.info(f"Initialized camera backend: {_backend.get_backend_name()}")
            # Only a driver that was built is remembered as the kind last
            # used, the fallback of a later start (app.core.camera_kind).
            try:
                from app.core import camera_kind

                camera_kind.driver_built(settings.CAMERA_BACKEND)
            except Exception as exc:
                subprocess_logger.warning(f"The camera kind in use could not be remembered ({exc!r})")
        return _backend


def backend_if_built() -> Optional[CameraBackend]:
    """The process-wide backend when one has been built; never builds one."""
    return _backend


def shutdown_backend() -> None:
    """Close the camera backend, if one was ever built.

    The DSLR and CHDK backends hold their bodies for the life of the process:
    a PTP claim per camera, opened on first use and kept. cleanup() is what
    waits for whatever is running on them and releases them, so it has to be
    called when the application stops - see app/main.py's lifespan, which is
    the only caller in production.

    Never builds a backend: opening the cameras in order to close them would
    be absurd, and on a machine with none attached it would fail the
    shutdown. Never raises either - a backend that cannot be closed cleanly
    is logged and let go, because the process is leaving anyway and a
    shutdown that fails is worse than a session the kernel reclaims.

    The global is cleared, so a process that keeps running after this (a test,
    or a backend switch) builds a fresh one on the next call rather than
    handing out the closed one - but only once the close has finished. The
    lock is held across the cleanup for that reason: a camera is not free
    until the close that releases it returns, and clearing the global first
    would let a request arriving in that window build a backend that claimed
    the same bodies while the old one was still closing them. So get_backend
    waits here, which is the cost of never handing out a camera twice.
    """
    global _backend
    with _backend_lock:
        backend = _backend
        if backend is None:
            return
        try:
            backend.cleanup()
            subprocess_logger.info(
                f"Closed camera backend: {backend.get_backend_name()}"
            )
        except Exception as exc:
            subprocess_logger.warning(
                f"Error while closing the camera backend: {exc!r}"
            )
        finally:
            _backend = None


def is_camera_connected(camera_index: int = 0) -> bool:
    """
    Check if the camera is connected, through the configured backend.
    
    Args:
        camera_index (int): The index of the camera to check (default is 0).
    Returns:
        bool: True if the camera is connected, False otherwise.
    """
    backend = get_backend()
    return backend.is_camera_connected(camera_index)


def camera_model(camera_index: int) -> Optional[str]:
    """The model of the camera at this index, for CameraSettings, or None.

    Asks the backend the capture just used and never constructs one: with no
    backend there is no camera to name. Never raises - a lookup that fails is
    logged and is None, so recording the model cannot fail a capture.
    """
    from .backends.base import normalise_camera_model

    backend = _backend
    if backend is None:
        return None
    try:
        return normalise_camera_model(backend.camera_model(camera_index))
    except Exception as exc:
        subprocess_logger.warning(
            f"Could not read the model of camera {camera_index}: {exc!r}"
        )
        return None


def capture_image(
        project_name: str,
        camera_config: CameraConfig,
        output_filename: Optional[str] = None,
        check_camera: bool = True,
        include_resolution: bool = False,
        capture_output: bool = False,
        volume_name: Optional[str] = None,
        stem: Optional[str] = None,
        root: Optional[Path] = None) -> CaptureResult:
    """
    Capture an image with the configured camera backend.
    
    Args:
        project_name (str): The name of the project to save the image in.
        camera_config (CameraConfig): Camera configuration object with all capture settings.
        output_filename (str): The name of the output image file (image_filename). Required.
        check_camera (bool): Whether to check camera availability before capture (default is True).
        include_resolution (bool): Unused; the caller puts any resolution in output_filename.
        capture_output (bool): Capture stderr/stdout for debugging (default is False for performance).
        volume_name (str): The volume's name, for a volume without a stem (name-based layout).
        stem (str): The volume's file name stem; the image goes to `<stem>/captures/`.
        root (Path): The projects root, read once by the caller for the whole
            capture; read here when not given.
    Returns:
        CaptureResult: (path, metadata). path is the captured file's path, or a
        tuple of paths for a multi-format capture; metadata is None when the
        backend reports none.
    """
    
    if check_camera and not is_camera_connected(camera_config.camera_index):
        raise RuntimeError(f"Camera {camera_config.camera_index} is not connected.")
    
    if root is None:
        root = projects_root()
    if stem:
        # All four, so the RAW backend finds `previews/` for the sidecar.
        ensure_volume_dirs(stem, root)
    project_path = image_output_dir(project_name, volume_name, stem, root)
    project_path.mkdir(parents=True, exist_ok=True)
    
    if not output_filename:
        raise ValueError("capture_image needs output_filename; there is no timestamp fallback")

    output_path = Path(project_path, output_filename)

    # Never overwrite a master or its sidecar. The caller takes a capture
    # number no file carries (capture_name_taken), so this refuses only a
    # name that was taken after that check, under any suffix, since the
    # backend may change the suffix (gphoto2 writes `.cr2`).
    if capture_name_taken(project_path, output_path.stem):
        raise FileExistsError(f"A file named {output_path.stem} already exists in {project_path}")

    backend = get_backend()
    if getattr(camera_config, "rotation_from_body", False) is True:
        result = _capture_with_body_rotation(backend, output_path, camera_config, capture_output)
    else:
        result = backend.capture_image(output_path, camera_config, capture_output)
    
    # Every backend returns (path_or_paths, metadata) (CaptureResult); a bare
    # path is still taken as a path with no metadata. path_or_paths can be:
    #   - single path string for JPEG/PNG only
    #   - tuple (jpeg_path, raw_path) for multi-format (picamera2 with raw)
    if isinstance(result, tuple) and len(result) == 2:
        actual_path, metadata = result
    else:
        actual_path, metadata = result, None

    # Apply clockwise rotation if requested (e.g. for portrait manuscripts)
    _rotate_capture_files(_capture_paths(actual_path), getattr(camera_config, "rotate_deg", 0))

    return actual_path, metadata
    

def single_capture_image(
        project_name: str,
        camera_config: CameraConfig,
        check_camera: bool = True,
        include_resolution: bool = False,
        volume_name: Optional[str] = None,
        stem: Optional[str] = None,
        filename_index: Optional[str] = None,
        root: Optional[Path] = None) -> tuple:
    """
    Capture an image from a single camera.
    
    Args:
        project_name (str): The name of the project to save the image in.
        camera_config (CameraConfig): Configuration for the camera.
        check_camera (bool): Whether to check camera availability before capture.
        include_resolution (bool): Append the resolution to the file name.
        filename_index (str): The event's `<stem>-img_<nnnn>` (capture_filename_index).
            Required; the image is named `<filename_index>_c<camera index>.<ext>`.
        root (Path): The projects root, read once by the caller; read here when not given.
    Returns:
        tuple: (output_path, capture_id, pair_id) - path to image and manifest IDs.
            output_path is one path: for a multi-format capture, the JPEG,
            whose raw sidecar raw_sidecar_of names. pair_id is None: a single
            capture has no pair.
    """
    if not filename_index:
        raise ValueError("single_capture_image needs a filename_index; there is no timestamp fallback")

    if check_camera and not is_camera_connected(camera_config.camera_index):
        raise RuntimeError(f"Camera {camera_config.camera_index} is not connected.")
    
    start_time = time.time()

    # Read once: the image and its manifest record go under the same root
    # even if an admin activates another drive while the shutter is open.
    if root is None:
        root = projects_root()

    output_path, metadata = capture_image(
        project_name=project_name,
        camera_config=camera_config,
        output_filename=image_filename(
            camera_index=camera_config.camera_index,
            index=filename_index,
            img_size=camera_config.img_size if include_resolution else None,
            image_encoding=camera_config.encoding,
        ),
        check_camera=False,  # Already checked
        include_resolution=include_resolution,
        volume_name=volume_name,
        stem=stem,
        root=root
    )
    
    elapsed_time = time.time() - start_time

    # The volume's own manifest for a volume with a stem, the project's otherwise
    project_root = capture_manifest_root(project_name, stem, root)

    record = generate_manifest_record(
        project_name=project_name,
        img_paths=[output_path],
        cam_configs=[camera_config],
        times=[elapsed_time],
        metadata_by_index={camera_config.camera_index: metadata} if metadata else None,
        project_root=project_root
    )
    append_manifest_record(project_root, record)
    
    subprocess_logger.info(
        f"Single capture: cam{camera_config.camera_index}={elapsed_time:.3f}s, capture_id={record.capture_id}"
    )
    
    return _image_of(output_path), record.capture_id, record.pair_id


def colour_card_capture(camera_config: CameraConfig, output_path: Path) -> tuple:
    """Photograph a colour card with one camera into `output_path`, in a volume's calibration folder.

    Through the configured backend, as a page is (capture_image), so the
    backend's own lock on the camera is taken. The rotation is that of the
    body that takes the shot, decided under that lock
    (_capture_with_body_rotation), and is recorded on camera_config and on
    every JPEG as for a page. No manifest line is written here: the caller
    names the files and writes the shot's line (app.core.colour_card).

    Returns (paths, metadata): every file the backend wrote, the master
    first, and the backend's capture metadata or None.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # The rotation of the body that takes the shot (_capture_with_body_rotation).
    result = _capture_with_body_rotation(get_backend(), output_path, camera_config, False)
    if isinstance(result, tuple) and len(result) == 2:
        actual_path, metadata = result
    else:
        actual_path, metadata = result, None
    paths = _capture_paths(actual_path)
    _rotate_capture_files(paths, getattr(camera_config, "rotate_deg", 0))
    return paths, metadata


class QuickScanCaptureFailed(RuntimeError):
    """A quick scan capture in which a camera failed; `failed` holds the positions in `configs` of each camera that did."""

    def __init__(self, message, failed):
        super().__init__(message)
        self.failed = failed


def _fail_quick_scan(configs: list, output_paths: list, errors: dict) -> None:
    """Remove a failed quick scan's files and raise its error; `errors` maps a camera's position to its exception.

    Every file carrying the stem of a camera whose failure is not
    FileExistsError is removed. CaptureFormatUnavailableError is raised
    when every failure is one, else QuickScanCaptureFailed.
    """
    for n, output_path in enumerate(output_paths):
        if isinstance(errors.get(n), FileExistsError):
            continue
        for target in files_carrying(output_path.parent, output_path.stem):
            try:
                target.unlink(missing_ok=True)
            except OSError:
                subprocess_logger.warning(f"Could not remove {target} after a failed quick scan capture")
    message = ("Quick scan capture failed on camera(s) "
               + "; ".join(f"cam{configs[n].camera_index}: {e}" for n, e in sorted(errors.items())))
    if all(isinstance(e, CaptureFormatUnavailableError) for e in errors.values()):
        # NOT_CHOSEN when any camera needs its format chosen: that is what
        # the person has to have done before a quick scan can go on.
        not_chosen = any(e.reason == CaptureFormatUnavailableError.NOT_CHOSEN for e in errors.values())
        raise CaptureFormatUnavailableError(
            message,
            reason=(CaptureFormatUnavailableError.NOT_CHOSEN if not_chosen
                    else CaptureFormatUnavailableError.UNAVAILABLE),
        )
    raise QuickScanCaptureFailed(message, sorted(errors))


def quick_scan_capture(configs: list, output_paths: list, stagger_ms: int = 20) -> list:
    """Take one quick-scan picture with each camera of `configs`, the n-th into `output_paths[n]`.

    Through the configured backend, as a page is, so each backend's own lock
    on its camera is taken, and with the rotation of the body that takes the
    picture (_capture_with_body_rotation), as a colour card shot is. Two
    cameras are triggered in parallel, the second `stagger_ms` after the
    first, each in a copy of the request's context
    (app.core.unit_activity.camera_request). No manifest line is written and
    no filename index is taken: the caller names the files
    (app.core.quick_scan).

    A name some file already carries, under any suffix, is never written
    over (FileExistsError for that camera). When any camera fails, every
    file carrying the stem of a camera that did not fail for that reason is
    removed, and an error is raised naming each failure:
    QuickScanCaptureFailed, which says which cameras failed, or
    CaptureFormatUnavailableError when every failure is one (a camera that
    could not be set to the required format before its shutter), with the
    reason NOT_CHOSEN when any camera's was that, so the route can say so.

    Returns the path each backend reported for its picture, in the order of
    `configs`: the master of a multi-format capture.
    """
    if len(configs) != len(output_paths) or not configs:
        raise ValueError("quick_scan_capture needs one output path for each camera")
    output_paths = [Path(p) for p in output_paths]

    def one(config, output_path):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if capture_name_taken(output_path.parent, output_path.stem):
            raise FileExistsError(f"A file named {output_path.stem} already exists in {output_path.parent}")
        result = _capture_with_body_rotation(get_backend(), output_path, config, False)
        actual_path = result[0] if isinstance(result, tuple) and len(result) == 2 else result
        paths = _capture_paths(actual_path)
        _rotate_capture_files(paths, getattr(config, "rotate_deg", 0))
        return paths[0]

    results, errors = {}, {}
    started = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(configs)) as executor:
        futures = []
        for n, (config, output_path) in enumerate(zip(configs, output_paths)):
            if n and stagger_ms > 0:
                time.sleep(stagger_ms / 1000.0)
            futures.append(executor.submit(contextvars.copy_context().run, one, config, output_path))
        for n, future in enumerate(futures):
            try:
                results[n] = future.result()
            except Exception as e:
                errors[n] = e

    if errors:
        _fail_quick_scan(configs, output_paths, errors)

    subprocess_logger.info(
        f"Quick scan capture: cameras {[c.camera_index for c in configs]}, {time.time() - started:.3f}s"
    )
    return [results[n] for n in range(len(configs))]


def _unlink_capture_output(path) -> None:
    """Remove image file(s) from a capture that was never written to the manifest.

    Safe only for manifest-less files: a manifested capture must never be
    auto-unlinked. Handles the (jpeg, raw) tuple and the RAW _preview.jpg sidecar.
    """
    parts = path if isinstance(path, (tuple, list)) else (path,)
    for p in parts:
        fp = Path(str(p))
        for target in (fp, preview_sidecar_of(fp)):
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass


class TakenTestCapture(tuple):
    """What test_capture_bytes returns: the pair (jpeg_bytes, elapsed_seconds),
    with the rotation the capture applied as `rotate_deg`."""

    rotate_deg: Optional[int]

    def __new__(cls, image_bytes: bytes, elapsed: float, rotate_deg: Optional[int]):
        taken = super().__new__(cls, (image_bytes, elapsed))
        taken.rotate_deg = rotate_deg
        return taken


def test_capture_bytes(
    camera_index: int,
    resolution: str = "medium",
    focus_check: bool = False,
) -> TakenTestCapture:
    """Take a real still for the dashboard's "Probar camaras" button and return it inline.

    Exercises the same shutter/autofocus/backend path as POST /capture -
    same registry-driven CameraConfig (default_camera_config_from_registry,
    so the body's effective orientation applies) and the same
    get_backend().capture_image() call - but the file never lands under the
    projects root: it is written to a throwaway temp directory that is
    always removed before returning, and no manifest record is ever
    generated or appended. This is a one-off test capture, not a document
    capture, so it must never appear in a project's capture history.

    Args:
        camera_index: The index of the camera to test.
        resolution: Resolution preset (see capture.camera.IMG_SIZES).
        focus_check: Ask the backend for a focus-check capture (one trigger
            attempt, a short deadline; NEH-339). Passed only to a backend
            whose class sets supports_focus_check = True (GPhoto2Backend);
            every other backend captures as usual.

    Returns:
        TakenTestCapture: (jpeg_bytes, elapsed_seconds) - elapsed_seconds
            times only the backend capture call, not config lookup or file
            cleanup - and as `rotate_deg` the rotation the capture applied,
            that of the body that took the picture on a backend that reports
            it (_capture_with_body_rotation).

    Raises:
        RuntimeError: if the camera is not connected (mirrors capture_image),
            if the backend raises during capture (including a DSLR timeout -
            see GPhoto2Backend.capture_image, which wraps CaptureTimeoutError
            in a plain RuntimeError), or if a RAW capture
            has no JPEG preview sidecar to return.
    """
    if not is_camera_connected(camera_index):
        raise RuntimeError(f"Camera {camera_index} is not connected.")

    from .project_manager import default_camera_config_from_registry

    config_dict, _hw_id = default_camera_config_from_registry(camera_index, resolution)
    camera_config = CameraConfig(**config_dict)

    tmpdir = tempfile.mkdtemp(prefix="captua_testcap_")
    try:
        output_path = Path(tmpdir) / f"test_cam{camera_index}.jpg"

        backend = get_backend()
        # The class, not the instance: getattr on a mock instance is truthy.
        if focus_check and getattr(type(backend), "supports_focus_check", False) is True:
            capture_kwargs = {"focus_check": True}
        else:
            capture_kwargs = {}

        start_time = time.perf_counter()
        # The rotation of the body that takes the picture (_capture_with_body_rotation).
        result = _capture_with_body_rotation(backend, output_path, camera_config, **capture_kwargs)
        elapsed_time = time.perf_counter() - start_time

        # Result is a (path_or_paths, metadata) pair (CaptureResult); the
        # same shapes capture_image (above) accepts.
        if isinstance(result, tuple) and len(result) == 2:
            actual_path, _metadata = result
        else:
            actual_path, _metadata = result, None

        # The same rotation capture_image applies, so the test still shows
        # the page the way a real capture would store it.
        paths = _capture_paths(actual_path)
        _rotate_capture_files(paths, getattr(camera_config, "rotate_deg", 0))

        # Pick the bytes to return.
        if isinstance(actual_path, (tuple, list)):
            # Multi-format capture: (jpeg_path, raw_path) - return the jpeg.
            image_bytes = paths[0].read_bytes()
        else:
            single_path = paths[0]
            if is_raw_suffix(single_path):
                sidecar = preview_sidecar_of(single_path)
                if not sidecar.exists():
                    raise RuntimeError(
                        f"No JPEG preview available for RAW capture {single_path.name}"
                    )
                image_bytes = sidecar.read_bytes()
            else:
                image_bytes = single_path.read_bytes()

        return TakenTestCapture(image_bytes, elapsed_time, getattr(camera_config, "rotate_deg", None))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _check_pair_connected(cam1_config: CameraConfig, cam2_config: CameraConfig) -> None:
    """Refuse a pair whose camera is not connected: camera 1's config first, stopping at the first."""
    for config in (cam1_config, cam2_config):
        if not is_camera_connected(config.camera_index):
            raise RuntimeError(f"Camera {config.camera_index} is not connected.")


def _pair_filename(config: CameraConfig, filename_index: str, include_resolution: bool) -> str:
    """One camera's file name in a pair: the pair's filename index and `_c<n>`."""
    return image_filename(
        camera_index=config.camera_index,
        index=filename_index,
        img_size=config.img_size if include_resolution else None,
        image_encoding=config.encoding
    )


def _run_pair(capture_one, cam1_config: CameraConfig, filename1: str,
              cam2_config: CameraConfig, filename2: str, stagger_ms: int) -> tuple:
    """Run capture_one for both cameras in parallel; return (results, errors) by camera index.

    Camera 1's config is started first, then, after stagger_ms, camera 2's.
    Both outcomes are collected, so one camera's failure never hides the
    other's: results holds what capture_one returned, errors the exception
    it raised. Each camera's thread runs in a copy of the caller's context,
    so the backend sees what the request is
    (app.core.unit_activity.camera_request).
    """
    results = {}
    errors = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        future1 = executor.submit(contextvars.copy_context().run, capture_one, cam1_config, filename1)
        # Stagger second camera start (like bash script)
        if stagger_ms > 0:
            time.sleep(stagger_ms / 1000.0)
        future2 = executor.submit(contextvars.copy_context().run, capture_one, cam2_config, filename2)

        for cfg, fut in ((cam1_config, future1), (cam2_config, future2)):
            try:
                results[cfg.camera_index] = fut.result()
            except Exception as e:
                errors[cfg.camera_index] = e
    return results, errors


def _remove_failed_pair_files(output_dir: Path, filename_index: str,
                              camera_indices: tuple, errors: dict) -> None:
    """Remove every file of a failed pair that carries a camera's name.

    A camera that failed may have written its file (or its RAW sidecar)
    before failing, and returned no path. The event's name was free when it
    was taken (take_filename_index), so every file now carrying it was
    written by this capture; each camera's are removed, except for a camera
    refused because its name was already taken (FileExistsError), whose file
    is not this capture's. A file that cannot be removed is logged.
    """
    for idx in camera_indices:
        if isinstance(errors.get(idx), FileExistsError):
            continue
        for target in files_carrying(output_dir, f"{filename_index}_c{idx}"):
            try:
                target.unlink(missing_ok=True)
            except OSError:
                subprocess_logger.warning(f"Could not remove {target} after a failed dual capture")


def _dual_capture_error(errors: dict) -> RuntimeError:
    """The one error a failed pair raises, naming each camera's failure in camera order.

    A camera that is not answering (CameraNotAnsweringError) keeps its
    class, so the route can say which camera to switch off and on: the
    first such camera's error is raised, and the line naming every
    failure is logged. Without one, a camera whose lens Captua could not
    set (LensNotSetError) or whose stored format it could not set
    (CaptureFormatNotSetError) keeps its class the same way.
    """
    error = RuntimeError(
        "Dual capture failed on camera(s) "
        + "; ".join(f"cam{i}: {e}" for i, e in sorted(errors.items()))
    )
    not_answering = [e for _, e in sorted(errors.items()) if isinstance(e, CameraNotAnsweringError)]
    if not_answering:
        subprocess_logger.warning(str(error))
        return not_answering[0]
    coded = [e for _, e in sorted(errors.items()) if isinstance(e, (LensNotSetError, CaptureFormatNotSetError))]
    if coded:
        subprocess_logger.warning(str(error))
        return coded[0]
    return error


def dual_capture_image(
        project_name: str,
        cam1_config: CameraConfig,
        cam2_config: CameraConfig,
        check_camera: bool = True,
        include_resolution: bool = False,
        stagger_ms: int = 20,
        volume_name: Optional[str] = None,
        stem: Optional[str] = None,
        filename_index: Optional[str] = None,
        root: Optional[Path] = None,
        roles: Optional[list] = None) -> tuple:
    """
    Capture images from two cameras in parallel with independent configurations.
    
    Args:
        project_name (str): The name of the project to save the images in.
        cam1_config (CameraConfig): Configuration for camera 1.
        cam2_config (CameraConfig): Configuration for camera 2.
        check_camera (bool): Whether to check camera availability before capture.
        include_resolution (bool): Append each camera's resolution to its file name.
        stagger_ms (int): Delay in ms between starting cameras (default is 20ms).
        filename_index (str): The event's `<stem>-img_<nnnn>` (capture_filename_index).
            Required. Both images carry it, `_c0` and `_c1` telling them apart,
            and it is the pair id.
        root (Path): The projects root, read once by the caller; read here when not given.
        roles (list): The manifest roles of cam1's and cam2's images, in that order,
            as the caller records them in the database. ["left", "right"] when not given;
            a list of any other length than two is refused before either capture.
    Returns:
        tuple: (path1, path2, capture_id, pair_id) - paths to images and manifest IDs.
            Each path is one path: for a multi-format capture, the JPEG, whose
            raw sidecar raw_sidecar_of names.
        
    Example:
        cam1 = CameraConfig(camera_index=0, vflip=True, awb="auto")
        cam2 = CameraConfig(camera_index=1, hflip=True, awb="indoor")
        path1, path2, capture_id, pair_id = dual_capture_image(
            "myproject", cam1, cam2, stem="co-ahr-con-t055",
            filename_index="co-ahr-con-t055-img_0001")
    """
    if not filename_index:
        raise ValueError("dual_capture_image needs a filename_index; there is no timestamp fallback")
    # Refused before either camera is started: the record of the pair
    # (generate_manifest_record) needs one role for each of the two images.
    if roles is not None and len(roles) != 2:
        raise ValueError(f"dual_capture_image needs two roles, one for each camera: got {len(roles)} roles")

    if check_camera:
        _check_pair_connected(cam1_config, cam2_config)

    # One filename index for the pair; `_c<n>` tells the two images apart.
    filename1 = _pair_filename(cam1_config, filename_index, include_resolution)
    filename2 = _pair_filename(cam2_config, filename_index, include_resolution)

    # Read once for both cameras and the manifest record (see single_capture_image).
    if root is None:
        root = projects_root()

    def capture_with_timing(config, fname):
        start = time.time()
        path, metadata = capture_image(
            project_name=project_name,
            camera_config=config,
            output_filename=fname,
            check_camera=False,  # Already checked
            include_resolution=include_resolution,
            capture_output=False,  # Max performance
            volume_name=volume_name,
            stem=stem,
            root=root
        )
        elapsed = time.time() - start
        return path, elapsed, metadata

    # Wall time for the pair, not the sum of the two captures: the comparison
    # that matters to the bench is how long the operator waits between pages
    # (NEH-173), and the two shutters overlap.
    pair_started = time.time()
    results, errors = _run_pair(
        capture_with_timing, cam1_config, filename1, cam2_config, filename2, stagger_ms)
    pair_wall = time.time() - pair_started

    if errors:
        # Partial/failed pair: any file already written has no manifest entry, so
        # unlink it rather than leave a manifest-less orphan that looks like a page.
        for path, _elapsed, _meta in results.values():
            _unlink_capture_output(path)
        output_dir = image_output_dir(project_name, volume_name, stem, root)
        _remove_failed_pair_files(
            output_dir, filename_index, (cam1_config.camera_index, cam2_config.camera_index), errors)
        raise _dual_capture_error(errors)

    img1_path, time1, metadata1 = results[cam1_config.camera_index]
    img2_path, time2, metadata2 = results[cam2_config.camera_index]

    project_root = capture_manifest_root(project_name, stem, root)

    record = generate_manifest_record(
        project_name=project_name,
        pair_id=filename_index,
        img_paths=[img1_path, img2_path],
        roles=roles,
        cam_configs=[cam1_config, cam2_config],
        times=[time1, time2],
        stagger=stagger_ms,
        metadata_by_index={cam1_config.camera_index: metadata1, cam2_config.camera_index: metadata2},
        project_root=project_root
    )
    append_manifest_record(project_root, record)
    
    subprocess_logger.info(
        f"Parallel capture: cam{cam1_config.camera_index}={time1:.3f}s, cam{cam2_config.camera_index}={time2:.3f}s, "
        f"pair_wall={pair_wall:.3f}s, "
        f"stagger={stagger_ms}ms, capture_id={record.capture_id}, pair_id={record.pair_id}"
    )
    
    return _image_of(img1_path), _image_of(img2_path), record.capture_id, record.pair_id


def main():
    """
    Main entry point for testing the camera connectivity.
    """
    try:
        cam0_connected = is_camera_connected(0)
        cam1_connected = is_camera_connected(1)
        
        subprocess_logger.info(f"Camera 0: {'Connected' if cam0_connected else 'Not connected'}")
        subprocess_logger.info(f"Camera 1: {'Connected' if cam1_connected else 'Not connected'}")
        
        if not cam0_connected and not cam1_connected:
            subprocess_logger.error("No cameras detected!")
            return 1
        
        subprocess_logger.info("Capture service initialized successfully")
        return 0
        
    except Exception as e:
        subprocess_logger.error(f"Service initialization failed: {e}", exc_info=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
