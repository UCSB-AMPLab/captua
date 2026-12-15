"""The repair of an unfinished adoption of captures from the unit: the run itself (NEH-387).

repair answers POST /system/adoption/repair. It takes the repair's lock and
ADOPTION_LOCK without waiting, asks app.core.adopt_repair.precheck, holds
both volumes for file changes, sweeps the staging name, fetches every
missing file from the bucket into the staging directory, checks its digests,
derives the thumbnails from verified bytes, renames everything into place,
and runs the startup recovery again under the same lock. The rules, the
report, the refusals, the missing files and the staging directory itself
(staging_dir) are in app.core.adopt_repair, whose header describes the
whole repair. sweep_staging_at_startup is startup recovery's sweep of the
staging name. This module logs as app.core.adopt_repair.

Its tests are in backend/tests/unit (test_adopt_repair.py,
test_adopt_apply_branches.py, test_adoption_requests.py); run them with
pytest from backend/.

Version: 0.5.0
"""

import logging
import os
import secrets
from contextlib import ExitStack
from pathlib import Path
from typing import List, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core import adopt_journal
from app.core.adopt_repair import (
    _PAGE_KINDS, _REPAIR_LOCK, CATEGORY, CHANGED_MESSAGE, COPY_FAILED_MESSAGE, DIGEST_MESSAGE, HELD_MESSAGE,
    KEPT_MESSAGE, MESSAGES, NO_JOURNAL, NOT_POSSIBLE_MESSAGE, NOT_RUN, OBJECT_MISSING_MESSAGE, REPAIRED_ACTION,
    RUN_CHANGED_MESSAGE, TAKEN_MESSAGE, THUMBNAIL_MESSAGE, VOLUME_HELD, WRITE_MESSAGE, RepairRefused, _Missing,
    _volume, precheck, staging_dir,
)

logger = logging.getLogger("app.core.adopt_repair")


# ---------------------------------------------------------------------------
# The repair
# ---------------------------------------------------------------------------

def repair(db: Session, actor: Optional[str] = None, run_id: Optional[str] = None) -> dict:
    """POST /system/adoption/repair (module header); raises RepairRefused for the refusals.

    Both locks are taken without waiting, and whether each was taken goes to
    precheck, which refuses on it as on every other check. Holding
    ADOPTION_LOCK, the repair publishes itself (adopt_journal.running).
    With `run_id`, a journal with another run id, or none, is refused with
    `journal_changed` before anything else is checked or done. Every
    refusal raised once the journal was read names its volumes (`source`,
    `target`, None when it names none or cannot be read), and so does the
    answer.
    """
    got_repair = _REPAIR_LOCK.acquire(blocking=False)
    try:
        got_adoption = got_repair and adopt_journal.ADOPTION_LOCK.acquire(blocking=False)
        try:
            if got_adoption:
                adopt_journal.publish_running("repair")   # never raises
            return _repair(db, actor, repair_running=not got_repair,
                           adoption_running=got_repair and not got_adoption, run_id=run_id)
        finally:
            if got_adoption:
                # Nested, so the release runs whatever the withdrawal does (it never raises).
                try:
                    adopt_journal.clear_running()
                finally:
                    adopt_journal.lock_holder_request_id = None
                    adopt_journal.ADOPTION_LOCK.release()
    finally:
        if got_repair:
            _REPAIR_LOCK.release()


def _named(db: Session, journal) -> tuple:
    """(source, target) of a journal read, each {id, name, filename_stem} or None."""
    if not isinstance(journal, dict):
        return None, None
    try:
        return _volume(db, journal.get("source_id")), _volume(db, journal.get("target_id"))
    except Exception:  # noqa: BLE001 - a malformed id names no volume
        db.rollback()
        return None, None


def _repair(db: Session, actor: Optional[str], *, repair_running: bool, adoption_running: bool,
            run_id: Optional[str] = None) -> dict:
    try:
        journal = adopt_journal.read_journal()
    except adopt_journal.JournalUnreadable:
        journal = None
    else:
        journal = NO_JOURNAL if journal is None else journal
    if not (repair_running or adoption_running):
        adopt_journal.refine_running(journal)
    source, target = _named(db, journal)
    db.rollback()
    try:
        return _repair_read(db, actor, journal, repair_running=repair_running, adoption_running=adoption_running,
                            run_id=run_id, named={"source": source, "target": target})
    except RepairRefused as exc:
        exc.extra.setdefault("source", source)
        exc.extra.setdefault("target", target)
        raise


