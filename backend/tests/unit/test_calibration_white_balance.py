"""This suite pins what CameraCalibration.calibrate_white_balance does with a
camera's answers: the calls it makes to picamera2 and their order, the result
dictionary for a run that converges, one that does not, one with too few
frames to judge, one with no gains at the end and one where the camera
raises, and the lines it prints in each case. A camera that raises is
still stopped, once started, and closed.

picamera2 is replaced by a fake that records every call and answers
capture_metadata from a list, so no camera is needed.

Version: 0.5.0
"""

import pytest

import capture.calibration as calibration


class FakePicam:
    def __init__(self, frames, final, calls, raise_on=None):
        self._frames = list(frames)
        self._final = final
        self.calls = calls
        self._raise_on = raise_on

    def _rec(self, name, *args):
        self.calls.append((name,) + args)
        if self._raise_on == name:
            raise RuntimeError(f"{name} failed")

    def create_preview_configuration(self, main):
        self._rec("create_preview_configuration", main)
        return {"cfg": main}

    def configure(self, cfg):
        self._rec("configure", cfg)

    def start(self):
        self._rec("start")

    def set_controls(self, controls):
        self._rec("set_controls", controls)

    def capture_metadata(self):
        self._rec("capture_metadata")
        if self._frames:
            return self._frames.pop(0)
        return self._final

    def stop(self):
        self._rec("stop")

    def close(self):
        self._rec("close")


def _install(monkeypatch, frames, final, raise_on=None):
    calls = []

    def factory(index):
        calls.append(("Picamera2", index))
        return FakePicam(frames, final, calls, raise_on)

    monkeypatch.setattr(calibration, "_PICAMERA2_AVAILABLE", True)
    monkeypatch.setattr(calibration, "Picamera2", factory)
    return calls


def _expected_calls(n_frames, index=1, size=(10, 20)):
    return (
        [
            ("Picamera2", index),
            ("create_preview_configuration", {"size": size}),
            ("configure", {"cfg": {"size": size}}),
            ("start",),
            ("set_controls", {"AwbEnable": True, "AwbMode": 0}),
        ]
        + [("capture_metadata",)] * (n_frames + 1)
        + [("stop",), ("close",)]
    )


def test_unavailable_raises(monkeypatch):
    monkeypatch.setattr(calibration, "_PICAMERA2_AVAILABLE", False)
    with pytest.raises(RuntimeError, match="picamera2 is not available on this system"):
        calibration.CameraCalibration(0).calibrate_white_balance()


def test_converged_run_verbose(monkeypatch, capsys):
    frames = [{"ColourGains": (1.5 + i * 0.001, 2.0)} for i in range(12)]
    final = {"ColourGains": (1.512, 2.0), "ColourTemperature": 5123.7}
    calls = _install(monkeypatch, frames, final)
    cal = calibration.CameraCalibration(1)

    result = cal.calibrate_white_balance(img_size=(10, 20), stabilization_frames=12)

    assert calls == _expected_calls(12)
    assert result == {
        "success": True,
        "awb_gains": (1.512, 2.0),
        "colour_temperature": 5123,
        "awb_mode_used": "auto",
        "frames_for_convergence": 12,
        "convergence_variance": {"red": pytest.approx(0.009), "blue": 0.0},
        "converged": True,
    }
    assert cal.calibration_data["white_balance"] is result
    assert cal.calibration_data["calibrated_at"] is not None
    out = capsys.readouterr().out
    assert out == (
        f"\n{'=' * 70}\n"
        "WHITE BALANCE CALIBRATION - Camera 1\n"
        f"{'=' * 70}\n"
        "[WARNING] Place a neutral gray card or white paper in frame!\n"
        "Resolution: 10x20\n"
        "Stabilization frames: 12\n"
        "\n[INFO] Running AWB convergence...\n"
        "  Frame 10/12: R=1.509, B=2.000\n"
        "\n[OK] White balance calibration complete\n"
        "[INFO] AWB Gains: Red=1.512, Blue=2.000\n"
        "[INFO] Colour temperature: ~5123.7K\n"
        "[OK] AWB converged (stable)\n"
    )


