"""The purge of expired testing work, clear, and the hourly scheduler (NEH-391).

purge_volume removes a testing volume tree: it marks the tree with
REMOVING_AT and commits, takes the rows FOR UPDATE SKIP LOCKED, removes the
files and then deletes the rows in one transaction (_purge_volume), and is
held back while a USB copy reads the volume (_hold_against_copies).
purge_expired removes every volume past its date and every empty testing
project (_purge_expired), and clear removes the whole testing space; one
run at a time holds _purge_lock. TestingExpiryScheduler runs the purge
hourly, and testing_expiry_scheduler is the one scheduler the backend
process has.

The dates and locks are in app.core.testing_space_expiry, and the files in
app.core.testing_space_files. This module logs under app.core.testing_space.

Its tests are in backend/tests/unit (test_testing_space_*.py); run them
with pytest from backend/.

Version: 0.5.0
"""

from __future__ import annotations

import logging as _logging
import threading as _threading
from datetime import datetime as _datetime, timedelta as _timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.core.scheduler_control import StoppableWorker as _StoppableWorker
from app.core.testing_space import REMOVING_AT, _log
from app.core.testing_space_expiry import (
    NotTestingWork, _lock_tree, _naive, _outside_child, _refuse_real_project, effective_expiry,
    refuse_real_work,
)
from app.core.testing_space_files import _known_roots, _log_left, _remove_named_files
from app.core import testing_space_expiry, testing_space_files

_logger = _logging.getLogger("app.core.testing_space")

# The hourly run (TestingExpiryScheduler): how long it waits after start-up, then between runs.
PURGE_START_DELAY_SECONDS = 300
PURGE_INTERVAL_SECONDS = 3600

# One purge run at a time: the scheduler's tick and POST /system/testing/clear.
_purge_lock = _threading.Lock()


# ---------------------------------------------------------------------------
# The purge, clear and the scheduler
# ---------------------------------------------------------------------------

# Why purge_volume is called: the hourly expiry reads the dates again under the locks; a clear and the
# testing account's own delete remove the volume whatever its date.
FOR_EXPIRY = "expiry"
FOR_CLEAR = "clear"
FOR_DELETE = "delete"


def _tree_due(db: Session, ids, now: _datetime) -> bool:
    """Whether a locked tree is still due: marked already, or every volume's effective_expiry past `now`, read now."""
    from app.core import unit_mode
    from app.models.volume import Volume

    term = _timedelta(days=unit_mode.testing_settings(db).expiry_days)
    volumes = db.query(Volume).filter(Volume.id.in_(list(ids))).populate_existing().all()
    if any(_naive(v.testing_expires_at) == REMOVING_AT for v in volumes):
        return True
    return all(effective_expiry(v, term) < now for v in volumes)


def purge_volume(db: Session, volume, *, reason: str = FOR_CLEAR, now: Optional[_datetime] = None) -> bool:
    """Remove one testing volume completely: its sub-volumes, records, images and their rows, its files, its rows.

    NotTestingWork, before anything is read or removed, for a volume that
    is not testing work. Answers True once it is gone, and False, with no
    row removed, when it is left for a later run: a capture holds a row of
    its tree, the tree keeps changing, a known projects root cannot be read
    or a file cannot be removed, a USB copy is reading a volume of the tree
    (app.core.usb_copy), or, for `reason` FOR_EXPIRY, the tree is no longer
    due once its locks are held. From the first lock pass to its end it
    holds the tree with export_jobs.hold_for_file_changes, so no USB copy of
    it starts meanwhile.

    The rows removed are the volumes' records and, from those,
    record_images, camera_settings, exif_data, offsite_objects,
    record_annotations, record_rejections and record_status_changes (also
    those that name the volumes once their record is gone), and the
    volumes' fisqua_outbox and fisqua_status rows. On every projects root
    the unit knows, each image's files (_row_files) and each `<stem>/`'s
    manifests are unlinked when they pass the check (_testing_place), the
    manifest removed and never retired, and the directories removed when
    empty. A file refused by the check, and a directory left non-empty, are
    logged `testing_purge_file_left` and do not hold the rows.

    In order: the tree is read and locked, and read again under the locks
    (_lock_tree); for expiry its dates are read again (_tree_due); every
    volume's testing_expires_at is set to REMOVING_AT and that alone
    committed; the tree is read and locked again; the files go; the rows go,
    in one commit, and only for the set read and locked in that pass, and
    only when no volume outside it has its parent inside it. A crash after
    the mark leaves every row, each volume marked REMOVING_AT, and part or
    none of the files: such a volume takes no capture, upload or new
    sub-volume (404), keeps its mark, and is removed by the next expiry run
    or clear.
    """
    refuse_real_work(volume)
    from contextlib import ExitStack

    with ExitStack() as holds:
        return _purge_volume(db, volume, reason, now, holds)


