"""The /volumes route that creates a volume, and the volume helpers the other volume routes share.

POST /, with its refusals (a testing volume, a namespace, a place, a change
since Fisqua's decision, a stem naming a directory) and its checks with
Fisqua. Also the volume row under its lock (_locked_volume_query), a
volume kept on the unit (_kept_parent) and the messages app.api.volumes_update
uses too.

The handler is registered on the router in app.api.volumes, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_volume_volume_identity.py tests/unit/test_kept_on_unit.py
tests/unit/test_reference_code_is_the_stem.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException
from typing import Optional
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.api.deps import get_db_dependency
from app.models.volume import Volume, stem_directory_collision
from app.models.project import Project
from app.models.record import ImmutableFieldError
from app.models.user import User
from app.schemas.volume import VolumeCreate, VolumeCreateRequest, VolumeRead
from app.core.audit import log_event
from app.core.stored_names import ACTION_VOLUME_CREATED
from app.core.db_errors import integrity_conflict
from app.api.volumes_access import allow_contributor


EXPORT_IN_SUBTREE_MESSAGE = (
    "An export of this volume, or of a volume inside it, is running. "
    "Wait for it to finish, then try again."
)


def _locked_volume_query(db: Session, volume_id: int):
    """The volume row under SELECT ... FOR UPDATE (no lock clause on SQLite)."""
    return db.query(Volume).filter(Volume.id == volume_id).with_for_update()


def _volume_change_detail(volume_id: int, **changes) -> str:
    """The detail of a volume-change event: the id, then each `label old -> new`."""
    parts = [f"id={volume_id}"]
    parts += [f"{label} {old!r} -> {new!r}" for label, (old, new) in changes.items()]
    return "; ".join(parts)


def _volumes_from_fisqua() -> HTTPException:
    """The 403 for an operator creating a volume or changing its codes in fisqua mode (app.core.unit_mode)."""
    from app.core import unit_mode

    return HTTPException(status_code=403, detail={"code": unit_mode.VOLUMES_FROM_FISQUA,
                                                  "message": unit_mode.VOLUMES_FROM_FISQUA_MESSAGE})


def _check_codes_with_fisqua(db: Session, codes) -> None:
    """An admin's new reference codes in fisqua mode, checked with Fisqua (contract 1.8); an HTTPException if refused."""
    from app.core import fisqua_lookup

    try:
        fisqua_lookup.check_reference_codes(db, codes)
    except fisqua_lookup.CodeRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail())


def _kept_parent(db: Session, parent_id: int, lock: bool = False) -> bool:
    """Whether Captua keeps the parent volume on the unit (NEH-320); its row FOR SHARE with `lock`."""
    query = db.query(Volume.kept_on_unit).filter(Volume.id == parent_id)
    if lock:
        query = query.with_for_update(read=True)
    return bool(query.scalar())


def _immutable_message(exc: ImmutableFieldError) -> str:
    """The client-facing message for a refused identity change, without the stored values."""
    text = str(exc)
    if "filename_stem" in text:
        return "The volume has already captured images, so its file name stem cannot be changed."
    return "The volume's external identifier is written once and cannot be changed."


def _as_volume_create(payload: VolumeCreateRequest) -> VolumeCreate:
    """The body validated as VolumeCreate, which requires a stem; a 422 with pydantic's errors otherwise.

    A body with no stem and another invalid field is answered with the
    other field's error only, since FastAPI refuses it before this runs.
    The 422 carries each error's type, loc and msg only (app.main).
    """
    from fastapi.exceptions import RequestValidationError
    from pydantic import ValidationError

    try:
        return VolumeCreate.model_validate(payload.model_dump(mode="json", exclude_unset=True))
    except ValidationError as exc:
        raise RequestValidationError(
            [{**error, "loc": ("body", *error["loc"])} for error in exc.errors(include_url=False)]) from None


