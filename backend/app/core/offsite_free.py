"""Freeing a received volume's files from the card, and restoring them (NEH-227 follow-up).

Freeing removes a volume's masters (the RAW, or the JPEG on a JPEG-only rig)
and its RAW previews from the card. Thumbnails stay, and so do the reduced
previews (app.core.reduced_preview): before any file is removed, the job
makes the reduced preview of each image it is about to free that has none,
from the master or the RAW preview still on the card. An image whose
reduced preview cannot be made is freed all the same and counted in the
result (`reduced_previews.failed`); a reduced preview is a derivative, so
it is neither an offsite object nor counted in the bytes a free reports.
The image rows keep
their paths, and `record_images.master_freed_at` / `preview_freed_at` say
that the file is stored offsite: every reader treats such a file as freed,
never as missing (NEH-248).

The rules:

* **Only a received volume.** Every uploadable object of the volume must be
  verified (image_upload_status.volume_upload_state). Fisqua plays no part, and
  review state none beyond the next rule. A volume Captua keeps on the unit
  (app.core.kept_volumes) is refused (`kept_on_unit`), by the free, its dry
  run and mark-freed.
* **Only a volume with no records that sending to review would send.**
  Such a record is `captured`, not pending and not a record with no image
  (app.core.to_send; _to_send_clause): captured or recaptured, and not yet
  sent. A volume with
  any is refused (`records_not_sent`, with `records_to_send`), by the free,
  its dry run and the job, which reads the records again before it starts.
  That check is volume-wide. The job checks again per record, under each
  record's lock, before it frees a file (_lock_and_recheck): a record that
  became one to send while the job hashed keeps its files, reported as
  `records_not_sent` among the refused files, and the other files are
  freed. What the guard guarantees: the job never marks as freed a file of
  a record that is one to send at the moment its row is locked. It does
  not guarantee that a record with freed files never becomes one to send
  afterwards. The file is removed after the commit that marks it freed, so
  a take-back committed between the two meets a file that is then
  removed; that is the state a take-back after a finished free leaves,
  which is allowed (take-back does not read the freed state, and a freed
  file is verified offsite and can be restored). Removing the file before
  the commit would be worse: a commit that failed would leave a removed
  file whose row says it is on the card. Once those records are sent, the volume can be freed. Three kinds of
  `captured` record stay `captured` when the volume is sent and do not
  hold it back: an open missing record (a missing side, no closed_reason)
  and a record prepared for a retake (a current image with a rejection),
  which are pending, and a record with no current image and no missing
  side, which holds no file (NEH-463). A closed missing record still `captured` is sent, so it
  does. Records in any other status do not hold a volume back. Restore and
  mark-freed do not read this rule.
* **A RAW preview needs its sha256 first.** One whose capture manifests
  carry no sha256 for it (in its capture record, or a `preview_digest`
  record from `backfill-preview-digests`) stays on the card, reported as
  `no_preview_digest` (_digest_refusal); its master may still be freed.
* **Checked at the moment of freeing, file by file.** The local file's SHA1
  is recomputed and must equal its offsite row's `local_sha1`; then the
  bucket is listed again, and the listing must show the row's key with that
  same SHA1. A file that fails either check stays on the card and is
  reported. A listing that does not answer (VerificationUnavailable) frees
  nothing.
* **Only a volume wholly in `<stem>/`.** A volume with any image still in
  the name-based layout is refused: a project rename, a move to another
  project, or a volume rename or re-parent moves such files under a hold
  that does not exclude this one, while nothing running
  moves a file in `<stem>/` (see _require_own_folder). A record outside
  every volume can still come back into this one after that check (PATCH
  /records/{id}, when its keys are under this stem) with its files in a
  project's tree, so each object whose image is in the name-based layout is
  refused again when the work list is read, as `outside_own_folder`.
* **Not during the upload hold.** While the offsite upload hold file exists
  (app.core.offsite_hold) a free is refused; the dry run and restore are not.
* **Under hold_for_file_changes**, so no export or offsite read of the
  volume runs meanwhile. The hold does not exclude another holder. A record
  with a verified offsite row cannot be moved out of the volume
  (records_stored_offsite). A record or image delete can run during the
  free; such an object is reported as `changed` (_set_freed, and the unlink
  check after it). A record that comes in after _require_own_folder either
  has no verified row, and so is not in the work list, or comes back from
  outside every volume, and is refused if its image is in the name-based
  layout. A renumber changes sequence only. No database transaction stays
  open across a listing, a hash or a copy.
* **The row first, then the file.** A file's freed state is committed under
  its record's row lock, conditional on the row still naming that path, and
  the file is unlinked only after that commit. A failed unlink clears the
  state again and is reported.

Restore reads through a second rclone remote, OFFSITE_READ_REMOTE, whose key
may read the tenant's prefix (the upload key cannot), one object at a time
under the upload's transfer_lock and bandwidth cap. Each freed object is
copied to a staging file beside its final name, its SHA1 checked against
the offsite row, and moved into place with os.replace, under the same hold.
A file already at the path is never overwritten. The volume must be wholly
in `<stem>/`, as for freeing, and an object whose image is in the name-based
layout when the work list is read stays freed, as `outside_own_folder`.

Both write a JSONL manifest, one line per file, to the volume's
`metadata/offsite-freed-<UTC>.jsonl` or `metadata/offsite-restored-<UTC>.jsonl`,
and a system log event, `volume_freed` or `volume_restored`. The catalogue
dump (app.core.catalogue_backup) is a pg_dumpall of the whole database, so
it carries the freed columns with everything else.

Hashing a volume's masters takes minutes on a Pi, past the proxy's read
timeout, so the routes check what can be refused at once (stem, receipt,
the hold, the listing) and run the rest as a background job.

`mark-freed` (python -m app.core.image_upload mark-freed <stem>) records
files already removed by hand: an absent file whose verified object a fresh
listing shows with the row's SHA1. It never deletes.

In offline mode (app.core.unit_mode) the bucket copy is not kept up, so no
file on the unit is removed on its account: freeing and mark-freed are
refused (409, code `off_in_this_mode`, for the route; ValueError for the
command). Reading from the bucket changes nothing on either side, so
restore and the dry run are allowed in every mode, as are the adopt
commands of app.core.image_upload.

The free is split by concern. This module holds what the free, the
restore and mark-freed share: the codes and messages, FreeRefused, the
freed columns, the objects and their listings, the preconditions and the
hold, writing the freed state and the run manifests, and the dry run
(plan_free). The rest is in sibling modules:

  offsite_freeable    the volumes that can be freed (freeable_volumes)
  offsite_freeing     freeing (free_volume, _free_work, _prepare_free)
  offsite_restore     restoring (restore_volume), and the copy from the bucket
  offsite_free_jobs   the background jobs and their registry (offsite_jobs)
  offsite_mark_freed  mark-freed, for files removed by hand

Every part logs under the name app.core.offsite_free.

Its tests are in backend/tests/unit (test_offsite_free*.py,
test_offsite_job_registry.py, test_storage_reserve_and_freeable.py) and
backend/tests/integration (test_pg_offsite_restore_delete.py); run them
with pytest from backend/.

Version: 0.5.0
"""

