"""Import a Fisqua digitisation list (exchange contract 1.1, artefact 1).

The list becomes a Project named after the basket (`list.name`), and each
item becomes a volume (a row of `volumes`):

    referenceCode  -> external_id
    filenameStem   -> filename_stem (which must equal referenceCode)
    title          -> name
    dates.display  -> date
    dates.start    -> date_start
    dates.end      -> date_end
    sequence       -> sequence

Every other item field, `containerPath` and fields the contract does not
name included, goes into `custom_attributes` as JSON under a `fisqua` key;
`dates` subfields other than display, start and end go under `fisqua.dates`,
which is left out when there are none.
No records are created.

The envelope is checked before anything is written: a file whose `contract`,
`kind` or major version is not this one is refused whole (ListRefused), as is
one without the `id`, `list.name` or `items` the import needs. Unknown fields
anywhere are ignored by the checks.

Items are skip-and-report. Each one is checked, then created and committed on
its own, so one bad item never rolls back another, and a crash partway leaves
only whole volumes. An item that cannot be created goes into `rejects` with
its position, its referenceCode (None when it has none) and a reason. Nothing
is made up for a missing field. Re-importing a list rejects every item that
is already on the unit, by its reference code or its stem, so nothing is
created twice.

Volumes are created through the Volume model, so its guards and the
table's constraints apply; an IntegrityError at commit (a duplicate written
by a concurrent request between the check and the insert, or a CHECK) is
reported as a reject, not raised.

The report is returned and also written under
`<DATA_DIR>/imports/<list-id>/`, one numbered file per run, so an
operator can fetch it again (latest_report_path). Each report records the
SHA-256 of the uploaded file, and a list id already imported from a file
with a different hash is refused (ListIdReused). The uploaded file itself is
kept beside the reports as `list.json` (store_list_file), and stored_lists
reads every list back for the queue, item by item in list order.

The digitisation queue synced with Fisqua (contract 1.7,
app.core.fisqua_queue) is stored the same way, as a list of its own under
a fixed list id: each applied revision is written as that list's
`list.json`, in this format, and as one more numbered report run, whose
`source` is `queue`; only its newest QUEUE_REPORTS_KEPT runs are kept.
It checks and creates each new item's volume with check_item and
create_volume, the steps an import takes for one item. Its done marks are
keyed by each entry's itemId, since positions change between revisions;
a file's list keeps them by position (done_key).

The import is split by concern. This module holds the projects (the project
lock, and finding or creating a list's project), the creation of each item's
volume and the import itself (import_list, with its hash check). The
reading and checking of a list file is in app.core.list_import_checks, and
the files kept under the imports directory (list.json, the reports, the
done marks, the queue's list, stored_lists) in app.core.list_import_files,
which logs under this module's logger name, app.core.list_import.

Version: 0.5.0
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core import list_import_checks, list_import_files, project_names
from app.core.fisqua_contract import F_CAPTUA_VOLUME_ID
from app.core.list_import_checks import (
    REASONS,
    ListRefused,
    _first_positions,
    _project_name,
    _reference_code,
    check_envelope,
)
from app.core.list_import_files import _run_files, _write_new_file, reports_dir
from app.core.project_names import ProjectDirectoryTaken
from app.core.db_errors import constraint_name
from app.models.volume import (
    Volume,
    ReferenceCodeDiffersFromStemError,
    StemDirectoryCollisionError,
    StemDirectoryOccupiedError,
    StemHeldOffsiteError,
    StemIsProjectDirectoryError,
    stem_directory_conflict,
)
from app.models.project import Project, TestingSpaceError

logger = logging.getLogger(__name__)

# A refusal by the testing space's namespace rule at the flush (app.models.volume),
# by the column refused, mapped to its reason.
_TESTING_SPACE_REASONS = {
    "volumes.external_id": "reference_code_reserved",
    "volumes.filename_stem": "filename_stem_reserved",
    "volumes.name": "title_reserved",
}

# A refusal by app.models.volume's stem directory check, mapped to its reason.
_STEM_DIRECTORY_REASONS = {
    StemIsProjectDirectoryError: "filename_stem_is_project_directory",
    StemDirectoryOccupiedError: "filename_stem_directory_occupied",
}

# A constraint named in an IntegrityError at commit, mapped to its reason.
_CONSTRAINT_REASONS = {
    "ix_volumes_external_id": "reference_code_on_unit",
    "volumes_filename_stem_key": "filename_stem_on_unit",
    "check_volume_date_range": "end_date_before_start",
    "check_volume_filename_stem_pattern": "filename_stem_not_a_slug",
    "check_volume_filename_stem_length": "filename_stem_too_long",
    "check_volume_external_id_trimmed": "reference_code_padded",
}


class ListProjectDirectoryTaken(ListRefused, ProjectDirectoryTaken):
    """The list's project cannot be created: its directory is another project's (409 project_directory_taken).

    A ListRefused, so every caller that answers a refused list answers it,
    and a ProjectDirectoryTaken, so the list import route answers its code.
    """


class ProjectLockUnavailable(Exception):
    """The list would create a project and the project lock could not be taken; nothing has been written."""


PROJECT_LOCK_UNAVAILABLE_MESSAGE = (
    "Captua could not take the lock that keeps two imports from creating the same project, "
    "so it did not import the list. Try again."
)

PROJECT_LOCK_NAME = ".project-create.lock"


def _take_project_lock() -> Optional[int]:
    """An exclusive flock on `<imports>/.project-create.lock`, as a file descriptor; None, logged, if it cannot be taken.

    A file lock rather than a database advisory lock: the import already
    serialises its runs with flocks under the imports directory, the unit's
    one backend host shares that directory, and SQLite (the test database)
    has no advisory locks. It blocks until the import holding it has
    committed its project.
    """
    path = reports_dir() / PROJECT_LOCK_NAME
    fd = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd
    except OSError:
        logger.exception("Could not lock %s; a list that would create a project is not imported", path)
        if fd is not None:
            os.close(fd)
        return None


def _release_project_lock(fd: int) -> None:
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


@contextlib.contextmanager
def project_lock():
    """Hold the project lock (`<imports>/.project-create.lock`) for the block; ProjectLockUnavailable if it cannot be taken.

    The one lock under which a project's name and directory are checked and
    the project created or renamed, until the commit: POST /projects/, PUT
    /projects/{id} and the list import's project creation (_project_for)
    all take it, so no two of them check a directory at once. It blocks
    until the holder lets it go. It is taken by none of the export holds or
    row locks, so it is taken first and released last.
    """
    fd = _take_project_lock()
    if fd is None:
        raise ProjectLockUnavailable(PROJECT_LOCK_UNAVAILABLE_MESSAGE)
    try:
        yield
    finally:
        _release_project_lock(fd)


class ProjectNeedsAdmin(Exception):
    """The list would create a project and the caller may not; nothing has been written."""


PROJECT_NEEDS_ADMIN_MESSAGE = (
    "No project of this list's name exists, and importing this list would create one. "
    "An admin must import a list that creates a project."
)


# What two project names are compared by (app.core.project_names).
_name_key = project_names.name_key


# The longest list.notes stored as a project's description.
NOTES_MAX_LENGTH = 10_000


def notes_skip_reason(notes: Any) -> Optional[str]:
    """Why list.notes cannot be a project's description, or None if it can.

    None or a missing field counts as blank: there are no notes to store.
    """
    if notes is None:
        return "blank"
    if not isinstance(notes, str):
        return "not_a_string"
    if not notes.strip():
        return "blank"
    if len(notes) > NOTES_MAX_LENGTH:
        return "too_long"
    if "\x00" in notes:
        return "contains_nul"
    return None


def _find_project(db: Session, name: str) -> Optional[Project]:
    """The project whose name matches the list's name by _name_key, or None.

    Compared in Python, since neither engine normalises Unicode; a unit
    holds tens of projects. If several existing projects match (POST
    /projects compares names exactly), the oldest is used. Real projects
    only: a testing project (app.core.testing_space) is never a list's,
    and its stored name, in the testing namespace, never matches a real
    one's.
    """
    key = _name_key(name)
    for project in db.query(Project).filter(Project.testing.is_(False)).order_by(Project.id).all():
        if _name_key(project.name) == key:
            return project
    return None


def _project_for(db: Session, name: str, actor: Optional[str], may_create_project: bool,
                 notes: Any = None) -> tuple[Project, bool]:
    """The project named `name`, created if there is none. Returns (project, created).

    A project created here takes the list's `notes` (the contract's
    "optional operator instructions") as its description, when
    notes_skip_reason finds nothing against them. An existing project's
    description is never touched.

    An existing project of that name is reused: a project is a grouping in
    the catalogue only, and re-importing a list has to land in the project
    the first import made. Creating one needs `may_create_project`, as
    POST /projects needs an admin; without it, ProjectNeedsAdmin is raised
    before anything is written.

    The project is looked for again and created under an exclusive flock on
    `<imports>/.project-create.lock`, shared by every import, since the
    list lock serialises only imports of one list id. When that lock cannot
    be taken, ProjectLockUnavailable is raised before the project is
    created: going on unlocked could create a second project of the same
    normalised name. An existing project is still found without the lock.

    A testing project is never returned, and none stands in the way of a
    real project of the list's name.
    """
    project = _find_project(db, name)
    if project is not None:
        return project, False
    if not may_create_project:
        raise ProjectNeedsAdmin(PROJECT_NEEDS_ADMIN_MESSAGE)
    # Looking for the project by its normalised name and creating it are
    # one step across all imports, whatever their list ids: two lists named
    # "Basket" and "basket" would otherwise both find none and create two.
    with project_lock():
        return _create_project_locked(db, name, actor, notes)


def _create_project_locked(db: Session, name: str, actor: Optional[str], notes: Any) -> tuple[Project, bool]:
    """The body of _project_for that runs under the project lock: look again, then create."""
    project = _find_project(db, name)
    if project is not None:
        return project, False
    description = notes if notes_skip_reason(notes) is None else None
    # Its directory may not be another project's, in either space
    # (ProjectDirectoryTaken, 409, before anything is written).
    from app.core.storage_ops import refuse_taken_project_directory
    try:
        refuse_taken_project_directory(db, _project_name(name))
    except ProjectDirectoryTaken:
        raise ListProjectDirectoryTaken(ProjectDirectoryTaken.message) from None
    project = Project(name=_project_name(name), description=description, created_by=actor)
    db.add(project)
    try:
        db.commit()
    except StemDirectoryCollisionError as exc:
        # The project's directory would be a volume's stem: no volume of the
        # list can be placed in it, so the list is refused with nothing written.
        db.rollback()
        raise ListRefused(str(exc)) from exc
    except IntegrityError:
        # Created by a concurrent request since the query above.
        db.rollback()
        project = _find_project(db, name)
        if project is None:
            raise
        return project, False
    db.refresh(project)
    return project, True


# How much of a reference code a reject echoes: a code can be any length in
# the file, and the report should not carry a megabyte of one back.
REJECT_CODE_MAX_LENGTH = 120


def _reject(position: int, code: Any, reason: str) -> dict:
    """A reject entry. A string code longer than REJECT_CODE_MAX_LENGTH is
    cut to that length, and referenceCodeTruncated says whether it was."""
    code = code if isinstance(code, str) else None
    truncated = code is not None and len(code) > REJECT_CODE_MAX_LENGTH
    return {
        "position": position,
        "referenceCode": code[:REJECT_CODE_MAX_LENGTH] if truncated else code,
        "referenceCodeTruncated": truncated,
        "reason": reason,
        "message": REASONS[reason],
    }


def check_item(position: int, item: Any, first_code: dict, first_stem: dict) -> tuple[Optional[str], dict]:
    """The reject reason for one item, or None and its volume's column values (see _check_item)."""
    return list_import_checks._check_item(position, item, first_code, first_stem)


