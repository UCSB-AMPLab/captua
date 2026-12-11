"""Freeing a received volume's files from the card (NEH-227 follow-up).

free_volume checks what can be refused at once (_prepare_free: the stem, the
receipt, the records to send, the upload hold, offline mode, the listing),
then runs _free_work under hold_for_file_changes: it makes the reduced
previews the files about to go lack (_make_reduced_previews), hashes each
file (_hash_to_free, _stable_sha1), checks the hash against a fresh listing,
commits the freed state under the record's row lock and only then unlinks
the file (_free_one), and writes the run manifest and the system log event
(_log_free_summary). The background job that runs it is in
app.core.offsite_free_jobs.

The rules, and the helpers the free shares with the restore and mark-freed,
are in app.core.offsite_free. This module logs under app.core.offsite_free.

Its tests are in backend/tests/unit (test_offsite_free*.py,
test_offsite_job_registry.py, test_storage_reserve_and_freeable.py) and
backend/tests/integration (test_pg_offsite_restore_delete.py); run them
with pytest from backend/.

Version: 0.5.0
"""

import logging
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core.catalogue_backup import VerificationUnavailable
from app.core.offsite_free import (
    FREED_ACTION, FreeRefused, HOLD_MESSAGE, LISTING_MESSAGE, RECORDS_NOT_SENT, _Hold, _Listed,
    _Object, _RecordToSend, _RunManifest, _check_listing, _digest_refusal, _fixity_index,
    _image_exists, _layout_refusal, _listing_refusal, _log, _now, _objects, _require_received,
    _stem_volume, restore_available,
)
from app.core import offsite_free

logger = logging.getLogger("app.core.offsite_free")


# ---------------------------------------------------------------------------
# Freeing
# ---------------------------------------------------------------------------

def _stable_sha1(path: Path) -> Optional[str]:
    """The file's SHA1 alone (no sha256: freeing hashes every master), or None if it changed or could not be read."""
    import hashlib

    try:
        before = path.stat()
        sha1 = hashlib.sha1()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                sha1.update(chunk)
        after = path.stat()
    except OSError as exc:
        logger.warning("Could not read %s: %s", path, exc)
        return None
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        return None
    return sha1.hexdigest()


def _make_reduced_previews(objects: list) -> dict:
    """Make the reduced preview of each image among `objects` that has none, before any of their files is removed.

    Each image once, whether its master, its preview or both are to be
    freed. An image in the name-based layout is skipped: it is refused
    below (_layout_refusal) and keeps its files. `made` counts the previews
    made now, `failed` lists the images that have none and cannot have one
    made (a file Pillow cannot read, a RAW master without a preview); they
    are freed all the same and show their thumbnail afterwards.
    """
    from app.core import reduced_preview

    made, failed, seen = 0, [], set()
    for obj in objects:
        if obj.image_id in seen or obj.old_layout:
            continue
        seen.add(obj.image_id)
        if reduced_preview.existing(obj.image_id, obj.file_path) is not None:
            continue
        if reduced_preview.ensure(obj.image_id, obj.file_path) is not None:
            made += 1
        else:
            failed.append(obj.image_id)
    if failed:
        logger.warning("No reduced preview could be made for %d image(s) about to be freed: %s",
                       len(failed), failed[:20])
    return {"made": made, "failed": failed}


def _free_work(db: Session, volume_id: int, stem: str, actor: Optional[str]) -> dict:
    """Hash, list again, and free what passes. Runs under the caller's hold.

    The volume is checked again (_stem_volume, _require_sent) before
    anything else; the missing reduced previews are made before any file
    is removed; each object is hashed (_hash_to_free), the bucket listed,
    and each object that passes is freed by _free_one, which marks the row
    under its record's lock and commits before it unlinks the file.
    """
    volume = _stem_volume(db, volume_id)  # again, in the job: the request's check is a moment old
    # Volume-wide, once: a record captured since the request stops the free too. A record that
    # becomes one to send during the hashing is caught per record, under its lock (_lock_and_recheck).
    offsite_free._require_sent(db, volume)
    objects = _objects(db, volume_id, freed=False)
    reduced = _make_reduced_previews(objects)
    refused, hashed = [], []
    index = _fixity_index(db, volume)
    for obj in objects:
        refusal, size = _hash_to_free(obj, index)
        if refusal is not None:
            refused.append(refusal)
        else:
            hashed.append((obj, size))

    # Listed after the hashing, so the check is as fresh as it can be when the file goes.
    listed = offsite_free._listings(o.key for o, _ in hashed) if hashed else {}

    manifest = _RunManifest(stem, "freed")
    freed = []
    stopped = None
    # The summary is logged however the run ends, so files freed before a refusal part-way (an adoption's
    # journal read under a record's lock, _lock_and_recheck) or an error have their `volume_freed` event.
    try:
        for obj, size in hashed:
            refusal, entry = _free_one(db, obj, size, listed.get(obj.key))
            if refusal is not None:
                refused.append(refusal)
                continue
            freed.append(entry)
            manifest.write(entry)
    except Exception as exc:
        stopped = exc
        raise
    finally:
        total = sum(f["bytes"] for f in freed)
        _log_free_summary(db, actor, stem, freed, refused, total, manifest, stopped)

    return {"volume_id": volume_id, "filename_stem": stem,
            "freed": {"files": len(freed), "bytes": total},
            "files": freed, "refused": refused,
            "manifest": str(manifest.path) if manifest.path else None,
            "restorable": restore_available(),
            "reduced_previews": reduced}


