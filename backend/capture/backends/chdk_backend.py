"""
CHDK backend for Canon compacts running the CHDK firmware add-on.

Talks to the bodies over PTP/USB through pychdk. Activate it by setting
CAMERA_BACKEND=chdk in the environment / .env.

Page parity, not a side of the table
------------------------------------
A compact has no left and right. What it has is a page parity, written on its
own card as ``A/OWN.TXT``: ODD or EVEN says which pages that body shoots. The
mapping to a camera index is fixed and direction-agnostic - EVEN is index 0,
ODD is index 1 - and which parity the operator sees on the left is the
kiosk's swap toggle, so a right-to-left volume needs nothing from here.

Identity is the other half of that file. pyusb reads a USB serial from some
bodies and not others, so the card may carry a second line, ``id=<hex>``, and
a body with neither is provisional: listed and previewable, but refused for
capture until the side route gives it one, and never written to the registry.

Locks belong to a body, not to an index. A rescan or a side assignment moves
a body between indices, so a lock keyed by index would be held on one body
and released on another. Each body carries its own; the map of which body
holds which index is guarded separately, and is never held while waiting on a
body's lock.

The backend is split by concern. This module holds ChdkBackend itself:
its __init__, the map from camera index to body, the CameraBackend calls
that resolve an index to a body under its lock (_in_use,
_retry_once_if_gone), and cleanup. ChdkBackend takes the rest of its methods
from mixins in sibling modules:

  chdk_enumeration   opening and closing bodies, and enumeration
  chdk_side          the parity file on the card, and assign_side
  chdk_capture       still capture, the picture checks and the drain
  chdk_live_view     the live view decoder, and capture_preview
  chdk_record_mode   ALT mode, the switch to record mode, the camera's clock
  chdk_open_settings the settings set on opening and the unit's exposure
  chdk_zoom          optical zoom
  chdk_focus         focus lock
  chdk_image_format  the capture format chosen per body
  chdk_keepalive     the idle keep-alive thread
  chdk_wire          pychdk, the waits and clock reads, and the Lua scripts

The exceptions are in chdk_errors, and the per-body state in chdk_body.

Its tests are in backend/tests/unit (test_chdk_*.py, test_camera_kind.py,
test_unit_exposure.py); run them with pytest from backend/.

Version: 0.5.0
"""

import contextlib
import threading

from .base import CameraBackend, normalise_camera_model
from . import chdk_wire
from .chdk_capture import ChdkCaptureMixin, _IMAGE_FORMATS
from .chdk_enumeration import ChdkEnumerationMixin
from .chdk_errors import (
    _BodyGoneError, CameraMovedError, _IdentityChangedError,
)
from .chdk_focus import ChdkFocusMixin
from .chdk_image_format import ChdkImageFormatMixin
from .chdk_keepalive import ChdkKeepaliveMixin
from .chdk_live_view import ChdkLiveViewMixin
from .chdk_open_settings import ChdkOpenSettingsMixin
from .chdk_record_mode import ChdkRecordModeMixin
from .chdk_side import ChdkSideMixin
from .chdk_wire import ChdkWireMixin
from .chdk_zoom import ChdkZoomMixin


def _attached_usb_keys():
    """(bus, device number) of every attached Canon PTP device.

    pychdk's list_devices reads each device's USB serial, which is a string
    descriptor request sent to the camera. This reads only the device and
    configuration descriptors through pychdk's own find_ptp_devices, and
    libusb answers those from what the host read at enumeration, without a
    request to the device. A test replaces the backend's _presence_scan.
    """
    from pychdk.usb_transport import CANON_VENDOR_ID, find_ptp_devices

    return [
        (device.bus, device.address)
        for device in find_ptp_devices(vendor_id=CANON_VENDOR_ID)
    ]


def _start_thread(target, name):
    """Start a daemon thread running target. A test replaces this."""
    thread = threading.Thread(target=target, name=name, daemon=True)
    thread.start()
    return thread


def _open_camera_registry():
    """Open the camera registry at its default path.

    An error opening it propagates; _stored_zoom_step catches it and
    _store_zoom_step does not. Function-local import: capture.camera_registry reaches capture.service,
    which builds this backend, so a module-level import would be circular.
    """
    from capture.camera_registry import CameraRegistry

    return CameraRegistry()


