"""A Pi camera listing that fails is reported as a failure, never as no cameras (NEH-432).

Picamera2Backend.list_devices() raises RuntimeError when picamera2 cannot
enumerate the cameras (Picamera2.global_camera_info() raises), as the
rpicam-still driver's does, instead of answering an empty list. An empty
list reads as "no cameras attached", and the capture's set-up check
(NEH-427) finds nothing to set up in it, so a page could be saved although
the cameras could not be read. Each caller of list_devices() answers the
failure as it does on the other backends:

- a page capture is refused 409 `camera_setup_needed` with the reason
  `camera_list_unreadable`;
- GET /cameras/setup and POST /cameras/rescan answer 503;
- GET /cameras/devices answers an empty list, as before, and logs the error;
- the camera registry's lookup by index answers no identity, with the error.

picamera2 is not installed here: the backend is a real Picamera2Backend
whose module-level Picamera2 is a fake, and the unit is the one
test_capture_refusals_set_up.py uses.

    python -m pytest tests/unit/test_picamera2_listing_failure.py

Version: 0.4.1
"""

import json

import pytest

import capture.service as capture_service
from tests.unit.test_capture_refusals_set_up import _dual, _refused, _single, rig  # noqa: F401  (fixture)
from tests.unit.test_testing_space_capture import (  # noqa: F401  (fixtures)
    backend, lookups, unit,
)

PATH0 = "/base/axi/pcie@1000120000/rp1/i2c@88000/imx519@1a"
PATH1 = "/base/axi/pcie@1000120000/rp1/i2c@80000/imx519@1a"


class _Picamera2:
    """picamera2's class, as far as listing goes: `info` is what global_camera_info answers, or raises."""

    info = None
    error = None

    @classmethod
    def global_camera_info(cls):
        if cls.error is not None:
            raise cls.error
        return [dict(i) for i in cls.info]


def _picam(monkeypatch):
    import capture.backends.picamera2_backend as pb

    fake = type("_Picamera2Fake", (_Picamera2,), {"info": [], "error": None})
    monkeypatch.setattr(pb, "Picamera2", fake)
    picam = object.__new__(pb.Picamera2Backend)
    picam._cameras = {}
    picam._camera_info = None
    picam.logger = __import__("logging").getLogger("test-picamera2")
    return picam, fake


def _no_roles():
    """A registry with no roles and no confirmed pair, as on a Pi-camera unit never set up."""
    from capture.camera_registry import CameraRegistry

    CameraRegistry().registry_path.write_text(json.dumps({"version": "1.0", "cameras": {}}))


@pytest.fixture
def pi(rig, monkeypatch):
    picam, fake = _picam(monkeypatch)
    monkeypatch.setattr(capture_service, "get_backend", lambda: picam)
    _no_roles()
    rig.picam, rig.fake = picam, fake
    return rig


# --- the backend ------------------------------------------------------------------


@pytest.mark.unit
def test_a_listing_that_fails_raises(monkeypatch):
    picam, fake = _picam(monkeypatch)
    fake.error = RuntimeError("libcamera: no cameras manager")

    with pytest.raises(RuntimeError):
        picam.list_devices()


@pytest.mark.unit
def test_a_listing_that_fails_is_not_kept_and_the_next_one_reads_again(monkeypatch):
    picam, fake = _picam(monkeypatch)
    fake.error = RuntimeError("libcamera: no cameras manager")
    with pytest.raises(RuntimeError):
        picam.list_devices()

    fake.error = None
    fake.info = [{"Model": "imx519", "Id": PATH0, "Location": 2}]

    assert [d["hardware_id"] for d in picam.list_devices()] == ["imx519_88000"]


@pytest.mark.unit
def test_no_cameras_attached_is_still_an_empty_list(monkeypatch):
    picam, _fake = _picam(monkeypatch)

    assert picam.list_devices() == []


# --- the callers ------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["single", "dual"])
def test_a_capture_is_refused_when_the_pi_cameras_cannot_be_listed(pi, kind):
    pi.fake.error = RuntimeError("libcamera: no cameras manager")
    shots = list(pi.backend.requested)

    resp = {"single": lambda: _single(pi, pi.real_volume.id),
            "dual": lambda: _dual(pi, pi.real_volume.id)}[kind]()

    detail = _refused(resp, "camera_setup_needed")
    assert detail["reasons"] == ["camera_list_unreadable"]
    assert pi.backend.requested == shots


@pytest.mark.unit
def test_the_setup_check_answers_503_when_the_pi_cameras_cannot_be_listed(pi):
    pi.fake.error = RuntimeError("libcamera: no cameras manager")

    resp = pi.get("operator", "/cameras/setup")

    assert resp.status_code == 503, resp.text


@pytest.mark.unit
def test_a_rescan_answers_503_when_the_pi_cameras_cannot_be_listed(pi):
    pi.fake.error = RuntimeError("libcamera: no cameras manager")

    resp = pi.post("operator", "/cameras/rescan")

    assert resp.status_code == 503, resp.text


@pytest.mark.unit
def test_the_device_list_stays_empty_when_the_pi_cameras_cannot_be_listed(pi):
    pi.fake.error = RuntimeError("libcamera: no cameras manager")

    resp = pi.get("operator", "/cameras/devices")

    assert resp.status_code == 200, resp.text
    assert resp.json() == []

