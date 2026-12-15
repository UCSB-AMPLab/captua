"""Listing the gphoto2 bodies and rescanning the bus (_ListingMixin).

list_devices reads each index's body, through its open session or a brief
claim, into a device row; rescan drops or moves pins on the operator's
request. GPhoto2Backend inherits these methods.

Its tests are among backend/tests/unit/test_gphoto2_*.py; run them from
backend/ with `python -m pytest tests/unit/test_gphoto2_*.py -m "not camera"`.

Version: 0.5.0
"""

import dataclasses

from .errors import CameraNotAnsweringError
from .gphoto2_ports import _hardware_id, _reread_session_serial
from .gphoto2_init import _PortClaimedError, _one_reset_call
from . import camera_log_lines, usb_topology, gphoto2_exposure, gphoto2_init, gphoto2_ports


@dataclasses.dataclass
class _ListingEntry:
    """What an enumeration read of the body at one index (GPhoto2Backend._read_listing_entry).

    serial is "" when none was read; port and model are the ones the row
    reports; exposure is the row's `exposure`, None when nothing was read;
    learned is what learning the serial returned.
    """

    serial: str
    port: str
    model: str
    exposure: "dict | None" = None
    not_answering: bool = False
    learned: bool = False


# The role a bindings pin suggests to the operator in the device list: index 0
# shoots the left page and index 1 the right. Nothing places, gates or files a
# capture by it.
_ROLE_GUESS_BY_PIN_INDEX = {0: "left", 1: "right"}


