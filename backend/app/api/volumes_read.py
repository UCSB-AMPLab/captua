"""The /volumes routes that read volumes: lists, counts, one volume, its offsite state, hierarchy and capture manifest.

GET /, GET /count, GET /to-send, GET /{volume_id}, GET /{volume_id}/offsite,
GET /{volume_id}/capture-manifest and GET /{volume_id}/hierarchy.

The handlers are registered on the router in app.api.volumes, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_volumes_to_send.py tests/unit/test_volumes_hierarchy.py
tests/unit/test_capture_manifest_export.py tests/unit/test_volumes_order_count_export_detail.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from typing import Optional
from datetime import datetime
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import and_, func

from app.api.deps import get_db_dependency
from app.core.testing_space import scope_query, space_query_param
from app.models.volume import Volume
from app.models.record import Record
from app.models.user import User
from app.schemas.volume import VolumeRead, VolumeWithChildren
from app.core.audit import log_event
from app.api.volumes_access import allow_contributor, allow_read_only


def list_volumes(
    project_id: Optional[int] = Query(None, description="Filter by project"),
    parent_volume_id: Optional[int] = Query(None, description="Filter by parent volume (use 'null' for top-level)"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=1000),
    space: Optional[str] = space_query_param(),
    current_user: User = Depends(allow_read_only),
    db: Session = Depends(get_db_dependency),
):
    """
    List the volumes of the caller's space (app.core.testing_space.scope_query) with optional filters.
    
    - No filters: Returns all volumes of the space
    - project_id: Returns all volumes under this project (top-level only)
    - parent_volume_id: Returns all subvolumes of this volume
    """
    query = scope_query(db.query(Volume), Volume, current_user, space)
    
    if project_id is not None:
        query = query.filter(Volume.project_id == project_id)
    
    if parent_volume_id is not None:
        query = query.filter(Volume.parent_volume_id == parent_volume_id)
    
    # Deterministic order: without an ORDER BY, Postgres returns heap order,
    # which shifts when rows are updated. Also required for stable
    # skip/limit pagination.
    items = query.order_by(Volume.id).offset(skip).limit(limit).all()

    # Bulk-count records per volume in one query (avoids N+1 — the
    # project detail page lists every volume and needs each one's
    # count for the "No. of images/records" column, NEH-179).
    # The same pass takes MAX(modified_at): asking per volume would be the
    # N+1 this query exists to avoid.
    counts_by_id: dict[int, int] = {}
    last_activity_by_id: dict[int, datetime] = {}
    if items:
        rows = (
            db.query(
                Record.volume_id,
                func.count(Record.id),
                func.max(Record.modified_at),
            )
            .filter(Record.volume_id.in_([c.id for c in items]))
            .group_by(Record.volume_id)
            .all()
        )
        for volume_id, count, last_activity in rows:
            counts_by_id[volume_id] = count
            last_activity_by_id[volume_id] = last_activity

    from app.core import colour_card
    from app.core.adopt_journal import journaled_volume_ids
    cards = colour_card.summaries(db, items)
    journaled = journaled_volume_ids()  # None: a journal that cannot be read names every volume
    results = []
    for i in items:
        r = VolumeRead.model_validate(i)
        r.record_count = counts_by_id.get(i.id, 0)
        r.colour_card = cards.get(i.id)
        r.adoption_unfinished = journaled is None or i.id in journaled
        # Left as None for a volume with no records: "never worked on" is
        # not the same as a date, and a caller listing volumes in progress needs
        # to tell them apart.
        r.last_activity_at = last_activity_by_id.get(i.id)
        results.append(r)
    return results


def count_volumes(
    project_id: Optional[int] = Query(None, description="Filter by project"),
    parent_volume_id: Optional[int] = Query(None, description="Filter by parent volume id"),
    space: Optional[str] = space_query_param(),
    current_user: User = Depends(allow_read_only),
    db: Session = Depends(get_db_dependency),
):
    """Return the number of volumes of the caller's space matching the given filters."""
    query = scope_query(db.query(Volume), Volume, current_user, space)
    if project_id is not None:
        query = query.filter(Volume.project_id == project_id)
    if parent_volume_id is not None:
        query = query.filter(Volume.parent_volume_id == parent_volume_id)
    return {"count": query.count()}


