"""The /volumes routes for the handover (NEH-260): promoting a volume, taking it back, exchanging pages and its status history.

POST /{volume_id}/promote, POST /{volume_id}/take-back, GET and POST
/{volume_id}/exchange-pages and GET /{volume_id}/status-changes.

The handlers are registered on the router in app.api.volumes, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_volume_handover.py tests/unit/test_missing_handover.py
tests/unit/test_page_exchange.py tests/unit/test_record_status_history.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, update

from app.api.deps import get_db_dependency
from app.models.volume import Volume
from app.models.record import Record, RecordStatusChange
from app.models.user import User
# The one place a status transition is validated and applied, so the
# promotion invariant cannot be skipped by reaching a record from here
# (NEH-260). app.api.cameras_capture_records imports _supersede_current_images the same way.
from app.api.records_status import _apply_status_change, _assert_promotable
from app.core.audit import log_event
from app.core.stored_names import ACTION_VOLUME_PROMOTED, ACTION_VOLUME_TAKEN_BACK
from app.core.record_status import record_bulk_status_changes
from app.core.volume_stem import locked_volume_query
from app.api.volumes_access import allow_admin, allow_contributor, allow_read_only


# ==============================================================================
# Handover (NEH-260)
# ==============================================================================

def promote_volume(
    volume_id: int,
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency)
):
    """
    Hand a finished volume over for review: apply captured -> in_review to
    every record to send in it (app.core.to_send). Two kinds of captured
    record stay captured: the open missing ones (records.missing_side set
    and records.closed_reason not: a page or an opening never captured,
    contract 1.9 §10), until they are captured into or closed, and the ones
    with no current image and no missing side (NEH-463), until something is
    captured into them or they are deleted. A missing record the operator
    closed is promoted like any other. The answer carries `promoted` and
    `left_without_image`, how many records were left captured for having no
    image; a volume with nothing to send answers 200 with `promoted` 0.

    The act is per volume — an operator promotes a tomo when she has
    finished it — while the transition itself stays per record, which is what
    the exchange contract requires for v1. The volume is what travels in
    the URL because Tomo 7 holds 825 records and that is not a request body.

    All or nothing. A volume reads as handed over when none of its records
    is captured, so promoting some of them would leave it unsubmitted while
    reporting success; the records that cannot go are named instead and
    nothing changes. The exceptions are an open missing record, which is
    pending, not unfinished work to refuse over, and a record with no image,
    which holds nothing to hand over: the others go and they stay. The
    volume's manifest lists an open missing record as missing and leaves a
    record with no image out (app.core.capture_manifest).

    Submitted state is derived, never stored. Capture another folio into a
    promoted volume and it is no longer submitted, which is the right
    answer: there is work in it nobody has looked at.

    The first successful promotion of a full rescan opens the recapture turn
    for one new volume, as finishing a volume's recaptures does: it writes
    rescan_volume_completed in the handover's transaction
    (recapture_turn.award_rescan_turns). A volume already carrying that event
    writes none, so a take-back and a second promotion open no second turn.
    A refused or empty promotion writes nothing.

    Locks, in the order every path that takes the turn lock keeps: the
    records, then the volume's row (locked_volume_query, as the capture
    paths take it), then the turn. A retake holds its volume's row and then
    asks for the turn; a promotion holding the turn and then needing the row
    (its status-change rows reference the volume) would deadlock against it.
    The records locked are all the volume's, open missing ones included, in
    id order; the ones to promote are chosen from them. Every promotion
    takes the volume's row FOR UPDATE once, after the records and before any
    status change or the outbox: a full rescan
    through lock_rescan_volumes, before the turn, any other volume directly,
    with no turn lock. So promotion is records, volume, history, outbox, as
    take-back and the missing changes (contract 1.9 §10) are; the history
    rows' FOR KEY SHARE on the volume then never needs upgrading.
    """
    volume = db.query(Volume).filter(Volume.id == volume_id).first()
    if not volume:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")

    # Locked for the rest of the transaction, and in id order so this and the
    # bulk endpoint take overlapping rows the same way round. Without the lock
    # the pre-check below validates a snapshot: a reject arriving between the
    # check and the commit puts a rejected image back on a record this call
    # then hands over (NEH-260, reproduced).
    # Every record of the volume is locked, open missing ones included, and
    # the promotable ones are chosen from the locked rows: a close-missing
    # committed between a narrower lock and the volume's row would leave a
    # closed captured record out of this handover, and its manifest would
    # be refused (records_captured).
    locked = (
        db.query(Record)
        .filter(Record.volume_id == volume_id)
        .order_by(Record.id)
        .with_for_update(of=Record)
        .all()
    )
    # The images, which _apply_status_change checks, read after the locks
    # (records.read_after_lock).
    from app.api.records_status import read_after_lock
    read_after_lock(db, locked)
    from app.core.to_send import has_no_image, is_to_send
    records = [rec for rec in locked if is_to_send(rec)]
    left_without_image = sum(1 for rec in locked if has_no_image(rec))
    # A volume with a record waiting for a retake (rejected, or prepared for
    # retake with its rejected image still current; app.core.recapture_turn)
    # stays on the unit until its retakes are done, for every role: Fisqua
    # would hold a delivery with a rejected record anyway. Counted after the
    # locks, and before the idempotent return, so a volume whose only records
    # left are rejected is refused too. An open missing record is pending
    # but does not hold the volume back: it is left out of the records
    # above, stays captured, and is listed as missing in the manifest until
    # a dual capture writes both pages or the operator closes it.
    from app.core.recapture_turn import volume_retakes_pending
    pending = volume_retakes_pending(db, volume_id)
    if pending:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "recaptures_pending",
                "pending": pending,
                "message": f"The volume could not be sent to review: {pending} retakes left.",
            },
        )
    if not records:
        # Already handed over, or empty. Idempotent rather than an error: she
        # asked for a state that holds.
        return {"volume_id": volume_id, "promoted": 0, "left_without_image": left_without_image}

    # Check every record before changing any, so the refusal names the whole
    # problem and the volume is left exactly as it was.
    blocking: list[int] = []
    for rec in records:
        try:
            _assert_promotable(rec)
        except HTTPException:
            blocking.append(rec.id)
    if blocking:
        raise HTTPException(
            status_code=422,
            detail={
                "message": (
                    f"Cannot hand over: {len(blocking)} record(s) still carry a rejected "
                    f"image or have no image at all: {blocking}"
                ),
                "blocking_record_ids": blocking,
            },
        )

    # Records, then the volume's row, then the turn: the capture paths' order.
    # The row is taken before the status changes write their history rows.
    from app.core import volume_stem
    from app.core.recapture_turn import award_rescan_turns, lock_rescan_volumes
    rescans = lock_rescan_volumes(db, [volume_id])
    if not rescans:
        # Any other volume's row as well, once, so every promotion is records,
        # volume, history, outbox, as take-back and the missing changes are.
        volume_stem.locked_volume_query(db, volume_id).first()
    for rec in records:
        _apply_status_change(db, rec, "in_review", current_user)
    award_rescan_turns(db, rescans, current_user.username)
    # Queued in the handover's transaction, after the records' locks, so a
    # handover and its manifest are committed together or not at all
    # (app.core.fisqua_outbox). Queued whatever the configuration (NEH-320).
    from app.core.fisqua_outbox import enqueue_handover
    enqueue_handover(db, volume)
    db.commit()
    # After the commit, so the woken worker sees the queued manifest: the
    # volume is uploaded, verified and sent now rather than at the next
    # interval. A no-op when offsite upload is not configured.
    from app.core.image_upload_schedule import image_upload_scheduler
    image_upload_scheduler.wake()

    log_event(db, level="INFO", category="activity", action=ACTION_VOLUME_PROMOTED,
              actor=current_user.username, subject=volume.name,
              detail=f"{len(records)} records")
    return {"volume_id": volume_id, "promoted": len(records), "left_without_image": left_without_image}


def take_back_volume(
    volume_id: int,
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency)
):
    """
    Take a handover back: return the volume's in_review records to
    captured, so an operator who promoted a tomo too early can carry on with
    it.

    in_review -> captured is deliberately absent from STATUS_TRANSITIONS, so
    it is reachable neither per record nor through the bulk endpoint. What is
    being undone is the promotion of a whole volume; withdrawing one
    record from under a reviewer is not an act this API offers. That is why
    the status is set here rather than through _apply_status_change.

    Rejected and approved records are left where they are: a reviewer has
    ruled on them, and a ruling is not undone by taking the handover back.
    The accepted cost is that a reviewer working the queue can see items
    disappear from it; promoting again returns them.

    One statement, so the predicate and the write are evaluated together by
    the database. Selecting the in_review records and then assigning to each
    of them is not the same thing: an approval committed in between would be
    overwritten with 'captured', undoing a reviewer's ruling and handing the
    work back to the operator (reproduced). A volume can hold 825
    records, so that window is as long as the transaction.
    """
    volume = db.query(Volume).filter(Volume.id == volume_id).first()
    if not volume:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")

    # The rows are locked in id order first, and only then written. A bare
    # conditional UPDATE is atomic but visits rows in whatever order the planner
    # chooses, which can interleave with move-records — that locks by id — into a
    # deadlock. The predicate stays on the write, so a row approved between the
    # two statements is still not matched.
    locked_ids = [
        row.id
        for row in db.query(Record.id)
        .filter(Record.volume_id == volume_id, Record.status == "in_review")
        .order_by(Record.id)
        .with_for_update(of=Record)
        .all()
    ]
    taken_back = 0
    if locked_ids:
        # The volume's row, FOR UPDATE, after the records and before the
        # history rows (which take FOR KEY SHARE on it) and the outbox: record,
        # volume, history, outbox, the order of every path that hands a
        # volume over or takes it back (app.core.fisqua_outbox).
        locked_volume_query(db, volume_id).first()
        # RETURNING names the rows the predicate actually matched, so the
        # history rows below are written for those and no others.
        moved_ids = db.execute(
            update(Record)
            .where(Record.id.in_(locked_ids), Record.status == "in_review")
            .values(status="captured")
            .returning(Record.id)
            .execution_options(synchronize_session=False)
        ).scalars().all()
        record_bulk_status_changes(db, moved_ids, volume_id, "in_review", "captured", current_user.username)
        taken_back = len(moved_ids)
    if taken_back:
        # The handover is undone, so its manifest, if not yet sent, is not to be.
        from app.core.fisqua_outbox import withdraw_unsent
        withdraw_unsent(db, volume_id)
    db.commit()
    if not taken_back:
        return {"volume_id": volume_id, "taken_back": 0}

    log_event(db, level="INFO", category="activity", action=ACTION_VOLUME_TAKEN_BACK,
              actor=current_user.username, subject=volume.name,
              detail=f"{taken_back} records")
    return {"volume_id": volume_id, "taken_back": taken_back}


def plan_exchange_pages(
    volume_id: int,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency)
):
    """What exchanging the volume's pages would change now, and the refusal it would meet (app.core.page_exchange).

    `records`, `images` and `colour_card_shots` are counted without locks;
    `refusal` is {code, message} or null. The exchange decides again.
    """
    from app.core import page_exchange

    if db.get(Volume, volume_id) is None:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    return {"volume_id": volume_id, **page_exchange.counts(db, volume_id),
            "refusal": page_exchange.current_refusal(db, volume_id)}


def exchange_pages(
    volume_id: int,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency)
):
    """Exchange the page roles, left and right, of every record of the volume (app.core.page_exchange).

    For a volume captured with the cameras assigned to the wrong pages. Only
    an administrator. 409 with {code, message} when refused: `volume_in_review`
    first of all. The result gives the counts and whether the volume's
    manifest was annotated (`manifest_annotated`, `manifest_error`).
    """
    from app.core import page_exchange

    return page_exchange.exchange_pages(db, volume_id, current_user.username)


def list_volume_status_changes(
    volume_id: int,
    current_user: User = Depends(allow_read_only),
    db: Session = Depends(get_db_dependency)
):
    """
    The status history of the records in a volume, newest first.

    One row per change, so an approval that was undone shows as two rows.
    Records that existed before the history table was added have no rows for
    their earlier changes. A record moved to another volume takes its
    history with it: rows are looked up through the record's current
    volume. A deleted record's rows stay, with record_id null, listed
    under the volume the record was in when each change was made.
    """
    volume = db.query(Volume).filter(Volume.id == volume_id).first()
    if not volume:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")

    return (
        db.query(RecordStatusChange)
        .outerjoin(Record, RecordStatusChange.record_id == Record.id)
        .filter(or_(
            Record.volume_id == volume_id,
            and_(RecordStatusChange.record_id.is_(None),
                 RecordStatusChange.volume_id == volume_id),
        ))
        .order_by(RecordStatusChange.changed_at.desc(), RecordStatusChange.id.desc())
        .all()
    )