def first_positions(items: list) -> tuple[dict, dict]:
    """(first position of each referenceCode, first position of each filenameStem), as check_item takes them."""
    return (_first_positions(items, _reference_code),
            _first_positions(items, lambda item: item.get("filenameStem")))


def create_volume(db: Session, list_id: str, position: int, project_id: int, actor: Optional[str],
                  values: dict, expected_mode: Optional[str] = None) -> tuple[Optional[int], Optional[str]]:
    """Create one checked item's volume in `project_id` and commit it: (its id, None), or (None, a reject reason).

    `values` are check_item's column values, to which a caller may add
    other Volume columns. The volume is refused as reference_code_on_unit
    or filename_stem_on_unit when a volume on the unit already has its code
    or its stem; any failure at the database rolls back this volume only.

    With `expected_mode`, the unit's mode is read in the insert's
    transaction with the settings row FOR SHARE (unit_mode.mode_for_insert,
    NEH-320), and a volume decided under another mode (its kept_on_unit)
    is refused as mode_changed.
    """
    # The lookups and the insert are one step for the rollback-and-reject
    # handling: a database failure at any of them costs this item only.
    # The new id is taken at the flush, before the commit, so nothing is
    # read back after it: with the session expiring on commit, reading
    # the id afterwards is a query that can fail for a volume already
    # committed, which a rollback could no longer remove.
    try:
        return _insert_volume(db, project_id, actor, values, expected_mode)
    except IntegrityError as exc:
        db.rollback()
        return None, _CONSTRAINT_REASONS.get(constraint_name(exc), "refused_by_database")
    except StemDirectoryCollisionError as exc:
        # The model's flush listener refused the stem's directory; this
        # item only is rolled back and reported.
        db.rollback()
        return None, _STEM_DIRECTORY_REASONS.get(type(exc), "refused_by_database")
    except StemHeldOffsiteError:
        # The model's flush listener found offsite keys under the stem;
        # this item only is rolled back and reported.
        db.rollback()
        return None, "filename_stem_held_offsite"
    except TestingSpaceError as exc:
        # The model refused the volume for the testing space (a code in its
        # namespace, which _check_item refuses first): this item only is
        # rolled back and reported.
        db.rollback()
        return None, _TESTING_SPACE_REASONS.get(exc.field, "testing_space_refused")
    except ReferenceCodeDiffersFromStemError:
        # _check_item refuses this first; the model's flush listener is
        # the rule for every writer, so its refusal is reported the same.
        db.rollback()
        return None, "filename_stem_differs_from_reference_code"
    except SQLAlchemyError:
        # Any other database failure on this item (a lost connection, a
        # full disk, a value the driver cannot bind) costs this item
        # only: it is rolled back and reported, and the import goes on.
        logger.exception("Import of list %s: item %d refused by the database", list_id, position)
        db.rollback()
        return None, "refused_by_database"