def create_volume(
    payload: VolumeCreateRequest,
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency)
):
    """
    Create a new volume.
    
    Must specify either project_id (for top-level volume) OR parent_volume_id (for nested subvolume).

    The unit's mode and projects setting (app.core.unit_mode) apply. While
    projects are hidden, a volume without a parent volume goes into the
    unit's default project, and any project_id given is ignored; with
    projects shown, giving neither is still a 400. In fisqua
    mode an operator is refused with a 403 (`volumes_from_fisqua`); an
    admin's volume is saved only once Fisqua knows its stem, and its
    external_id when set (contract 1.8; 422 `unknown_reference_code`, 409
    `fisqua_no_lookup` or `fisqua_unreachable`), and is logged
    `volume_created_override`.

    `kept_on_unit` (NEH-320, app.core.kept_volumes): in offline mode every
    new volume is kept on the unit, whatever is sent. In backup and fisqua
    mode an admin may ask for it, and in fisqua mode such a volume is not
    checked with Fisqua, its override logged with the flag; from anyone
    else, true is a 403 (`kept_on_unit_admin_only`). A subvolume of a
    kept volume is kept. The mode, and the parent's flag, are read again in
    the insert's transaction, the settings row and the parent's row FOR
    SHARE; a switch, or a keep or a release of the parent, committed
    meanwhile is a 409 `mode_changed` and nothing is created.

    The testing account creates testing volumes only, in every mode: in a
    testing project (`project_id`, required for a top-level volume and
    honoured with projects hidden; 400 without it) or under a testing
    volume. It is not refused in fisqua mode, its volume is kept on the
    unit whatever `kept_on_unit` says and is not checked with Fisqua, and a
    `filename_stem` or `external_id` it sends is a 409
    `testing_volume_codes`. While free space is below the reserve kept for
    real work the testing account creates none (507 `testing_reserve`,
    app.core.testing_space.refuse_below_reserve). Every testing volume, whoever creates it, is
    given its stem from the reserved series in the insert's transaction
    (app.core.testing_space.series_stem), and no reference code.
    """
    from app.core import testing_space, unit_mode

    tester = current_user.role == testing_space.TESTING_ROLE
    if not tester:
        payload = _as_volume_create(payload)
    unit = unit_mode.current(db)
    from_fisqua = unit.mode == unit_mode.FISQUA
    if tester:
        _refuse_a_testing_volume_request(db, payload)
    if from_fisqua and current_user.role != "admin" and not tester:
        raise _volumes_from_fisqua()
    # A testing volume is kept on the unit (below), whatever is sent.
    kept = True if tester else _kept_on_create(unit.mode, payload, current_user)
    # A subvolume of a volume Captua keeps on the unit is kept too.
    parent_kept = (payload.parent_volume_id is not None
                   and _kept_parent(db, payload.parent_volume_id))
    if parent_kept:
        kept = True
    project_id = _new_volume_project_id(payload, unit.projects_shown, tester)

    # A volume in a testing project, or under a testing volume, is testing
    # work and kept on the unit from here (app.core.testing_space), so it is
    # not checked with Fisqua. The default project chosen below is never a
    # testing project.
    volume_testing = testing_space.is_testing(db, project_id=project_id, volume_id=payload.parent_volume_id)
    if tester and not volume_testing:
        # A place that names no row: the testing account creates no real volume.
        raise HTTPException(status_code=404, detail=testing_space.not_found_detail())
    if volume_testing:
        kept = True
    _refuse_a_new_volume_outside_its_namespace(volume_testing, payload)

    if from_fisqua and not kept:
        _check_codes_with_fisqua(db, [payload.filename_stem, payload.external_id])

    if project_id is None and payload.parent_volume_id is None:
        project_id = _default_project_id(db, current_user)
    _refuse_a_missing_place(db, project_id, payload.parent_volume_id)

    volume = Volume(
        name=payload.name,
        description=payload.description,
        archival_metadata=payload.archival_metadata,
        project_id=project_id,
        parent_volume_id=payload.parent_volume_id,
        filename_stem=payload.filename_stem,
        external_id=payload.external_id,
        date=payload.date,
        date_start=payload.date_start,
        date_end=payload.date_end,
        sequence=payload.sequence,
        custom_attributes=payload.custom_attributes,
        created_by=payload.created_by or current_user.username,
        kept_on_unit=kept,
    )

    _refuse_a_stem_naming_a_directory(db, payload.filename_stem)
    _refuse_a_change_since_the_decision(db, unit.mode, payload.parent_volume_id, parent_kept, volume_testing)
    _insert_volume(db, volume, volume_testing)
    db.refresh(volume)
    _log_volume_created(db, current_user, volume, from_fisqua and not tester, kept)
    return VolumeRead.model_validate(volume)