def _hold_against_copies(holds, ids) -> bool:
    """export_jobs.hold_for_file_changes on `ids`, kept until `holds` closes; False when a USB copy holds one of them.

    While it is held no USB copy of these volumes starts (export_jobs.hold_for_copy).
    """
    from fastapi import HTTPException
    from app.core.export_jobs import USB_COPY_MESSAGE, export_jobs

    try:
        holds.enter_context(export_jobs.hold_for_file_changes(list(ids), USB_COPY_MESSAGE))
    except HTTPException:
        return False
    return True


def copy_running_in(db: Session, volume_id: int) -> bool:
    """Whether a USB copy holds this volume or one of its sub-volumes now."""
    from app.core.export_jobs import export_jobs

    return export_jobs.copying(testing_space_expiry._subtree(db, volume_id))


def _mark_for_removal(db: Session, root_id: int, reason: str, now, holds):
    """_purge_volume's first step: the tree's ids once it is marked removing and committed; None, rolled back,
    when it is left."""
    from app.models.volume import Volume

    locked = _lock_tree(db, root_id, "before_lock")
    if locked is None:
        return None
    ids, _records = locked
    # A tree a USB copy is reading is left; from here no copy of it starts.
    if not _hold_against_copies(holds, ids):
        db.rollback()
        return None
    for row in db.query(Volume).filter(Volume.id.in_(ids)).populate_existing().all():
        refuse_real_work(row)
    if reason == FOR_EXPIRY and not _tree_due(db, ids, _naive(now) or testing_space_expiry._now()):
        db.rollback()
        return None
    # The mark, committed alone before any file goes: from here the volumes
    # take nothing new, and a crash leaves them to the next run.
    db.query(Volume).filter(Volume.id.in_(ids), Volume.testing.is_(True)).update(
        {Volume.testing_expires_at: REMOVING_AT}, synchronize_session=False)
    db.commit()
    return ids


def _purge_volume(db: Session, volume, reason: str, now, holds) -> bool:
    """purge_volume's work, with `holds` open for its holds against USB copies."""
    from app.models.volume import Volume
    from app.models.record import RecordImage

    root_id = volume.id
    ids = _mark_for_removal(db, root_id, reason, now, holds)
    if ids is None:
        return False
    testing_space_expiry._purge_hook("after_mark", db, ids)

    locked = _lock_tree(db, root_id, None)
    if locked is None:
        return False
    ids, record_ids = locked
    if not _hold_against_copies(holds, ids):
        db.rollback()
        return False
    volumes = db.query(Volume).filter(Volume.id.in_(ids)).populate_existing().all()
    for row in volumes:
        refuse_real_work(row)
    if _outside_child(db, ids):
        db.rollback()
        _logger.error("Testing volume %s has a sub-volume outside the locked tree; it is left", root_id)
        return False
    image_ids = [i for (i,) in db.query(RecordImage.id).filter(RecordImage.record_id.in_(record_ids)).all()] \
        if record_ids else []
    left = testing_space_files._remove_volume_files(db, stems=[row.filename_stem for row in volumes], image_ids=image_ids)
    if left is None:
        db.rollback()
        return False
    testing_space_expiry._purge_hook("after_files", db, ids)
    if _outside_child(db, ids):
        db.rollback()
        _logger.error("Testing volume %s has a sub-volume outside the locked tree; it is left", root_id)
        return False
    _log_left(db, left)
    testing_space_files._delete_volume_rows(db, ids, record_ids, image_ids)
    db.commit()
    db.expire_all()
    return True


