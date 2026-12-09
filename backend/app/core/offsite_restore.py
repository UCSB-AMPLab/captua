"""Restoring a freed volume's files from the bucket (NEH-227 follow-up).

restore_volume reads each freed object through OFFSITE_READ_REMOTE
(read_remote_path), one object at a time under the upload's transfer_lock
and bandwidth cap (_copy_from_bucket, _copy_result), to a staging file
beside its final name; checks its SHA1 against the offsite row; and moves it
into place with os.replace under the record's row lock (_place), never over
a file already at the path. The copy and the fsync helpers are also used by
app.core.adopt_repair and app.core.full_size_fetch.

The rules are in app.core.offsite_free. This module logs under
app.core.offsite_free.

Its tests are in backend/tests/unit (test_offsite_free*.py,
test_offsite_job_registry.py, test_storage_reserve_and_freeable.py) and
backend/tests/integration (test_pg_offsite_restore_delete.py); run them
with pytest from backend/.

Version: 0.5.0
"""

import logging
import os
import secrets
import subprocess
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core import config
from app.core.catalogue_backup import _rclone_argv, transfer_lock
from app.core.offsite_free import (
    FreeRefused, NO_READ_REMOTE_MESSAGE, RESTORED_ACTION, _COPY_TIMEOUT_SECONDS, _Hold, _Object,
    _RunManifest, _columns, _layout_refusal, _lock_and_recheck, _log, _now, _objects,
    _stem_volume, restore_available,
)
from app.core.offsite_freeing import _stop_reason
from app.core import offsite_free, offsite_freeing

logger = logging.getLogger("app.core.offsite_free")


# ---------------------------------------------------------------------------
# Restore
# ---------------------------------------------------------------------------

def read_remote_path(key: str) -> str:
    return f"{config.settings.OFFSITE_READ_REMOTE.strip().rstrip('/')}/{key.strip('/')}"


# rclone's exit codes for a source directory or file that is not there.
ABSENT_RETURN_CODES = (3, 4)


def _copy_from_bucket(key: str, dest: Path) -> Optional[str]:
    """`rclone copyto` one object from the read remote to `dest`; an error message, or None on success.

    --inplace, so rclone writes `dest` itself rather than a `.partial` file
    of its own beside it: the staging name is the only name a killed copy
    can leave. Under the upload's transfer_lock and OFFSITE_BWLIMIT, so one
    rclone transfer runs at a time and the unit's link carries the same
    load whichever way the bytes go.
    """
    return _copy_result(key, dest)[1]


def _copy_result(key: str, dest: Path) -> tuple:
    """(rclone's return code or None when it did not run to an end, error message or None) of _copy_from_bucket."""
    argv = _rclone_argv("copyto", read_remote_path(key), str(dest), "--inplace",
                        "--bwlimit", config.settings.OFFSITE_BWLIMIT)
    try:
        with transfer_lock:
            result = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                                    timeout=_COPY_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return None, f"the copy of {key} did not finish within {_COPY_TIMEOUT_SECONDS}s"
    except OSError as exc:
        return None, f"rclone could not be started ({argv[0]}): {exc}"
    if result.returncode != 0:
        return result.returncode, (f"the copy of {key} failed (rc={result.returncode}): "
                                   f"{(result.stderr or result.stdout or '').strip()[:300]}")
    return 0, None


