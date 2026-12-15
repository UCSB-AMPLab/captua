"""The unit's exposure as the routes report it: what an administrator chose, and what each camera is on.

The choice itself lives in the camera registry (capture.exposure says how
each driver takes it). This module builds two answers from it and from what
the backend holds:

- a device row's `exposure` (device_exposure): the settings Captua sets on
  this kind of camera (`settable`), the values read from the camera
  (`read`), the choices the camera offers for each (`choices`), the chosen
  settings it did not take (`unconfirmed`), the chosen settings it reads
  back with another value (`differs`) and the settings it reads as automatic
  that the unit did not choose so (`automatic`);
- GET /cameras/exposure (report): the choice, whether this kind of camera
  takes it, and the same state for every camera the backend holds open, by
  its role. The Overview's "Needs attention" entry reads it: `state` is
  `not_set` while an administrator has not chosen on a unit whose cameras
  take a choice, `unsupported` when Captua sets nothing on this kind of
  camera, and `set` otherwise; a camera with `unconfirmed` settings is
  counted there.

No camera is asked for any of it: the backend answers from what it read
when it opened each camera.

A captured image's camera_settings row takes its exposure columns from the
capture's configuration (camera_settings_columns); a shutter speed or
aperture it has none of is taken from the file's EXIF
(exif_exposure_columns), as a body that chooses them itself (P on a Canon)
holds none before the shutter.

Version: 0.5.0
"""

import math
from typing import Iterable, List, Optional

from capture.exposure import KEYS, automatic_keys, common_choices, differing_keys

NOT_SET, SET, UNSUPPORTED = "not_set", "set", "unsupported"

CHOICE_REFUSED = "exposure_choice_refused"
CHOICE_REFUSED_MESSAGE = "A value is not one the cameras offer. Choose from the cameras' own lists."
NO_CHOICES = "exposure_choices_unknown"
NO_CHOICES_MESSAGE = "Captua has not read the cameras' choices yet. Open the capture screen so the cameras are opened, then try again."


def device_exposure(raw: Optional[dict], settable: Iterable[str], chosen: Optional[dict]) -> dict:
    """A device row's `exposure`, from the backend's row (`raw`, None when nothing was read)."""
    raw = raw or {}
    read = {k: v for k, v in (raw.get("read") or {}).items() if k in KEYS}
    choices = {k: list(v) for k, v in (raw.get("choices") or {}).items() if k in KEYS and v}
    return {
        "settable": [k for k in KEYS if k in set(settable)],
        "read": read,
        "choices": choices,
        "unconfirmed": [k for k in KEYS if k in set(raw.get("unconfirmed") or [])],
        "differs": differing_keys(read, chosen),
        "automatic": automatic_keys(read, chosen),
    }


def state_of(settable: Iterable[str], chosen: Optional[dict]) -> str:
    if not list(settable):
        return UNSUPPORTED
    return SET if chosen is not None else NOT_SET


def report(backend, registry) -> dict:
    """The GET /cameras/exposure body (module header)."""
    chosen = registry.get_exposure() if registry is not None else None
    settable = list(backend.exposure_keys()) if backend is not None else []
    held = backend.held_exposure() if backend is not None else {}
    cameras = []
    for idx in sorted(held):
        entry = held[idx] or {}
        hw_id = entry.get("hardware_id")
        role = None
        if registry is not None and hw_id:
            role = registry.get_role_record(hw_id).get("role")
        cameras.append({
            "index": idx,
            "hardware_id": hw_id,
            "role": role if role in ("left", "right") else None,
            **device_exposure(entry, settable, chosen),
        })
    values = {k: (chosen or {}).get(k) for k in KEYS} if chosen is not None else None
    return {
        "state": state_of(settable, chosen),
        "settable": [k for k in KEYS if k in settable],
        "values": values,
        "set_at": (chosen or {}).get("set_at"),
        "set_by": (chosen or {}).get("set_by"),
        # The choices the held cameras all offer, per setting: what the
        # set-up lists.
        "choices": {
            k: c for k in KEYS if k in settable
            for c in [common_choices(cam["choices"].get(k) for cam in cameras)] if c
        },
        "cameras": cameras,
    }


def refused_values(values: dict, choices: dict) -> List[str]:
    """The settings whose chosen value is not among the choices the held cameras all offer."""
    return [
        k for k in KEYS
        if values.get(k) is not None and values[k] not in (choices.get(k) or [])
    ]


def camera_settings_columns(camera_config) -> dict:
    """The camera_settings row's exposure columns for a capture taken with `camera_config`.

    The values the capture was taken with by the unit's choice, as its
    CameraConfig carried them (capture.exposure.config_fields): None where
    the unit chose none and the camera kept its own, and where the backend's
    captures do not take the setting (CameraBackend.capture_exposure_keys;
    the Pi cameras take none). A gphoto2 capture has
    put on the configuration the values its camera held at the shutter, as
    read just before it, None where they are not known
    (GPhoto2Backend.capture_image), so the row holds those. White balance
    falls back to the Pi cameras' mode (`awb`) when the configuration
    carries none, as it does on a Pi capture whatever the unit chose,
    except on a configuration a backend marked awb_ignored (gphoto2 and
    CHDK mark every capture's), whose awb is a default the camera never
    took.
    """
    from capture.exposure import aperture_number, iso_number

    shutter = getattr(camera_config, "shutter_speed", None)
    return {
        "iso": iso_number(getattr(camera_config, "iso", None)),
        "aperture": aperture_number(getattr(camera_config, "aperture", None)),
        "shutter_speed": shutter[:50] if isinstance(shutter, str) else None,
        "white_balance": getattr(camera_config, "white_balance", None) or (
            None if getattr(camera_config, "awb_ignored", False) is True
            else getattr(camera_config, "awb", None)
        ),
    }


# Below this exposure, in seconds, a Canon body names its shutter speeds as
# fractions ("1/4", "1/60"); from it, as decimals ("0.3", "0.8", "1.3", "30").
_FRACTION_BELOW_S = 0.3


def _positive_number(text) -> Optional[float]:
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value > 0 else None


def exif_exposure_columns(exif_dict: Optional[dict]) -> dict:
    """The shutter speed and aperture a captured file's EXIF records, as camera_settings columns.

    `exif_dict` is what the capture stored as raw_exif
    (app.api.cameras_capture_records._image_size_and_exif): tag names to text. ExposureTime
    (seconds) is named as the camera names its shutter speed choices:
    "1/N" below _FRACTION_BELOW_S, a decimal from it. FNumber is the
    aperture as a number. A tag that is absent, not a number, zero or
    negative is None.
    """
    exif_dict = exif_dict or {}
    seconds = _positive_number(exif_dict.get("ExposureTime"))
    shutter = None
    if seconds is not None:
        if seconds < _FRACTION_BELOW_S:
            shutter = f"1/{round(1 / seconds)}"
        else:
            shutter = f"{round(seconds, 1):g}"
    f_number = _positive_number(exif_dict.get("FNumber"))
    return {
        "shutter_speed": shutter,
        "aperture": round(f_number, 1) if f_number is not None else None,
    }
