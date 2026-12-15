"""The USB drives a copy may write to, and the commands that reach them (NEH-391, NEH-354).

eligible_drives() is the one list of drives a copy is offered: a USB
disk's vfat or exFAT partition, on a disk with nothing of it mounted or in
use, that the storage override does not name (the rules are in
app.core.usb_copy). It reads lsblk (_run_lsblk) and the kernel's mount
table (MOUNT_TABLE, _read_mount_table); the job matches a request against
it again (_find, _same_drive, _mounted_as_the_job) and checks the mounted
file system (_mounted_file_system). The helper that mounts and unmounts a
drive under MOUNT_BASE is reached through _run_helper only.

The copy itself is in app.core.usb_copy. This module logs under
app.core.usb_copy.

Its tests are in backend/tests/unit (test_usb_copy_branches.py,
test_testing_space_usb.py, test_quick_scan_usb.py); run them with pytest
from backend/.

Version: 0.5.0
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Optional

logger = logging.getLogger("app.core.usb_copy")

# The directory the helper mounts drives under, one level deep.
MOUNT_BASE = Path("/var/lib/captua/mounts")
LSBLK_TIMEOUT_SECONDS = 10
HELPER_TIMEOUT_SECONDS = 30
FILE_SYSTEMS = frozenset({"vfat", "exfat"})
# The helper's device pattern (captua-system-helper DEVICE_RE).
DEVICE_RE = re.compile(r"^/dev/(sd[a-z][0-9]+|mmcblk[0-9]+p[0-9]+|nvme[0-9]+n[0-9]+p[0-9]+)$")


# ---------------------------------------------------------------------------
# lsblk, the helper and the kernel's mount table, each behind one function
# ---------------------------------------------------------------------------

def _run_lsblk() -> str:
    """lsblk's JSON tree, sizes in bytes, with each device's transport and parent. Raises on any failure."""
    result = subprocess.run(
        ["lsblk", "-J", "-b", "-o", "NAME,SIZE,FSTYPE,MOUNTPOINT,LABEL,RM,TYPE,TRAN,PKNAME"],
        capture_output=True, text=True, timeout=LSBLK_TIMEOUT_SECONDS, stdin=subprocess.DEVNULL)
    if result.returncode != 0:
        raise OSError(f"lsblk exited {result.returncode}: {(result.stderr or '').strip()}")
    return result.stdout


def _run_helper(args: list) -> tuple:
    """`sudo HELPER <args>`, stdin closed; (True, "") on exit 0, else (False, its message)."""
    from app.core.system_helper import HELPER

    try:
        result = subprocess.run(["sudo", HELPER, *args], capture_output=True, text=True,
                                timeout=HELPER_TIMEOUT_SECONDS, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    if result.returncode != 0:
        return False, (result.stderr or "").strip() or (result.stdout or "").strip() or "no output"
    return True, ""


# The kernel's table of every mount, read beside lsblk, which reports one mountpoint per device.
MOUNT_TABLE = "/proc/self/mounts"


def _read_mount_table() -> str:
    """The kernel's mount table as text. Raises OSError when it cannot be read."""
    with open(MOUNT_TABLE, encoding="utf-8", errors="replace") as f:
        return f.read()


def _unescape(field: str) -> str:
    """A mount table field with its octal escapes (`\\040` for a space) decoded."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def _mount_table_by_device(text: str) -> dict:
    """{device name: its mountpoints} for every `/dev/<name>` line of a mount table."""
    found = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 2 or not fields[0].startswith("/dev/"):
            continue
        found.setdefault(os.path.basename(fields[0]), set()).add(os.path.normpath(_unescape(fields[1])))
    return found



# ---------------------------------------------------------------------------
# Which drives are offered
# ---------------------------------------------------------------------------

def mount_name(label: Optional[str], name: str) -> str:
    """The mountpoint name POST /system/storage/mount gives a drive: its label or name, [A-Za-z0-9_-], 32 characters."""
    return re.sub(r"[^a-zA-Z0-9_\-]", "_", label or name)[:32]


def _at_or_below(path: str, top: str) -> bool:
    path, top = os.path.normpath(path), os.path.normpath(top)
    return path == top or path.startswith(top.rstrip(os.sep) + os.sep)


def _size(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class _Disk:
    """One disk as lsblk's tree gives it, whole, with every mountpoint of its nodes from lsblk and the mount table."""

    def __init__(self, node: dict, table: dict):
        self.node = node
        self.partitions = [c for c in node.get("children") or [] if isinstance(c, dict)]
        # Every node below the disk at any depth, for the all-`part` test.
        self.descendants, stack = [], list(self.partitions)
        while stack:
            current = stack.pop()
            self.descendants.append(current)
            stack.extend(c for c in current.get("children") or [] if isinstance(c, dict))
        self.mounts = {}
        for current in [node] + self.descendants:
            name = current.get("name")
            points = set(table.get(name, ())) if isinstance(name, str) else set()
            if current.get("mountpoint"):
                points.add(current["mountpoint"] if current["mountpoint"] == "[SWAP]"
                           else os.path.normpath(current["mountpoint"]))
            self.mounts[name] = points

    def all_part(self) -> bool:
        """Rule 2: every node below the disk is a partition, and no partition has children."""
        return all(d.get("type") == "part" and not d.get("children") for d in self.descendants)

    def in_use(self, allowed: Optional[dict] = None) -> bool:
        """Rule 3: whether any node of the disk has a mountpoint; `allowed` gives one node its expected set."""
        allowed = allowed or {}
        for name, points in self.mounts.items():
            if name in allowed:
                if points != allowed[name]:
                    return True
            elif points:
                return True
        return False