class ChdkBackend(
    ChdkEnumerationMixin,
    ChdkSideMixin,
    ChdkCaptureMixin,
    ChdkLiveViewMixin,
    ChdkRecordModeMixin,
    ChdkOpenSettingsMixin,
    ChdkZoomMixin,
    ChdkFocusMixin,
    ChdkImageFormatMixin,
    ChdkKeepaliveMixin,
    ChdkWireMixin,
    CameraBackend,
):
    """Camera backend for Canon compacts under CHDK, over pychdk.

    Thread safety:
      - Every body carries its own lock, and everything that talks to that
        body holds it: capture, preview, the card read, and closing it.
        pychdk assumes one thread per device, and a dual capture runs one
        thread per index. The lock is re-entrant, because an operation that
        fails drops the body it is already holding.
      - A camera index is not an identity. An operation resolves its index to
        a body, and resolves it again once it has the lock, because a rescan
        or an assignment in between moves bodies from index to index; one
        that finds the index means another body now is refused rather than
        run on the wrong camera.
      - A body leaves the map only after its device is closed, so its port
        never looks free while a claim on it is still open.
      - A new layout is published while every open body is held, so it never
        lands under a capture that is running on the index it is about to
        change.
      - _map_lock guards which bodies are open and which index each holds.
        It is taken for short reads and for the one moment a new layout is
        published, never while waiting on a body's lock, so a capture that
        holds a body for thirty seconds never blocks an enumeration's view
        of the other one.
      - _layout_lock serialises whole enumerations, side assignments and
        cleanup - everything that opens bodies, closes them all, or changes
        where they belong - so two of them cannot open the same body twice,
        publish their layouts out of order, both decide a parity is free and
        both write it, or leave a body open behind a shutdown.
      - Lock order is _layout_lock, then a body lock, then _map_lock. No path
        takes _map_lock and then waits for a body.
    """

    # How often the preview rate is reported, in frames. The bench needs
    # frames per second without a stopwatch, and a line per frame would bury
    # everything else in the log.
    _FRAME_LOG_INTERVAL = 100

    def __init__(self, logger):
        if not chdk_wire._PYCHDK_AVAILABLE:
            raise RuntimeError(
                "pychdk is not installed. Add it to pixi.toml and "
                "requirements.txt, or set CAMERA_BACKEND to another backend."
            )
        super().__init__(logger)
        # (usb bus, usb address) -> _ChdkBody, for every body that is open
        self._bodies: dict = {}
        # camera index -> the key of the body holding it
        self._indices: dict = {}
        # the bodies evicted by a failure: their return is logged as the
        # recovery it is, and until the next scan has looked for them their
        # index is worth re-enumerating for
        self._evicted: set = set()
        # whether the bus has been looked at even once
        self._scanned = False
        self._map_lock = threading.Lock()
        # Held for a whole enumeration, and for a side assignment, which is a
        # check against the layout followed by a write that changes it.
        # Re-entrant so an assignment can republish through rescan() without
        # handing the lock over in between.
        self._layout_lock = threading.RLock()
        # Opens the camera registry, where a body's stored zoom step lives.
        # A test replaces it; a factory that returns None means no registry,
        # so nothing is read or stored.
        self._registry_factory = _open_camera_registry
        # hardware id -> the capture format chosen for that body (one of
        # _IMAGE_FORMATS, or None for none), guarded by _map_lock. The
        # registry holds the choice; this is its cache, filled from the
        # registry the first time an enumeration finds the body and written
        # through by apply_dslr_settings. Keyed by identity, so a rescan that
        # moves a body to another index, or drops and reopens it, keeps its
        # choice. Nothing is sent to the camera.
        self._image_formats: dict = {}
        # Held across a capture format's registry read or write and the cache
        # update that goes with it, so the last request to write the registry
        # is the last to set the cache, and a load never caches a value older
        # than one a request has set. Its own lock rather than the body's: the
        # body's lock is held through a capture, and a settings request must
        # not wait for one. Taken before _map_lock, never while holding a
        # body's lock or _map_lock.
        self._image_format_lock = threading.Lock()
        # The idle keep-alive (see _KEEPALIVE_INTERVAL_S). The thread lives as
        # long as the backend: started here, stopped and joined by cleanup.
        self._keepalive_stop = threading.Event()
        # The presence scan, and the (bus, device number) of every body the
        # keep-alive has tried to open and of every body evicted after a
        # failure, guarded by _map_lock. Each tick drops the addresses no
        # longer on the bus.
        self._presence_scan = _attached_usb_keys
        self._keepalive_tried: set = set()
        self._presence_failing = False
        self._keepalive_thread = _start_thread(
            self._keepalive_loop, "chdk-keepalive"
        )

    # ------------------------------------------------------------------
    # Bodies
    # ------------------------------------------------------------------

    def _body_at(self, camera_index):
        """The body holding this index right now, or None."""
        with self._map_lock:
            key = self._indices.get(camera_index)
            return self._bodies.get(key) if key is not None else None

    def held_zoom(self, camera_index):
        """The zoom state held for the body at this index, without talking to the camera; None when no body holds it.

        `{"zoom_step": step}`, the step the body last confirmed (None until
        known). Read by the colour card check (app.core.colour_card).
        """
        body = self._body_at(camera_index)
        return {"zoom_step": body.zoom_step} if body is not None else None

    def camera_model(self, camera_index):
        """The model of the body holding this index.

        _ChdkBody.model starts as the table's name for the product id, else
        the USB product string, else the product id label, read once in
        _open_body. The EXIF model of each saved picture replaces it after
        every capture (_take_model_from_picture). Nothing here
        talks to the camera or scans the bus: an index no open body holds,
        including every index before the first scan, is None.
        """
        body = self._body_at(camera_index)
        return normalise_camera_model(body.model) if body is not None else None

    # ------------------------------------------------------------------
    # CameraBackend interface
    # ------------------------------------------------------------------

    def is_camera_connected(self, camera_index: int = 0) -> bool:
        """Is a body holding this index, with its device still open?

        The first question enumerates, because a process that has not yet
        listed its devices would otherwise report a working rig as absent and
        refuse every capture. After that it reads what the last scan found,
        with one exception: an index that is empty because a failure dropped
        the body is worth one more look, so a body that broke off
        mid-conversation comes back by itself rather than waiting for someone
        to press rescan. That costs one enumeration per failure, not one per
        question - a scan that does not find the body stops hoping for it.
        """
        try:
            with self._map_lock:
                unscanned = not self._scanned
                missing = camera_index not in self._indices
                dropped = bool(self._evicted)
            if unscanned or (missing and dropped):
                self._enumerate(reread=False)
            body = self._body_at(camera_index)
            return body is not None and bool(body.device.is_connected)
        except Exception as exc:
            self.logger.error(f"[chdk] is_camera_connected({camera_index}): {exc!r}")
            return False

    @contextlib.contextmanager
    def _in_use(
        self, camera_index, operation, refuse_unusable, expect_identity=None
    ):
        """Hold the body at this index, having checked it is still that body.

        Resolving an index to a body and acquiring that body's lock are two
        moments, and a rescan or a side assignment in between moves bodies
        from index to index. So the index is resolved a second time once the
        lock is held: if it no longer means this body, the operation is
        refused rather than run on the camera that took its place, which
        would file one page as the other with nothing to show for it
        afterwards.

        The refusal rules are read inside the lock for the same reason - a
        second body can arrive on this one's parity while a capture waits -
        and only for the operations they apply to. A preview is not one of
        them: an operator has to be able to aim a body that may not yet
        capture.

        Args:
            camera_index: Which body, as the device list numbers them.
            operation: Named in the message when the body has moved.
            refuse_unusable: Apply the capture refusal rules.
            expect_identity: Set only for a retry. The hardware id the body
                must have, checked on the body actually locked, after the
                lock is taken.

        Yields:
            The body, with its lock held.

        Raises:
            CameraMovedError: The index means another body now.
            RuntimeError: No body at the index, its device has gone, or it
                may not be used for this.
        """
        body = self._body_at(camera_index)
        if body is None:
            raise RuntimeError(
                f"Camera {camera_index} is not connected. Detected indices: "
                f"{sorted(self._indices)}."
            )
        with body.lock:
            current = self._body_at(camera_index)
            if current is None:
                # The body did not move; it went. A failing operation on
                # another thread drops the body it was using, and that is
                # what this looks like from here.
                raise RuntimeError(
                    f"Camera {camera_index} is not connected: {body.port} was "
                    f"dropped while this {operation} was waiting for it."
                )
            if current is not body:
                raise CameraMovedError(
                    f"Camera {camera_index} is no longer {body.port}; the "
                    f"cameras were re-laid out while this {operation} was "
                    "waiting, so it was refused rather than run on the wrong "
                    "body. Reload the device list and try again."
                )
            if expect_identity is not None and body.hardware_id != expect_identity:
                raise _IdentityChangedError(
                    f"Camera {camera_index} is {body.port}, which is not the "
                    f"body ({expect_identity}) this {operation} was retried for"
                )
            if not body.device.is_connected:
                raise RuntimeError(
                    f"Camera {camera_index} ({body.port}) is no longer "
                    "connected."
                )
            if refuse_unusable:
                refusal = self._row_error(body)
                if refusal:
                    raise RuntimeError(
                        f"Camera {camera_index} may not capture: {refusal}"
                    )
            try:
                yield body
            finally:
                # Whatever the operation sent, it was traffic to the body,
                # and the keep-alive leaves the body alone for an interval.
                self._note_traffic(body)

    def _retry_once_if_gone(self, camera_index, operation, run):
        """Run `run(expect_identity)`; if its body had left the bus, retry once.

        A camera that restarts with its USB cable connected leaves the bus
        and returns at a new device number. The first request after that
        fails on the old session with ENODEV, after which the body has been
        dropped. This rescans once, and when the body now at the index has the
        same hardware identity as the one that failed, runs `run` once more,
        passing that identity so the retry checks it again on the body it
        locks (a layout can be published between this check and the lock).

        The first error is raised when there is no identity, when the rescan
        fails, when the body at the index is not the same one, when the
        locked body is not the same one, and when the retry fails with
        another _BodyGoneError. Any other exception from the retry
        propagates as itself. No lock is held here: the failed body's lock
        was released when `run` raised.
        """
        try:
            return run(None)
        except _BodyGoneError as gone:
            if gone.identity is None:
                raise
            self.logger.info(
                f"[chdk] camera {camera_index}: {operation} failed because "
                f"the body left the bus; rescanning once for {gone.identity}"
            )
            try:
                self.rescan()
            except Exception as exc:
                self.logger.error(
                    f"[chdk] camera {camera_index}: rescan after a body left "
                    f"the bus failed: {exc!r}"
                )
                raise gone
            current = self._body_at(camera_index)
            if current is None or current.hardware_id != gone.identity:
                self.logger.info(
                    f"[chdk] camera {camera_index}: not retrying {operation}, "
                    f"{gone.identity} is not the body at that index now"
                )
                raise gone
            self.logger.info(
                f"[chdk] camera {camera_index}: retrying {operation} on "
                f"{current.port}"
            )
            try:
                return run(gone.identity)
            except (_BodyGoneError, _IdentityChangedError):
                raise gone

    # capture_image() takes body_identified (NEH-404); capture.service passes
    # it only to a backend class that sets this.
    identifies_bodies_at_capture = True

    def supports_streaming(self) -> bool:
        return False

    def supports_live_adjustment(self) -> bool:
        return False

    def get_capabilities(self) -> dict:
        return {
            "live_preview": True,
            "continuous_preview": False,
            "focus_control": False,
            "live_controls": False,
            "zoom": False,
            "zoom_steps": True,
            "focus_lock": True,
            "autofocus_calibration": False,
            "dslr_settings": False,
            "image_formats": list(_IMAGE_FORMATS),
        }

    def get_backend_name(self) -> str:
        return "chdk"

    def held_body_count(self) -> "int | None":
        """How many bodies this backend holds open, read from its map; nothing is sent to a camera, and nothing waits.

        The lock is only tried: when it is taken, the count last published
        with the map is given (None before the first).
        """
        if not self._map_lock.acquire(blocking=False):
            return getattr(self, "_published_body_count", None)
        try:
            count = len(self._bodies)
            self._published_body_count = count
            return count
        finally:
            self._map_lock.release()

    def cleanup(self):
        """Close every open body, waiting for whatever is using it.

        When this returns, nothing is open. Two things are needed for that to
        be true rather than merely likely. It runs under the layout lock, so
        an enumeration cannot be in flight across it - a snapshot of the map
        taken here would otherwise miss a body that arrived while cleanup
        waited behind a capture, and leave it mapped with a live claim under
        a line saying every camera was closed. And it drains the map rather
        than walking a copy of it, so the invariant is enforced by the loop
        instead of assumed: nothing can add a body while the layout lock is
        held, and each close removes the one it closed.

        Each body is dropped by its own close, for the same reason as
        everywhere else: emptying the map first would let a capture keep
        shooting a camera that was already being closed.

        The backend stays usable afterwards. Forgetting that the bus was ever
        scanned is part of that: the next question about a camera looks at
        the hardware again rather than reporting the rig it has just closed
        as absent.

        The keep-alive thread is stopped first, and not started again: an
        idle body of a backend that has been cleaned up gets no keep-alive.
        shutdown_backend drops the backend after this, and the next one
        built starts its own.
        """
        self._stop_keepalive()
        with self._layout_lock:
            while True:
                with self._map_lock:
                    bodies = list(self._bodies.values())
                if not bodies:
                    break
                for body in bodies:
                    self._close_body(body, "backend cleanup")
            with self._map_lock:
                self._scanned = False
                self._evicted.clear()
        self.logger.info("[chdk] all cameras closed.")
