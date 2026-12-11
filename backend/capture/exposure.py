"""The unit's exposure: white balance, ISO, shutter speed and aperture, one set for every camera.

An administrator chooses one value for each of the four settings, or leaves
a setting to the camera, and the unit stores the choice once, in the camera
registry (cameras.json, top-level "exposure"; CameraRegistry.get_exposure and
set_exposure), beside the confirmed pair. Both cameras of a pair get the same
values. Until an administrator has chosen (every unit that updates to the
release that adds this) nothing is stored, every camera keeps its own
settings, and captures are not refused.

A value is stored as the camera names it in its own list of choices (the
gphoto2 widget's choices, read when the session opens): "Daylight", "100",
"1/125", "8". Nothing here converts it.

How each driver takes the values:

- gphoto2 (a DSLR over PTP): the session sets them when it opens, through
  the `whitebalance`, `iso`, `shutterspeed` and `aperture` widgets, and reads
  them back; a capture writes a value again when it differs from the one the
  session last set (_PTPSession.apply_dslr_config), and, before the shutter,
  reads the camera's exposure once and sets back a value someone changed on
  the camera while the session was open (_PTPSession.hold_unit_exposure).
- chdk: white balance and ISO are set when the body opens, and again on
  every open body when an administrator changes them, through the A2500's
  WB_MODE property and ISO mode index
  (chdk_open_settings._EXPOSURE_OPEN_SETTINGS),
  and read back. The shutter speed goes with each capture, as pychdk's
  shoot() takes it (CameraConfig.shutter_speed). The aperture is not set.
- picamera2 and rpicam-subprocess: nothing; the unit sets their white balance
  mode from CameraConfig.awb and their exposure is automatic.

A capture's CameraConfig carries the values chosen at the time
(config_fields) for the settings its backend's captures take
(CameraBackend.capture_exposure_keys: all four on gphoto2, white balance,
ISO and shutter speed on CHDK, none on the Pi cameras), so the manifest record and the
image's camera_settings row hold them and nothing the camera never took. On a gphoto2 body the values the camera held at the shutter
replace them there, as read before the shutter, when they could be read.
A setting whose value could not be read is null there, as one left to the
camera is, and is also named in the record's `exposure_unread` list
(CameraConfig.exposure_unread), which is written only when it names one.
On a CHDK body the white balance and ISO the body confirmed when they
were set replace them, and one it did not confirm is null there and named
in `exposure_unread`. The Pi cameras read nothing back, so their records
never carry it.

Version: 0.5.0
"""

from typing import Dict, Iterable, List, Optional

# The settings, in the order the interface lists them.
KEYS = ("white_balance", "iso", "shutter_speed", "aperture")

# The gphoto2 widget that holds each setting on a Canon body.
GPHOTO2_WIDGETS = {
    "white_balance": "whitebalance",
    "iso": "iso",
    "shutter_speed": "shutterspeed",
    "aperture": "aperture",
}

# The longest value stored: a camera's own name for a choice.
MAX_VALUE_LENGTH = 64


def chosen_values(stored) -> Optional[Dict[str, Optional[str]]]:
    """The four values of a stored choice, each a string or None (left to the camera).

    None when nothing is stored, or when what is stored is not a choice
    (not an object): the unit then counts as not set.
    """
    if not isinstance(stored, dict):
        return None
    values = {}
    for key in KEYS:
        value = stored.get(key)
        values[key] = value if isinstance(value, str) and value else None
    return values


def is_automatic(key: str, value) -> bool:
    """Whether a value read from the camera means the camera chooses it.

    A Canon body on automatic exposure reports `iso` "Auto", `shutterspeed`
    "auto" and `aperture` "implicit auto"; its automatic white balance is
    "Auto" or one of the "AWB" choices.
    """
    if not isinstance(value, str):
        return False
    text = value.strip().lower()
    if "auto" in text.split() or text == "auto":
        return True
    return key == "white_balance" and text.startswith("awb")


def automatic_keys(read: Optional[dict], chosen: Optional[dict] = None) -> List[str]:
    """The settings `read` shows as automatic, except those the unit chose as read.

    A setting the unit chose and the camera reads back with that value is
    the unit's choice, automatic or not, and is not listed.
    """
    if not read:
        return []
    out = []
    for key in KEYS:
        value = read.get(key)
        if not is_automatic(key, value):
            continue
        if chosen and chosen.get(key) is not None and str(chosen[key]) == str(value):
            continue
        out.append(key)
    return out


def differing_keys(read: Optional[dict], chosen: Optional[dict]) -> List[str]:
    """The chosen settings the camera reads back with another value.

    A setting left to the camera, and one the camera did not answer, is not
    listed: there is nothing to compare.
    """
    if not read or not chosen:
        return []
    return [
        key for key in KEYS
        if chosen.get(key) is not None and read.get(key) is not None
        and str(read[key]) != str(chosen[key])
    ]


def iso_number(value) -> Optional[int]:
    """The ISO as the number CameraConfig.iso carries, or None for a value that names no number."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def config_fields(chosen: Optional[dict]) -> Dict[str, object]:
    """The CameraConfig fields a capture takes from the unit's choice.

    Nothing when nothing is chosen, so the camera keeps its own settings. An
    ISO that is not a number ("Auto") is not put in the configuration: the
    gphoto2 session sets it when it opens, and no other driver takes it.
    """
    if not chosen:
        return {}
    fields: Dict[str, object] = {}
    if chosen.get("white_balance") is not None:
        fields["white_balance"] = chosen["white_balance"]
    iso = iso_number(chosen.get("iso"))
    if iso is not None:
        fields["iso"] = iso
    if chosen.get("shutter_speed") is not None:
        fields["shutter_speed"] = chosen["shutter_speed"]
    if chosen.get("aperture") is not None:
        fields["aperture"] = chosen["aperture"]
    return fields


def aperture_number(value) -> Optional[float]:
    """An aperture such as "8" or "f/5.6" as a number, or None."""
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if text.startswith("f/"):
        text = text[2:]
    try:
        return float(text)
    except ValueError:
        return None


def common_choices(choice_lists: Iterable[Optional[List[str]]]) -> Optional[List[str]]:
    """The choices every camera offers, in the first camera's order.

    None when no camera is given, or when one of them has no list for the
    setting: a value it cannot take is not offered.
    """
    lists = [list(c) if c else None for c in choice_lists]
    if not lists or any(c is None for c in lists):
        return None
    first, rest = lists[0], [set(c) for c in lists[1:]]
    return [value for value in first if all(value in other for other in rest)]
