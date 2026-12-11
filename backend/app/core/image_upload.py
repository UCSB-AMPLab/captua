"""Offsite upload of a volume's images (NEH-227, contract 1.1 §4).

Every image of a volume with a file name stem goes to the bucket, current and
superseded alike, at

    <tenant>/<stem>/captures/<file name>             the image as shot
    <tenant>/<stem>/previews/<stem>_preview.jpg      a RAW master's preview

relative to OFFSITE_REMOTE, and after them each taken colour card shot at
`<tenant>/<stem>/calibration/<file name>` (see "Colour card shots" below).
Thumbnails are never uploaded. The file name is
the image's name on disk when this unit first uploads the object. An adopted
object keeps the key it was found at, whose last segment may differ from the
name on disk (a contract name given in the bucket to an image captured before
contract naming), so nothing here takes the key's name from the disk once a
row exists, or the disk name from the key. Each object's key
is stored in offsite_objects when it is first uploaded or adopted and never
changes, so a later move on disk, a renumber or a project rename leaves the
bucket as it is.

The rules a run follows:

* **Never overwrite.** Before each upload the key's directory is listed. An
  object already at the key with the local SHA1 counts as received and is
  recorded without an upload. One with another SHA1 stops that object: the
  row is marked refused with both digests, both files are reported, and
  nothing is retried over it.
* **A listing that cannot answer stops the run** (VerificationUnavailable,
  from app.core.catalogue_backup). An unanswered listing is never read as an
  absent object. rclone's "directory not found" is accepted as absence only
  when the parent directory's listing answers and does not show it, or for
  the tenant prefix itself. Nothing above `<remote>/<tenant>/` is listed.
* **Verified only from a listing.** An object is verified when a listing
  taken after the upload shows the key with the local SHA1. A copy command
  that succeeded is recorded as uploaded, and stays pending until then.
* **One object at a time**, under catalogue_backup.transfer_lock, so the
  catalogue dump and the images share the one bandwidth cap.

Finding work does not scan the disk. One query selects, among the images of
stemmed volumes, those with no verified or refused row for their capture, or
(for a RAW master) for their preview. The only file system calls are a stat
and a read of each candidate's own files.

A capture is never blocked. The worker takes no database lock and holds no
transaction across an upload. It reads only images whose rows the capture
has committed, and capture writes each file whole before that commit
(capture/utils.atomic_write). A file whose size or modification time changes
while it is hashed is skipped for this run.

Each file is uploaded from a hard link made in a staging directory under the
projects root, so a move of the volume's records, a rename or a delete that
removes or renames the file during the upload cannot change which bytes are
sent: the read hold (_read_object) lasts only while the file is staged, not
while it is uploaded. A renumber renames nothing. Where a hard link cannot
be made (a file system without hard links), a copy is made there instead,
and removed after the upload.

The upload is split by concern. This module holds a run (run_image_upload,
_process and the upload and verification of one object) and the operator
command (main). The rest is in sibling modules:

  image_upload_keys      configuration, tenant and keys, the listing, staging
                         and the copy of one file, and the work list
  image_upload_rows      offsite_objects rows, an image's state, the read
                         hold, the claim of a key, and RunResult
  image_upload_cards     colour card shots
  image_upload_adopt     adoption by listing and from a rename map
  image_upload_status    the keys held offsite, the counts and the upload
                         state of a volume, and the unit's summary
  image_upload_schedule  the in-process schedule (image_upload_scheduler)

Its tests are in backend/tests/unit (test_image_upload.py and the others
that import app.core.image_upload); run them with pytest from backend/.

Version: 0.5.0
"""