def _repair_read(db: Session, actor: Optional[str], journal, *, repair_running: bool, adoption_running: bool,
                 run_id: Optional[str], named: dict) -> dict:
    from app.core.export_jobs import export_jobs

    if run_id is not None and not (repair_running or adoption_running) and \
            (not isinstance(journal, dict) or journal.get("run_id") != run_id):
        raise RepairRefused(409, "journal_changed", RUN_CHANGED_MESSAGE, reason="journal_changed")
    checked = precheck(db, journal, repair_running=repair_running, adoption_running=adoption_running)
    db.rollback()
    if checked.refusal is not None:
        checked.raise_refusal()
    run_id = journal.get("run_id")
    staging = checked.staging
    with ExitStack() as stack:
        try:
            stack.enter_context(export_jobs.hold_for_file_changes(checked.volume_ids, HELD_MESSAGE))
        except HTTPException as exc:
            raise RepairRefused(409, "volume_held", HELD_MESSAGE, reason=VOLUME_HELD, detail=str(exc.detail)) from exc
        # The repair's first write: whatever is at the staging name goes (module header).
        if not _sweep_staging(staging):
            raise RepairRefused(409, "repair_write_failed", WRITE_MESSAGE, reason="staging_not_cleared",
                                staging=str(staging))
        placed = _fetch_and_place(checked.landed, checked.missing, staging) if checked.missing else []
        try:
            adopt_journal._require_own(run_id)
        except adopt_journal.JournalTaken as exc:
            raise RepairRefused(409, "journal_changed", CHANGED_MESSAGE,
                                fetched=[_entry(m) for m in placed]) from exc
        result = adopt_journal.recover_holding_lock(db)
    return {**_answer(db, journal, actor, placed, result), **named}


def _entry(m: _Missing) -> dict:
    return {"kind": m.kind, m.id_key: m.owner, "path": str(m.dest), "key": m.key}


def _answer(db: Session, journal: dict, actor: Optional[str], placed: List[_Missing], result: Optional[dict]) -> dict:
    from app.core import audit

    outcome = (result or {}).get("outcome")
    answer = {"result": {"completed": "finished", "reverted": "reverted"}.get(outcome, "unfinished"),
              "reason": (result or {}).get("reason"),
              "fetched": [_entry(m) for m in placed if m.kind != "thumbnail"],
              "derived": [_entry(m) for m in placed if m.kind == "thumbnail"]}
    if answer["result"] == "unfinished":
        answer["code"] = (result or {}).get("code")
        answer["message"] = KEPT_MESSAGE if placed else MESSAGES.get(answer["code"], MESSAGES[NOT_RUN])
    names = ", ".join(m.dest.name for m in placed)
    audit.log_event(db, level="WARN", category=CATEGORY, action=REPAIRED_ACTION, actor=actor,
                    subject=journal.get("target_stem"),
                    detail=(f"source={journal.get('source_id')} ({journal.get('source_stem')}) "
                            f"target={journal.get('target_id')} result={answer['result']} "
                            f"files={len(placed)}: {names}")[:500])
    return answer


def _sweep_staging(path: Path) -> bool:
    """Remove whatever is at the staging name `path`; True when nothing is left there. Never raises.

    The name belongs to the repair by itself (module header): a directory
    goes whole, by shutil.rmtree, which removes a symbolic link inside it
    without following it; a symbolic link at the name is unlinked, never
    followed; a file is unlinked.
    """
    import shutil

    try:
        if not os.path.lexists(path):
            return True
        if path.is_symlink() or not path.is_dir():
            path.unlink()
        else:
            shutil.rmtree(path)
        return not os.path.lexists(path)
    except Exception as exc:  # noqa: BLE001 - a sweep never raises
        logger.error(f"Adoption repair: {path} could not be removed: {exc!r}")
        return False


def sweep_staging_at_startup() -> None:
    """Startup recovery's sweep of the staging directory under the current projects root; never raises."""
    try:
        _sweep_staging(staging_dir())
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Adoption repair: the staging sweep at startup failed: {exc!r}")


def _staged_name(m: "_Missing") -> str:
    return f"{secrets.token_hex(6)}-{m.dest.name}.part"


def _place(staging: Path, dest: Path) -> None:
    os.rename(staging, dest)


def _fetch_and_place(landed: bool, missing: List[_Missing], staging: Path) -> List[_Missing]:
    """Fetch and verify every missing file, derive the thumbnails from verified bytes, then place them all.

    Everything is staged in `staging`, the one directory this repair uses
    from start to end, cleanups included; the renames into the volumes are
    the only writes there, made once every file is ready. A refusal or an
    error before them removes the staging directory and changes nothing.
    """
    from app.core.storage_override import refuse_writes_under_unusable_root

    try:
        for m in missing:
            m.dest = m.new if landed else m.old
            _check_destination(m.dest)
        refuse_writes_under_unusable_root([m.dest for m in missing] + [staging])
        staging.mkdir(mode=0o700)
        ready, fetched, index = _fetch_all(missing, staging)
        _derive_all(missing, staging, ready, fetched, index)
        _place_all(ready)
    except OSError as exc:
        logger.error(f"Adoption repair: a fetched file could not be written: {exc}")
        _sweep_staging(staging)
        raise RepairRefused(409, "repair_write_failed", WRITE_MESSAGE) from exc
    except Exception:
        _sweep_staging(staging)
        raise
    # A BaseException (a kill) leaves the staging directory as a dead process would; the next repair or start
    # removes it.
    _sweep_staging(staging)
    return [m for _, m in ready]


