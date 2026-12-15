"""
python-gphoto2 backend for DSLR cameras (Canon EOS, etc.).

Uses persistent PTP sessions for ~1.3s capture times.

Key design decisions:
  - Sessions opened once and kept alive between captures - no reconnect overhead.
  - capturetarget=Internal RAM, reviewtime=None, autopoweroff=0 applied at init.
  - Port map built lazily from gp.Camera.autodetect(); rebuilt automatically on
    session failure (handles USB re-enumeration after camera power-cycle).
  - Camera index means a body, not a position in autodetect(): the first
    serial read at an index pins that index to that body, and only an
    explicit rescan() may drop or move a pin. See GPhoto2Backend's thread
    safety note and _build_port_map().
  - Flash guard: disables camera flash (flashmode=Off) at session open and before
    every capture. Flash (UV/visible) causes photochemical degradation of archival
    paper and ink - use external continuous lighting instead.
  - Focus mode detection: warns if lens is not in MF (on AF the camera can refuse
    the shutter, and the capture then waits for its deadline).
  - Bounded capture: trigger_capture() then a stepped wait_for_event() loop
    instead of one blocking capture() call. The deadline scales with the
    configured exposure and is checked between libgphoto2 calls, each of which
    is bounded by libgphoto2's own USB timeouts. A capture that passes the
    deadline closes the session, so the next call re-opens it.

Tested with: Canon EOS 1500D x 2, USB 2.0, Raspberry Pi.

ISO, shutter speed, aperture, white balance and image format are applied
from CameraConfig before each capture, through the `iso`, `shutterspeed`,
`aperture`, `whitebalance` and `imageformat` PTP widgets
(_PTPSession.apply_dslr_config).

The unit's exposure (capture.exposure) is set on every session when it
opens, and read back (_PTPSession.settle_exposure): white balance, ISO,
shutter speed and aperture, as an administrator chose them, the same for
both bodies. The session also reads each of those four widgets' own list of
choices then, which the device rows carry and the set-up offers. When the
choice cannot be read at open (the camera registry refuses writes while the
projects drive is absent), each capture reads it again, and sets it on the
camera once it is read. A value the
camera refuses, or reads back with another value, is logged and named in the
device row's `exposure.unconfirmed`; the capture goes on with what the
camera holds. A capture writes one of those values again when it differs
from the one the session last set, and also when the camera no longer
holds it: someone changed it on the body's own dial or menu while the
session stayed open. This check is made for every setting with a target,
the value the capture's configuration carries, else the unit's choice as
the session took it at open; a capture with no target makes none. So a
session that opened while the projects drive was absent, and read no
choice, still checks the values its captures carry once the drive is back.
Before the shutter the session reads the camera's exposure once and sets
such a value back (_PTPSession.hold_unit_exposure); the capture records
what the camera held, and a system log row names what was changed and set
back (GPhoto2Backend.capture_image). When the fetch finds a setting's
widget but cannot read it, the value is unknown: the setting is not counted
as changed, and is written and read back as an off-target one is.

Known limits of that check. A setting whose value Captua could not read
before the shutter is recorded as None, and a capture's manifest record
shows it as it shows a setting left to the camera (white_balance absent,
the others null), so the manifest does not tell the two apart. When every
check's fetch fails, a value changed on the body is not set back, no row is
written, and the device row goes on showing the value last read. The check
is made once, before the first trigger. When a trigger answers busy, the
session waits the capture deadline (15 s plus twice the exposure) for a
file and, if none arrives, triggers again, up to three attempts in all,
without reading the exposure again; a value changed on the body during
that wait is not set back for that capture, and the value the check read
is recorded for it.

The capture format chosen for a body is stored in the camera registry under the
body's hardware id (the entry's "image_format", as on CHDK). The settings route
sets it on the camera and stores it, and succeeds only when both hold. A
session reads the stored format once, at open, and sets it on the camera unless
the camera already holds it. A capture resolves the format under the camera
lock, for the body its session holds: the one its configuration names, else the
stored one; a named format is written only while a stored one is held
(GPhoto2Backend.capture_image); the format is written only when it differs from
the one the session last set, and a capture whose file is of the other type
clears that memory, so the next capture writes it again. A capture whose
configuration sets image_format_required (a quick scan, in JPEG) is the
exception: the camera's value is read, and unless it is the required one the
body must have a stored format (one it holds is adopted first when the
adoption accepts it); the required one is written, and the value read written
back before the lock is released. A write-back that does not succeed leaves
the session closed and dropped, so the next open sets the stored format
(GPhoto2Backend.capture_image, _require_format_locked). When nothing
is stored for a body whose identity is known, a format the camera holds at open
is adopted (see GPhoto2Backend._adopt_format).

Two connected bodies that answer one serial are not told apart before both
have been read, so the first of them to open may be given the format stored
under that serial. Canon bodies have distinct serials.

Each camera's recent libgphoto2 log lines are kept and written to the log
directory when a capture fails or times out (camera_log_lines, which says how
lines are attributed and bounded); CAMERA_LOG_LINES switches it off.

A native init that never returns keeps the init gate until the process
exits (NEH-418). Nothing restarts the backend and the init is not
abandoned. Once the gate has been held for _INIT_HUNG_S, every caller that
would wait on that init is answered at once with CameraNotAnsweringError,
which names the camera: an open of the other body that times out on the
gate, and a wait for a camera lock the stuck thread holds (_CameraLock);
list_devices reports that camera's row with not_answering. The other
body's open session keeps working. A stuck init inside counted camera work
is left out of app.core.unit_activity's count (_stuck_camera_work), so a
restart the operator asks for is not refused because of it.

A Canon body whose init fails with a transport error is reset and tried
again, at most _RESET_LIMIT times per USB socket until a body there opens
(_init_with_reset, NEH-499). Once those resets are used up, a transport
init error on a body still on its port is raised as CameraNotAnsweringError
for that camera (_init_camera), and list_devices reports its row with
not_answering, as for a hung init. The mark is not stored: each listing
tries the body again, so the row is clear once the body opens.

This module holds GPhoto2Backend itself: its constructor, its camera log
lines and cleanup, and the system log and camera registry helpers the
constructor hands on. The class takes its other methods from mixins in
sibling modules: gphoto2_port_map (the index pins and the port map),
gphoto2_sessions (port claims, sessions, is_camera_connected),
gphoto2_capture (capture_image and its capture format), gphoto2_listing
(list_devices and rescan), gphoto2_preview (live preview) and
gphoto2_settings (camera settings, the stored capture format, the unit's
exposure, capabilities). _PTPSession is in gphoto2_ptp_session; opening a
body (the python-gphoto2 module, the init gate, init back-off, USB reset,
camera locks) is in gphoto2_init; the remaining helpers are in
gphoto2_formats, gphoto2_exposure and gphoto2_ports.

Its tests are among backend/tests/unit/test_gphoto2_*.py; run them from
backend/ with `python -m pytest tests/unit/test_gphoto2_*.py -m "not camera"`.

Version: 0.5.0
"""

