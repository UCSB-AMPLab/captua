"""The cameras' recorded alignment: whether the set-up step is due, and which cameras need adjusting (NEH-462).

In the camera set-up an administrator photographs the alignment card with
each camera (capture.alignment_card), and the unit records the reading per
camera body in the camera registry (CameraRegistry.set_alignment), with the
page role the body held and the pair confirmed at the time. This module only
evaluates what is stored against the pair confirmed now; it reads no file
and talks to no camera, as capture.camera_roles does for the roles.

Per page role ("left": the even/verso page; "right": the odd/recto page) a
camera's alignment is:

- `missing`: no pair is confirmed, or the role's body has no recorded
  alignment: the step has never been done for it;
- `stale`: the body's alignment was recorded with another confirmed pair,
  or while it held the other role, or with a card of another version than
  the one Captua reads now (capture.alignment_card.CARD_VERSION). Confirming
  the pages again after the bodies were reconnected as another pair, or
  exchanged, makes every recorded alignment stale, so Captua asks for the
  step again as it asks which camera is which. The key `stale_reason` says
  which: `pair` for the pair or the role, `card` for the card's version
  alone (the pair takes precedence when both apply);
- `recorded`: recorded with the pair confirmed now, with its band.

The step is due while either role is not `recorded`. A unit where the step
is due is not refused captures: the Overview asks an administrator for it.
Captures into a real volume are refused while a `recorded` camera is in the
band `adjust` (app.api.cameras), unless an administrator captures anyway.

Version: 0.5.0
"""

from capture.alignment_card import CARD_VERSION

ROLES = ("left", "right")

MISSING = "missing"
STALE = "stale"
RECORDED = "recorded"


def evaluate(alignments, confirmed_pair):
    """The state of each role's alignment, and whether the step is due.

    Args:
        alignments: The alignment recorded for each body, keyed by hardware
            id (CameraRegistry.get_alignment's value); a missing id, or None,
            means none is recorded.
        confirmed_pair: {"left": hw_id, "right": hw_id}, or None.

    Returns:
        {"step_due": bool, "cameras": {role: {...}}}, where each camera is
        {"role", "hardware_id", "state", "band", "alignment", "stale_reason"}:
        hardware_id is None without a confirmed pair; band is the recorded
        camera's band and None unless the state is `recorded`; alignment is
        the stored value, as it is, or None; stale_reason is `pair` or
        `card` when the state is `stale` and None otherwise.
    """
    alignments = alignments or {}
    cameras = {}
    for role in ROLES:
        hw_id = (confirmed_pair or {}).get(role)
        stored = alignments.get(hw_id) if hw_id else None
        stale_reason = None
        if not hw_id or not isinstance(stored, dict):
            state = MISSING
        elif stored.get("role") != role or stored.get("pair") != {"left": confirmed_pair.get("left"),
                                                                     "right": confirmed_pair.get("right")}:
            state = STALE
            stale_reason = "pair"
        elif ((stored.get("readings") or {}).get("card_version")) != CARD_VERSION:
            state = STALE
            stale_reason = "card"
        else:
            state = RECORDED
        readings = (stored or {}).get("readings") or {}
        cameras[role] = {
            "role": role,
            "hardware_id": hw_id,
            "state": state,
            "band": readings.get("band") if state == RECORDED else None,
            "alignment": stored if isinstance(stored, dict) else None,
            "stale_reason": stale_reason,
        }
    return {
        "step_due": any(camera["state"] != RECORDED for camera in cameras.values()),
        "cameras": cameras,
    }


def bodies_to_adjust(evaluation):
    """The hardware ids of the cameras recorded in the band `adjust`, under the pair confirmed now."""
    return [camera["hardware_id"] for camera in evaluation["cameras"].values()
            if camera["state"] == RECORDED and camera["band"] == "adjust"]
