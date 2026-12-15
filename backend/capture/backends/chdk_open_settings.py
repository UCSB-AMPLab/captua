"""
This module deals with the settings the CHDK backend sets on a body
when it is opened, the tables they come from, and the unit's exposure
(ChdkOpenSettingsMixin).

When a body first reaches record mode after it is opened, the backend
releases the focus lock, settles the zoom and the focus, sets the clock, and
then sets each setting in _OPEN_SETTINGS and reads it back: the shooting
mode (P) first, then the ND filter (out), the flash (off), the JPEG quality
(the highest) and the picture size (the largest). The Lua and the values
were read off two Canon PowerShot A2500s under CHDK 1.5.1 (firmware 100a) on
8 December 2026. A setting the camera refuses or reads back with another
value is logged and named in the device row; it never stops a capture. A
body opened again has them all sent again.

The unit's exposure (capture.exposure) reaches a CHDK body two ways. Its
white balance and ISO are set after the settings above, through
_EXPOSURE_OPEN_SETTINGS, from the value the administrator chose, and read
back; the device row offers the A2500's names for them (_EXPOSURE_CHOICES)
and reports what was read back. When an administrator changes the choice,
settle_unit_exposure sends the mode, the fixed settings and the new values
to every open body at once. Its shutter speed goes with every capture, as
shoot()'s shutter_speed, from the capture's CameraConfig
(_CAPTURE_EXPOSURE_KEYS). A capture's configuration carries these three
(ChdkBackend.capture_exposure_keys), and after the shot its white balance
and ISO are replaced by the values the body confirmed, None where it did
not (_record_held_exposure), so its record holds no value the body was not
confirmed to hold.

Its tests are in backend/tests/unit (test_chdk_open_settings.py,
test_chdk_a2500_settings.py, test_unit_exposure.py); run them with pytest
from backend/.

Version: 0.5.0
"""

import functools
from typing import NamedTuple

from ..exposure import KEYS as EXPOSURE_KEYS, iso_number
from .chdk_errors import _name_failure
from .chdk_wire import _SCRIPT_ERROR_PREFIX


# Settings set on every body when it is opened, after the clock, and read back
# (NEH-365). Each entry's set script, read script and the value the read
# answers were read off two Canon PowerShot A2500s (CHDK 1.5.1, platform
# a2500, firmware 100a, propset 6) on 8 December 2026, and each value's effect
# was confirmed in a picture the camera then took. The entries are sent in
# this order, all in record mode. The shooting mode goes first: in a scene
# mode (the A2500's LIVE) an ISO setting is ignored, and setting a mode makes
# the camera load that mode's own white balance, so the mode is set before
# every other setting. Property numbers are taken by name from CHDK's
# propcase module, never as numbers. The ND filter is CHDK's own setting
# (nd_filter_state: 0 the camera's choice, 1 in, 2 out), because the script
# call set_nd_filter holds for one shot only. Flash mode 1 (on) made shoot()
# time out on the A2500 and is never sent. The unit's white balance and ISO
# follow (_EXPOSURE_OPEN_SETTINGS).
class _OpenSetting(NamedTuple):
    # One of _OPEN_SETTING_KEYS, or a key of _EXPOSURE_OPEN_SETTINGS; the
    # name the device row reports.
    key: str
    # Lua that sets the value. It returns nothing. None for a value the
    # camera has no number for: nothing is sent and the setting counts as
    # not set.
    set_lua: "str | None"
    # Lua that returns the value now on the camera, one value.
    read_lua: str
    # What read_lua must answer for the setting to count as set.
    wanted: object
    # For a setting of the unit's exposure: the administrator's name for each
    # value read_lua can answer, so the device row reports what was read
    # back by the names the administrator chooses from. None otherwise.
    names: "dict | None" = None
    # For a setting of the unit's exposure: the name the administrator chose.
    chosen: "str | None" = None


