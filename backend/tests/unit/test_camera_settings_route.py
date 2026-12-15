"""POST /cameras/settings/{camera_index}: the live controls it sends and what it answers.

The route maps the request's fields to the picamera2 control names and
sends them in one call (capture.service_controls.set_camera_controls), in a fixed
order: AeEnable, AwbEnable, ExposureValue, ExposureTime, AnalogueGain,
ColourGains. Colour gains are sent only as a pair. A digital zoom
(zoom_factor) is applied before the controls through
capture.service_controls.apply_zoom; a stepped optical zoom (zoom_step) after it,
and its own refusals are pinned in test_chdk_zoom.py. A camera that is not
connected (RuntimeError) is a 404 and any other failure a 500, from either
call. A request with nothing to send answers "No controls specified"; one
with only a zoom step answers "Zoom step applied".

The capture system is stood in for by recorders on capture.service.

    python -m pytest tests/unit/test_camera_settings_route.py

Version: 0.5.0
"""

import pytest

import capture.service as capture_service
import capture.service_controls as service_controls
from tests.unit.test_chdk_zoom import _client_as


@pytest.fixture
def sent(client, monkeypatch):
    calls = []
    failures = {}

    def set_camera_controls(index, controls):
        calls.append(("controls", index, dict(controls), list(controls)))
        if "controls" in failures:
            raise failures["controls"]

    def apply_zoom(index, factor):
        calls.append(("zoom", index, factor))
        if "zoom" in failures:
            raise failures["zoom"]

    def apply_zoom_step(index, step):
        calls.append(("zoom_step", index, step))
        return step

    class _Stepped:
        def get_capabilities(self):
            return {"zoom_steps": True}

        def get_backend_name(self):
            return "chdk"

    monkeypatch.setattr(service_controls, "set_camera_controls", set_camera_controls)
    monkeypatch.setattr(service_controls, "apply_zoom", apply_zoom)
    monkeypatch.setattr(service_controls, "apply_zoom_step", apply_zoom_step)
    monkeypatch.setattr(capture_service, "get_backend", lambda: _Stepped())
    api = _client_as(client, "op", "operator")
    api.calls = calls
    api.failures = failures
    return api


@pytest.mark.unit
def test_every_field_is_sent_under_its_control_name_in_order(sent):
    resp = sent.post("/cameras/settings/1", json={
        "colour_gains": [1.5, 2], "analogue_gain": 2, "exposure_time_us": 5000.0,
        "exposure_value": 1, "awb_enable": False, "ae_enable": True,
    })

    assert resp.status_code == 200, resp.text
    order = ["AeEnable", "AwbEnable", "ExposureValue", "ExposureTime", "AnalogueGain", "ColourGains"]
    assert resp.json() == {"detail": "Controls applied", "controls": order}
    (kind, index, controls, keys), = sent.calls
    assert (kind, index, keys) == ("controls", 1, order)
    assert controls == {"AeEnable": True, "AwbEnable": False, "ExposureValue": 1.0, "ExposureTime": 5000,
                        "AnalogueGain": 2.0, "ColourGains": (1.5, 2.0)}
    assert isinstance(controls["ExposureTime"], int) and isinstance(controls["ExposureValue"], float)


@pytest.mark.unit
@pytest.mark.parametrize("gains", [[1.0], [1.0, 2.0, 3.0], []])
def test_colour_gains_are_sent_only_as_a_pair(sent, gains):
    resp = sent.post("/cameras/settings/0", json={"colour_gains": gains})

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"detail": "No controls specified"}
    assert sent.calls == []


@pytest.mark.unit
def test_an_empty_request_sends_nothing(sent):
    resp = sent.post("/cameras/settings/0", json={})

    assert resp.json() == {"detail": "No controls specified"}
    assert sent.calls == []


@pytest.mark.unit
def test_a_zoom_factor_alone_is_applied_and_an_empty_set_of_controls_sent(sent):
    resp = sent.post("/cameras/settings/0", json={"zoom_factor": 2})

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"detail": "Controls applied", "controls": []}
    assert sent.calls == [("zoom", 0, 2.0), ("controls", 0, {}, [])]


@pytest.mark.unit
def test_a_zoom_step_alone_is_applied_and_no_controls_sent(sent):
    resp = sent.post("/cameras/settings/0", json={"zoom_step": 4})

    assert resp.json() == {"detail": "Zoom step applied", "zoom_step": 4}
    assert sent.calls == [("zoom_step", 0, 4)]


@pytest.mark.unit
def test_the_zooms_go_before_the_controls_and_the_step_is_answered_with_them(sent):
    resp = sent.post("/cameras/settings/0", json={"zoom_factor": 1.5, "zoom_step": 3, "ae_enable": False})

    assert resp.json() == {"detail": "Controls applied", "controls": ["AeEnable"], "zoom_step": 3}
    assert [c[0] for c in sent.calls] == ["zoom", "zoom_step", "controls"]


@pytest.mark.unit
@pytest.mark.parametrize("error,status,detail", [
    (RuntimeError("Camera 0 is not connected"), 404, "Camera 0 is not connected"),
    (ValueError("bad"), 500, "Failed to apply zoom"),
])
def test_a_failed_zoom_answers_before_any_control_is_sent(sent, error, status, detail):
    sent.failures["zoom"] = error

    resp = sent.post("/cameras/settings/0", json={"zoom_factor": 2, "ae_enable": True, "zoom_step": 3})

    assert resp.status_code == status, resp.text
    assert resp.json()["detail"] == detail
    assert [c[0] for c in sent.calls] == ["zoom"]


@pytest.mark.unit
@pytest.mark.parametrize("error,status,detail", [
    (RuntimeError("Camera 0 is not connected"), 404, "Camera 0 is not connected"),
    (ValueError("bad"), 500, "Failed to apply camera settings"),
])
def test_failed_controls_answer_after_the_zooms(sent, error, status, detail):
    sent.failures["controls"] = error

    resp = sent.post("/cameras/settings/0", json={"ae_enable": True, "zoom_step": 3})

    assert resp.status_code == status, resp.text
    assert resp.json()["detail"] == detail
    assert [c[0] for c in sent.calls] == ["zoom_step", "controls"]
