"""The /system routes that manage storage: drives, mounts, the projects directory and the offsite upload run.

GET /storage, GET /storage/freeable, POST /offsite/upload-run,
GET /storage/devices, POST and DELETE /storage/mount, and POST and DELETE
/storage/activate. Every privileged command goes through the system helper
(app.core.system_helper.HELPER); drives are mounted under _MOUNT_BASE,
which app.api.system_offsite also reads from here.

The handlers are registered on the router in app.api.system, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_system_storage_helper.py tests/unit/test_storage_reserve_and_freeable.py
tests/unit/test_upload_run_now.py tests/unit/test_adopt_repair.py

Version: 0.5.0
"""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_db_dependency
from app.models.user import User
# Single root-privileged entry point installed (root-owned, sudoers-whitelisted)
# by the superproject setup. All privileged shell-outs go through this helper
# rather than raw mount/umount/mkdir/chown; see /etc/sudoers.d/captua-system-helper.
# The path is app.core.system_helper's, which the pairing restart also uses.
from app.core.system_helper import HELPER
from app.api.system_access import allow_admin, allow_contributor, allow_read_only, logger
from app.api.system_testing import _refuse_usb_copy_drive


# ---------------------------------------------------------------------------
# Storage management
# ---------------------------------------------------------------------------

# Partitions mounted here are OS-critical and must never be offered as storage
_PROTECTED_MOUNTPOINTS = {"/", "/boot", "/boot/firmware"}


# Filesystem types we're willing to use for storage
_USABLE_FSTYPES = {"ext4", "ext3", "ext2", "vfat", "exfat", "ntfs", "btrfs", "xfs", "f2fs"}


# Strict allowlist for device paths accepted by mount/activate endpoints
_DEVICE_RE = re.compile(r"^/dev/(sd[a-z][0-9]+|mmcblk[0-9]+p[0-9]+|nvme[0-9]+n[0-9]+p[0-9]+)$")


# Base directory of the mount points Captua manages (pi user owns this)
_MOUNT_BASE = Path("/var/lib/captua/mounts")


