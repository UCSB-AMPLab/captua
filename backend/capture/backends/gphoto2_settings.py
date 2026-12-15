"""Camera settings, stored capture format and exposure in the gphoto2 backend (_SettingsMixin).

Reading and applying a body's DSLR settings, the capture format stored for a
body in the camera registry, the unit's exposure as each session holds it,
and the backend's capabilities. GPhoto2Backend inherits these methods.

Its tests are among backend/tests/unit/test_gphoto2_*.py; run them from
backend/ with `python -m pytest tests/unit/test_gphoto2_*.py -m "not camera"`.

Version: 0.5.0
"""

from pathlib import Path

from .base import IMAGE_FORMATS, normalise_image_format
from ..exposure import KEYS as EXPOSURE_KEYS, GPHOTO2_WIDGETS
from .gphoto2_formats import (
    _IMAGE_FORMAT_MAP,
    _IMAGE_FORMAT_REVERSE_MAP,
    _forget_imageformat_if_changed,
    _ptp_image_format,
    _set_imageformat,
)
from .gphoto2_ports import _hardware_id
from .gphoto2_ptp_session import _MANUAL_FOCUS_MODES
from . import gphoto2_exposure, gphoto2_init


class _SettingsMixin:
    """GPhoto2Backend's settings, stored capture format, exposure and capabilities."""

    def get_dslr_settings(self, camera_index: int) -> dict:
        """Read current DSLR settings from the open PTP session.

        Returns a dict with keys:
            iso (str | None), shutter_speed (str | None), aperture (str | None),
            image_format (str | None), focus_mode (str | None),
            flash_mode (str | None), stored_image_format (str | None)

        image_format is what the camera holds; stored_image_format is the
        format stored for the body (see capture_image_format), None when
        nothing is stored or the body's identity is unknown or ambiguous.
        The stored format is the one the session read at open, so no
        registry file is read here. A gphoto2 error, in opening the session
        or in reading it, is raised as RuntimeError.
        """
        lock = self._get_camera_lock(camera_index)
        with lock:
            try:
                session = self._get_or_open_session(camera_index)
                raw = session.get_info()
                _forget_imageformat_if_changed(session, raw.get("imageformat"))
                return self._settings_dict(camera_index, session, raw)
            except gphoto2_init.gp.GPhoto2Error as exc:
                self.logger.error(
                    f"[gphoto2] Camera {camera_index}: get_dslr_settings failed: {exc}"
                )
                raise RuntimeError(f"Failed to read DSLR settings: {exc}") from exc

    def lens_reads_af(self, camera_index: int) -> "bool | None":
        """Whether the body's focusmode reads AF now; None when it cannot be read.

        Read live under the camera lock, one configuration fetch, because
        the lens switch can be moved during a session. "Manual" and "MF" are
        manual focus; any other value ("One Shot" on a T7) is AF. A widget
        or a session that cannot be read answers None, and the capture
        routes then refuse nothing.
        """
        lock = self._get_camera_lock(camera_index)
        with lock:
            try:
                session = self._get_or_open_session(camera_index)
                mode = session._get_config("focusmode")
            except Exception as exc:
                self.logger.warning(
                    f"[gphoto2] Camera {camera_index}: focusmode could not be read: {exc!r}"
                )
                return None
            if mode is None:
                return None
            session._focus_mode = mode
            return mode not in _MANUAL_FOCUS_MODES

    def apply_dslr_settings(self, camera_index: int, settings: dict) -> dict:
        """Apply a partial dict of DSLR settings via PTP and return updated values.

        Accepted keys (all optional):
            iso (str): PTP iso value e.g. "400"
            shutter_speed (str): PTP shutterspeed e.g. "1/125"
            aperture (str): PTP aperture e.g. "5.6"
            image_format (str): "JPEG" or "RAW+JPEG" ("RAW", the old name,
                is taken as "RAW+JPEG")

        An image_format is kept only when the camera holds it and it is
        stored for the body. The camera's imageformat is read before the
        write; after the write it is read back, and the format is stored
        only when the read-back is the value written. In every other outcome
        (the write refused, the read-back unreadable or different, the store
        or the body's registration failing) the camera is set back to the
        value read before the request, the session's record of the format it
        set is cleared, and RuntimeError is raised, naming the state the
        camera is in as read after the set-back. The format is handled
        before ISO, shutter speed and aperture, so a format that is not kept
        leaves those three unwritten. A body whose identity is unknown or ambiguous has the
        format set on the camera only: nothing is stored, a warning is
        logged, and the settings are returned with stored_image_format None;
        when its camera does not take the value (the write refused, the
        read-back unreadable or different) it is set back as above. ISO,
        shutter speed and aperture are set as they always were.

        Returns the full settings dict (same shape as get_dslr_settings) after
        applying the requested changes. A gphoto2 error in opening the
        session is raised as RuntimeError, before anything is written.
        """
        asked = settings.get("image_format")
        wanted = normalise_image_format(asked) if asked is not None else None
        if asked is not None and wanted is None:
            raise RuntimeError(
                f"A DSLR captures {' or '.join(IMAGE_FORMATS)}, not {asked!r}"
            )
        lock = self._get_camera_lock(camera_index)
        with lock:
            try:
                session = self._get_or_open_session(camera_index)
            except gphoto2_init.gp.GPhoto2Error as exc:
                self.logger.error(
                    f"[gphoto2] Camera {camera_index}: apply_dslr_settings failed: {exc}"
                )
                raise RuntimeError(f"Failed to apply DSLR settings: {exc}") from exc
            hardware_id = None
            if wanted is not None:
                hardware_id = self._body_hardware_id(camera_index, session)
            # The format goes first: when it is not kept, RuntimeError is
            # raised here and nothing else is written. _get_config and
            # _set_config answer a PTP error with None and False.
            if wanted is not None:
                before = session._get_config("imageformat")
                took = _set_imageformat(session, _ptp_image_format(wanted))
                self._keep_chosen_format(
                    camera_index, session, hardware_id, wanted, before, took,
                    session._get_config("imageformat"),
                )
            try:
                for key in ("iso", "shutter_speed", "aperture"):
                    if settings.get(key) is None:
                        continue
                    value = str(settings[key])
                    if session._set_config(GPHOTO2_WIDGETS[key], value):
                        # What this session last set, so the next capture
                        # sets the unit's value again when it differs.
                        session.exposure_set = {**getattr(session, "exposure_set", {}), key: value}
                        # Set by Captua, not changed on the camera: the
                        # setting is no longer confirmed, so the next
                        # capture's check writes the unit's value back
                        # without a row (hold_unit_exposure). This only
                        # takes a confirmation away; it never gives one.
                        getattr(session, "exposure_confirmed", {}).pop(key, None)
                raw = session.get_info()
                _forget_imageformat_if_changed(session, raw.get("imageformat"))
            except gphoto2_init.gp.GPhoto2Error as exc:
                self.logger.error(
                    f"[gphoto2] Camera {camera_index}: apply_dslr_settings failed: {exc}"
                )
                raise RuntimeError(f"Failed to apply DSLR settings: {exc}") from exc
            return self._settings_dict(camera_index, session, raw)

    def _keep_chosen_format(
        self, camera_index, session, hardware_id, wanted, before, took, held
    ) -> None:
        """Store a format the settings route has set, or set the camera back.

        Called with the camera lock held. Returns only when the camera holds
        the format (`held`, the value read back, is the value written) and it
        is stored, or, for a body with no identity (hardware_id None), when
        the camera holds it; otherwise the camera is set back to `before` and
        RuntimeError is raised.
        """
        widget = _ptp_image_format(wanted)
        if not took:
            problem = "the camera refused it"
        elif held is None:
            problem = "the camera's format could not be read back"
        elif held != widget:
            problem = f"the camera reports imageformat={held!r}"
        elif hardware_id is None:
            self.logger.warning(
                f"[gphoto2] Camera {camera_index}: capture format {wanted} is "
                "held by the camera only; the body has no identity of its own, "
                "so nothing is stored for it"
            )
            return
        else:
            try:
                self._write_stored_format(hardware_id, wanted, camera_index, session)
                self.logger.info(
                    f"[gphoto2] Camera {camera_index}: capture format {wanted} "
                    f"stored for {hardware_id}"
                )
                return
            except Exception as exc:
                problem = f"it was not stored ({exc})"
        if before is None:
            state = (
                "the camera could not be set back, because its format before "
                f"the request could not be read; it reports imageformat={held!r}"
            )
        else:
            # The write's success says only that it was sent; the camera is
            # read again to say what it holds.
            session._set_config("imageformat", before)
            now = session._get_config("imageformat")
            if now == before:
                state = f"the camera was set back to imageformat={before!r}"
            elif now is None:
                state = (
                    f"the camera could not be set back to imageformat={before!r}; "
                    "its format could not be read"
                )
            else:
                state = (
                    f"the camera could not be set back to imageformat={before!r}; "
                    f"it holds imageformat={now!r}"
                )
        session.imageformat_set = None
        message = f"Capture format {wanted} was not kept: {problem}; {state}"
        self.logger.error(f"[gphoto2] Camera {camera_index}: {message}")
        raise RuntimeError(message)

    def _settings_dict(self, camera_index: int, session, raw: dict) -> dict:
        # A read of the settings is also the camera's exposure now, for the
        # device rows (held_exposure), with the choices the camera offers
        # now: a body's lists follow its mode dial (one shutter speed and one
        # aperture in P, the full lists in M). The choices take one more
        # config fetch; a fetch that fails leaves the choices as they were.
        session._read_back_exposure("exposure choices read")
        session.exposure_read = {
            **getattr(session, "exposure_read", {}),
            **{key: (None if raw.get(GPHOTO2_WIDGETS[key]) is None else str(raw[GPHOTO2_WIDGETS[key]]))
               for key in EXPOSURE_KEYS},
        }
        return {
            "white_balance": raw.get("whitebalance"),
            "iso": raw.get("iso"),
            "shutter_speed": raw.get("shutterspeed"),
            "aperture": raw.get("aperture"),
            "image_format": _IMAGE_FORMAT_REVERSE_MAP.get(
                raw.get("imageformat", ""), raw.get("imageformat")
            ),
            "focus_mode": raw.get("focusmode"),
            "flash_mode": raw.get("flashmode"),
            "stored_image_format": self._session_stored_format(camera_index, session),
        }

    # ------------------------------------------------------------------
    # Stored capture format
    # ------------------------------------------------------------------

    # The record capture routes put no stored format into a gphoto2
    # capture's configuration: capture_image resolves it under the camera
    # lock (CameraBackend.resolves_capture_format).
    resolves_capture_format = True

    def capture_image_format(self, camera_index: int) -> "str | None":
        """The capture format stored for the body the open session holds, or None.

        None when no session is open at the index, when nothing is stored or
        the registry could not be read at the session's open, and for a body
        whose identity is unknown or ambiguous. No registry file is read.
        """
        return self._session_stored_format(
            camera_index, self._sessions.get(camera_index)
        )

    def _session_stored_format(self, camera_index: int, session) -> "str | None":
        if session is None or self._body_hardware_id(camera_index, session) is None:
            return None
        return getattr(session, "stored_format", None)

    def _body_hardware_id(self, camera_index: int, session) -> "str | None":
        """The hardware id of the body `session` holds at this index, or None.

        The serial is the one the session read at open. None for a body that
        answered no serial; for one whose serial is not the one pinned at
        this index, when a pin exists; and for an ambiguous one: its serial
        is pinned at another index, or cached for another port the published
        map holds.
        """
        if session is None:
            return None
        serial = getattr(session, "serial", "") or ""
        model = getattr(session, "model", None)
        port = getattr(session, "port", None)
        if not serial or not isinstance(model, str):
            return None
        with self._map_lock:
            pinned = self._pins.get(camera_index)
            if pinned is not None and pinned != serial:
                return None
            if any(i != camera_index and s == serial for i, s in self._pins.items()):
                return None
            published = {p for _m, p in self._port_map.values()}
            if any(
                p != port and s == serial and p in published
                for p, s in self._serial_by_port.items()
            ):
                return None
        return _hardware_id(model, serial)

    def _read_stored_format(self, hardware_id: str) -> "tuple[bool, str | None, object]":
        """(readable, format, registry) for the body, read from the file now.

        readable is False when the registry cannot be opened, when it refuses
        writes (it then reads as empty, which says nothing about what is
        stored), and when it holds a value normalise_image_format does not
        recognise; nothing is then set at session open and nothing is
        adopted. A stored RAW, the old name, is read as RAW+JPEG. With no
        registry (the factory returns None) nothing is stored.
        """
        try:
            registry = self._registry_factory()
            if registry is None:
                return True, None, None
            refusal = getattr(registry, "write_refusal", None)
            if refusal:
                self.logger.warning(
                    f"[gphoto2] {hardware_id}: the camera registry cannot be used "
                    f"({refusal}); the camera's own format is left as it is"
                )
                return False, None, registry
            entry = registry.get_camera_by_id(hardware_id)
        except Exception as exc:
            self.logger.warning(
                f"[gphoto2] {hardware_id}: could not read the stored capture "
                f"format ({exc!r}); the camera's own format is left as it is"
            )
            return False, None, None
        role = entry.get("role") if entry else None
        with self._map_lock:
            for _index, (model, port) in self._port_map.items():
                serial = self._serial_by_port.get(port)
                if serial and _hardware_id(model, serial) == hardware_id:
                    if role in ("left", "right"):
                        self._roles_by_port[port] = (hardware_id, role)
                    else:
                        self._roles_by_port.pop(port, None)
        stored = entry.get("image_format") if entry else None
        if stored is None:
            return True, None, registry
        image_format = normalise_image_format(stored)
        if image_format is None:
            self.logger.warning(
                f"[gphoto2] {hardware_id}: the stored capture format {stored!r} "
                f"is not one of {', '.join(IMAGE_FORMATS)}; it is ignored and "
                "the camera's own format is left as it is"
            )
            return False, None, registry
        return True, image_format, registry

    def _body_info(self, camera_index: int, session) -> dict:
        port = getattr(session, "port", None)
        return {
            "model": getattr(session, "model", None),
            "serial": getattr(session, "serial", None) or None,
            "location": f"USB {port}",
            "id": port,
            "index": camera_index,
        }

    def _write_stored_format(
        self, hardware_id: str, image_format: str, camera_index: int, session
    ) -> None:
        """Store the format for the body, registering the body first when needed.

        A registry write that fails propagates, and the session's
        stored_format is then left as it was. With no registry the format is
        kept on the session only.
        """
        registry = self._registry_factory()
        if registry is None:
            self.logger.warning(
                f"[gphoto2] {hardware_id}: capture format {image_format} kept "
                "on the session only; the camera registry is not available"
            )
        else:
            if registry.get_camera_by_id(hardware_id) is None:
                registry.register_resolved(
                    hardware_id, self._body_info(camera_index, session), camera_index
                )
            registry.update_image_format(hardware_id, image_format)
        session.stored_format = image_format

    def _check_produced_format(self, camera_index: int, session, intended, produced):
        """Compare the file a capture produced with the format it was meant to take.

        Called with the camera lock held, after the download. When nothing
        was intended nothing is checked. When the file's type (`.cr2` or
        not) disagrees with the intended format, the session's record of the
        format it set is cleared, so the next capture writes the format
        again, and a warning is logged; the system log row to write is
        returned, for the caller to write once the lock is released.
        Otherwise None. The capture's file is kept either way.
        """
        if intended is None:
            return None
        meant_raw = _ptp_image_format(intended) == _IMAGE_FORMAT_MAP["RAW+JPEG"]
        made_raw = Path(produced).suffix.lower() == ".cr2"
        if meant_raw == made_raw:
            return None
        meant = normalise_image_format(intended) or "JPEG"
        made = "RAW+JPEG" if made_raw else "JPEG"
        session.imageformat_set = None
        detail = (
            f"camera {camera_index} was meant to capture {meant} and produced "
            f"{made} ({Path(produced).name}); the next capture sets the format "
            "again"
        )
        self.logger.warning(f"[gphoto2] Camera {camera_index}: {detail}")
        return {
            "level": "WARN",
            "action": "capture_format_mismatch",
            "subject": f"camera {camera_index}",
            "detail": detail,
        }

    def _set_stored_format_when_identified(self, camera_index: int, session) -> None:
        """Load and set the stored format for a session whose serial was read after open.

        Called with the camera lock held, by list_devices and
        _identify_unknown_ports, once they have given an open session the
        serial its open could not read. The camera's imageformat is read
        again first, since the value read at open may no longer hold; the
        step is then the one a session open runs, with the same
        no-write-when-equal and adoption rules.
        """
        try:
            session.opened_imageformat = session._get_config("imageformat")
        except Exception:
            session.opened_imageformat = None
        self._set_stored_format_at_open(camera_index, session)

    def _set_stored_format_at_open(self, camera_index: int, session) -> None:
        """Read the body's stored format and set it on a session that has just opened.

        Called from _open_identified_session, with the camera lock held, once
        the body has been confirmed as the one this index is for. This is the
        one registry read a session makes; the format read is kept as
        session.stored_format. When the camera already holds the stored
        format nothing is written and the session records it as set. When
        nothing is stored for a body whose identity is known, the format may
        be adopted from the camera (see _adopt_format). A body whose identity
        is unknown or ambiguous, or whose registry entry cannot be read, has
        nothing set; for one with no identity a warning says so, since a
        page capture on it is refused while its identity is ambiguous
        (_read_stored_format_for_capture_locked).
        session.stored_format_of is the identity whose entry was read. No
        failure here fails the open.
        """
        try:
            hardware_id = self._body_hardware_id(camera_index, session)
            if hardware_id is None:
                self.logger.warning(
                    f"[gphoto2] Camera {camera_index}: the body has no identity, unknown "
                    "or ambiguous, so its stored capture format cannot be read; a page "
                    "capture is refused while its identity is ambiguous, and taken in "
                    "the format the camera holds when it answered no serial"
                )
                return
            session.stored_format_of = hardware_id
            readable, stored, _registry = self._read_stored_format(hardware_id)
            # The one registry read of the open: the unit's exposure is read
            # from it too (_settle_exposure_at_open).
            session._open_registry = (_registry,)
            if not readable:
                return
            if stored is None:
                stored = self._adopt_format(camera_index, session, hardware_id)
                if stored is None:
                    return
            session.stored_format = stored
            widget = _ptp_image_format(stored)
            if getattr(session, "opened_imageformat", None) == widget:
                session.imageformat_set = widget
                return
            if _set_imageformat(session, widget):
                self.logger.info(
                    f"[gphoto2] Camera {camera_index}: capture format {stored} "
                    "set at session open"
                )
            else:
                self.logger.warning(
                    f"[gphoto2] Camera {camera_index}: the stored capture format "
                    f"{stored} could not be set at session open; the next "
                    "capture writes it again, and a page capture is refused "
                    "if the camera refuses it then"
                )
        except Exception as exc:
            self.logger.warning(
                f"[gphoto2] Camera {camera_index}: the stored capture format was "
                f"not applied at session open ({exc!r})"
            )

    def _adopt_format(self, camera_index: int, session, hardware_id: str):
        """Store the format the camera held at session open; return the stored one.

        After a unit's first session with a body whose camera holds "L" or
        "RAW", the unit owns that body's format: it is stored, and a format
        later changed on the camera's own menu is set back at the next
        session open or after the next capture that produces the other file
        type. Only a widget value Captua itself sets for a format is adopted:
        the values of _IMAGE_FORMAT_MAP, "L" for JPEG and "RAW" for
        RAW+JPEG. Any other value ("RAW + L", another JPEG size, anything
        unknown) is logged and not adopted: nothing is stored and nothing is
        set, and the camera's own format governs until a format is chosen.

        The entry is read again inside the registry's write lock
        (CameraRegistry.adopt_image_format): when it already holds a format,
        that format is returned and nothing is written. Returns None when
        nothing is stored.
        """
        held = getattr(session, "opened_imageformat", None)
        if held is None:
            self.logger.info(
                f"[gphoto2] Camera {camera_index}: no capture format is stored "
                "and the camera's could not be read; nothing is stored"
            )
            return None
        adopted = next(
            (name for name, widget in _IMAGE_FORMAT_MAP.items() if widget == held),
            None,
        )
        if adopted is None:
            self.logger.warning(
                f"[gphoto2] Camera {camera_index}: the camera holds "
                f"imageformat={held!r}, which is not the value Captua sets for "
                f"{' or '.join(IMAGE_FORMATS)}; nothing is stored, and the "
                "camera's own format is used until a format is chosen"
            )
            return None
        try:
            registry = self._registry_factory()
            if registry is None:
                return None
            value = registry.adopt_image_format(
                hardware_id, adopted, self._body_info(camera_index, session),
                camera_index,
            )
        except Exception as exc:
            self.logger.warning(
                f"[gphoto2] Camera {camera_index}: the camera's capture format "
                f"{adopted} could not be stored ({exc!r}); it is adopted at the "
                "next session open"
            )
            return None
        stored = normalise_image_format(value)
        if value != adopted:
            if stored is None:
                self.logger.warning(
                    f"[gphoto2] {hardware_id}: the stored capture format "
                    f"{value!r} is not one of {', '.join(IMAGE_FORMATS)}; it is "
                    "ignored and the camera's own format is left as it is"
                )
            return stored
        self.logger.info(
            f"[gphoto2] Camera {camera_index}: adopted the camera's capture "
            f"format {adopted} (imageformat={held!r}) as the stored format "
            f"for {hardware_id}"
        )
        return adopted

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
            "zoom_steps": False,
            "focus_lock": False,
            "autofocus_calibration": False,
            "dslr_settings": True,
            "image_formats": list(IMAGE_FORMATS),
        }

    def get_backend_name(self) -> str:
        return "gphoto2"

    # ------------------------------------------------------------------
    # The unit's exposure (capture.exposure)
    # ------------------------------------------------------------------

    def exposure_keys(self) -> tuple:
        """Every setting of the unit's exposure is set on a DSLR."""
        return EXPOSURE_KEYS

    def _settle_exposure_at_open(self, camera_index: int, session, fresh: bool = False) -> None:
        """Set the unit's exposure on a session that has just opened, under the camera lock.

        The choice is read from the registry the open has already read for
        the stored format, when it did (a registry that could not be opened
        then gives no choice); otherwise, and with `fresh`, the registry is
        opened now. A change an administrator made is taken by the next
        session that opens. A registry that refuses writes reads as empty,
        which says nothing about what is chosen: the session is then marked
        as not having read the choice (_exposure_unread), as it is when the
        registry cannot be opened, and capture_image calls this again before
        each capture until the choice is read. No failure here fails the open.
        """
        tried = None if fresh else getattr(session, "_open_registry", None)
        session._open_registry = None
        try:
            registry = tried[0] if tried is not None else self._registry_factory()
            refusal = getattr(registry, "write_refusal", None) if registry is not None else None
            if refusal:
                raise RuntimeError(f"the camera registry cannot be used ({refusal})")
            chosen = registry.get_exposure() if registry is not None else None
            session._exposure_unread = False
        except Exception as exc:
            self.logger.warning(
                f"[gphoto2] Camera {camera_index}: the unit's exposure could not be "
                f"read ({exc!r}); the camera keeps its own settings until it can be read"
            )
            chosen = None
            session._exposure_unread = True
        try:
            session.settle_exposure(chosen)
        except Exception as exc:
            self.logger.warning(
                f"[gphoto2] Camera {camera_index}: the unit's exposure was not set "
                f"at session open ({exc!r})"
            )

    def held_exposure(self) -> dict:
        """The exposure of each open session, by index, as a device row carries it, with its hardware id.

        No camera is asked and no lock is taken: what the sessions read at
        open, or at the latest settings read, and what they could not set.
        """
        out = {}
        for idx, session in list(self._sessions.items()):
            hardware_id = self._body_hardware_id(idx, session)
            if hardware_id is None and isinstance(getattr(session, "model", None), str):
                # The id the device rows give a body with no usable identity.
                hardware_id = _hardware_id(session.model, f"idx{idx}")
            out[idx] = {**gphoto2_exposure._session_exposure(session), "hardware_id": hardware_id}
        return out

    def settle_unit_exposure(self) -> None:
        """Set the unit's exposure on every open session now, each under its camera lock.

        Called after an administrator changes it; a body with no open
        session takes it when its session opens.
        """
        for idx in sorted(list(self._sessions)):
            try:
                with self._get_camera_lock(idx):
                    session = self._sessions.get(idx)
                    if session is not None:
                        self._settle_exposure_at_open(idx, session, fresh=True)
            except Exception as exc:
                self.logger.warning(
                    f"[gphoto2] Camera {idx}: the unit's exposure was not set ({exc!r})"
                )

    def refresh_exposure_choices(self, wait: bool = False) -> None:
        """Read again the exposure choices of every open session, each under its camera lock.

        For the unit's exposure report (GET and PUT /cameras/exposure), not
        the device rows, which are polled. A body's lists follow its mode
        dial, so the report reads them when it is built. Only sessions
        already open are read; none is opened. With `wait` False a camera
        whose lock is held (a capture, a settings read, a preview frame) is
        skipped; with True it is waited for, as settle_unit_exposure waits.
        One config fetch per session read. A camera skipped, or a fetch that
        fails, keeps the choices it had.
        """
        for idx in sorted(list(self._sessions)):
            lock = self._get_camera_lock(idx)
            try:
                if not lock.acquire(blocking=wait):
                    continue
            except Exception as exc:
                self.logger.warning(
                    f"[gphoto2] Camera {idx}: the exposure choices were not read ({exc!r})"
                )
                continue
            try:
                session = self._sessions.get(idx)
                if session is not None:
                    session._read_back_exposure("exposure choices read")
            except Exception as exc:
                self.logger.warning(
                    f"[gphoto2] Camera {idx}: the exposure choices were not read ({exc!r})"
                )
            finally:
                lock.release()

    def held_body_count(self) -> "int | None":
        """How many bodies the port map holds; no bus scan, no session, no wait.

        _map_lock is held across an autodetect, so the lock is only tried:
        when it is taken, the count last published with the map is given
        (None before the first).
        """
        if not self._map_lock.acquire(blocking=False):
            return getattr(self, "_published_body_count", None)
        try:
            count = len(self._port_map)
            self._published_body_count = count
            return count
        finally:
            self._map_lock.release()