def test_unconverged_run_and_frames_without_gains(monkeypatch, capsys):
    # Frames 1..20; frame 20 has no gains, so the tenth-frame line for it is
    # skipped; the last ten gains recorded vary by 0.1 in red.
    frames = []
    for i in range(20):
        if i == 19:
            frames.append({})
        else:
            frames.append({"ColourGains": (1.0 + (0.1 if i % 2 else 0.0), 2.0)})
    final = {"ColourGains": (1.1, 2.2)}
    calls = _install(monkeypatch, frames, final)

    result = calibration.CameraCalibration(1).calibrate_white_balance(
        img_size=(10, 20), stabilization_frames=20
    )

    assert calls == _expected_calls(20)
    assert result["success"] is True
    assert result["colour_temperature"] is None
    assert result["converged"] is False
    assert result["convergence_variance"]["red"] == pytest.approx(0.1)
    out = capsys.readouterr().out
    assert "  Frame 10/20: R=1.100, B=2.000\n" in out
    assert "Frame 20/20" not in out
    assert "Colour temperature" not in out
    assert out.endswith(
        "[INFO] AWB Gains: Red=1.100, Blue=2.200\n"
        "[WARNING] AWB may not be fully converged, consider more frames\n"
    )


def test_too_few_frames_to_judge(monkeypatch, capsys):
    frames = [{"ColourGains": (1.0, 2.0)}] * 3
    final = {"ColourGains": (1.0, 2.0), "ColourTemperature": 0}
    _install(monkeypatch, frames, final)

    result = calibration.CameraCalibration(1).calibrate_white_balance(
        img_size=(10, 20), stabilization_frames=3
    )

    assert result == {
        "success": True,
        "awb_gains": (1.0, 2.0),
        "colour_temperature": None,
        "awb_mode_used": "auto",
        "frames_for_convergence": 3,
    }
    out = capsys.readouterr().out
    assert "Frame " not in out
    assert out.endswith("[WARNING] AWB may not be fully converged, consider more frames\n")


def test_no_final_gains(monkeypatch, capsys):
    calls = _install(monkeypatch, [{"ColourGains": (1.0, 2.0)}] * 2, {"ColourTemperature": 4000})

    result = calibration.CameraCalibration(1).calibrate_white_balance(
        img_size=(10, 20), stabilization_frames=2
    )

    assert calls == _expected_calls(2)
    assert result == {
        "success": False,
        "awb_gains": None,
        "colour_temperature": None,
        "awb_mode_used": None,
        "frames_for_convergence": 2,
    }
    assert capsys.readouterr().out.endswith("\n[ERROR] Failed to get AWB gains from camera\n")


@pytest.mark.parametrize("raise_on", ["start", "capture_metadata", "close"])
def test_camera_raises(monkeypatch, capsys, raise_on):
    calls = _install(monkeypatch, [{"ColourGains": (1.0, 2.0)}] * 2, {"ColourGains": (1.0, 2.0)}, raise_on)
    cal = calibration.CameraCalibration(1)

    result = cal.calibrate_white_balance(img_size=(10, 20), stabilization_frames=2)

    # The camera is stopped once started, and closed, whichever call raised:
    # the next Picamera2(index) can open it.
    after = {"start": [("start",), ("close",)],
             "capture_metadata": [("capture_metadata",), ("stop",), ("close",)],
             "close": [("stop",), ("close",)]}[raise_on]
    assert calls[-len(after):] == after
    assert calls.count(("close",)) == 1
    assert result == {
        "success": False,
        "awb_gains": None,
        "colour_temperature": None,
        "awb_mode_used": None,
        "frames_for_convergence": 2,
        "error": f"{raise_on} failed",
    }
    assert cal.calibration_data["white_balance"] is result
    assert capsys.readouterr().out.endswith(
        f"\n[ERROR] White balance calibration failed: {raise_on} failed\n"
    )


def test_quiet_run_prints_nothing(monkeypatch, capsys):
    frames = [{"ColourGains": (1.0, 2.0)}] * 10
    _install(monkeypatch, frames, {"ColourGains": (1.0, 2.0)})

    result = calibration.CameraCalibration(1).calibrate_white_balance(
        img_size=(10, 20), stabilization_frames=10, verbose=False
    )

    assert result["converged"] is True
    assert capsys.readouterr().out == ""


def test_quiet_error_prints_nothing(monkeypatch, capsys):
    _install(monkeypatch, [], {}, raise_on="start")
    result = calibration.CameraCalibration(1).calibrate_white_balance(
        img_size=(10, 20), stabilization_frames=1, verbose=False
    )
    assert result["error"] == "start failed"
    assert capsys.readouterr().out == ""
