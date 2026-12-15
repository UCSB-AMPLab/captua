"""The /volumes route that changes a volume: PATCH /{volume_id}, with its refusals and the move of its files.

Codes and names checked against the space and Fisqua before the lock, the
refusals of a new parent, the change of layout a new stem or parent makes,
and the log of what changed.

The handler is registered on the router in app.api.volumes, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_volume_volume_identity.py tests/unit/test_volume_code_race.py
tests/unit/test_volume_parent_refusals.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from typing import List, Optional
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.api.deps import get_db_dependency
from app.models.volume import Volume
from app.models.record import ImmutableFieldError, Record
from app.models.user import User
from app.schemas.volume import VolumeRead, VolumeUpdate
from app.core.audit import log_event
from app.core.stored_names import ACTION_VOLUME_MOVED, ACTION_VOLUME_RENAMED
from app.core.db_errors import integrity_conflict
from app.core.export_jobs import export_jobs
from app.core.storage_ops import (
    volume_and_descendants, volumes_in_old_layout, image_in_old_layout, legacy_image_dir,
    relocate_images_and_commit,
)
from app.api.volumes_access import allow_contributor
from app.api.volumes_create import (
    EXPORT_IN_SUBTREE_MESSAGE, _check_codes_with_fisqua, _immutable_message, _locked_volume_query,
    _refuse_a_stem_naming_a_directory, _volume_change_detail, _volumes_from_fisqua,
)


def update_volume(
    volume_id: int,
    payload: VolumeUpdate,
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency)
):
    """
    Update a volume.
    
    Can update name, description, type, metadata, or move to different parent volume.

    A volume with a file name stem keeps its files in `<stem>/` under the
    projects root, outside any project, so a rename or a re-parent moves none
    of them. Files in the name-based layout, `<project>/<name>/images/main/`
    (every file of a volume without a stem, and those of a volume given a
    stem that the startup migration has not moved yet), are moved for each
    volume in the subtree whose directory changes, and the rows follow. That
    is refused with 409 while an export of any of those volumes is queued or
    running. Other edits are not refused.

    In fisqua mode (app.core.unit_mode) a change of filename_stem or
    external_id is refused from an operator with a 403
    (`volumes_from_fisqua`); other fields, and a value equal to the stored
    one, stay allowed. An admin's change is saved only once Fisqua knows
    the new code (contract 1.8, as POST /volumes/), and is logged
    `volume_code_override`; clearing the stem is refused with a 422
    (`stem_required`), since the stem is the volume's Fisqua reference code.
    A volume Captua keeps on the unit (NEH-320) is not checked with Fisqua:
    its codes are checked when an admin releases it.

    The testing account never sets or changes filename_stem or
    external_id (409 `testing_volume_codes`), and a new one lies in the
    volume's space's namespace (409 `name_reserved` for a real volume,
    `testing_name_required` for a testing one; app.core.testing_space).

    A re-parent is refused (409 `cross_space`) when one of the volume and
    its new parent is testing work and the other real work
    (app.core.testing_space.refuse_cross_space), and (409
    `kept_on_unit_move`) when the new parent is
    kept on the unit and the volume is not (kept_volumes.refuse_kept_reparent).
    Locks: the volume FOR UPDATE (the PATCH may change its unique stem or
    external_id, which a weaker lock would have to upgrade at the flush)
    and, with a new parent, the parent FOR SHARE, taken together in
    ascending id order before any other locked read
    (kept_volumes.lock_for_reparent), so the PATCH and a records move
    (refuse_kept_move: source FOR SHARE, target FOR UPDATE), a keep or a
    release (FOR NO KEY UPDATE) between the same volumes lock them in one
    order.
    """
    from app.core import kept_volumes, unit_mode

    from_fisqua = unit_mode.mode(db) == unit_mode.FISQUA
    code_fields = {name: value for name, value in payload.model_dump(exclude_unset=True).items()
                   if name in ("filename_stem", "external_id")}
    _refuse_codes_and_names_outside_the_space(db, volume_id, code_fields,
                                              payload.model_dump(exclude_unset=True).get("name"), current_user)
    checked = _check_new_codes_before_the_lock(db, volume_id, code_fields, current_user) \
        if from_fisqua and code_fields else set()

    # Under the row lock, so that a concurrent PATCH setting a first stem or
    # external_id commits before this one reads the row, and the model's
    # write-once guards compare against the committed value. With a new
    # parent, its row is taken FOR SHARE in the same pass, the two in id
    # order (kept_volumes.lock_for_reparent), before any other locked read.
    new_parent_id = payload.model_dump(exclude_unset=True).get("parent_volume_id")
    if new_parent_id is None or new_parent_id == volume_id:
        volume = _locked_volume_query(db, volume_id).first()
    else:
        volume = kept_volumes.lock_for_reparent(db, volume_id, new_parent_id)
    if not volume:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    _refuse_joining_a_tree_being_removed(db, volume, new_parent_id)

    code_override = bool(from_fisqua and code_fields) and _code_override_under_the_lock(
        db, volume, code_fields, checked, current_user)
    _refuse_a_reparent_across_spaces_or_kept_volumes(db, volume, payload.model_dump(exclude_unset=True))
    _refuse_a_parent_inside_the_volume(db, volume_id, payload.parent_volume_id)
    _refuse_a_stem_naming_a_directory(db, payload.model_dump(exclude_unset=True).get("filename_stem"), volume)

    update_data = payload.model_dump(exclude_unset=True)
    _unnest(db, volume, update_data)
    before = (volume.name, volume.filename_stem,
              volume.project_id, volume.parent_volume_id)
    old_external_id = volume.external_id
    # Only files in the name-based layout sit in a directory named after the
    # volume and its project, so only volumes with such files have them moved
    # by a rename or a re-parent: a volume without a stem, or one given a stem
    # whose files the startup migration has not moved yet
    # (volumes_in_old_layout). Files in `<stem>/` stay where they are.
    # Their files are read by path by an export of any of them, so they are
    # held against exports, before anything is changed, until the files
    # have moved and the commit is done.
    old_dirs = _old_layout_dirs(db, volume) if _layout_changed(volume, update_data) else {}
    held_ids = sorted(old_dirs)
    not_moved: List[str] = []
    with export_jobs.hold_for_file_changes(held_ids, EXPORT_IN_SUBTREE_MESSAGE):
        _set_volume_fields(db, volume, update_data)
        moves = _layout_moves(db, held_ids, old_dirs)
        # Flushed before any file is moved, so that a duplicate stem or
        # external_id, or an end date before the stored start, is refused
        # while nothing on disk has changed.
        try:
            db.flush()
        except IntegrityError as e:
            db.rollback()
            raise integrity_conflict(e)

        # A failed move or commit puts every file already moved back.
        relocate_images_and_commit(db, moves, not_moved, f"Update of volume {volume_id}")
    db.refresh(volume)
    # After the commit, so a refused or failed change logs nothing.
    _log_volume_changes(db, current_user, volume, before, old_external_id, code_override)
    return _volume_answer(volume, not_moved)


def _code_changes(code_fields: dict, stem, external_id) -> dict:
    """The stem and reference code in *code_fields* that differ from the stored ones."""
    stored = {"filename_stem": stem, "external_id": external_id}
    return {name: value for name, value in code_fields.items() if value != stored[name]}


def _refuse_codes_and_names_outside_the_space(db: Session, volume_id: int, code_fields: dict,
                                              new_name: Optional[str], user: User) -> None:
    """update_volume's space refusals of a new code or name, before any Fisqua lookup or row lock.

    The testing account never sets or changes a volume's stem or reference
    code (409 testing_volume_codes), and a new code lies in the volume's
    space's namespace (409 name_reserved, testing_name_required), as a real
    volume's new name does. A value equal to the stored one changes nothing
    and passes. Read unlocked, as plain columns; the model checks the
    namespace again at the flush. A volume that does not exist is left to
    the locked read's 404.
    """
    from app.core import testing_space

    if not code_fields and new_name is None:
        return
    stored = (db.query(Volume.filename_stem, Volume.external_id, Volume.testing)
              .filter(Volume.id == volume_id).first())
    if stored is None:
        return
    new_codes = _code_changes(code_fields, stored.filename_stem, stored.external_id)
    try:
        if new_codes and user.role == testing_space.TESTING_ROLE:
            raise testing_space.SpaceRefused(409, testing_space.TESTING_VOLUME_CODES,
                                             testing_space.TESTING_VOLUME_CODES_MESSAGE)
        testing_space.refuse_namespace(bool(stored.testing), *new_codes.values())
        if not stored.testing:
            testing_space.refuse_namespace(False, new_name)
    except testing_space.SpaceRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail())


def _check_new_codes_before_the_lock(db: Session, volume_id: int, code_fields: dict, user: User) -> set:
    """In fisqua mode, update_volume's refusals of a code change, and its check with Fisqua; the codes checked.

    Before the row lock, so that Fisqua is not asked while the row is held;
    read as plain columns, so the locked read loads the row afresh, and
    checked again under the lock (_code_override_under_the_lock). A change
    from anyone but an admin is a 403 volumes_from_fisqua, a cleared stem a
    422 stem_required, and the new codes of a volume Captua does not keep on
    the unit are checked with Fisqua (contract 1.8).
    """
    from app.core import unit_mode

    checked: set = set()
    stored = (db.query(Volume.filename_stem, Volume.external_id, Volume.kept_on_unit)
              .filter(Volume.id == volume_id).first())
    if stored is None:
        return checked
    changes = _code_changes(code_fields, stored.filename_stem, stored.external_id)
    if changes and user.role != "admin":
        raise _volumes_from_fisqua()
    if "filename_stem" in changes and changes["filename_stem"] is None:
        raise HTTPException(status_code=422, detail={"code": unit_mode.STEM_REQUIRED,
                                                     "message": unit_mode.STEM_REQUIRED_MESSAGE})
    new_codes = [value for value in changes.values() if value is not None]
    if not stored.kept_on_unit:
        _check_codes_with_fisqua(db, new_codes)
        checked.update(new_codes)
    return checked


def _refuse_joining_a_tree_being_removed(db: Session, volume: Volume, new_parent_id: Optional[int]) -> None:
    """Under the new parent's row: a testing volume joins no testing tree a purge is removing."""
    if new_parent_id is None or new_parent_id == volume.id or not volume.testing:
        return
    from app.core import testing_space_expiry
    try:
        testing_space_expiry.refuse_joining_a_marked_tree(db, new_parent_id)
    except HTTPException:
        db.rollback()
        raise


