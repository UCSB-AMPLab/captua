"""Reading and recording the unit's exposure on a gphoto2 body.

The four exposure widgets a session reads, with their lists of choices
(_exposure_of), the targets a capture checks before the shutter
(_exposure_targets), what the check held (_HeldExposure,
_record_held_exposure) and the system log row that names a value set back
(_exposure_set_back_row). The session and backend code that drives these is
in gphoto2_ptp_session and gphoto2_settings.

Its tests are among backend/tests/unit/test_gphoto2_*.py; run them from
backend/ with `python -m pytest tests/unit/test_gphoto2_*.py -m "not camera"`.

Version: 0.5.0
"""

import dataclasses

from ..exposure import KEYS as EXPOSURE_KEYS, GPHOTO2_WIDGETS, iso_number


def _widget_choices(widget) -> "list[str] | None":
    """The widget's own list of choices, as strings, or None when it offers none.

    python-gphoto2 gives get_choices() on newer releases and
    count_choices()/get_choice(i) on every release.
    """
    try:
        listed = [str(c) for c in widget.get_choices()]
    except Exception:
        try:
            listed = [str(widget.get_choice(i)) for i in range(widget.count_choices())]
        except Exception:
            return None
    return listed or None


def _exposure_of(cfg) -> "tuple[dict, dict]":
    """(values, choices) of the four exposure widgets in a fetched config tree.

    values holds each setting the body has a widget for, as a string, or None
    when its widget could not be read; choices holds each widget's own list.
    A body without one of the widgets has no entry for it in either.
    """
    values, choices = {}, {}
    if cfg is None:
        return values, choices
    for key in EXPOSURE_KEYS:
        try:
            widget = cfg.get_child_by_name(GPHOTO2_WIDGETS[key])
        except Exception:
            continue
        try:
            value = widget.get_value()
            values[key] = None if value is None else str(value)
        except Exception:
            values[key] = None
        listed = _widget_choices(widget)
        if listed:
            choices[key] = listed
    return values, choices


def _session_exposure(session) -> dict:
    """A device row's `exposure` for an open session: what it read, offers and could not set."""
    return {
        "read": dict(getattr(session, "exposure_read", {}) or {}),
        "choices": {k: list(v) for k, v in (getattr(session, "exposure_choices", {}) or {}).items()},
        "unconfirmed": list(getattr(session, "exposure_unconfirmed", []) or []),
    }


@dataclasses.dataclass
class _HeldExposure:
    """What _PTPSession.hold_unit_exposure found on the camera before a capture.

    held: each setting with a target, as the camera held it at the end, None
    where that is not known (empty when no setting has a target); changed: each setting found changed
    on the camera, with the value found; set_back: each of those confirmed
    back at its target; not_set_back: each of those that was not, with its
    target and why. All in the order of capture.exposure.KEYS.
    """

    held: dict = dataclasses.field(default_factory=dict)
    changed: dict = dataclasses.field(default_factory=dict)
    set_back: dict = dataclasses.field(default_factory=dict)
    not_set_back: dict = dataclasses.field(default_factory=dict)


def _exposure_targets(camera_config, wanted) -> dict:
    """Each exposure setting's target for a capture, as a string: the configuration's value, else the unit's choice.

    `wanted` is the session's exposure_wanted. Empty when neither gives a
    setting a value; the capture then makes no exposure check.
    """
    targets = {}
    for key in EXPOSURE_KEYS:
        value = getattr(camera_config, key, None)
        if value is None:
            value = (wanted or {}).get(key)
        if value is not None:
            targets[key] = str(value)
    return targets


def _record_held_exposure(camera_config, held) -> None:
    """Put on a capture's configuration the exposure the camera held at the shutter.

    For each setting in `held`, so the image's camera_settings row and the
    manifest record what the picture was taken with rather than what was
    asked for. None, for a setting whose value on the camera is not known
    (its read-back failed after a write), goes in as None. The ISO goes in
    as the number CameraConfig.iso carries, None for a value that names none
    ("Auto"). The settings whose value is not known are named in
    camera_config.exposure_unread, in the order of capture.exposure.KEYS, so
    the capture record tells them from a setting left to the camera.
    """
    for key, value in held.items():
        setattr(camera_config, key, iso_number(value) if key == "iso" else value)
    camera_config.exposure_unread = [k for k in EXPOSURE_KEYS if k in held and held[k] is None]


def _exposure_set_back_row(camera_index: int, found) -> dict:
    """The system log row for exposure settings found changed on the camera before a capture."""
    held = ", ".join(f"{k}={v!r}" for k, v in found.changed.items())
    detail = f"camera {camera_index} held {held}, changed on the camera"
    if found.set_back:
        detail += (
            "; Captua set "
            + ", ".join(f"{k} back to {v!r}" for k, v in found.set_back.items())
            + " before the capture"
        )
    if found.not_set_back:
        detail += (
            "; "
            + ", ".join(
                f"{k} could not be set back to {target!r} ({problem})"
                for k, (target, problem) in found.not_set_back.items()
            )
            + ", so captures go on with the camera's own "
            + ("setting" if len(found.not_set_back) == 1 else "settings")
        )
    return {
        "level": "ERR" if found.not_set_back else "WARN",
        "action": "capture_exposure_not_set_back" if found.not_set_back else "capture_exposure_set_back",
        "subject": f"camera {camera_index}",
        "detail": detail,
    }