def _parse_lsblk() -> list[dict]:
    """Return a flat list of partition dicts from lsblk JSON output."""
    result = subprocess.run(
        ["lsblk", "-J", "-o", "NAME,SIZE,FSTYPE,MOUNTPOINT,LABEL,RM,TYPE"],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode != 0:
        return []

    data = json.loads(result.stdout)
    partitions: list[dict] = []

    def _walk(devices: list[dict]) -> None:
        for dev in devices:
            if dev.get("type") == "part":
                mountpoint = dev.get("mountpoint") or None
                # Skip OS-critical partitions
                if mountpoint in _PROTECTED_MOUNTPOINTS:
                    if "children" in dev:
                        _walk(dev["children"])
                    continue
                fstype = dev.get("fstype") or None
                # Skip partitions with filesystems we can't use (e.g. swap)
                if fstype and fstype not in _USABLE_FSTYPES:
                    if "children" in dev:
                        _walk(dev["children"])
                    continue
                partitions.append({
                    "name":       dev["name"],
                    "path":       f"/dev/{dev['name']}",
                    "size":       dev.get("size") or "",
                    "fstype":     fstype,
                    "mountpoint": mountpoint,
                    "label":      dev.get("label") or None,
                    "removable":  bool(dev.get("rm", False)),
                    "type":       dev.get("type") or "part",
                })
            if "children" in dev:
                _walk(dev["children"])

    _walk(data.get("blockdevices", []))
    return partitions


def _require_captua_mount(target: Path, message: str) -> None:
    """HTTPException 400 unless `target` resolves under _MOUNT_BASE: a path Captua mounted."""
    try:
        target.resolve().relative_to(_MOUNT_BASE.resolve())
    except ValueError:
        raise HTTPException(status_code=400, detail=message) from None


class MountRequest(BaseModel):
    device: str  # e.g. /dev/sda2


class ActivateStorageRequest(BaseModel):
    path: str  # mountpoint to use as storage root, e.g. /media/pi/data


def get_storage_info(current_user: User = Depends(allow_read_only)):
    """Return current projects path and disk usage figures.

    The default root is created if it is missing. An override root never is:
    when it is missing or not on a mounted drive (see
    storage_override.override_root_problem) the response says available:false
    and gives the reason in unavailable_reason, which is null otherwise.

    `reserve_bytes` is the space Captua keeps for its own work
    (settings.STORAGE_RESERVE_GB, storage_override.refuse_below_storage_reserve),
    and `usable_free_bytes` the free space above it, never below 0; 0 when
    the figures cannot be read. `temporary_full_size` counts the files of
    freed images fetched at full size for a day (app.core.full_size_fetch),
    `files` and `bytes`; they are part of `used_bytes`.
    """
    from app.core import full_size_fetch
    from app.core.config import settings
    from app.core.storage_override import (
        get_storage_override_or_fallback, projects_root_usage, storage_reserve_bytes)

    # A corrupt override reverts to internal storage; override_invalid flags the fallback for a UI warning.
    override, override_invalid = get_storage_override_or_fallback()
    projects_path = settings.projects_dir

    def unavailable(reason: str) -> dict:
        return {
            "projects_path":      str(projects_path),
            "is_override":        override is not None,
            "override_invalid":   override_invalid,
            "total_bytes":        0,
            "used_bytes":         0,
            "free_bytes":         0,
            "available":          False,
            "unavailable_reason": reason,
            "reserve_bytes":      reserve,
            "usable_free_bytes":  0,
            "temporary_full_size": {"files": 0, "bytes": 0},
        }

    reserve = storage_reserve_bytes(settings)
    usage, problem = projects_root_usage(settings)
    if usage is None:
        return unavailable(problem)

    return {
        "projects_path":      str(projects_path),
        "is_override":        override is not None,
        "override_invalid":   override_invalid,
        "total_bytes":        usage.total,
        "used_bytes":         usage.used,
        "free_bytes":         usage.free,
        "available":          True,
        "unavailable_reason": None,
        "reserve_bytes":      reserve,
        "usable_free_bytes":  max(0, usage.free - reserve),
        "temporary_full_size": full_size_fetch.usage(),
    }


def list_freeable_volumes(
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency),
):
    """The real volumes freeing is on offer for, largest first, with what freeing each would remove.

    From the database only (app.core.offsite_freeable.freeable_volumes): no
    call to the bucket and no file read. `mode_allows` is false in offline
    mode, where freeing is refused (`off_in_this_mode`). A volume with a
    record that sending to review would send is left out, and counted in
    `volumes_with_unsent_records`; an open missing record and a record
    prepared for a retake do not count.
    """
    from app.core.offsite_freeable import freeable_volumes

    return freeable_volumes(db)


UPLOAD_RUN_ACTION = "offsite_upload_run_requested"


UPLOAD_RUN_REFUSALS = {
    "offsite_not_configured": "The offsite copy of the image files is not configured on this unit.",
    "off_in_this_mode": "In the unit's current mode, Captua copies nothing offsite.",
    "offsite_held": "The offsite hold is in place, so Captua copies nothing offsite until it is removed.",
    "upload_not_scheduled": "The offsite copy is configured, but its schedule is not running in this backend.",
    "upload_running": "Captua is already copying the image files offsite.",
}


def start_offsite_upload_run(
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency),
):
    """Start a run of the offsite image upload now, instead of at the end of its interval.

    For the administrator and the operator, who open Settings > Storage.
    The run is the schedule's own (app.core.image_upload,
    ImageUploadScheduler.run_now): the same worker, the upload and then the
    Fisqua send pass, so no second run ever starts beside one going. 202
    {status: "started"}, logged `offsite_upload_run_requested` with who
    asked. Otherwise 409 {code, message} and nothing is started:
    `offsite_not_configured`, `off_in_this_mode` (offline mode,
    app.core.unit_mode.offsite_on), `offsite_held` (the hold file exists),
    `upload_not_scheduled` (configured, but no schedule runs in this
    process), `upload_running` (a run is going; GET /system/catalogue-backup
    shows it as `images.running`).
    """
    from app.core import audit, image_upload_keys, image_upload_schedule, offsite_hold, unit_mode

    def refuse(code: str) -> HTTPException:
        return HTTPException(status_code=409, detail={"code": code, "message": UPLOAD_RUN_REFUSALS[code]})

    if not image_upload_keys.is_enabled():
        raise refuse("offsite_not_configured")
    if not unit_mode.offsite_on(db):
        raise refuse(unit_mode.OFF_STATUS)
    if offsite_hold.is_held():
        raise refuse("offsite_held")
    outcome = image_upload_schedule.image_upload_scheduler.run_now()
    if outcome == image_upload_schedule.RUN_NOT_SCHEDULED:
        raise refuse("upload_not_scheduled")
    if outcome == image_upload_schedule.RUN_RUNNING:
        raise refuse("upload_running")
    audit.log_event(db, level="INFO", category="system", action=UPLOAD_RUN_ACTION,
                    actor=current_user.username, detail="offsite image upload run started on request")
    return {"status": "started"}