def _code_override_under_the_lock(db: Session, volume: Volume, code_fields: dict, checked: set,
                                  user: User) -> bool:
    """In fisqua mode, the code refusals again under the row lock; whether the request changes a code.

    The stored row may have changed since the unlocked read: a cleared stem
    is a 422 stem_required and a change from anyone but an admin a 403, and
    a new code not checked before is checked with Fisqua now, unless Captua
    keeps the volume on the unit. Every refusal rolls the session back.
    """
    from app.core import unit_mode

    changes = _code_changes(code_fields, volume.filename_stem, volume.external_id)
    if "filename_stem" in changes and changes["filename_stem"] is None:
        db.rollback()
        raise HTTPException(status_code=422, detail={"code": unit_mode.STEM_REQUIRED,
                                                     "message": unit_mode.STEM_REQUIRED_MESSAGE})
    if changes and user.role != "admin":
        db.rollback()
        raise _volumes_from_fisqua()
    unchecked = [value for value in changes.values() if value is not None and value not in checked]
    if unchecked and not volume.kept_on_unit:
        # The row changed since the read above: rare, and checked here.
        try:
            _check_codes_with_fisqua(db, unchecked)
        except HTTPException:
            db.rollback()
            raise
    return bool(changes)


def _refuse_a_reparent_across_spaces_or_kept_volumes(db: Session, volume: Volume, sent: dict) -> None:
    """A re-parent between testing and real work (409 cross_space), or of a volume Captua does not keep into a kept one (409 kept_on_unit_move).

    A kept volume may otherwise move anywhere (NEH-320). A null parent takes
    the volume to the top level of its root's project, the same space as
    its root, so only a new parent is compared. A body that names the
    current parent, or none, is no re-parent.
    """
    from app.core import kept_volumes, testing_space

    if "parent_volume_id" not in sent or sent["parent_volume_id"] == volume.parent_volume_id:
        return
    try:
        if sent["parent_volume_id"] is not None:
            testing_space.refuse_cross_space(db, (None, volume.id),
                                             (None, sent["parent_volume_id"]))
        kept_volumes.refuse_kept_reparent(db, volume, sent["parent_volume_id"])
    except kept_volumes.KeepRefused as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=exc.detail())