def _fsync_file(path: Path) -> None:
    """fsync a file's contents; raises OSError, which refuses the restore of that file."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_dir(directory: Path) -> None:
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _restore_one(db: Session, obj: _Object) -> tuple:
    """(entry, None) when restored, (None, refusal) otherwise."""
    from app.core.storage_override import refuse_writes_under_unusable_root

    target = obj.path
    if target is None:
        return None, obj.entry(reason="outside_storage")
    # Before anything is created: with the drive gone, its mount point is a
    # directory on the card, and a file restored there would vanish under the
    # drive when it returns, with its freed state already cleared. Raises
    # StorageUnavailableError, which ends the job and clears nothing more.
    refuse_writes_under_unusable_root([target])
    if target.exists():
        # Put back by other means. Never overwritten: kept as it is, and the
        # state cleared only when the bytes are the object's.
        if target.is_file() and offsite_freeing._stable_sha1(target) == obj.sha1:
            if offsite_free._set_freed(db, obj, at=None, size=None):
                return obj.entry(bytes=target.stat().st_size, sha1=obj.sha1, already_present=True), None
            return None, obj.entry(reason="changed")
        return None, obj.entry(reason="local_file_differs")

    target.parent.mkdir(parents=True, exist_ok=True)
    # `.<name>.<token>.part` beside the final name: the same file system, so
    # os.replace is atomic, and a name app.core.volume_layout reads as a
    # leftover temporary file rather than as a foreign one.
    staging = target.parent / f".{target.name}.{secrets.token_hex(4)}.part"
    try:
        error = _copy_from_bucket(obj.key, staging)
        if error is not None:
            return None, obj.entry(reason="copy_failed", error=error)
        copied = offsite_freeing._stable_sha1(staging)
        if copied != obj.sha1:
            return None, obj.entry(reason="sha1_differs", copied_sha1=copied, expected_sha1=obj.sha1)
        size = staging.stat().st_size
        # On disk before it can take the final name and the state is cleared,
        # as capture.utils.atomic_write does: otherwise a power cut could
        # leave a cleared state over a truncated file, which a later restore
        # would find in place and skip. Done before _place, so the record's
        # lock is not held across it.
        _fsync_file(staging)
        placed = _place(db, obj, staging, target)
    except OSError as exc:
        db.rollback()
        return None, obj.entry(reason="could_not_write", error=str(exc)[:200])
    finally:
        try:
            staging.unlink(missing_ok=True)
        except OSError:
            pass
    if placed is not True:
        return None, obj.entry(reason=placed)
    return obj.entry(bytes=size, sha1=obj.sha1), None


def _place(db: Session, obj: _Object, staging: Path, target: Path):
    """Move the verified staging copy into place and clear the freed state, under the record's lock.

    True when placed; otherwise the refusal's reason, with the staging copy
    left for the caller to remove. A delete that committed during the copy
    leaves no row, so nothing is placed and nothing is written back to the
    card ("changed"). A delete waiting on the lock runs after this commit and
    removes the placed file with its row. If the commit fails after the
    replace, the file is back and still marked freed; the next restore finds
    it in place with the object's SHA1 and clears the state.
    """
    from app.models.record import RecordImage

    at_col, bytes_col = _columns(obj.kind)
    if not _lock_and_recheck(db, obj, freed=True):
        db.rollback()
        return "changed"
    if target.exists():
        db.rollback()
        return "local_file_differs"
    os.replace(staging, target)
    _fsync_dir(target.parent)
    (db.query(RecordImage).filter(RecordImage.id == obj.image_id)
     .update({at_col: None, bytes_col: None}, synchronize_session=False))
    db.commit()
    return True


def _restore_work(db: Session, volume_id: int, stem: str, actor: Optional[str]) -> dict:
    _stem_volume(db, volume_id)  # again, in the job: the request's check is a moment old
    manifest = _RunManifest(stem, "restored")
    restored, refused = [], []
    stopped = None
    try:
        for obj in _objects(db, volume_id, freed=True):
            refusal = _layout_refusal(obj)
            if refusal is None:
                entry, refusal = _restore_one(db, obj)
            if refusal is not None:
                logger.warning("Restore of %s (%s) refused: %s", obj.key, obj.kind, refusal["reason"])
                refused.append(refusal)
                continue
            entry["restored_at"] = _now().isoformat()
            restored.append(entry)
            manifest.write(entry)
    except Exception as exc:
        stopped = exc
        raise
    finally:
        total = sum(r["bytes"] for r in restored)
        _log_restore_summary(db, actor, stem, restored, refused, total, manifest, stopped)
    return {"volume_id": volume_id, "filename_stem": stem,
            "restored": {"files": len(restored), "bytes": total},
            "files": restored, "refused": refused,
            "manifest": str(manifest.path) if manifest.path else None}


def _log_restore_summary(db: Session, actor: Optional[str], stem: str, restored: list, refused: list, total: int,
                         manifest: _RunManifest, stopped: Optional[BaseException]) -> None:
    """Log the `volume_restored` event of a run that restored, refused or stopped; WARN unless every file came back."""
    if restored or refused or stopped is not None:
        _log(db, action=RESTORED_ACTION, level="WARN" if refused or stopped else "INFO", actor=actor,
             stem=stem,
             detail=f"files={len(restored)} bytes={total} refused={len(refused)}"
                    + (f" manifest={manifest.path.name}" if manifest.path else "")
                    + (f" stopped: {_stop_reason(stopped)}" if stopped is not None else ""))


def _prepare_restore(db: Session, volume_id: int):
    from app.core.storage_override import refuse_writes_under_unusable_root
    from capture.project_manager import volume_root

    # Not refused in offline mode: restore reads from the bucket and sends nothing out.
    volume = _stem_volume(db, volume_id)
    if not restore_available():
        raise FreeRefused(NO_READ_REMOTE_MESSAGE)
    # StorageUnavailableError, which the app answers with 503, as it does for
    # every other writer; each file is checked again before it is written.
    refuse_writes_under_unusable_root([volume_root(volume.filename_stem, config.settings.projects_dir)])
    return volume, _Hold(volume_id)


def restore_volume(db: Session, volume_id: int, actor: Optional[str] = None) -> dict:
    """Restore the volume's freed files in this thread. Raises FreeRefused for the 409s."""
    volume, hold = _prepare_restore(db, volume_id)
    try:
        return _restore_work(db, volume_id, volume.filename_stem, actor)
    finally:
        hold.release()