def _insert_volume(db: Session, project_id: int, actor: Optional[str], values: dict,
                   expected_mode: Optional[str]) -> tuple[Optional[int], Optional[str]]:
    """The body of create_volume that its database failures roll back: the mode, the lookups, the insert.

    (the new id, None) once committed, or (None, the reason) for a volume
    the mode or a volume on the unit refuses; a mode refusal is rolled back
    here, and the lookups' read transaction is left to the caller.
    """
    if expected_mode is not None:
        from app.core import unit_mode

        if unit_mode.mode_for_insert(db) != expected_mode:
            db.rollback()
            return None, "mode_changed"
    if db.query(Volume.id).filter(Volume.external_id == values["external_id"]).first():
        return None, "reference_code_on_unit"
    if db.query(Volume.id).filter(Volume.filename_stem == values["filename_stem"]).first():
        return None, "filename_stem_on_unit"
    volume = Volume(project_id=project_id, created_by=actor, **values)
    db.add(volume)
    db.flush()
    volume_id = volume.id
    db.commit()
    return volume_id, None


def _import_items(db: Session, list_id: str, list_name: str, project: Project, project_created: bool,
                  items: list, actor: Optional[str], notes: Any = None, kept_on_unit: bool = False,
                  mode: Optional[str] = None) -> dict:
    """Create each item's volume in `project` (found or created by _project_for); return the report.

    Each volume is created with `kept_on_unit` (app.core.kept_volumes),
    and, with `mode`, only while the unit is still in that mode
    (create_volume's expected_mode).
    """
    project_id = project.id
    project_name = project.name
    # Stored only when this import created the project with a description.
    notes_stored = project_created and project.description is not None
    notes_skipped = None if notes_stored else (
        notes_skip_reason(notes) if project_created else "project_exists"
    )

    first_code = _first_positions(items, _reference_code)
    first_stem = _first_positions(items, lambda item: item.get("filenameStem"))

    created: list[dict] = []
    rejects: list[dict] = []
    for position, item in enumerate(items, start=1):
        code = _reference_code(item) if isinstance(item, dict) else None
        reason, values = list_import_checks._check_item(position, item, first_code, first_stem)
        if reason is not None:
            rejects.append(_reject(position, code, reason))
            continue

        volume_id, reason = create_volume(db, list_id, position, project_id, actor,
                                          {**values, "kept_on_unit": kept_on_unit}, expected_mode=mode)
        if reason is not None:
            rejects.append(_reject(position, code, reason))
            continue
        created.append({
            "position": position,
            "referenceCode": values["external_id"],
            "filenameStem": values["filename_stem"],
            F_CAPTUA_VOLUME_ID: volume_id,
        })

    return {
        "listId": list_id,
        "listName": list_name,
        "projectId": project_id,
        "projectName": project_name,
        "projectCreated": project_created,
        "projectNotesStored": notes_stored,
        "projectNotesSkipped": notes_skipped,
        "importedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "importedBy": actor,
        "created": len(created),
        "skipped": len(rejects),
        "volumes": created,
        "rejects": rejects,
    }