def _refuse_a_parent_inside_the_volume(db: Session, volume_id: int, parent_id: Optional[int]) -> None:
    """400 for a volume made its own parent, 404 for a parent that does not exist, 400 for one inside its own subtree."""
    if parent_id is None:
        return
    # Prevent circular references
    if parent_id == volume_id:
        raise HTTPException(status_code=400, detail="Volume cannot be its own parent")

    new_parent = db.query(Volume).filter(Volume.id == parent_id).first()
    if not new_parent:
        raise HTTPException(status_code=404, detail=f"Parent volume {parent_id} not found")

    # Check if new parent is a descendant of this volume (would create cycle)
    current = new_parent
    while current.parent_volume_id is not None:
        if current.parent_volume_id == volume_id:
            raise HTTPException(status_code=400, detail="Cannot create circular volume hierarchy")
        current = db.query(Volume).filter(Volume.id == current.parent_volume_id).first()
        if not current:
            break


def _unnest(db: Session, volume: Volume, update_data: dict) -> None:
    """Turn an explicit null parent in *update_data* into the project of the volume's root, or drop it for a top-level volume.

    An explicit null parent un-nests the volume. A volume has a project or
    a parent, never neither (check_volume_parent), so it becomes a
    top-level volume of the project its root ancestor belongs to. The chain
    is read under the volume's row lock, before anything is changed.
    """
    if "parent_volume_id" not in update_data or update_data["parent_volume_id"] is not None:
        return
    if volume.parent_volume_id is None:
        del update_data["parent_volume_id"]
        return
    root, seen = volume, {volume.id}
    while root.parent_volume_id is not None and root.parent_volume_id not in seen:
        root = db.query(Volume).filter(Volume.id == root.parent_volume_id).first()
        seen.add(root.id)
    update_data["project_id"] = root.project_id


