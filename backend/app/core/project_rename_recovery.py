"""
The crash-safe project rename: the journal a rename writes before it moves the
project's tree on disk, and the startup recovery that completes or discards an
interrupted rename (reconcile_pending_rename, called from app.main).

The rest of the filesystem operations for project, volume and record moves are
in app.core.storage_ops.

Its tests are in backend/tests/unit (test_project_rename_recovery.py,
test_project_rename_disk.py); run them with pytest from backend/.

Version: 0.5.0
"""

import json
import logging
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.models.project import Project
from app.models.record import RecordImage
from app.core.storage_ops import move_project_tree, projects_sharing_directory, rebase_stored_path

logger = logging.getLogger("app.core.storage_ops")


# ---------------------------------------------------------------------------
# Crash-safe project rename
#
# A rename moves the on-disk tree and then commits the new name/paths to the DB
# - two steps that cannot share one transaction. On this power-loss-prone
# appliance a crash between them would leave files at the new path while the DB
# still points at the old one, dangling every record path. write_rename_journal
# records intent durably before the move; reconcile_pending_rename replays or
# discards it at startup so recovery is mechanical, not a manual SSH repair.
# ---------------------------------------------------------------------------

def _rename_journal_file() -> Path:
    from app.core.config import settings
    return settings.data_dir / "project-rename.journal"


def write_rename_journal(project_id: int, old_name: str, new_name: str, old_root: Path, new_root: Path) -> None:
    """Durably record intent to rename, before the on-disk move happens.

    The journal also records whether old_root existed then: a project with
    no tree moves nothing, so a directory at new_root found later is not
    its tree (reconcile_pending_rename).
    """
    from capture.utils import atomic_write

    path = _rename_journal_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({
        "project_id": project_id,
        "old_name": old_name,
        "new_name": new_name,
        "old_root": str(old_root),
        "new_root": str(new_root),
        "old_root_existed": old_root.exists(),
    }, indent=2)
    atomic_write(path, lambda tmp: Path(tmp).write_text(payload, encoding="utf-8"))


def clear_rename_journal() -> None:
    """Remove the journal once the rename has fully committed (or been undone)."""
    try:
        _rename_journal_file().unlink(missing_ok=True)
    except OSError:
        logger.exception("[ERROR] Failed to clear project rename journal")


def read_rename_journal() -> Optional[dict]:
    path = _rename_journal_file()
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.exception("[ERROR] Project rename journal is unreadable; discarding it")
        clear_rename_journal()
        return None


def _rename_not_completed(db: Session, j: dict, why: str) -> None:
    """Log, as an error in the log and in system_logs, a journalled rename the recovery leaves as it is.

    The journal is kept, so every startup checks it again until the
    directories are put right by hand.
    """
    from app.models.system_log import SystemLog

    detail = f"{why}; journal kept: {j['old_root']} -> {j['new_root']}"
    logger.error("[ERROR] Project rename of project %s not completed after restart: %s", j["project_id"], detail)
    db.add(SystemLog(level="ERR", category="system", action="project_rename_not_completed",
                     subject=f"project {j['project_id']}", detail=detail[:500]))
    db.commit()


def reconcile_pending_rename(db: Session) -> None:
    """Replay or discard a rename interrupted by a crash. Idempotent; safe at every startup.

    A rename is never completed onto a directory that is not this
    project's tree: one that another project's name maps to
    (projects_sharing_directory), one that existed before the move (the
    journal says old_root did not exist, so nothing moved there), or, when
    the tree is still at old_root, one that exists already. In each of
    those cases the database and the disk are left as they are, the
    journal is kept, and the case is logged `project_rename_not_completed`
    (_rename_not_completed).
    """
    j = read_rename_journal()
    if not j:
        return

    project = db.query(Project).filter(Project.id == j["project_id"]).first()
    old_root = Path(j["old_root"])
    new_root = Path(j["new_root"])

    if project is None:
        clear_rename_journal()
        return

    taken = bool(projects_sharing_directory(db, j["new_name"], exclude_id=project.id))

    if project.name == j["new_name"]:
        _complete_the_move(db, j, old_root, new_root, taken)
        return
    if project.name == j["old_name"]:
        _complete_the_database_side(db, j, project, old_root, new_root, taken)
        return

    # Name matches neither side (renamed again since): the journal is stale.
    clear_rename_journal()


def _complete_the_move(db: Session, j: dict, old_root: Path, new_root: Path, taken: bool) -> None:
    """The database already carries the new name: move the tree to new_root if a crash left it at old_root.

    The move preceded the commit, so the files belong at new_root. Left as
    it is, journal kept and logged, when both directories exist or another
    project's name maps to the new one; journal kept for the next startup
    when the move fails. The journal is cleared once the tree is at new_root,
    or when there is no tree at old_root.
    """
    from app.core.paths import project_dir_name

    if old_root.exists():
        if new_root.exists():
            _rename_not_completed(db, j, "both directories exist; the tree is not moved onto the new one")
            return
        if taken:
            _rename_not_completed(db, j, f"another project's name maps to {project_dir_name(j['new_name'])}")
            return
        try:
            move_project_tree(old_root, new_root)
        except OSError:
            logger.exception("[ERROR] Rename reconciliation could not move %s -> %s", old_root, new_root)
            return  # keep the journal so the next startup retries
    clear_rename_journal()


def _complete_the_database_side(db: Session, j: dict, project: Project, old_root: Path, new_root: Path,
                                taken: bool) -> None:
    """The database still carries the old name: finish the database side only if the files already moved.

    The files moved when new_root exists and old_root does not. Then the
    rename is left as it is, journal kept and logged, when another project's
    name maps to new_root or the project had no tree when the rename began;
    otherwise the project takes the new name and every image path under
    old_root is rebased. In every other state the move never happened, the
    database is consistent at the old name, and the journal is cleared.
    """
    from app.core.paths import project_dir_name

    if new_root.exists() and not old_root.exists():
        if taken:
            _rename_not_completed(db, j, f"another project's name maps to {project_dir_name(j['new_name'])}")
            return
        if not j.get("old_root_existed", True):
            _rename_not_completed(db, j, "the project had no tree when the rename began, so the directory "
                                         "at the new name is not its tree")
            return
        _rebase_the_renamed_project(db, j, project, old_root, new_root)
    clear_rename_journal()


def _rebase_the_renamed_project(db: Session, j: dict, project: Project, old_root: Path, new_root: Path) -> None:
    """Give the project its new name and rebase every image's file and thumbnail path under old_root; commit."""
    project.name = j["new_name"]
    for img in db.query(RecordImage).all():
        new_fp = rebase_stored_path(img.file_path, old_root, new_root)
        if new_fp:
            img.file_path = new_fp
        new_tp = rebase_stored_path(img.thumbnail_path, old_root, new_root)
        if new_tp:
            img.thumbnail_path = new_tp
    db.commit()
    logger.warning("Completed interrupted project rename %r -> %r after restart", j["old_name"], j["new_name"])