def _refuse_a_testing_volume_request(db: Session, payload) -> None:
    """The testing account's refusals of a new volume, before anything else is read.

    It sends no stem or reference code (409 testing_volume_codes), names a
    testing project or a testing parent volume (400 without either; it
    never uses the default project), and creates none while free space is
    below the reserve kept for real work (507 testing_reserve): a new
    testing volume is where testing captures go.
    """
    from app.core import testing_space

    try:
        testing_space.refuse_testing_volume_codes(payload.filename_stem, payload.external_id)
    except testing_space.SpaceRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail())
    if payload.project_id is None and payload.parent_volume_id is None:
        raise HTTPException(status_code=400, detail="Must specify either project_id or parent_volume_id")
    testing_space.refuse_below_reserve(db)


def _kept_on_create(mode: str, payload, user: User) -> bool:
    """Whether a new volume is kept on the unit, from the mode and the request (kept_volumes.kept_on_create).

    In offline mode every new volume is kept; in the other modes only an
    admin may ask for it, and a request from anyone else is refused (403
    kept_on_unit_admin_only).
    """
    from app.core import kept_volumes

    try:
        return kept_volumes.kept_on_create(mode, payload.kept_on_unit, user.role == "admin")
    except kept_volumes.KeepRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail())


def _new_volume_project_id(payload, projects_shown: bool, tester: bool) -> Optional[int]:
    """The project_id a new volume is created with; 400 when the request names its place wrongly.

    While projects are hidden every new volume goes into the unit's default
    project, whoever creates it but the testing account: a given
    project_id is ignored (None here; the default project is chosen later).
    The testing account's project_id is always honoured. A subvolume
    (parent_volume_id) is created as before. A volume names exactly one
    of a project and a parent: with projects shown, giving neither is a
    400, and giving both is always one.
    """
    project_id = payload.project_id if projects_shown or tester else None
    if project_id is None and payload.parent_volume_id is None and projects_shown:
        raise HTTPException(status_code=400, detail="Must specify either project_id or parent_volume_id")
    if project_id is not None and payload.parent_volume_id is not None:
        raise HTTPException(status_code=400, detail="Cannot specify both project_id and parent_volume_id")
    return project_id


def _refuse_a_new_volume_outside_its_namespace(volume_testing: bool, payload) -> None:
    """409 for a new volume whose stem, reference code or name lies outside its space's namespace.

    A real volume's stem, reference code and name never lie in the testing
    namespace (409 name_reserved), and a testing volume's codes always do
    (409 testing_name_required). The default project chosen later is real,
    as a volume with neither place is. A real volume's name never lies in
    it either (app.models.volume).
    """
    from app.core import testing_space

    try:
        testing_space.refuse_namespace(volume_testing, payload.filename_stem, payload.external_id)
        if not volume_testing:
            testing_space.refuse_namespace(False, payload.name)
    except testing_space.SpaceRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail())


