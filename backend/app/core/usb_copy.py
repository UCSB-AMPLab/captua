"""Copies to a USB drive: a testing volume's pictures (NEH-391), and a person's quick-scan pictures (NEH-354).

One job, one slot on the unit, two sources. A job takes a source, which
says what is read and how, and a folder name; everything about the drive
(which drives are offered, the mount, the free space, the writing, the
unmount) is the same for both. The rules below are the testing volume's
copy; "A quick scan's copy" at the end says what differs for the other
source.

What holds:

* Which drives are offered: eligible_drives(), and nothing else. A
  partition is offered only when all of these hold, and nothing else is
  ever offered:
  1. its disk's transport is USB;
  2. every node of that disk's lsblk tree other than the disk itself is of
     TYPE `part`, and no partition has children: a disk with any other
     node at any depth (`crypt`, `lvm`, `raid*`, `mpath`, `loop`, a
     partition with children) is not offered at all;
  3. no node of that disk, the disk node or any partition, has a
     mountpoint in lsblk's column (`[SWAP]` included) or in the kernel's
     mount table (MOUNT_TABLE, read since lsblk reports one mountpoint per
     device): a disk with anything of it in use anywhere is not offered at
     all;
  4. no partition of that disk is the one the storage override names (its
     mountpoint name, as the administrator's mount gives it, at or above
     the override root), mounted or not;
  5. the partition's own file system is vfat or exFAT and its name matches
     the helper's device pattern;
  6. lsblk, the mount table and the override file could all be read.
  vfat and exFAT hold no symbolic links and are mounted by the helper with
  the backend's uid and gid, so every file the copy creates belongs to the
  backend's user and no path on the drive leads elsewhere.
* The device a request names is matched against that list when the
  request arrives, and again when the job starts, where it must be the
  same drive (name, label, size and file system as at the request). A
  command receives only the matched entry's name and the mountpoint the
  job builds, never the request's string.
* One copy at a time on the unit (`usb_copy_busy`). For its whole run the
  job holds its volume with export_jobs.hold_for_copy, so a request that
  takes hold_for_file_changes on the volume is refused with a 409: a move
  of its records, a move to another project, a re-parent, a rename, a
  record's delete and an image's delete. The copy reads the images current
  when it starts; an image's delete takes the hold while a copy holds its
  volume whether the image is current or not, so an image a retake
  supersedes during the copy stays until the copy ends. A purge, a
  clear or the testing account's delete leaves the volume and counts it as
  skipped (app.core.testing_space_purge.purge_volume). A volume a purge has
  marked takes no copy. The drive and its mountpoint are the copy's while
  it runs: the administrator's storage routes refuse them
  (`usb_copy_running`, UsbCopyRegistry.holds_drive).
* What is read: the files the volume's current image rows name, never a
  listing of a directory. For each row, its master; for a master that is
  not RAW, its `.raw` raw buffer when present (app.core.paths.raw_sidecar_of),
  probed only once its path has passed the check below; and, when at least
  one current master's suffix is neither `.jpg` nor `.jpeg` (casefolded),
  each RAW master's `_preview.jpg` (app.core.paths.preview_sidecar_of).
  Previews are made only for RAW masters, so a volume of JPEG masters has
  none to copy. Each file must lie at `<projects root>/<the volume's
  stem>/captures/<name>` or `.../previews/<name>` and pass
  testing_space_files._testing_place (inside a testing directory of a readable
  known root, no symlink below the root); anything else is counted
  `outside` and never opened or probed. A file whose lstat is not a regular
  file is counted `not_regular`, and so is one that opens as something
  else; one absent at lstat or at open is counted `missing`. Any other
  error opening or reading a source fails the job (`usb_read`). Sources are
  opened read-only with O_NOFOLLOW. Nothing on the unit is written,
  renamed or deleted.
* The names: the stored ones. A testing volume's stem is the testing
  prefix and six or more digits (testing_space.series_stem); a capture's
  names are `<stem>-img_<nnnn>_c<n><suffix>` (app.core.capture_naming)
  with the suffix the capture backend writes (`.jpg`, `.cr2`, `.dng` and
  the like), an upload's suffix is one of app.api.records._UPLOAD_SUFFIXES,
  a preview ends in `_preview.jpg` and a raw buffer in `.raw`. So the
  characters are ASCII letters, digits, `-`, `_` and `.`, none of which
  vfat or exFAT forbids. Every name is checked against FAT_NAME before any
  file is opened, and two names equal once casefolded are refused too,
  since both file systems treat them as one name: `usb_name`, never a
  rename.
* What is written: one new folder per copy, `<stem>_<YYYYMMDD-HHMMSS>` in
  UTC (_now, read when the copy is asked for), created with an exclusive
  mkdir, with `captures/` and `previews/` in it as needed; a folder of
  that name already on the drive fails the job (`usb_exists`). Its real
  path must lie inside the mountpoint's. Each file is written to
  `<name>.part`, created exclusively (O_EXCL), flushed with fsync and
  renamed to its name; a `.part` or a final name that already exists in
  the new folder fails the job (`usb_write`). Before writing, the free
  space must hold every file rounded up to the drive's allocation unit
  (_allocation_unit) plus FREE_MARGIN_BYTES (`usb_full`); ENOSPC or
  EDQUOT while writing is `usb_full` too, any other write error
  `usb_write`. The only file the job ever unlinks is the `.part` it
  created and is writing when it fails.
* The drive is always mounted by the job, at MOUNT_BASE/<its name as the
  administrator's mount names it>. Once the helper has mounted it, the
  rule is applied again with one exception, that the job's partition has
  exactly the job's mountpoint (every other node of its disk still
  unmounted, the tree still all `part`), and the device must carry the
  label, size and file system it had at the request; otherwise nothing is
  written and the job fails `usb_not_eligible`. Once the helper has mounted it the job attempts
  exactly one unmount, after fsyncing its folders and calling
  os.sync(). Before that unmount the storage override is read again: when
  it lies at or below the mountpoint, or cannot be read, the drive is left
  mounted and the job reports `usb_unmount`, as it does for an unmount
  that fails. It is never retried.
* Restart: jobs live in memory, as exports do. A copy cut by a restart
  leaves its folder on the drive, with `.part` files in it, and the drive
  mounted. Nothing unmounts a drive at start: the backend cannot know who
  mounted it. A mounted drive is not offered, so it takes a copy again
  once it has been unmounted (DELETE /system/storage/mount) or plugged in
  again; that copy writes a new folder and leaves the cut one as it is.

A quick scan's copy (app.core.quick_scan_usb.UsbSource, started with
UsbCopyRegistry.start_source):

* What is read: the pictures the session's rows name when the job starts,
  read under the session's row lock together with the session's revision,
  each opened through the session's folder with O_NOFOLLOW
  (app.core.quick_scan's descriptor chain), never by a path. A picture that
  does not open as a regular file through it (missing, replaced by a
  symlink, unreadable) fails the job (`usb_read`): nothing is skipped and
  counted, as a testing volume's copy does, since a copy that lacks a
  picture must not lead to its removal.
* What is written: one folder named after the session's start in the
  unit's time zone, `quick-scan_<YYYYMMDD-HHMMSS>`, holding the pictures
  renumbered from 0001 in their order, as the ZIP does. When the drive
  already holds a folder of that name (an earlier copy of the same
  session), the next free name of `<folder>-2` to `<folder>-20` is made
  instead, each with an exclusive mkdir; when all are taken the job fails
  `usb_exists`.
* Verification (`verify`). After each file has been written, fsynced and
  renamed, it is opened again on the drive, posix_fadvise(POSIX_FADV_DONTNEED)
  is called on it (the written file's descriptor is given the same call
  after its fsync), and it is read whole; its SHA-256 must equal the one
  stored when the picture was taken (`usb_verify` otherwise). What the call
  does and does not guarantee is in _drop_cache. The status says
  `verified` once every picture passed.
* What counts as collected: the job ended with every picture written,
  verified, the folders fsynced, and the drive unmounted by the job. Only
  then, still in the job's thread, is removal tried
  (app.core.quick_scan_usb.remove_after_usb_copy): under the session's row
  lock the revision must be the one read when the copy began and the rows
  the ones copied, with the same digests, and no capture may be in flight;
  the removal itself is remove_session. Any failure of the copy,
  `usb_unmount` included, removes nothing; a session that changed during
  the copy is reported as copied, with nothing removed (`kept`).
* The job drives no camera and holds none: it does not take the camera
  hold or the in-flight capture mark, and is not counted as camera work.
  It is counted as unit_activity.FILE_COPY from the moment it takes the
  slot until its thread ends, so a restart is refused meanwhile and a
  pending restart refuses the copy (503 `backend_restarting`). A capture or
  a deletion during the copy is allowed, and only prevents the removal.
* The log: `quick_scan_usb_copy_started` and `quick_scan_usb_copy_ended`,
  with the session's owner as the subject; a removal is logged by
  remove_session as `quick_scan_collected_usb`.

The helper is reached through _run_helper only, as `sudo
/usr/local/bin/captua-system-helper mount <device> <mountpoint>` and `...
umount <mountpoint>`, the verbs and arguments the installed helper takes;
lsblk through _run_lsblk only; the free space, the allocation unit, the
clock and the job's thread through _free_bytes, _allocation_unit, _now and
_start_thread; the page cache through _drop_cache.

Vers

The copy is split by concern. This module holds the codes and messages,
the failures, the drive's measures, the clock and the thread, the
read-back, what is copied (_VolumeSource) and the job itself (_work). The
rest is in sibling modules:

  usb_drives          which drives are offered (eligible_drives), lsblk,
                      the helper (_run_helper) and the kernel's mount table
  usb_copy_registry   the one slot on the unit and the jobs' registry
                      (usb_copies)

Every part logs under the name app.core.usb_copy.

Its tests are in backend/tests/unit (test_usb_copy_branches.py,
test_testing_space_usb.py, test_quick_scan_usb.py); run them with pytest
from backend/.

Version: 0.5.0
"""

