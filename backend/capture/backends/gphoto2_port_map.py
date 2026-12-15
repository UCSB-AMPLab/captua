"""The index pins and the port map of the gphoto2 backend (_PortMapMixin).

A camera index names a body: the first serial read at an index pins it
there, and the pins are kept between runs in the bindings file. The port map
lays the detected bodies out on indices by those pins (_lay_out_ports) and
is rebuilt when the bus changes. GPhoto2Backend inherits these methods.

Its tests are among backend/tests/unit/test_gphoto2_*.py; run them from
backend/ with `python -m pytest tests/unit/test_gphoto2_*.py -m "not camera"`.

Version: 0.5.0
"""

import json
import threading
from pathlib import Path

from .base import normalise_camera_model
from .gphoto2_init import _CameraLock
from . import camera_log_lines, gphoto2_formats, gphoto2_init, gphoto2_ports


def _lay_out_ports(detected, pins, serial_by_port) -> "dict[int, tuple[str, str]]":
    """Lay detected (model, port) pairs out on camera indices; see GPhoto2Backend._build_port_map.

    In detection order: a body whose serial is pinned takes the first index
    pinned to it, unless this layout has already given that index out;
    every other body takes the lowest index neither given out nor pinned.
    """
    port_map: dict[int, tuple[str, str]] = {}
    for model, port in detected:
        index = _pinned_index(serial_by_port.get(port), pins)
        if index is None or index in port_map:
            index = 0
            while index in port_map or index in pins:
                index += 1
        port_map[index] = (model, port)
    return port_map


def _pinned_index(serial, pins) -> "int | None":
    """The first index pinned to this serial, or None for no serial or no pin."""
    if not serial:
        return None
    for pinned_index, pinned_serial in pins.items():
        if pinned_serial == serial:
            return pinned_index
    return None


# Where the index -> body bindings are kept between runs, next to cameras.json
# in the projects root. Owned by this backend alone; the picamera2 path has no
# equivalent because a CSI camera's index is its physical connector.
_BINDINGS_FILENAME = "camera-bindings.json"
_BINDINGS_VERSION = 1

# How many camera indices are sides of the rig. Indices below this are the
# operator's left and right - a dual capture asks for exactly 0 and 1 (see
# app/api/cameras.py, which refuses unless both are connected). Indices at or
# above it are parking: somewhere a body that is not one of the two sides can
# sit, visible and usable, until an explicit rescan gives it a side.
_SIDE_COUNT = 2


