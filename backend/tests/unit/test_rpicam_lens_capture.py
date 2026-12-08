"""RpicamBackend sets a Pi camera's lens itself (NEH-500).

Where a camera has a lens control (capture.rpicam_lens), the rpicam-still
driver writes the camera's stored position (CameraConfig.focus_absolute) to
it before a capture, when the control holds another, and passes rpicam-still
neither --autofocus-on-capture nor --lens-position. A position that cannot
be written stops the capture with an error. Its focus calibration sweeps the
lens and returns the sharpest position, or raises when no position is
distinctly sharper. Its capabilities offer calibration when a listed camera
has a lens control.

The sysfs tree is the fake bench of test_rpicam_lens; every rpicam-still and
v4l2-ctl call is a fake: subprocess.run is replaced.

Version: 0.5.0
"""

import logging
import subprocess

import pytest

from capture import rpicam_lens
from capture.backends.errors import FocusCalibrationError, LensNotSetError
from capture.camera import CameraConfig
from tests.unit.test_rpicam_lens import BENCH, LIST_CTRLS, _sysfs
from tests.unit.test_rpicam_cameras import TWO

pytestmark = pytest.mark.unit

LENS0 = "/dev/v4l-subdev7"
LENS1 = "/dev/v4l-subdev3"


def _picture(path, sharp_by):
    """A JPEG of a checker pattern blurred by `sharp_by` pixels (0 = sharp), or a flat grey for None."""
    from PIL import Image, ImageFilter
    import numpy as np

    if sharp_by is None:
        im = Image.new("L", (160, 120), 128)
    else:
        yy, xx = np.mgrid[0:120, 0:160]
        im = Image.fromarray((((xx // 4 + yy // 4) % 2) * 160 + 40).astype("uint8"), "L")
        if sharp_by:
            im = im.filter(ImageFilter.GaussianBlur(sharp_by))
    im.convert("RGB").save(path, "JPEG", quality=95)


class _Unit:
    """subprocess.run as the bench answers: the listing, v4l2-ctl on each motor, and captures."""

    def __init__(self, target=1700, blank=False):
        self.position = {LENS0: 1200, LENS1: 1200}
        self.target = target
        self.blank = blank
        self.write_fails = None     # an exception, or an exit status, for -c
        self.calls = []

    def captures(self):
        return [c for c in self.calls if c[0] == "rpicam-still" and "-o" in c]

    def v4l2(self):
        return [c for c in self.calls if c[0] == "v4l2-ctl"]

    def __call__(self, argv, **kwargs):
        argv = list(argv)
        assert not kwargs.get("shell")
        self.calls.append(argv)
        if argv[:2] == ["rpicam-still", "--list-cameras"]:
            return subprocess.CompletedProcess(argv, 0, stdout=TWO, stderr="")
        if argv[0] == "v4l2-ctl":
            device, args = argv[2], argv[3:]
            if args == ["--list-ctrls"]:
                return subprocess.CompletedProcess(argv, 0, stdout=LIST_CTRLS, stderr="")
            if args == ["-C", "focus_absolute"]:
                return subprocess.CompletedProcess(
                    argv, 0, stdout=f"focus_absolute: {self.position[device]}\n", stderr="")
            if args[0] == "-c":
                if isinstance(self.write_fails, BaseException):
                    raise self.write_fails
                if self.write_fails:
                    return subprocess.CompletedProcess(argv, self.write_fails, stdout="", stderr="")
                self.position[device] = int(args[1].split("=")[1])
                return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
            raise AssertionError(f"unexpected v4l2-ctl call {argv}")
        assert argv[0] == "rpicam-still"
        camera = int(argv[argv.index("--camera") + 1])
        lens = LENS0 if camera == 0 else LENS1
        out = argv[argv.index("-o") + 1]
        if out.endswith(".jpg") and "/x/" not in out:
            _picture(out, None if self.blank else abs(self.position[lens] - self.target) / 150)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setattr(rpicam_lens, "SYSFS_ROOT", _sysfs(tmp_path / "sys", BENCH))
    fake = _Unit()
    monkeypatch.setattr(subprocess, "run", fake)
    return fake


@pytest.fixture
def driver(unit):
    from capture.backends.subprocess_backend import RpicamBackend

    return RpicamBackend(logging.getLogger("test-rpicam-lens"))


# ---------------------------------------------------------------------------
# Capabilities
# ---------------------------------------------------------------------------

def test_calibration_is_offered_when_a_listed_camera_has_a_lens_control(driver):
    assert driver.get_capabilities()["autofocus_calibration"] is True
    assert driver.lens_control(0) == {"device": LENS0, "min": 0, "max": 4095}
    assert driver.lens_control(1) == {"device": LENS1, "min": 0, "max": 4095}


def test_no_calibration_without_a_lens_control(tmp_path, monkeypatch, unit):
    from capture.backends.subprocess_backend import RpicamBackend

    monkeypatch.setattr(rpicam_lens, "SYSFS_ROOT", tmp_path / "no-sysfs")
    driver = RpicamBackend(logging.getLogger("test-rpicam-lens"))
    assert driver.get_capabilities()["autofocus_calibration"] is False
    assert driver.lens_control(0) is None
    assert not unit.v4l2()


def test_the_device_rows_say_which_camera_has_a_lens_control(tmp_path, monkeypatch, unit):
    from capture.backends.subprocess_backend import RpicamBackend

    only_camera_1 = {k: v for k, v in BENCH.items() if k in ("v4l-subdev2", "v4l-subdev3", "v4l-subdev6")}
    monkeypatch.setattr(rpicam_lens, "SYSFS_ROOT", _sysfs(tmp_path / "sys1", only_camera_1))
    driver = RpicamBackend(logging.getLogger("test-rpicam-lens"))

    rows = driver.list_devices()

    assert [(r["index"], r["has_lens_control"]) for r in rows] == [(0, False), (1, True)]


def test_the_lens_controls_are_found_again_on_a_rescan(driver, unit):
    driver.list_devices()
    looked = len(unit.v4l2())
    driver.rescan()
    assert len(unit.v4l2()) == 2 * looked


# ---------------------------------------------------------------------------
# A capture
# ---------------------------------------------------------------------------

def test_the_stored_position_is_written_before_the_capture(driver, unit):
    driver.list_devices()
    unit.calls.clear()

    driver.capture_image("/x/a.jpg", CameraConfig(camera_index=0, focus_absolute=1800, lens_position=2.5,
                                                  autofocus_on_capture=True))

    assert unit.calls[:2] == [
        ["v4l2-ctl", "-d", LENS0, "-C", "focus_absolute"],
        ["v4l2-ctl", "-d", LENS0, "-c", "focus_absolute=1800"],
    ]
    command = unit.calls[2]
    assert command[0] == "rpicam-still"
    assert "--autofocus-on-capture" not in command and "--lens-position" not in command
    assert unit.position[LENS0] == 1800 and unit.position[LENS1] == 1200


def test_a_lens_already_at_the_stored_position_is_not_written(driver, unit):
    driver.list_devices()
    unit.position[LENS1] = 1800
    unit.calls.clear()

    driver.capture_image("/x/a.jpg", CameraConfig(camera_index=1, focus_absolute=1800))

    assert unit.v4l2() == [["v4l2-ctl", "-d", LENS1, "-C", "focus_absolute"]]
    assert len(unit.captures()) == 1


def test_without_a_stored_position_the_lens_stays_where_it_is(driver, unit):
    driver.list_devices()
    unit.calls.clear()

    driver.capture_image("/x/a.jpg", CameraConfig(camera_index=0, lens_position=2.5))

    assert unit.v4l2() == []
    command, = unit.captures()
    assert "--autofocus-on-capture" not in command and "--lens-position" not in command
    assert unit.position[LENS0] == 1200


def test_a_stored_position_lists_the_cameras_first(driver, unit):
    driver.capture_image("/x/a.jpg", CameraConfig(camera_index=0, focus_absolute=900))

    assert unit.calls[0] == ["rpicam-still", "--list-cameras"]
    assert unit.position[LENS0] == 900


@pytest.mark.parametrize("failure, phrase", [
    (FileNotFoundError("v4l2-ctl"), r"could not be run \(FileNotFoundError\)"),
    (subprocess.TimeoutExpired(["v4l2-ctl"], 2), "did not finish in 2 s"),
    (1, "exited with status 1"),
], ids=["missing", "timeout", "exit-status"])
def test_a_position_that_cannot_be_written_stops_the_capture(driver, unit, caplog, failure, phrase):
    driver.list_devices()
    unit.write_fails = failure
    unit.calls.clear()
    caplog.set_level(logging.INFO, logger="test-rpicam-lens")

    with pytest.raises(LensNotSetError) as info:
        driver.capture_image("/x/a.jpg", CameraConfig(camera_index=0, focus_absolute=1800))

    assert info.value.code == "focus_lens_not_set"
    assert info.value.camera_index == 0
    # The technical reason goes to the log, not into the error's text.
    assert str(info.value) == "Captua could not set the focus of camera 0"
    assert unit.captures() == []
    import re
    assert [r for r in caplog.records if r.levelname == "ERROR"
            and r.getMessage().startswith("The lens position could not be set on camera 0")
            and re.search(phrase, r.getMessage())]
    assert not driver._camera_lock(0).locked()


def test_a_stored_position_on_a_camera_without_a_lens_control_stops_the_capture(tmp_path, monkeypatch, unit):
    from capture.backends.subprocess_backend import RpicamBackend

    monkeypatch.setattr(rpicam_lens, "SYSFS_ROOT", tmp_path / "no-sysfs")
    driver = RpicamBackend(logging.getLogger("test-rpicam-lens"))
    driver.list_devices()

    with pytest.raises(LensNotSetError) as info:
        driver.capture_image("/x/a.jpg", CameraConfig(camera_index=0, focus_absolute=1800))
    assert info.value.camera_index == 0
    assert unit.captures() == []


def test_a_camera_without_a_lens_control_keeps_the_rpicam_focus_flags(tmp_path, monkeypatch, unit):
    from capture.backends.subprocess_backend import RpicamBackend

    monkeypatch.setattr(rpicam_lens, "SYSFS_ROOT", tmp_path / "no-sysfs")
    driver = RpicamBackend(logging.getLogger("test-rpicam-lens"))
    driver.list_devices()

    driver.capture_image("/x/a.jpg", CameraConfig(camera_index=0, lens_position=2.5))

    command, = unit.captures()
    assert "--autofocus-on-capture" in command
    assert command[command.index("--lens-position") + 1] == "2.5"


# ---------------------------------------------------------------------------
# Calibration
# ---------------------------------------------------------------------------

def test_calibration_keeps_the_sharpest_position_and_leaves_the_lens_there(driver, unit):
    driver.list_devices()
    unit.calls.clear()

    result = driver.run_autofocus_calibration(0, (4624, 3472))

    assert result["success"] is True
    assert result["focus_absolute"] == 1728
    assert result["lens_position"] is None
    assert unit.position[LENS0] == 1728 and unit.position[LENS1] == 1200
    frames = unit.captures()
    assert len(frames) == 9 + 14
    for command in frames:
        assert command[command.index("--camera") + 1] == "0"
        assert command[command.index("--width") + 1] == "1280"
        assert command[command.index("--height") + 1] == "960"
        assert "--autofocus-on-capture" not in command and "--lens-position" not in command
    # Each frame is taken after its position is written.
    writes = [c[-1] for c in unit.calls if c[:4] == ["v4l2-ctl", "-d", LENS0, "-c"]]
    assert writes[:9] == [f"focus_absolute={p}" for p in rpicam_lens.coarse_positions(0, 4095)]
    assert writes[-1] == "focus_absolute=1728"


def test_calibration_of_a_blank_scene_fails_and_puts_the_lens_back(driver, unit):
    driver.list_devices()
    unit.blank = True

    with pytest.raises(FocusCalibrationError) as info:
        driver.run_autofocus_calibration(0, (4624, 3472))
    assert info.value.code == "focus_no_sharp_position"
    assert info.value.camera_index == 0

    assert unit.position[LENS0] == 1200
    assert len(unit.captures()) == 9


def test_calibration_of_a_camera_without_a_lens_control_fails(tmp_path, monkeypatch, unit):
    from capture.backends.subprocess_backend import RpicamBackend

    monkeypatch.setattr(rpicam_lens, "SYSFS_ROOT", tmp_path / "no-sysfs")
    driver = RpicamBackend(logging.getLogger("test-rpicam-lens"))
    driver.list_devices()

    with pytest.raises(FocusCalibrationError) as info:
        driver.run_autofocus_calibration(0, (4624, 3472))
    assert info.value.code == "focus_no_lens_control"
    assert unit.captures() == []


def test_a_lens_that_cannot_be_set_during_calibration_is_focus_lens_not_set(driver, unit):
    driver.list_devices()
    unit.write_fails = 1

    with pytest.raises(LensNotSetError) as info:
        driver.run_autofocus_calibration(0, (4624, 3472))
    assert info.value.code == "focus_lens_not_set"
    assert unit.captures() == []


def test_a_calibration_frame_that_fails_stops_the_calibration(driver, unit, monkeypatch):
    driver.list_devices()
    real = unit.__call__

    def failing(argv, **kwargs):
        if argv[0] == "rpicam-still" and "-o" in argv:
            raise subprocess.CalledProcessError(1, argv)
        return real(argv, **kwargs)

    monkeypatch.setattr(subprocess, "run", failing)
    with pytest.raises(RuntimeError, match="A calibration picture could not be taken on camera 0"):
        driver.run_autofocus_calibration(0, (4624, 3472))
    assert unit.position[LENS0] == 1200
    assert not driver._camera_lock(0).locked()