from __future__ import annotations

import errno
import logging
import os
import re
import stat
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.core.usb_drives import (
    KERNEL_FILE_SYSTEMS, _at_or_below, _find, _mounted_as_the_job, _mounted_file_system,
    _same_drive,
)
from app.core import usb_drives

logger = logging.getLogger(__name__)

# The free space a copy leaves on the drive beyond the bytes it writes.
FREE_MARGIN_BYTES = 64 * 1024 * 1024
# The bytes read and written at a time.
CHUNK = 1024 * 1024

# A name vfat and exFAT both hold: ASCII letters, digits, `-`, `_`, `.`, 1 to 255 characters, not
# beginning or ending with a dot.
FAT_NAME = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,253}[A-Za-z0-9_-]$|^[A-Za-z0-9_-]$")
_JPEG_SUFFIXES = frozenset({".jpg", ".jpeg"})
_SUBDIRS = ("captures", "previews")
_FULL_ERRNOS = frozenset({errno.ENOSPC, errno.EDQUOT})

# Failure codes.
USB_NOT_ELIGIBLE = "usb_not_eligible"
USB_COPY_BUSY = "usb_copy_busy"
USB_COPY_RUNNING = "usb_copy_running"
USB_MOUNT = "usb_mount"
USB_FULL = "usb_full"
USB_WRITE = "usb_write"
USB_READ = "usb_read"
USB_NAME = "usb_name"
USB_EXISTS = "usb_exists"
USB_UNMOUNT = "usb_unmount"
USB_VOLUME_EMPTY = "usb_volume_empty"
USB_REAL_VOLUME = "usb_real_volume"
USB_VERIFY = "usb_verify"
USB_EMPTY = "usb_empty"
USB_UNVERIFIABLE = "usb_unverifiable"

