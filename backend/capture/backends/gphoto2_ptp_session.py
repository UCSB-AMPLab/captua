"""One persistent PTP session with a gphoto2 body (_PTPSession).

The session opens the camera, drains its startup events, sets the unit's
exposure and the capture format, and captures with a bounded wait: the
deadline scales with the exposure (_capture_deadline_s) and is checked
between libgphoto2 calls. GPhoto2Backend (gphoto2_backend) keeps one session
per camera index.

Its tests are among backend/tests/unit/test_gphoto2_*.py; run them from
backend/ with `python -m pytest tests/unit/test_gphoto2_*.py -m "not camera"`.

Version: 0.5.0
"""

import functools
import time
from pathlib import Path

from ..exposure import KEYS as EXPOSURE_KEYS, GPHOTO2_WIDGETS
from .errors import CaptureTimeoutError
from .gphoto2_formats import _apply_format
from .gphoto2_exposure import _HeldExposure, _exposure_targets
from .gphoto2_init import (
    CaptureAttributionError,
    _OPEN_POLICY,
    _WAIT_LOG,
    _init_camera,
    _journal_camera,
    _operator_camera,
)
from . import camera_log_lines, gphoto2_exposure, gphoto2_formats, gphoto2_init


# Capture retry defaults match the exposure-sized busy polling policy.
_DEFAULT_SETTLE = 3.0
_DEFAULT_RETRY = 3

# Capture deadline: how long the camera has to hand over a file after the
# shutter has been triggered, before the capture is abandoned and the session
# closed. This is the part of the deadline that does not depend on the
# exposure; the configured exposure is added on top (see _capture_deadline_s).
_CAPTURE_TIMEOUT_BASE_S = 15.0
# How long a single wait_for_event() call blocks, in milliseconds. The deadline
# can only be checked between calls, so this is the polling granularity.
_EVENT_STEP_MS = 500
# A bulb shutterspeed carries no duration, and a shutterspeed that comes back
# unreadable (a None from a failed config read) or unparseable ("auto", empty,
# or garbage) gives no information at all - neither case is safe to treat as
# a short exposure. Treat both as this many seconds of exposure when sizing
# the deadline.
_UNKNOWN_EXPOSURE_S = 30.0
# A Refocus test picture uses AF and this shorter deadline after an accepted
# trigger, whatever the exposure. A busy response gets no retry on this path.
_FOCUS_CHECK_DEADLINE_S = 20.0


def _parse_exposure_seconds(shutterspeed) -> float:
    """Convert a Canon EOS shutterspeed widget value to seconds.

    Canon bodies report shutterspeed as "auto", "bulb", whole seconds ("30"),
    decimals ("20.3", "0.8") or fractions ("1/125"). Returns
    _UNKNOWN_EXPOSURE_S - never None - when there is no usable number: "auto",
    "bulb", an empty value, an unreadable widget (a None from a failed config
    read), or anything unparseable. The caller must size the deadline as if
    the exposure could be long, since "unknown" is not evidence that it is
    short.
    """
    if shutterspeed is None:
        return _UNKNOWN_EXPOSURE_S
    text = str(shutterspeed).strip()
    if not text or text.lower() == "auto":
        return _UNKNOWN_EXPOSURE_S
    if text.lower() == "bulb":
        return _UNKNOWN_EXPOSURE_S
    try:
        if "/" in text:
            numerator, _, denominator = text.partition("/")
            return float(numerator) / float(denominator)
        return float(text)
    except (ValueError, ZeroDivisionError):
        return _UNKNOWN_EXPOSURE_S


def _is_busy_trigger_error(exc) -> bool:
    """True for the transient I/O-busy errors trigger_capture() can raise."""
    err = str(exc).lower()
    return "-110" in err or "i/o in progress" in err or "busy" in err


def _capture_deadline_s(exposure: float) -> float:
    """Deadline in seconds for one capture at the given exposure.

    The exposure is counted twice: once for the shutter being open, once for
    the post-exposure processing libgphoto2 budgets on top of it - it allows
    30 s of noise reduction after a 30 s exposure.
    """
    return _CAPTURE_TIMEOUT_BASE_S + 2 * exposure


_OPEN_DRAIN_S = 5.0
_OPEN_DRAIN_EVENTS = 1000