import threading

from .base import CameraBackend
# Re-exported below for the callers that import it from here (app/api/cameras.py,
# tests/unit/test_test_capture_route.py). The class itself is shared, so a CHDK
# timeout and a DSLR timeout are one class and take the same route out.
from .errors import CaptureTimeoutError
from . import camera_log_lines, gphoto2_init, gphoto2_ptp_session
from .gphoto2_port_map import _PortMapMixin
from .gphoto2_sessions import _SessionMixin
from .gphoto2_capture import _CaptureMixin
from .gphoto2_listing import _ListingMixin
from .gphoto2_preview import _PreviewMixin
from .gphoto2_settings import _SettingsMixin


def _write_system_log(*, level: str, action: str, subject: str, detail: str) -> None:
    """Write one row to the system log in a session of its own; never raises.

    Function-local imports: app.core.db reaches the app configuration, and a
    module-level import from this module would be circular through
    capture.service.
    """
    try:
        from app.core import audit
        from app.core.db import SessionLocal

        db = SessionLocal()
        try:
            audit.log_event(
                db, level=level, category="capture", action=action,
                subject=subject, detail=detail,
            )
        finally:
            db.close()
    except Exception:
        pass


def _open_camera_registry():
    """Open the camera registry at its default path.

    Function-local import: capture.camera_registry reaches capture.service,
    which builds this backend, so a module-level import would be circular.
    """
    from capture.camera_registry import CameraRegistry

    return CameraRegistry()