def _default_project_id(db: Session, user: User) -> int:
    """The id of the unit's default project, made when the unit has none (app.core.unit_mode.default_project)."""
    from app.core import unit_mode
    from app.core.list_import import ListRefused, ProjectLockUnavailable
    from app.core.project_names import ProjectDirectoryTaken

    try:
        return unit_mode.default_project(db, user.username)[0].id
    except ProjectLockUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ProjectDirectoryTaken as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail())
    except ListRefused as exc:
        raise HTTPException(status_code=409, detail={"message": str(exc)})


def _refuse_a_missing_place(db: Session, project_id: Optional[int], parent_id: Optional[int]) -> None:
    """404 for a project, then a parent volume, that does not exist."""
    if project_id is not None:
        project = db.query(Project).filter(Project.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail=f"Project {project_id} not found")

    if parent_id is not None:
        parent = db.query(Volume).filter(Volume.id == parent_id).first()
        if not parent:
            raise HTTPException(status_code=404, detail=f"Parent volume {parent_id} not found")


def _refuse_a_change_since_the_decision(db: Session, mode: str, parent_id: Optional[int], parent_kept: bool,
                                        volume_testing: bool) -> None:
    """The mode and the parent's flag read again in the insert's transaction (NEH-320), and a parent being purged.

    The settings row FOR SHARE and the parent's row FOR SHARE, so a switch,
    a keep or a release either committed before and is seen here, or waits
    for this commit. What was decided under another mode, or on a parent
    flag that a keep or a release has changed since, is refused (409
    mode_changed) rather than stored with its flag. Then, under the
    parent's row, nothing joins a testing tree a purge is removing. Each
    refusal rolls the session back.
    """
    from app.core import unit_mode, testing_space_expiry

    if unit_mode.mode_for_insert(db) != mode or (
            parent_id is not None
            and _kept_parent(db, parent_id, lock=True) != parent_kept):
        db.rollback()
        raise HTTPException(status_code=409, detail=unit_mode.ModeChangedDuringWrite().detail())
    if volume_testing and parent_id is not None:
        try:
            testing_space_expiry.refuse_joining_a_marked_tree(db, parent_id)
        except HTTPException:
            db.rollback()
            raise


def _insert_volume(db: Session, volume: Volume, volume_testing: bool) -> None:
    """Insert and commit a new volume; a duplicate stem or external_id, or a CHECK on the row, is a 409.

    A testing volume is given its stem from its own id in the reserved
    series before anything can capture into it, and is kept for a term
    from now; every capture into it keeps it longer.
    """
    from app.core import testing_space, testing_space_expiry

    try:
        db.add(volume)
        if volume_testing:
            db.flush()
            volume.filename_stem = testing_space.series_stem(volume.id)
            volume.testing_expires_at = testing_space_expiry.expires_at(db)
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise integrity_conflict(e)


def _log_volume_created(db: Session, user: User, volume: Volume, override: bool, kept: bool) -> None:
    """Log collection_created and, for a volume created in fisqua mode by anyone but the testing account, volume_created_override."""
    log_event(db, level="INFO", category="activity", action=ACTION_VOLUME_CREATED,
              actor=user.username, subject=volume.name)
    if not override:
        return
    detail = _volume_change_detail(volume.id, stem=(None, volume.filename_stem),
                                   external_id=(None, volume.external_id))
    if kept:
        detail += "; kept on the unit, not checked with Fisqua"
    log_event(db, level="INFO", category="activity", action="volume_created_override",
              actor=user.username, subject=volume.name, detail=detail)


def _refuse_a_stem_naming_a_directory(db: Session, new_stem: Optional[str],
                                      volume: Optional[Volume] = None) -> None:
    """409 for a stem that names a project's directory (app.models.volume).

    No stem, and the stem *volume* already has, are not checked.
    """
    if new_stem is None or (volume is not None and new_stem == volume.filename_stem):
        return
    message = stem_directory_collision(db, stem=new_stem, volume=volume)
    if message:
        raise HTTPException(status_code=409, detail={"message": message})