import argparse
import json
import logging
import sys
import threading
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import config, offsite_hold
from app.core.catalogue_backup import VerificationUnavailable
from app.core.image_upload_adopt import adopt_objects, adopt_rename_map, load_rename_map
from app.core.image_upload_cards import CardWork, colour_card_work, _process_card
from app.core.image_upload_keys import (
    capture_key, configured_tenant, disambiguated_key, ImageUploadMisconfigured, listed_object, _pending,
    pending_work, preview_key, REFUSED_ACTION, RUN_ACTION, upload_file, UploadFailed, Work,
)
from app.core.image_upload_rows import (
    _claim, _fixity_index, _ImageMoved, _key_holder, _log, _now, _Read, _read_object, _row_for, RunResult, _save,
)

logger = logging.getLogger(__name__)


def _refuse(db: Session, row, item: Work, key: str, result: RunResult, *, reason: str,
            local_sha1: str, remote_sha1: Optional[str] = None, detail: dict,
            state: tuple) -> None:
    _claim(db, row, item, key, state, local_sha1=local_sha1,
           remote_sha1=remote_sha1, refused_at=_now(), refusal=reason)
    refusal = {"image_id": item.image_id, "kind": item.kind, "reason": reason, **detail}
    result.refused.append(refusal)
    text = "; ".join(f"{k} {v}" for k, v in detail.items())
    logger.error("Refused %s (%s): %s", key, reason, text)
    _log(db, action=REFUSED_ACTION, level="ERR", subject=key, detail=f"{reason}: {text}")


def _process(db: Session, tenant: str, item: Work, result: RunResult) -> None:
    """Upload, record or refuse one object. Raises VerificationUnavailable and UploadFailed."""
    row = _row_for(db, item.image_id, item.kind)
    if not _pending(row):
        return  # recorded since the work list was built (an adoption, say)

    read = _read_object(db, item, result)
    if read is None:
        return
    staged, path = read.staged, read.path
    try:
        _process_read(db, tenant, item, result, row, read)
    except _ImageMoved:
        result.skipped.append({"image_id": item.image_id, "kind": item.kind,
                               "reason": "image changed while it was read"})
    finally:
        staged.release()


def _process_read(db: Session, tenant: str, item: Work, result: RunResult, row, read: _Read) -> None:
    """_process from the pinned bytes on. Raises _ImageMoved when a new row cannot be written.

    In this order: the key (_object_key, which reports a key another image
    holds), the capture-time sha256 of a capture (_refused_on_fixity), the
    listing before (_settled_by_listing), then the claim, the copy and the
    listing after (_upload_and_verify).
    """
    path = read.path
    if read.digests is None:
        result.skipped.append({"image_id": item.image_id, "kind": item.kind,
                               "reason": "file changed while it was read", "path": str(path)})
        return
    sha1, sha256 = read.digests

    key = _object_key(db, tenant, item, result, row, read)
    if key is None:
        return
    if item.kind == "capture" and _refused_on_fixity(db, item, result, row, read, key, sha1, sha256):
        return

    # No transaction stays open on this session while rclone runs: the
    # reads above began one, and a long copy must not hold it.
    db.commit()
    if _settled_by_listing(db, item, result, row, read, key, sha1):
        return
    _upload_and_verify(db, item, result, row, read, key, sha1)


def _object_key(db: Session, tenant: str, item: Work, result: RunResult, row, read: _Read) -> Optional[str]:
    """The key the object goes to, or None when another image's row holds it (reported under conflicts).

    A row's frozen key, or the key its name gives. A new object whose key
    is already another image's goes beside it under a name that carries its
    own id (disambiguated_key).
    """
    path = read.path
    if row is not None:
        key = row.object_key
    elif item.kind == "capture":
        key = capture_key(tenant, read.stem, path.name)
    else:
        key = preview_key(tenant, read.stem, path.name)

    holder = _key_holder(db, key)
    if holder is not None and row is None:
        # Two images whose names on disk met (legacy names after record
        # moves): the name is already another image's frozen key. This one
        # goes beside it under a name that carries its own id; the listing
        # check below still keeps it from overwriting anything there.
        taken = key
        key = disambiguated_key(key, item.image_id)
        logger.warning("Image %s (%s): %s is image %s's key; using %s",
                       item.image_id, item.kind, taken, holder.record_image_id, key)
        holder = _key_holder(db, key)
    if holder is not None and (row is None or holder.id != row.id):
        result.conflicts.append({"image_id": item.image_id, "kind": item.kind, "key": key,
                                 "held_by_image_id": holder.record_image_id})
        logger.error("Image %s (%s): key %s is already recorded for image %s; not uploaded",
                     item.image_id, item.kind, key, holder.record_image_id)
        return None
    return key