class GPhoto2Backend(
    _PortMapMixin, _SessionMixin, _CaptureMixin, _ListingMixin, _PreviewMixin,
    _SettingsMixin, CameraBackend,
):
    """
    DSLR camera backend using python-gphoto2 with persistent PTP sessions.

    Activate by setting CAMERA_BACKEND=gphoto2 in the environment / .env.

    Thread safety:
      - One threading.Lock per camera index serialises concurrent capture calls.
      - The port map is protected by a separate map_lock, and so are the two
        pieces of identity state it is built from: the pins (index -> body
        serial, for the life of the process) and the serial cache (usb port
        -> body serial, learned whenever a serial is read on a port and
        pruned of every port an autodetect no longer reports).
      - Lock order is camera lock(s) then map_lock, never the reverse. Two
        camera locks are only ever held together through the non-blocking
        try in the ownership rule (a port may not be opened under one index
        while a cached session under another index still holds it), so that
        pairing cannot deadlock.
      - A serial is published to the cache only after the PTP claim that read
        it has been released: a brief identification read caches after
        cam.exit() returns, and a session that contradicted its pin caches
        after its session has been closed. Anything else would let another
        thread act on an identity while the body was still claimed.
    """

    # Set in __init__; None for a backend built without it.
    _log_lines = None
    _camera_log_dir = None

    def __init__(self, logger):
        if not gphoto2_init._GP_AVAILABLE:
            raise RuntimeError(
                "The cameras are unavailable: camera support (python-gphoto2) is not installed on this unit. Ask the administrator."
            )
        super().__init__(logger)
        # camera_index -> (model_name, usb_port)
        self._port_map: dict[int, tuple[str, str]] = {}
        # the map last written to the log (None before the first build), so
        # only changes are logged; read and written under _map_lock
        self._logged_port_map: "dict[int, tuple[str, str]] | None" = None
        # camera_index -> body serial, for the life of the process and, via
        # the bindings file, across restarts
        self._pins: dict[int, str] = {}
        # the serials seeded from the bindings file, until the first complete
        # identification settles whether any of those bodies is still here
        self._seeded_serials: set[str] = set()
        # the indices a rescan has emptied and the serials it has unpinned in
        # this process; a save that merges an unread bindings file never
        # restores a pin on one of them (see _save_pins)
        self._released_indexes: set[int] = set()
        self._released_serials: set[str] = set()
        # usb port -> body serial, as last read on that port
        self._serial_by_port: dict[str, str] = {}
        # A role belongs to the last identity read on this published port.
        self._roles_by_port: dict[str, tuple[str, str]] = {}
        self._usb_attachments = {}
        # usb port -> (abilities model, serial or "", body's own model) as
        # read by the last session opened on that port. It outlives the
        # session, so a capture's model lookup that lands after the session
        # was closed still names the body as the camera does; camera_model
        # returns it only while the port map and the serial cache still
        # describe the same body. Pruned with the serial cache.
        self._body_model_by_port: dict[str, tuple[str, str, str]] = {}
        # the last autodetect() result, so the map can be rebuilt against new
        # identity knowledge without a second USB enumeration
        self._last_detected: list[tuple[str, str]] = []
        # _monotonic() at the last autodetect(), or None before the first;
        # written by _build_port_map under _map_lock
        self._last_scan_at: "float | None" = None
        # camera_index -> open _PTPSession
        self._sessions: dict[int, gphoto2_ptp_session._PTPSession] = {}
        # camera_index -> (session, the failed preview attempts on it after
        # the latest good attempt at the index, as (attempt number, start
        # time) pairs, the first and last start time of the run that spans
        # the window once one has been found, or None); read and written
        # under _preview_record_lock (see _note_preview_failure)
        self._preview_failures: dict[
            int,
            tuple[
                gphoto2_ptp_session._PTPSession,
                list[tuple[int, float]],
                "tuple[float, float] | None",
            ],
        ] = {}
        # the number of the last attempt on any session (_preview_attempt)
        self._preview_attempts = 0
        # camera_index -> the number of the latest attempt that used the
        # session at that index successfully (_end_preview_failure_run_at)
        self._preview_good_attempt: dict[int, int] = {}
        # guards _preview_failures, _preview_attempts and
        # _preview_good_attempt alone, so a poll that cannot have the camera
        # lock can still record its failure; it may be taken with a camera
        # lock held, and no other lock is taken while it is held
        self._preview_record_lock = threading.Lock()
        # usb port -> the index that currently holds a PTP claim on it. This
        # is the record of what is claimed *now*, which self._sessions is not:
        # a session claims its body before it is stored and is popped before
        # its exit() returns, and a brief read never appears there at all.
        self._claimed_ports: dict[str, int] = {}
        # per-camera lock for capture serialisation
        self._session_locks: dict[int, threading.Lock] = {}
        self._map_lock = threading.Lock()
        # True from a bus scan in is_camera_connected() that raised until the
        # next one there that completes, so a run of failed scans is logged
        # once; read and written under _map_lock
        self._scan_failing = False
        # serialises rescan() so overlapping snapshots publish in order
        self._rescan_lock = threading.Lock()
        # serialises saves of the bindings file, snapshot and write together
        self._save_lock = threading.Lock()
        # Opens the camera registry, where a body's stored capture format
        # lives. It is opened at a session open and for a store, never for a
        # capture or a settings read, which use the session's stored_format.
        # A test replaces it; a factory that returns None means no registry,
        # and a format is then kept on the session only.
        self._registry_factory = _open_camera_registry

        # Writes a row to the system log (_write_system_log); a test replaces it.
        self._system_log = _write_system_log
        # Each camera's recent libgphoto2 log lines, or None when switched off.
        self._log_lines, self._camera_log_dir = self._start_camera_log_lines()
        self._load_pins()

    def _start_camera_log_lines(self):
        """The process recorder and its directory, or (None, None) when off
        or when the gphoto2 module has no log callback API.

        Read like the other settings here, function-locally: a test process
        with no app config keeps the lines on and writes them nowhere.
        """
        enabled, log_dir = True, None
        try:
            from app.core.config import settings

            enabled = bool(getattr(settings, "CAMERA_LOG_LINES", True))
            log_dir = settings.log_dir / camera_log_lines.DIR_NAME
        except Exception:
            pass
        if not enabled:
            return None, None
        recorder = camera_log_lines.RECORDER
        try:
            if not recorder.install(gphoto2_init.gp):
                # No libgphoto2 log API: no lines arrive, so none are kept.
                return None, None
        except Exception as exc:
            self.logger.warning(
                f"[gphoto2] the libgphoto2 log callback was not registered ({exc!r})"
            )
            return None, None
        return recorder, log_dir

    def _write_camera_log_lines(self, camera_index: int, session, exc) -> None:
        """Write camera_index's recent lines after a failed capture; never raises."""
        if self._log_lines is None or self._camera_log_dir is None:
            return
        try:
            # The identity known for the position now: the session's serial,
            # else the one the position's occupant was last known by.
            body = (getattr(session, "serial", "") or None) or \
                self._log_lines.occupant_serial(camera_index)
            reason = (
                "capture timed out" if isinstance(exc, CaptureTimeoutError)
                else f"capture failed ({type(exc).__name__})"
            )
            self._log_lines.write_failure(
                self._camera_log_dir, camera_index, body, reason, self.logger
            )
        except Exception as write_exc:
            self.logger.warning(
                f"[gphoto2] Camera {camera_index}: the camera log lines were not "
                f"written ({write_exc!r})"
            )

    def cleanup(self):
        """Close all open PTP sessions and forget every learned identity."""
        for idx in list(self._sessions.keys()):
            try:
                self._close_session(idx)
            except Exception as exc:
                self.logger.warning(
                    f"[gphoto2] cleanup: error closing session {idx}: {exc}"
                )
        with self._map_lock:
            # In-memory state only. The bindings file is deliberately left
            # exactly as it is: it is what the next run seeds from, and a
            # shutdown is not the operator telling us they have re-cabled the
            # rig. Rewriting or deleting it here would throw away the left/
            # right assignment on every restart, which is the whole point of
            # persisting it.
            self._pins.clear()
            self._serial_by_port.clear()
            self._body_model_by_port.clear()
            self._roles_by_port.clear()
            self._seeded_serials.clear()
        self.logger.info("[gphoto2] All sessions closed.")