class ListIdReused(Exception):
    """An earlier run of this list id had a file with a different SHA-256; nothing has been written."""


LIST_ID_REUSED_MESSAGE = "This list id was already imported with different content."


class ListUnverifiable(Exception):
    """An earlier import of this list id exists but its hash cannot be read; nothing has been written."""


LIST_UNVERIFIABLE_MESSAGE = "An earlier import of this list cannot be checked."


class ListHashNotRecorded(Exception):
    """The list's hash file could not be written, so the import was not started."""


LIST_HASH_NOT_RECORDED_MESSAGE = (
    "Captua could not record this list's hash on the unit, so it did not import the list."
)

HASH_FILE_NAME = "sha256"
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


def import_list(db: Session, document: Any, actor: Optional[str], may_create_project: bool,
                file_sha256: Optional[str] = None, raw: Optional[bytes] = None,
                kept_on_unit: Optional[bool] = None, is_admin: Optional[bool] = None) -> dict:
    """Import a digitisation list, store its report, and return it.

    Raises, before writing anything to the database or a report:
    - ListRefused, when the envelope is not one this importer reads;
    - ListIdReused, when the list id was imported before from a file with
      a SHA-256 other than `file_sha256` (an identical file may be
      imported again);
    - ListUnverifiable, when the list id was imported before and that
      import's hash cannot be read (see _check_hash);
    - ListHashNotRecorded, when this is the list id's first hash and the
      hash file cannot be written;
    - ProjectNeedsAdmin, when no project matches the list's name and
      `may_create_project` is false;
    - ListRefused, too, when the project to be created would use a volume's
      stem as its directory.
    These are decided before the list's hash is written, and a whole-list
    refusal that still comes after it (the project deleted between the
    check and its use) removes the hash this run wrote, so a refused file
    leaves no hash and its corrected version can be imported under the
    same id.
    Otherwise commits the project (if new) and then each volume on its own,
    keeps `raw`, the uploaded file, as the list's `list.json`
    (store_list_file), stores the report as the list's next run, and
    returns it with `reportStored` saying whether that write succeeded (the
    stored file does not carry that key). `listStored` says whether the
    list file is kept, and is stored with the report; it is False when
    `raw` is not given. Neither failure undoes the import.

    Imports of the same list id are serialised by an exclusive lock on
    `<reports_dir>/<list-id>/.lock`, held from the hash check to the
    stored report, so two concurrent runs cannot both pass the check. If
    the lock file cannot be created the import goes on unlocked and says
    so in the log; the run file is still created exclusively.

    While projects are hidden (app.core.unit_mode: any mode but offline
    with projects on), the volumes go into the unit's default project
    (unit_mode.default_project) instead of a project named after the list,
    whoever imports: ProjectNeedsAdmin is never raised, and the list's
    notes are not stored on that project (`projectNotesSkipped` is
    `default_project`). `projectCreated` says whether the default project
    was created by this import.

    Every volume is kept on the unit (NEH-320, app.core.kept_volumes) when
    the unit is in offline mode, and in any other mode when `kept_on_unit`
    is asked for by an admin (`is_admin`, which defaults to
    `may_create_project`); `keptOnUnit` in the report says which. Asked for
    by anyone else outside offline mode, kept_volumes.KeepRefused is raised
    before anything is written.
    """
    from app.core import kept_volumes, unit_mode

    list_id, list_name, items = check_envelope(document)
    unit = unit_mode.current(db)
    kept = kept_volumes.kept_on_create(unit.mode, kept_on_unit,
                                       may_create_project if is_admin is None else is_admin)
    use_default = not unit.projects_shown
    # Checked before the lock too, so that a refusal creates no lock file;
    # _project_for checks again under the lock.
    if not use_default and not may_create_project and _find_project(db, list_name) is None:
        raise ProjectNeedsAdmin(PROJECT_NEEDS_ADMIN_MESSAGE)
    with list_import_files._list_lock(list_id) as lock:
        # Every refusal of the whole list is decided before the hash is
        # written, so a refused file leaves no hash for its corrected
        # version to be refused against (ListIdReused).
        if not use_default:
            _refuse_list_before_hash(db, list_name, may_create_project)
        wrote_hash = False
        if file_sha256 is not None:
            wrote_hash = _check_hash(reports_dir() / list_id, list_id, file_sha256)
        notes = document["list"].get("notes")
        try:
            if use_default:
                project, project_created = unit_mode.default_project(db, actor)
            else:
                project, project_created = _project_for(db, list_name, actor, may_create_project, notes)
        except BaseException:
            if wrote_hash:
                _drop_refused_hash(list_id, lock)
            raise
        # The default project is the unit's, not the list's: the list's
        # notes are never its description.
        report = _import_items(db, list_id, list_name, project, project_created and not use_default, items,
                               actor, notes=notes, kept_on_unit=kept, mode=unit.mode)
        report["keptOnUnit"] = kept
        report["projectCreated"] = project_created
        if use_default:
            report["projectNotesSkipped"] = "default_project"
        report["fileSha256"] = file_sha256
        report["listStored"] = _keep_list_file(list_id, raw)
        stored = _keep_report(list_id, report)
    return {**report, "reportStored": stored}