import json
import logging
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core import config
from app.core.catalogue_backup import VerificationUnavailable, row_sha1
from app.core.paths import METADATA_DIR

logger = logging.getLogger(__name__)

CATEGORY = "system"
FREED_ACTION = "volume_freed"
RESTORED_ACTION = "volume_restored"

KINDS = ("capture", "preview")

# The per-run manifests in a volume's metadata/ (app.core.volume_layout owns them).
RUN_MANIFEST_PATTERN = re.compile(r"^offsite-(freed|restored)-\d{8}T\d{6}Z(-\d+)?\.jsonl$")

_COPY_TIMEOUT_SECONDS = 60 * 60

NO_STEM_MESSAGE = (
    "This volume has no file name stem, so none of its files are stored offsite "
    "and none can be freed or restored."
)
NOT_RECEIVED_MESSAGE = (
    "Not every file of this volume is verified in the offsite bucket yet, so its "
    "files cannot be freed from the card. Wait for the upload to finish."
)
EXPORT_MESSAGE = (
    "An export of this volume is queued or running. Wait for it to finish, then try again."
)
LISTING_MESSAGE = (
    "The offsite bucket could not be listed, so nothing could be checked against it "
    "and nothing was freed. Try again later."
)
NO_READ_REMOTE_MESSAGE = (
    "Restore is not set up on this unit: it needs read access to the offsite bucket "
    "(CAPTUA_OFFSITE_READ_REMOTE), and none is configured."
)
NOT_IN_OWN_FOLDER_MESSAGE = (
    "Some of this volume's files have not yet been moved into the volume's own folder, "
    "so its files cannot be freed from the card or restored. Captua moves them the next "
    "time it starts. If they are still not moved after a restart, the backend's log says "
    "why (for example, the folder already holds files that are not this volume's); once "
    "that is cleared and Captua has restarted, the volume can be freed."
)
KEPT_ON_UNIT = "kept_on_unit"
RECORDS_NOT_SENT = "records_not_sent"
UNSENT_RECORDS_MESSAGE = (
    "This volume has records that have not been sent to review. Send them before freeing space."
)
KEPT_MESSAGE = (
    "Captua keeps this volume on the unit and copies none of its files offsite, so none of them "
    "can be freed from the card."
)
HOLD_MESSAGE = (
    "Offsite uploads are on hold on this unit while it is being upgraded, so no "
    "files can be freed from the card. Try again once the upgrade has finished."
)
JOB_RUNNING_MESSAGE = (
    "Files of this volume are already being freed or restored. Wait for that to finish."
)
FREED_FILE_MESSAGE = (
    "This file is stored offsite and has been freed from the card to make room. "
    "An admin can restore the volume to bring it back."
)
# The same, on a unit that cannot read the bucket (restore_available false).
FREED_FILE_NOT_RESTORABLE_MESSAGE = (
    "This file is stored offsite and has been freed from the card to make room. "
    "It cannot be brought back to this unit from the app."
)