MESSAGES = {
    USB_NOT_ELIGIBLE: "This drive cannot take a copy. Use a USB drive formatted FAT32 or exFAT.",
    USB_COPY_BUSY: "Another copy to a USB drive is running. Try again once it has finished.",
    USB_COPY_RUNNING: "Pictures are being copied to this drive. Try again once the copy has finished.",
    USB_MOUNT: "The drive could not be opened. Unplug it, plug it in again and try once more.",
    USB_FULL: "The drive does not have enough free space for this volume.",
    USB_WRITE: "Writing to the drive failed. The drive may have been unplugged or be faulty.",
    USB_READ: "A picture of this volume could not be read on the unit.",
    USB_NAME: "A file name of this volume cannot be used on the drive.",
    USB_EXISTS: "The drive already holds a folder of this name. Try again in a moment.",
    USB_UNMOUNT: "The copy could not close the drive. Do not unplug it; ask an administrator to unmount it.",
    USB_VOLUME_EMPTY: "This volume has no pictures to copy.",
    USB_REAL_VOLUME: "Only testing volumes are copied to a USB drive.",
    USB_VERIFY: "A picture read back from the drive does not match the one on the unit.",
    USB_EMPTY: "There are no pictures to copy.",
    USB_UNVERIFIABLE: "This drive is mounted in a way that does not let Captua check the copy on this unit.",
}