def list_storage_devices(current_user: User = Depends(allow_admin)):
    """List removable / non-OS partitions available for use as storage."""
    try:
        return _parse_lsblk()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"lsblk failed: {exc}") from exc


def mount_device(
    body: MountRequest,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Mount an unmounted partition via the captua-system-helper (no polkit/D-Bus).

    Requires /etc/sudoers.d/captua-system-helper to grant the service user
    passwordless sudo for /usr/local/bin/captua-system-helper. The helper adds the
    uid/gid options for vfat/exfat itself and always mounts nosuid,nodev. This
    is set up by the superproject installer.

    The mounts root is root-owned and the helper is its only writer: the backend
    just decides the mountpoint *name*; the helper creates the directory and
    removes it again if the mount fails.

    409 `usb_copy_running` while a testing volume's USB copy holds the device
    or the mountpoint (app.core.usb_copy).
    """
    if not _DEVICE_RE.match(body.device):
        raise HTTPException(status_code=400, detail="Invalid device path.")
    _refuse_usb_copy_drive(device=body.device)

    # Look up device info so we can build a labelled mount point
    partitions = _parse_lsblk()
    dev_info = next((p for p in partitions if p["path"] == body.device), None)
    if dev_info is None:
        raise HTTPException(status_code=404, detail="Device not found.")
    if dev_info.get("mountpoint"):
        return {"mountpoint": dev_info["mountpoint"], "message": "Device is already mounted."}

    # Build a safe mount point name under the data directory (/var/lib/captua). The mounts root is
    # root-owned; the helper creates the directory itself (and removes it if the
    # mount fails), so we don't mkdir here.
    label = dev_info.get("label") or dev_info["name"]
    safe  = re.sub(r"[^a-zA-Z0-9_\-]", "_", label)[:32]
    mountpoint = _MOUNT_BASE / safe
    _refuse_usb_copy_drive(path=mountpoint)

    # Mount through the privileged helper. It handles fstype-specific options
    # (uid/gid for vfat/exfat) and always mounts nosuid,nodev, so we don't build
    # -o options here.
    cmd = ["sudo", HELPER, "mount", body.device, str(mountpoint)]

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "Unknown error while mounting."
        raise HTTPException(status_code=500, detail=detail)

    from app.core.audit import log_event
    log_event(db, level="INFO", category="system", action="storage_mount",
              actor=current_user.username, subject=body.device,
              detail=str(mountpoint))

    return {"mountpoint": str(mountpoint), "message": f"Mounted at {mountpoint}"}


class UnmountRequest(BaseModel):
    mountpoint: str


def unmount_device(
    body: UnmountRequest,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Safely unmount a partition that Captua mounted.

    If the unmounted path is currently the active storage override, the override
    is cleared automatically so the backend falls back to its default path.

    The helper removes the (root-owned) mountpoint directory after a successful
    umount, so no cleanup happens here.

    409 `usb_copy_running` while a testing volume's USB copy holds the mountpoint.
    409 `adoption_running` or `adoption_unfinished` while an adoption is
    running or unfinished, for every drive (adopt_journal.storage_switch_guard).
    """
    from app.core.storage_override import get_storage_override, clear_storage_override, StorageOverrideError
    from app.core.audit import log_event

    target = Path(body.mountpoint)

    # Only allow unmounting paths we own - must be under _MOUNT_BASE
    _require_captua_mount(target, "Only paths Captua mounted can be unmounted.")
    _refuse_usb_copy_drive(path=target)

    # No drive is unmounted while an adoption is running or unfinished
    # (app.core.adopt_journal.storage_switch_guard), for the whole unmount:
    # the umount below is bounded by its timeout.
    from app.core.adopt_journal import storage_switch_guard

    with storage_switch_guard():
        # If this mountpoint (or a subpath) is the active storage override, clear it first, so the backend doesn't try to write to a stale path
        override_cleared = False
        try:
            override = get_storage_override()
        except StorageOverrideError:
            # Override file is corrupt; clear it defensively rather than leave it behind.
            clear_storage_override()
            override = None
            override_cleared = True
        else:
            if override and Path(override).resolve().is_relative_to(target.resolve()):
                clear_storage_override()
                override_cleared = True

        result = subprocess.run(
            ["sudo", HELPER, "umount", str(target)],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode != 0:
            # Restore the override if umount failed (best-effort)
            if override_cleared and override:
                from app.core.storage_override import set_storage_override
                set_storage_override(override)
            detail = result.stderr.strip() or result.stdout.strip() or "Unknown error while unmounting."
            raise HTTPException(status_code=500, detail=detail)

        log_event(db, level="INFO", category="system", action="storage_unmount",
                  actor=current_user.username, subject=str(target))

        msg = "Device unmounted successfully."
        if override_cleared:
            msg += " Storage reverted to the default."
        return {"message": msg, "override_cleared": override_cleared}


def _check_activation_target(target: Path, conflict: Optional[str]) -> None:
    """400 for a target that does not exist, is not a directory or is not on a mounted drive, or for a drive
    with both projects folders."""
    if not target.exists():
        raise HTTPException(status_code=400, detail="The path does not exist.")
    if not target.is_dir():
        raise HTTPException(status_code=400, detail="The path is not a directory.")
    # The same test every writer applies to the stored root (see
    # storage_override.override_root_problem), applied to the target before
    # anything is created in it: a directory on the root filesystem is on the
    # SD card, as an empty mount point with no drive mounted is.
    from app.core.storage_override import override_root_problem
    if override_root_problem(target):
        raise HTTPException(status_code=400, detail="The path is not on a mounted drive.")

    if conflict:
        raise HTTPException(status_code=400, detail=conflict)


def _make_projects_dir(target: Path, projects_path: Path) -> bool:
    """Create captua-projects when it is the one to use and is absent; whether the helper must create it instead.

    A clearly-labelled subdirectory, so files aren't dumped into the root.
    These checks guard against what the request asks for and what is on
    the drive; they do not defend against code already running as pi
    changing the drive between the steps (pi has full sudo on a unit, so
    such code is already root). The helper validates the arguments
    passed here on the same terms. Creating a folder never makes two: only captua-projects is ever created,
    with a plain mkdir that fails if it exists, and a dtk-projects
    present right after it removes the new captua-projects and refuses;
    dtk-projects is used only if it exists.
    """
    from app.core.storage_override import (
        NEW_PROJECTS_DIR_NAME, PROJECTS_DIR_CHANGED_MESSAGE, PROJECTS_DIR_CONFLICT_MESSAGE, PROJECTS_DIR_NAMES,
    )

    if projects_path.name == NEW_PROJECTS_DIR_NAME and not os.path.lexists(projects_path):
        try:
            # Works directly when the filesystem is mounted with uid/gid options (exfat/vfat)
            # or when the pi user already owns the mount root.
            os.mkdir(projects_path)
        except PermissionError:
            # ext4 / ext2 partitions freshly formatted have a root-owned filesystem root:
            # the helper creates the folder.
            return True
        except FileExistsError:
            raise HTTPException(status_code=409, detail=PROJECTS_DIR_CHANGED_MESSAGE)
        else:
            if any(os.path.lexists(target / name) for name in PROJECTS_DIR_NAMES
                   if name != NEW_PROJECTS_DIR_NAME):
                try:
                    os.rmdir(projects_path)
                except OSError:
                    logger.warning("Could not remove the new %s beside the other projects folder", projects_path)
                raise HTTPException(status_code=400, detail=PROJECTS_DIR_CONFLICT_MESSAGE)
    elif not projects_path.is_dir():
        raise HTTPException(status_code=409, detail=PROJECTS_DIR_CHANGED_MESSAGE)
    return False


def _prepare_projects_dir(projects_path: Path) -> None:
    """Have the helper create captua-projects or take the existing folder; 500 when it fails.

    The helper hands ownership to the invoking user (the path must end in
    captua-projects or dtk-projects, and it refuses a drive with both, as
    projects_dir_on_drive does).
    """
    r1 = subprocess.run(
        ["sudo", HELPER, "prepare-projects", str(projects_path)],
        capture_output=True, text=True, timeout=10,
    )
    if r1.returncode != 0:
        detail = r1.stderr.strip() or "Error creating the directory."
        raise HTTPException(status_code=500, detail=f"Cannot create the directory: {detail}")


def _confirm_projects_dir(target: Path, projects_path: Path) -> None:
    """400 or 409 unless the folder seen now is still the drive's one projects folder, a directory, and writable."""
    from app.core.storage_override import (
        PROJECTS_DIR_CHANGED_MESSAGE, PROJECTS_DIR_UNWRITABLE_MESSAGE, ProjectsDirConflict, projects_dir_on_drive,
    )

    # Only a folder seen now, after the helper, is stored: still the drive's
    # one projects folder, and a directory.
    try:
        seen = projects_dir_on_drive(target)
    except ProjectsDirConflict as e:
        raise HTTPException(status_code=400, detail=str(e))
    if seen != projects_path or not projects_path.is_dir():
        raise HTTPException(status_code=409, detail=PROJECTS_DIR_CHANGED_MESSAGE)
    # The helper changes the owner and no mode, so a folder whose mode
    # denies its owner writes is still unwritable after it.
    if not os.access(projects_path, os.W_OK | os.X_OK):
        raise HTTPException(status_code=409, detail=PROJECTS_DIR_UNWRITABLE_MESSAGE)


def activate_storage(
    body: ActivateStorageRequest,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Set a mounted path as the active projects storage root.

    409 `adoption_running` while an adoption, its recovery or its repair is
    running, and `adoption_unfinished` while an adoption's journal exists
    (app.core.adopt_journal.storage_switch_guard), checked first.
    409 `usb_copy_running` for a path at or below the mountpoint of a running
    testing volume's USB copy (app.core.usb_copy).
    """
    from pathlib import Path
    from app.core.storage_override import set_storage_override
    from app.core.audit import log_event

    from app.core.adopt_journal import storage_switch_guard

    from app.core.storage_override import NEW_PROJECTS_DIR_NAME, ProjectsDirConflict, projects_dir_on_drive

    # The resulting projects root is the drive's projects folder
    # (projects_dir_on_drive: captua-projects or dtk-projects, whichever
    # exists; captua-projects when neither does). A drive with both is refused
    # below, after the guard, which then names captua-projects. Not while an
    # adoption is running or unfinished, unless that root is the one the
    # unfinished adoption's files are on (app.core.adopt_journal.storage_switch_guard).
    try:
        projects_path = projects_dir_on_drive(Path(body.path))
        conflict = None
    except ProjectsDirConflict as e:
        projects_path = Path(body.path) / NEW_PROJECTS_DIR_NAME
        conflict = str(e)
    with storage_switch_guard(projects_path):
        target = Path(body.path)
        _refuse_usb_copy_drive(path=target)
        _check_activation_target(target, conflict)
        need_helper = _make_projects_dir(target, projects_path)
        # A folder the backend's own user cannot write into, under either name,
        # is handed to it by the helper too.
        if not need_helper and not os.access(projects_path, os.W_OK | os.X_OK):
            need_helper = True
        if need_helper:
            _prepare_projects_dir(projects_path)
        _confirm_projects_dir(target, projects_path)

        set_storage_override(str(projects_path))

        log_event(db, level="INFO", category="system", action="storage_activated",
                  actor=current_user.username, subject=str(projects_path))

        return {"projects_path": str(projects_path), "message": "Active storage updated."}


def reset_storage(
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Revert to the default DATA_DIR/projects storage path.

    409 `adoption_running` or `adoption_unfinished` as for POST /storage/activate.
    """
    from app.core.storage_override import clear_storage_override
    from app.core.config import settings
    from app.core.audit import log_event

    from app.core.adopt_journal import storage_switch_guard

    # The resulting projects root is the default one. Not while an adoption
    # is running or unfinished, unless that is the root the unfinished
    # adoption's files are on (app.core.adopt_journal.storage_switch_guard).
    with storage_switch_guard(settings.default_projects_dir):
        clear_storage_override()

    log_event(db, level="INFO", category="system", action="storage_reset",
              actor=current_user.username)

    from app.core.storage_override import get_storage_override  # should be None now
    return {"projects_path": str(settings.projects_dir), "message": "Reverted to the default storage."}