def _drop_refused_hash(list_id: str, lock: "list_import_files._list_lock") -> None:
    """Remove the first hash this run wrote for a list then refused whole, when the run holds the list lock.

    A refusal the check before the hash could not see (the project deleted
    since, a concurrent create): no volume exists yet, so the first hash
    this run wrote goes with it, but only under the lock. Without it
    another run of the same file may already have passed the check against
    this hash and be importing, and removing it would let a different file
    in under the same id. One an earlier import recorded stays.
    """
    if lock.held:
        _remove_hash_file(reports_dir() / list_id, list_id)
        return
    logger.warning(
        "List %s was refused after recording its first hash, without the list lock, so "
        "the hash %s is kept: another import of the same file may be using it. A corrected "
        "file under this id is refused until it is removed.",
        list_id, reports_dir() / list_id / HASH_FILE_NAME)


def _keep_list_file(list_id: str, raw: Optional[bytes]) -> bool:
    """Keep the uploaded file as the list's list.json (store_list_file); whether it was kept. A failure is logged."""
    if raw is None:
        return False
    try:
        list_import_files.store_list_file(list_id, raw)
    except OSError:
        logger.exception("Could not keep the file of list %s", list_id)
        return False
    return True


def _keep_report(list_id: str, report: dict) -> bool:
    """Store the report as the list's next run (store_report); whether it was stored. A failure is logged."""
    try:
        list_import_files.store_report(report)
    except OSError:
        logger.exception("Could not store the import report for list %s", list_id)
        return False
    return True


