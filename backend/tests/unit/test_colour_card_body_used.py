"""A colour card shot records the body that took it (NEH-435).

The `hardware_id` of a colour card shot, in its row and in its manifest
line, is the body the backend reported under the camera lock when it took
the shot (the gphoto2 and CHDK backends report it; capture.service
_capture_with_body_rotation), or, for a body with no identity, the registry
id of the position it was taken at. The id recorded in the set when it was
opened, or the one read at request time, is used only on a backend that does
not tell bodies apart (picamera2, subprocess), where bodies are fixed at
their positions.

The camera is the fake of test_colour_card.py, here as a backend that
reports the body it is told to.

    python -m pytest tests/unit/test_colour_card_body_used.py

Version: 0.5.0
"""

import pytest

import capture.service as capture_service

from .test_colour_card import _SettingsBackend, _manifest_lines, _ok, _open, _shot, _volume
from .test_colour_card import card  # noqa: F401 (fixture)
from .test_testing_space_capture import (  # noqa: F401 (fixtures)
    _testing_volume, backend, lookups, unit,
)

HW_IDX0 = "canoneos1500d_idx0"


# --- a colour card shot's body --------------------------------------------------


class _ReportingBackend(_SettingsBackend):
    """The colour card tests' fake camera, as a backend that tells bodies apart.

    It reports `reports[camera_index]` (the arguments to body_identified)
    under its lock, before it writes the picture, as gphoto2 and CHDK do.
    """

    identifies_bodies_at_capture = True

    def __init__(self, reports):
        super().__init__()
        self.reports = reports

    def capture_image(self, output_path, camera_config, capture_output=False, body_identified=None):
        if body_identified is not None and camera_config.camera_index in self.reports:
            body_identified(*self.reports[camera_config.camera_index])
        return super().capture_image(output_path, camera_config, capture_output)


def _set_opened_with(monkeypatch, identities):
    """The set records `identities[index]` (hardware_id, role) for each camera when it is opened."""
    from app.core import colour_card

    monkeypatch.setattr(colour_card, "_camera_identity",
                        lambda index, mode: identities[index])


def _calibration_line(card, stem, capture_id):
    [line] = [line for line in _manifest_lines(card, stem)
              if line.get("record_type") == "calibration" and line["capture_id"] == capture_id]
    return line


@pytest.mark.unit
def test_a_shot_records_the_body_that_took_it_not_the_one_in_the_set(card, monkeypatch):
    """The set was opened with body A at camera 0; body C took the shot."""
    b = _ReportingBackend({0: ("canoneos1500d_3333333",)})
    monkeypatch.setattr(capture_service, "get_backend", lambda: b)
    _set_opened_with(monkeypatch, {0: ("canoneos1500d_1111111", "left"),
                                   1: ("canoneos1500d_2222222", "right")})
    v = _volume(card)
    s = _ok(_open(card, v.id))
    assert s["cameras"][0]["hardware_id"] == "canoneos1500d_1111111"

    shot = _ok(_shot(card, v.id, s["id"], 0))

    assert shot["hardware_id"] == "canoneos1500d_3333333"
    assert _calibration_line(card, v.filename_stem, shot["capture_id"])["hardware_id"] == "canoneos1500d_3333333"


@pytest.mark.unit
def test_a_shot_by_a_body_with_no_identity_records_its_position(card, monkeypatch):
    b = _ReportingBackend({0: (None, HW_IDX0)})
    monkeypatch.setattr(capture_service, "get_backend", lambda: b)
    _set_opened_with(monkeypatch, {0: ("canoneos1500d_1111111", "left"),
                                   1: ("canoneos1500d_2222222", "right")})
    v = _volume(card)
    s = _ok(_open(card, v.id))

    shot = _ok(_shot(card, v.id, s["id"], 0))

    assert shot["hardware_id"] == HW_IDX0
    assert _calibration_line(card, v.filename_stem, shot["capture_id"])["hardware_id"] == HW_IDX0


@pytest.mark.unit
def test_a_backend_that_does_not_tell_bodies_apart_keeps_the_body_in_the_set(card, monkeypatch):
    _set_opened_with(monkeypatch, {0: ("picam-imx477-0", "left"), 1: ("picam-imx477-1", "right")})
    v = _volume(card)
    s = _ok(_open(card, v.id))

    shot = _ok(_shot(card, v.id, s["id"], 0))

    assert shot["hardware_id"] == "picam-imx477-0"
    assert _calibration_line(card, v.filename_stem, shot["capture_id"])["hardware_id"] == "picam-imx477-0"