def _fetch_all(missing: List[_Missing], staging: Path) -> tuple:
    """([(staged path, missing)], {(kind, owner): staged path}, the fixity index) of every file but the thumbnails,
    each fetched into `staging`, verified and synced."""
    from app.core import offsite_restore

    ready: List[tuple] = []
    fetched = {}
    index = None
    for m in (x for x in missing if x.kind != "thumbnail"):
        path = staging / _staged_name(m)
        rc, error = offsite_restore._copy_result(m.key, path)
        if error is not None:
            logger.warning(f"Adoption repair: {error}")
            if rc in offsite_restore.ABSENT_RETURN_CODES:
                raise RepairRefused(409, "repair_object_missing", OBJECT_MISSING_MESSAGE, file=_entry(m))
            raise RepairRefused(503, "repair_copy_failed", COPY_FAILED_MESSAGE, file=_entry(m))
        index = _verify(path, m, m.sha1, m.sha256, index, "repair_digest_mismatch")
        offsite_restore._fsync_file(path)
        fetched[(m.kind, m.owner)] = path
        ready.append((path, m))
    return ready, fetched, index


def _derive_all(missing: List[_Missing], staging: Path, ready: List[tuple], fetched: dict, index) -> None:
    """Derive every thumbnail into `staging`, from its fetched source or a verified copy on disk; add it to `ready`."""
    for m in (x for x in missing if x.kind == "thumbnail"):
        source = fetched.get(m.source)
        if source is None:
            # A copy on disk: hashed now against what the records hold for it.
            index = _verify(m.source_path, m, m.source_sha1, None, index, "repair_not_possible",
                            source_kind=m.source[0])
            source = m.source_path
        ready.append((_derive_thumbnail(m, source, staging), m))


def _place_all(ready: List[tuple]) -> None:
    """Refuse a destination taken meanwhile, then rename every staged file into place and sync the directories."""
    from app.core import offsite_restore

    for _, m in ready:
        if os.path.lexists(m.old) or os.path.lexists(m.new):
            raise RepairRefused(409, "repair_destination_taken", TAKEN_MESSAGE, file=_entry(m))
    for path, m in ready:
        _place(path, m.dest)
    for directory in sorted({m.dest.parent for _, m in ready}):
        offsite_restore._fsync_dir(directory)


def _verify(path: Path, m: "_Missing", sha1: Optional[str], sha256: Optional[str], index, code: str,
            source_kind: Optional[str] = None):
    """Check `path` against the SHA1 and the sha256 recorded for it; return the fixity index, built at most once.

    For a fetched file the refusal is `code`; for a thumbnail's source on
    disk it is repair_not_possible, the thumbnail being
    `thumbnail_source_unverified`.
    """
    from app.core import offsite_freeing
    from app.core.integrity import _sha256

    def refuse(digest):
        if source_kind is not None:
            raise RepairRefused(409, "repair_not_possible", NOT_POSSIBLE_MESSAGE,
                                missing=[{**m.as_dict(), "repairable": False,
                                          "why_not": "thumbnail_source_unverified"}])
        raise RepairRefused(409, code, DIGEST_MESSAGE, file=_entry(m), digest=digest)

    if offsite_freeing._stable_sha1(path) != sha1:
        refuse("sha1")
    kind = source_kind or m.kind
    if sha256 is None and kind in _PAGE_KINDS:
        index = index or _fixity_index()
        sha256 = _page_sha256(index, kind, m)
    if sha256 is not None and _sha256(path) != sha256:
        refuse("sha256")
    return index


def _check_destination(dest: Path) -> None:
    from app.core.paths import resolve_within_storage

    if resolve_within_storage(str(dest)) is None:
        raise RepairRefused(409, "repair_not_possible", NOT_POSSIBLE_MESSAGE,
                            missing=[{"path": str(dest), "why_not": "outside_storage"}])


def _fixity_index():
    from app.core import config
    from app.core.integrity import build_fixity_index

    return build_fixity_index(config.settings.projects_dir.resolve())


def _page_sha256(index, kind: str, m: "_Missing") -> Optional[str]:
    """The manifests' sha256 for an image's master (by the image) or preview (by its path), or None.

    For a thumbnail's source, `m` is the thumbnail and the paths looked up
    are its source's; for a fetched file, its own.
    """
    old, new = (m.old, m.new) if m.source_path is None else (m.source_path, m.source_path)
    if kind == "master":
        found = index.expected(m.capture_id, m.owner, old.resolve())
        return found or index.expected(m.capture_id, None, new.resolve())
    return index.expected(m.capture_id, None, old.resolve()) or index.expected(m.capture_id, None, new.resolve())


def _derive_thumbnail(m: "_Missing", source: Path, staging: Path) -> Path:
    """Make the thumbnail again from verified bytes, written by generate_thumbnail into the staging directory."""
    from app.core import thumbnail, offsite_restore

    try:
        made = thumbnail.generate_thumbnail(source, staging)
    except Exception as exc:  # noqa: BLE001 - Pillow raises many kinds
        logger.warning(f"Adoption repair: the thumbnail {m.dest.name} could not be made from {source}: {exc}")
        made = None
    if not made:
        raise RepairRefused(409, "repair_thumbnail_failed", THUMBNAIL_MESSAGE, file=_entry(m))
    offsite_restore._fsync_file(Path(made))
    return Path(made)