def _purge_project(db: Session, project) -> bool:
    """Remove a testing project that holds no volume: its records in no volume, its directory, manifest included, its row.

    False, with nothing removed, when it holds a volume or a record in one,
    a transaction holds its row or one of its records, a known projects
    root cannot be read, or a file cannot be removed. Its records' files and
    its directory's manifests are removed by name, and the directory removed
    when empty, on every projects root the unit knows (_remove_named_files). A
    testing project is never the unit's default project
    (unit_mode.stored_default_project passes it over), and the default
    project's foreign key is set null on delete.
    """
    from pathlib import Path
    from app.core.paths import project_dir_name
    from app.core.project_names import is_testing_directory
    from app.models.volume import Volume
    from app.models.project import Project
    from app.models.project_member import ProjectMember
    from app.models.record import Record, RecordImage

    _refuse_real_project(project)
    if testing_space_expiry._lock_free(db, Project, [project.id]) != {project.id}:
        db.rollback()
        return False
    if db.query(Volume.id).filter(Volume.project_id == project.id).first() is not None \
            or db.query(Record.id).filter(Record.project_id == project.id,
                                          Record.volume_id.isnot(None)).first() is not None:
        db.rollback()
        return False
    # Its records in no volume (written before every testing record had to
    # be in one, or directly) go with it, images and files included.
    record_ids = [i for (i,) in db.query(Record.id).filter(
        Record.project_id == project.id, Record.volume_id.is_(None)).all()]
    if testing_space_expiry._lock_free(db, Record, record_ids) != set(record_ids):
        db.rollback()
        return False
    image_ids = [i for (i,) in db.query(RecordImage.id).filter(RecordImage.record_id.in_(record_ids)).all()] \
        if record_ids else []
    directory_name = project_dir_name(project.name)
    names = [directory_name] if directory_name and is_testing_directory(directory_name) else []
    left = _remove_named_files(db, names, image_ids)
    if left is None:
        db.rollback()
        return False
    _log_left(db, left)
    testing_space_files._delete_volume_rows(db, [], record_ids, image_ids)
    db.query(ProjectMember).filter(ProjectMember.project_id == project.id).delete(synchronize_session=False)
    db.query(Project).filter(Project.id == project.id, Project.testing.is_(True)).delete(synchronize_session=False)
    db.commit()
    db.expire_all()
    return True


def _record_failure(failures: list, kind: str, item_id, exc: BaseException) -> None:
    _logger.error("Removing testing %s %s failed (%s); it is left for the next run", kind, item_id,
                  type(exc).__name__, exc_info=exc)
    failures.append(f"{kind} {item_id}: {type(exc).__name__}")


def _log_failures(db: Session, failures: list) -> None:
    for detail in failures:
        _log(db, "system", "testing_purge_item_failed", "system", None, detail, level="ERR")


def _still_due(db: Session, volume_id: int, now: _datetime) -> bool:
    """Whether a volume expiry left behind is still due (counted as skipped), rather than given a later date."""
    from app.core import unit_mode
    from app.models.volume import Volume

    db.rollback()
    row = db.query(Volume).filter(Volume.id == volume_id).populate_existing().first()
    if row is None:
        return False
    term = _timedelta(days=unit_mode.testing_settings(db).expiry_days)
    return effective_expiry(row, term) < now


def _purge_volumes(db: Session, roots: list, sizes: dict, failures: list, *, reason: str,
                   now: Optional[_datetime] = None) -> tuple:
    """purge_volume for each of `roots`, each in its own try; (volumes removed, volumes left)."""
    from app.models.volume import Volume

    removed = left = 0
    for volume_id in roots:
        try:
            row = db.get(Volume, volume_id)
            if row is None:
                continue
            done = purge_volume(db, row, reason=reason, now=now)
        except NotTestingWork:
            db.rollback()
            raise
        except Exception as exc:
            db.rollback()
            _record_failure(failures, "volume", volume_id, exc)
            left += sizes[volume_id]
            continue
        if done:
            removed += sizes[volume_id]
        elif reason != FOR_EXPIRY or _still_due(db, volume_id, now):
            left += sizes[volume_id]
    return removed, left


def _purge_projects(db: Session, projects: list, failures: list) -> tuple:
    """_purge_project for each of `projects`, each in its own try; (projects removed, failures counted)."""
    removed = failed = 0
    for project in projects:
        project_id = project.id
        try:
            if _purge_project(db, project):
                removed += 1
        except NotTestingWork:
            db.rollback()
            raise
        except Exception as exc:
            db.rollback()
            _record_failure(failures, "project", project_id, exc)
            failed += 1
    return removed, failed


