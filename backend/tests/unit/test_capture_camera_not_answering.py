"""The page capture routes' answer for a camera that is not answering (NEH-466).

A camera whose init has not returned raises CameraNotAnsweringError from
the backend. POST /cameras/capture and POST /cameras/capture/dual answer it
503 with the code camera_not_answering and the camera's index, as the
preview and test-capture routes do, and store no record or image. In a
dual capture the error of the camera that is not answering is the one
raised, whatever the other camera did.

The unit and the fake camera are those of test_capture_refusal_lens_af.py.

    python -m pytest tests/unit/test_capture_camera_not_answering.py

Version: 0.5.0
"""

import pytest

from capture.backends.errors import CameraNotAnsweringError
from tests.unit.test_capture_refusal_lens_af import lens  # noqa: F401  (fixture)
from tests.unit.test_capture_refusals_set_up import _counts, _dual, _single
from tests.unit.test_testing_space_capture import backend, lookups, unit  # noqa: F401  (fixtures)


def _not_answering_at(unit, index, other_fails=False):
    """The fake camera at `index` raises CameraNotAnsweringError; with other_fails, the other a RuntimeError."""
    real = unit.backend.capture_image

    def capture_image(output_path, camera_config, capture_output=False):
        if camera_config.camera_index == index:
            raise CameraNotAnsweringError(index)
        if other_fails:
            raise RuntimeError("the other camera failed")
        return real(output_path, camera_config, capture_output)

    unit.backend.capture_image = capture_image


def _expect_not_answering(resp, index):
    assert resp.status_code == 503, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "camera_not_answering"
    assert detail["camera_index"] == index
    assert detail["message"]


@pytest.mark.unit
def test_a_single_capture_answers_camera_not_answering(lens):
    _not_answering_at(lens, 0)
    counts = _counts(lens)

    _expect_not_answering(_single(lens, lens.real_volume.id), 0)

    assert _counts(lens) == counts


@pytest.mark.unit
@pytest.mark.parametrize("index", [0, 1])
def test_a_dual_capture_answers_camera_not_answering_naming_that_camera(lens, index):
    _not_answering_at(lens, index)
    counts = _counts(lens)

    _expect_not_answering(_dual(lens, lens.real_volume.id), index)

    assert _counts(lens) == counts


@pytest.mark.unit
def test_a_dual_capture_names_the_camera_not_answering_when_the_other_failed_too(lens):
    _not_answering_at(lens, 1, other_fails=True)

    _expect_not_answering(_dual(lens, lens.real_volume.id), 1)


@pytest.mark.unit
def test_any_other_failure_is_still_answered_200_with_success_false(lens):
    lens.backend.fail_after_write = {1}

    resp = _dual(lens, lens.real_volume.id)

    assert resp.status_code == 200, resp.text
    assert resp.json()["success"] is False
