"""capture.rpicam_lens: a Pi camera's lens control, found in sysfs and driven through v4l2-ctl (NEH-500).

The sysfs tree here is a fake shaped as the bench's Pi 5 shows it (two
IMX519, each with an AK7375 lens motor on the same i2c bus): camera 0, which
libcamera names by its i2c@88000 path, has its motor on kernel bus 10, and
camera 1 (i2c@80000) on bus 11, so the kernel bus numbers do not follow the
camera indexes. Every v4l2-ctl call is a fake: subprocess.run is replaced.

Version: 0.5.0
"""

import io
import os
import subprocess

import pytest

from capture import rpicam_lens

pytestmark = pytest.mark.unit

PATH0 = "/base/axi/pcie@1000120000/rp1/i2c@88000/imx519@1a"
PATH1 = "/base/axi/pcie@1000120000/rp1/i2c@80000/imx519@1a"

LIST_CTRLS = """
Camera Controls

                 focus_absolute 0x009a090a (int)    : min=0 max=4095 step=1 default=0 value=1200
"""
SENSOR_CTRLS = """
User Controls

                       exposure 0x00980911 (int)    : min=4 max=3522 step=1 default=3522 value=3522
"""


def _sysfs(root, subdevs):
    """A fake /sys under root: {subdev: (name, devicetree path, kernel device dir)}."""
    dt = root / "firmware" / "devicetree"
    for name, (label, dt_path, kdev) in subdevs.items():
        node = dt / dt_path.lstrip("/")
        node.mkdir(parents=True, exist_ok=True)
        device = root / "devices" / kdev
        device.mkdir(parents=True, exist_ok=True)
        if not (device / "of_node").exists():
            os.symlink(node, device / "of_node")
        entry = device / "video4linux" / name
        entry.mkdir(parents=True)
        (entry / "name").write_text(label + "\n")
        os.symlink(device, entry / "device")
        cls = root / "class" / "video4linux"
        cls.mkdir(parents=True, exist_ok=True)
        os.symlink(entry, cls / name)
    return root


BENCH = {
    "v4l-subdev2": ("imx519 11-001a", "/base/axi/pcie@1000120000/rp1/i2c@80000/imx519@1a",
                    "platform/axi/1000120000.pcie/1f00080000.i2c/i2c-11/11-001a"),
    "v4l-subdev3": ("ak7375 11-000c", "/base/axi/pcie@1000120000/rp1/i2c@80000/ak7375@c",
                    "platform/axi/1000120000.pcie/1f00080000.i2c/i2c-11/11-000c"),
    "v4l-subdev6": ("imx519 10-001a", "/base/axi/pcie@1000120000/rp1/i2c@88000/imx519@1a",
                    "platform/axi/1000120000.pcie/1f00088000.i2c/i2c-10/10-001a"),
    "v4l-subdev7": ("ak7375 10-000c", "/base/axi/pcie@1000120000/rp1/i2c@88000/ak7375@c",
                    "platform/axi/1000120000.pcie/1f00088000.i2c/i2c-10/10-000c"),
}


class _V4l2:
    """subprocess.run as v4l2-ctl answers, per device: --list-ctrls, -C and -c."""

    def __init__(self, ctrls=None, exc=None, returncode=0):
        self.ctrls = ctrls if ctrls is not None else {}
        self.exc = exc
        self.returncode = returncode
        self.calls = []

    def __call__(self, argv, **kwargs):
        argv = list(argv)
        assert not kwargs.get("shell")
        assert kwargs.get("timeout")
        self.calls.append(argv)
        if self.exc is not None:
            raise self.exc
        assert argv[:2] == ["v4l2-ctl", "-d"]
        text = self.ctrls.get(argv[2], "")
        return subprocess.CompletedProcess(argv, self.returncode, stdout=text, stderr="")


@pytest.fixture
def bench(tmp_path, monkeypatch):
    root = _sysfs(tmp_path / "sys", BENCH)
    monkeypatch.setattr(rpicam_lens, "SYSFS_ROOT", root)
    return root


# ---------------------------------------------------------------------------
# The pairing of a camera with the subdevices on its i2c node
# ---------------------------------------------------------------------------

def test_devicetree_path_of_a_subdevice(bench):
    assert rpicam_lens.devicetree_path("v4l-subdev7") == "/base/axi/pcie@1000120000/rp1/i2c@88000/ak7375@c"
    assert rpicam_lens.devicetree_path("v4l-subdev2") == PATH1
    assert rpicam_lens.devicetree_path("v4l-subdev9") is None


def test_a_camera_pairs_with_the_other_subdevices_on_its_i2c_node_not_with_its_kernel_bus_number(bench):
    assert rpicam_lens.lens_candidates(PATH0) == ["v4l-subdev7"]
    assert rpicam_lens.lens_candidates(PATH1) == ["v4l-subdev3"]


def test_no_candidates_without_sysfs_or_without_an_id(tmp_path, monkeypatch):
    monkeypatch.setattr(rpicam_lens, "SYSFS_ROOT", tmp_path / "nothing")
    assert rpicam_lens.lens_candidates(PATH0) == []
    assert rpicam_lens.lens_candidates(None) == []


def test_a_fixed_focus_camera_has_no_candidate(tmp_path, monkeypatch):
    root = _sysfs(tmp_path / "sys", {"v4l-subdev2": BENCH["v4l-subdev2"]})
    monkeypatch.setattr(rpicam_lens, "SYSFS_ROOT", root)
    assert rpicam_lens.lens_candidates(PATH1) == []


# ---------------------------------------------------------------------------
# Finding the control: a candidate counts when it has focus_absolute
# ---------------------------------------------------------------------------