def _empty_testing_projects(db: Session, created_before: Optional[_datetime] = None) -> list:
    from app.models.volume import Volume
    from app.models.project import Project
    from app.models.record import Record

    found = []
    for project in db.query(Project).filter(Project.testing.is_(True)).order_by(Project.id).all():
        if created_before is not None and not (_naive(project.created_at) < created_before):
            continue
        if db.query(Volume.id).filter(Volume.project_id == project.id).first() is not None:
            continue
        if db.query(Record.id).filter(Record.project_id == project.id,
                                      Record.volume_id.isnot(None)).first() is not None:
            continue
        found.append(project)
    return found


def _volume_tree(db: Session, term: Optional[_timedelta] = None) -> tuple:
    """Every testing volume as {id: (parent id, effective_expiry)}, and {id: [child ids]}; no dates without `term`."""
    from app.models.volume import Volume

    rows = {r.id: (r.parent_volume_id, effective_expiry(r, term) if term is not None else None)
            for r in db.query(Volume.id, Volume.parent_volume_id, Volume.testing_expires_at,
                              Volume.created_at).filter(Volume.testing.is_(True)).all()}
    children = {i: [] for i in rows}
    for i, (parent, _) in rows.items():
        if parent in children:
            children[parent].append(i)
    return rows, children


def _size(children: dict, volume_id: int) -> int:
    return 1 + sum(_size(children, c) for c in children.get(volume_id, []))


def _log_unreadable_roots(db: Session) -> None:
    """One system-log row per known projects root that cannot be read now, once per run."""
    for root, problem in _known_roots():
        if problem is not None:
            _log(db, "system", "testing_purge_root_unreadable", "system", str(root)[:300],
                 f"{root}: {problem}; the testing material on it is left for a later run", level="WARN")


def _purge_expired(db: Session, now: _datetime) -> dict:
    from app.core import unit_mode

    term = _timedelta(days=unit_mode.testing_settings(db).expiry_days)
    rows, children = _volume_tree(db, term)
    memo = {}

    def expired(volume_id) -> bool:
        # A volume a purge has marked goes with all it holds; any other goes
        # once its date and every descendant's are past.
        if volume_id not in memo:
            when = rows[volume_id][1]
            memo[volume_id] = when == REMOVING_AT or (
                when < now and all(expired(c) for c in children[volume_id]))
        return memo[volume_id]

    gone = {i for i in rows if expired(i)}
    roots = sorted(i for i in gone if rows[i][0] not in gone)
    db.rollback()
    failures = []
    removed, left = _purge_volumes(db, roots, {i: _size(children, i) for i in roots}, failures,
                                   reason=FOR_EXPIRY, now=now)
    projects, failed = _purge_projects(db, _empty_testing_projects(db, created_before=now - term), failures)
    result = {"volumes": removed, "projects": projects, "skipped": left + failed}
    _log_unreadable_roots(db)
    _log_failures(db, failures)
    if removed or projects or left or failed:
        _log(db, "system", "testing_expired_purged", "system", None,
             f"volumes {removed}; projects {projects}; skipped {left + failed}")
    db.commit()
    return result


def purge_expired(db: Session, now: Optional[_datetime] = None) -> dict:
    """Remove the expired testing volumes and the old empty testing projects; {volumes, projects, skipped}.

    A volume goes once its own date and every descendant's are past `now`,
    with its sub-volumes (a parent with a live child stays); a volume's date
    is its testing_expires_at, or with none its creation plus the term
    (effective_expiry, in Python). A volume a purge has marked goes
    whatever its sub-volumes' dates. The dates are read again under the
    locks (purge_volume, FOR_EXPIRY): a volume a capture moved forward
    meanwhile stays and is not counted. Then every testing project that
    holds no volume and no record in one and was created more than the
    term ago goes, with its records in no volume and its directory. Each
    volume tree and each project is removed in its own try: a failure is
    logged (`testing_purge_item_failed`, with the item's id and the error's
    class), counted in `skipped`, and the run goes on. `skipped` also
    counts the volumes left because a capture held them or a projects root
    could not be read. Runs whether the space is on or off. Idempotent.
    {"status": "busy"}, with nothing done, while another run or a clear is
    under way.
    """
    if not _purge_lock.acquire(blocking=False):
        return {"status": "busy"}
    try:
        return _purge_expired(db, _naive(now) or testing_space_expiry._now())
    finally:
        _purge_lock.release()


