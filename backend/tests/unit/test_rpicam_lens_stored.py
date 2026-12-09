"""A stored focus calibration is applied only by the backend whose unit it is in (NEH-500).

picamera2 stores a camera's focus as `lens_position`, in dioptres; the
rpicam-still driver stores it as `focus_absolute`, the lens control's raw
value. Both sit in the camera's calibration "focus" record under the same
hardware id, so the capture configuration carries each to its own field
(CameraConfig.lens_position, CameraConfig.focus_absolute) and neither is
read as the other. A camera counts as calibrated, for the notice and for its
device row, only when the record holds the value of the built backend's
unit (CameraBackend.focus_calibration_key), and its device row says
whether it has a lens control. The calibration route stores what the
backend returns, raw positions in focus_absolute, and nothing on a
failure, whose code it answers beside the error; the white balance route
answers 501 for a backend that calibrates focus but not white balance.

Version: 0.5.0
"""

import types

import pytest

import capture.service as capture_service
from capture import project_manager

pytestmark = pytest.mark.unit

DIOPTRES = {"success": True, "lens_position": 2.5, "af_time": 1.0, "distance_meters": 0.4}
RAW = {"success": True, "focus_absolute": 1728, "lens_position": None, "distance_meters": None, "af_time": 30.0}


def _registry(focus):
    return types.SimpleNamespace(
        get_camera_by_index=lambda idx: ("imx519_88000", {"orientation": 90, "calibration": {"focus": focus}}),
    )


def _backend(key, calibrates=True):
    return types.SimpleNamespace(
        get_capabilities=lambda: {"autofocus_calibration": calibrates},
        focus_calibration_key=key,
    )


def _notices(monkeypatch):
    seen = []
    monkeypatch.setattr(project_manager.subprocess_logger, "warning",
                        lambda message, *a, **k: seen.append(str(message)))
    return seen


# ---------------------------------------------------------------------------
# The capture configuration
# ---------------------------------------------------------------------------

def test_a_raw_position_goes_to_focus_absolute_and_leaves_autofocus_on(monkeypatch):
    monkeypatch.setattr(capture_service, "_backend", _backend("focus_absolute"))
    seen = _notices(monkeypatch)

    config, _ = project_manager.default_camera_config_from_registry(0, registry=_registry(RAW))

    assert config["focus_absolute"] == 1728
    assert "lens_position" not in config
    assert config["autofocus_on_capture"] is True
    assert not [m for m in seen if "no calibration data" in m]


def test_a_dioptre_position_goes_to_lens_position_only(monkeypatch):
    monkeypatch.setattr(capture_service, "_backend", _backend("lens_position"))
    seen = _notices(monkeypatch)

    config, _ = project_manager.default_camera_config_from_registry(0, registry=_registry(DIOPTRES))

    assert config["lens_position"] == 2.5
    assert config["autofocus_on_capture"] is False
    assert "focus_absolute" not in config
    assert not [m for m in seen if "no calibration data" in m]


def test_the_rpicam_driver_with_only_a_dioptre_record_logs_its_own_notice(monkeypatch):
    monkeypatch.setattr(capture_service, "_backend", _backend("focus_absolute"))
    seen = _notices(monkeypatch)

    config, _ = project_manager.default_camera_config_from_registry(0, registry=_registry(DIOPTRES))

    assert "focus_absolute" not in config
    notice, = [m for m in seen if "no calibration data" in m]
    assert "the position the lens holds" in notice and "autofocus" not in notice


def test_picamera2_with_only_a_raw_record_is_uncalibrated(monkeypatch):
    monkeypatch.setattr(capture_service, "_backend", _backend("lens_position"))
    seen = _notices(monkeypatch)

    config, _ = project_manager.default_camera_config_from_registry(0, registry=_registry(RAW))

    assert config["autofocus_on_capture"] is True
    assert config.get("lens_position") is None
    assert [m for m in seen if "no calibration data" in m and "Using autofocus" in m]


def test_a_backend_without_the_key_reads_dioptres(monkeypatch):
    monkeypatch.setattr(capture_service, "_backend", types.SimpleNamespace(
        get_capabilities=lambda: {"autofocus_calibration": True}))
    seen = _notices(monkeypatch)

    project_manager.default_camera_config_from_registry(0, registry=_registry(RAW))

    assert [m for m in seen if "no calibration data" in m]


def test_the_backends_name_their_keys():
    from capture.backends.base import CameraBackend
    from capture.backends.picamera2_backend import Picamera2Backend
    from capture.backends.subprocess_backend import RpicamBackend

    assert CameraBackend.focus_calibration_key == "lens_position"
    assert Picamera2Backend.focus_calibration_key == "lens_position"
    assert RpicamBackend.focus_calibration_key == "focus_absolute"