def _refuse_list_before_hash(db: Session, list_name: str, may_create_project: bool) -> None:
    """Raise what _project_for would raise for the whole list, before anything is written.

    ProjectNeedsAdmin when no project matches the list's name and
    `may_create_project` is false; ListRefused when the project to be
    created would use a volume's stem as its directory. Read-only.
    """
    if _find_project(db, list_name) is not None:
        return
    if not may_create_project:
        raise ProjectNeedsAdmin(PROJECT_NEEDS_ADMIN_MESSAGE)
    error = stem_directory_conflict(db, project_name=_project_name(list_name))
    if error is not None:
        raise ListRefused(str(error))


def _remove_hash_file(directory: Path, list_id: str) -> None:
    """Remove the hash this run recorded for a list it then refused whole; a failure is logged."""
    hash_file = directory / HASH_FILE_NAME
    try:
        hash_file.unlink(missing_ok=True)
    except OSError:
        logger.exception("Could not remove the hash of refused list %s; remove %s by hand before importing "
                         "a corrected file under this id", list_id, hash_file)


def _check_hash(directory: Path, list_id: str, file_sha256: str) -> bool:
    """Refuse a file whose SHA-256 is not the one this list id was first imported with.

    Called under the list lock, before anything is created. The list's hash
    is kept in `<directory>/sha256`, written by the first import before it
    creates anything, so it exists even when that import's report could not
    be stored, and damage to a report cannot hide it.

    - With a hash file: it is the reference. If it cannot be read or does
      not hold a hash, ListUnverifiable.
    - Without one: every stored run is read for its fileSha256 (runs
      stored before hash files existed). A run that cannot be read, or has
      no hash, is ListUnverifiable. A run with another hash is
      ListIdReused. Otherwise the hash file is created now, exclusively;
      if another import created it meanwhile, it is compared as above, and
      if it cannot be written, ListHashNotRecorded.

    Returns True when this call wrote the hash file, so the caller can
    remove it if the list is then refused whole before any volume exists.
    The exclusive create keeps its role: of two imports that both found no
    hash file, only one writes it and goes on.
    """
    hash_file = directory / HASH_FILE_NAME
    if hash_file.exists():
        _compare_with_hash_file(hash_file, file_sha256)
        return False
    for _, path in _run_files(directory, list_id):
        try:
            earlier = json.loads(path.read_text(encoding="utf-8")).get("fileSha256")
        except (OSError, ValueError, AttributeError):
            raise ListUnverifiable(LIST_UNVERIFIABLE_MESSAGE)
        if not isinstance(earlier, str):
            raise ListUnverifiable(LIST_UNVERIFIABLE_MESSAGE)
        if earlier != file_sha256:
            raise ListIdReused(LIST_ID_REUSED_MESSAGE)
    try:
        _write_hash_file(directory, file_sha256)
    except FileExistsError:
        # Another import of this list id (one that could not take the lock)
        # wrote the hash since the check above: compare with it as if it
        # had been there from the start.
        _compare_with_hash_file(hash_file, file_sha256)
        return False
    except OSError:
        logger.exception("Could not record the hash of list %s", list_id)
        raise ListHashNotRecorded(LIST_HASH_NOT_RECORDED_MESSAGE)
    return True


