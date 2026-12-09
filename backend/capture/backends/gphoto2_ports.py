"""Port and identity helpers shared by the gphoto2 modules.

A body's hardware id in the camera registry (_hardware_id), a second serial
read through an open session (_reread_session_serial), whether a port's usbfs
device node exists (_port_node_exists), the pattern of a libgphoto2 USB port,
the sysfs directory the USB topology is read from, how often the bus is
scanned at least, and CameraIdentityError, raised when the body at an index
is not the one pinned there.

Its tests are among backend/tests/unit/test_gphoto2_*.py; run them from
backend/ with `python -m pytest tests/unit/test_gphoto2_*.py -m "not camera"`.

Version: 0.5.0
"""

import os
import re

from . import usb_topology


def _reread_session_serial(session) -> str:
    """Ask the body an open session holds for its serial again; "" when the read fails.

    For a session whose read at open failed: the read goes through the
    claim the session already holds, so it makes no second claim.
    """
    try:
        cfg = session._cam.get_config()
        return cfg.get_child_by_name("serialnumber").get_value().strip()
    except Exception:
        return ""


def _hardware_id(model: str, serial: str) -> str:
    """The registry's hardware id for a gphoto2 body: "{model slug}_{serial}"."""
    return f"{re.sub(r'[^a-z0-9]', '', model.lower())}_{serial}"


# is_camera_connected() skips the USB bus scan while the published port map is
# current (every published port's usbfs node still exists), but still scans
# at least this often, so a body plugged in at an index nobody is asking
# about is noticed without a rescan or a restart.
_ROUTINE_SCAN_MIN_S = 10.0


_USB_PORT_RE = re.compile(r"usb:([0-9]{3}),([0-9]{3})")

# Where the USB topology path of a port is looked up; a module-level name so
# tests can point it at a directory of their own.
_SYSFS_USB_DEVICES = usb_topology.SYSFS_USB_DEVICES


def _port_node_exists(port) -> bool:
    """Does this libgphoto2 port's usbfs device node exist?

    A port `usb:BBB,DDD` is the device node /dev/bus/usb/BBB/DDD. Unplugging,
    power-cycling or re-enumerating a body removes that node (a re-enumerated
    body gets a new DDD), so a port whose node exists still names a device on
    the bus. False for any port not in that form and wherever the node cannot
    be seen (no usbfs, as on macOS): the caller then scans the bus. No
    libgphoto2 call is made.
    """
    match = _USB_PORT_RE.fullmatch(port) if isinstance(port, str) else None
    if match is None:
        return False
    return os.path.exists(f"/dev/bus/usb/{match.group(1)}/{match.group(2)}")


class CameraIdentityError(RuntimeError):
    """The body answering at a camera index is not the body pinned to it.

    Raised instead of handing back a session on the wrong body: an index is
    the operator's left/right, so shooting the left page on the right camera
    is a silent data error, not a recoverable one. It is a RuntimeError, so
    it travels the existing failure paths (a 404 from the preview route, a
    success:false from the capture route) with no API change.
    """