# ---------------------------------------------------------------------------
# The device row
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("key, focus, calibrated, lens_position", [
    ("focus_absolute", RAW, True, None),
    ("focus_absolute", DIOPTRES, False, 2.5),
    ("lens_position", DIOPTRES, True, 2.5),
    ("lens_position", RAW, False, None),
])
def test_a_device_row_is_calibrated_for_the_built_backends_unit(monkeypatch, key, focus, calibrated, lens_position):
    from app.api.cameras_devices import _device_infos

    backend = _backend(key)
    backend.exposure_keys = lambda: ()
    monkeypatch.setattr(capture_service, "_backend", backend)
    registry = types.SimpleNamespace(
        get_exposure=lambda: None,
        get_camera_by_id=lambda hw: {"calibration": {"focus": focus}},
    )
    dev = {"index": 0, "model": "imx519", "hardware_id": "imx519_88000", "serial": None,
           "location": None, "has_aperture_control": False, "supports_zoom": False,
           "has_lens_control": key == "focus_absolute"}

    row, = _device_infos([dev], registry)

    assert row.calibrated is calibrated
    assert row.lens_position == lens_position
    assert row.has_lens_control is (key == "focus_absolute")


# ---------------------------------------------------------------------------
# The routes
# ---------------------------------------------------------------------------

class _Registry:
    saved = []

    def __init__(self):
        self.cameras = {"cameras": {}}

    def get_camera_hardware_id(self, index):
        return "imx519_88000", {}

    def register_camera(self, index):
        pass

    def update_calibration(self, hw_id, data):
        _Registry.saved.append((hw_id, data))


class _RpicamLike:
    focus_calibration_key = "focus_absolute"

    def __init__(self, result=None, exc=None):
        self.result, self.exc = result, exc

    def get_capabilities(self):
        return {"autofocus_calibration": True}

    def get_backend_name(self):
        return "rpicam-subprocess"

    def run_autofocus_calibration(self, camera_index, img_size):
        if self.exc is not None:
            raise self.exc
        return dict(self.result)


@pytest.fixture
def api(client, monkeypatch):
    from app.main import app
    from app.api.auth import get_current_user
    from app.models.user import User
    import capture.camera_registry

    app.dependency_overrides[get_current_user] = lambda: User(
        username="op", email="op@example.com", hashed_password="x",
        role="operator", is_active=True,
    )
    _Registry.saved = []
    monkeypatch.setattr(capture.camera_registry, "CameraRegistry", _Registry)
    return client


def test_the_route_stores_a_raw_calibration(api, monkeypatch):
    monkeypatch.setattr(capture_service, "get_backend", lambda: _RpicamLike(RAW))

    resp = api.post("/cameras/calibrate", json={"camera_index": 0})

    assert resp.status_code == 200, resp.text
    assert resp.json()["success"] is True
    assert resp.json()["lens_position"] is None
    assert resp.json()["focus_absolute"] == 1728
    assert resp.json()["code"] is None
    (hw_id, data), = _Registry.saved
    assert hw_id == "imx519_88000"
    assert data["focus"]["focus_absolute"] == 1728


def _coded(code):
    from capture.backends.errors import FocusCalibrationError, LensNotSetError

    if code == "focus_lens_not_set":
        return LensNotSetError(0, "v4l2-ctl exited with status 1 on /dev/v4l-subdev7")
    return FocusCalibrationError(code, 0)


@pytest.mark.parametrize("code", ["focus_no_sharp_position", "focus_no_lens_control", "focus_lens_not_set"])
def test_the_route_answers_a_coded_failure_and_stores_nothing(api, monkeypatch, code):
    monkeypatch.setattr(capture_service, "get_backend", lambda: _RpicamLike(exc=_coded(code)))

    resp = api.post("/cameras/calibrate", json={"camera_index": 0})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["success"] is False
    assert body["code"] == code
    assert body["focus_absolute"] is None and body["lens_position"] is None
    assert "v4l2-ctl" not in body["error"]
    assert _Registry.saved == []


def test_any_other_calibration_failure_has_no_code(api, monkeypatch):
    monkeypatch.setattr(capture_service, "get_backend", lambda: _RpicamLike(exc=RuntimeError("boom")))

    resp = api.post("/cameras/calibrate", json={"camera_index": 0})

    assert resp.status_code == 200, resp.text
    assert resp.json()["success"] is False
    assert resp.json()["code"] is None
    assert _Registry.saved == []


def test_white_balance_calibration_answers_501_where_the_backend_has_none(api, monkeypatch):
    monkeypatch.setattr(capture_service, "get_backend", lambda: _RpicamLike(RAW))

    resp = api.post("/cameras/calibrate/white-balance", json={"camera_index": 0})

    assert resp.status_code == 501, resp.text
    assert "rpicam-subprocess" in resp.json()["detail"]
    assert "white balance calibration" in resp.json()["detail"]