def _compare_with_hash_file(hash_file: Path, file_sha256: str) -> None:
    """ListUnverifiable if the hash file cannot be read as a hash; ListIdReused if it differs."""
    try:
        recorded = hash_file.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        raise ListUnverifiable(LIST_UNVERIFIABLE_MESSAGE)
    if not _SHA256_RE.fullmatch(recorded):
        raise ListUnverifiable(LIST_UNVERIFIABLE_MESSAGE)
    if recorded != file_sha256:
        raise ListIdReused(LIST_ID_REUSED_MESSAGE)


def _write_hash_file(directory: Path, digest: str) -> None:
    """Create `<directory>/sha256` holding `digest`, or raise FileExistsError if it exists.

    Created exclusively, so that of two imports that both found no hash
    file (possible when the list lock is unavailable) only one writes it.
    """
    directory.mkdir(parents=True, exist_ok=True)
    _write_new_file(directory / HASH_FILE_NAME, (digest + "\n").encode("ascii"), ".sha256")


def project_for(db: Session, name: str, actor: Optional[str]) -> tuple[Project, bool]:
    """The project named `name` as an import finds it, created (by an admin's rights) if there is none.

    For the queue sync, which may create its list's project. Raises what
    _project_for raises: ProjectLockUnavailable, or ListRefused when the
    project's directory would be a volume's stem.
    """
    return _project_for(db, name, actor, True)


def find_project(db: Session, name: str) -> Optional[Project]:
    """The project an import of a list named `name` would use, or None."""
    return _find_project(db, name)