def list_volumes_to_send(
    space: Optional[str] = space_query_param(),
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency),
):
    """The volumes with new records to send to review, for the Overview (NEH-457).

    A volume is listed exactly when its own page offers the enabled "Send N
    new records" button (frontend lib/handover.ts):
      - it holds a record POST /{id}/promote would send (app.core.to_send):
        captured, not missing an open side (missing_side set and
        closed_reason not), not prepared for a retake, and not a record with
        no current image and no missing side;
      - it was sent to review before: a record of it is in review, approved,
        rejected or excluded;
      - no record of it waits for the retake of a rejection
        (recapture_turn.retake_clause), which makes promote refuse it with
        `recaptures_pending`. An open missing record does not hold it back,
        as it does not hold promote back.
    A volume never sent (a first capture in progress) is not listed: its page
    offers "Send for review", not new records.

    Each row: volumeId, projectId (the project that owns the volume,
    through its parents for a nested one), name, filenameStem, and toSend,
    how many records promote would send. Most to send first, then by name
    and id. Admin and operator, as promote. The volumes of the caller's
    space (app.core.testing_space.scope_query): real work, or an
    administrator's testing volumes with `space=testing`. Read-only.

    At most two statements whatever the unit holds: the volumes, aggregated
    in one grouped query, and the volumes' parent links, read only when
    a listed volume has no project of its own.
    """
    from sqlalchemy import case
    from app.core.recapture_turn import retake_clause
    from app.core.to_send import to_send_clause

    sendable = to_send_clause(Record)
    sent_before = Record.status.in_(("in_review", "approved", "rejected", "excluded"))
    to_send = func.sum(case((sendable, 1), else_=0))
    query = (
        db.query(Volume.id, Volume.name, Volume.filename_stem,
                 Volume.project_id, Volume.parent_volume_id, to_send.label("to_send"))
        .join(Record, Record.volume_id == Volume.id)
        .group_by(Volume.id, Volume.name, Volume.filename_stem,
                  Volume.project_id, Volume.parent_volume_id)
        .having(and_(
            to_send > 0,
            func.sum(case((sent_before, 1), else_=0)) > 0,
            func.sum(case((retake_clause(), 1), else_=0)) == 0,
        ))
    )
    rows = (
        scope_query(query, Volume, current_user, space)
        .order_by(to_send.desc(), Volume.name, Volume.id)
        .all()
    )
    projects = _owning_project_ids(db, rows)
    return [
        {
            "volumeId": cid,
            "projectId": projects.get(cid),
            "name": name,
            "filenameStem": stem,
            "toSend": int(count),
        }
        for cid, name, stem, _project, _parent, count in rows
    ]


def _owning_project_ids(db: Session, rows) -> dict:
    """{volume id: owning project id or None} for rows of (id, name, stem, project_id, parent_volume_id, ...).

    A volume with a project_id owns it. For a nested one, every volume's
    parent link is read in one statement and walked up, as
    storage_ops.resolve_project walks it row by row; a cycle or a dead end
    gives None.
    """
    owners = {row[0]: row[3] for row in rows if row[3]}
    nested = [row for row in rows if not row[3]]
    if not nested:
        return owners
    links = {cid: (project_id, parent_id) for cid, project_id, parent_id in
             db.query(Volume.id, Volume.project_id, Volume.parent_volume_id).all()}
    for row in nested:
        seen: set = set()
        current = row[4]
        owner = None
        while current is not None and current not in seen and current in links:
            seen.add(current)
            project_id, parent_id = links[current]
            if project_id:
                owner = project_id
                break
            current = parent_id
        owners[row[0]] = owner
    return owners


def get_volume(
    volume_id: int,
    current_user: User = Depends(allow_read_only),
    db: Session = Depends(get_db_dependency)
):
    """Get a specific volume by ID."""
    from app.core import colour_card

    volume = db.query(Volume).filter(Volume.id == volume_id).first()
    if not volume:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    from app.core.adopt_journal import journal_names_volume

    read = VolumeRead.model_validate(volume)
    read.colour_card = colour_card.summaries(db, [volume])[volume.id]
    read.adoption_unfinished = journal_names_volume(volume.id)
    return read


