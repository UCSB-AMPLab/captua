"""The /volumes route that deletes a volume: DELETE /{volume_id}, with a testing volume's delete and the emptying of its directory.

The handler is registered on the router in app.api.volumes, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_volume_parent_refusals.py tests/unit/test_testing_space_access.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.api.deps import get_db_dependency
from app.models.volume import STEM_RESERVED_MESSAGE, Volume
from app.models.record import Record, RecordImage
from app.models.user import User
from app.core.audit import log_event
from app.core.stored_names import ACTION_VOLUME_DELETED
from app.core.storage_ops import (
    volume_and_descendants, volume_root_dir, remove_empty_dirs, surviving_images_under,
)
from app.api.volumes_access import allow_contributor, logger
from app.api.volumes_create import _locked_volume_query


def _delete_a_testing_volume(db: Session, target: Volume, user: User) -> None:
    """Remove a testing volume completely (testing_space_purge.purge_volume) and log it; 409 testing_volume_busy when it cannot be removed now.

    The busy message names a USB copy when one is reading the volume.
    """
    from app.core import testing_space, testing_space_purge

    volume_id = target.id
    name, stem = target.name, target.filename_stem
    if not testing_space_purge.purge_volume(db, target, reason=testing_space_purge.FOR_DELETE):
        message = (testing_space.TESTING_VOLUME_COPYING_MESSAGE
                   if testing_space_purge.copy_running_in(db, volume_id)
                   else testing_space.TESTING_VOLUME_BUSY_MESSAGE)
        raise HTTPException(status_code=409, detail={"code": testing_space.TESTING_VOLUME_BUSY,
                                                     "message": message})
    log_event(db, level="WARN", category="activity", action=ACTION_VOLUME_DELETED,
              actor=user.username, subject=name,
              detail=f"id={volume_id}; stem {stem!r}; testing volume removed with all it held")


def _empty_the_volume_directory(db: Session, volume_id: int, col_dir, adopted_away: bool) -> None:
    """Remove a volume's empty directories before its row is deleted; files no row references stay, logged.

    Refused (409) while the directory holds files a surviving record points
    at. The directories are removed first, so a filesystem failure (500,
    logged at ERROR) aborts before the database is touched. The manifest of
    a volume whose captures were adopted away holds the relocation records
    of the adopted files: it is moved out, where the fixity index keeps
    reading it (app.core.integrity.manifest_base), never deleted. The
    volume's colour card shots are removed with it, after the delete
    commits, so they are not reported as left behind.
    """
    # Hard guard: never remove a directory that still holds a surviving record's files
    if surviving_images_under(db, col_dir):
        raise HTTPException(
            status_code=409,
            detail="Volume directory still holds files referenced by other records. Move those records first.",
        )
    # Remove the directories first so a filesystem failure aborts before touching the DB
    try:
        if adopted_away:
            # Its manifest holds the relocation records of the adopted files: moved out, where the
            # fixity index keeps reading it (app.core.integrity.manifest_base), never deleted.
            from app.core.storage_ops import retire_project_manifest
            retire_project_manifest(col_dir)
        left = remove_empty_dirs(col_dir)
    except OSError as e:
        logger.error(f"Failed to remove volume directory {col_dir}: {e}")
        raise HTTPException(status_code=500, detail="Failed to remove volume files from disk")
    # The volume's colour card shots are removed with it, after the delete commits.
    from app.core import colour_card
    shot_files = {str(p) for p in colour_card.shot_file_paths(db, volume_id)}
    left = [p for p in left if str(p.resolve()) not in shot_files]
    if left:
        logger.warning(
            f"Deleting volume {volume_id}: {len(left)} file(s) no record references were left in "
            f"{col_dir}: {[str(p) for p in left]}"
        )


def delete_volume(
    volume_id: int,
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency)
):
    """
    Delete an empty volume and the empty directories of its own.

    Refuses (409) if the volume has a file name stem and has captured, even
    once emptied: its row keeps the stem so the names issued under it are
    never issued again. Also refuses (409) if the volume still has
    sub-volumes or records (those must be moved or deleted first) or if
    its directory still holds files that a surviving record points at. An
    empty volume has no files of its own, so no file is removed: a file
    found in its directory (one no row references, such as a file the volume
    layout migration left there) stays, with the directories above it, and is
    logged at WARNING. A volume whose captures were adopted away
    (Volume.deletable_after_adoption) is the one exception to the stem
    refusal: it is deleted, its manifest moved to `.retired-manifests/`
    (storage_ops.retire_project_manifest), and its stem stays held by its
    retired offsite keys.

    A testing volume (which only the testing account reaches here) is
    removed completely, captured or not, with its sub-volumes, records,
    images, files and manifest (app.core.testing_space_purge.purge_volume): its
    stem is its own id in the reserved series and is never given out
    again, so it reserves nothing. 409 `testing_volume_busy`, with no row
    removed, while it cannot be removed now: a capture holds it, a USB copy
    is reading it or one of its sub-volumes, or a projects root holding its
    files cannot be read.
    """
    target = db.query(Volume).filter(Volume.id == volume_id).first()
    if target is not None and target.testing:
        _delete_a_testing_volume(db, target, current_user)
        return None
    # Under the row lock, so that a PATCH setting a first stem cannot land
    # between this check and the delete.
    volume = _locked_volume_query(db, volume_id).first()
    if not volume:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    # Not a volume an unfinished adoption names, nor one above it (app.core.adopt_journal).
    from app.core.adopt_journal import refuse_if_journaled
    refuse_if_journaled(volume_and_descendants(db, volume_id))

    # A volume that has captured keeps its row, so its stem is never issued again; the one exception is a
    # volume whose captures were adopted away (Volume.deletable_after_adoption), whose retired keys hold it.
    adopted_away = volume.reserves_its_stem() and volume.deletable_after_adoption()
    if volume.reserves_its_stem() and not adopted_away:
        raise HTTPException(status_code=409, detail={"message": STEM_RESERVED_MESSAGE})

    # Refuse to delete a non-empty volume; report the blocking counts
    child_count = db.query(func.count(Volume.id)).filter(Volume.parent_volume_id == volume_id).scalar()
    record_count = db.query(func.count(Record.id)).filter(Record.volume_id == volume_id).scalar()
    if child_count or record_count:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete a non-empty volume: {child_count} sub-volume(s) and {record_count} record(s) remain. Move or delete them first.",
        )

    # `<stem>/` for a volume with a stem, its name-based directory otherwise
    col_dir = volume_root_dir(db, volume)
    if col_dir is not None:
        _empty_the_volume_directory(db, volume_id, col_dir, adopted_away)

    # Read before the delete. The checks above leave no record and no
    # sub-volume, so the counts are zero; they are logged anyway, so the
    # entry states what the volume held when it went.
    image_count = (
        db.query(func.count(RecordImage.id))
        .join(Record, RecordImage.record_id == Record.id)
        .filter(Record.volume_id == volume_id)
        .scalar()
    )
    deleted = dict(id=volume.id, name=volume.name, stem=volume.filename_stem,
                   project=volume.project_id, parent=volume.parent_volume_id)
    # Its colour card sets and shots go with it, and their files once the delete commits.
    from app.core import colour_card
    card_files = colour_card.remove_volume_shots(db, volume_id)
    db.delete(volume)
    db.commit()
    if card_files:
        colour_card.remove_files(card_files)
        if col_dir is not None:
            remove_empty_dirs(col_dir)
    log_event(db, level="WARN", category="activity", action=ACTION_VOLUME_DELETED,
              actor=current_user.username, subject=deleted["name"],
              detail=(f"id={deleted['id']}; stem {deleted['stem']!r}; project {deleted['project']}; "
                      f"parent {deleted['parent']}; records={record_count}; images={image_count}; "
                      f"sub-volumes={child_count}"))

    return None