def _refused_on_fixity(db: Session, item: Work, result: RunResult, row, read: _Read, key: str,
                       sha1: str, sha256: str) -> bool:
    """Refuse a capture whose sha256 is not the one its capture record holds; whether it was refused.

    Refused only on the manifests as they stand now, never on the copy
    read at the start of the run: a mismatch is checked again on a fresh
    index.
    """
    path = read.path
    expected = _fixity_index(result, db).expected(read.capture_id, item.image_id, path)
    if expected is not None and expected != sha256:
        expected = _fixity_index(result, db, fresh=True).expected(read.capture_id, item.image_id, path)
    if expected is not None and expected != sha256:
        _refuse(db, row, item, key, result, reason="fixity", local_sha1=sha1,
                detail={"local_path": str(path), "local_sha256": sha256,
                        "capture_sha256": expected, "key": key}, state=read.state)
        return True
    return False


def _settled_by_listing(db: Session, item: Work, result: RunResult, row, read: _Read, key: str,
                        sha1: str) -> bool:
    """Act on the listing before the copy; True when the key is already in the bucket and nothing is uploaded.

    Listed with no SHA1: skipped. With this SHA1: recorded as verified
    (already_present). With another: refused (`remote_differs`).
    """
    before = listed_object(key)
    if not before.present:
        return False
    if before.sha1 is None:
        logger.warning("%s is in the listing with no SHA1; not uploaded, not verified", key)
        result.skipped.append({"image_id": item.image_id, "kind": item.kind,
                               "reason": "listed with no SHA1", "key": key})
        return True
    if before.sha1 == sha1:
        _claim(db, row, item, key, read.state, local_sha1=sha1, verified_at=_now())
        result.already_present += 1
        return True
    _refuse(db, row, item, key, result, reason="remote_differs", local_sha1=sha1,
            remote_sha1=before.sha1,
            detail={"local_path": str(read.path), "local_sha1": sha1,
                    "key": key, "remote_sha1": before.sha1}, state=read.state)
    return True


def _upload_and_verify(db: Session, item: Work, result: RunResult, row, read: _Read, key: str, sha1: str) -> None:
    """Claim the key, copy the staged bytes, and record them verified when the listing after shows the SHA1."""
    # The key is reserved, as a committed pending row, before the transfer
    # starts: a move during the copy finds it and is refused, and a crash
    # after the copy leaves the key frozen for the next run's listing to
    # verify. A failed copy leaves the row pending; it is never deleted.
    row = _claim(db, row, item, key, read.state, local_sha1=sha1)
    upload_file(read.staged.path, key)
    row = _save(db, row, item.image_id, item.kind, key, local_sha1=sha1, uploaded_at=_now())

    after = listed_object(key)
    if after.present and after.sha1 == sha1:
        _save(db, row, item.image_id, item.kind, key, verified_at=_now())
        result.uploaded += 1
        return
    result.unverified += 1
    if after.present and after.sha1 is None:
        # rclone's B2 backend uploads a file above --b2-upload-cutoff
        # (200 MiB by default) in parts, and the listing's SHA1 for such a
        # file comes from its large_file_sha1 metadata. rclone sets that
        # from a local source, but a part-uploaded object without it lists
        # no SHA1, and without a SHA1 nothing is verified.
        logger.warning("Uploaded %s, but its listing carries no SHA1; not verified", key)
    elif after.present:
        logger.warning("Uploaded %s, but the listing shows sha1 %s, not %s; not verified",
                       key, after.sha1, sha1)
    else:
        logger.warning("Uploaded %s, but it is not in the listing; not verified", key)