def _close_failed_capture(method):
    @functools.wraps(method)
    def run(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except BaseException:
            try:
                self.close()
            except BaseException:
                pass
            raise
    return run


# The focusmode values that are manual focus; every other value is AF.
_MANUAL_FOCUS_MODES = ("Manual", "MF")


class _PTPSession:
    """
    An open PTP/USB session to one DSLR camera.

    Created once per camera; held alive between captures. Call close() when done.
    Not thread-safe - callers must hold the per-camera lock.
    """

    def __init__(self, port: str, model: str, logger):
        self.port = port
        self.model = model
        self._logger = logger
        self._label = _operator_camera(port)
        self._cam = None
        # Focus mode as read at session open; named in capture timeout messages.
        self._focus_mode = None
        # Body serial as read at session open; "" when the body does not
        # answer one. This is what pins the session's index to a body.
        self.serial = ""
        # The body's own model name as read at session open, e.g. "Canon EOS
        # Rebel T7" where libgphoto2's abilities name (self.model) is "Canon
        # EOS 1500D"; None when the body does not answer one. self.model stays
        # the abilities name: lookup_model and session matching depend on it.
        self.body_model = None
        # The imageformat widget value as read at session open, or None when
        # the body does not answer one.
        self.opened_imageformat = None
        # The imageformat widget value this session last set successfully, or
        # None (see _set_imageformat).
        self.imageformat_set = None
        # The capture format stored for this session's body, as read at open
        # and kept equal to every store made through this session; None when
        # nothing is stored, the registry could not be read, or the body's
        # identity is unknown.
        self.stored_format = None
        # The hardware id whose stored format was read into stored_format
        # (_set_stored_format_at_open), or None when none was read: a body
        # with no identity at open.
        self.stored_format_of = None
        # The unit's exposure on this body (capture.exposure, settle_exposure):
        # exposure_read, the four settings as last read from the camera;
        # exposure_choices, each widget's own list of choices, read at open
        # and again at every settings read and exposure read-back;
        # exposure_unconfirmed, the settings the unit chose that the camera
        # refused or read back with another value; exposure_set, the value of
        # each setting this session last set successfully, so a capture
        # writes it again only when it differs or the camera no longer holds
        # it (hold_unit_exposure); exposure_wanted, the unit's choice as the
        # last settle_exposure took it, empty when nothing is chosen;
        # exposure_confirmed, each setting the open's read-back or the
        # capture's check last read at its target, with that target: set
        # only by settle_exposure and hold_unit_exposure, never by a settings
        # read, so only they decide what was changed on the camera; the
        # settings route removes a setting it writes (apply_dslr_settings).
        self.exposure_read = {}
        self.exposure_choices = {}
        self.exposure_unconfirmed = []
        self.exposure_set = {}
        self.exposure_wanted = {}
        self.exposure_confirmed = {}
        # (registry,) as the open's stored-format read opened it, until the
        # unit's exposure is read from it; None otherwise.
        self._open_registry = None
        # True while the unit's exposure could not be read for this session
        # (the registry refused writes, as it does while the projects drive is
        # absent, or could not be opened): each capture reads it again
        # (GPhoto2Backend._settle_exposure_at_open).
        self._exposure_unread = False
        # Only files announced before this session sends any trigger live here.
        # The startup event cap bounds this set for the entire session.
        self._unsolicited = set()
        self._open()

    def _open(self):
        expected, may_reset = _OPEN_POLICY.get()
        self._cam = _init_camera(self.model, self.port, expected, may_reset)
        # Every exit after native init releases this session's USB claim.
        try:
            self._logger.info(f"[gphoto2] Opened session: {self.model} on {self.port}")
            self._drain_startup()
            self._apply_speed_preset()
            self._disable_autopoweroff()
            self._warn_if_af()
            self._enforce_flash_off()
            # Read once, here: the identity of the body on this port is fixed
            # for the life of the session, and every later use of it happens
            # without a second PTP round trip. The serial and the body's own
            # model come off one fetch of the config tree.
            try:
                with gphoto2_init._wait_log(self.port, "session identity read"):
                    cfg = self._cam.get_config()
            except gphoto2_init.gp.GPhoto2Error:
                cfg = None
            serial = self._child_value(cfg, "serialnumber")
            self.serial = str(serial).strip() if serial is not None else ""
            self.body_model = self._read_body_model(cfg)
            self.opened_imageformat = self._child_value(cfg, "imageformat")
            self.exposure_read, self.exposure_choices = gphoto2_exposure._exposure_of(cfg)
        except BaseException:
            try:
                self.close()
            except BaseException:
                pass
            raise

    def _drain_startup(self, step_ms=100):
        """Read startup events before configuration without fetching camera files.

        A timeout means the queue answered empty, not that an exposure finished.
        The time and event caps stop noisy bodies before a shutter is requested.
        Native event processing can outlast the Python budget.
        """
        start = time.monotonic()
        count = 0
        with gphoto2_init._wait_log(self.port, "startup events") as detail:
            try:
                while count < _OPEN_DRAIN_EVENTS and time.monotonic() - start < _OPEN_DRAIN_S:
                    event, data = self._cam.wait_for_event(step_ms)
                    if event == gphoto2_init.gp.GP_EVENT_TIMEOUT:
                        return
                    count += 1
                    if event == gphoto2_init.gp.GP_EVENT_FILE_ADDED:
                        key = (data.folder, data.name)
                        if key not in self._unsolicited:
                            self._unsolicited.add(key)
                            _WAIT_LOG.warning(
                                "[gphoto2] %s: startup file=%s/%s; not fetched or deleted; excluded from this session's captures (%s)",
                                _journal_camera(self.port), *key, self.port,
                            )
                raise CaptureAttributionError(
                    f"{_operator_camera(self.port)}: startup events did not clear; no picture was requested. "
                    "Switch the camera off and on, then try again."
                )
            except gphoto2_init.gp.GPhoto2Error as exc:
                detail["error"] = repr(str(exc))
                raise CaptureAttributionError(
                    f"{_operator_camera(self.port)}: could not read startup events; no picture was requested. "
                    "Switch the camera off and on, then try again."
                ) from exc
            finally:
                detail.update(count=count, files=len(self._unsolicited))

    def _capture_file(self, data):
        if (data.folder, data.name) in self._unsolicited:
            _WAIT_LOG.warning(
                "[gphoto2] %s: refused startup file=%s/%s (%s)",
                getattr(self, "_label", _operator_camera(self.port)), data.folder, data.name, self.port,
            )
            raise CaptureAttributionError(
                f"{getattr(self, '_label', _operator_camera(self.port))}: a file was announced at startup; "
                "nothing saved or deleted. Take the page again; if it repeats, switch the camera off and on."
            )
        return data

    # ------------------------------------------------------------------
    # Config helpers
    # ------------------------------------------------------------------

    def _set_config(self, key: str, value) -> bool:
        try:
            with gphoto2_init._wait_log(self.port, f"set config {key}"):
                cfg = self._cam.get_config()
                widget = cfg.get_child_by_name(key)
                widget.set_value(value)
                self._cam.set_config(cfg)
            return True
        except (gphoto2_init.gp.GPhoto2Error, TypeError, ValueError):
            return False

    def _get_config(self, key: str):
        try:
            with gphoto2_init._wait_log(self.port, f"read config {key}"):
                cfg = self._cam.get_config()
                return cfg.get_child_by_name(key).get_value()
        except gphoto2_init.gp.GPhoto2Error:
            return None

    @staticmethod
    def _child_value(cfg, key: str):
        """`key`'s value in an already fetched config tree, as _get_config reads it."""
        if cfg is None:
            return None
        try:
            return cfg.get_child_by_name(key).get_value()
        except gphoto2_init.gp.GPhoto2Error:
            return None

    # ------------------------------------------------------------------
    # Session init helpers
    # ------------------------------------------------------------------

    def _apply_speed_preset(self):
        """Set capturetarget=RAM and reviewtime=None once at session start."""
        self._set_config("capturetarget", "Internal RAM")
        self._set_config("reviewtime", "None")

    def apply_dslr_config(self, camera_config, image_format=None) -> bool:
        """Apply DSLR-specific CameraConfig fields to the camera via PTP.

        Called before each capture so settings reflect the current config.
        Fields that are None are left at their current camera value.
        image_format is the format applied when the configuration names none
        (the body's stored format); a format the configuration names wins.
        Flash is always enforced off here as an archival safety guard.

        Returns False when the camera refused the format written, which is
        logged as a warning; True otherwise. A capture that must be in its
        stored format has had it set before this is called
        (GPhoto2Backend._set_required_format_locked), so here a refused
        write is one the capture goes on after, with the file checked once
        it is taken (_check_produced_format).
        """
        # -- Flash guard: must be first, before shutter opens ----------
        self._enforce_flash_off()

        format_taken = _apply_format(self, camera_config, image_format)

        # White balance, ISO, shutter speed and aperture: a value is written
        # only when it differs from the one this session last set.
        for key in EXPOSURE_KEYS:
            value = getattr(camera_config, key, None)
            if value is None:
                continue
            value = str(value)
            if getattr(self, "exposure_set", {}).get(key) == value:
                continue
            if self._set_config(GPHOTO2_WIDGETS[key], value):
                self.exposure_set = {**getattr(self, "exposure_set", {}), key: value}
        return format_taken

    def settle_exposure(self, chosen) -> None:
        """Set the unit's chosen exposure on the camera and read it back.

        `chosen` is CameraRegistry.get_exposure(), or None when nothing is
        chosen: the camera then keeps its own settings and only what was read
        at open is kept. A setting the camera already holds is not written.
        After the writes the config tree is fetched once; a chosen setting
        whose write was refused, or whose read-back is another value or
        gives no value (its widget not found, or found and unreadable), is
        named in exposure_unconfirmed and logged. Never
        raises: no exposure setting fails an open or a capture.
        """
        self.exposure_unconfirmed = []
        self.exposure_set = {}
        self.exposure_confirmed = {}
        wanted = {k: chosen[k] for k in EXPOSURE_KEYS if chosen and chosen.get(k) is not None}
        self.exposure_wanted = wanted
        if not wanted:
            return
        refused = self._write_exposure(wanted)
        written = {k for k in wanted if self.exposure_read.get(k) != wanted[k]}
        cfg = self._read_back_exposure()
        for key, value in wanted.items():
            problem = self._exposure_problem(key, value, refused, written, cfg)
            if problem is None:
                self.exposure_set[key] = value
                self.exposure_confirmed[key] = value
                continue
            self.exposure_unconfirmed.append(key)
            self._logger.warning(
                f"[gphoto2] {self._label}: {key} was not set to {value!r}: "
                f"{problem}; captures go on with the camera's own setting"
            )
        if self.exposure_set:
            self._logger.info(
                f"[gphoto2] {self._label}: exposure set by the unit: "
                + ", ".join(f"{k}={v!r}" for k, v in self.exposure_set.items())
            )

    def _write_exposure(self, wanted) -> set:
        """Write each wanted setting the camera does not already hold; return the keys whose write was refused."""
        refused = set()
        for key, value in wanted.items():
            if self.exposure_read.get(key) == value:
                continue
            if not self._set_config(GPHOTO2_WIDGETS[key], value):
                refused.add(key)
        return refused

    def hold_unit_exposure(self, camera_config) -> _HeldExposure:
        """Read the camera's exposure before a capture and put each setting back on its target.

        Called under the camera lock, after apply_dslr_config and before the
        shutter, for a capture in which some setting has a target
        (_exposure_targets). A setting's target is the value the capture's
        configuration carries, else the unit's choice as settle_exposure
        took it (exposure_wanted; an ISO of "Auto" is not in the
        configuration). With no target it returns at once and fetches
        nothing. The config tree is fetched once, and the
        exposure read from it is kept as exposure_read, so the device row
        reports what the camera holds. This is one more settings fetch per
        capture, per body, than a capture with no target makes, and the
        only one when every setting is on its target.

        The fetch decides, for every setting with a target, by one rule:

        - the camera holds the target: the setting is confirmed (taken out
          of exposure_unconfirmed); nothing is written.
        - the camera holds another value, or no value was read for it (the
          fetch did not find the widget, or found it and could not read it):
          the target is written, on every
          capture where this is so, and after the writes the tree is fetched
          once more and each is read back, as settle_exposure does. A
          read-back at the target confirms it; another value, a refused
          write or a failed read-back (the fetch failing, or still no value
          read for it) puts it in exposure_unconfirmed, and
          the capture goes on with what the camera holds.

        A setting was confirmed before this capture when the open's read-back
        or an earlier check read it at this target (exposure_confirmed) and it
        was not unconfirmed. exposure_read, which a settings read also
        overwrites, decides nothing. Only
        such a setting found off its target, at a value read, was changed on
        the camera; one with no value read (its widget not found, or found
        and unreadable) is unknown, not changed. A setting changed on the camera is
        named in the result's `changed`, logged, and gives the system log
        row. A setting that was unconfirmed and is written here gives no
        row, whatever the outcome. So a row marks the passage from confirmed
        to off target, once per incident.

        exposure_set decides nothing here. It is set to each target, so
        apply_dslr_config does not write a value this check keeps; it still
        writes a configuration value that differs from it.

        The result's `held` is what the camera held at the end, None for a
        setting whose value is not known: one written whose read-back
        failed or could not read it, and every setting when the first fetch
        fails (a warning is then logged and nothing is compared or written).
        """
        found = _HeldExposure()
        targets = _exposure_targets(camera_config, self.exposure_wanted)
        if not targets:
            return found
        confirmed = dict(self.exposure_confirmed)
        unconfirmed = set(self.exposure_unconfirmed)
        if self._read_back_exposure("exposure check") is None:
            self._logger.warning(
                f"[gphoto2] {self._label}: the exposure could not be read before the "
                "capture; it was not compared with the unit's"
            )
            found.held = {k: None for k in targets}
            return found
        self.exposure_set = {**self.exposure_set, **targets}
        off = {k: v for k, v in targets.items() if self.exposure_read.get(k) != v}
        # No value read for the setting (its widget not found in the tree, or
        # found and unreadable): its value is not known, so it was not changed
        # on the camera.
        unread = {k for k in off if self.exposure_read.get(k) is None}
        found.changed = {
            k: self.exposure_read.get(k) for k in off
            if k not in unread and k not in unconfirmed and confirmed.get(k) == off[k]
        }
        unknown = set()
        if off:
            refused = {k for k, v in off.items() if not self._set_config(GPHOTO2_WIDGETS[k], v)}
            cfg = self._read_back_exposure()
            if cfg is None:
                unknown = set(off)
            for key, value in off.items():
                problem = self._exposure_problem(key, value, refused, set(off), cfg)
                self._note_exposure_outcome(found, key, value, problem)
        for key, value in targets.items():
            on_target = key not in unknown and self.exposure_read.get(key) == value
            if on_target:
                self.exposure_confirmed[key] = value
                if key in self.exposure_unconfirmed:
                    self.exposure_unconfirmed.remove(key)
            else:
                self.exposure_confirmed.pop(key, None)
                if key not in self.exposure_unconfirmed:
                    self.exposure_unconfirmed.append(key)
        found.held = {k: None if k in unknown else self.exposure_read.get(k) for k in targets}
        return found

    def _note_exposure_outcome(self, found, key, value, problem) -> None:
        """Log what writing `key` back did, and fill found.set_back or not_set_back for a setting changed on the camera."""
        if key not in found.changed:
            if problem is None:
                self._logger.info(f"[gphoto2] {self._label}: {key} set to {value!r} before the capture")
            return
        if problem is None:
            found.set_back[key] = value
            self._logger.warning(
                f"[gphoto2] {self._label}: {key} had been changed on the camera to "
                f"{found.changed[key]!r}; set back to {value!r} before the capture"
            )
            return
        found.not_set_back[key] = (value, problem)
        self._logger.warning(
            f"[gphoto2] {self._label}: {key} had been changed on the camera to "
            f"{found.changed[key]!r} and was not set back to {value!r}: {problem}; "
            "captures go on with the camera's own setting"
        )

    def _read_back_exposure(self, reason: str = "exposure read-back"):
        """Fetch the config tree once and keep the exposure read from it; return the tree, or None when it cannot be read."""
        try:
            with gphoto2_init._wait_log(self.port, reason):
                cfg = self._cam.get_config()
        except Exception:
            return None
        if cfg is None:
            # No tree is not a read: what was read at open stands.
            return None
        read, choices = gphoto2_exposure._exposure_of(cfg)
        self.exposure_read = read
        self.exposure_choices = {**self.exposure_choices, **choices}
        return cfg

    def _exposure_problem(self, key, value, refused, written, cfg) -> "str | None":
        """Why a wanted setting is not confirmed on the camera, or None when it is."""
        if key in refused:
            return "the camera refused it"
        if (key in written and cfg is None) or self.exposure_read.get(key) is None:
            return "it could not be read back"
        if self.exposure_read.get(key) != value:
            return f"the camera reads {self.exposure_read.get(key)!r}"
        return None

    def _disable_autopoweroff(self):
        """Disable camera auto-power-off to prevent sleep mid-session."""
        # Canon EOS PTP widget expects a string, not an integer.
        # Try "0" first (some bodies), fall back to "Off" (others).
        if not self._set_config("autopoweroff", "0"):
            if not self._set_config("autopoweroff", "Off"):
                self._logger.debug(
                    f"[gphoto2] {self.port}: autopoweroff widget not available on {self.model}"
                )

    def _warn_if_af(self):
        """Log a warning if the lens is not in manual focus mode."""
        focusmode = self._get_config("focusmode")
        self._focus_mode = focusmode
        if focusmode and focusmode not in _MANUAL_FOCUS_MODES:
            self._logger.warning(
                f"[gphoto2] {self.port}: focusmode={focusmode!r} - "
                "on AF the camera can refuse the shutter and the capture "
                "then waits for its deadline; set the lens to MF."
            )

    def _read_body_model(self, cfg) -> "str | None":
        """The model name the body reports for itself in `cfg`, or None.

        libgphoto2's "cameramodel" widget is the PTP DeviceInfo Model string,
        which is what the body writes into its own files; "None" is
        libgphoto2's text when DeviceInfo carries no Model. Canon's "model"
        widget is not tried: on EOS it is the numeric ModelID. Any failure
        gives None and never fails the session open.
        """
        try:
            value = self._child_value(cfg, "cameramodel")
        except Exception as exc:
            self._logger.debug(f"[gphoto2] {self.port}: cameramodel not read ({exc})")
            return None
        if not isinstance(value, str):
            return None
        value = value.strip()
        if not value or value == "None":
            return None
        return value

    def _enforce_flash_off(self) -> bool:
        """Actively disable camera flash before every capture.

        Tries to set the flashmode PTP widget to 'Off'.  If the widget is
        read-only or unavailable (some bodies don't expose it), falls back to
        reading the current value and logging a warning if flash is still
        active.  Never blocks the capture - returns False when flash cannot
        be confirmed off so callers can decide.

        Flash (UV/visible) causes photochemical degradation of archival paper
        and ink.  Use stable external continuous lighting instead.
        """
        if self._set_config("flashmode", "Off"):
            self._logger.debug(
                f"[gphoto2] {self.port}: flash disabled (flashmode=Off)"
            )
            return True
        # Widget is read-only or not present - check current value
        flashmode = self._get_config("flashmode")
        if flashmode is None:
            # Camera doesn't support the widget; assume no flash
            return True
        if "off" not in str(flashmode).lower():
            self._logger.warning(
                f"[gphoto2] {self.port}: flashmode={flashmode!r} and cannot be "
                "set to Off automatically. "
                "Flash is harmful to archival materials - "
                "manually disable the flash before capturing."
            )
            return False
        return True

    # ------------------------------------------------------------------
    # Capture
    # ------------------------------------------------------------------

    def _trigger_with_retry(self, retry: int, retry_delay: float, deadline_s: float):
        """Fire the shutter, retrying only once the event queue proves it safe.

        libgphoto2's EOS trigger_capture() full-presses the shutter and can
        then fail on the half- or full-release call that follows, so a
        "busy"/-110 error from trigger_capture() does not prove no exposure
        happened - and that is just as true of the last attempt as of any
        earlier one. A long exposure's file can take far longer to land than
        any short settle delay, so every retriable trigger error - including
        one on the final attempt - is first followed by polling the event
        queue for the same capture deadline the post-trigger wait rests on:
        the recovery poll rests on exactly the same evidence as the timeout
        path, an event queue that stayed empty for the whole deadline. On a
        retriable error this polls wait_for_event() via
        self._poll_for_file(deadline_s) instead of sleeping. If a
        GP_EVENT_FILE_ADDED turns up during that window, the shutter already
        fired and its CameraFilePath is returned instead of re-triggering.
        If the window is empty and attempts remain, the trigger is retried;
        if the window is empty and this was the last attempt, the original
        error is re-raised. retry_delay is accepted for signature stability;
        it plays no part in sizing the wait.

        Returns the CameraFilePath if one was seen while waiting out a retry,
        otherwise None (the normal case - the trigger succeeded outright and
        the caller collects the file the usual way).
        """
        for attempt in range(1, retry + 1):
            try:
                with gphoto2_init._wait_log(self.port, "trigger"):
                    self._cam.trigger_capture()
                return None
            except gphoto2_init.gp.GPhoto2Error as exc:
                if not _is_busy_trigger_error(exc):
                    raise
                self._logger.warning(
                    f"[gphoto2] {self.port}: trigger busy (attempt {attempt}/{retry}): "
                    f"waiting the capture deadline for a file before retrying"
                )
                file_path = self._poll_for_file(deadline_s)
                if file_path is not None:
                    return file_path
                if attempt < retry:
                    continue
                raise


    def _poll_for_file(self, window_s: float):
        """Poll the event queue for window_s seconds; return a file if one lands.

        Used only to make a busy-trigger retry safe: if the exposure already
        happened, the event queue will show GP_EVENT_FILE_ADDED during this
        window even though trigger_capture() itself raised. Returns None if
        the window elapses with no file seen.
        """
        with gphoto2_init._wait_log(self.port, "busy capture events"):
            start = time.monotonic()
            while time.monotonic() - start < window_s:
                event_type, event_data = self._cam.wait_for_event(_EVENT_STEP_MS)
                if event_type == gphoto2_init.gp.GP_EVENT_FILE_ADDED:
                    return self._capture_file(event_data)
            return None


    def _wait_for_file_added(self, deadline_s: float, shutterspeed=None):
        """Poll the camera's event queue until a file lands, or the deadline passes.

        Returns the gp.CameraFilePath (.folder / .name) carried by the
        GP_EVENT_FILE_ADDED event. Every other event - capture complete,
        timeout, unknown - just continues the loop. The deadline is checked
        between wait_for_event() calls, each of which is bounded by
        libgphoto2's own USB timeouts, and only after a call comes back
        without an acceptable file. Paths announced before this session's
        first trigger are excluded. Any other delivered file is accepted even
        after the deadline; the deadline bounds polling, not file attribution.
        The event supplies no token that links it to the accepted trigger.

        Errors raised by wait_for_event() propagate untouched: the shutter has
        already fired by this point, so re-triggering would take a second
        photograph rather than recover the first.
        """
        start = time.monotonic()
        while True:
            event_type, event_data = self._cam.wait_for_event(_EVENT_STEP_MS)
            if event_type == gphoto2_init.gp.GP_EVENT_FILE_ADDED:
                return self._capture_file(event_data)
            elapsed = time.monotonic() - start
            if elapsed >= deadline_s:
                hint = ""
                mode = self._focus_mode
                if mode and mode not in _MANUAL_FOCUS_MODES:
                    hint = (
                        f" - focusmode={mode!r}: AF hangs capture, "
                        "flip the lens barrel switch to MF"
                    )
                raise CaptureTimeoutError(
                    f"{self.port}: no image after {elapsed:.1f}s "
                    f"(deadline {deadline_s:.1f}s, shutterspeed={shutterspeed!r})"
                    f"{hint}"
                )

    def _focus_check_timeout(self, reason: str) -> CaptureTimeoutError:
        return CaptureTimeoutError(
            f"{self.port}: no picture arrived within the focus-check deadline "
            f"of {_FOCUS_CHECK_DEADLINE_S:g}s ({reason})"
        )

    def _trigger_for_focus_check(self, shutterspeed):
        """Trigger once and collect the file within _FOCUS_CHECK_DEADLINE_S.

        The deadline runs from the trigger call to the file. A busy trigger
        is never retried: the event queue is polled for whatever is left of
        the deadline, since a busy error does not prove the shutter stayed
        shut, and a file seen there is returned. An empty queue at the
        deadline - after a busy trigger or after a clean one - raises
        CaptureTimeoutError, which the caller treats like any capture
        timeout (the session is closed). A non-busy trigger error and an
        error out of the event wait propagate as they come.
        """
        start = time.monotonic()
        try:
            with gphoto2_init._wait_log(self.port, "trigger (focus check)"):
                self._cam.trigger_capture()
        except gphoto2_init.gp.GPhoto2Error as exc:
            if not _is_busy_trigger_error(exc):
                raise
            self._logger.warning(
                f"[gphoto2] {self.port}: trigger busy on a focus check: "
                f"waiting what is left of the {_FOCUS_CHECK_DEADLINE_S:g}s "
                f"deadline for a file, with no retry"
            )
            remaining = _FOCUS_CHECK_DEADLINE_S - (time.monotonic() - start)
            file_path = self._poll_for_file(remaining)
            if file_path is None:
                raise self._focus_check_timeout(f"trigger busy: {exc}") from exc
            return file_path
        remaining = _FOCUS_CHECK_DEADLINE_S - (time.monotonic() - start)
        try:
            with gphoto2_init._wait_log(self.port, "capture events (focus check)"):
                return self._wait_for_file_added(remaining, shutterspeed)
        except CaptureTimeoutError as exc:
            # Re-worded without the "flip to MF" hint: a focus check runs on
            # AF by design.
            raise self._focus_check_timeout(
                f"shutterspeed={shutterspeed!r}"
            ) from exc


    @_close_failed_capture
    def capture(
        self,
        outpath: Path,
        retry: int = _DEFAULT_RETRY,
        retry_delay: float = _DEFAULT_SETTLE,
        focus_check: bool = False,
    ) -> tuple[float, Path]:
        """Capture one image to outpath. Returns (elapsed_seconds, actual_path).

        actual_path may differ from outpath when the camera is in RAW mode
        (extension becomes .cr2 instead of .jpg). Callers should use
        actual_path to reference the saved file.

        When imageformat is RAW, the camera produces a .cr2 file. The embedded
        full-resolution JPEG (6000x4000, 11 ms to extract) is saved alongside
        the CR2 as ``{stem}_preview.jpg`` so the existing thumbnail/review
        pipeline has a JPEG to work with.

        The shutter is triggered and the file is then collected from the
        camera's event queue under a deadline sized from the configured
        exposure, so a camera that never delivers an image raises
        CaptureTimeoutError instead of blocking the per-camera lock. Only the
        trigger is retried, on transient I/O-busy errors, and only once the
        event queue has stayed empty for that same capture deadline - a
        retriable error can follow a successful exposure, so a shorter wait
        risks re-triggering (a second photograph) while the first file is
        still on its way. A failure after the shutter has fired is raised
        as it comes.

        focus_check=True replaces that policy for one capture: one trigger
        attempt and _FOCUS_CHECK_DEADLINE_S from the trigger to the file
        (see _trigger_for_focus_check); retry and retry_delay are then
        unused.
        """
        outpath.parent.mkdir(parents=True, exist_ok=True)
        shutterspeed = self._get_config("shutterspeed")

        t0 = time.perf_counter()
        if focus_check:
            file_path = self._trigger_for_focus_check(shutterspeed)
        else:
            deadline_s = _capture_deadline_s(_parse_exposure_seconds(shutterspeed))
            file_path = self._trigger_with_retry(retry, retry_delay, deadline_s)
            if file_path is None:
                with gphoto2_init._wait_log(self.port, "capture events"):
                    file_path = self._wait_for_file_added(deadline_s, shutterspeed)

        # The captured filename tells us the actual format (.cr2 vs .jpg)
        is_raw = file_path.name.lower().endswith(".cr2")
        if is_raw:
            # Save CR2 with .cr2 extension regardless of outpath stem
            actual_outpath = outpath.with_suffix(".cr2")
        else:
            actual_outpath = outpath

        with gphoto2_init._wait_log(self.port, "capture download/save"):
            camera_file = self._cam.file_get(
                file_path.folder, file_path.name, gphoto2_init.gp.GP_FILE_TYPE_NORMAL
            )
            gphoto2_formats.atomic_write(actual_outpath, lambda tmp: camera_file.save(tmp))
        with gphoto2_init._wait_log(self.port, "captured file delete"):
            self._cam.file_delete(file_path.folder, file_path.name)
        elapsed = time.perf_counter() - t0

        # Extract embedded JPEG from CR2 for thumbnail/review pipeline
        if is_raw:
            # Function-local, as for the app config below: a module-level app
            # import from this module would be circular through capture.service.
            from app.core.paths import preview_sidecar_of

            gphoto2_formats._write_raw_preview(
                actual_outpath,
                preview_sidecar_of(actual_outpath),
                self._logger,
            )

        return elapsed, actual_outpath


    def get_info(self) -> dict:
        """Return current camera settings as a dict (for logging / future API)."""
        keys = [
            "focusmode", "capturetarget", "reviewtime",
            "iso", "shutterspeed", "aperture", "imageformat", "flashmode",
            "whitebalance",
        ]
        return {k: self._get_config(k) for k in keys}

    def close(self):
        """Close the session; its libgphoto2 lines are kept for no camera.

        Every close runs unattributed: by then the position may already be
        published for the body that replaced this session's. The last
        reference to the camera is dropped inside the same block, because
        its destruction (gp_camera_unref) logs too.
        """
        if self._cam is not None:
            with camera_log_lines.unattributed():
                cam, self._cam = self._cam, None
                try:
                    with gphoto2_init._wait_log(self.port, "session close"):
                        cam.exit()
                except Exception:
                    pass
                finally:
                    del cam
            self._logger.info(f"[gphoto2] Closed session: {self.model} on {self.port}")


_EventReader = _PTPSession