class UsbRefused(Exception):
    """A refusal with an HTTP status and a {code, message} detail."""

    def __init__(self, status: int, code: str, message: Optional[str] = None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message or MESSAGES[code]

    def detail(self) -> dict:
        return {"code": self.code, "message": self.message}


class _Failed(Exception):
    """A job's failure code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# A source raises it to fail the job with a code.
CopyFailed = _Failed


# ---------------------------------------------------------------------------
# The drive's measures, the clock and the thread, each behind one function
# ---------------------------------------------------------------------------

def _free_bytes(path) -> int:
    import shutil

    return shutil.disk_usage(path).free


def _allocation_unit(path) -> int:
    """The file system's allocation unit at `path`: statvfs's fragment size, or its block size."""
    vfs = os.statvfs(path)
    return int(vfs.f_frsize or vfs.f_bsize or 1)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _start_thread(target, args) -> None:
    threading.Thread(target=target, args=args, name="usb-copy", daemon=True).start()


def _drop_cache(fd: int) -> None:
    """Ask the kernel to drop the cached pages of a file on the drive, so that the next read goes to the drive.

    posix_fadvise(POSIX_FADV_DONTNEED) over the whole file. What it does on
    Linux, for the vfat and exfat drivers the helper's mount uses (both in
    the kernel, exfat from Linux 5.7; both keep file data in the page
    cache): it starts
    writeback of dirty pages without waiting for it, then drops the file's
    pages that are clean, not mapped and not locked. The copy calls it only
    after fsync has returned, so the file's pages are clean and nothing
    else maps them, and the read that follows reads the drive.

    What it does not guarantee:
    * It is advice. It returns 0 whether or not a page was dropped; a page
      under writeback, mapped or locked at that moment is kept and read
      from memory. Nothing tells the copy which happened.
    * It drops the file's pages only. A drive mounted through FUSE (the
      exfat-fuse driver, `fuseblk` in the mount table) reads through the
      block device's own cache, which this call does not touch, so the
      read-back can come from memory there.
    * The drive's own controller can answer a read from its internal
      cache; no call from the unit reaches that.
    A copy that verifies is therefore refused before anything is written
    unless the kernel's mount table gives the job's mountpoint the type
    `vfat` or `exfat` (_mounted_file_system, `usb_unverifiable`).
    So the read-back proves that the drive's driver holds the bytes and
    gave them back, and that nothing on the unit changed them; on a bench
    it must be checked that the bytes come from the device (the plan's
    section 6: time the read-back of a large file against the drive's read
    speed, or see `fincore` report no cached pages for it after the call,
    and see `findmnt` show `vfat` or `exfat`, not `fuseblk`).

    Where the call does not exist (macOS, in development) nothing is
    dropped and the read-back may come from memory; any error of the call
    fails the verification (`usb_verify`).
    """
    advise = getattr(os, "posix_fadvise", None)
    if advise is None:
        return
    try:
        advise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    except OSError as exc:
        logger.error("posix_fadvise failed on a file of a USB copy: %s", exc)
        raise _Failed(USB_VERIFY)


def _read_back(path: str, expected: str) -> None:
    """Read the file on the drive with its cached pages dropped first; _Failed(USB_VERIFY) unless its SHA-256 is `expected`."""
    import hashlib

    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        raise _Failed(USB_VERIFY)
    digest = hashlib.sha256()
    try:
        _drop_cache(fd)
        while True:
            try:
                chunk = os.read(fd, CHUNK)
            except OSError:
                raise _Failed(USB_VERIFY)
            if not chunk:
                break
            digest.update(chunk)
    finally:
        os.close(fd)
    if digest.hexdigest() != expected:
        raise _Failed(USB_VERIFY)

# ---------------------------------------------------------------------------
# What is copied
# ---------------------------------------------------------------------------

def _named(db, volume) -> list:
    """The masters of the volume's current image rows and, with previews, each RAW master's preview: [(path, is master)]."""
    from app.core.paths import is_raw_suffix, preview_sidecar_of
    from app.models.record import Record, RecordImage

    rows = (db.query(RecordImage.file_path)
            .join(Record, RecordImage.record_id == Record.id)
            .filter(Record.volume_id == volume.id, RecordImage.is_current.is_(True))
            .order_by(RecordImage.id).all())
    masters = [Path(fp) for (fp,) in rows if fp]
    with_previews = any(m.suffix.lower() not in _JPEG_SUFFIXES for m in masters)
    named = []
    for master in masters:
        named.append((master, True))
        if is_raw_suffix(master) and with_previews:
            named.append((preview_sidecar_of(master), False))
    return named


def _check_names(paths) -> None:
    """_Failed(USB_NAME) for a name FAT_NAME refuses, or two names in one folder equal once casefolded."""
    names = {}
    for path in paths:
        if not FAT_NAME.match(path.name):
            raise _Failed(USB_NAME)
        folded = (path.parent.name, path.name.casefold())
        if folded in names and names[folded] != path.name:
            raise _Failed(USB_NAME)
        names[folded] = path.name


def _placed(path, roots, stem):
    """(normalised path, path relative to `<stem>/`) when the path passes the check; None otherwise."""
    from app.core.testing_space_files import _testing_place

    norm, directory, refusal = _testing_place(path, roots)
    if refusal is not None or directory is None or os.path.basename(directory) != stem:
        return None
    rel = os.path.relpath(norm, directory)
    parts = rel.split(os.sep)
    if len(parts) != 2 or parts[0] not in _SUBDIRS:
        return None
    return norm, rel


def _sources(db, volume) -> tuple:
    """(files, skipped): [(source path, path relative to `<stem>/`, size)] to copy, and the counts skipped.

    _Failed(USB_NAME) for a name the drive cannot hold, checked on the
    stored names before any file is looked at.
    """
    from app.core.paths import is_raw_suffix, raw_sidecar_of
    from app.core.testing_space_files import _known_roots

    unique, seen = [], set()
    for path, is_master in _named(db, volume):
        key = os.path.normpath(os.path.abspath(str(path)))
        if key not in seen:
            seen.add(key)
            unique.append((Path(key), is_master))
    _check_names(p for p, _m in unique)

    roots = _known_roots()
    skipped = {"not_regular": 0, "outside": 0, "missing": 0}
    candidates = []
    for path, is_master in unique:
        placed = _placed(path, roots, volume.filename_stem)
        if placed is None:
            skipped["outside"] += 1
            continue
        candidates.append(placed)
        if is_master and not is_raw_suffix(path):
            buffer = raw_sidecar_of(path)
            key = os.path.normpath(os.path.abspath(str(buffer)))
            buffer_placed = _placed(buffer, roots, volume.filename_stem)
            if buffer_placed is not None and key not in seen and os.path.lexists(buffer_placed[0]):
                seen.add(key)
                candidates.append(buffer_placed)
    _check_names(Path(norm) for norm, _rel in candidates)
    return _regular_files(candidates, skipped), skipped


def _regular_files(candidates, skipped: dict) -> list:
    """[(path, relative path, size)] of the candidates that are regular files; `skipped` counts the rest."""
    files = []
    for norm, rel in candidates:
        try:
            st = os.lstat(norm)
        except FileNotFoundError:
            skipped["missing"] += 1
            continue
        except OSError:
            raise _Failed(USB_READ)
        if not stat.S_ISREG(st.st_mode):
            skipped["not_regular"] += 1
            continue
        files.append((norm, rel, st.st_size))
    return files


# ---------------------------------------------------------------------------
# The job
# ---------------------------------------------------------------------------

class _VolumeSource:
    """A testing volume's pictures, as the rules at the top of this module say; no verification, no removal."""

    kind = "testing_volume"
    verify = False
    # Not counted in unit_activity (see FILE_COPY there).
    activity = None
    empty = USB_VOLUME_EMPTY
    started_action = "testing_usb_copy_started"
    ended_action = "testing_usb_copy_ended"

    def __init__(self, volume_id: int, stem: str):
        self.volume_id = volume_id
        self.stem = stem

    def read(self, db, job) -> list:
        """[(source path, path relative to the folder, size, None)]; job.skipped counts what was left out."""
        from app.models.volume import Volume

        volume = db.get(Volume, self.volume_id)
        if volume is None:
            raise _Failed(USB_VOLUME_EMPTY)
        files, skipped = _sources(db, volume)
        job.skipped.update(skipped)
        db.rollback()
        return [(src, rel, size, None) for src, rel, size in files]

    def open(self, src: str) -> int:
        """The source opened read-only with O_NOFOLLOW; FileNotFoundError is counted missing by the caller."""
        return os.open(src, os.O_RDONLY | os.O_NOFOLLOW)

    def folder_names(self, folder: str) -> list:
        return [folder]

    def after(self, db, job) -> None:
        """Nothing is removed after a testing volume's copy."""

    def close(self) -> None:
        pass

    def subject(self, job) -> str:
        return self.stem

    def detail(self, job) -> str:
        return f"volume {self.volume_id} ({self.stem})"

    def end_detail(self, job) -> str:
        return ""

    def answer(self, job) -> dict:
        return {
            "job_id": job.id,
            "volume_id": job.volume_id,
            "state": job.state,
            "done": job.done,
            "total": job.total,
            "bytes_done": job.bytes_done,
            "bytes_total": job.bytes_total,
            "error": job.error,
            "message": MESSAGES.get(job.error) if job.error else None,
            "folder": job.folder,
            "drive": job.label or job.device,
            "skipped": dict(job.skipped),
            "unmounted": job.unmounted,
        }