def run_image_upload(db: Session, stop: Optional[threading.Event] = None) -> dict:
    """One pass over the pending objects. Never raises; the caller gets a status.

    Statuses: "disabled" (no remote or no tenant), "misconfigured" (a tenant
    that is not a prefix), "off_in_this_mode" (the unit is in offline mode,
    app.core.unit_mode: nothing is listed or uploaded), "held" (the hold file exists, app.core.offsite_hold:
    nothing is listed or uploaded; also the status of a run stopped between
    objects because the file appeared; "off_in_this_mode" likewise for a
    switch to offline), "done", "stopped" (asked to stop between
    objects), "aborted" (a listing did not answer), "failed" (an upload failed).
    """
    result = RunResult()
    tenant, early = _tenant_or_status(db)
    if early is not None:
        return early

    try:
        for item in pending_work(db) + colour_card_work(db):
            if _stops_the_run(db, stop, result):
                break
            try:
                if isinstance(item, CardWork):
                    _process_card(db, tenant, item, result)
                else:
                    _process(db, tenant, item, result)
            except IntegrityError as exc:
                db.rollback()
                result.conflicts.append({**item.ident(), "error": str(exc.orig)[:200]})
                logger.error("%s could not be recorded: %s", item.ident(), exc.orig)
    except VerificationUnavailable as exc:
        result.status = "aborted"
        result.error = str(exc)
        logger.warning("Image upload aborted: %s", exc)
    except UploadFailed as exc:
        result.status = "failed"
        result.error = str(exc)
        logger.warning("Image upload stopped: %s", exc)

    result.finished_at = _now()
    _log_run(db, result)
    return result.as_dict()


def _tenant_or_status(db: Session) -> tuple:
    """(tenant, None) when a run may start, or (None, the status of one that does not).

    "disabled", "misconfigured", the offline mode's status, or "held". The
    mode and the hold are read on every run, so a change of mode, or a hold
    created or removed while the backend runs, takes effect at the next
    tick (app.core.unit_mode, app.core.offsite_hold).
    """
    if not config.settings.OFFSITE_REMOTE.strip():
        return None, {"status": "disabled"}
    try:
        tenant = configured_tenant()
    except ImageUploadMisconfigured as exc:
        logger.error("Image upload not run: %s", exc)
        return None, {"status": "misconfigured", "error": str(exc)}
    if tenant is None:
        return None, {"status": "disabled"}
    from app.core import unit_mode

    if not unit_mode.offsite_on(db):
        return None, unit_mode.off(db)
    if offsite_hold.held("image upload"):
        return None, {"status": "held", "hold_file": str(offsite_hold.hold_file())}
    return tenant, None


def _stops_the_run(db: Session, stop: Optional[threading.Event], result: RunResult) -> bool:
    """Whether the run stops before its next object, setting result.status: asked to stop, a hold, or offline mode.

    Read between objects, so a hold created, or a switch to offline mode
    made, during a long drain stops it after the object in progress.
    """
    from app.core import unit_mode

    if stop is not None and stop.is_set():
        result.status = "stopped"
        return True
    if offsite_hold.is_held():
        result.status = "held"
        logger.info("offsite uploads are on hold: %s exists; image upload stopped",
                    offsite_hold.hold_file())
        return True
    if not unit_mode.offsite_on(db):
        result.status = unit_mode.OFF_STATUS
        logger.info("the unit is now in offline mode; image upload stopped")
        return True
    return False