def _disks() -> Optional[tuple]:
    """(the disks lsblk lists, as _Disk, the storage override); None when lsblk, the mount table or the
    override file cannot be read (rule 6)."""
    from app.core import storage_override

    try:
        tree = json.loads(_run_lsblk())
    except Exception as exc:
        logger.warning("lsblk could not be read for the USB copy: %s", exc)
        return None
    try:
        table = _mount_table_by_device(_read_mount_table())
    except Exception as exc:
        logger.warning("The mount table could not be read for the USB copy: %s", exc)
        return None
    override, corrupt = storage_override.get_storage_override_or_fallback()
    if corrupt:
        return None
    disks = [_Disk(node, table) for node in tree.get("blockdevices") or []
             if isinstance(node, dict) and node.get("type") == "disk"]
    return disks, override


def _named_by_override(part: dict, override: Optional[str]) -> bool:
    """Whether the override names this partition: its mountpoint name, as the administrator's mount gives
    it, is at or above the override root."""
    if not override:
        return False
    named_at = os.path.join(os.path.normpath(str(MOUNT_BASE)), mount_name(part.get("label"), part.get("name") or ""))
    return _at_or_below(override, named_at) or _at_or_below(os.path.realpath(override), named_at)


def _disk_may_take_a_copy(disk: _Disk, override: Optional[str], allowed: Optional[dict] = None) -> bool:
    """Rules 1 to 4 for a whole disk."""
    return (disk.node.get("tran") == "usb" and disk.all_part() and not disk.in_use(allowed)
            and not any(_named_by_override(p, override) for p in disk.partitions))


def _fat(part: dict) -> bool:
    """Rule 5."""
    return part.get("fstype") in FILE_SYSTEMS and bool(DEVICE_RE.match(f"/dev/{part.get('name')}"))


def _entry(part: dict) -> dict:
    return {"name": part["name"], "label": part.get("label") or None, "size": _size(part.get("size")),
            "fstype": part.get("fstype"), "free_bytes": None}


def eligible_drives() -> list:
    """Every partition a copy may go to, as {name, label, size, fstype, free_bytes}: the rule in the module docstring.

    `size` is in bytes. `free_bytes` is always None: an offered drive is not
    mounted, so its free space cannot be read.
    """
    read = _disks()
    if read is None:
        return []
    disks, override = read
    offered = []
    for disk in disks:
        if not _disk_may_take_a_copy(disk, override):
            continue
        offered += [_entry(p) for p in disk.partitions if _fat(p)]
    return sorted(offered, key=lambda d: d["name"])


def _mounted_as_the_job(job) -> bool:
    """The rule again once the helper has mounted, with one exception: the job's partition has exactly the
    job's mountpoint. It must also carry the label, size and file system it had at the request."""
    read = _disks()
    if read is None:
        return False
    disks, override = read
    for disk in disks:
        part = next((p for p in disk.partitions if p.get("name") == job.device), None)
        if part is None:
            continue
        return (_disk_may_take_a_copy(disk, override, allowed={job.device: {job.mountpoint}})
                and _fat(part) and _same_drive(job.drive, _entry(part)))
    return False


# The file systems whose kernel drivers keep a file's pages in the page cache, which _drop_cache drops.
KERNEL_FILE_SYSTEMS = frozenset({"vfat", "exfat"})


def _mounted_file_system(device: str, mountpoint: str) -> Optional[str]:
    """The type the kernel's mount table gives `/dev/<device>` at `mountpoint`; None when there is no such line.

    lsblk's FSTYPE names the format on the drive (`exfat` also for a drive
    exfat-fuse mounted); the mount table names the driver that mounted it
    (`fuseblk` for a FUSE driver).
    """
    try:
        text = _read_mount_table()
    except OSError:
        return None
    where = os.path.normpath(mountpoint)
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 3 and fields[0] == f"/dev/{device}" and os.path.normpath(_unescape(fields[1])) == where:
            return fields[2]
    return None


def _find(device: str) -> Optional[dict]:
    if not isinstance(device, str):
        return None
    return next((d for d in eligible_drives() if d["name"] == device), None)


def _same_drive(a: dict, b: Optional[dict]) -> bool:
    return b is not None and all(a.get(k) == b.get(k) for k in ("name", "label", "size", "fstype"))