def _layout_changed(volume: Volume, update_data: dict) -> bool:
    """Whether the update renames or re-parents the volume, which moves its name-based directory."""
    return (
        ("name" in update_data and update_data["name"] != volume.name)
        or ("parent_volume_id" in update_data
            and update_data["parent_volume_id"] != volume.parent_volume_id)
    )


def _old_layout_dirs(db: Session, volume: Volume) -> dict:
    """The name-based image directory, by id, of each volume of the subtree with files still in the old layout."""
    old_layout = volumes_in_old_layout(db, volume_and_descendants(db, volume.id))
    subtree = db.query(Volume).filter(Volume.id.in_(old_layout)).all() if old_layout else []
    return {c.id: legacy_image_dir(db, c) for c in subtree}


def _set_volume_fields(db: Session, volume: Volume, update_data: dict) -> None:
    """Write the update's fields; a nested volume loses its direct project link.

    A change to external_id or filename_stem that the model refuses
    (written once; fixed by the first image) is a 409, the session rolled
    back. A volume has exactly one parent.
    """
    try:
        for field, value in update_data.items():
            setattr(volume, field, value)
    except ImmutableFieldError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail={"message": _immutable_message(e)})
    if volume.parent_volume_id is not None:
        volume.project_id = None


def _layout_moves(db: Session, held_ids: List[int], old_dirs: dict) -> list:
    """The (image, new directory) moves of the held volumes whose name-based directory the change moved.

    Each such volume has the files it still has in the old layout moved to
    the new directory, and the rows follow. A stem set in this same request
    changes nothing here: the files are still in the old layout until the
    startup migration.
    """
    moves: list = []
    if not held_ids:
        return moves
    targets = {}
    cols = {c.id: c for c in db.query(Volume).filter(Volume.id.in_(held_ids)).all()}
    for c in cols.values():
        new_dir = legacy_image_dir(db, c)
        if new_dir is not None and new_dir != old_dirs.get(c.id):
            targets[c.id] = new_dir
    if targets:
        records = db.query(Record).filter(Record.volume_id.in_(list(targets))).all()
        for r in records:
            moves.extend((img, targets[r.volume_id]) for img in r.images
                         if image_in_old_layout(cols[r.volume_id], img.file_path))
    return moves


def _log_volume_changes(db: Session, user: User, volume: Volume, before: tuple, old_external_id,
                        code_override: bool) -> None:
    """Log what a committed PATCH changed: collection_renamed, collection_moved and volume_code_override, in that order."""
    volume_id = volume.id
    old_name, old_stem, old_project, old_parent = before
    if (old_name, old_stem) != (volume.name, volume.filename_stem):
        log_event(db, level="INFO", category="activity", action=ACTION_VOLUME_RENAMED,
                  actor=user.username, subject=volume.name,
                  detail=_volume_change_detail(
                      volume_id,
                      stem=(old_stem, volume.filename_stem),
                      name=(old_name, volume.name)))
    if (old_project, old_parent) != (volume.project_id, volume.parent_volume_id):
        log_event(db, level="INFO", category="activity", action=ACTION_VOLUME_MOVED,
                  actor=user.username, subject=volume.name,
                  detail=_volume_change_detail(
                      volume_id,
                      project=(old_project, volume.project_id),
                      parent=(old_parent, volume.parent_volume_id)))
    if code_override and (old_stem, old_external_id) != (volume.filename_stem, volume.external_id):
        log_event(db, level="INFO", category="activity", action="volume_code_override",
                  actor=user.username, subject=volume.name,
                  detail=_volume_change_detail(
                      volume_id,
                      stem=(old_stem, volume.filename_stem),
                      external_id=(old_external_id, volume.external_id)))


def _volume_answer(volume: Volume, not_moved: List[str]):
    """The volume, with the preview sidecars that stayed in the old directory (see relocate_image) when there are any.

    The not_moved key is outside VolumeRead, so that body bypasses
    response_model.
    """
    if not_moved:
        body = jsonable_encoder(VolumeRead.model_validate(volume))
        body["not_moved"] = not_moved
        return JSONResponse(content=body)
    return VolumeRead.model_validate(volume)
