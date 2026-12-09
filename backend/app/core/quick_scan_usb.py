"""A quick scan's pictures as a source of the copy to a USB drive.

UsbSource gives app.core.usb_copy a session's pictures: it reads the rows
and the revision under the session's row lock, opens each picture through
the descriptor chain, names them as they leave the unit (output_names), and
counts the copy for its session (app.core.quick_scan.copy_started and
copy_ended). remove_after_usb_copy removes the session after a copy only
if the revision and the rows are the ones copied, through remove_session
(app.core.quick_scan_removal).

The rules are in app.core.quick_scan. This module logs under
app.core.quick_scan.

Its tests are in backend/tests/unit (test_quick_scan*.py,
test_camera_hold.py); run them with pytest from backend/.

Version: 0.5.0
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from app.models.quick_scan import QuickScanImage, QuickScanSession
from app.core.quick_scan import (
    NOT_FOUND, QuickScanRefused, REMOVING, _Folder, _open_file, copy_ended, copy_started,
    folder_name, picture_name_of,
)
from app.core import quick_scan_removal

logger = logging.getLogger("app.core.quick_scan")


# ---------------------------------------------------------------------------
# The copy to a USB drive (app.core.usb_copy)
# ---------------------------------------------------------------------------

CHANGED_DURING_COPY = "quick_scan_changed_during_copy"
CHANGED_DURING_COPY_MESSAGE = ("Pictures were taken or deleted during the copy, so Captua removed nothing from the "
                               "unit. Copy them again.")
# Tries of `<folder>-<n>` after `<folder>` when the drive already holds it (usb_copy._make_new_folder).
USB_FOLDER_TRIES = 20


def output_names(session: QuickScanSession, count: int) -> list:
    """The names the pictures take outside the unit, in order: `<folder>_0001.jpg` …, as in the ZIP."""
    folder = folder_name(session)
    return [f"{folder}_{n:04d}.jpg" for n in range(1, count + 1)]


class UsbSource:
    """A session's pictures as a source of app.core.usb_copy: read through the descriptor chain, verified, removed after.

    `read` runs in the job's thread when the copy begins: under the
    session's row lock it reads the session's state and revision and the
    rows, so the list and the revision are of one moment (a capture or a
    deletion commits its rows and its revision in one transaction, and its
    UPDATE of the session waits for the lock). The session's folder is then
    opened once (_Folder) and kept open until `close`; each picture is
    opened through it (_open_file, O_NOFOLLOW, a regular file only), and
    any picture that does not open fails the copy (usb_copy.USB_READ).
    `after` is called by the job only once every picture was written and
    read back from the drive with its stored digest and the drive was
    unmounted: remove_after_usb_copy.
    """

    kind = "quick_scan"
    verify = True
    empty = "usb_empty"
    started_action = "quick_scan_usb_copy_started"
    ended_action = "quick_scan_usb_copy_ended"

    def __init__(self, session: QuickScanSession, owner_id: int):
        from app.core import unit_activity

        self.activity = unit_activity.FILE_COPY
        self.session_id = session.id
        self.owner_id = owner_id
        self.owner = session.owner_username
        self.folder = folder_name(session)
        self.as_of: Optional[int] = None
        self.copied: dict = {}
        self.removed: Optional[int] = None
        self.kept: Optional[str] = None
        self._folder: Optional[_Folder] = None

    def read(self, db: Session, job) -> list:
        """[(the picture's file name, its name on the drive, its size, its stored SHA-256)], in order."""
        from types import SimpleNamespace
        from app.core.usb_copy import CopyFailed, USB_READ

        locked = (db.query(QuickScanSession).filter(QuickScanSession.id == self.session_id)
                    .with_for_update().populate_existing().first())
        if locked is None or locked.state != "open":
            db.rollback()
            raise CopyFailed(self.empty)
        images = (db.query(QuickScanImage).filter(QuickScanImage.session_id == locked.id)
                    .order_by(QuickScanImage.seq).all())
        self.as_of = locked.revision
        where = SimpleNamespace(id=locked.id, root=locked.root)
        names = output_names(locked, len(images))
        rows = [(image.seq, picture_name_of(image), image.size, image.sha256) for image in images]
        db.rollback()
        if not rows:
            return []
        try:
            self._folder = _Folder(where)
        except QuickScanRefused as refused:
            logger.warning(f"Quick scan {self.session_id}: no USB copy, its folder is refused ({refused.code})")
            raise CopyFailed(USB_READ)
        self.copied = {seq: sha for seq, _name, _size, sha in rows}
        return [(name, out, size, sha) for (_seq, name, size, sha), out in zip(rows, names)]

    def open(self, name: Optional[str]) -> int:
        """The picture opened through the session's folder; usb_copy.USB_READ when it is not a regular file there."""
        from app.core.usb_copy import CopyFailed, USB_READ

        fd = _open_file(self._folder, name, False) if self._folder is not None else None
        if fd is None:
            logger.warning(f"Quick scan {self.session_id}: picture {name} cannot be read for a USB copy")
            raise CopyFailed(USB_READ)
        return fd

    def begin(self) -> None:
        """The copy takes the unit's slot: the session is counted as being copied (copy_started)."""
        copy_started(self.session_id)

    def end(self) -> None:
        """The copy's thread ended, or it never started: the count is lowered once (copy_ended)."""
        copy_ended(self.session_id)

    def folder_names(self, folder: str) -> list:
        return [folder] + [f"{folder}-{n}" for n in range(2, USB_FOLDER_TRIES + 1)]

    def close(self) -> None:
        if self._folder is not None:
            self._folder.close()
            self._folder = None

    def after(self, db: Session, job) -> None:
        self.removed, self.kept = remove_after_usb_copy(db, self.session_id, self.owner_id, self.as_of,
                                                        self.copied, job.actor)

    def subject(self, job) -> str:
        return self.owner

    def detail(self, job) -> str:
        return f"quick scan {self.folder}"

    def end_detail(self, job) -> str:
        if job.error is not None:
            return f"; verified {job.verified}/{job.total}; nothing removed"
        if self.removed is not None:
            return f"; verified {job.verified}/{job.total}; removed {self.removed}"
        return f"; verified {job.verified}/{job.total}; nothing removed ({self.kept})"

    def answer(self, job) -> dict:
        """The status of the copy, with named fields only."""
        return {
            "job_id": job.id,
            "state": job.state,
            "done": job.done,
            "total": job.total,
            "bytes_done": job.bytes_done,
            "bytes_total": job.bytes_total,
            "error": job.error,
            "folder": job.folder,
            "drive": job.label or job.device,
            "unmounted": job.unmounted,
            "verified": job.total > 0 and job.verified == job.total,
            "removed": self.removed,
            "kept": self.kept,
        }


def remove_after_usb_copy(db: Session, session_id: str, owner_id: int, as_of: Optional[int], copied: dict,
                          actor: str) -> tuple:
    """After a verified, complete USB copy: remove the session (remove_session); (pictures removed, None) or (None, why not).

    Under the session's row lock: the session must still be its owner's
    and open, its revision the one read when the copy began (`as_of`), and
    its rows the ones copied with the same digests (`copied`, {seq: SHA-256});
    otherwise nothing is removed and the answer is
    `quick_scan_changed_during_copy` (or `not_found`, `quick_scan_removing`).
    The revision is raised by every capture and deletion (touch), so a
    picture taken or deleted during the copy, even one that commits after
    the copy read its list, prevents the removal. Both checks are needed:
    a picture taken and deleted again during the copy leaves the rows as
    they were copied, and only the revision shows that the session changed. remove_session then
    refuses a session with a capture in flight (`quick_scan_capture_running`)
    before it changes anything, and any other refusal of its own is
    answered with its code; it logs the removal as `quick_scan_collected_usb`.
    """
    locked = (db.query(QuickScanSession)
                .filter(QuickScanSession.id == session_id, QuickScanSession.owner_id == owner_id)
                .with_for_update().populate_existing().first())
    if locked is None:
        db.rollback()
        return None, NOT_FOUND
    if locked.state != "open":
        db.rollback()
        return None, REMOVING
    rows = {image.seq: image.sha256 for image in
            db.query(QuickScanImage).filter(QuickScanImage.session_id == locked.id).all()}
    if as_of is None or locked.revision != as_of or rows != copied:
        db.rollback()
        logger.info(f"Quick scan {session_id}: copied to a USB drive, but it changed during the copy; nothing removed")
        return None, CHANGED_DURING_COPY
    try:
        return quick_scan_removal.remove_session(db, locked, "usb", actor), None
    except QuickScanRefused as refused:
        db.rollback()
        logger.info(f"Quick scan {session_id}: copied to a USB drive; nothing removed ({refused.code})")
        return None, refused.code
