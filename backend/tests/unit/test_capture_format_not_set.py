"""The capture routes' answer for a page whose stored format Captua could not set (NEH-475).

POST /cameras/capture and POST /cameras/capture/dual build each camera's
configuration with stored_format_required set, so a gphoto2 body is put in
its stored format before the shutter or the capture is refused
(CaptureFormatNotSetError). The routes answer it as a lens Captua could not
set: 200 with success false, the code (capture_format_not_set or
capture_format_body_unknown) and the camera's index beside the error; no
record or image is stored. In a dual capture that error is the one
answered, whatever the other camera did, unless the other camera is not
answering. A colour card shot sets the flag too and is refused 409 with the
same code and the camera's index; nothing is kept.

The unit and the fake camera are those of test_capture_refusal_lens_af.py
and test_colour_card.py.

    python -m pytest tests/unit/test_capture_format_not_set.py

Version: 0.5.0
"""

import pytest

from capture.backends.errors import CameraNotAnsweringError, CaptureFormatNotSetError
from tests.unit.test_capture_refusal_lens_af import _send, lens  # noqa: F401  (fixture)
from tests.unit.test_capture_refusals_set_up import _counts, _dual, _single
from tests.unit.test_colour_card import _code, _ok, _open, _shot, _volume, card  # noqa: F401  (fixture)
from tests.unit.test_testing_space_capture import backend, lookups, unit  # noqa: F401  (fixtures)

CODES = [CaptureFormatNotSetError.NOT_SET, CaptureFormatNotSetError.BODY_UNKNOWN]


def _not_set_at(unit, index, code, other=None):
    """The fake camera at `index` refuses its stored format; the other raises `other` when given."""
    real = unit.backend.capture_image

    def capture_image(output_path, camera_config, capture_output=False):
        if camera_config.camera_index == index:
            raise CaptureFormatNotSetError(code, index, "the camera refused imageformat='RAW'")
        if other is not None:
            raise other
        return real(output_path, camera_config, capture_output)

    unit.backend.capture_image = capture_image


def _flags_seen(unit):
    """Record, by camera index, the stored_format_required each capture's configuration carries."""
    seen = []
    real = unit.backend.capture_image

    def capture_image(output_path, camera_config, capture_output=False):
        seen.append((camera_config.camera_index, getattr(camera_config, "stored_format_required", None)))
        return real(output_path, camera_config, capture_output)

    unit.backend.capture_image = capture_image
    return seen


def _expect_not_set(resp, index, code):
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["success"] is False
    assert body["code"] == code
    assert body["camera_index"] == index
    assert "imageformat" not in body["error"]


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["single", "dual", "single_retake", "dual_retake"])
def test_every_page_capture_requires_the_stored_format(lens, kind):
    single_id = _single(lens, lens.real_volume.id).json()["record_id"]
    seen = _flags_seen(lens)

    assert _send(lens, kind, single_id).json()["success"] is True

    assert seen and all(flag is True for _index, flag in seen)


@pytest.mark.unit
@pytest.mark.parametrize("code", CODES)
def test_a_single_capture_answers_the_code(lens, code):
    _not_set_at(lens, 0, code)
    counts = _counts(lens)

    _expect_not_set(_single(lens, lens.real_volume.id), 0, code)

    assert _counts(lens) == counts


@pytest.mark.unit
@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("code", CODES)
def test_a_dual_capture_answers_the_code_naming_that_camera(lens, index, code):
    _not_set_at(lens, index, code)
    counts = _counts(lens)

    _expect_not_set(_dual(lens, lens.real_volume.id), index, code)

    assert _counts(lens) == counts


@pytest.mark.unit
def test_a_dual_capture_names_the_format_when_the_other_camera_failed_otherwise(lens):
    _not_set_at(lens, 1, CaptureFormatNotSetError.NOT_SET, other=RuntimeError("the other camera failed"))

    _expect_not_set(_dual(lens, lens.real_volume.id), 1, CaptureFormatNotSetError.NOT_SET)


@pytest.mark.unit
def test_a_camera_not_answering_comes_first(lens):
    _not_set_at(lens, 1, CaptureFormatNotSetError.NOT_SET, other=CameraNotAnsweringError(0))

    resp = _dual(lens, lens.real_volume.id)

    assert resp.status_code == 503, resp.text
    assert resp.json()["detail"]["code"] == "camera_not_answering"


@pytest.mark.unit
def test_a_colour_card_shot_requires_the_stored_format(card):
    seen = _flags_seen(card)
    v = _volume(card)
    s = _ok(_open(card, v.id))

    _ok(_shot(card, v.id, s["id"], 0))

    assert seen == [(0, True)]


@pytest.mark.unit
@pytest.mark.parametrize("code", CODES)
def test_a_colour_card_shot_is_refused_with_the_code_and_leaves_nothing(card, code):
    _not_set_at(card, 0, code)
    v = _volume(card)
    s = _ok(_open(card, v.id))

    detail = _code(_shot(card, v.id, s["id"], 0), 409, code)

    assert detail["camera_index"] == 0
    assert "imageformat" not in detail["message"]
    assert list((card.root / v.filename_stem / "calibration").iterdir()) == []