_CAPMODE = "capmode=require('capmode') "
_CNF_CORE = 'cnf=require("gen/cnf_core") '
_PROPCASE = 'props=require("propcase") '


def _prop_setting(key, prop, value):
    """An _OpenSetting that sets and reads one propcase property by name."""
    return _OpenSetting(
        key, f"{_PROPCASE}set_prop(props.{prop},{value})",
        f"{_PROPCASE}return get_prop(props.{prop})", value,
    )


_OPEN_SETTING_KEYS = (
    "shooting_mode", "nd_filter", "flash", "jpeg_quality", "picture_size",
)
_OPEN_SETTINGS: tuple = (
    # P, the programme mode, in which ISO and white balance are taken.
    _OpenSetting(
        "shooting_mode", f"{_CAPMODE}capmode.set('P')",
        f"{_CAPMODE}return capmode.get_name()", "P",
    ),
    # 2: the filter stays out on every shot.
    _OpenSetting(
        "nd_filter", f"{_CNF_CORE}set_config_value(cnf.nd_filter_state,2)",
        f"{_CNF_CORE}return get_config_value(cnf.nd_filter_state)", 2,
    ),
    # 2: flash off.
    _prop_setting("flash", "FLASH_MODE", 2),
    # 0: the highest quality (4.4 MB at full size, against 2.7 MB for 1).
    _prop_setting("jpeg_quality", "QUALITY", 0),
    # 0: the largest picture, 4608x3456.
    _prop_setting("picture_size", "RESOLUTION", 0),
)

# The unit's white balance on the A2500: the administrator's name for each
# value of the WB_MODE property, in Canon's order. 0 is automatic; 1, 3 and 4
# were photographed and gave three different colour balances; 2 and 5 were
# set and read back but not photographed. 7 (Custom) needs a white measured
# on the camera and is not offered. The names are those a Canon EOS body
# gives the same settings in gphoto2, so one stored choice reads the same
# whichever cameras are attached.
_WHITE_BALANCE_MODES = {
    "Auto": 0, "Daylight": 1, "Cloudy": 2, "Tungsten": 3, "Fluorescent": 4,
    "Fluorescent H": 5,
}

# The unit's ISO on the A2500: the administrator's name for each ISO mode
# index of set_iso_mode. get_iso_mode() answers the index. Indices 0, 1, 2, 3
# and 5 were sent and read back, and 100, 200 and 400 confirmed in the files'
# EXIF; index 4 was not sent, and 800 is read off the pattern of the others.
# An index above 5 is clamped to 5 by the camera.
_ISO_MODES = {"Auto": 0, "100": 1, "200": 2, "400": 3, "800": 4, "1600": 5}


def _exposure_setting(key, numbers, set_lua, read_lua, chosen):
    """The _OpenSetting that sets `chosen` through the camera's number for it.

    A name the camera has no number for gives an entry with no set script:
    nothing is sent and the setting is reported as not set.
    """
    names = {number: name for name, number in numbers.items()}
    number = numbers.get(chosen)
    return _OpenSetting(
        key, None if number is None else set_lua.format(number), read_lua,
        number, names, chosen,
    )


# The unit's exposure, set on opening after the settings above: for a key of
# capture.exposure.KEYS, a function that takes the value the administrator
# chose (a name of _EXPOSURE_CHOICES) and returns the _OpenSetting that sets
# and reads it. A key without an entry is not set on opening. The table is
# also what exposure_keys reports as set by the unit.
_EXPOSURE_OPEN_SETTINGS: dict = {
    "white_balance": functools.partial(
        _exposure_setting, "white_balance", _WHITE_BALANCE_MODES,
        _PROPCASE + "set_prop(props.WB_MODE,{})",
        f"{_PROPCASE}return get_prop(props.WB_MODE)",
    ),
    "iso": functools.partial(
        _exposure_setting, "iso", _ISO_MODES, "set_iso_mode({})",
        "return get_iso_mode()",
    ),
}