def get_volume_offsite_state(
    volume_id: int,
    current_user: User = Depends(allow_read_only),
    db: Session = Depends(get_db_dependency)
):
    """The volume's received indicator (NEH-227), derived from its objects' rows.

    `received` is true when the volume has objects to upload and every one is
    verified. `refusals` lists each object refused because the bucket already
    held another file at its key, with both SHA1s. `held` and `hold_file`
    report the unit's offsite upload hold (app.core.offsite_hold), under which
    nothing is uploaded and the volume cannot be freed. A route of its own rather
    than fields on VolumeRead, so listing volumes does not derive this
    for each of them.

    `fisqua` is null when Fisqua is not configured. Otherwise `outbox` lists
    the volume's capture manifests for Fisqua, newest first, each with its
    delivery state (app.models.fisqua), and `status` is the latest status
    Fisqua gave for the volume, or null.

    `kept_on_unit` is true while Captua keeps the volume on the unit
    (NEH-320): nothing of it is pending, and `total` counts the files Captua
    would copy once an admin releases it.
    """
    volume = db.query(Volume).filter(Volume.id == volume_id).first()
    if not volume:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    return _offsite_state(db, volume)


def _offsite_state(db: Session, volume) -> dict:
    from app.core.fisqua_outbox_status import volume_fisqua_state
    from app.core.image_upload_status import volume_upload_state
    from app.core.offsite_free import restore_available

    # `restorable`: whether this unit can restore freed files (NEH-380), so the
    # interface offers a restore only where one can run.
    return {**volume_upload_state(db, volume), "fisqua": volume_fisqua_state(db, volume.id),
            "restorable": restore_available()}


def export_capture_manifest(
    volume_id: int,
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency)
):
    """The volume's capture manifest for Fisqua (exchange contract 1.6, artefact 2), as a JSON download.

    A unit with a Fisqua token sends the manifest itself at handover
    (app.core.fisqua_outbox). This route stays for units without a token
    (contract 1.2 §9).

    Built from the catalogue, the capture manifests and offsite_objects only
    (app.core.capture_manifest), with a fresh id each time. Admins and
    operators only, like promotion: the manifest is how a handed-over volume
    reaches Fisqua, and handing over is the operator's act, not a
    reviewer's. Answers 409 when Fisqua would refuse the file, with a
    message naming the fix and, per problem, the records concerned. Each
    export is written to the system log with its id and counts.
    """
    from datetime import timezone as _tz

    from app.core.capture_manifest import (
        EXPORT_ACTION, ManifestRefused, build_capture_manifest, download_name, manifest_counts,
    )

    volume = db.query(Volume).filter(Volume.id == volume_id).first()
    if not volume:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")

    now = datetime.now(_tz.utc)
    try:
        doc = build_capture_manifest(db, volume, now=now)
    except ManifestRefused as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"message": exc.message, "problems": [p.as_dict() for p in exc.problems]},
        )
    db.commit()  # end the read transaction before the log's own commit

    counts = manifest_counts(doc)
    log_event(db, level="INFO", category="activity", action=EXPORT_ACTION,
              actor=current_user.username, subject=volume.filename_stem,
              detail=(f"volume {volume.id} id={doc['id']} records={counts['records']} "
                      f"images={counts['images']} previews={counts['previews']}"))
    name = download_name(doc["volumes"][0]["stem"], now)
    return JSONResponse(content=doc, headers={"Content-Disposition": f'attachment; filename="{name}"'})


def get_volume_hierarchy(
    volume_id: int,
    current_user: User = Depends(allow_read_only),
    db: Session = Depends(get_db_dependency)
):
    """
    Get volume with nested child volumes (full hierarchy tree).
    Includes record counts at each level.
    """
    volume = db.query(Volume).options(
        selectinload(Volume.child_volumes)
    ).filter(Volume.id == volume_id).first()
    
    if not volume:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    
    # Count records in this volume (volume_id lives on Record)
    record_count = db.query(func.count(Record.id)).filter(
        Record.volume_id == volume_id
    ).scalar()
    
    result = VolumeWithChildren.model_validate(volume)
    result.record_count = record_count
    return result
