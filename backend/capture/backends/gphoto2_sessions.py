"""Claiming ports and opening sessions in the gphoto2 backend (_SessionMixin).

A port is claimed for one index at a time; a session is opened on it, the
body identified against its pin, and kept until it fails or the body moves.
is_camera_connected answers from the published port map while it is
current. GPhoto2Backend inherits these methods.

Its tests are among backend/tests/unit/test_gphoto2_*.py; run them from
backend/ with `python -m pytest tests/unit/test_gphoto2_*.py -m "not camera"`.

Version: 0.5.0
"""

import contextlib

from .errors import CameraNotConnectedError
from .gphoto2_ports import CameraIdentityError, _hardware_id, _reread_session_serial
from .gphoto2_init import (
    _OPEN_HOLDER_LABELS,
    _OPEN_INDEX,
    _OPEN_LABELS,
    _OPEN_POLICY,
    _PortClaimedError,
    _PortMoved,
    _WAIT_LOG,
    _init_camera,
    _one_reset_call,
)
from .gphoto2_ptp_session import _EventReader
from . import camera_log_lines, gphoto2_init, gphoto2_ports, gphoto2_ptp_session


class _SessionMixin:
    """GPhoto2Backend's port claims, sessions and connection checks."""

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------

    def _session_matches_map(
        self, camera_index: int, may_scan: bool = True
    ) -> "gphoto2_ptp_session._PTPSession | None":
        """Return the cached session for camera_index if the current map still backs it.

        Reads the port map fresh on every call - via self._port_map_for(), so
        with may_scan False an empty map after a completed scan is not
        rebuilt by a bus scan - rather than accepting a map the
        caller copied earlier, because
        _refresh_port_map() can publish a new map at any time, outside
        _rescan_lock, and a caller's snapshot can predate that publish. A
        session validated against a stale snapshot could be closed for no
        longer matching a map that was already out of date, or kept alive
        past a publish that actually invalidated it.

        A session is usable only while it is open and the current port map
        still puts the same model on the same port at that index. A cached
        session that fails either test is dead weight holding a PTP claim on
        a body that has moved or gone, so it is closed here and None is
        returned; the caller then treats the index as having no session.
        Callers must hold the per-camera lock for camera_index, since closing
        a session and the reads that follow must not interleave with a
        capture, preview or open on the same body.
        """
        session = self._sessions.get(camera_index)
        if session is None:
            return None
        port_map = self._port_map_for(may_scan)
        entry = port_map.get(camera_index)
        if session._cam is not None and entry == (session.model, session.port):
            return session
        self.logger.info(
            f"[gphoto2] Camera {camera_index}: cached session "
            f"({session.model} on {session.port}) does not match the port map "
            f"entry {entry!r}; closing it"
        )
        self._close_session(camera_index)
        return None

    def _claim_port(self, camera_index: int, port: str) -> "int | None":
        """Register a PTP claim on `port` for `camera_index`, or report the holder.

        One body can be claimed once. The check and the registration have to be
        one step, or two threads both find the port free and both open it, so
        this is the only place either happens: under _map_lock, an unheld port
        is registered to `camera_index` and None is returned; a held one is
        reported by returning the index holding it, and nothing is registered.

        Every claim goes through here, and that is the point. self._sessions
        cannot answer "is this body claimed" - a session claims its body inside
        _PTPSession.__init__, before it is stored; _close_session pops it before
        exit() returns; and a brief identification read never appears there at
        all. Each of those is a window in which a re-pack can move the body to
        another index and a caller there would open it a second time.

        Whoever gets None owns the claim and must give it back through
        _release_port once the body is released - after cam.exit() returns for
        a brief read, after session.close() for a session.
        """
        with self._map_lock:
            holder = self._claimed_ports.get(port)
            if holder is not None:
                return holder
            self._claimed_ports[port] = camera_index
            return None

    def _release_port(self, camera_index: int, port: str):
        """Give back the claim `camera_index` holds on `port`, if it still holds it."""
        with self._map_lock:
            if self._claimed_ports.get(port) == camera_index:
                del self._claimed_ports[port]

    def _take_port(
        self, camera_index: int, port: str, may_scan: bool = True
    ) -> "int | None":
        """Claim `port` for `camera_index`, clearing a stale session if it can.

        A body that moves index leaves a window between the publish that moved
        it and the reconcile that closes its old session, and in that window
        the same port is reachable from two indices.

        When the holder is a cached session at an index nobody is using, that
        session is closed here - through _session_matches_map, under that
        index's own lock, which is the only place a session may be closed - and
        the claim is taken on the second attempt. When the holder is anything
        else - a session at a busy index, or a claim in flight that has no
        entry in self._sessions to close - nothing can safely be done about it
        and the holding index is returned for the caller to refuse on: the
        capture path raises the transient error, enumeration and identification
        skip and try again later.

        Returns None when the claim is now held (the caller must release it),
        otherwise the index still holding the port. may_scan is passed to
        _session_matches_map.
        """
        holder = self._claim_port(camera_index, port)
        if holder is None:
            return None

        session = self._sessions.get(holder)
        if session is None or session.port != port:
            return holder

        other_lock = self._get_camera_lock(holder)
        if not other_lock.acquire(blocking=False):
            return holder
        try:
            self._session_matches_map(holder, may_scan)
        finally:
            other_lock.release()

        return self._claim_port(camera_index, port)

    def _open_labels(self, index, port, original=None, holder=False):
        with self._map_lock:
            labels = {}
            roles = {}
            for i, (model, address) in self._port_map.items():
                serial = self._serial_by_port.get(address)
                suffix = ""
                if serial:
                    hardware_id = _hardware_id(model, serial)
                    cached = self._roles_by_port.get(address)
                    if cached is not None and cached[0] == hardware_id:
                        suffix = f" ({cached[1]})"
                roles[address] = suffix
                # Another camera is named only by a verified binding.
                labels[address] = (f"Camera {i}{suffix}" if serial and self._pins.get(i) == serial
                                   else "the other camera")
            if holder:
                # A new address has no holder identity until its serial is known.
                labels.setdefault(port, "the other camera")
            else:
                # The caller's index identifies its request before any serial read.
                suffix = roles.get(port, roles.get(original, ""))
                labels[port] = f"Camera {index}{suffix}"
            return labels

    @contextlib.contextmanager
    def _open_labels_set(self, index, port, original):
        """Set the open's index and the two label maps (_open_labels) for the code inside; reset them after.

        A label map whose construction raises is not set, and whatever
        was set before it is reset.
        """
        names_token = holder_token = index_token = None
        try:
            index_token = _OPEN_INDEX.set(index)
            names_token = _OPEN_LABELS.set(self._open_labels(index, port, original))
            holder_token = _OPEN_HOLDER_LABELS.set(self._open_labels(index, port, original, True))
            yield
        finally:
            if index_token is not None:
                _OPEN_INDEX.reset(index_token)
            if holder_token is not None:
                _OPEN_HOLDER_LABELS.reset(holder_token)
            if names_token is not None:
                _OPEN_LABELS.reset(names_token)

    def _open_claimed(self, index, model, port, may_scan, factory):
        """Claim the address before opening; a reset move transfers the claim once."""
        original = port
        for attempt in range(2):
            held = self._take_port(index, port, may_scan)
            if held is not None:
                label = self._open_labels(index, port, original)[port]
                raise _PortClaimedError(port, held, label)
            expected = getattr(self, "_usb_attachments", {}).get(port)
            if port != original:
                expected = gphoto2_init._usb_attachment(port)
            token = _OPEN_POLICY.set((expected, may_scan))
            try:
                with self._open_labels_set(index, port, original):
                    obj = factory(port)
                    if port != original:
                        _WAIT_LOG.info("[gphoto2] %s: USB reset followed new address=%s", original, port)
                return obj, port
            except _PortMoved as moved:
                self._release_port(index, port)
                if not may_scan or attempt:
                    raise
                port = moved.new_port
            except BaseException:
                self._release_port(index, port)
                raise
            finally:
                _OPEN_POLICY.reset(token)
        raise RuntimeError(
            f"{self._open_labels(index, original)[original]}: the camera did not finish reconnecting. Wait and try again; "
            "if it repeats, switch the camera off and on or ask the administrator."
        )

    def _record_port_move(self, old, new):
        if old == new:
            return
        if self._log_lines is not None:
            self._log_lines.move_port(old, new)
        with self._map_lock:
            self._serial_by_port.pop(old, None)
            self._body_model_by_port.pop(old, None)
            self._roles_by_port.pop(old, None)
            self._last_detected = [(m, new if p == old else p) for m, p in self._last_detected]
            self._usb_attachments.pop(old, None)
            self._usb_attachments[new] = gphoto2_init._usb_attachment(new)
            self._port_map = {i: (m, new if p == old else p) for i, (m, p) in self._port_map.items()}

    def _brief_camera(self, index, model, port):
        return self._open_claimed(index, model, port, True, lambda current:
            _init_camera(model, current, *_OPEN_POLICY.get()))

    def _finish_identification(self, cam, port, index):
        token = None
        reader = None
        try:
            token = _OPEN_LABELS.set(self._open_labels(index, port))
            reader = object.__new__(_EventReader)
            reader.port, reader._cam = port, cam
            reader._unsolicited = set()
            reader._drain_startup(step_ms=0)
        finally:
            try:
                with gphoto2_init._wait_log(port, "identification close"):
                    cam.exit()
            finally:
                # The caller drops its own reference, the last one, inside
                # unattributed() (camera_log_lines).
                if reader is not None:
                    reader._cam = None
                if token is not None:
                    _OPEN_LABELS.reset(token)

    def _open_identified_session(
        self, camera_index: int, model: str, port: str, may_scan: bool = True
    ) -> gphoto2_ptp_session._PTPSession:
        """Open a session on `port` and hand it back only if it is the right body.

        The identity check runs before the session is cached, so a body that
        contradicts the pin never becomes the session an index serves. With
        may_scan False the map is laid out again from the last detection
        (_republish_port_map) instead of a new bus scan.
        """
        original = port
        session, port = self._open_claimed(
            camera_index, model, port, may_scan,
            lambda current: gphoto2_ptp_session._PTPSession(current, model, self.logger),
        )
        if port != original:
            if not getattr(session, "serial", ""):
                session.close()
                self._release_port(camera_index, port)
                raise CameraIdentityError(
                    f"{self._open_labels(camera_index, port)[port]}: the camera's identity could not be read; "
                    "no picture was requested. Switch the camera off and on, then try again; "
                    "if it repeats, ask the administrator."
                )
            self._record_port_move(original, port)
        # From here the session owns the claim; _close_session gives it back.
        serial = getattr(session, "serial", "") or ""
        self._remember_body_model(
            model, port, serial, getattr(session, "body_model", None)
        )
        with self._map_lock:
            pinned = self._pins.get(camera_index)
        if not serial and pinned:
            session.close()
            self._release_port(camera_index, port)
            raise CameraIdentityError(
                f"{self._open_labels(camera_index, port)[port]}: the camera's identity could not be read; "
                "no picture was requested. Switch the camera off and on, then try again; "
                "if it repeats, ask the administrator."
            )
        if not serial:
            # A body that does not answer a serial cannot be pinned, so it
            # stays positional, and no capture format is stored under it.
            self.logger.warning(
                f"[gphoto2] Camera {camera_index}: {model} on {port} answered "
                "no serial number; this index stays positional, and no stored "
                "capture format can be read for it, so its captures are taken in "
                "the format the camera holds"
            )
            return session

        with self._map_lock:
            pinned = self._pins.get(camera_index)
            elsewhere = next(
                (i for i, s in self._pins.items() if s == serial), None
            )

        if pinned == serial or (pinned is None and elsewhere is None):
            self._learn_serial(camera_index, port, serial)
            self._set_stored_format_at_open(camera_index, session)
            return session

        # The body is not the one this index is for. Release the claim first,
        # then publish what was learned, then republish the map so the body
        # turns up at the index it belongs to.
        session.close()
        self._release_port(camera_index, port)
        self._learn_serial(camera_index, port, serial)
        if may_scan:
            self._refresh_port_map()
        else:
            self._republish_port_map()
        raise CameraIdentityError(
            f"Camera {camera_index}: expected body {pinned!r}, found {serial!r}"
            + (f" (pinned to index {elsewhere})" if elsewhere is not None else "")
            + "; the cameras have re-enumerated - re-confirm left/right and retry"
        )

    def _identify_unknown_ports(self) -> bool:
        """Read a serial from every published port whose body is unknown.

        A body that re-enumerates arrives on a port nothing has been read from,
        so the map can only place it provisionally, on a free index. This is
        what turns that guess into knowledge: one brief PTP claim per
        unidentified port, under that index's own lock so it cannot race a
        capture or an open, and never more than once per re-enumeration
        because the answer is cached.

        Where a session is already cached at that index and still matches the
        map, its serial is taken from the session instead - it was read at
        session open and needs no second claim.

        The brief read takes the same ownership rule the enumeration takes: a
        port a cached session under another index still holds is not opened
        here. Bodies without a readable serial make that reachable - two of
        them stay positional, so one leaving slides the other onto a lower
        index while its session is still cached under the old one, and the
        port at the new index is unidentified. Identification is never worth a
        second claim on a body, so a port whose other index is busy is simply
        left for the next pass.

        A read that fails is not an answer: nothing is cached, no pin moves,
        the port is named in the log and stays provisional. Never raises.
        Returns True if anything was learned.
        """
        with self._map_lock:
            snapshot = dict(self._port_map)
            known = set(self._serial_by_port)

        learned = False
        for camera_index, (model, port) in sorted(snapshot.items()):
            if port in known:
                continue
            with self._get_camera_lock(camera_index):
                learned = self._identify_port_locked(camera_index, model, port) or learned
        return learned

    def _identify_port_locked(self, camera_index, model, port) -> bool:
        """Read and learn the serial of the body at one unidentified index; True if learning it changed anything.

        Called with the index's camera lock held. The serial comes from the
        session open at the index when it matches the map
        (_identify_through_session_locked), otherwise from a brief claim
        (_identify_through_brief_claim_locked). A port that cannot be read
        is logged and stays provisional; one the brief claim skips is
        neither learned nor logged here.
        """
        identified = None
        session = self._session_matches_map(camera_index)
        if session is not None:
            serial, identified = self._identify_through_session_locked(session)
            read_port = session.port
        else:
            read = self._identify_through_brief_claim_locked(camera_index, model, port)
            if read is None:
                return False
            serial, port = read
            read_port = port
        if not serial:
            self.logger.info(
                f"[gphoto2] Camera {camera_index}: no serial could be "
                f"read from {port}; it stays provisional"
            )
            return False
        learned = self._learn_serial(camera_index, read_port, serial)
        if identified is not None:
            self._set_stored_format_when_identified(camera_index, identified)
        return learned

    def _identify_through_session_locked(self, session):
        """(serial, the session when this read identified it, else None) for an open session. Called with the camera lock held."""
        serial = getattr(session, "serial", "") or ""
        if serial:
            return serial, None
        # The read at session open failed. Ask the body again through the
        # session that already holds it - still no second claim.
        serial = _reread_session_serial(session)
        if not serial:
            return "", None
        session.serial = serial
        return serial, session

    def _identify_through_brief_claim_locked(self, camera_index, model, port):
        """(serial or "", the port read) from a brief claim, or None when it is skipped. Called with the camera lock held.

        Skipped when the current map no longer holds (model, port) at this
        index, and when another index holds a claim on the port. The claim
        is released before the caller learns anything from it.
        """
        if self._get_port_map().get(camera_index) != (model, port):
            # The map moved on while this loop was waiting for the
            # lock; opening (model, port) would claim a port
            # nothing backs any more.
            return None
        serial = ""
        cam = None
        initialized = False
        try:
            cam, actual_port = self._brief_camera(camera_index, model, port)
            initialized = True
            self._record_port_move(port, actual_port)
            port = actual_port
            with gphoto2_init._wait_log(port, "identification read"):
                cfg = cam.get_config()
                serial = cfg.get_child_by_name("serialnumber").get_value().strip()
        except _PortClaimedError as exc:
            self.logger.info(
                f"[gphoto2] Camera {camera_index}: identification skipped for "
                f"{exc.port}: held by index {exc.holder}"
            )
            return None
        except Exception:
            serial = ""
        finally:
            # init() may have succeeded even if the read raised;
            # the claim is released either way, and only then is
            # anything published from it.
            if initialized:
                try:
                    self._finish_identification(cam, port, camera_index)
                except Exception:
                    pass
            self._release_port(camera_index, port)
            # The last reference, dropped before the next
            # position's lock: its destruction logs too.
            with camera_log_lines.unattributed():
                cam = None
        return serial, port

    @_one_reset_call
    def _get_or_open_session(
        self, camera_index: int, may_scan: bool = True
    ) -> gphoto2_ptp_session._PTPSession:
        """Return an existing open session, or open a new one.

        The cached session is validated against the port map as currently
        published (see _session_matches_map), never a snapshot held only by
        this call. When validation finds no usable session, a new one is
        opened against whatever the map says at that point; the map is free
        to have moved on again by then, and that is fine - the open below
        uses whatever is published now, and the -105 retry path further down
        still refreshes and retries on top of that.

        The body that answers is then checked against this index's pin before
        the session is cached, so a re-enumeration that put a different body
        on this port raises CameraIdentityError instead of quietly serving
        the wrong camera.

        With may_scan False no bus scan is made anywhere below once a scan
        has completed (see _port_map_for), so a caller holding the camera
        lock does not scan under it: every map read is the published map (an
        empty one after a completed scan is "no bodies", so
        CameraNotConnectedError), and a -105 on open re-reads the
        published map instead of re-detecting, retrying only if another
        thread has since published a different entry for this index.
        """
        existing = self._session_matches_map(camera_index, may_scan)
        if existing is not None:
            existing._label = self._open_labels(camera_index, existing.port)[existing.port]
            return existing

        port_map = self._port_map_for(may_scan)
        if camera_index not in port_map:
            raise CameraNotConnectedError(
                f"Camera index {camera_index} not found. "
                f"Detected indices: {sorted(port_map.keys())}. "
                "Ensure the camera is on and USB is connected, then try again."
            )

        model, port = port_map[camera_index]
        try:
            session = self._open_identified_session(
                camera_index, model, port, may_scan
            )
            session._label = self._open_labels(camera_index, session.port)[session.port]
            self._settle_exposure_at_open(camera_index, session)
            self._sessions[camera_index] = session
            self._note_occupant(
                camera_index, session.port, getattr(session, "serial", "")
            )
            return session
        except gphoto2_init.gp.GPhoto2Error as exc:
            # -105 Unknown model usually means ports changed (USB re-enumeration
            # after a power-cycle). Refresh the port map once and retry.
            if "-105" in str(exc) or "Unknown model" in str(exc):
                if may_scan:
                    self.logger.warning(
                        f"[gphoto2] Camera {camera_index}: session init failed ({exc}). "
                        "Refreshing port map and retrying ..."
                    )
                    self._refresh_port_map()
                    port_map = self._get_port_map()
                else:
                    self.logger.warning(
                        f"[gphoto2] Camera {camera_index}: session init failed "
                        f"({exc}); re-reading the published port map"
                    )
                    port_map = self._published_port_map()
                    if port_map.get(camera_index) == (model, port):
                        raise
                if camera_index not in port_map:
                    raise CameraNotConnectedError(
                        f"Camera index {camera_index} not found after port map refresh."
                    ) from exc
                model, port = port_map[camera_index]
                session = self._open_identified_session(
                    camera_index, model, port, may_scan
                )
                session._label = self._open_labels(camera_index, session.port)[session.port]
                self._settle_exposure_at_open(camera_index, session)
                self._sessions[camera_index] = session
                self._note_occupant(
                    camera_index, session.port, getattr(session, "serial", "")
                )
                return session
            raise

    def _note_occupant(self, camera_index: int, port, serial) -> None:
        """Tell the log lines which body is at camera_index now."""
        if self._log_lines is not None:
            self._log_lines.occupy(camera_index, port, serial)

    def _close_session(self, camera_index: int):
        session = self._sessions.pop(camera_index, None)
        if session is None:
            return
        try:
            session.close()
        finally:
            # Only once exit() has come back is the body actually free; the
            # entry above was popped before that, so the claim registry is
            # what covers the gap.
            self._release_port(camera_index, session.port)

    # ------------------------------------------------------------------
    # CameraBackend interface
    # ------------------------------------------------------------------

    @_one_reset_call
    def is_camera_connected(self, camera_index: int = 0) -> bool:
        """Is a body present at this index right now?

        Re-detects unless the published map is current (_port_map_is_current):
        a scan within the last _ROUTINE_SCAN_MIN_S, an entry for this index,
        and every published port's device node still present. A body that is
        unplugged or power-cycled loses its node, so the next call scans and
        the change is reflected; a body plugged in at another index is found
        by the next scan the interval allows. A body that came back on a new port is unidentified at that point, so
        the fresh map can only place it provisionally and this index would
        read as disconnected. When - and only when - this index is pinned,
        absent from the fresh map, and at least one published port has no
        known body, the unidentified ports are read once and the map is laid
        out again. That costs one brief PTP claim per re-enumeration, not one
        per call, because the answer is cached; and it can only ever move a
        body onto the index its own serial is pinned to. The one exception is
        a rig in which not a single body from the saved bindings is present
        (see _drop_seeded_pins_if_none_present): those reservations cannot
        confuse anyone's left and right, so they are dropped rather than left
        holding a working pair of cameras on provisional indices. A pin
        learned in this process is never dropped here - only rescan(), which
        the operator asks for, may do that.

        A scan that raises is not an answer: the scan failed, which says
        nothing about whether the body is there. "The scan failed" means
        gp.Camera.autodetect() raised gp.GPhoto2Error inside the
        re-detection; the published map is then left as the last completed
        scan made it, and the answer is True only if that map has the index
        and the port's device node still exists (_last_scan_still_backs), so
        a body that was connected stays connected until its node goes and
        one that was absent stays absent. The
        first failure in a run is logged as an error and the scan that ends
        the run at info; the failures between are logged at debug. Any other
        exception is still logged and answered as False. The answer to a scan
        that completes is unchanged.
        """
        try:
            # Detect afresh unless the map still points at live devices, so a
            # power-cycle since the last call is reflected without scanning
            # the bus on every preview and capture.
            if not self._port_map_is_current(camera_index):
                try:
                    self._refresh_port_map()
                except gphoto2_init.gp.GPhoto2Error as exc:
                    return self._answer_from_last_scan(camera_index, exc)
                self._note_scan_completed()
            with self._map_lock:
                pinned = camera_index in self._pins
                absent = camera_index not in self._port_map
                unidentified = any(
                    port not in self._serial_by_port
                    for _model, port in self._port_map.values()
                )
            if pinned and absent:
                # Ask the seeded-bindings question first: an enumeration may
                # already have identified every body, in which case there is
                # nothing left to read and the rule below would never get a
                # chance to run. It guards itself on complete knowledge and on
                # there being seeded pins at all, so calling it here is free.
                self._drop_seeded_pins_if_none_present()
                if unidentified:
                    self._identify_unknown_ports()
                    self._drop_seeded_pins_if_none_present()
                self._republish_port_map()
            # The map just checked or published, read without the rebuild
            # _get_port_map() does for an empty map: an empty map here is a
            # scan's answer, and a second autodetect() would only repeat it.
            with self._map_lock:
                return camera_index in self._port_map
        except Exception as exc:
            self.logger.error(f"[gphoto2] is_camera_connected({camera_index}): {exc}")
            return False

    def _last_scan_still_backs(self, camera_index: int) -> bool:
        """Does the last completed scan still put a body at this index?

        The rule: a body recorded in the last completed scan counts as
        connected only while its usbfs device node still exists
        (_port_node_exists). The node is direct evidence that the device is
        on the bus; the published map is only what the bus said when it was
        last read. Where the node cannot be seen (no usbfs), the answer is
        False.

        Every answer from is_camera_connected() or capture_preview() that a
        body is connected, made without a scan completed in the same call,
        is listed here, and each checks the node:
        1. is_camera_connected() with a current map (_port_map_is_current):
           a scan completed within _ROUTINE_SCAN_MIN_S, and every published
           port's node exists, checked there.
        2. is_camera_connected() when its scan raised gp.GPhoto2Error
           (_answer_from_last_scan): this method.
        3. capture_preview()'s PreviewFrameFailedError, the 503 that tells
           the client the body is connected. It is raised in exactly one
           place, _raise_no_frame_or_not_connected, and only after that
           method has read the map as published at that moment, found the
           session's own model and port at this index, and found the port's
           node present; any other finding raises CameraNotConnectedError
           and closes the session if it is still the cached one. Every exit
           of capture_preview() after a frame failed with gp.GPhoto2Error
           goes through it: a retry skipped because the camera lock was
           busy, a re-detect before the retry that raised, and a retried
           frame that failed. capture_preview()'s other exits are a frame
           returned, which is the body answering in that call; the errors
           raised while the session is resolved (_get_or_open_session); and
           any exception other than gp.GPhoto2Error from a frame call, which
           propagates as it is. None of those is PreviewFrameFailedError.
        Every other True from is_camera_connected() follows a scan that
        completed in that call, any other exception there answers False, and
        before any scan has completed the map is empty, so the answer is
        False.
        """
        with self._map_lock:
            entry = self._port_map.get(camera_index)
        return entry is not None and gphoto2_ports._port_node_exists(entry[1])

    def _answer_from_last_scan(self, camera_index: int, exc: Exception) -> bool:
        """is_camera_connected()'s answer when its bus scan raised exc."""
        connected = self._last_scan_still_backs(camera_index)
        with self._map_lock:
            first = not self._scan_failing
            self._scan_failing = True
        message = (
            f"[gphoto2] is_camera_connected({camera_index}): the bus scan "
            f"failed ({exc}); answering {connected} from the last completed "
            "scan and the device node"
        )
        if first:
            self.logger.error(message)
        else:
            self.logger.debug(message)
        return connected

    def _note_scan_completed(self):
        """End a run of failed scans in is_camera_connected(), logging that it ended."""
        with self._map_lock:
            ended = self._scan_failing
            self._scan_failing = False
        if ended:
            self.logger.info("[gphoto2] The bus scan completes again")