def test_the_control_is_found_with_its_range(bench, monkeypatch):
    v4l2 = _V4l2({"/dev/v4l-subdev7": LIST_CTRLS})
    monkeypatch.setattr(subprocess, "run", v4l2)

    assert rpicam_lens.find_lens_control(PATH0) == {"device": "/dev/v4l-subdev7", "min": 0, "max": 4095}
    assert v4l2.calls == [["v4l2-ctl", "-d", "/dev/v4l-subdev7", "--list-ctrls"]]


def test_a_candidate_without_focus_absolute_is_no_lens(bench, monkeypatch):
    monkeypatch.setattr(subprocess, "run", _V4l2({"/dev/v4l-subdev7": SENSOR_CTRLS}))
    assert rpicam_lens.find_lens_control(PATH0) is None


@pytest.mark.parametrize("v4l2", [
    _V4l2(exc=FileNotFoundError("v4l2-ctl")),
    _V4l2(exc=subprocess.TimeoutExpired(["v4l2-ctl"], 2)),
    _V4l2({"/dev/v4l-subdev7": LIST_CTRLS}, returncode=1),
], ids=["missing", "timeout", "exit-status"])
def test_no_lens_when_v4l2_ctl_cannot_answer(bench, monkeypatch, v4l2):
    monkeypatch.setattr(subprocess, "run", v4l2)
    assert rpicam_lens.find_lens_control(PATH0) is None


# ---------------------------------------------------------------------------
# Reading and writing the position
# ---------------------------------------------------------------------------

def test_read_and_write_focus(monkeypatch):
    v4l2 = _V4l2({"/dev/v4l-subdev7": "focus_absolute: 1834\n"})
    monkeypatch.setattr(subprocess, "run", v4l2)

    assert rpicam_lens.read_focus("/dev/v4l-subdev7") == 1834
    rpicam_lens.write_focus("/dev/v4l-subdev7", 2000)
    assert v4l2.calls == [
        ["v4l2-ctl", "-d", "/dev/v4l-subdev7", "-C", "focus_absolute"],
        ["v4l2-ctl", "-d", "/dev/v4l-subdev7", "-c", "focus_absolute=2000"],
    ]


@pytest.mark.parametrize("v4l2, phrase", [
    (_V4l2(exc=FileNotFoundError("v4l2-ctl")), r"could not be run \(FileNotFoundError\)"),
    (_V4l2(exc=subprocess.TimeoutExpired(["v4l2-ctl"], 2)), "did not finish in 2 s"),
    (_V4l2(returncode=255), "exited with status 255"),
], ids=["missing", "timeout", "exit-status"])
def test_a_write_that_cannot_be_made_raises(monkeypatch, v4l2, phrase):
    monkeypatch.setattr(subprocess, "run", v4l2)
    with pytest.raises(rpicam_lens.LensControlError, match=phrase):
        rpicam_lens.write_focus("/dev/v4l-subdev7", 2000)


def test_a_read_that_prints_no_value_raises(monkeypatch):
    monkeypatch.setattr(subprocess, "run", _V4l2({"/dev/v4l-subdev7": "something else\n"}))
    with pytest.raises(rpicam_lens.LensControlError, match="printed no focus_absolute value"):
        rpicam_lens.read_focus("/dev/v4l-subdev7")


# ---------------------------------------------------------------------------
# The sweep: positions, sharpness and the criterion
# ---------------------------------------------------------------------------

def test_coarse_and_fine_positions():
    assert rpicam_lens.coarse_positions(0, 4095) == [0, 512, 1024, 1536, 2048, 2560, 3072, 3584, 4095]
    assert rpicam_lens.fine_positions(1536, 0, 4095) == [
        1088, 1152, 1216, 1280, 1344, 1408, 1472, 1600, 1664, 1728, 1792, 1856, 1920, 1984]
    assert rpicam_lens.fine_positions(0, 0, 4095) == [64, 128, 192, 256, 320, 384, 448]
    assert rpicam_lens.fine_positions(4095, 0, 4095)[-1] == 4031


def _image(path, sharp, brightness=1.0):
    import numpy as np
    from PIL import Image

    yy, xx = np.mgrid[0:120, 0:160]
    if sharp:
        a = ((xx // 4 + yy // 4) % 2) * 160 + 40
    else:
        a = np.full((120, 160), 120)
    a = np.clip(a * brightness, 0, 255).astype("uint8")
    Image.fromarray(a, "L").convert("RGB").save(path, "JPEG", quality=95)
    return path


def test_sharpness_is_higher_for_detail_and_does_not_follow_brightness(tmp_path):
    sharp = rpicam_lens.sharpness(_image(tmp_path / "a.jpg", True))
    dim = rpicam_lens.sharpness(_image(tmp_path / "b.jpg", True, brightness=0.5))
    flat = rpicam_lens.sharpness(_image(tmp_path / "c.jpg", False))
    assert sharp > 10 * flat
    assert dim == pytest.approx(sharp, rel=0.25)


def test_a_black_frame_has_no_sharpness(tmp_path):
    from PIL import Image

    Image.new("RGB", (64, 48), "black").save(tmp_path / "k.jpg", "JPEG")
    assert rpicam_lens.sharpness(tmp_path / "k.jpg") == 0.0


@pytest.mark.parametrize("scores, distinct", [
    ([1.0, 1.1, 1.0, 5.0, 1.2, 1.0, 1.0, 1.1, 1.0], True),
    ([1.0, 1.1, 1.0, 1.4, 1.2, 1.0, 1.0, 1.1, 1.0], False),
    ([0.0] * 9, False),
])
def test_a_peak_is_distinct_at_one_and_a_half_times_the_median(scores, distinct):
    assert rpicam_lens.peak_is_distinct(scores) is distinct
