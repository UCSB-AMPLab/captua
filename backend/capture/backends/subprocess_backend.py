"""
Subprocess-based camera backend using rpicam-still.

It drives the Pi cameras where picamera2 cannot be imported (Raspberry Pi
OS Trixie, NEH-455), and wherever CAMERA_BACKEND=subprocess names it.

The cameras are those `rpicam-still --list-cameras` lists
(capture.rpicam_cameras), each under the hardware id picamera2 gives the
same camera, so the device list, the camera registry, the page each camera
photographs and its saved rotation work as they do on the picamera2 driver.
The listing acquires each camera, so it never runs while a capture runs on
this driver, and no capture starts while it runs: captures share the
driver's gate, a listing holds it alone. The list is read once, on first
use, and kept for the life of the driver; rescan() reads it again.
Everything else (is_camera_connected, camera_model, held_body_count)
answers from the list kept and runs nothing.

The lens. rpicam-still cannot focus a camera whose tuning file has no
autofocus algorithm (the IMX519 on Trixie, NEH-500), so the driver sets the
lens itself where a camera has a lens control (capture.rpicam_lens). Each
listing looks up every listed camera's control. Before a capture on a camera
with one, the driver writes the configuration's focus_absolute to it when
the control holds another value, and passes rpicam-still neither
--autofocus-on-capture nor --lens-position; with no focus_absolute the
picture is taken at the position the lens holds. A position that cannot be
written, or one stored for a camera without a control, stops the capture
with a LensNotSetError (capture.backends.errors), its reason logged as an
error, as a failed rpicam-still is logged. A camera without a control is
captured with the configuration's focus flags.
run_autofocus_calibration sweeps the lens and returns the sharpest position;
the capabilities offer it when a listed camera has a control.

Version: 0.5.0
"""

import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from statistics import median
from pathlib import Path
from typing import Optional

from .base import CameraBackend, CaptureResult, normalise_camera_model
from .errors import FocusCalibrationError, LensNotSetError
from .. import rpicam_lens
from ..rpicam_cameras import CameraListUnreadable, libcamera_hardware_id, read_camera_list


class _Gate:
    """Many captures at once, or one listing alone; a listing waiting holds back new captures."""

    def __init__(self):
        self._cond = threading.Condition()
        self._captures = 0
        self._listing = False
        self._listings_waiting = 0

    @contextmanager
    def capture(self):
        with self._cond:
            while self._listing or self._listings_waiting:
                self._cond.wait()
            self._captures += 1
        try:
            yield
        finally:
            with self._cond:
                self._captures -= 1
                self._cond.notify_all()

    @contextmanager
    def listing(self):
        with self._cond:
            self._listings_waiting += 1
            try:
                while self._listing or self._captures:
                    self._cond.wait()
            finally:
                self._listings_waiting -= 1
            self._listing = True
        try:
            yield
        finally:
            with self._cond:
                self._listing = False
                self._cond.notify_all()


# The CameraConfig switches that each add arguments to rpicam-still when
# set, in the order they are added.
_STILL_SWITCHES = (
    ("nopreview", ["-n"]),
    ("vflip", ["--vflip"]),
    ("hflip", ["--hflip"]),
    ("autofocus_on_capture", ["--autofocus-on-capture"]),
    ("thumbnail", ["--thumb", "320:240:70"]),
    ("zsl", ["--zsl"]),
)


# A calibration frame: the centre half of the sensor, at this size.
_CALIBRATION_SIZE = (1280, 960)
_CALIBRATION_ROI = "0.25,0.25,0.5,0.5"
_CALIBRATION_TIMEOUT_MS = 300


def _still_command(output_path, camera_config, sets_lens: bool = False) -> list:
    """The rpicam-still command line that captures one still to output_path with camera_config.

    With sets_lens (the driver sets the camera's lens itself) the command
    carries neither --autofocus-on-capture nor --lens-position.
    """
    command = [
        "rpicam-still",
        "-o", str(output_path),
        "--width", str(camera_config.img_size[0]),
        "--height", str(camera_config.img_size[1]),
        "--quality", str(camera_config.quality),
        "--awb", camera_config.awb,
        "--buffer-count", str(camera_config.buffer_count),
        "--camera", str(camera_config.camera_index)
    ]
    if camera_config.timeout == 0:
        command.append("--immediate")
    else:
        command.extend(["-t", str(camera_config.timeout)])
    for name, args in _STILL_SWITCHES:
        if sets_lens and name == "autofocus_on_capture":
            continue
        if getattr(camera_config, name):
            command.extend(args)
    # Manual focus via lens position (optional float, in dioptres)
    lens_pos = None if sets_lens else getattr(camera_config, "lens_position", None)
    if lens_pos is not None:
        command.extend(["--lens-position", str(lens_pos)])
    if camera_config.encoding != "jpg":
        command.extend(["--encoding", camera_config.encoding])
    if camera_config.raw:
        command.append("--raw")
    return command


