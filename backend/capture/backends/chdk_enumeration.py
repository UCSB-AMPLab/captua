"""
This module deals with how the CHDK backend opens, checks and closes bodies,
and with enumeration: which bodies are on the bus, which index each holds,
and the device rows (ChdkEnumerationMixin).

Its tests are in backend/tests/unit (test_chdk_enumeration.py,
test_chdk_enumerate_trace.py); run them with pytest from backend/.

Version: 0.5.0
"""

import contextlib

from . import chdk_wire
from . import usb_topology
from .chdk_body import _ChdkBody
from .chdk_errors import _name_failure
from .chdk_open_settings import _EXPOSURE_OPEN_SETTINGS
from .chdk_side import _ROLE_GUESS_BY_SIDE, _SIDE_INDEX, _SIDE_ROUTE


# Model names by USB product id, for bodies whose USB product string is
# generic. The A2500 reports "Canon Digital Camera"; its pictures' EXIF says
# "Canon PowerShot A2500". Only the A2500 has been verified on hardware, so it
# is the only entry. Add another model here only after checking its EXIF name
# on a body.
_MODEL_BY_PRODUCT_ID = {
    0x3271: "Canon PowerShot A2500",
}


class ChdkEnumerationMixin:
    """ChdkBackend's methods that open, check and close bodies, and enumerate them."""

    def _open_body(self, info):
        """Open one camera and read enough of it to name it. None on failure."""
        key = (info.bus_num, info.device_num)
        try:
            device = chdk_wire.pychdk.ChdkDevice(info)
        except Exception as exc:
            self.logger.error(
                f"[chdk] {key}: could not open the camera ({exc!r}); "
                "it is left out of the device list"
            )
            return None
        body = _ChdkBody(info, device, self._read_model(device, info))
        # Opening the device is a conversation with the camera.
        self._note_traffic(body)
        if key in self._evicted:
            self._evicted.discard(key)
            self.logger.info(
                f"[chdk] {body.port}: back on the bus after an earlier "
                "failure; re-enumeration recovered it"
            )
        return body

    def _note_traffic(self, body):
        """Record that the backend has just talked to this body."""
        body.last_traffic_at = chdk_wire._monotonic()

    def _is_the_same_body(self, body, info):
        """Is the camera at this address the one this session was opened on?

        A bus address is a place, not a camera: unplug one and plug in
        another and the second can land on the address the first had. The
        enumeration record is what the bus says about the thing that is there
        now, so anything in it that differs - a serial, a product - is a
        different camera, and the session pointed at the old one has to go.
        """
        return tuple(body.info) == tuple(info)

    def _still_answering(self, body):
        """Prove the session is on a camera that is still there, or drop it.

        The library's connected flag is local: it records what the host last
        did with the session, not whether the camera survived. So a body that
        was unplugged and replaced by an identical one - same product, no
        serial to tell them apart, and the same address - would otherwise
        keep its session, its card state and its index, and the bench's
        reconnect test would read as the camera never coming back.

        One CHDK version transaction settles it. It is the cheapest thing the
        protocol has, one command with no data phase, and a handle whose
        device was unplugged cannot answer it whatever has taken its place.
        A body that fails it is closed here and opened again by the caller.
        """
        if not body.device.is_connected:
            self._close_body(body, "the device reports itself disconnected")
            return False
        with body.lock:
            try:
                body.device._chdk.get_version()
            except Exception as exc:
                self.logger.info(
                    f"[chdk] {body.port}: stopped answering "
                    f"({_name_failure(exc)}); opening it again"
                )
                self._mark_failed(body.key)
                self._close_body(body, "it stopped answering")
                return False
            self._note_traffic(body)
        return True

    def _read_model(self, device, info):
        """The body's model: the table's name for its product id, else its USB
        product string if it answers one.

        pyusb reads string descriptors over the wire and can fail or answer
        nothing, so the product id stands in. This is for people to read -
        the device list, the log, the registry row - and nothing depends on
        it: the hardware id is built from the product id instead, so a
        failed read costs a name and never an identity.
        """
        known = _MODEL_BY_PRODUCT_ID.get(info.product_id)
        if known:
            return known
        try:
            product = getattr(device._usb_device, "product", None)
        except Exception:
            product = None
        if product:
            return str(product).replace("\x00", "").strip()
        return f"Canon {info.product_id:#06x}"

    def _close_body(self, body, reason):
        """Close one body and drop it from the map, under the body's own lock.

        The order matters in both directions. The device is closed while the
        body's lock is held, so a capture or a preview is never cut off
        mid-conversation - whoever wants to close a body waits for whoever is
        using it. And the map entry is removed only once the close has
        returned, so there is no moment in which the port looks free while a
        claim on it is still open: an enumeration racing this either sees the
        body and waits on its lock, or sees nothing and opens the one
        replacement there should ever be.

        The lock is re-entrant, so the paths that already hold it - a capture
        evicting the body it is holding - can call this directly.
        """
        with body.lock:
            try:
                body.device.close()
            except Exception as exc:
                self.logger.warning(
                    f"[chdk] {body.port}: error while closing it ({exc!r})"
                )
            with self._map_lock:
                if self._bodies.get(body.key) is body:
                    del self._bodies[body.key]
                    self._published_body_count = len(self._bodies)
                    self._indices = {
                        index: key for index, key in self._indices.items()
                        if key != body.key
                    }
            self.logger.info(f"[chdk] {body.port}: closed ({reason})")

    def _evict(self, body, reason):
        """Drop a body that has stopped answering, so the next scan re-opens it.

        The keep-alive does not reopen it (see _KEEPALIVE_INTERVAL_S); a device
        listing or a rescan does.
        """
        self._evicted.add(body.key)
        self._mark_failed(body.key)
        self._close_body(body, reason)

    def _mark_failed(self, key):
        """Mark an address the keep-alive must not open (see _KEEPALIVE_INTERVAL_S).

        Called for every body closed after a failure. A device listing or a
        rescan still opens it.
        """
        with self._map_lock:
            self._keepalive_tried.add(key)

    # ------------------------------------------------------------------
    # Enumeration
    # ------------------------------------------------------------------

    def _assign_indices(self, bodies):
        """Lay the open bodies out on camera indices. Callers hold _map_lock.

        EVEN is index 0 and ODD is index 1, and a parity any connected body
        claims holds its index whatever else is on the bus. Every other body
        - one with no parity, and the second and later claimants of a
        contested one - takes the lowest index that no parity has claimed and
        nothing else has taken, in USB order. So a single unassigned body is
        still usable, and no body is ever laid on top of a parity in use.

        Two bodies claiming one parity is the case that must not be resolved
        by guessing. The first of them in USB order keeps the parity's index
        and the rest fall in with every other unplaced body, so both stay
        addressable and the side route can fix either; both are marked, and
        capture refuses them until it is. A free index is not always a higher
        one: two ODD bodies reserve only index 1, so the second of them takes
        index 0, which no parity has claimed.

        What a contest must not do is move a body that holds an uncontested
        parity. That is the whole of the guarantee, and it is narrower than
        it sounds in two directions. A body with no parity holds no index of
        its own and is pushed along by a claimant that arrives ahead of it: a
        second EVEN claimant takes index 1 and an unassigned body sitting
        there moves to 2, with nothing wrong with it and no refusal on it.
        And a body whose parity becomes contested moves as readily - a
        claimant earlier in bus order takes the parity's index, and the body
        that held it alone until then takes the next free one - which is
        harmless only because the contest refuses them both.

        A move is published by the same scan that makes it, and what keeps a
        capture off the wrong body across one is two mechanisms, neither
        sufficient alone. A capture that resolved an index but had not yet
        taken the body's lock revalidates once it has it, and is refused
        rather than run on whichever body holds that index now. A capture
        that already holds the lock is not refused at all: it runs to
        completion against the layout it was admitted under, because
        _enumerate takes every open body before it publishes and so waits for
        it. Revalidation covers the captures that straddle a publication; the
        barrier covers the ones that do not.

        Moving a body that holds an uncontested parity is the failure this
        rule prevents: a layout that fell back to USB order for everything
        would put a healthy ODD body on index 0, where it would carry no
        refusal of its own and shoot odd pages the service filed as even
        ones - no failure, no log line, the pages simply in the wrong place.
        """
        self._mark_identity_clashes(bodies)

        claimants = {}
        for body in bodies:
            body.collision = None
            if body.side:
                claimants.setdefault(body.side, []).append(body)

        for side, sharing in claimants.items():
            if len(sharing) < 2:
                continue
            for body in sharing:
                body.collision = (
                    f"two bodies are set to shoot {side} pages "
                    f"({', '.join(b.port for b in sharing)}); "
                    f"give one of them the other parity with {_SIDE_ROUTE} "
                    "before capturing"
                )

        # Reserved for a parity that has a claimant, contested or not, so
        # nothing else can be laid on an index a parity is using.
        #
        # _SIDE_INDEX is indexed directly: a side it does not hold raises here
        # rather than being quietly laid on whichever index was free, which is
        # the failure _read_side_file is careful about. The invariant is
        # upstream - assign_side refuses a parity this map does not hold, and
        # every other side is whatever pychdk.parse_own_txt answered - so a
        # value outside it is a bug elsewhere, and a scan that stops is a
        # better answer to that than a body placed by a rule nobody wrote.
        reserved = {_SIDE_INDEX[side] for side in claimants}
        taken = {}
        for side, sharing in claimants.items():
            taken[_SIDE_INDEX[side]] = sharing[0].key

        # Everything not placed by its own parity, in USB order: the second
        # and later claimants of a contested side and the bodies with no
        # parity alike, each taking the lowest index no parity has claimed and
        # nothing else has taken.
        for body in bodies:
            if body.side and claimants[body.side][0] is body:
                continue
            index = 0
            while index in reserved or index in taken:
                index += 1
            taken[index] = body.key
        return taken

    def _mark_identity_clashes(self, bodies):
        """Flag every body that shares its hardware id with another.

        Two cards cloned from one image carry the same id line, and the
        appliance then has one identity for two cameras: they collapse onto a
        single registry entry, share its orientation and calibration, and
        whichever shoots a page is recorded as the other. Nothing about that
        is recoverable after the fact, so both are refused until one of them
        is given an identity of its own.

        A body with no identity at all is not part of this: it is provisional
        already, and refused for its own reason.

        The error names the bodies a card write can actually repair, which is
        those whose identity comes off their card. A clash can just as easily
        run between one body's USB serial and another's card id, and then
        only the second one can be rewritten - sending the operator at the
        first would have them rewriting a card that was never the fault.
        """
        claimants = {}
        for body in bodies:
            body.identity_clash = None
            identity = body.hardware_id
            if identity is not None:
                claimants.setdefault(identity, []).append(body)
        for identity, sharing in claimants.items():
            if len(sharing) < 2:
                continue
            ports = ", ".join(other.port for other in sharing)
            # A body with a USB serial answers to that serial whatever its
            # card says, so writing its card cannot change what it answers to.
            repairable = [other.port for other in sharing if other.serial is None]
            if repairable:
                remedy = (
                    f"Assign a page parity to {' or '.join(repairable)} with "
                    f"{_SIDE_ROUTE}, which writes that body a fresh id"
                )
            else:
                remedy = (
                    "Both bodies report it as their USB serial, which no card "
                    "can change: take one of them off the rig"
                )
            for body in sharing:
                body.identity_clash = (
                    f"two bodies answer to the identity {identity} ({ports}), "
                    "so the appliance cannot tell them apart and neither may "
                    f"capture. {remedy}"
                )

    def _row_error(self, body):
        """Why this body may not capture, or None."""
        if body.identity_clash:
            return body.identity_clash
        if body.collision:
            return body.collision
        if body.hardware_id is None:
            return (
                f"this body answers no USB serial and its card carries no id "
                f"line, so it has no identity to record; assign its page "
                f"parity with {_SIDE_ROUTE} - which writes one - before "
                "capturing"
            )
        return None

    def _row(self, camera_index, body):
        """One device dict, in the shape CameraBackend.list_devices promises."""
        provisional = body.hardware_id is None
        return {
            "index": camera_index,
            "model": body.model,
            "hardware_id": body.hardware_id or f"{body.slug}_idx{camera_index}",
            "serial": body.serial,
            "location": f"USB {body.port}",
            "port": body.port,
            "has_aperture_control": False,
            # supports_zoom is the Pi cameras' digital ScalerCrop zoom. A CHDK
            # body has stepped optical zoom instead, reported by these two.
            "supports_zoom": False,
            "zoom_steps": body.zoom_steps,
            "zoom_step": body.zoom_step,
            "side": body.side,
            "provisional": provisional,
            # Another connected body answers to this one's hardware id, so
            # the id identifies two cameras and cannot be recorded against
            # either. The row is still reported: seeing both is how the
            # operator repairs it.
            "identity_ambiguous": body.identity_clash is not None,
            "error": self._row_error(body),
            # The USB socket the body is plugged into, as a topology path
            # ("1-1.2"), from pyusb's enumeration record. None where pyusb
            # cannot say.
            "usb_port": usb_topology.from_pyusb_device(
                getattr(body.device, "_usb_device", None)
            ),
            # The role the card parity suggests: EVEN shoots the left page
            # and ODD the right. It is shown to the operator as a starting
            # point and nothing acts on it.
            "role_guess": _ROLE_GUESS_BY_SIDE.get(body.side),
            "role_guess_source": "own_txt" if body.side in _ROLE_GUESS_BY_SIDE else None,
            "focus_locked": body.focus_locked,
            "focus_distance": body.focus_distance,
            "focus_stale": body.focus_stale,
            "focus_restore_failed": body.focus_restore_failed,
            # The opening settings (_OPEN_SETTINGS) the camera refused or
            # read back with another value; the unit's exposure is reported
            # under "exposure".
            "settings_unconfirmed": [
                k for k in body.settings_unconfirmed if k not in _EXPOSURE_OPEN_SETTINGS
            ],
            # The unit's exposure on this body (capture.exposure): what it
            # read back when it was set, the A2500's choices, and the
            # settings it did not take.
            "exposure": self._row_exposure(body),
            "clock_offset_s": body.clock_offset_s,
        }

    def _enumerate(self, reread, only=None):
        """Scan the bus, reconcile the open bodies with it, and lay them out.

        `only`, when given, is the set of (bus, device number) addresses this
        enumeration may open, and it opens no other; an address in it is
        also left closed if it is in _keepalive_tried when it would be
        opened. Only the keep-alive passes it (see _KEEPALIVE_INTERVAL_S).
        Without it, every body on the bus that is not open is opened.

        Bodies that have left are closed and dropped; bodies that are new are
        opened and read; bodies that were already open keep their device, and
        so their lock, so nothing in flight on them is disturbed - but only
        once they have been shown to be the same camera still answering, and
        not an address another body has taken over. `reread` asks for every
        card to be read again, which is what a rescan is for: a parity
        written since the last scan is invisible otherwise.
        """
        with self._layout_lock:
            infos = chdk_wire.pychdk.list_devices()
            present = {
                (info.bus_num, info.device_num): info for info in infos
            }
            self._close_departed_locked(present)
            for key, info in present.items():
                self._reconcile_locked(key, info, reread, only)
            rows = self._publish_layout_locked(present)

            with self._map_lock:
                # A body a scan has looked for and not found is no longer a
                # reason to scan again; one that is on the bus was reopened
                # above and is not in here either.
                self._evicted &= set(present)
                self._scanned = True

            self._load_image_formats()
            self._log_enumeration(rows)
            return rows

    # The four steps below are _enumerate's, and each is called with
    # _layout_lock held, as the _locked suffix says.

    def _close_departed_locked(self, present):
        """Close every open body whose address is not among those on the bus."""
        with self._map_lock:
            departed = [
                body for key, body in self._bodies.items()
                if key not in present
            ]
        for body in departed:
            # Closing waits for anything still using the body, so an
            # enumeration can be as slow as the capture it interrupts.
            self._close_body(body, "no longer on the bus")

    def _reconcile_locked(self, key, info, reread, only):
        """Keep, reopen or open the body at one address on the bus, and read its card when it needs reading.

        A body already open is kept when it is the same camera and still
        answering; otherwise a body is opened at the address, if `only`
        allows it (see _enumerate). Its card is read when the body is new,
        when `reread` asks for it, or when it has never been read; a body
        whose card cannot be read is dropped (_drop_unreadable_locked). A
        new body that is read is added to the map.
        """
        # Read before anything below can clear it: opening a body
        # that had been dropped counts as its recovery, so by the
        # time a card read fails the mark that says this is already
        # the retry would be gone.
        retried = key in self._evicted
        body = self._kept_body_locked(key, info)
        fresh = body is None
        if fresh:
            if not self._may_open_locked(key, only):
                return
            body = self._open_body(info)
            if body is None:
                return
        if fresh or reread or not body.card_read:
            if not self._read_side_file(body):
                self._drop_unreadable_locked(key, body, retried)
                return
        if fresh:
            with self._map_lock:
                self._bodies[key] = body
                self._published_body_count = len(self._bodies)

    def _kept_body_locked(self, key, info):
        """The open body at this address when it is the same camera and still answering, else None.

        A body that another camera has replaced at the address is closed
        here. One that has stopped answering is left in the map for whoever
        dropped it.
        """
        with self._map_lock:
            body = self._bodies.get(key)
        if body is not None and not self._is_the_same_body(body, info):
            self._close_body(
                body, "another body is at this address now"
            )
            return None
        if body is not None and not self._still_answering(body):
            return None
        return body

    def _may_open_locked(self, key, only):
        """Whether this enumeration may open a body at this address (see _enumerate's `only`)."""
        if only is None:
            return True
        with self._map_lock:
            return key in only and key not in self._keepalive_tried

    def _drop_unreadable_locked(self, key, body, retried):
        """Drop a body whose card could not be read: closed for good after a retry, otherwise evicted."""
        if retried:
            # A scan has already retried this one and it has
            # failed again, so it is the card rather than the
            # moment. Drop the mark: the index stays empty
            # until someone asks for a rescan, instead of
            # every connection check scanning the bus for a
            # body that will not answer.
            self._evicted.discard(key)
            self._mark_failed(key)
            self._close_body(
                body, "its card could not be read again"
            )
        else:
            # Marked like any other failure, including on a
            # body being opened for the first time, so the
            # next connection check looks at the bus again
            # and a read that failed for the moment rather
            # than for good is retried without anyone having
            # to rescan by hand.
            self._evict(body, "its card could not be read")

    def _publish_layout_locked(self, present):
        """Lay the open bodies out on indices, with every body held, and return their rows.

        Publishing is where a body changes index, and a capture that is
        already running on one is using the index it had when it
        started. Revalidating before the shutter cannot cover that: the
        capture has passed the check and is holding the body while this
        runs. So the new layout waits for every body in hand. Nothing
        is in flight when it lands, and anything that arrives after it
        revalidates against it.

        The locks are taken in key order, and only an enumeration ever
        holds more than one: a capture or a preview holds exactly the
        body it is using and reaches for nothing else, and enumerations
        are serialised by the layout lock, so there is no pair of
        threads that can each hold what the other wants. The bodies are
        handed to _assign_indices in the order the bus listed them.
        """
        with contextlib.ExitStack() as held:
            with self._map_lock:
                in_hand = [
                    self._bodies[key] for key in sorted(self._bodies)
                ]
            for body in in_hand:
                held.enter_context(body.lock)

            with self._map_lock:
                ordered = [
                    self._bodies[key]
                    for key in present if key in self._bodies
                ]
                self._indices = self._assign_indices(ordered)
                return [
                    self._row(index, self._bodies[key])
                    for index, key in sorted(self._indices.items())
                ]

    def _log_enumeration(self, rows):
        """Say, per body, everything the bench would otherwise have to probe."""
        if not rows:
            self.logger.warning("[chdk] no CHDK cameras found on the bus")
            return
        for row in rows:
            serial = (
                f"usb serial {row['serial']}" if row["serial"]
                else "no usb serial"
            )
            parity = row["side"] or "unassigned"
            body = self._body_at(row["index"])
            card_id = (body.camera_id if body else None) or "none"
            self.logger.info(
                f"[chdk] body {row['index']}: {row['model']}, {serial}, "
                f"parity {parity}, card id {card_id}, "
                f"hardware id {row['hardware_id']}"
                + (" (provisional)" if row["provisional"] else "")
            )
            if row["error"]:
                self.logger.error(
                    f"[chdk] body {row['index']} ({row['location']}) may not "
                    f"capture: {row['error']}"
                )

    def list_devices(self) -> list:
        """Enumerate the bodies, opening any that are new and reading their cards."""
        return self._enumerate(reread=False)

    def rescan(self) -> list:
        """Enumerate, and read every card again.

        The operator's lever after moving a card, rewriting a parity by hand,
        or replugging a body: unlike list_devices, this does not trust what
        the last scan read off the cards.
        """
        return self._enumerate(reread=True)
