"""The page capture routes' answer for a lens Captua could not set (NEH-500).

The rpicam-still driver raises LensNotSetError when it cannot write a
camera's stored lens position before the capture. POST /cameras/capture and
POST /cameras/capture/dual answer it as every other capture failure, 200
with success false, and add the code focus_lens_not_set and the camera's
index beside the error, so the capture screen can say which camera; no
record or image is stored. In a dual capture that error is the one
answered, whatever the other camera did, unless the other camera is not
answering.

The unit and the fake camera are those of test_capture_refusal_lens_af.py.

    python -m pytest tests/unit/test_capture_lens_not_set.py

Version: 0.5.0
"""

import pytest

from capture.backends.errors import CameraNotAnsweringError, LensNotSetError
from tests.unit.test_capture_refusal_lens_af import lens  # noqa: F401  (fixture)
from tests.unit.test_capture_refusals_set_up import _counts, _dual, _single
from tests.unit.test_testing_space_capture import backend, lookups, unit  # noqa: F401  (fixtures)


def _lens_not_set_at(unit, index, other=None):
    """The fake camera at `index` raises LensNotSetError; the other raises `other` when given."""
    real = unit.backend.capture_image

    def capture_image(output_path, camera_config, capture_output=False):
        if camera_config.camera_index == index:
            raise LensNotSetError(index, "v4l2-ctl exited with status 1 on /dev/v4l-subdev7")
        if other is not None:
            raise other
        return real(output_path, camera_config, capture_output)

    unit.backend.capture_image = capture_image


def _expect_lens_not_set(resp, index):
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["success"] is False
    assert body["code"] == "focus_lens_not_set"
    assert body["camera_index"] == index
    assert "v4l2-ctl" not in body["error"]


@pytest.mark.unit
def test_a_single_capture_answers_focus_lens_not_set(lens):
    _lens_not_set_at(lens, 0)
    counts = _counts(lens)

    _expect_lens_not_set(_single(lens, lens.real_volume.id), 0)

    assert _counts(lens) == counts


@pytest.mark.unit
@pytest.mark.parametrize("index", [0, 1])
def test_a_dual_capture_answers_focus_lens_not_set_naming_that_camera(lens, index):
    _lens_not_set_at(lens, index)
    counts = _counts(lens)

    _expect_lens_not_set(_dual(lens, lens.real_volume.id), index)

    assert _counts(lens) == counts


@pytest.mark.unit
def test_a_dual_capture_names_the_lens_when_the_other_camera_failed_otherwise(lens):
    _lens_not_set_at(lens, 1, other=RuntimeError("the other camera failed"))

    _expect_lens_not_set(_dual(lens, lens.real_volume.id), 1)


@pytest.mark.unit
def test_a_camera_not_answering_comes_first(lens):
    _lens_not_set_at(lens, 1, other=CameraNotAnsweringError(0))

    resp = _dual(lens, lens.real_volume.id)

    assert resp.status_code == 503, resp.text
    assert resp.json()["detail"]["code"] == "camera_not_answering"


@pytest.mark.unit
def test_any_other_failure_has_no_code(lens):
    lens.backend.fail_after_write = {1}

    resp = _dual(lens, lens.real_volume.id)

    assert resp.status_code == 200, resp.text
    assert resp.json()["success"] is False
    assert resp.json()["code"] is None