class _ListingMixin:
    """GPhoto2Backend's device listing and rescan."""

    @_one_reset_call
    def list_devices(self) -> list:
        """Enumerate all connected DSLR cameras and return device metadata.

        Uses the persistent port map (refreshed if empty) to pick the set of
        indices to look at, but every session match is against the map as
        currently published (see _session_matches_map), not this call's
        snapshot - a publish can land while this call is paused on a
        per-camera lock. For each camera, takes the serial an already-open PTP
        session read at open, asking the body through that session only if
        that read failed; if no session is open yet, opens a brief one just
        for the read and closes it. A body that answers no serial either way
        is reported under its pinned serial when the serial cached for its
        port is that one, and under the `<model>_idx<N>` placeholder
        otherwise. A cached session is re-used only
        while the current map still puts the same model on the same port at
        that index - one that does not match is a claim on a body that has
        moved or gone, so it is closed and the temporary read path runs
        against the map's port instead. A row built from a matched session
        reports the session's own port, which can be newer than this call's
        snapshot.

        When no session is cached and the current map disagrees with this
        call's snapshot for an index - a different port, a different model,
        or the index gone entirely - the temporary open is skipped for that
        row rather than risking a claim on a port nothing backs any more; the
        row is left out of the result, and the caller's next
        list_devices()/rescan() call sees the current map.

        The per-camera lock is held while the serial is read, so enumeration
        serialises with capture, preview and session opening. Without it, an
        enumeration racing _get_or_open_session sees no cached session (the
        session is only stored once _PTPSession.__init__ returns) and would
        claim a camera another thread is already opening.

        Every serial read here is also learned: a brief read caches its answer
        once its own claim has been released, which pins a body that had not
        been read at that index before. A row whose serial contradicts the
        pins is left out rather than reported at the wrong index, and if the
        walk learned enough to move a body, the map is laid out again and the
        enumeration is run once more - at most once - so the rows come out at
        the indices the pins give them.

        A camera whose lock is held by an init that has not returned within
        _INIT_HUNG_S is not waited for: its row is built from the serial
        cached for its port and carries not_answering True (NEH-418). So
        does the row of a body that Captua will not reset again and whose
        init fails with a transport error (_init_camera, NEH-499).
        """
        port_map = self._get_port_map()
        if not port_map:
            return []

        result, learned = self._enumerate_port_map(port_map)
        if not learned:
            return result

        # This walk may have completed the picture, so the seeded-bindings
        # question gets asked here too - an enumeration can identify every body
        # before is_camera_connected ever sees an unknown port.
        self._drop_seeded_pins_if_none_present()

        # Something was identified during the walk. If that changes where the
        # bodies belong, republish and enumerate once more - bounded to one
        # retry - so the rows come out at their pinned indices rather than the
        # provisional ones this pass started from.
        with self._map_lock:
            rebuilt = self._build_port_map(
                self._pins, self._serial_by_port, self._last_detected
            )
            differs = rebuilt != port_map
            if differs:
                self._port_map = rebuilt
                self._published_body_count = len(self._port_map)
        if differs:
            result, _ = self._enumerate_port_map(rebuilt)
        return result

    def _enumerate_port_map(self, port_map) -> tuple[list, bool]:
        """One enumeration pass over `port_map`; returns (rows, learned_anything).

        Each index is read under its own camera lock (_read_listing_entry)
        and then turned into its row (_listing_row). An index whose read is
        skipped, or whose body contradicts the pins, has no row.
        """
        result = []
        learned = False
        for idx, (model_raw, port) in sorted(port_map.items()):
            entry = self._read_listing_entry(idx, model_raw, port)
            if entry is None:
                continue
            learned = entry.learned or learned
            row = self._listing_row(idx, entry)
            if row is not None:
                result.append(row)
        return result, learned

    def _read_listing_entry(self, idx, model_raw, port) -> "_ListingEntry | None":
        """What one index of an enumeration reads of its body, or None when its row is left out.

        Taken under the index's camera lock. When an init that has not
        returned holds that lock, nothing is read: the entry is the serial
        cached for the port, marked not answering. A brief read that raises
        CameraNotAnsweringError for this index gives the same entry
        (_listing_entry_from_brief_read_locked).
        """
        lock = self._get_camera_lock(idx)
        try:
            lock.acquire()
        except CameraNotAnsweringError:
            # The camera's init has not returned and its thread holds
            # this lock: the row is what the backend already knows.
            with self._map_lock:
                serial = self._serial_by_port.get(port, "")
            return _ListingEntry(serial, port, model_raw, not_answering=True)
        try:
            # Re-use an existing session, but only while the current map
            # still backs it; a session on a stale port is closed here
            # and the temporary read path below runs instead.
            session = self._session_matches_map(idx)
            if session is not None:
                return self._listing_entry_from_session_locked(idx, session)
            return self._listing_entry_from_brief_read_locked(idx, model_raw, port)
        finally:
            lock.release()

    def _listing_entry_from_session_locked(self, idx, session) -> "_ListingEntry":
        """The entry an open session gives, learning its serial. Called with the index's camera lock held."""
        # The match is against the current map, not the enumeration's
        # snapshot, so the session's own port is reported rather than a
        # port that may not be what this index's snapshot row holds any
        # more.
        entry = _ListingEntry(
            "", session.port, session.model, exposure=gphoto2_exposure._session_exposure(session)
        )
        # The body on a session's port cannot change while the
        # session holds it, so the serial read at open still
        # names it. Asking again only when that read failed keeps
        # a busy body (a live preview, say) from losing its
        # identity to a read it is too busy to answer.
        serial = getattr(session, "serial", "") or ""
        newly_identified = False
        if not serial:
            serial = _reread_session_serial(session)
            newly_identified = bool(serial)
        if serial:
            # Learn it here too. A body whose read failed at
            # session open has no pin, and reporting a serial
            # without learning it leaves the index unpinned and
            # free for a later arrival to take. There is nothing
            # to release first: the rule that a serial is published
            # only once its claim is released is about a claim that
            # is about to be dropped, and this session's claim
            # lives on either way.
            session.serial = serial
            entry.learned = self._learn_serial(idx, session.port, serial)
            if newly_identified:
                self._set_stored_format_when_identified(idx, session)
        entry.serial = serial
        return entry

    def _listing_entry_from_brief_read_locked(self, idx, model_raw, port) -> "_ListingEntry | None":
        """The entry a brief claim reads, or None when the row is left out. Called with the index's camera lock held.

        The row is left out when the current map no longer holds
        (model_raw, port) at this index, and when another index holds a
        claim on the port. The claim is released before the serial it read
        is learned. When the open raises CameraNotAnsweringError for this
        index, the entry is the serial cached for the port, marked not
        answering.
        """
        if self._get_port_map().get(idx) != (model_raw, port):
            # The current map disagrees with this row's
            # snapshot; opening against (model_raw, port) would
            # claim a port nothing backs any more. Leave this row
            # out - the next enumeration sees the current map.
            return None
        entry = _ListingEntry("", port, model_raw)
        cam = None
        initialized = False
        try:
            cam, actual_port = self._brief_camera(idx, model_raw, port)
            initialized = True
            self._record_port_move(port, actual_port)
            port = actual_port
            entry.port = port
            with gphoto2_init._wait_log(port, "identification read"):
                cfg = cam.get_config()
                read, choices = gphoto2_exposure._exposure_of(cfg)
                entry.exposure = {"read": read, "choices": choices, "unconfirmed": []}
                entry.serial = cfg.get_child_by_name("serialnumber").get_value().strip()
        except _PortClaimedError as exc:
            self.logger.info(
                f"[gphoto2] Camera {idx}: listing skipped for "
                f"{exc.port}: held by index {exc.holder}"
            )
            return None
        except CameraNotAnsweringError as exc:
            # This body's resets are used up (_init_camera). A hung init of
            # another camera names that camera, and leaves this row unmarked.
            entry.not_answering = exc.camera_index == idx
        except Exception:
            pass
        finally:
            # init() may have succeeded even if a later step (e.g.
            # get_config() or the serial read) raised. Always
            # release the PTP claim in that case, or the camera
            # stays claimed by this dangling `cam` object while
            # the lock is dropped and enumeration continues.
            if initialized:
                try:
                    self._finish_identification(cam, port, idx)
                except Exception:
                    pass
            self._release_port(idx, port)
            # The last reference, dropped before the next
            # position's lock: its destruction logs too.
            with camera_log_lines.unattributed():
                cam = None
        if entry.not_answering:
            # Nothing was read: the row is what the backend already knows,
            # as for a hung init (_read_listing_entry).
            with self._map_lock:
                entry.serial = self._serial_by_port.get(port, "")
            return entry
        # The claim is gone, so what it read may now be
        # published.
        if entry.serial:
            entry.learned = self._learn_serial(idx, port, entry.serial)
        return entry

    def _listing_row(self, idx, entry: "_ListingEntry") -> "dict | None":
        """The device row for one index's entry, or None when its body contradicts the pins."""
        serial = entry.serial
        row_port = entry.port
        if not serial:
            serial = self._pinned_serial_confirmed_by_port(idx, row_port)

        if self._contradicts_pins(idx, serial):
            # This index is pinned to another body, or this body is pinned
            # to another index. Reporting the row would tell the operator
            # a camera is somewhere it is not; the next enumeration, after
            # the map has been laid out again, reports it correctly.
            self.logger.warning(
                f"[gphoto2] Camera {idx}: body {serial!r} on {row_port} "
                "contradicts the pins; leaving this row out"
            )
            return None

        role_guess = self._pinned_role_guess(idx, serial)
        hw_id = (
            _hardware_id(entry.model, serial) if serial
            else _hardware_id(entry.model, f"idx{idx}")
        )
        return {
            "index": idx,
            "model": entry.model,
            "hardware_id": hw_id,
            "serial": serial or None,
            "location": f"USB {row_port}",
            "port": row_port,                # raw USB port, e.g. "usb:001,005"
            "has_aperture_control": True,   # DSLRs always expose aperture via PTP
            "supports_zoom": False,          # No digital zoom for DSLRs
            # The USB socket the body is plugged into, as a topology
            # path ("1-1.2"), looked up in sysfs from the port's bus and
            # device numbers. No claim is made on the device for it.
            "usb_port": usb_topology.from_gphoto2_port(
                row_port, sysfs_root=gphoto2_ports._SYSFS_USB_DEVICES
            ),
            "role_guess": role_guess,
            "role_guess_source": "gphoto2_pin" if role_guess else None,
            # The body's init has held the init gate for _INIT_HUNG_S
            # without returning (NEH-418).
            "not_answering": entry.not_answering,
            # The unit's exposure on this body (capture.exposure): what
            # was read from the camera, the choices it offers and the
            # chosen settings it did not take; None when nothing was read.
            "exposure": entry.exposure,
        }

    def _pinned_role_guess(self, idx, serial) -> "str | None":
        """The role the pin suggests for this body at this index, or None.

        Shown to the operator and acted on by nothing: only a body whose
        serial is pinned at index 0 or 1 has one.
        """
        if not serial:
            return None
        with self._map_lock:
            pinned_here = self._pins.get(idx) == serial
        return _ROLE_GUESS_BY_PIN_INDEX.get(idx) if pinned_here else None

    @_one_reset_call
    def rescan(self) -> list:
        """Re-detect the bodies, republish the port map, drop stale sessions.

        The recovery lever for a DSLR that drops off USB or re-enumerates onto
        a different port mid-session: without it the only way to clear a stale
        PTP session is a restart.

        The new map is published before any session is reconciled, so a session
        that finishes opening after this point is validated against the port
        map as currently published at its next use, under its own lock - the
        reconcile loop cannot see a session that is still inside its
        constructor, and publishing first is what makes that harmless.
        Reconcile, and the list_devices() enumeration returned below, both
        read the port map fresh at the point of each check (see
        _session_matches_map); a _refresh_port_map() from another caller
        landing between this rescan's own publish and its reconcile is
        honoured on that fresh read rather than masked by this rescan's own
        snapshot. The rescan lock serialises overlapping rescans so their
        snapshots publish in order rather than racing.

        This is also the only place a pin may be dropped or moved. The order
        is: publish a provisional map; read a serial from every port whose
        body is unknown; then, and only if every published port now has a
        known body, drop the pins whose bodies are positively absent and
        close the gaps that leaves (see _repack_pins). "Positively absent"
        is the whole point of the guard: a serial that could not be read is
        not evidence a body is gone, so one unreadable port keeps every pin
        exactly where it is and the port is named in the log instead. The map
        is then laid out again against the surviving pins and the sessions
        are reconciled under their own locks.

        Returns:
            list: The device dicts for the freshly detected bodies, in the same
            shape list_devices() returns.
        """
        with self._rescan_lock:
            self._refresh_port_map()
            self._identify_unknown_ports()
            self._drop_seeded_pins_if_none_present()

            pins_changed = False
            with self._map_lock:
                before = dict(self._pins)
                published = list(self._port_map.values())
                unidentified = [
                    port for _model, port in published
                    if port not in self._serial_by_port
                ]
                if unidentified:
                    self.logger.info(
                        f"[gphoto2] rescan: no serial could be read from "
                        f"{unidentified}; every pin is kept"
                    )
                else:
                    present = {
                        self._serial_by_port[port] for _model, port in published
                    }
                    dropped = {
                        i: s for i, s in self._pins.items() if s not in present
                    }
                    for index, serial in dropped.items():
                        del self._pins[index]
                        self._released_indexes.add(index)
                        self._released_serials.add(serial)
                    if dropped:
                        self.logger.info(
                            f"[gphoto2] rescan: dropped pins {dropped} for "
                            "bodies that are positively absent"
                        )
                    self._repack_pins()
                pins_changed = self._pins != before

            if pins_changed:
                self._save_pins()

            self._republish_port_map()

            closed = []
            for idx in list(self._sessions):
                with self._get_camera_lock(idx):
                    if self._session_matches_map(idx) is None:
                        closed.append(idx)

            with self._map_lock:
                pins = dict(self._pins)
                new_map = dict(self._port_map)
            self.logger.info(
                f"[gphoto2] rescan: pins are now {pins}; "
                f"closed stale sessions {closed}; "
                f"port map is now {new_map}"
            )
            return self.list_devices()