class UsbCopyJob:
    def __init__(self, volume_id: Optional[int], stem: str, drive: dict, mountpoint: str, folder: str,
                 actor: str, source=None):
        self.id = uuid.uuid4().hex
        self.volume_id = volume_id
        self.stem = stem
        self.source = source if source is not None else _VolumeSource(volume_id, stem)
        self.drive = dict(drive)
        self.device = drive["name"]
        self.label = drive.get("label")
        self.mountpoint = mountpoint
        self.folder = folder
        self.actor = actor
        self.state = "queued"
        self.done = 0
        self.total = 0
        self.bytes_done = 0
        self.bytes_total = 0
        self.error: Optional[str] = None
        self.skipped = {"not_regular": 0, "outside": 0, "missing": 0}
        self.unmounted = False
        # Files read back from the drive with the digest expected (verify only).
        self.verified = 0
        self.created_at = time.time()
        self.finished_at: Optional[float] = None
        self.finished = threading.Event()

    def to_dict(self) -> dict:
        return self.source.answer(self)


def _log(db, job: UsbCopyJob, action: str, result: Optional[str], level: str = "INFO", extra: str = "") -> None:
    from app.core.audit import log_event

    detail = (f"{job.source.detail(job)}; drive {job.label or '-'} ({job.device})"
              + (f"; result {result}; files {job.done}/{job.total}" if result is not None else "") + extra)
    log_event(db, level=level, category="system", action=action, actor=job.actor, subject=job.source.subject(job),
              detail=detail)