# The names the administrator chooses from, per key of _EXPOSURE_OPEN_SETTINGS,
# in the order the device row lists them.
_EXPOSURE_CHOICES = {
    "white_balance": list(_WHITE_BALANCE_MODES),
    "iso": list(_ISO_MODES),
}


# The settings of the unit's exposure a capture takes from its CameraConfig,
# as shoot()'s shutter_speed (_chdk_capture_ask). With the settings set on
# opening (_EXPOSURE_OPEN_SETTINGS), what ChdkBackend.capture_exposure_keys
# names. The ISO is set on opening and read back, and is not sent with the
# shot, so the body holds one ISO, the one confirmed.
_CAPTURE_EXPOSURE_KEYS = ("shutter_speed",)


def _record_held_exposure(camera_config, body):
    """Put on a capture's configuration the white balance and ISO set on its body.

    For each setting of _EXPOSURE_OPEN_SETTINGS: the value the body read
    back when it was set (body.exposure_read), when the camera confirmed it,
    and None otherwise, so the image's camera_settings row and the manifest
    record only what the body was confirmed to hold. A setting that was sent
    and not confirmed is named in camera_config.exposure_unread; one that
    was not sent (left to the camera) is None and not named. The ISO goes in
    as the number CameraConfig.iso carries, None for "Auto".
    """
    unread = []
    for key in _EXPOSURE_OPEN_SETTINGS:
        value = body.exposure_read.get(key)
        if key in body.exposure_read and key in body.settings_unconfirmed:
            value = None
            unread.append(key)
        setattr(camera_config, key, iso_number(value) if key == "iso" else value)
    camera_config.exposure_unread = [k for k in EXPOSURE_KEYS if k in unread]


