"""Every camera backend's capture_image, and the capture service's, is
annotated with one return shape, CaptureResult from capture.backends.base:
a (path, metadata) pair, the path a string or a (JPEG, raw) pair of
strings, the metadata a dictionary or None.

Only the annotations are read; no camera is needed.

Version: 0.5.0
"""

import typing

import pytest

from capture.backends.base import CameraBackend, CaptureResult

pytestmark = pytest.mark.unit


def _backends():
    from capture.backends.chdk_backend import ChdkBackend
    from capture.backends.gphoto2_backend import GPhoto2Backend
    from capture.backends.picamera2_backend import Picamera2Backend
    from capture.backends.subprocess_backend import RpicamBackend
    return [CameraBackend, ChdkBackend, GPhoto2Backend, Picamera2Backend, RpicamBackend]


def test_capture_result_is_a_path_and_metadata_pair():
    assert typing.get_origin(CaptureResult) is tuple
    path, metadata = typing.get_args(CaptureResult)
    assert set(typing.get_args(path)) == {str, typing.Tuple[str, str]}
    assert set(typing.get_args(metadata)) == {dict, type(None)}


@pytest.mark.parametrize("backend", _backends(), ids=lambda b: b.__name__)
def test_every_backend_annotates_capture_image_with_capture_result(backend):
    assert typing.get_type_hints(backend.capture_image)["return"] == CaptureResult


def test_the_capture_service_annotates_capture_image_with_capture_result():
    import capture.service as capture_service
    assert typing.get_type_hints(capture_service.capture_image)["return"] == CaptureResult