def _controls_a_lens(backend) -> bool:
    """Whether a listed camera of the driver has a lens control; the cameras are listed on first use.

    False for anything that is not an RpicamBackend.
    """
    if not isinstance(backend, RpicamBackend):
        return False
    return any(lens is not None for lens in backend._listed_lenses().values())


class RpicamBackend(CameraBackend):
    """
    Camera backend using rpicam-still subprocess calls.
    Implements the CameraBackend interface.
    """

    # Its calibration stores and its captures apply the lens control's raw
    # value, never dioptres (CameraBackend.focus_calibration_key).
    focus_calibration_key = "focus_absolute"
    
    def __init__(self, logger):
        """
        Initialize the rpicam subprocess backend.
        
        Args:
            logger: Logger instance for logging operations.
        """
        super().__init__(logger)
        # One rpicam-still per camera at a time, as the other drivers hold a
        # lock per camera: a page capture and a colour card shot on the same
        # camera take turns; captures on different cameras do not wait.
        self._camera_locks: dict = {}
        self._camera_locks_mutex = threading.Lock()
        # The cameras as last listed (capture.rpicam_cameras.parse_camera_list),
        # or None until a listing has succeeded.
        self._cameras: Optional[list] = None
        # Each kept camera's lens control (capture.rpicam_lens.find_lens_control)
        # by index, None for a camera without one; looked up with each listing.
        self._lenses: dict = {}
        self._gate = _Gate()

    def _list(self, refresh: bool = False) -> list:
        """The cameras kept, listing them first when none are kept or `refresh`. Raises RuntimeError when the listing fails.

        Never called while this thread holds the gate for a capture.
        """
        with self._gate.listing():
            if self._cameras is None or refresh:
                try:
                    cameras = read_camera_list()
                except CameraListUnreadable as exc:
                    self.logger.error(f"The cameras could not be listed: {exc}")
                    raise RuntimeError(f"The cameras could not be listed: {exc}") from None
                self._lenses = {c["index"]: rpicam_lens.find_lens_control(c["id"]) for c in cameras}
                self._cameras = cameras
                self.logger.info(
                    "Listed %d camera(s) through rpicam-still: %s", len(cameras),
                    ", ".join(f"{c['index']} {c['model']}" for c in cameras) or "none")
                for index, lens in sorted(self._lenses.items()):
                    if lens is None:
                        self.logger.info("Camera %d: no lens control found", index)
                    else:
                        self.logger.info("Camera %d: lens control %s (focus_absolute %d to %d)",
                                         index, lens["device"], lens["min"], lens["max"])
            return self._cameras

    def _devices(self, cameras: list) -> list:
        return [
            {
                "index": c["index"],
                "model": c["model"],
                "hardware_id": libcamera_hardware_id(c["model"], c["id"], c["index"]),
                "serial": None,
                "location": None,
                "has_aperture_control": False,
                "supports_zoom": False,
                "has_lens_control": self._lenses.get(c["index"]) is not None,
            }
            for c in cameras
        ]

    def list_devices(self) -> list:
        """The cameras kept, listed on first use, as device rows. Raises RuntimeError when they cannot be listed."""
        if self._cameras is not None:
            return self._devices(self._cameras)
        return self._devices(self._list())

    def rescan(self) -> list:
        """List the cameras again, once no capture runs, and keep the new list."""
        return self._devices(self._list(refresh=True))

    def camera_model(self, camera_index: int) -> Optional[str]:
        """The model the list kept gives this index; None before the cameras are listed. Runs nothing."""
        cameras = self._cameras
        if cameras is None or not 0 <= camera_index < len(cameras):
            return None
        return normalise_camera_model(cameras[camera_index]["model"])

    def held_body_count(self) -> Optional[int]:
        """How many cameras the list kept holds, or None before they are listed. Runs nothing."""
        cameras = self._cameras
        return None if cameras is None else len(cameras)

    def _listed_lenses(self) -> dict:
        """Each kept camera's lens control by index, the cameras listed on first use; empty when they cannot be listed."""
        if self._cameras is None:
            try:
                self._list()
            except RuntimeError:
                return {}
        return self._lenses

    def lens_control(self, camera_index: int) -> Optional[dict]:
        """The camera's lens control, {"device", "min", "max"}, or None; the cameras are listed on first use."""
        return self._listed_lenses().get(camera_index)

    def _camera_lock(self, camera_index: int) -> threading.Lock:
        with self._camera_locks_mutex:
            return self._camera_locks.setdefault(camera_index, threading.Lock())
    
    def is_camera_connected(self, camera_index: int = 0) -> bool:
        """Whether the list kept (listed on first use) has a camera at this index; False when they cannot be listed.

        A capture no longer runs `rpicam-still --list-cameras` of its own: a
        camera that has gone shows when its capture fails, and a rescan
        lists them again.
        """
        try:
            cameras = self._cameras if self._cameras is not None else self._list()
        except RuntimeError:
            return False
        return any(c["index"] == camera_index for c in cameras)

    def capture_image(
        self,
        output_path: Path,
        camera_config,
        capture_output: bool = False
    ) -> CaptureResult:
        """
        Capture an image using the rpicam-still command.
        
        Args:
            output_path (Path): Full path where the image should be saved.
            camera_config: CameraConfig object with all capture settings.
            capture_output (bool): Capture stderr/stdout for debugging (default is False for performance).
            
        Returns:
            (path, None): the captured image file's path as a string, and no
            metadata.
            
        Raises:
            RuntimeError: If capture fails.
        """
        index = camera_config.camera_index
        position = getattr(camera_config, "focus_absolute", None)
        # Without a stored position the lens is not touched, so the listing
        # that finds the controls is not forced before the first capture.
        lens = self.lens_control(index) if position is not None else self._lenses.get(index)
        if position is not None and lens is None:
            reason = "it has a stored lens position but no lens control was found"
            self.logger.error(f"The lens position could not be set on camera {index}: {reason}")
            raise LensNotSetError(index, reason)
        command = _still_command(output_path, camera_config, sets_lens=lens is not None)
        self.logger.info("Executing command: %s", ' '.join(command))
        try:
            with self._gate.capture(), self._camera_lock(index):
                if position is not None:
                    self._set_lens_locked(index, lens, position)
                subprocess.run(
                    command,
                    check=True,
                    capture_output=capture_output,
                    text=capture_output,
                    timeout=10
                )
            self.logger.info(f"Image captured successfully: {output_path}")
            return str(output_path), None
        except subprocess.CalledProcessError as e:
            if capture_output:
                self.logger.error(f"Error capturing image: {e.stderr}")
            else:
                self.logger.error(f"Error capturing image (exit code: {e.returncode})")
            raise RuntimeError(f"Failed to capture image: {e}")
        except subprocess.TimeoutExpired:
            self.logger.error(f"Image capture timed out after 10s")
            raise RuntimeError("Image capture timed out")
    
    def _set_lens_locked(self, camera_index: int, lens: dict, position: int) -> None:
        """Write `position` to the camera's lens control when it holds another. Called with the camera lock held.

        Raises LensNotSetError, its reason logged as an error, when the
        control cannot be read or written.
        """
        try:
            held = rpicam_lens.read_focus(lens["device"])
            if held != position:
                rpicam_lens.write_focus(lens["device"], position)
                self.logger.info("Camera %d: lens position set to %d (was %d)", camera_index, position, held)
        except rpicam_lens.LensControlError as exc:
            self.logger.error(f"The lens position could not be set on camera {camera_index}: {exc}")
            raise LensNotSetError(camera_index, str(exc)) from None

    def _calibration_frame_locked(self, camera_index: int, path: str) -> None:
        """Take one reduced calibration frame to `path`. Called with the camera lock held. Raises RuntimeError."""
        command = [
            "rpicam-still", "-o", path,
            "--width", str(_CALIBRATION_SIZE[0]), "--height", str(_CALIBRATION_SIZE[1]),
            "--roi", _CALIBRATION_ROI,
            "--camera", str(camera_index),
            "-t", str(_CALIBRATION_TIMEOUT_MS), "-n",
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=10)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
            message = f"A calibration picture could not be taken on camera {camera_index}: {type(exc).__name__}"
            self.logger.error(message)
            raise RuntimeError(message) from None

    def _sweep_locked(self, camera_index: int, lens: dict, positions: list, folder: str) -> dict:
        """The sharpness of a frame at each position, by position. Called with the camera lock held."""
        scores = {}
        for position in positions:
            self._set_lens_locked(camera_index, lens, position)
            path = f"{folder}/frame-{position}.jpg"
            self._calibration_frame_locked(camera_index, path)
            scores[position] = rpicam_lens.sharpness(path)
        return scores

    def run_autofocus_calibration(self, camera_index: int, img_size: tuple) -> dict:
        """Find the sharpest lens position for the camera, leave the lens there, and return it.

        Frames of the centre of the picture, reduced in size whatever
        img_size asks, are taken at every coarse position across the
        control's range (rpicam_lens.coarse_positions), then at the fine
        positions around the sharpest (rpicam_lens.fine_positions); the
        position of the sharpest frame of both is the result. The camera's
        lock and the driver's gate are held throughout, so no capture runs
        on the camera meanwhile.

        Returns {"success": True, "focus_absolute", "lens_position": None,
        "distance_meters": None, "af_time", "sharpness"}: the position is
        the control's raw value, never dioptres. With the lens put back where
        it was, raises FocusCalibrationError NO_LENS_CONTROL for a camera
        without a lens control and NO_SHARP_POSITION when the sharpest coarse
        frame does not score at least rpicam_lens.DISTINCT_RATIO times the
        median coarse score (a dark, blank or unchanging scene);
        LensNotSetError when the lens cannot be read or set; RuntimeError
        when a frame cannot be taken.
        """
        lens = self.lens_control(camera_index)
        if lens is None:
            error = FocusCalibrationError(FocusCalibrationError.NO_LENS_CONTROL, camera_index)
            self.logger.error(str(error))
            raise error
        started = time.monotonic()
        with self._gate.capture(), self._camera_lock(camera_index):
            try:
                before = rpicam_lens.read_focus(lens["device"])
            except rpicam_lens.LensControlError as exc:
                self.logger.error(f"The lens position could not be read on camera {camera_index}: {exc}")
                raise LensNotSetError(camera_index, str(exc)) from None
            try:
                with tempfile.TemporaryDirectory(prefix="captua-focus-") as folder:
                    coarse = self._sweep_locked(
                        camera_index, lens, rpicam_lens.coarse_positions(lens["min"], lens["max"]), folder)
                    if not rpicam_lens.peak_is_distinct(list(coarse.values())):
                        error = FocusCalibrationError(FocusCalibrationError.NO_SHARP_POSITION, camera_index)
                        self.logger.error(f"{error} (coarse scores: {coarse})")
                        raise error
                    peak = max(coarse, key=coarse.get)
                    scores = {**coarse, **self._sweep_locked(
                        camera_index, lens, rpicam_lens.fine_positions(peak, lens["min"], lens["max"]), folder)}
                best = max(scores, key=scores.get)
                self._set_lens_locked(camera_index, lens, best)
            except BaseException:
                self._restore_lens_locked(camera_index, lens, before)
                raise
        elapsed = time.monotonic() - started
        self.logger.info("Focus calibration camera %d: focus_absolute=%d (sharpness %.4g, median coarse %.4g, %.1fs)",
                         camera_index, best, scores[best], median(coarse.values()), elapsed)
        return {
            "success": True,
            "focus_absolute": best,
            "lens_position": None,
            "distance_meters": None,
            "af_time": elapsed,
            "sharpness": {"best": scores[best], "median_coarse": median(coarse.values())},
        }

    def _restore_lens_locked(self, camera_index: int, lens: dict, position: int) -> None:
        """Put the lens back at `position` after a calibration that failed; a failure here is logged, not raised."""
        try:
            rpicam_lens.write_focus(lens["device"], position)
        except rpicam_lens.LensControlError as exc:
            self.logger.warning("Camera %d: the lens could not be put back at %d after the calibration: %s",
                                camera_index, position, exc)

    def supports_streaming(self) -> bool:
        """
        Check if this backend supports video streaming/preview.
        
        Returns:
            bool: False - subprocess backend doesn't support streaming.
        """
        return False
    
    def supports_live_adjustment(self) -> bool:
        """
        Check if this backend supports adjusting settings on the fly.
        
        Returns:
            bool: False - subprocess backend requires new process for settings changes.
        """
        return False

    def get_capabilities(self) -> dict:
        return {
            "live_preview": False,
            "continuous_preview": False,
            "focus_control": False,
            "live_controls": False,
            "zoom": False,
            "zoom_steps": False,
            "focus_lock": False,
            "autofocus_calibration": _controls_a_lens(self),
            "dslr_settings": False,
        }

    def get_backend_name(self) -> str:
        """
        Get a human-readable name for this backend.
        
        Returns:
            str: "rpicam-subprocess"
        """
        return "rpicam-subprocess"