def _log_free_summary(db: Session, actor: Optional[str], stem: str, freed: list, refused: list, total: int,
                      manifest: _RunManifest, stopped: Optional[BaseException]) -> None:
    """Log the `volume_freed` event of a run that freed, refused or stopped; WARN unless every file was freed."""
    if freed or refused or stopped is not None:
        _log(db, action=FREED_ACTION, level="WARN" if refused or stopped is not None else "INFO",
             actor=actor, stem=stem,
             detail=f"files={len(freed)} bytes={total} refused={len(refused)}"
                    + (f" manifest={manifest.path.name}" if manifest.path else "")
                    + (f" stopped: {_stop_reason(stopped)}" if stopped is not None else ""))


def _hash_to_free(obj: _Object, index) -> tuple:
    """(refusal, None) for an object that cannot be freed as it is on the card, or (None, its size).

    In this order: the name-based layout and a preview without a sha256
    (_layout_refusal, _digest_refusal); no local file; a size or SHA1 that
    cannot be read; a SHA1 that differs from the offsite row's.
    """
    refusal = _layout_refusal(obj) or _digest_refusal(obj, index)
    if refusal is not None:
        return refusal, None
    if obj.path is None or not obj.path.is_file():
        return obj.entry(reason="local_file_missing"), None
    try:
        size = obj.path.stat().st_size
    except OSError:
        size = None
    local = _stable_sha1(obj.path)
    if local is None or size is None:
        return obj.entry(reason="local_file_unreadable"), None
    if local != obj.sha1:
        return obj.entry(reason="local_sha1_differs", local_sha1=local, expected_sha1=obj.sha1), None
    return None, size


def _free_one(db: Session, obj: _Object, size: int, listed: Optional[_Listed]) -> tuple:
    """Free one hashed object: (refusal, None), or (None, the manifest entry) once its file is gone.

    The listing is checked first. Then, under the record's row lock
    (_set_freed with refuse_to_send, through _lock_and_recheck), the record
    is checked again and the row marked freed and committed; only after
    that commit is the file unlinked. A failed unlink clears the freed
    state again.
    """
    refusal = _listing_refusal(obj, listed)
    if refusal is not None:
        return refusal, None
    at = _now()
    try:
        marked = offsite_free._set_freed(db, obj, at=at, size=size, refuse_to_send=True)
    except _RecordToSend:
        # Its record became one to send during the hashing; the file stays on the card.
        return obj.entry(reason=RECORDS_NOT_SENT), None
    if not marked:
        # Deleted, or its path changed, since the work list was read.
        return obj.entry(reason="changed"), None
    # The record's lock is released at that commit, so a delete can run
    # between it and the unlink. The delete removes the row and then the
    # same file; whichever unlink comes second finds nothing. Either way
    # the row and the card agree, and only the report has to say which.
    # A take-back in the same gap finds the file freed, as after a finished
    # free (see the module docstring); the unlink stays after the commit.
    try:
        obj.path.unlink()
    except FileNotFoundError:
        if not _image_exists(db, obj.image_id):
            return obj.entry(reason="changed"), None
    except OSError as exc:
        logger.warning("Freed state set but %s could not be removed; clearing it: %s", obj.path, exc)
        offsite_free._set_freed(db, obj, at=None, size=None)
        return obj.entry(reason="could_not_remove", error=str(exc)[:200]), None
    return None, obj.entry(bytes=size, sha1=obj.sha1, freed_at=at.isoformat())


def _stop_reason(exc: BaseException) -> str:
    """A refusal's code, or the error's type: what cut a free or a restore short, without paths."""
    detail = getattr(exc, "detail", None)
    if isinstance(detail, dict) and detail.get("code"):
        return str(detail["code"])
    return type(exc).__name__


OFF_IN_THIS_MODE = "off_in_this_mode"
# Freeing removes the unit's copy because the bucket keeps one. In offline mode
# the bucket copy is no longer kept up, so no local copy is removed or marked
# removed; reading from the bucket (restore, the dry run) stays allowed.
OFFLINE_MESSAGE = ("The unit is in offline mode, so the bucket copy is not kept up and no file on the unit is "
                   "freed or marked freed. Switch to a mode with the offsite copy to free space.")


def _refuse_offline(db: Session) -> None:
    """FreeRefused (409, code off_in_this_mode) in offline mode (app.core.unit_mode); backup and fisqua pass."""
    from app.core import unit_mode

    if not unit_mode.offsite_on(db):
        raise FreeRefused(OFFLINE_MESSAGE, detail={"code": OFF_IN_THIS_MODE, "mode": unit_mode.mode(db)})


def _prepare_free(db: Session, volume_id: int):
    """The checks a free must pass before it starts; returns (volume, hold). The caller releases the hold.

    Refused while the offsite upload hold exists (app.core.offsite_hold): an
    upgrade's one-time commands may still be completing the volume's offsite
    rows and freed state. Read when a free starts; a free already running
    when the file is created runs to its end.
    """
    from app.core import offsite_hold

    _refuse_offline(db)
    if offsite_hold.is_held():
        raise FreeRefused(HOLD_MESSAGE, detail={"hold_file": str(offsite_hold.hold_file())})
    volume = _stem_volume(db, volume_id)
    _require_received(db, volume)
    offsite_free._require_sent(db, volume)
    hold = _Hold(volume_id)
    try:
        _check_listing(_objects(db, volume_id, freed=False))
    except BaseException:
        hold.release()
        raise
    return volume, hold


def free_volume(db: Session, volume_id: int, actor: Optional[str] = None) -> dict:
    """Free the volume's files in this thread. Raises FreeRefused for what the route answers 409 to."""
    volume, hold = _prepare_free(db, volume_id)
    try:
        return _free_work(db, volume_id, volume.filename_stem, actor)
    except VerificationUnavailable as exc:
        raise FreeRefused(LISTING_MESSAGE, detail={"error": str(exc)}) from exc
    finally:
        hold.release()
