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

Version: 0.5.0
"""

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
    the unit chose none and the camera kept its own. A gphoto2 capture has
    put on the configuration the values its camera held at the shutter, as
    read just before it, None where they are not known
    (GPhoto2Backend.capture_image), so the row holds those. White balance
    falls back to the Pi cameras' mode (`awb`) when the unit chose none, as
    before, except on a configuration a backend marked awb_ignored (gphoto2
    marks every capture's), whose awb is a default the camera never took.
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
