"""A Pi camera's lens control under the rpicam-still driver: found in sysfs, set through v4l2-ctl.

On Raspberry Pi OS Trixie the IMX519's system tuning file has no autofocus
algorithm, so rpicam-still neither focuses nor applies --lens-position, and
each picture is taken at whatever position the lens holds (NEH-500). Captua
sets the lens itself: the lens motor is a V4L2 subdevice with a
focus_absolute control, a raw integer (0 to 4095 on the AK7375), which
v4l2-ctl reads (-C) and writes (-c), and which keeps its value while
rpicam-still captures.

Pairing a camera with its motor. libcamera names a camera by its devicetree
path ("/base/axi/pcie@1000120000/rp1/i2c@88000/imx519@1a"). Every V4L2
subdevice has one too: the real path of /sys/class/video4linux/<subdev>/
device/of_node, less the /sys/firmware/devicetree prefix. The motor sits on
the same i2c node as its sensor, so a camera's candidates are the subdevices
whose devicetree path has the same parent as the camera's and is not the
camera's own (lens_candidates). The kernel's i2c bus number in a subdevice's
name does not follow the camera index and is not read; nor are subdevice
numbers, which change between boots. A candidate is the camera's lens
control when `v4l2-ctl --list-ctrls` shows it a focus_absolute control
(find_lens_control); motors are not recognised by name. Only candidates are
asked, so a lookup runs one v4l2-ctl per camera with a motor.

The focus sweep a calibration runs (capture.backends.subprocess_backend)
takes its positions, its sharpness measure and its criterion from here:
coarse_positions, fine_positions, sharpness and peak_is_distinct.

Version: 0.5.0
"""

import os
import re
import subprocess
from pathlib import Path
from statistics import median
from typing import Optional

# The root of sysfs; a test points it at a fake tree.
SYSFS_ROOT = Path("/sys")

# How long one v4l2-ctl call may take, in seconds.
V4L2_CTL_TIMEOUT = 2

# The control's name, as v4l2-ctl lists, reads and writes it.
CONTROL = "focus_absolute"

# The sweep: the coarse step across the control's whole range, then the fine
# step within FINE_SPAN of the sharpest coarse position.
COARSE_STEP = 512
FINE_STEP = 64
FINE_SPAN = 448

# A sweep's sharpest coarse frame must score at least this many times the
# median coarse score.
DISTINCT_RATIO = 1.5

_LIST_LINE = re.compile(
    r"^\s*" + CONTROL + r"\s+0x[0-9a-fA-F]+\s+\(int\)\s*:.*\bmin=(-?\d+)\s+max=(-?\d+)")
_VALUE_LINE = re.compile(r"^\s*" + CONTROL + r":\s*(-?\d+)\s*$", re.MULTILINE)


class LensControlError(RuntimeError):
    """v4l2-ctl could not be run, did not finish, exited with an error, or printed no value."""


def devicetree_path(subdev: str) -> Optional[str]:
    """The devicetree path of a V4L2 subdevice's device ("/base/..."), or None when sysfs gives none."""
    of_node = SYSFS_ROOT / "class" / "video4linux" / subdev / "device" / "of_node"
    if not of_node.exists():
        return None
    prefix = os.path.realpath(SYSFS_ROOT / "firmware" / "devicetree")
    real = os.path.realpath(of_node)
    if not real.startswith(prefix + os.sep):
        return None
    return real[len(prefix):]


def lens_candidates(camera_id: Optional[str]) -> list:
    """The subdevices on the i2c node of the camera libcamera names `camera_id`, other than the camera, sorted by name."""
    if not camera_id:
        return []
    parent = camera_id.rstrip("/").rsplit("/", 1)[0]
    try:
        subdevs = sorted(p.name for p in (SYSFS_ROOT / "class" / "video4linux").iterdir()
                         if p.name.startswith("v4l-subdev"))
    except OSError:
        return []
    found = []
    for subdev in subdevs:
        path = devicetree_path(subdev)
        if path and path != camera_id and path.rsplit("/", 1)[0] == parent:
            found.append(subdev)
    return found


def _v4l2_ctl(device: str, *args) -> str:
    """Run `v4l2-ctl -d <device> <args>` (no shell, bounded) and return what it printed. Raises LensControlError."""
    argv = ["v4l2-ctl", "-d", device, *args]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, errors="replace",
                              stdin=subprocess.DEVNULL, timeout=V4L2_CTL_TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        raise LensControlError(f"v4l2-ctl did not finish in {V4L2_CTL_TIMEOUT} s on {device}") from None
    except OSError as exc:
        raise LensControlError(f"v4l2-ctl could not be run ({type(exc).__name__})") from None
    if done.returncode != 0:
        raise LensControlError(f"v4l2-ctl exited with status {done.returncode} on {device}")
    return done.stdout or ""


def find_lens_control(camera_id: Optional[str]) -> Optional[dict]:
    """The camera's lens control, {"device", "min", "max"}, or None for a camera without one.

    None as well when v4l2-ctl cannot be run or cannot list a candidate's
    controls: without it Captua cannot set the lens.
    """
    for subdev in lens_candidates(camera_id):
        device = f"/dev/{subdev}"
        try:
            listing = _v4l2_ctl(device, "--list-ctrls")
        except LensControlError:
            continue
        for line in listing.splitlines():
            m = _LIST_LINE.match(line)
            if m:
                return {"device": device, "min": int(m.group(1)), "max": int(m.group(2))}
    return None


def read_focus(device: str) -> int:
    """The position the lens control holds now. Raises LensControlError."""
    m = _VALUE_LINE.search(_v4l2_ctl(device, "-C", CONTROL))
    if m is None:
        raise LensControlError(f"v4l2-ctl printed no {CONTROL} value for {device}")
    return int(m.group(1))


def write_focus(device: str, value: int) -> None:
    """Set the lens control to `value`. Raises LensControlError."""
    _v4l2_ctl(device, "-c", f"{CONTROL}={int(value)}")


def coarse_positions(low: int, high: int) -> list:
    """Every COARSE_STEP from low, and high itself."""
    positions = list(range(low, high, COARSE_STEP))
    return positions + [high] if positions[-1:] != [high] else positions


def fine_positions(best: int, low: int, high: int) -> list:
    """Every FINE_STEP within FINE_SPAN of best, inside low..high, best itself left out (already measured)."""
    return [p for p in range(best - FINE_SPAN, best + FINE_SPAN + 1, FINE_STEP)
            if p != best and low <= p <= high]


def sharpness(path) -> float:
    """The variance of the Laplacian of a picture's grey levels, each divided by the mean level first.

    Dividing by the mean keeps a change in exposure between frames from
    reading as a change in focus. A black frame scores 0.
    """
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        grey = np.asarray(im.convert("L"), dtype=np.float64)
    mean = grey.mean()
    if mean < 1.0:
        return 0.0
    g = grey / mean
    lap = (g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:] - 4.0 * g[1:-1, 1:-1])
    return float(lap.var())


def peak_is_distinct(scores: list) -> bool:
    """Whether the highest of a coarse sweep's scores is at least DISTINCT_RATIO times their median, and above 0."""
    best = max(scores)
    return best > 0 and best >= DISTINCT_RATIO * median(scores)