def restore_available() -> bool:
    """Whether a restore would not be refused for lack of a read remote (CAPTUA_OFFSITE_READ_REMOTE).

    The one condition _prepare_restore refuses NO_READ_REMOTE_MESSAGE on. A
    unit whose key can upload and list but not read has none: freeing is
    still allowed there, and every answer about freed files says so.
    """
    return bool(config.settings.OFFSITE_READ_REMOTE.strip())
FREED_EXPORT_MESSAGE = (
    "{n} file(s) of this volume are stored offsite and freed from the card. "
    "Restore the volume before exporting it."
)


# The detail code of a free or restore refused while an adoption's journal names the volume.
ADOPTION_UNFINISHED = "adoption_unfinished"


class FreeRefused(Exception):
    """A free, a dry run or a restore that cannot start; the route answers status_code with message."""

    def __init__(self, message: str, status_code: int = 409, detail: Optional[dict] = None,
                 headers: Optional[dict] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail or {}
        self.headers = headers

    def as_detail(self) -> dict:
        return {"message": self.message, **self.detail}


# ---------------------------------------------------------------------------
# Columns
# ---------------------------------------------------------------------------

def _columns(kind: str):
    from app.models.record import RecordImage

    if kind == "capture":
        return RecordImage.master_freed_at, RecordImage.master_freed_bytes
    return RecordImage.preview_freed_at, RecordImage.preview_freed_bytes


def freed_at_of(image, kind: str) -> Optional[datetime]:
    """When the image's master ("capture") or preview was freed, or None."""
    return image.master_freed_at if kind == "capture" else image.preview_freed_at


def freed_detail(db: Session, image, kind: str) -> dict:
    """The JSON detail the image routes answer 410 with for a freed file."""
    from app.models.offsite_object import OffsiteObject

    key = (db.query(OffsiteObject.object_key)
           .filter(OffsiteObject.record_image_id == image.id, OffsiteObject.kind == kind)
           .scalar())
    freed_at = freed_at_of(image, kind)
    restorable = restore_available()
    return {
        "message": FREED_FILE_MESSAGE if restorable else FREED_FILE_NOT_RESTORABLE_MESSAGE,
        "restorable": restorable,
        "stored_offsite": True,
        "image_id": image.id,
        "kind": kind,
        "key": key,
        "freed_at": freed_at.isoformat() if freed_at else None,
    }


# ---------------------------------------------------------------------------
# Objects
# ---------------------------------------------------------------------------

@dataclass
class _Object:
    image_id: int
    record_id: int
    kind: str
    file_path: str          # the master's path as the row stores it
    path: Optional[Path]    # the file this object is, confined to storage
    key: str
    sha1: str               # the offsite row's local_sha1
    freed_bytes: Optional[int] = None
    capture_id: Optional[str] = None
    old_layout: bool = False  # storage_ops.image_in_old_layout, as read with the row

    def entry(self, **extra) -> dict:
        return {"image_id": self.image_id, "kind": self.kind,
                "path": str(self.path) if self.path else self.file_path, "key": self.key, **extra}


def _objects(db: Session, volume_id: int, *, freed: bool) -> list:
    """The volume's objects with a verified offsite row, freed or not, in image then kind order.

    Each is marked when its image is in the name-based layout. The volume was
    checked wholly in `<stem>/` a moment before (_require_own_folder), but a
    record outside every volume may come back into it in between (PATCH
    /records/{id}, when its keys are under this stem) with its files still
    in a project's tree, which a rename moves under no hold this one
    excludes. Freeing and restore refuse such an object (_layout_refusal).
    """
    from app.core.image_upload_keys import local_file
    from app.core.storage_ops import image_in_old_layout
    from app.models.volume import Volume
    from app.models.offsite_object import OffsiteObject
    from app.models.record import Record, RecordImage

    volume = db.get(Volume, volume_id)

    rows = (db.query(RecordImage.id, RecordImage.record_id, RecordImage.file_path,
                     RecordImage.master_freed_at, RecordImage.master_freed_bytes,
                     RecordImage.preview_freed_at, RecordImage.preview_freed_bytes,
                     OffsiteObject.kind, OffsiteObject.object_key, OffsiteObject.local_sha1,
                     RecordImage.capture_id)
            .join(Record, RecordImage.record_id == Record.id)
            .join(OffsiteObject, OffsiteObject.record_image_id == RecordImage.id)
            .filter(Record.volume_id == volume_id, OffsiteObject.verified_at.isnot(None))
            .order_by(RecordImage.id, OffsiteObject.kind)
            .all())
    # Before the commit, which expires `volume`: read after it, the row
    # would be loaded again in a transaction left open through the hashing,
    # the listing and the copies that follow.
    old_layout = {fp: volume is None or image_in_old_layout(volume, fp) for (_, _, fp, *_) in rows}
    db.commit()
    out = []
    for (image_id, record_id, file_path, m_at, m_bytes, p_at, p_bytes, kind, key, sha1, capture_id) in rows:
        at, size = (m_at, m_bytes) if kind == "capture" else (p_at, p_bytes)
        if (at is not None) != freed:
            continue
        out.append(_Object(image_id, record_id, kind, file_path, local_file(kind, file_path), key, sha1, size,
                           capture_id,
                           old_layout=old_layout[file_path]))
    return out


def _layout_refusal(obj: _Object) -> Optional[dict]:
    """An object whose image is in the name-based layout is neither freed nor restored (see _objects)."""
    if obj.old_layout:
        return obj.entry(reason="outside_own_folder")
    return None


@dataclass
class _Listed:
    present: bool
    sha1: Optional[str] = None
    size: Optional[int] = None


def _listings(keys: Iterable[str]) -> dict:
    """key -> _Listed, from one fresh listing of each key's directory. Raises VerificationUnavailable."""
    from app.core.image_upload_keys import _entries, configured_tenant

    tenant = configured_tenant()
    if tenant is None:
        raise VerificationUnavailable("no tenant prefix is configured, so nothing is listed")
    by_dir: dict = {}
    for key in keys:
        parent, name = key.strip("/").rsplit("/", 1)
        by_dir.setdefault(parent, []).append((key, name))
    out = {}
    for parent, members in sorted(by_dir.items()):
        entries = _entries(parent, tenant)
        for key, name in members:
            row = (entries or {}).get(name)
            if row is None:
                out[key] = _Listed(False)
            elif row.get("IsDir"):
                out[key] = _Listed(True, None)
            else:
                out[key] = _Listed(True, row_sha1(row), row.get("Size"))
    return out


def _fixity_index(db: Session, volume):
    from app.core.integrity import build_fixity_index

    from app.core.testing_space import manifest_filter

    projects_dir = config.settings.projects_dir.resolve()
    return build_fixity_index(projects_dir, include=manifest_filter(db, bool(volume.testing), projects_dir))


def _digest_refusal(obj: _Object, index) -> Optional[dict]:
    """A RAW preview whose capture manifests carry no sha256 for it stays on the card.

    Fisqua needs a sha256 for every preview, computed on the unit from the
    local file; once freed, a preview without one could never get one. The
    lookup is the fixity index's (FixityIndex.expected) by the preview's
    path, then its name, under the image's capture id, and never by image
    id: a relocation record naming the image carries its master's sha256.
    The index reads the digest from the capture record's `<role>_preview`
    entry or a backfilled `preview_digest` record, and follows a renamed
    master's relocation record to its preview.
    The master is checked on its own and may be freed.
    """
    if obj.kind != "preview" or obj.path is None:
        return None
    if index.expected(obj.capture_id, None, obj.path) is None:
        return obj.entry(reason="no_preview_digest")
    return None


def _listing_refusal(obj: _Object, listed: Optional[_Listed]) -> Optional[dict]:
    if listed is None or not listed.present:
        return obj.entry(reason="not_in_bucket")
    if listed.sha1 is None:
        return obj.entry(reason="listed_without_sha1")
    if listed.sha1 != obj.sha1:
        return obj.entry(reason="bucket_sha1_differs", listed_sha1=listed.sha1, expected_sha1=obj.sha1)
    return None


# ---------------------------------------------------------------------------
# Preconditions and the hold
# ---------------------------------------------------------------------------

def _volume(db: Session, volume_id: int):
    from app.models.volume import Volume

    volume = db.query(Volume).filter(Volume.id == volume_id).first()
    if volume is None:
        raise FreeRefused(f"Volume {volume_id} not found", status_code=404)
    if volume.filename_stem is None:
        raise FreeRefused(NO_STEM_MESSAGE)
    return volume


def _require_own_folder(db: Session, volume) -> None:
    """Refuse a volume with any image still in the name-based layout.

    Only such files move while the backend runs, under holds that do not
    exclude this one: a project rename moves the project's directory tree,
    and a project move or a volume rename or re-parent relocates the files
    storage_ops.image_in_old_layout picks out. `<stem>/` sits directly under
    the projects root, outside every project's directory, so none of them
    touches it. Files in `<stem>/` are moved by nothing but the startup
    layout migration, which runs before any request. So a volume wholly in
    `<stem>/` cannot have a file moved under a free or a restore.
    """
    from app.core.storage_ops import image_in_old_layout
    from app.models.record import Record, RecordImage

    paths = (db.query(RecordImage.file_path)
             .join(Record, RecordImage.record_id == Record.id)
             .filter(Record.volume_id == volume.id).all())
    db.commit()
    outside = [fp for (fp,) in paths if image_in_old_layout(volume, fp)]
    if outside:
        raise FreeRefused(NOT_IN_OWN_FOLDER_MESSAGE, detail={
            "folder": f"{volume.filename_stem}/", "images_outside_own_folder": len(outside)})


def _stem_volume(db: Session, volume_id: int):
    """The volume, refused unless it has a stem and every image is in `<stem>/`.

    Refused too while an adoption's journal names the volume
    (app.core.adopt_journal.journal_names_volume): its files may be at
    either of two names until startup recovery decides, and a file freed
    meanwhile would be at neither. Every free, its dry run, its job and a
    restore start here.
    """
    from app.core.adopt_journal import journal_names_volume, unfinished_message

    volume = _volume(db, volume_id)
    # An early refusal only. Each file is freed, marked freed or restored under its record's row lock, where
    # the journal is read again (_lock_and_recheck): no file of a volume a journal names is touched.
    if journal_names_volume(volume.id):
        raise FreeRefused(unfinished_message(), detail={"code": ADOPTION_UNFINISHED})
    _require_own_folder(db, volume)
    return volume


def _require_received(db: Session, volume) -> None:
    from app.core.image_upload_status import volume_upload_state

    if volume.kept_on_unit:
        # Kept on the unit (app.core.kept_volumes): nothing of it is copied
        # offsite, so nothing of it is freed, whatever its rows say.
        db.commit()
        raise FreeRefused(KEPT_MESSAGE, detail={"code": KEPT_ON_UNIT})
    state = volume_upload_state(db, volume)
    db.commit()
    if not state["received"]:
        raise FreeRefused(NOT_RECEIVED_MESSAGE, detail={
            "total": state["total"], "verified": state["verified"],
            "pending": state["pending"], "refused": state["refused"]})


def _to_send_clause(record):
    """SQL for "sending to review would send this record" (app.core.to_send.to_send_clause).

    The records promote_volume moves to `in_review`: `captured`, not
    pending and not a record with no image. Sending leaves three kinds of
    `captured` record `captured`: an open missing record, a record prepared
    for a retake, and a record with no current image and no missing side. A
    closed missing record is sent, so it is in. `record` may be an alias of
    Record. _require_sent and freeable_volumes read it here, and sending and
    the Overview's list read the same definition, so none of them can differ.
    """
    from app.core.to_send import to_send_clause

    return to_send_clause(record)


def _require_sent(db: Session, volume) -> None:
    """Refuse a volume with any record that sending to review would send (_to_send_clause).

    Freeing removes the masters of records nobody has reviewed yet, so a
    volume is freed only once it holds none. An open missing record and a
    record prepared for a retake are `captured` but pending, and a record
    with no image holds no file; none of the three holds it back, nor do
    records in any other status. freeable_volumes applies the same rule.
    """
    from sqlalchemy import func

    from app.models.record import Record

    to_send = (db.query(func.count(Record.id))
               .filter(Record.volume_id == volume.id, _to_send_clause(Record)).scalar())
    db.commit()
    if to_send:
        raise FreeRefused(UNSENT_RECORDS_MESSAGE, detail={"code": RECORDS_NOT_SENT, "records_to_send": to_send})


class _Hold:
    """export_jobs.hold_for_file_changes on one volume, entered here and released by whoever finishes the work.

    Entered in the request, so its 409s are the request's; released in the
    job's thread when the work runs in the background.
    """

    def __init__(self, volume_id: int):
        from app.core.export_jobs import export_jobs

        self._cm = export_jobs.hold_for_file_changes([volume_id], EXPORT_MESSAGE)
        try:
            self._cm.__enter__()
        except HTTPException as exc:
            raise FreeRefused(exc.detail if isinstance(exc.detail, str) else str(exc.detail)) from exc
        self._lock = threading.Lock()
        self._released = False

    def release(self) -> None:
        with self._lock:
            if self._released:
                return
            self._released = True
        self._cm.__exit__(None, None, None)


def _check_listing(objects: list) -> dict:
    try:
        return _listings(o.key for o in objects)
    except VerificationUnavailable as exc:
        raise FreeRefused(LISTING_MESSAGE, detail={"error": str(exc)}) from exc


# ---------------------------------------------------------------------------
# Writing the state
# ---------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _image_exists(db: Session, image_id: int) -> bool:
    from app.models.record import RecordImage

    exists = db.query(RecordImage.id).filter(RecordImage.id == image_id).first() is not None
    db.commit()
    return exists


class _RecordToSend(Exception):
    """Raised by _lock_and_recheck, with the transaction rolled back, when the free finds the object's record to send."""


def _lock_and_recheck(db: Session, obj: _Object, *, freed: bool, refuse_to_send: bool = False) -> bool:
    """Lock the object's record, then re-read its image: True when the row is there, names obj.file_path, and is freed (or not) as `freed` says.

    Leaves the transaction open, holding the record's row lock, for the
    caller to commit or roll back. Record before volume, as on every path;
    delete_record and delete_image take this same lock before they decide
    which files to unlink, and unlink only after their commit, so a delete
    and anything done here under the lock cannot interleave.

    Raises FreeRefused (`adoption_unfinished`), with the transaction rolled
    back, while an adoption's journal names the record's volume: read here,
    under the lock an adoption takes on its source's records, before any
    file is marked, unlinked or written back. Every free, mark-freed and
    restore of a file passes here (_set_freed, _place), so none acts on a
    volume whose files an unfinished adoption may have left at either name.

    With `refuse_to_send` (the free alone), raises _RecordToSend, with the
    transaction rolled back, when the record is one that sending to review
    would send (_to_send_clause), read under the same lock. The job checks
    the whole volume once before it hashes (_require_sent); this is the
    check per record, for a record that became one to send during the
    hashing: a take-back (in_review to captured), a missing record closed,
    a rejected record returned to captured. Each of those takes the
    record's row FOR UPDATE before it writes, so the status read here holds
    until this transaction ends. A record captured into the volume during
    the hashing has no object in the job's list, so it stops nothing.
    """
    from app.core.adopt_journal import journal_names_volume, unfinished_message
    from app.models.record import Record, RecordImage

    at_col, _ = _columns(obj.kind)
    locked = db.query(Record.volume_id).filter(Record.id == obj.record_id).with_for_update().one_or_none()
    if locked is not None and journal_names_volume(locked[0]):
        db.rollback()
        raise FreeRefused(unfinished_message(), detail={"code": ADOPTION_UNFINISHED})
    if refuse_to_send and locked is not None and db.query(Record.id).filter(
            Record.id == obj.record_id, _to_send_clause(Record)).first() is not None:
        db.rollback()
        raise _RecordToSend()
    row = (db.query(RecordImage.file_path, at_col)
           .filter(RecordImage.id == obj.image_id).one_or_none())
    return row is not None and row[0] == obj.file_path and (row[1] is not None) == freed


def _set_freed(db: Session, obj: _Object, *, at: Optional[datetime], size: Optional[int],
               refuse_to_send: bool = False) -> bool:
    """Set (or, with at=None, clear) the object's freed state; True when the row still names obj.file_path.

    `refuse_to_send` is passed to _lock_and_recheck, whose _RecordToSend
    reaches the caller.

    Under the record's row lock, the lock every path that changes an image
    takes first (record before volume; no volume lock is taken here). One
    record at a time, committed before the next, so no two record locks are
    ever held together.
    """
    from app.models.record import RecordImage

    at_col, bytes_col = _columns(obj.kind)
    if not _lock_and_recheck(db, obj, freed=at is None, refuse_to_send=refuse_to_send):
        db.rollback()
        return False
    (db.query(RecordImage).filter(RecordImage.id == obj.image_id)
     .update({at_col: at, bytes_col: size}, synchronize_session=False))
    db.commit()
    return True


class _RunManifest:
    """`<stem>/metadata/offsite-<action>-<UTC>.jsonl`, created on its first line, each line flushed to disk."""

    def __init__(self, stem: str, action: str, directory: Optional[Path] = None):
        """`directory` is the volume's `metadata/` as a caller already resolved it (rebuild_volume), so a
        storage switch cannot put this manifest on another drive than its other files; by default it is
        resolved here, from the active projects root."""
        from capture.project_manager import volume_root

        self.directory = directory if directory is not None else volume_root(stem) / METADATA_DIR
        self.action = action
        self.path: Optional[Path] = None

    def _open_path(self) -> Path:
        stamp = _now().strftime("%Y%m%dT%H%M%SZ")
        self.directory.mkdir(parents=True, exist_ok=True)
        for n in range(1, 1000):
            name = f"offsite-{self.action}-{stamp}{'' if n == 1 else f'-{n}'}.jsonl"
            candidate = self.directory / name
            try:
                fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            except FileExistsError:
                continue
            os.close(fd)
            return candidate
        raise OSError(f"no free manifest name in {self.directory}")

    def write(self, line: dict) -> None:
        try:
            if self.path is None:
                self.path = self._open_path()
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        except OSError:
            # The database holds the state; the manifest is its record on the card.
            logger.exception("Could not write the %s manifest line for %s", self.action, line.get("key"))


def _log(db: Session, *, action: str, level: str, actor: Optional[str], stem: str, detail: str) -> None:
    from app.core import audit

    audit.log_event(db, level=level, category=CATEGORY, action=action, actor=actor,
                    subject=stem, detail=detail[:500])


# ---------------------------------------------------------------------------
# The dry run
# ---------------------------------------------------------------------------

def plan_free(db: Session, volume_id: int) -> dict:
    """What freeing the volume would remove, and what it would refuse and why. Changes nothing.

    The same refusals as a free, and the same listing check. The local SHA1s
    are not recomputed here (that is the long part), so a file that would
    fail the local check is reported only when it is freed.
    """
    volume = _stem_volume(db, volume_id)
    _require_received(db, volume)
    _require_sent(db, volume)
    hold = _Hold(volume_id)
    try:
        objects = _objects(db, volume_id, freed=False)
        listed = _check_listing(objects)
    finally:
        hold.release()
    files, refused = [], []
    index = _fixity_index(db, volume)
    for obj in objects:
        refusal = (_layout_refusal(obj) or _digest_refusal(obj, index)
                   or _listing_refusal(obj, listed.get(obj.key)))
        if refusal is None and (obj.path is None or not obj.path.is_file()):
            refusal = obj.entry(reason="local_file_missing")
        if refusal is not None:
            refused.append(refusal)
            continue
        files.append(obj.entry(bytes=obj.path.stat().st_size, sha1=obj.sha1))
    return {
        "volume_id": volume_id, "filename_stem": volume.filename_stem,
        "would_free": {"files": len(files), "bytes": sum(f["bytes"] for f in files)},
        "files": files, "refused": refused, "local_sha1_checked": False,
        "restorable": restore_available(),
    }
