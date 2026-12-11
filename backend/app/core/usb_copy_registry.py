"""The registry of copies to a USB drive: one slot on the unit (NEH-391, NEH-354).

usb_copies, the one registry the backend process has, starts a copy in a
thread (start for a testing volume, start_source for another source such
as a quick scan), refuses a second copy while one runs (`usb_copy_busy`),
holds a testing volume against files changing for the whole run
(_hold_for_copy), counts the job as unit activity (_Counted), and keeps
the last KEEP_FINISHED finished jobs for their status.

The job itself is in app.core.usb_copy, and the drives in
app.core.usb_drives. This module logs under app.core.usb_copy.

Its tests are in backend/tests/unit (test_usb_copy_branches.py,
test_testing_space_usb.py, test_quick_scan_usb.py); run them with pytest
from backend/.

Version: 0.5.0
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from datetime import timezone
from typing import Callable, Optional

from app.core.usb_copy import (
    USB_COPY_BUSY, USB_NOT_ELIGIBLE, USB_REAL_VOLUME, USB_WRITE, UsbCopyJob, UsbRefused, _work,
)
from app.core.usb_drives import _at_or_below, _find, mount_name
from app.core import usb_copy, usb_drives

logger = logging.getLogger("app.core.usb_copy")

# How many finished jobs the registry keeps for their status.
KEEP_FINISHED = 20


# ---------------------------------------------------------------------------
# The registry
# ---------------------------------------------------------------------------

class _Counted:
    """A job's counts, as the hold a job keeps for its run: entered at the start, left once.

    The source's unit_activity kind, and the source's own count (its
    `begin` and `end`, when it has them: a quick scan's session is counted
    as being copied, so its expiry waits).
    """

    def __init__(self, source):
        self.source = source
        self.kind = getattr(source, "activity", None)
        self.entered = False

    def __enter__(self):
        from app.core import unit_activity

        if self.kind is not None:
            unit_activity.enter(self.kind)
        begin = getattr(self.source, "begin", None)
        if begin is not None:
            begin()
        self.entered = True
        return self

    def __exit__(self, *exc) -> None:
        from app.core import unit_activity

        if self.entered:
            self.entered = False
            if self.kind is not None:
                unit_activity.leave(self.kind)
            end = getattr(self.source, "end", None)
            if end is not None:
                end()


def _hold_for_copy(db, volume):
    """(the volume held for a copy, its row read afresh); the hold let go again when the row is refused.

    UsbRefused 409 testing_volume_busy while the volume is held for file
    changes; a 404 for a row that is not there; and the testing space's
    refusals of the row (refuse_volume_being_removed, refuse_real_work).
    """
    from fastapi import HTTPException
    from app.core import testing_space, testing_space_expiry
    from app.core.export_jobs import FilesChanging, export_jobs
    from app.models.volume import Volume

    hold = export_jobs.hold_for_copy([volume.id])
    try:
        hold.__enter__()
    except FilesChanging as exc:
        raise UsbRefused(409, testing_space.TESTING_VOLUME_BUSY, str(exc)) from exc
    try:
        row = db.query(Volume).filter(Volume.id == volume.id).populate_existing().first()
        if row is None:
            raise HTTPException(status_code=404, detail=testing_space.not_found_detail())
        testing_space_expiry.refuse_volume_being_removed(row)
        testing_space_expiry.refuse_real_work(row)
    except Exception:
        hold.__exit__(None, None, None)
        raise
    return hold, row


class UsbCopyRegistry:
    """The unit's USB copies, in memory: at most one queued or running, and the KEEP_FINISHED most recent finished."""

    def __init__(self):
        self._lock = threading.Lock()
        self._jobs: dict = {}
        self._finished: deque = deque()
        self._active: Optional[str] = None

    def get(self, job_id: str) -> Optional[UsbCopyJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def running(self) -> Optional[UsbCopyJob]:
        """The job that holds the unit's one slot now (queued or running), or None."""
        with self._lock:
            job = self._jobs.get(self._active) if self._active else None
            return job if job is not None and job.state in ("queued", "running") else None

    def active(self) -> Optional[dict]:
        """{volume_id, job_id} of the job that holds the slot now, or None; volume_id is None for a quick scan's."""
        job = self.running()
        return None if job is None else {"volume_id": job.volume_id, "job_id": job.id}

    def holds_drive(self, *, device: Optional[str] = None, path=None) -> bool:
        """Whether a running copy holds this device (`/dev/<name>`), or a path at or below its mountpoint."""
        job = self.running()
        if job is None:
            return False
        if device is not None and device == f"/dev/{job.device}":
            return True
        if path is not None:
            raw = os.path.normpath(os.path.abspath(str(path)))
            return _at_or_below(raw, job.mountpoint) or _at_or_below(
                os.path.realpath(raw), os.path.realpath(job.mountpoint))
        return False

    def start(self, db, volume, device: str, actor: str, work: Callable[[UsbCopyJob], None] = None) -> UsbCopyJob:
        """Check the request and start the copy in a thread; UsbRefused for every refusal.

        In order: a real volume (409 usb_real_volume), another copy (409
        usb_copy_busy), a device not offered (422 usb_not_eligible), the volume
        held for file changes (409 testing_volume_busy), a volume a purge
        has marked (404 not_found). A thread that cannot be started releases
        the hold and the slot, and its error is raised. The start is logged.
        """
        if not volume.testing:
            raise UsbRefused(409, USB_REAL_VOLUME)
        # Checked again under the lock below; first here, since a running copy's drive is mounted
        # and so no longer offered.
        if self.running() is not None:
            raise UsbRefused(409, USB_COPY_BUSY)
        drive = _find(device)
        if drive is None:
            raise UsbRefused(422, USB_NOT_ELIGIBLE)
        with self._lock:
            active = self._jobs.get(self._active) if self._active else None
            if active is not None and active.state in ("queued", "running"):
                raise UsbRefused(409, USB_COPY_BUSY)
            hold, row = _hold_for_copy(db, volume)
            mountpoint = os.path.join(os.path.normpath(str(usb_drives.MOUNT_BASE)), mount_name(drive["label"], drive["name"]))
            folder = f"{row.filename_stem}_{usb_copy._now().astimezone(timezone.utc):%Y%m%d-%H%M%S}"
            job = UsbCopyJob(volume.id, row.filename_stem, drive, mountpoint, folder, actor)
            self._jobs[job.id] = job
            self._active = job.id
        try:
            usb_copy._start_thread(self._run, (job, work or _work, hold))
        except BaseException:
            hold.__exit__(None, None, None)
            with self._lock:
                self._jobs.pop(job.id, None)
                if self._active == job.id:
                    self._active = None
            raise
        try:
            usb_copy._log(db, job, "testing_usb_copy_started", None)
        except Exception:
            logger.exception("The start of USB copy %s could not be logged", job.id)
        return job

    def start_source(self, db, source, device: str, actor: str, folder: str) -> UsbCopyJob:
        """Start a copy of `source` (app.core.quick_scan_usb.UsbSource) into `folder`, in a thread; UsbRefused for every refusal.

        The caller has checked what the source copies. In order: another copy
        (409 usb_copy_busy), a device not offered (422 usb_not_eligible), a
        restart pending (503 backend_restarting, from unit_activity). The job
        is counted as the source's unit_activity kind from here until its
        thread ends. A thread that cannot be started releases the count and
        the slot, and its error is raised. The start is logged.
        """
        from app.core import unit_activity

        if self.running() is not None:
            raise UsbRefused(409, USB_COPY_BUSY)
        drive = _find(device)
        if drive is None:
            raise UsbRefused(422, USB_NOT_ELIGIBLE)
        counted = _Counted(source)
        try:
            counted.__enter__()
        except unit_activity.Refused:
            raise UsbRefused(503, unit_activity.BACKEND_RESTARTING, unit_activity.REFUSAL_MESSAGE) from None
        with self._lock:
            active = self._jobs.get(self._active) if self._active else None
            if active is not None and active.state in ("queued", "running"):
                counted.__exit__(None, None, None)
                raise UsbRefused(409, USB_COPY_BUSY)
            mountpoint = os.path.join(os.path.normpath(str(usb_drives.MOUNT_BASE)), mount_name(drive["label"], drive["name"]))
            job = UsbCopyJob(None, folder, drive, mountpoint, folder, actor, source=source)
            self._jobs[job.id] = job
            self._active = job.id
        try:
            usb_copy._start_thread(self._run, (job, _work, counted))
        except BaseException:
            counted.__exit__(None, None, None)
            with self._lock:
                self._jobs.pop(job.id, None)
                if self._active == job.id:
                    self._active = None
            raise
        try:
            usb_copy._log(db, job, source.started_action, None)
        except Exception:
            logger.exception("The start of USB copy %s could not be logged", job.id)
        return job

    def _run(self, job: UsbCopyJob, work, hold) -> None:
        job.state = "running"
        try:
            work(job)
        except Exception:
            logger.exception("USB copy %s failed", job.id)
            job.error = job.error or USB_WRITE
        finally:
            job.state = "failed" if job.error else "done"
            job.finished_at = time.time()
            hold.__exit__(None, None, None)
            with self._lock:
                if self._active == job.id:
                    self._active = None
                self._finished.append(job.id)
                while len(self._finished) > KEEP_FINISHED:
                    self._jobs.pop(self._finished.popleft(), None)
            job.finished.set()

    def wait(self, job_id: str, timeout: float) -> Optional[UsbCopyJob]:
        """The job once it has ended, or as it is after `timeout` seconds; None for an unknown id."""
        job = self.get(job_id)
        if job is not None:
            job.finished.wait(timeout)
        return job

    def wait_all(self, timeout: float) -> None:
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            job.finished.wait(timeout)


# Module-level singleton: one backend process.
usb_copies = UsbCopyRegistry()
