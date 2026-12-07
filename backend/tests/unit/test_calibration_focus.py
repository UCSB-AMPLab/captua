"""This suite pins how CameraCalibration.calibrate_focus treats the camera it
opens: the calls it makes to picamera2 and their order on a run that
succeeds, and, when a call raises (configure, autofocus_cycle or
capture_metadata), that the error reaches the caller and the camera is
stopped, once started, and closed, so the next Picamera2(index) can open it.

picamera2 is replaced by a fake that records every call, so no camera is
needed.

Version: 0.5.0
"""

import pytest

import capture.calibration as calibration

pytestmark = pytest.mark.unit


class FakePicam:
    def __init__(self, calls, raise_on=None):
        self.calls = calls
        self._raise_on = raise_on

    def _rec(self, name, *args):
        self.calls.append((name,) + args)
        if self._raise_on == name:
            raise RuntimeError(f"{name} failed")

    def create_still_configuration(self, main):
        self._rec("create_still_configuration", main)
        return {"cfg": main}

    def configure(self, cfg):
        self._rec("configure", cfg)

    def start(self):
        self._rec("start")

    def set_controls(self, controls):
        self._rec("set_controls", controls)

    def autofocus_cycle(self):
        self._rec("autofocus_cycle")
        return True

    def capture_metadata(self):
        self._rec("capture_metadata")
        return {"LensPosition": 4.0}

    def stop(self):
        self._rec("stop")

    def close(self):
        self._rec("close")


def _install(monkeypatch, raise_on=None):
    calls = []

    def factory(index):
        calls.append(("Picamera2", index))
        return FakePicam(calls, raise_on)

    monkeypatch.setattr(calibration, "_PICAMERA2_AVAILABLE", True)
    monkeypatch.setattr(calibration, "Picamera2", factory)
    return calls


def test_a_run_that_succeeds_stops_and_closes_the_camera(monkeypatch):
    calls = _install(monkeypatch)

    result = calibration.CameraCalibration(1).calibrate_focus(img_size=(10, 20), verbose=False)

    assert result["success"] is True
    assert result["lens_position"] == 4.0
    assert calls == [
        ("Picamera2", 1),
        ("create_still_configuration", {"size": (10, 20)}),
        ("configure", {"cfg": {"size": (10, 20)}}),
        ("start",),
        ("set_controls", {"AfMode": 1}),
        ("autofocus_cycle",),
        ("capture_metadata",),
        ("stop",),
        ("close",),
    ]


@pytest.mark.parametrize("raise_on, after", [
    ("configure", [("configure", {"cfg": {"size": (10, 20)}}), ("close",)]),
    ("autofocus_cycle", [("autofocus_cycle",), ("stop",), ("close",)]),
    ("capture_metadata", [("capture_metadata",), ("stop",), ("close",)]),
])
def test_a_call_that_raises_still_closes_the_camera(monkeypatch, raise_on, after):
    calls = _install(monkeypatch, raise_on)
    cal = calibration.CameraCalibration(1)

    with pytest.raises(RuntimeError, match=f"{raise_on} failed"):
        cal.calibrate_focus(img_size=(10, 20), verbose=False)

    assert calls[-len(after):] == after
    assert calls.count(("close",)) == 1
    assert cal.calibration_data["focus"] == {}
