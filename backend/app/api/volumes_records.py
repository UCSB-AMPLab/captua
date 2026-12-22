"""The /volumes routes that act on a volume's records: moving them, their order, missing openings and renumbering.

POST /{volume_id}/move-records, PATCH /{volume_id}/records/reorder,
POST /{volume_id}/records/missing-opening (contract 1.9 §10) and
POST /{volume_id}/images/renumber.

The handlers are registered on the router in app.api.volumes, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_adopt_journal_guards.py tests/unit/test_renumber_sequence_only.py
tests/unit/test_missing_openings.py tests/unit/test_fisqua_published.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException, Query
from typing import List
from sqlalchemy.orm import Session

from app.api.deps import get_db_dependency
from app.models.volume import Volume
from app.models.record import Record
from app.models.user import User
from app.schemas.record import MissingOpeningsCreate, RecordListRead, ReorderRecords
# The one place a status transition is validated and applied, so the
# promotion invariant cannot be skipped by reaching a record from here
# (NEH-260). app.api.cameras_capture_records imports _supersede_current_images the same way.
from app.api.records_status import _serialize_record, is_movable
from app.core.audit import log_event
from app.core.export_jobs import export_jobs
from app.core.record_sequence import (
    REORDER_IDS_MESSAGE,
    VOLUME_CHANGED_MESSAGE,
    AfterRecordError,
    ReorderIdsError,
    VolumeChangedError,
    listing_order,
    next_sequences,
    renumber_volume_records,
    insert_placeholders,
    reorder_volume_records,
)
from app.core.published_records import (
    PUBLISHED_MOVE_DETAIL,
    PUBLISHED_REORDER_DETAIL,
    keeps_published_order,
    published_record_ids,
)
from app.core.storage_ops import volume_image_dir, relocate_images_and_commit
from app.api.volumes_access import allow_contributor, logger


def move_volume_records(
    volume_id: int,
    target_volume_id: int = Query(..., description="ID of the target volume to move records into"),
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency)
):
    """
    Move all records from one volume to another, relocating their image
    files on disk so the moved records keep pointing at existing files.
    The moved records take the sequences after the target's highest, in the
    order they were listed in the source.
    """
    source = db.query(Volume).filter(Volume.id == volume_id).first()
    if not source:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    # Neither out of nor into a volume an unfinished adoption names (app.core.adopt_journal).
    from app.core.adopt_journal import refuse_if_adopted_away, refuse_if_journaled
    refuse_if_journaled([volume_id, target_volume_id])

    target = db.query(Volume).filter(Volume.id == target_volume_id).first()
    if not target:
        raise HTTPException(status_code=404, detail=f"Target volume {target_volume_id} not found")

    # `<stem>/captures` for a target with a stem, its name-based directory otherwise
    target_dir = volume_image_dir(db, target)
    if target_dir is None:
        raise HTTPException(status_code=422, detail="Target volume is not attached to a project")

    # Locked, because the refusal below reads each record's status and the
    # relocation that follows is a filesystem move no transaction takes back.
    # Locked in id order, as every path that locks several records does.
    records = (
        db.query(Record)
        .filter(Record.volume_id == volume_id)
        .order_by(Record.id)
        .with_for_update(of=Record)
        .all()
    )

    _refuse_moving_records_out_of_reach(db, records, volume_id, target_volume_id)

    # Not between testing and real work (app.core.testing_space), nor between
    # a volume Captua keeps on the unit and one it does not (NEH-320).
    from app.core import kept_volumes, testing_space
    try:
        testing_space.refuse_cross_space(db, (None, volume_id), (None, target_volume_id))
        kept_volumes.refuse_kept_move(db, volume_id, target_volume_id)
    except kept_volumes.KeepRefused as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=exc.detail())

    # The moved records take the sequences after the target's highest, in
    # their listing order in the source, so no two records of the target
    # share one. The
    # target's row is locked after the records, as every path that takes both
    # does, and held until the commit (app/core/record_sequence.py).
    sequences = next_sequences(db, target_volume_id, len(records))
    if sequences is None:
        raise HTTPException(status_code=404, detail=f"Target volume {target_volume_id} not found")
    # Again, now the source's records and the target's row are locked: an adoption takes the same locks,
    # so one that ran while this request waited for them has left its journal, if it kept one, by now.
    # The check above only refuses early.
    try:
        refuse_if_journaled([volume_id, target_volume_id])
        # Not into a volume an adoption closed (Volume.captures_adopted_at), read under the target's lock.
        refuse_if_adopted_away(db, [target_volume_id])
    except HTTPException:
        db.rollback()
        raise

    not_moved: List[str] = []
    moves: List = []
    for r, seq in zip(listing_order(records), sequences):
        r.volume_id = target_volume_id
        r.sequence = seq
        moves.extend((img, target_dir) for img in r.images)
    # Only the source is held: its records' files leave the paths an export of
    # it would read. The target's existing files are not touched, because
    # relocate_image never moves a file onto one that is there.
    with export_jobs.hold_for_file_changes([volume_id]):
        # A failed move or commit puts every file already moved back.
        relocate_images_and_commit(
            db, moves, not_moved,
            f"Move of records from volume {volume_id} to {target_volume_id}",
        )

    logger.info(f"Moved {len(records)} records from volume {volume_id} to {target_volume_id}")
    body = {"moved": len(records), "target_volume_id": target_volume_id}
    if not_moved:
        # Preview sidecars that stayed in the old directory (see relocate_image)
        body["not_moved"] = not_moved
    return body


def _refuse_moving_records_out_of_reach(db: Session, records: list, volume_id: int,
                                       target_volume_id: int) -> None:
    """409 for a records move while any record has been handed over, then while any has files stored offsite.

    Same rule as the single-record move (NEH-260): a record that has been
    handed over is not moved out from under the review it is waiting for.
    A record whose images are in the bucket stays in its volume: their keys
    are under this volume's stem and never change; a move into the same
    volume is not refused for it. All or nothing, because moving some of a
    volume's records and refusing the rest leaves the operator with no
    way to tell which went. The detail names the blocking records.

    First, for every role, a move into another volume of any record Fisqua
    has published in this one (app.core.published_records), with
    PUBLISHED_MOVE_DETAIL as the message.
    """
    if target_volume_id != volume_id:
        published = set(published_record_ids(db, volume_id))
        blocking = [r.id for r in records if r.id in published]
        if blocking:
            raise HTTPException(
                status_code=409,
                detail={"message": PUBLISHED_MOVE_DETAIL, "blocking_record_ids": blocking},
            )
    handed_over = [r.id for r in records if not is_movable(r)]
    if handed_over:
        raise HTTPException(
            status_code=409,
            detail={
                "message": (
                    f"Cannot move: {len(handed_over)} record(s) have been handed over "
                    f"for review: {handed_over}. Take this volume back first."
                ),
                "blocking_record_ids": handed_over,
            },
        )

    from app.core.image_upload_status import records_stored_offsite

    stored = records_stored_offsite(db, [r.id for r in records])
    if stored and target_volume_id != volume_id:
        raise HTTPException(
            status_code=409,
            detail={
                "message": (
                    f"Cannot move: {len(stored)} record(s) have files already stored "
                    f"offsite under this volume: {stored}."
                ),
                "blocking_record_ids": stored,
            },
        )


# ==============================================================================
# Record ordering
# ==============================================================================

def set_record_order(
    volume_id: int,
    payload: ReorderRecords,
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency)
):
    """
    Set the order of a volume's records.

    Body: { "ordered_ids": [3, 1, 5, 2, ...] }, every record of the volume
    exactly once. Each record's `sequence` is set to its position in the
    list, counted from 1. A list that leaves a record out, repeats one or
    names one from elsewhere is refused with 422 and REORDER_IDS_MESSAGE,
    and nothing is written. The volume's records and then its row are locked
    for the transaction (app/core/record_sequence.py); if records keep being
    added to the volume meanwhile, it answers 409 with VOLUME_CHANGED_MESSAGE.
    A list that puts the records Fisqua has published out of the published
    manifest's order is refused with 409 and PUBLISHED_REORDER_DETAIL, for
    every role (app.core.published_records); new records may go anywhere
    between them.
    """
    try:
        reordered = reorder_volume_records(db, volume_id, payload.ordered_ids)
    except ReorderIdsError:
        db.rollback()
        raise HTTPException(status_code=422, detail=REORDER_IDS_MESSAGE)
    except VolumeChangedError:
        db.rollback()
        raise HTTPException(status_code=409, detail=VOLUME_CHANGED_MESSAGE)
    if reordered is None:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    # Checked under the record locks the reorder took, before the commit.
    if not keeps_published_order(published_record_ids(db, volume_id), payload.ordered_ids):
        db.rollback()
        raise HTTPException(status_code=409, detail=PUBLISHED_REORDER_DETAIL)

    db.commit()
    return {"reordered": reordered}


# ==============================================================================
# Openings never captured (contract 1.9 §10)
# ==============================================================================

def mark_missing_openings(
    volume_id: int,
    payload: MissingOpeningsCreate,
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency)
):
    """
    Mark openings never captured: insert placeholders right after a record of the volume.

    Body: {"afterRecordId", "count" (1 to 50, or null for one), "expected",
    "note" (each at most 2,000 characters), "requestId" (at most 64)}, all
    but afterRecordId optional. afterRecordId names a record of this volume,
    of any status, excluded included. Each placeholder is a dual record with
    no image that misses both pages (missing_side "both"), captured, carrying
    what it should hold, the note and the request id
    (app.core.record_sequence.insert_placeholders). They take the sequences
    right after the record, and every later record's sequence moves up by
    the count; no file is renamed or touched (contract 1.9 §10.2). The
    volume's records and then its row are locked for the transaction
    (app/core/record_sequence.py); if records keep being added meanwhile it
    answers 409 with VOLUME_CHANGED_MESSAGE. Returns the placeholders, in
    order. 404 for an unknown volume or record, 422 for a record of another
    volume or a bad body. Writes `missing_openings_marked` to the system log.
    A volume handed over before is handed over again in the same transaction
    when nothing else holds it (app.core.fisqua_outbox.hand_over_again_after_missing_change).
    """
    volume = db.query(Volume).filter(Volume.id == volume_id).first()
    if volume is None:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    after = db.get(Record, payload.afterRecordId)
    if after is None:
        raise HTTPException(status_code=404, detail=f"Record {payload.afterRecordId} not found")
    other_volume = (f"Record {payload.afterRecordId} is not in volume {volume_id}, "
                    "so no opening can be marked after it there.")
    if after.volume_id != volume_id:
        raise HTTPException(status_code=422, detail=other_volume)
    count = payload.count or 1
    try:
        made = insert_placeholders(db, volume_id, payload.afterRecordId, count,
                                   expected=payload.expected, note=payload.note,
                                   request_id=payload.requestId, created_by=current_user.username)
    except AfterRecordError:
        # Moved out of the volume while its records were being locked.
        db.rollback()
        raise HTTPException(status_code=422, detail=other_volume)
    except VolumeChangedError:
        db.rollback()
        raise HTTPException(status_code=409, detail=VOLUME_CHANGED_MESSAGE)
    if made is None:
        db.rollback()
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    # After the volume's locks, as promotion queues its handover after its own.
    from app.core.fisqua_outbox import hand_over_again_after_missing_change
    queued = hand_over_again_after_missing_change(db, volume_id)
    db.commit()
    if queued is not None:
        from app.core.image_upload_schedule import image_upload_scheduler
        image_upload_scheduler.wake()
    for rec in made:
        db.refresh(rec)
    out = [_serialize_record(rec, schema=RecordListRead) for rec in made]
    log_event(db, level="INFO", category="activity", action="missing_openings_marked",
              actor=current_user.username, subject=volume.name,
              detail=(f"volume {volume_id} after {payload.afterRecordId} count={count} "
                      f"requestId={payload.requestId} records={[r.id for r in out]}"))
    return out


# ==============================================================================
# Renumbering (records' sequence only)
# ==============================================================================

def renumber_images(
    volume_id: int,
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency)
):
    """
    Renumber a volume's records: set their `sequence` to 1..N in the order
    they are listed in (`sequence`, NULLs last, then id), in one transaction.

    No file is renamed, moved or written, and no manifest line is written
    (contract 1.1 §3): a file's name carries its capture ordinal, and order
    is the records' `sequence`. Records of other volumes are not touched.
    The volume's records and then its row are locked for the transaction
    (app/core/record_sequence.py), so no record added to the volume
    meanwhile can take a sequence the rewrite hands out; if records keep
    being added meanwhile, it answers 409 with VOLUME_CHANGED_MESSAGE. If the
    commit fails, every sequence stays as it was.
    """
    try:
        renumbered = renumber_volume_records(db, volume_id)
    except VolumeChangedError:
        db.rollback()
        raise HTTPException(status_code=409, detail=VOLUME_CHANGED_MESSAGE)
    if renumbered is None:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    volume = db.get(Volume, volume_id)
    try:
        db.commit()
    except Exception:
        db.rollback()
        logger.exception(f"Renumber DB commit failed for volume {volume_id}; no sequence was changed")
        raise HTTPException(
            status_code=500,
            detail="The database update failed, so no record was renumbered. Please retry",
        )

    log_event(db, level="INFO", category="activity", action="images_renumbered",
              actor=current_user.username, subject=volume.name,
              detail=f"Renumbered {renumbered} records")
    return {"renumbered": renumbered}