def _fsync_dir(path: str) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _inside(path: str, top: str) -> bool:
    real, top = os.path.realpath(path), os.path.realpath(top)
    return real.startswith(top.rstrip(os.sep) + os.sep)


def _write_error(exc: OSError) -> _Failed:
    return _Failed(USB_FULL if exc.errno in _FULL_ERRNOS else USB_WRITE)


def _make_folders(mountpoint: str, folder: str, subdirs) -> list:
    """The new folder and its subfolders, each made with an exclusive mkdir; _Failed(USB_EXISTS) when the folder is there."""
    made = []
    for path in [folder] + [os.path.join(folder, s) for s in subdirs]:
        try:
            os.mkdir(path)
        except FileExistsError:
            raise _Failed(USB_EXISTS if path == folder else USB_WRITE)
        except OSError as exc:
            raise _write_error(exc)
        made.append(path)
        if not _inside(path, mountpoint):
            raise _Failed(USB_WRITE)
    return made


class _Part:
    """The `.part` a file is written to: its descriptor while open, and whether it is on the drive to be removed."""

    def __init__(self, path: str):
        self.path = path
        self.fd: Optional[int] = None
        self.created = False

    def create(self) -> None:
        """Created exclusively, never through a symlink; _Failed(USB_WRITE) when it is there."""
        try:
            self.fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        except FileExistsError:
            raise _Failed(USB_WRITE)
        except OSError as exc:
            raise _write_error(exc)
        self.created = True

    def seal(self, drop_cache: bool) -> None:
        """fsynced, its cached pages dropped when asked, and closed."""
        try:
            os.fsync(self.fd)
        except OSError as exc:
            raise _write_error(exc)
        if drop_cache:
            _drop_cache(self.fd)
        try:
            os.close(self.fd)
            self.fd = None
        except OSError as exc:
            raise _write_error(exc)

    def rename(self, dest: str) -> None:
        try:
            os.rename(self.path, dest)
        except OSError as exc:
            raise _write_error(exc)
        self.created = False

    def discard(self) -> None:
        """Closed and removed, as far as either can be."""
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        if self.created:
            try:
                os.unlink(self.path)
            except OSError:
                pass