def _log_run(db: Session, result: RunResult) -> None:
    """Log a run that did any work, to system_logs and the journal; WARN unless it finished, stopped or was held without a refusal."""
    worked = (result.uploaded or result.already_present or result.unverified
              or result.refused or result.conflicts or result.error)
    if not worked:
        return
    level = "INFO" if result.status in ("done", "stopped", "held") and not result.refused else "WARN"
    counts = (f"uploaded={result.uploaded} already_present={result.already_present} "
              f"unverified={result.unverified} refused={len(result.refused)} "
              f"conflicts={len(result.conflicts)} skipped={len(result.skipped)}")
    _log(db, action=RUN_ACTION, level=level, subject=result.status,
         detail=counts + (f" error: {result.error}" if result.error else ""))
    # The same summary for the journal; the failure itself was logged where it happened.
    logger.log(logging.INFO if level == "INFO" else logging.WARNING,
               "Image upload run %s: %s", result.status, counts)


# ---------------------------------------------------------------------------
# Operator command
# ---------------------------------------------------------------------------

def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.core.image_upload",
        description="Offsite image upload: operator commands.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    adopt = sub.add_parser(
        "adopt",
        help="record objects already under a prefix as the keys of matching local images",
    )
    adopt.add_argument("prefix", help="remote prefix, relative to CAPTUA_OFFSITE_REMOTE")
    adopt.add_argument("--apply", action="store_true",
                       help="write the rows; without it, only report what would be recorded")
    adopt_map = sub.add_parser(
        "adopt-map",
        help="record the objects a rename map (contract 1.1) names as the keys of its volume's images, "
             "present on the card or not (uploads and deletes nothing)",
    )
    adopt_map.add_argument("map", help="path to the rename-map JSON file")
    adopt_map.add_argument("--apply", action="store_true",
                           help="write the rows; without it, only report what would be recorded")
    mark = sub.add_parser(
        "mark-freed",
        help="mark as freed a volume's files already removed from the card whose verified objects "
             "a fresh listing shows with the same SHA1 (deletes nothing)",
    )
    mark.add_argument("stem", help="the volume's file name stem")
    mark.add_argument("--apply", action="store_true",
                      help="write the freed state; without it, only report what would be marked")
    backfill = sub.add_parser(
        "backfill-preview-digests",
        help="record the sha256 of a volume's RAW previews that have none (app.core.preview_digests)",
    )
    backfill.add_argument("stem", help="the volume's file name stem")
    backfill.add_argument("--apply", action="store_true",
                          help="append the records; without it, only report what would be recorded")
    raise_counter = sub.add_parser(
        "raise-capture-counter",
        help="raise a volume's capture counter to n, so the next capture takes n + 1 "
             "(for numbers already given outside this unit; never lowers it)",
    )
    raise_counter.add_argument("stem", help="the volume's file name stem")
    raise_counter.add_argument("n", type=int, help="the new counter: the highest capture number already given")
    raise_counter.add_argument("--apply", action="store_true",
                               help="write the counter; without it, only report what would be set")
    args = parser.parse_args(argv)

    from app.core.db import SessionLocal, init_db

    # Run as `python -m`, nothing has imported app.main, which is what
    # registers the models for the backend; without them the first query
    # fails resolving relationship("Project") on Record.
    init_db()
    db = SessionLocal()
    try:
        if args.command == "mark-freed":
            from app.core.offsite_mark_freed import mark_freed

            report = mark_freed(db, args.stem, apply=args.apply)
        elif args.command == "backfill-preview-digests":
            from app.core.preview_digests import backfill_preview_digests

            report = backfill_preview_digests(db, args.stem, apply=args.apply)
        elif args.command == "raise-capture-counter":
            from app.core.capture_counter import raise_capture_counter

            report = raise_capture_counter(db, args.stem, args.n, apply=args.apply)
        elif args.command == "adopt-map":
            report = adopt_rename_map(db, load_rename_map(args.map), apply=args.apply)
        else:
            report = adopt_objects(db, args.prefix, apply=args.apply)
    except (ValueError, VerificationUnavailable) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        db.close()
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
