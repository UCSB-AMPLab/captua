"""Removing a testing directory's files, and the testing rows (NEH-391).

Removal deletes exactly the files the testing rows name and no others
(_row_files, _remove_named_files): each image row's master, its RAW
preview or raw buffer, the `.part` names, its thumbnail and its reduced
preview, and in each testing directory the manifests capture writes, by
their names. Before each unlink the path must lie inside
`<known root>/<testing directory>/` with no symlink below the root
(_known_roots, _testing_place, _unlink_named); directories go with
os.rmdir only, when empty (_rmdir_up). A file left behind is logged
(`testing_purge_file_left`). The testing account's own record and image
deletes unlink only what passes the same check (testing_unlinks).
_delete_volume_rows deletes the rows of a volume tree in one transaction.

The rules are in app.core.testing_space; the purge that calls this module
is in app.core.testing_space_purge.

Its tests are in backend/tests/unit (test_testing_space_*.py); run them
with pytest from backend/.

Version: 0.5.0
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.testing_space import _log


# ---------------------------------------------------------------------------
# Removing testing files, and the rows
# ---------------------------------------------------------------------------

def _known_roots() -> list:
    """Every projects root the unit knows, as (path, problem): the default root, and the override root when one is set.

    `problem` is None for a root that can be read now, and the reason it
    cannot otherwise: an override root override_root_problem refuses (a
    drive that is not mounted), or a root that exists and cannot be listed.
    A default root that does not exist holds nothing and has no problem.
    """
    import os
    from pathlib import Path
    from app.core import storage_override
    from app.core.config import settings

    found = []
    default = Path(settings.default_projects_dir)
    try:
        if default.exists():
            os.listdir(default)
        found.append((default, None))
    except OSError as exc:
        found.append((default, f"the default projects root cannot be read ({type(exc).__name__})"))
    override, _corrupt = storage_override.get_storage_override_or_fallback()
    if override and Path(override) != default:
        root = Path(override)
        problem = storage_override.override_root_problem(root)
        if problem is None:
            try:
                os.listdir(root)
            except OSError as exc:
                problem = f"the storage root cannot be read ({type(exc).__name__})"
        found.append((root, problem))
    return found


# The files a testing directory holds by a known relative name, beside its images' own files: the
# manifests capture.manifestHandler writes (`manifest.jsonl`, its `manifest.jsonl.part` while a write
# is in progress, and a project's `project_manifest.jsonl`).
_METADATA_FILES = ("metadata/manifest.jsonl", "metadata/manifest.jsonl.part", "metadata/project_manifest.jsonl")
# The directories capture.project_manager creates in a volume's `<stem>/` (app.core.paths.VOLUME_SUBDIRS)
# and in a project's directory (the name-based layout), removed with os.rmdir when empty.
_KNOWN_SUBDIRS = ("captures", "previews", "thumbnails", "metadata", "images/main", "images/thumbnails", "images")


def _part_of(path):
    """The temporary name capture.utils.atomic_write writes under before it renames: `<stem>.part<suffix>`."""
    return path.with_name(f"{path.stem}.part{path.suffix}")


def _row_files(db: Session, rows, removed_masters) -> list:
    """Every file the capture and derivative code writes for these image rows, by name; nothing is listed from disk.

    For each row (file_path, thumbnail_path, image id):
    - the master, written by the capture backends (capture.service, the
      CHDK, gphoto2 and Picamera2 backends) or by the upload
      (app.api.records.add_image_to_record);
    - for a RAW master, its `<stem>_preview.jpg` (app.core.paths.preview_sidecar_of),
      written by the CHDK and gphoto2 backends;
    - for any other master, its `<stem>.raw` raw buffer (app.core.paths.raw_sidecar_of),
      written by Picamera2Backend, unless a row not being removed has that
      file as its own master (app.core.paths.raw_buffer_of's rule);
    - the `.part` name capture.utils.atomic_write gives each of those three
      while it writes, which a crash can leave;
    - its thumbnail, as stored on the row (app.core.thumbnail.generate_thumbnail,
      app.core.rebuild_volume);
    - its reduced preview (app.core.paths.reduced_preview_of, app.core.reduced_preview).
    """
    from pathlib import Path
    from app.core.paths import is_raw_suffix, preview_sidecar_of, raw_sidecar_of, reduced_preview_of, same_file
    from app.core.storage_ops import raw_buffer_candidate_names, rows_master_paths_named

    removed = {str(m) for m in removed_masters}
    files = []
    for file_path, thumbnail_path, image_id in rows:
        if file_path:
            master = Path(file_path)
            files += [master, _part_of(master)]
            reduced = reduced_preview_of(master, image_id)
            if reduced is not None:
                files.append(reduced)
            if is_raw_suffix(master):
                preview = preview_sidecar_of(master)
                files += [preview, _part_of(preview)]
            else:
                buffer = raw_sidecar_of(master)
                owners = [m for m in rows_master_paths_named(db, raw_buffer_candidate_names(buffer))
                          if str(m) not in removed]
                if not any(same_file(buffer, m) for m in owners):
                    files += [buffer, _part_of(buffer)]
        if thumbnail_path:
            files.append(Path(thumbnail_path))
    return files


def _testing_place(path, roots):
    """Where a path lies: (normalised path, its testing directory, None), or (path, directory or None, why it is refused).

    The one positive check before an unlink or an rmdir: the path lies, as
    written, inside `<known root>/<a directory in the testing namespace>/`
    for a readable root of _known_roots, and no component between that root
    and the path's parent is a symlink (os.path.realpath of the parent
    equals the root's real path joined with the same parts).
    """
    import os
    from app.core.project_names import is_testing_directory

    norm = os.path.normpath(os.path.abspath(str(path)))
    best = None
    for root, problem in roots:
        if problem is not None:
            continue
        r = os.path.normpath(os.path.abspath(str(root)))
        if norm.startswith(r + os.sep) and (best is None or len(r) > len(best)):
            best = r
    if best is None:
        return norm, None, "outside every projects root"
    parts = os.path.relpath(norm, best).split(os.sep)
    if not is_testing_directory(parts[0]):
        return norm, None, "outside every testing directory"
    directory = os.path.join(best, parts[0])
    parent = os.path.dirname(norm)
    if os.path.realpath(parent) != os.path.join(os.path.realpath(best), *parts[:-1]):
        return norm, directory, "a symlink lies in its path"
    return norm, directory, None


def _unlink_named(path, roots, left: list):
    """Unlink one named file when it passes _testing_place and is not itself a symlink; the testing directory, or None.

    A file that is absent is gone. A refused one is appended to `left` with
    its reason and kept. Raises OSError for an unlink that fails.
    """
    import os
    import stat

    norm, directory, refusal = _testing_place(path, roots)
    try:
        st = os.lstat(norm)
    except FileNotFoundError:
        return directory if refusal is None else None
    if refusal is not None:
        left.append(f"{norm}: {refusal}")
        return None
    if stat.S_ISLNK(st.st_mode):
        left.append(f"{norm}: a symlink, not followed")
        return None
    if stat.S_ISDIR(st.st_mode):
        left.append(f"{norm}: a directory where a file is named")
        return None
    os.unlink(norm)
    return directory


def _rmdir_up(directories, deleted_parents, roots, left: list) -> None:
    """Remove, with os.rmdir only and bottom-up, the known subdirectories and the parents of deleted files, then each testing directory.

    A directory is removed only when it passes _testing_place (the testing
    directory itself: its parent is a known root), is not a symlink, and is
    empty. A testing directory that is still there afterwards is appended
    to `left`.
    """
    import os

    candidates = _rmdir_candidates(directories, deleted_parents)
    for candidate in sorted(candidates, key=lambda p: p.count(os.sep), reverse=True):
        _norm, _directory, refusal = _testing_place(os.path.join(candidate, "x"), roots)
        if refusal is not None or os.path.islink(candidate) or not os.path.isdir(candidate):
            continue
        try:
            os.rmdir(candidate)
        except OSError:
            pass
    _rmdir_testing_directories(directories, left)


def _rmdir_candidates(directories, deleted_parents) -> set:
    """The known subdirectories of each testing directory, and every directory between a deleted file and its
    testing directory."""
    import os

    candidates = set()
    for directory in directories:
        for sub in _KNOWN_SUBDIRS:
            candidates.add(os.path.join(directory, sub))
    for parent in deleted_parents:
        current = parent
        while any(current.startswith(d + os.sep) for d in directories):
            candidates.add(current)
            current = os.path.dirname(current)
    return candidates


def _rmdir_testing_directories(directories, left: list) -> None:
    """Remove each testing directory when empty and not a symlink; one still there is appended to `left`."""
    import os

    for directory in directories:
        if os.path.islink(directory):
            left.append(f"{directory}: a symlink, not followed")
            continue
        try:
            os.rmdir(directory)
        except FileNotFoundError:
            pass
        except OSError:
            pass
        if os.path.lexists(directory):
            left.append(f"{directory}: not empty, left")


def _remove_named_files(db: Session, directory_names, image_ids):
    """Remove the files the rows name and the testing directories' known files; the paths left, or None.

    None, with nothing removed, when a known projects root cannot be read:
    the caller deletes no row. Otherwise every file of _row_files for the
    image rows, and each directory's _METADATA_FILES on every readable
    known root, is unlinked when it passes _unlink_named; the directories
    are then removed when empty (_rmdir_up). The answer lists every path
    left: a file refused by the check, and a testing directory left
    non-empty. Raises OSError for a removal that fails.
    """
    import os
    from pathlib import Path
    from app.core.project_names import is_testing_directory
    from app.models.record import RecordImage

    roots = _known_roots()
    if any(problem is not None for _root, problem in roots):
        return None
    image_ids = list(image_ids)
    rows = (db.query(RecordImage.file_path, RecordImage.thumbnail_path, RecordImage.id)
            .filter(RecordImage.id.in_(image_ids)).all()) if image_ids else []
    left: list = []
    directories = set()
    deleted_parents = set()
    named = _row_files(db, rows, [fp for fp, _, _ in rows if fp])
    for name in directory_names:
        if not is_testing_directory(name):
            left.append(f"{name}: not a testing directory, left")
            continue
        for root, _problem in roots:
            base = Path(root) / name
            directories.add(os.path.normpath(os.path.abspath(str(base))))
            named += [base / rel for rel in _METADATA_FILES]
    for path in named:
        directory = _unlink_named(path, roots, left)
        if directory is not None:
            directories.add(directory)
            deleted_parents.add(os.path.dirname(os.path.normpath(os.path.abspath(str(path)))))
    _rmdir_up(sorted(directories), deleted_parents, roots, left)
    return left


def _log_left(db: Session, left: list) -> None:
    for detail in left:
        _log(db, "system", "testing_purge_file_left", "system", detail[:300], detail, level="WARN")


def remove_project_directory(db: Session, project_name: str):
    """A testing project's directory on every known root: its manifests by name, then the directory when empty.

    The paths left (_remove_named_files), or None when a known projects root
    cannot be read. Not committed; DELETE /projects/{id} logs what is left.
    """
    from app.core.paths import project_dir_name
    from app.core.project_names import is_testing_directory

    name = project_dir_name(project_name)
    return _remove_named_files(db, [name] if name and is_testing_directory(name) else [], [])


def testing_unlinks(db: Session, paths) -> list:
    """The files of a testing row's delete that pass the purge's check; each other existing one is left and logged.

    For DELETE /records/{id} and DELETE /records/images/{id} by the testing
    account: a path is kept for the unlink only when it lies inside a
    testing directory of a readable known root with no symlink below the
    root and is not itself a symlink (_testing_place). A refused file that
    exists writes one `testing_purge_file_left` row, added to `db` and
    committed with the delete.
    """
    import os
    from pathlib import Path

    roots = _known_roots()
    kept, left = [], []
    for path in paths:
        norm, _directory, refusal = _testing_place(path, roots)
        if not os.path.lexists(norm):
            continue
        if refusal is None and os.path.islink(norm):
            refusal = "a symlink, not followed"
        if refusal is not None:
            left.append(f"{norm}: {refusal}")
            continue
        kept.append(Path(norm))
    _log_left(db, left)
    return kept


def log_files_left(db: Session, left: list) -> None:
    """One `testing_purge_file_left` row (WARN) per path left; added to `db`, committed with the caller's change."""
    _log_left(db, left)


def _remove_volume_files(db: Session, *, stems, image_ids):
    """_remove_named_files for a volume tree: its stems' directories and its images' files."""
    return _remove_named_files(db, stems, image_ids)


def _delete_volume_rows(db: Session, volume_ids, record_ids, image_ids) -> None:
    """Every row of these volumes, records and images, children first; not committed."""
    from sqlalchemy import or_
    from app.models.camera import CameraSettings
    from app.models.volume import Volume
    from app.models.fisqua import FisquaOutbox, FisquaStatus
    from app.models.offsite_object import OffsiteObject
    from app.models.record import (ExifData, Record, RecordAnnotation, RecordImage, RecordRejection,
                                   RecordStatusChange)

    volume_ids, record_ids, image_ids = list(volume_ids), list(record_ids), list(image_ids)
    if image_ids:
        for model in (CameraSettings, ExifData, OffsiteObject):
            db.query(model).filter(model.record_image_id.in_(image_ids)).delete(synchronize_session=False)
        db.query(RecordImage).filter(RecordImage.id.in_(image_ids)).delete(synchronize_session=False)
    if record_ids:
        for model in (RecordAnnotation, RecordRejection):
            db.query(model).filter(model.record_id.in_(record_ids)).delete(synchronize_session=False)
    db.query(RecordStatusChange).filter(or_(
        RecordStatusChange.record_id.in_(record_ids), RecordStatusChange.volume_id.in_(volume_ids),
    )).delete(synchronize_session=False)
    if record_ids:
        db.query(Record).filter(Record.id.in_(record_ids)).delete(synchronize_session=False)
    for model in (FisquaOutbox, FisquaStatus):
        db.query(model).filter(model.volume_id.in_(volume_ids)).delete(synchronize_session=False)
    db.query(Volume).filter(Volume.id.in_(volume_ids), Volume.testing.is_(True)).delete(
        synchronize_session=False)