class ChdkOpenSettingsMixin:
    """ChdkBackend's settings set on opening, and the unit's exposure."""

    # ------------------------------------------------------------------
    # Settings set on opening
    # ------------------------------------------------------------------

    def _settle_open_settings(self, body):
        """Set each of _OPEN_SETTINGS, then the unit's exposure, once per open body, and read each back.

        Called by _ensure_record_mode after the clock, and by
        settle_unit_exposure on a body in record mode. For each entry the set
        script is sent, then the read script, and the answer is compared with
        the entry's value. A script error (the camera answered, refusing the
        script), another value, or a value of the unit's exposure the camera
        has no number for is logged with a warning, the setting is named in
        body.settings_unconfirmed, and the next entry is sent: the capture
        goes on. For a setting of the unit's exposure the value read back is
        kept by name in body.exposure_read. A timeout or a wire failure
        propagates, as it does for the zoom and the clock, so nothing more is
        sent to the body.
        """
        if body.settings_checked:
            return
        body.settings_checked = True
        body.settings_unconfirmed = []
        body.exposure_read = {}
        for setting in _OPEN_SETTINGS + self._exposure_open_settings():
            answer, problem = self._send_open_setting(body, setting)
            if setting.names is not None:
                body.exposure_read[setting.key] = setting.names.get(answer)
            if problem is None:
                self.logger.info(
                    f"[chdk] {body.port}: {setting.key} set to {answer!r}"
                )
                continue
            body.settings_unconfirmed.append(setting.key)
            self.logger.warning(
                f"[chdk] {body.port}: {setting.key} is not set: {problem}; "
                "captures go on with the camera's own setting"
            )

    def _send_open_setting(self, body, setting):
        """Send one entry's set and read scripts; return (answer, None) when confirmed, (answer, problem) otherwise."""
        if setting.set_lua is None:
            return None, f"the camera has no value named {setting.chosen!r}"
        try:
            self._send_lua(body, setting.set_lua)
            answer = self._send_lua(body, setting.read_lua)
        except RuntimeError as exc:
            if not str(exc).startswith(_SCRIPT_ERROR_PREFIX):
                raise
            return None, f"the camera refused it ({exc})"
        if answer == setting.wanted:
            return answer, None
        return answer, (
            f"it reads back {answer!r} after it was set to {setting.wanted!r}"
        )

    def _exposure_open_settings(self) -> tuple:
        """The _OpenSetting of each chosen exposure value that has an entry in _EXPOSURE_OPEN_SETTINGS.

        The unit's choice is read from the registry now. A registry that
        cannot be read, or no choice, gives none.
        """
        try:
            registry = self._registry_factory()
            chosen = registry.get_exposure() if registry is not None else None
        except Exception as exc:
            self.logger.warning(f"[chdk] the unit's exposure could not be read ({exc!r})")
            return ()
        if not chosen:
            return ()
        return tuple(
            build(chosen[key]) for key, build in _EXPOSURE_OPEN_SETTINGS.items()
            if chosen.get(key) is not None
        )

    def exposure_keys(self) -> tuple:
        """The settings of the unit's exposure that have an entry in _EXPOSURE_OPEN_SETTINGS."""
        return tuple(_EXPOSURE_OPEN_SETTINGS)

    def capture_exposure_keys(self) -> tuple:
        """The settings a capture takes from its configuration (_CAPTURE_EXPOSURE_KEYS), and those set on opening."""
        keys = set(_CAPTURE_EXPOSURE_KEYS) | set(self.exposure_keys())
        return tuple(key for key in EXPOSURE_KEYS if key in keys)

    def held_exposure(self) -> dict:
        """Each open body's exposure, by index, as its device row carries it, with its hardware id.

        No camera is asked: `read` is what the body read back when the
        unit's exposure was last set on it, `choices` the names the A2500
        takes, and `unconfirmed` the exposure settings it did not take.
        """
        with self._map_lock:
            held = {
                idx: self._bodies[key] for idx, key in self._indices.items()
                if key in self._bodies
            }
        return {
            idx: {**self._row_exposure(body), "hardware_id": body.hardware_id}
            for idx, body in held.items()
        }

    @staticmethod
    def _row_exposure(body) -> dict:
        return {
            "read": {k: v for k, v in body.exposure_read.items() if v is not None},
            "choices": {k: list(v) for k, v in _EXPOSURE_CHOICES.items()},
            "unconfirmed": [k for k in body.settings_unconfirmed if k in _EXPOSURE_OPEN_SETTINGS],
        }

    def settle_unit_exposure(self) -> None:
        """Set the unit's exposure, with the opening settings, on every open body now.

        Called after an administrator changes it (PUT /cameras/exposure).
        Each body is taken under its own lock, waiting for a capture or a
        preview that holds it. A body in record mode has the shooting mode,
        the fixed settings and the new exposure sent and read back at once,
        so the route's report shows what it read; one not yet in record mode
        takes them when it gets there (_ensure_record_mode). A timeout or a
        wire failure closes the body, as a failed keep-alive read does, and
        the next scan opens it again and sets them.
        """
        with self._map_lock:
            bodies = [self._bodies[key] for key in sorted(self._bodies)]
        for body in bodies:
            with body.lock:
                self._resettle_locked(body)

    def _resettle_locked(self, body):
        """settle_unit_exposure for one body, with its lock held."""
        with self._map_lock:
            current = self._bodies.get(body.key) is body
        if not current:
            return
        body.settings_checked = False
        if not body.in_record_mode or not body.device.is_connected:
            return
        try:
            self._settle_open_settings(body)
        except Exception as exc:
            failure = (
                "timed out" if isinstance(exc, TimeoutError)
                else f"failed with {_name_failure(exc)}"
            )
            self.logger.warning(
                f"[chdk] {body.port}: setting the unit's exposure {failure} "
                f"({exc}); the body is closed until a scan opens it again"
            )
            self._evict(body, f"setting the unit's exposure {failure}")
        finally:
            self._note_traffic(body)
