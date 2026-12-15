"""The offsite_objects rows of the offsite image upload (app.core.image_upload):
writing and logging a row, an image's state as read under its locks
(_image_state), the read hold under which a file is staged (_read_object),
the claim of an object's key (_claim), and the result of a run (RunResult).

Its tests are in backend/tests/unit (test_image_upload.py and the others that import
app.core.image_upload or this module); run them with pytest from backend/.

Version: 0.5.0
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core import config
from app.core.image_upload_keys import CATEGORY, local_file, stable_digests, _stage, Staged, Work

logger = logging.getLogger("app.core.image_upload")


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _row_for(db: Session, image_id: int, kind: str):
    from app.models.offsite_object import OffsiteObject

    return (db.query(OffsiteObject)
            .filter(OffsiteObject.record_image_id == image_id, OffsiteObject.kind == kind)
            .one_or_none())


def _key_holder(db: Session, key: str):
    from app.models.offsite_object import OffsiteObject

    return db.query(OffsiteObject).filter(OffsiteObject.object_key == key).one_or_none()


def _save(db: Session, row, image_id: int, kind: str, key: str, **fields):
    """Create the row at `key`, or update the existing one (whose key is never changed)."""
    from app.models.offsite_object import OffsiteObject

    if row is None:
        row = OffsiteObject(record_image_id=image_id, kind=kind, object_key=key, **fields)
        db.add(row)
    else:
        for name, value in fields.items():
            setattr(row, name, value)
    db.commit()
    return row


def _log(db: Session, *, action: str, level: str, subject: Optional[str], detail: str) -> None:
    from app.core import audit

    audit.log_event(db, level=level, category=CATEGORY, action=action,
                    actor=None, subject=subject, detail=detail[:500])


# ---------------------------------------------------------------------------
# A run
# ---------------------------------------------------------------------------

@dataclass
class RunResult:
    status: str = "done"
    uploaded: int = 0          # uploaded and verified by the listing after it
    already_present: int = 0   # same SHA1 already at the key: recorded, not uploaded
    unverified: int = 0        # uploaded, and the listing after it did not show the SHA1
    refused: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    error: Optional[str] = None
    finished_at: Optional[datetime] = None
    fixity: object = None      # the run's FixityIndex, built on first use

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "uploaded": self.uploaded,
            "already_present": self.already_present,
            "unverified": self.unverified,
            "refused": self.refused,
            "conflicts": self.conflicts,
            "skipped": self.skipped,
            "error": self.error,
            "finished_at": self.finished_at,
        }


def _image_state(db: Session, image_id: int) -> Optional[tuple]:
    """(file_path, capture_id, volume_id, filename_stem, kept_on_unit) of an image as committed now, or None if it is gone.

    A column query, so it reads the database rather than the session's
    identity map. The stem and the kept flag are those of the record's
    volume at this moment, so a keep committed after the work list was built
    is caught here, and by _claim's comparison before a first row is written.
    """
    from app.models.volume import Volume
    from app.models.record import Record, RecordImage

    return (db.query(RecordImage.file_path, RecordImage.capture_id, Record.volume_id,
                     Volume.filename_stem, Volume.kept_on_unit)
            .join(Record, RecordImage.record_id == Record.id)
            .outerjoin(Volume, Record.volume_id == Volume.id)
            .filter(RecordImage.id == image_id)
            .one_or_none())


@dataclass
class _Read:
    staged: Staged
    path: Path
    capture_id: Optional[str]
    stem: str                 # the volume's stem, as read under the hold
    digests: Optional[tuple]  # (sha1, sha256), or None when the file changed while read
    state: tuple = ()         # _image_state as read under the hold


def _read_object(db: Session, item: Work, result: RunResult) -> Optional[_Read]:
    """Pin the bytes of the file the image's row names, or None (reported) when that cannot be done.

    Under export_jobs.hold_for_reading, which these cannot overlap, since
    each takes hold_for_file_changes on the volume: a move of its records
    (move-records); a rename of its project, a move of it to another project
    (move-volumes), or a rename, re-parent or un-nesting of it or of a
    volume above it, while its files are in the name-based layout; a record
    delete; the delete of a current image; and a free or a restore.

    Some changes are not excluded by the hold:

    * A single-record move (PATCH /records/{id}), add_record_to_project and
      a renumber take no hold. The PATCH and add_record rewrite the record's
      parent (and the PATCH its sequence), a renumber rewrites sequences,
      and none touches a file, so the path the row names still holds the
      same bytes.
    * The delete of a superseded image takes no hold (records.py, the image
      delete route).
    * A rename of another project, when a record moved into this volume by
      PATCH still has its files in that project's name-based tree: that
      rename holds that project's volumes, not this one.

    When the image has no offsite row yet, each of these is caught by the
    re-reads below and by _claim, which locks the record and compares the
    image's row, path, volume and stem included, with what was read here
    before it writes a first offsite row: a row that is gone or differs
    writes nothing. When a row exists (a pending row left by a failed copy),
    _claim updates it without comparing. An image deleted after the third
    read then has its upload completed and recorded on a row whose
    record_image_id is NULL (the foreign key is ON DELETE SET NULL).

    Under the hold the row is re-read, the
    file is staged as a hard link, and the row is read a third time and must
    name the same file. Where no hard link can be made, the file is copied
    into the staging directory instead, still under the hold. From then on
    the staged file holds this image's bytes whatever happens to its name,
    and it is what is hashed and uploaded.
    """
    from app.core.export_jobs import FilesChanging, export_jobs

    first = _image_state(db, item.image_id)
    db.commit()  # no transaction stays open from here to the copy
    if first is None:
        return None
    if first.volume_id is None or first.filename_stem is None:
        # Moved out of every volume, or into one without a stem, since the
        # work list was built: nothing to hold, and no stem to key it under.
        result.skipped.append({"image_id": item.image_id, "kind": item.kind,
                               "reason": "record not in a volume with a stem"})
        return None
    if first.kept_on_unit:
        # Kept on the unit since the work list was built (app.core.kept_volumes).
        result.skipped.append({"image_id": item.image_id, "kind": item.kind,
                               "reason": "volume kept on the unit"})
        return None
    try:
        with export_jobs.hold_for_reading([first.volume_id]):
            if _image_state(db, item.image_id) != first:
                db.commit()
                result.skipped.append({"image_id": item.image_id, "kind": item.kind,
                                       "reason": "image changed while it was read"})
                return None
            path = local_file(item.kind, first.file_path)
            if path is None or not path.is_file():
                db.commit()
                if item.kind == "capture":
                    result.skipped.append({"image_id": item.image_id, "kind": item.kind,
                                           "reason": "file not found", "path": first.file_path})
                return None  # a RAW master without a preview has no preview to upload
            staged = _stage(path)
            if staged is None:
                db.commit()
                result.skipped.append({"image_id": item.image_id, "kind": item.kind,
                                       "reason": "file could not be staged", "path": str(path)})
                return None
            same = _image_state(db, item.image_id) == first
            db.commit()
            if not same:
                staged.release()
                result.skipped.append({"image_id": item.image_id, "kind": item.kind,
                                       "reason": "image changed while it was read"})
                return None
    except FilesChanging:
        db.commit()
        result.skipped.append({"image_id": item.image_id, "kind": item.kind,
                               "reason": "files of the volume being changed"})
        return None
    return _Read(staged, path, first.capture_id, first.filename_stem, stable_digests(staged.path), first)


class _ImageMoved(Exception):
    """The image's row no longer says what it said when its file was staged."""