class _PortMapMixin:
    """GPhoto2Backend's index pins and port map."""

    # ------------------------------------------------------------------
    # Persistent index -> body bindings
    # ------------------------------------------------------------------

    def _bindings_path(self) -> "Path | None":
        """Where the bindings live, or None when there is nowhere to keep them.

        The import is function-local, exactly as camera_registry does it: this
        module is reached from capture.service, so a module-level import of the
        app config would be circular. When it fails - a test process with no
        app config - persistence is simply off. It is off too while the storage
        override names a root that cannot take writes (writable_projects_dir
        raises StorageUnavailableError), so the save's mkdir never builds the
        projects tree on the SD card.
        """
        try:
            from app.core.config import settings
            from app.core.storage_override import writable_projects_dir

            return writable_projects_dir(settings) / _BINDINGS_FILENAME
        except Exception:
            return None

    def _load_pins(self):
        """Seed the pins from the bindings file, once, at construction.

        Which index is the left-hand camera is the operator's decision, and a
        restart is not a reason to ask them again: without this, a reboot with
        the bodies enumerating the other way round silently swaps the pages.
        Only the pins are restored - the port cache starts empty, because a usb
        devnum from a previous boot means nothing - so both indices begin
        reserved and the bodies land on provisional indices until the first
        identification puts them back where they belong, the same path this
        backend takes after a power-cycle.

        A missing file is the normal first-run case. A file that cannot be read
        or does not hold the expected shape is reported and ignored: bad
        bindings must degrade to a positional map, never to an exception on a
        camera backend that is about to be asked for a preview.
        """
        path = self._bindings_path()
        # No path means the file could not be read at all (no app config, or
        # a storage root that cannot take writes); _save_pins then merges
        # with whatever the file holds by the time it can be written.
        self._bindings_unread = path is None
        if path is None or not path.exists():
            return
        try:
            pins = self._parse_bindings(path)
        except Exception as exc:
            self.logger.warning(
                f"[gphoto2] {path} is unreadable ({exc}); starting with no "
                "camera bindings - the indices will be assigned positionally "
                "until the bodies are read again"
            )
            return
        if not pins:
            return
        self._pins = pins
        self._seeded_serials = set(pins.values())
        self.logger.info(f"[gphoto2] seeded camera bindings from {path}: {pins}")

    @staticmethod
    def _parse_bindings(path) -> dict:
        """The pins a bindings file holds; raises on any file that is not in canonical form."""
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") != _BINDINGS_VERSION:
            raise ValueError(
                f"version {data.get('version')!r} is not {_BINDINGS_VERSION}"
            )
        pins = {}
        for key, serial in data["pins"].items():
            # The file is only ever written by _save_pins, in canonical
            # form: decimal index strings and stripped serials. Anything
            # else is a hand edit or corruption, and a key that is not
            # canonical can collapse onto another index ("00" onto 0) or
            # a serial can never match the stripped value a body answers.
            if not isinstance(serial, str) or not serial or serial != serial.strip():
                raise ValueError(f"binding {key!r} has no canonical serial")
            index = int(key)
            if index < 0 or str(index) != key:
                raise ValueError(f"binding {key!r} is not a camera index")
            if index in pins:
                raise ValueError(f"index {index} is bound twice")
            if serial in pins.values():
                # Two indices bound to one body would reserve a side for
                # a body that can only ever be laid on the other one;
                # that is not a binding set, it is a corrupt one.
                raise ValueError(f"serial {serial!r} is bound to two indices")
            pins[index] = serial
        return pins

    def _save_pins(self):
        """Persist the pins after any change, so a restart keeps left and right.

        The snapshot is taken under _map_lock and the write happens outside it:
        an atomic_write is a temp file, an fsync and a rename, and holding the
        map lock across that would block every capture and preview on the SD
        card. Callers must therefore not already hold _map_lock.

        _save_lock is held across both, though, so saves happen one at a time
        and each writes the pins as they stand when its turn comes. Without it
        two saves can take their snapshots in one order and complete in the
        other, leaving an obsolete set on disk - and they would share
        atomic_write's single temp name besides.

        Nothing here raises. A bindings file that cannot be written costs the
        operator a re-confirmation after the next restart; it must never cost
        them the capture they are in the middle of.
        """
        path = self._bindings_path()
        if path is None:
            return
        with self._save_lock:
            with self._map_lock:
                snapshot = {
                    str(index): serial for index, serial in self._pins.items()
                }
                released_indexes = set(getattr(self, "_released_indexes", ()))
                released_serials = set(getattr(self, "_released_serials", ()))
            if getattr(self, "_bindings_unread", False):
                # This backend never read the file (the root could not take
                # writes when it started), so its pins were seeded from
                # nothing. The file is read now, under the same lock, and its
                # pins kept wherever neither the index nor the body is, or has
                # been released from, one of this backend's: the current pins
                # win, a pin a rescan dropped stays dropped, and the
                # operator's bindings for the rest are not overwritten. The
                # pins in memory are left as they are.
                try:
                    on_disk = self._parse_bindings(path) if path.exists() else {}
                except Exception as exc:
                    self.logger.warning(f"[gphoto2] {path} is unreadable ({exc}); not merged")
                    on_disk = {}
                taken = set(snapshot.values()) | released_serials
                for index, serial in on_disk.items():
                    if (
                        str(index) not in snapshot
                        and index not in released_indexes
                        and serial not in taken
                    ):
                        snapshot[str(index)] = serial
                        taken.add(serial)
                snapshot = dict(sorted(snapshot.items(), key=lambda kv: int(kv[0])))
            payload = json.dumps(
                {"version": _BINDINGS_VERSION, "pins": snapshot}, indent=2
            )
            try:
                # The projects root is created the same way CameraRegistry
                # creates it, so a unit that has not held a project yet still
                # keeps its left/right across the first restart.
                path.parent.mkdir(parents=True, exist_ok=True)
                gphoto2_formats.atomic_write(
                    path, lambda tmp: Path(tmp).write_text(payload, encoding="utf-8")
                )
            except Exception as exc:
                self.logger.warning(
                    f"[gphoto2] could not save the camera bindings to {path} "
                    f"({exc}); they hold for this process but will not survive "
                    "a restart"
                )

    def _drop_seeded_pins_if_none_present(self) -> bool:
        """Forget the seeded bindings when the whole rig has been replaced.

        Seeded pins reserve indices for bodies from a previous run. If a
        complete identification shows that not one of those bodies is on the
        bus, the reservations are meaningless - no left/right can be confused,
        because neither of the remembered bodies is here - and holding them
        would leave a working pair of cameras sitting on provisional indices
        until someone thought to rescan. So the pins are dropped, the map is
        laid out again, and the bodies that are actually present are pinned
        where they land.

        Two guards. Only complete knowledge counts: one port whose serial could
        not be read means nothing is dropped, because an unreadable
        body is not an absent one. And one surviving seeded body is enough to
        keep every pin, so the camera that is still there keeps its side and
        the newcomer waits at a provisional index for the operator's rescan -
        the same rule that applies within a running process.
        """
        with self._map_lock:
            if not self._seeded_serials:
                return False
            published = list(self._port_map.values())
            if not published:
                return False
            if any(port not in self._serial_by_port for _model, port in published):
                return False
            present = {self._serial_by_port[port] for _model, port in published}
            if self._seeded_serials & present:
                # At least one remembered body is here; the bindings stand.
                self._seeded_serials.clear()
                return False
            seeded = dict(self._pins)
            self._pins.clear()
            self._seeded_serials.clear()

        self.logger.info(
            f"[gphoto2] none of the bound bodies {sorted(seeded.values())} is "
            f"present; dropping those bindings and binding what is here"
        )
        self._republish_port_map()
        with self._map_lock:
            fresh = [
                (index, port)
                for index, (_model, port) in sorted(self._port_map.items())
            ]
            cache = dict(self._serial_by_port)
        for index, port in fresh:
            serial = cache.get(port)
            if serial:
                self._learn_serial(index, port, serial)
        self._save_pins()
        return True

    # ------------------------------------------------------------------
    # Port map management
    # ------------------------------------------------------------------

    def _build_port_map(
        self,
        pins: dict[int, str],
        serial_by_port: dict[str, str],
        detected: "list[tuple[str, str]] | None" = None,
    ) -> dict[int, tuple[str, str]]:
        """Lay the detected bodies out on camera indices, by identity where known.

        An index is the operator's left/right, so it must follow the body, not
        the body's position in autodetect(). The rule, applied in autodetect
        order: a body whose serial is known and pinned takes its pinned index;
        every other body - serial unknown, unreadable, or known but not pinned
        anywhere - takes the lowest index that is neither already taken by this
        build nor reserved by a pin. An index pinned to a body that is not
        present therefore stays empty rather than being handed to whichever
        body happened to enumerate first. With no pins and an empty cache the
        result is the positional map, in autodetect order.

        Ports the given detection does not report are dropped from the serial
        cache and the body-model cache: a usb devnum is not reused until the
        bus counter wraps, so a port that is gone carries no information about
        the body that left it.

        The pins and the serial cache are passed in rather than read from
        self, and the body-model cache is pruned on self directly: this is the
        single builder for the map and every caller of it already holds
        _map_lock, so taking that lock here would deadlock. Passing
        the live dicts (not copies) is deliberate - the cache prune above is a
        write the callers want to keep. `detected` is the autodetect result to
        lay out; when it is None a fresh autodetect() runs and is remembered,
        so a caller that only wants the same detection re-laid against new
        identity knowledge can pass it back in.
        """
        if detected is None:
            detected = self._autodetect_locked()
        self._prune_port_caches_locked(
            {port for _model, port in detected}, serial_by_port
        )
        port_map = _lay_out_ports(detected, pins, serial_by_port)
        self._log_port_map_changes(port_map)
        if self._log_lines is not None:
            for index, (_model, port) in port_map.items():
                self._log_lines.occupy(index, port, serial_by_port.get(port))
        if not port_map:
            self.logger.warning("[gphoto2] No cameras detected by autodetect().")
        return port_map

    def _autodetect_locked(self) -> "list[tuple[str, str]]":
        """Run autodetect() and remember its result, the USB attachments and the time. Called with _map_lock held."""
        with camera_log_lines.unattributed():
            raw = gphoto2_init.gp.Camera.autodetect()
        detected = [(raw[i][0], raw[i][1]) for i in range(len(raw))]
        self._usb_attachments = {port: gphoto2_init._usb_attachment(port) for _, port in detected}
        self._last_detected = list(detected)
        self._last_scan_at = gphoto2_init._monotonic()
        return detected

    def _prune_port_caches_locked(self, present, serial_by_port) -> None:
        """Drop the ports not present from the serial, body-model and role caches, in place. Called with _map_lock held."""
        for cache in (serial_by_port, self._body_model_by_port, self._roles_by_port):
            for port in list(cache):
                if port not in present:
                    del cache[port]

    def _log_port_map_changes(self, port_map: dict[int, tuple[str, str]]) -> None:
        """Log the cameras that were added or moved, and those that went away.

        The map is rebuilt on every preview and capture request, so logging
        every entry each time fills the log with identical lines. Only the
        difference from the map last logged is written: an entry is logged as
        detected when its index is new or now holds another model or port,
        and an index that left the map is logged as no longer detected. An
        unchanged map logs nothing. Called from _build_port_map(), whose
        callers hold _map_lock, which also guards _logged_port_map.
        """
        previous = self._logged_port_map
        for index in sorted(port_map):
            entry = port_map[index]
            if previous is None or previous.get(index) != entry:
                model, port = entry
                self.logger.info(
                    f"[gphoto2] Detected camera {index}: {model} on {port}"
                )
        if previous:
            for index in sorted(previous):
                if index not in port_map:
                    model, port = previous[index]
                    self.logger.info(
                        f"[gphoto2] Camera {index}: {model} on {port} "
                        "is no longer detected"
                    )
        self._logged_port_map = dict(port_map)

    def _refresh_port_map(self):
        with self._map_lock:
            self._port_map = self._build_port_map(self._pins, self._serial_by_port)
            self._published_body_count = len(self._port_map)

    def _port_map_is_current(self, camera_index: int) -> bool:
        """Can is_camera_connected() answer for this index without a bus scan?

        Only when all of these hold: a scan has run within
        _ROUTINE_SCAN_MIN_S, the published map has an entry for this index,
        and every published port's device node still exists (see
        _port_node_exists). A body that left or re-enumerated has lost its
        node, so any other answer means the map may be out of date and the
        caller scans. The map and the scan time are read under _map_lock; the
        node checks are filesystem lookups made after it is released.
        """
        with self._map_lock:
            port_map = dict(self._port_map)
            last_scan_at = self._last_scan_at
        if last_scan_at is None or gphoto2_init._monotonic() - last_scan_at >= gphoto2_ports._ROUTINE_SCAN_MIN_S:
            return False
        if camera_index not in port_map:
            return False
        return all(gphoto2_ports._port_node_exists(port) for _model, port in port_map.values())

    def _republish_port_map(self):
        """Re-lay the last detection against the pins and cache as they are now.

        Identification and re-packing change where a body belongs without
        changing which bodies are on the bus, so the map they produce must
        come from the detection already in hand - a second autodetect() would
        be a wasted USB enumeration and a chance for the two halves of one
        reconcile to disagree.
        """
        with self._map_lock:
            self._port_map = self._build_port_map(
                self._pins, self._serial_by_port, self._last_detected
            )
            self._published_body_count = len(self._port_map)

    def _get_port_map(self) -> dict[int, tuple[str, str]]:
        with self._map_lock:
            if not self._port_map:
                self._port_map = self._build_port_map(
                    self._pins, self._serial_by_port
                )
                self._published_body_count = len(self._port_map)
            return dict(self._port_map)

    def _published_port_map(self) -> dict[int, tuple[str, str]]:
        """The port map as last published, read under _map_lock; never scans.

        Unlike _get_port_map(), an empty map is returned as it is: after a
        completed scan it means no bodies are on the bus.
        """
        with self._map_lock:
            return dict(self._port_map)

    def _port_map_for(self, may_scan: bool) -> dict[int, tuple[str, str]]:
        """The port map for a session lookup: _get_port_map(), or with may_scan
        False the published map without a scan.

        The one exception to "without a scan" is a backend on which no scan
        has completed since start (_last_scan_at is None): there the
        published map is empty because nothing has looked yet, not because
        the bus is empty, so _get_port_map() builds it as before.
        """
        if may_scan:
            return self._get_port_map()
        with self._map_lock:
            scanned = self._last_scan_at is not None
        if not scanned:
            return self._get_port_map()
        return self._published_port_map()

    def camera_model(self, camera_index: int) -> "str | None":
        """The model of the body at this index, from the session or the map.

        The open session is the one a capture at this index just used, so
        its model is preferred: first the body's own name, read once at
        session open, then libgphoto2's abilities name. With no session (one
        can be closed between the capture and this lookup) the port map's
        entry decides: the body's own name cached at its last open, when that
        cache still describes the same body (see _cached_body_model), else
        the entry's own model, which is autodetect()'s name. Nothing is built
        here: an empty map stays empty rather than going through
        _get_port_map(), which would run autodetect(). All of it is read
        without _map_lock, so a lookup never waits behind an enumeration: the
        map and the cache entries are only ever replaced whole, and a dict
        lookup is atomic.
        """
        session = self._sessions.get(camera_index)
        if session is not None:
            for attr in ("body_model", "model"):
                model = normalise_camera_model(getattr(session, attr, None))
                if model is not None:
                    return model
        entry = self._port_map.get(camera_index)
        if not entry:
            return None
        return self._cached_body_model(*entry) or normalise_camera_model(entry[0])

    def _remember_body_model(self, model: str, port: str, serial: str,
                             body_model: "str | None"):
        """Record what the session just opened on `port` called itself.

        Written on every open, whether or not the body turns out to belong at
        the index, since it is a true observation about the port; a body that
        answered no model clears what an earlier one left.
        """
        with self._map_lock:
            if body_model:
                self._body_model_by_port[port] = (model, serial, body_model)
            else:
                self._body_model_by_port.pop(port, None)

    def _cached_body_model(self, model: str, port: str) -> "str | None":
        """The body model cached for `port`, if it is still the same body.

        Same body means the map entry names the same abilities model on the
        same port, and the backend's serial for that port is the serial the
        session read: a different serial, or a serial now known where the
        session read none, is a different body and gets nothing.
        """
        cached = self._body_model_by_port.get(port)
        if cached is None:
            return None
        cached_model, cached_serial, body_model = cached
        if cached_model != model or self._serial_by_port.get(port, "") != cached_serial:
            return None
        return normalise_camera_model(body_model)

    def _learn_serial(self, camera_index: int, port: str, serial: str) -> bool:
        """Record that `port` answered `serial`, and pin the index if it is free.

        Two separate facts are written here. The cache entry (port -> serial)
        is what keeps a body on its index across refreshes while its port
        lives. The pin (index -> serial) is what keeps it on that index after
        the port has gone.

        A pin is written on the *first* serial read at an index, not after some
        later confirmation: an index that has been used but left unpinned is an
        index a different body can silently be published on, which is exactly
        the substitution the pins exist to prevent. The pin is refused only
        when it would overwrite one - the index is already pinned, or the
        serial is already pinned elsewhere - and in that case the cache entry
        is still written, since it is a true observation either way.

        Callers must have released any PTP claim on `port` before calling
        this: what is written here is visible to every other thread at once.
        A new pin is written through to the bindings file, outside the lock,
        so it survives a restart. Returns True when the pins or the cache
        changed.
        """
        if not serial:
            return False
        changed = False
        pinned_now = False
        with self._map_lock:
            if self._serial_by_port.get(port) != serial:
                self._serial_by_port[port] = serial
                changed = True
            if (
                camera_index not in self._pins
                and serial not in self._pins.values()
            ):
                self._pins[camera_index] = serial
                changed = True
                pinned_now = True
                self.logger.info(
                    f"[gphoto2] Camera {camera_index}: pinned to body "
                    f"{serial!r} (on {port})"
                )
        self._note_occupant(camera_index, port, serial)
        if pinned_now:
            self._save_pins()
        return changed

    def _pinned_serial_confirmed_by_port(self, camera_index: int, port: str) -> str:
        """The serial pinned at `camera_index`, if `port` is known to hold it; else "".

        For a row whose body did not answer a serial just now. A pin on its
        own does not say which body is on a port: the map never lays an
        unidentified body on a pinned index, so a body found there without a
        serial is there either because its port answered the pinned serial
        before, or because the map predates the pin. Only the first is
        evidence, so the pin is used only when the serial cached for this
        same port is the pinned one. A usb devnum is not reused until the bus
        counter wraps, so that earlier read still names the body on it.
        """
        with self._map_lock:
            pinned = self._pins.get(camera_index)
            if pinned and self._serial_by_port.get(port) == pinned:
                return pinned
        return ""

    def _contradicts_pins(self, camera_index: int, serial: str) -> bool:
        """True if `serial` at `camera_index` disagrees with the pins."""
        if not serial:
            return False
        with self._map_lock:
            pinned = self._pins.get(camera_index)
            elsewhere = next(
                (i for i, s in self._pins.items() if s == serial), None
            )
        return (pinned is not None and pinned != serial) or (
            elsewhere is not None and elsewhere != camera_index
        )

    def _repack_pins(self):
        """Give a parked body a side that a dropped pin has freed.

        Called only from rescan(), and only once every published body has been
        positively identified.

        Only pins at or above _SIDE_COUNT move, and only into a side index that
        is free. A body already on a side stays on it: the operator has that
        camera physically placed and labelled, and moving it is not a tidy-up,
        it is silently swapping their left and right. So when A is unplugged
        from {0: A, 1: B}, the answer is {1: B} - a hole at index 0 waiting for
        a replacement - and not {0: B}. What does move is a newcomer that had
        nowhere to go: {1: B, 2: C} becomes {0: C, 1: B}, with B still on the
        side it was on.

        Lowest parked pin first, so several waiting bodies fill the free sides
        in the order they were first seen. Callers must hold _map_lock.
        """
        while True:
            parked = sorted(i for i in self._pins if i >= _SIDE_COUNT)
            free = [i for i in range(_SIDE_COUNT) if i not in self._pins]
            if not parked or not free:
                return
            self._pins[free[0]] = self._pins.pop(parked[0])
            self._released_indexes.add(parked[0])

    def _get_camera_lock(self, camera_index: int) -> threading.Lock:
        with self._map_lock:
            if camera_index not in self._session_locks:
                self._session_locks[camera_index] = _CameraLock(
                    camera_index, self._log_lines
                )
            return self._session_locks[camera_index]