def _pump(job: UsbCopyJob, in_fd: int, out_fd: int) -> None:
    """Every byte of in_fd written to out_fd, counted in job.bytes_done."""
    while True:
        try:
            chunk = os.read(in_fd, CHUNK)
        except OSError:
            raise _Failed(USB_READ)
        if not chunk:
            break
        view = memoryview(chunk)
        while view:
            try:
                written = os.write(out_fd, view)
            except OSError as exc:
                raise _write_error(exc)
            view = view[written:]
            job.bytes_done += written


def _copy_one(job: UsbCopyJob, src, dest: str, expected: Optional[str] = None) -> None:
    """src to `<dest>.part`, created exclusively and fsynced, then renamed to dest; that `.part` unlinked on failure.

    The source is opened by the job's source (job.source.open). With
    `expected`, a SHA-256: the written file's cached pages are dropped after
    its fsync, and once renamed it is read back from the drive and must have
    that digest (_read_back, `usb_verify`).
    """
    try:
        in_fd = job.source.open(src)
    except FileNotFoundError:
        job.skipped["missing"] += 1
        return
    except OSError:
        raise _Failed(USB_READ)
    part = _Part(dest + ".part")
    try:
        if not stat.S_ISREG(os.fstat(in_fd).st_mode):
            job.skipped["not_regular"] += 1
            return
        part.create()
        _pump(job, in_fd, part.fd)
        part.seal(expected is not None)
        if os.path.lexists(dest):
            raise _Failed(USB_WRITE)
        part.rename(dest)
        job.done += 1
        if expected is not None:
            _read_back(dest, expected)
            job.verified += 1
    except _Failed:
        part.discard()
        raise
    finally:
        os.close(in_fd)