class PurgeRunning(Exception):
    """A clear asked for while a scheduled run holds the purge lock."""


TESTING_PURGE_RUNNING = "testing_purge_running"
TESTING_PURGE_RUNNING_MESSAGE = "Expired testing material is being removed now. Try again in a moment."


def clear(db: Session, *, actor: str) -> dict:
    """POST /system/testing/clear: every testing volume, then every testing project, whatever its date; committed.

    Answers {projects, volumes, skipped}: what was removed, and what was
    left: the volumes a capture held (a held sub-volume leaves its whole
    top-level volume, and every volume in it is counted), the volumes left
    while a projects root cannot be read, and each volume tree or project
    whose removal failed (logged `testing_purge_item_failed`). A project
    that still holds a volume, or a record in one, is left; its records in
    no volume go with it. The testing account and the settings stay. Always logged
    `testing_space_cleared`. PurgeRunning, with nothing done, while a
    scheduled run holds the purge lock.
    """
    if not _purge_lock.acquire(blocking=False):
        raise PurgeRunning()
    try:
        failures = []
        removed = left = projects = failed = 0
        try:
            rows, children = _volume_tree(db)
            roots = sorted(i for i, (parent, _) in rows.items() if parent not in rows)
            db.rollback()
            removed, left = _purge_volumes(db, roots, {i: _size(children, i) for i in roots}, failures,
                                           reason=FOR_CLEAR)
            projects, failed = _purge_projects(db, _empty_testing_projects(db), failures)
        finally:
            db.rollback()
            _log_unreadable_roots(db)
            _log_failures(db, failures)
            _log(db, "system", "testing_space_cleared", actor, None,
                 f"volumes {removed}; projects {projects}; skipped {left + failed}")
            db.commit()
        return {"projects": projects, "volumes": removed, "skipped": left + failed}
    finally:
        _purge_lock.release()


class TestingExpiryScheduler(_StoppableWorker):
    """The hourly run of purge_expired, in a daemon thread, as the unit's other schedulers run.

    Each run also removes the temporary full-size files whose 24 hours are
    over (app.core.full_size_fetch.sweep), on its own: a failure of either
    does not stop the other.

    Started and stopped by the application's lifespan (app.main), whether
    the space is on or off; tests never enter the lifespan, so it never
    runs under them unless a test starts it.
    """

    def __init__(self) -> None:
        self._stop = _threading.Event()
        self._thread: Optional[_threading.Thread] = None

    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop.clear()
        self._thread = _threading.Thread(target=self._loop, name="testing-expiry", daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        # A worker still alive is kept, so worker_alive() never reports a live thread as gone.
        if thread is not None and not thread.is_alive() and self._thread is thread:
            self._thread = None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _loop(self) -> None:
        if self._stop.wait(PURGE_START_DELAY_SECONDS):
            return
        while True:
            self.tick()
            _sweep_full_size()
            if self._stop.wait(PURGE_INTERVAL_SECONDS):
                return

    def tick(self) -> Optional[dict]:
        """One run on its own session. A failure is logged to the system log and answered None."""
        from app.core.db import SessionLocal

        db = SessionLocal()
        try:
            return purge_expired(db, testing_space_expiry._now())
        except Exception as exc:
            _logger.exception("The scheduled removal of expired testing material raised")
            db.rollback()
            try:
                _log(db, "system", "testing_purge_failed", "system", None, f"{type(exc).__name__}: {exc}", level="ERR")
                db.commit()
            except Exception:
                db.rollback()
                _logger.exception("The failure of the testing material removal could not be logged")
            return None
        finally:
            db.close()


def _sweep_full_size() -> None:
    from app.core import full_size_fetch

    try:
        full_size_fetch.sweep()
    except Exception:
        _logger.exception("The removal of expired temporary full-size files raised")


# Module-level singleton, as for the other schedulers: one backend process.
testing_expiry_scheduler = TestingExpiryScheduler()