def _claim(db: Session, row, item: Work, key: str, state: tuple, **fields):
    """Write the object's row; a new row only while the record is where its file was staged.

    A new row freezes `key` and, from its commit on, keeps the record in its
    volume (records_stored_offsite). It is written under the record's row
    lock, the lock every path that changes a record's volume takes before
    its own check (records.update_record, volumes.move_volume_records,
    projects.add_record_to_project), with the
    image's row read again under it: either the move committed first, and
    the row here differs from `state` and nothing is written, or this commit
    comes first and the move then finds the row and answers 409. Only the
    record's row is locked, so the order is record before volume, as on every
    path that takes both. An existing row is updated without the lock: its
    record is already held in place by it.

    The volume's row is then taken FOR SHARE (NEH-320), after the record's,
    so a keep on the unit (kept_volumes.keep, which takes it FOR NO KEY
    UPDATE, a lock that conflicts with FOR SHARE)
    and this first row take turns: a keep committed first shows in the
    re-read state (kept_on_unit), and nothing is written; a claim committed
    first is the pending row the keep then refuses on.
    """
    if row is not None:
        return _save(db, row, item.image_id, item.kind, key, **fields)
    from app.models.volume import Volume
    from app.models.record import Record, RecordImage

    record_id = db.query(RecordImage.record_id).filter(RecordImage.id == item.image_id).scalar()
    if record_id is not None:
        db.query(Record.id).filter(Record.id == record_id).with_for_update().one_or_none()
    volume_id = state[2] if state else None
    if volume_id is not None:
        (db.query(Volume.id).filter(Volume.id == volume_id)
         .with_for_update(read=True).one_or_none())
    if record_id is None or _image_state(db, item.image_id) != state:
        db.rollback()
        raise _ImageMoved()
    return _save(db, row, item.image_id, item.kind, key, **fields)


def _fixity_index(result: RunResult, db: Session, *, fresh: bool = False):
    """The capture-time sha256 index, built once per run and only when a run reaches a capture.

    `fresh` rebuilds it: a move during the run appends relocation records the run's copy does not have.
    """
    if result.fixity is None or fresh:
        from app.core.integrity import build_fixity_index

        # Real work only: a testing volume is kept on the unit and never uploaded.
        from app.core.testing_space import manifest_filter
        projects_dir = config.settings.projects_dir.resolve()
        result.fixity = build_fixity_index(projects_dir, include=manifest_filter(db, False, projects_dir))
    return result.fixity