def _rounded(size: int, unit: int) -> int:
    return -(-size // unit) * unit if unit > 0 else size


def _override_on(mountpoint: str) -> bool:
    """Whether the storage override lies at or below the mountpoint, or cannot be read."""
    from app.core import storage_override

    override, corrupt = storage_override.get_storage_override_or_fallback()
    if corrupt:
        return True
    return bool(override) and (_at_or_below(override, mountpoint)
                               or _at_or_below(os.path.realpath(override), os.path.realpath(mountpoint)))


def _make_new_folder(mountpoint: str, job: UsbCopyJob, subdirs) -> list:
    """The job's folder, the first of its source's names that is not on the drive; job.folder is set to it.

    Each name is tried with an exclusive mkdir (_make_folders); a name that
    exists is passed over only while names are left, so the last one taken
    fails the job `usb_exists`.
    """
    names = job.source.folder_names(job.folder)
    for n, name in enumerate(names):
        folder = os.path.join(mountpoint, name)
        # The first name was checked before the free space was read (_work).
        if n > 0 and not _inside(folder, mountpoint):
            raise _Failed(USB_WRITE)
        try:
            made = _make_folders(mountpoint, folder, subdirs)
        except _Failed as failure:
            if failure.code == USB_EXISTS and n + 1 < len(names):
                continue
            raise
        job.folder = name
        return made
    raise _Failed(USB_EXISTS)


class _DriveState:
    """What a copy has done to the drive, for its end: whether it mounted it, and the folders it made."""

    def __init__(self):
        self.mounted = False
        self.folders: list = []


def _mount(job: UsbCopyJob) -> None:
    """The drive mounted at job.mountpoint through the helper; _Failed(USB_MOUNT) when it cannot be."""
    mountpoint = job.mountpoint
    if os.path.lexists(mountpoint):
        raise _Failed(USB_MOUNT)
    ok, message = usb_drives._run_helper(["mount", f"/dev/{job.device}", mountpoint])
    if not ok:
        logger.error("Mounting %s for a USB copy failed: %s", job.device, message)
        raise _Failed(USB_MOUNT)


def _check_mounted(job: UsbCopyJob, source) -> None:
    """_Failed unless the drive mounted is the job's and, for a source that verifies, on a kernel file system."""
    if not _mounted_as_the_job(job):
        raise _Failed(USB_NOT_ELIGIBLE)
    # A read-back proves the copy only from a kernel driver's page cache (_drop_cache): a drive
    # mounted through FUSE is refused before anything is written.
    if source.verify and _mounted_file_system(job.device, job.mountpoint) not in KERNEL_FILE_SYSTEMS:
        raise _Failed(USB_UNVERIFIABLE)


def _check_room(job: UsbCopyJob, files: list) -> None:
    """_Failed unless the job's folder lies inside the mountpoint and the files fit, in whole allocation units."""
    mountpoint = job.mountpoint
    if not _inside(os.path.join(mountpoint, job.folder), mountpoint):
        raise _Failed(USB_WRITE)
    try:
        unit = int(_allocation_unit(mountpoint))
        free = int(_free_bytes(mountpoint))
    except OSError:
        raise _Failed(USB_WRITE)
    needed = sum(_rounded(size, unit) for _s, _r, size, _e in files)
    if free < needed + FREE_MARGIN_BYTES:
        raise _Failed(USB_FULL)


def _copy_files(db, job: UsbCopyJob, source, drive: _DriveState) -> None:
    """Mount the drive, make the job's folder and copy every file into it; _Failed on any failure."""
    if not _same_drive(job.drive, _find(job.device)):
        raise _Failed(USB_NOT_ELIGIBLE)
    files = source.read(db, job)
    if not files:
        raise _Failed(source.empty)
    job.total = len(files)
    job.bytes_total = sum(size for _s, _r, size, _e in files)

    _mount(job)
    drive.mounted = True
    _check_mounted(job, source)
    _check_room(job, files)
    subdirs = sorted({rel.split(os.sep)[0] for _s, rel, _z, _e in files if os.sep in rel})
    drive.folders = _make_new_folder(job.mountpoint, job, subdirs)
    folder = drive.folders[0]
    for src, rel, _size, expected in files:
        _copy_one(job, src, os.path.join(folder, rel), expected if source.verify else None)
    if job.done == 0:
        raise _Failed(source.empty)
    if source.verify and job.verified != job.total:
        raise _Failed(USB_READ)


def _unmount(job: UsbCopyJob) -> None:
    """The drive unmounted, unless the storage override lies on it; job.error set when it is left mounted."""
    if _override_on(job.mountpoint):
        logger.error("The storage override lies on %s; the drive is left mounted", job.mountpoint)
        job.error = job.error or USB_UNMOUNT
        return
    ok, message = usb_drives._run_helper(["umount", job.mountpoint])
    if ok:
        job.unmounted = True
    else:
        logger.error("Unmounting %s after a USB copy failed: %s", job.mountpoint, message)
        job.error = job.error or USB_UNMOUNT


def _end(db, job: UsbCopyJob, source, drive: _DriveState) -> None:
    """The end, on success and on failure: sync, unmount, the source's `after` for a collected copy, and the log."""
    try:
        for path in reversed(drive.folders):
            _fsync_dir(path)
    except OSError:
        job.error = job.error or USB_WRITE
    os.sync()
    if drive.mounted:
        _unmount(job)
    # Collected: every file written (and verified, for a source that verifies) and the drive unmounted.
    if job.error is None and job.unmounted:
        try:
            source.after(db, job)
        except Exception:
            db.rollback()
            logger.exception("The removal after USB copy %s failed", job.id)
    try:
        _log(db, job, source.ended_action, job.error or "done", level="WARN" if job.error else "INFO",
             extra=source.end_detail(job))
    except Exception:
        logger.exception("The end of USB copy %s could not be logged", job.id)


def _work(job: UsbCopyJob) -> None:
    """The copy, on its own session; sets job.error. After a complete copy and an unmount, the source's `after`."""
    from app.core.db import SessionLocal

    source = job.source
    drive = _DriveState()
    db = SessionLocal()
    try:
        try:
            _copy_files(db, job, source, drive)
        except _Failed as failure:
            job.error = failure.code
        except Exception:
            logger.exception("USB copy %s of %s failed", job.id, source.detail(job))
            job.error = USB_WRITE
        finally:
            source.close()
        _end(db, job, source, drive)
    finally:
        db.close()
