"""Exchanging the page roles of a whole volume, for a volume captured with the cameras assigned to the wrong pages.

A role names a page: `left` is the even (verso) page of a pair, `right` the
odd (recto) page. When the cameras were assigned the wrong way round, every
pair of the volume was stored with its two roles exchanged. An administrator
corrects the volume with one request (POST /volumes/{id}/exchange-pages),
and Captua exchanges `left` and `right`, in one transaction, in:

* `record_images.role`, for every image of every record of the volume:
  both images of a pair, a lone image, and the superseded versions kept
  after a retake. `single` and any other role are left as they are;
* `records.missing_side` (`both` is left);
* `record_rejections.side`, the image of a pair Fisqua rejected (`both` and
  null are left);
* `records.focal_length_warnings`: a `pair` warning's `left` and `right`
  values, and a `volume` or `sharpness` warning's `role`; a `page_edge`
  warning is dropped, since the edges it was measured on are not the other
  page's, and a record left with no warning loses its flag and its notice;
* the colour card shots of the volume's dual sets (`colour_card_shots.role`)
  and the roles in those sets' `cameras` list, which were read from the
  same camera assignment.

Nothing else holds a role that needs it. File names carry the camera
(`_c<camera index>`), not the page, so no file is renamed and no offsite key
changes; camera settings and EXIF rows belong to their image; thumbnails have
uuid names; the Fisqua manifest, the export and the focal length start
values are built from the rows. The cameras' stored assignment is not
changed: the administrator checks it in the camera set-up, and the result
says so. Manifests already stored on outbox rows are the record of what was
sent and are not changed.

**Refusals.** A volume with a published delivery is refused first with
`volume_published` (app.core.published_records). A volume with a record in review, or with an outbox row that
can still be sent (LIVE_OUTBOX_STATES), is refused with `volume_in_review`:
the volume is withdrawn from review first (POST
/volumes/{id}/take-back), and handed over again afterwards in the normal
way, with the corrected roles. Fisqua is told nothing about the exchange. A
volume is also refused while camera work is running on the unit
(`capture_running`), while space is being freed on it or its files restored
(`offsite_job_running`), while an adoption of captures is running or
unfinished (`adoption_running`, `adoption_unfinished`), and while an export,
an offsite upload or a USB copy holds it (`volume_held`).

**Locks.** The volume is held for file changes
(export_jobs.hold_for_file_changes) for the whole request. Its records are
locked FOR UPDATE in id order and then its row
(app.core.record_sequence.lock_volume_records), as renumbering does; a
capture holds the volume's row through the shot, so one that is running
finishes before the exchange reads the records. The checks that depend on
the rows are made again under the locks.

**The manifest.** The volume's `metadata/manifest.jsonl` is append-only and
is never rewritten (capture.manifestHandler). Its capture records keep the
roles written at capture time. After the commit, still under the hold, one
`role_exchange` line is appended to it
(capture.manifestHandler.append_role_exchange_record): when, by whom, the
counts, and the ids of the images and colour card shots whose roles changed.
No reader takes its roles from that line: the export bag, the startup
repair, the rebuild and adoption skip it as a non-capture record, and the
fixity index reads digests by path. The rows are the authority for roles.

**The activity log.** The exchange writes its activity-log entry
(`pages_exchanged`) in its own transaction, with `manifest_line=pending`.
After the append the entry is updated to `manifest_line=written`, or to
`manifest_line=not_written` with the reason and level WARN; the exchange
still succeeds, and the result says the manifest could not be annotated and
why. A volume without a file name stem has no manifest of its own, and its
entry says `manifest_line=not_written (no file name stem)`.

The one state that is not repaired: the process stops between the commit and
the append. The roles are then exchanged and the manifest has no line for
it, and the entry keeps `manifest_line=pending`. An entry still pending
after the request has ended shows that case.

A second exchange of the same volume exchanges the roles again, which
restores them; it is recorded as another exchange.

Version: 0.5.0
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import case, update
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

ACTION = "pages_exchanged"

# The outbox states of a manifest that can still be sent (or is being sent):
# app.core.fisqua_outbox.UNSENT and `sending`. Delivered, refused, superseded
# and withdrawn rows are history.
LIVE_OUTBOX_STATES = ("waiting_for_upload", "ready", "failed", "sending")

OTHER = {"left": "right", "right": "left"}

IN_REVIEW = "volume_in_review"
IN_REVIEW_MESSAGE = ("This volume is in review. Withdraw it from review first, then exchange its pages "
                     "and send it again.")
CAPTURE_RUNNING = "capture_running"
CAPTURE_RUNNING_MESSAGE = "The cameras are in use. Try again after the capture."
OFFSITE_JOB_RUNNING = "offsite_job_running"
OFFSITE_JOB_RUNNING_MESSAGE = "Captua is freeing space on this volume or restoring its files. Try again after that."
ADOPTION_RUNNING = "adoption_running"
ADOPTION_RUNNING_MESSAGE = "Captua is adopting captures now. Try again after that."
VOLUME_HELD = "volume_held"
VOLUME_CHANGED = "volume_changed"
VOLUME_CHANGED_MESSAGE = "Records were being added to the volume while its pages were being exchanged. Try again."

NO_STEM_REASON = "no file name stem"


def refusal(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _swap(column):
    """`column` with left and right exchanged and any other value kept, as one SQL expression."""
    return case((column == "left", "right"), (column == "right", "left"), else_=column)


def _exchanged_warnings(warnings):
    """records.focal_length_warnings with its roles exchanged (app.core.focal_length, app.core.sharpness, app.core.page_edges); other entries kept."""
    from app.core.page_edges import PAGE_EDGE

    if not isinstance(warnings, list):
        return warnings
    out = []
    for w in warnings:
        if isinstance(w, dict) and w.get("kind") == "pair":
            w = {**w, "left": w.get("right"), "right": w.get("left")}
        elif isinstance(w, dict) and w.get("kind") in ("volume", "sharpness") and w.get("role") in OTHER:
            w = {**w, "role": OTHER[w["role"]]}
        elif isinstance(w, dict) and w.get("kind") == PAGE_EDGE and w.get("role") in OTHER:
            continue
        out.append(w)
    return out


def _record_ids(db: Session, volume_id: int) -> List[int]:
    from app.models.record import Record

    return [rid for (rid,) in db.query(Record.id).filter(Record.volume_id == volume_id)]


def _dual_shots(db: Session, volume_id: int):
    from app.models.colour_card import ColourCardSet, ColourCardShot

    return (db.query(ColourCardShot).join(ColourCardSet, ColourCardShot.set_id == ColourCardSet.id)
            .filter(ColourCardSet.volume_id == volume_id, ColourCardSet.capture_mode == "dual",
                    ColourCardShot.role.in_(tuple(OTHER)))
            .order_by(ColourCardShot.id).all())


def counts(db: Session, volume_id: int) -> Dict[str, int]:
    """What an exchange of the volume would change now: records, images and colour card shots."""
    from app.models.record import Record, RecordImage

    ids = _record_ids(db, volume_id)
    if not ids:
        return {"records": 0, "images": 0, "colour_card_shots": len(_dual_shots(db, volume_id))}
    image_rows = (db.query(RecordImage.record_id)
                  .filter(RecordImage.record_id.in_(ids), RecordImage.role.in_(tuple(OTHER))).all())
    missing = {rid for (rid,) in db.query(Record.id).filter(Record.id.in_(ids),
                                                             Record.missing_side.in_(tuple(OTHER)))}
    return {
        "records": len({rid for (rid,) in image_rows} | missing),
        "images": len(image_rows),
        "colour_card_shots": len(_dual_shots(db, volume_id)),
    }


def volume_in_review(db: Session, volume_id: int) -> bool:
    """Whether a record of the volume is in review or the volume has a manifest that can still be sent."""
    from app.models.fisqua import FisquaOutbox
    from app.models.record import Record

    if db.query(Record.id).filter(Record.volume_id == volume_id,
                                  Record.status == "in_review").first() is not None:
        return True
    return db.query(FisquaOutbox.id).filter(FisquaOutbox.volume_id == volume_id,
                                            FisquaOutbox.state.in_(LIVE_OUTBOX_STATES)).first() is not None


def _offsite_job_running(volume_id: int) -> bool:
    from app.core.offsite_free_jobs import offsite_jobs

    return any(j["volume_id"] == volume_id
               for action in ("free", "restore") for j in offsite_jobs.active(action))


def _adoption_running(volume_id: int) -> bool:
    from app.core import adopt_journal

    running = adopt_journal.running()
    if running is None:
        return False
    named = {running.get("source_id"), running.get("target_id")}
    # A recovery or repair publishes no volume: it may touch any.
    return volume_id in named or named == {None}


def current_refusal(db: Session, volume_id: int) -> Optional[dict]:
    """The refusal an exchange of the volume would meet now, as {code, message}, or None; takes no lock."""
    from app.core import adopt_journal, unit_activity
    from app.core.export_jobs import EXPORT_RUNNING_MESSAGE, export_jobs
    from app.core import published_records

    # A volume with a published delivery, before every other refusal: Fisqua
    # refuses a handover in which a published record's page roles changed.
    if published_records.volume_has_published_delivery(db, volume_id):
        return {"code": published_records.PUBLISHED_EXCHANGE_CODE,
                "message": published_records.PUBLISHED_EXCHANGE_MESSAGE}
    if volume_in_review(db, volume_id):
        return {"code": IN_REVIEW, "message": IN_REVIEW_MESSAGE}
    if unit_activity.in_progress(unit_activity.CAMERA):
        return {"code": CAPTURE_RUNNING, "message": CAPTURE_RUNNING_MESSAGE}
    if _offsite_job_running(volume_id):
        return {"code": OFFSITE_JOB_RUNNING, "message": OFFSITE_JOB_RUNNING_MESSAGE}
    if _adoption_running(volume_id):
        return {"code": ADOPTION_RUNNING, "message": ADOPTION_RUNNING_MESSAGE}
    if adopt_journal.journal_names_volume(volume_id):
        return {"code": "adoption_unfinished", "message": adopt_journal.unfinished_message()}
    held = export_jobs.file_changes_refusal([volume_id], EXPORT_RUNNING_MESSAGE)
    if held is not None:
        return {"code": VOLUME_HELD, "message": held}
    return None


def _refuse_now(db: Session, volume_id: int) -> None:
    found = current_refusal(db, volume_id)
    if found is not None:
        db.rollback()
        raise refusal(409, found["code"], found["message"])


def _manifest_root(db: Session, volume):
    """The directory whose metadata/manifest.jsonl is the volume's, or None for a volume without a stem."""
    from capture.project_manager import projects_root, volume_root

    if not volume.filename_stem:
        return None
    return volume_root(volume.filename_stem, projects_root())


def exchange_pages(db: Session, volume_id: int, actor: Optional[str]) -> dict:
    """Exchange left and right throughout the volume (module header); the result, with the counts.

    Raises HTTPException: 404 for no such volume, 409 with {code, message}
    for a refusal. Commits.
    """
    from app.core.export_jobs import export_jobs
    from app.models.volume import Volume

    volume = db.get(Volume, volume_id)
    if volume is None:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    _refuse_now(db, volume_id)
    hold = export_jobs.hold_for_file_changes([volume_id])
    try:
        hold.__enter__()
    except HTTPException as exc:
        db.rollback()
        raise refusal(409, VOLUME_HELD, str(exc.detail))
    try:
        return _exchange_held(db, volume_id, actor)
    finally:
        hold.__exit__(None, None, None)


def _exchange_records(db: Session, ids: List[int]):
    """Exchange the roles of the records' images, their missing sides, rejections and focal length warnings.

    Returns (the ids of the images changed, sorted; the set of the records changed).
    """
    from app.models.record import Record, RecordImage, RecordRejection

    changed_records = set()
    image_ids = sorted(db.execute(
        update(RecordImage)
        .where(RecordImage.record_id.in_(ids), RecordImage.role.in_(tuple(OTHER)))
        .values(role=_swap(RecordImage.role))
        .returning(RecordImage.id)
        .execution_options(synchronize_session=False)
    ).scalars().all())
    if image_ids:
        changed_records |= {rid for (rid,) in db.query(RecordImage.record_id)
                            .filter(RecordImage.id.in_(image_ids))}
    changed_records |= set(db.execute(
        update(Record)
        .where(Record.id.in_(ids), Record.missing_side.in_(tuple(OTHER)))
        .values(missing_side=_swap(Record.missing_side))
        .returning(Record.id)
        .execution_options(synchronize_session=False)
    ).scalars().all())
    db.execute(
        update(RecordRejection)
        .where(RecordRejection.record_id.in_(ids), RecordRejection.side.in_(tuple(OTHER)))
        .values(side=_swap(RecordRejection.side))
        .execution_options(synchronize_session=False)
    )
    db.expire_all()
    for rec in db.query(Record).filter(Record.id.in_(ids), Record.focal_length_warnings.isnot(None)):
        exchanged = _exchanged_warnings(rec.focal_length_warnings)
        if exchanged != rec.focal_length_warnings:
            rec.focal_length_warnings = exchanged or None
            if not exchanged:
                rec.focal_length_notice_at = None
                rec.focal_length_dismissed_at = None
                rec.focal_length_dismissed_by = None
    return image_ids, changed_records


def _exchange_colour_cards(db: Session, volume_id: int) -> List[int]:
    """Exchange the roles of the volume's dual colour card shots and of its dual sets' cameras; the shots' ids."""
    shots = _dual_shots(db, volume_id)
    shot_ids = [s.id for s in shots]
    for shot in shots:
        shot.role = OTHER[shot.role]
    for card_set in _dual_sets(db, volume_id):
        cameras = card_set.cameras
        if isinstance(cameras, list):
            card_set.cameras = [{**c, "role": OTHER[c["role"]]}
                                if isinstance(c, dict) and c.get("role") in OTHER else c for c in cameras]
    return shot_ids


def _exchange_held(db: Session, volume_id: int, actor: Optional[str]) -> dict:
    from app.core.adopt_journal import refuse_if_journaled
    from app.core.record_sequence import VolumeChangedError, lock_volume_records
    from app.models.system_log import SystemLog

    try:
        volume, records = lock_volume_records(db, volume_id)
    except VolumeChangedError:
        db.rollback()
        raise refusal(409, VOLUME_CHANGED, VOLUME_CHANGED_MESSAGE)
    if volume is None:
        db.rollback()
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    # Again under the locks: a handover, a free or an adoption that began
    # while this request waited for them is seen now.
    try:
        refuse_if_journaled([volume_id])
    except HTTPException:
        db.rollback()
        raise
    _refuse_now(db, volume_id)

    ids = sorted(r.id for r in records)
    image_ids: List[int] = []
    changed_records = set()
    if ids:
        image_ids, changed_records = _exchange_records(db, ids)

    shot_ids = _exchange_colour_cards(db, volume_id)

    volume_name = volume.name
    stem = volume.filename_stem
    result = {
        "volume_id": volume_id,
        "records": len(changed_records),
        "images": len(image_ids),
        "colour_card_shots": len(shot_ids),
    }
    entry = SystemLog(level="INFO", category="activity", action=ACTION, actor=(actor or None) and actor[:150],
                      subject=(volume_name or "")[:300] or None, detail=_detail(result, "pending"))
    db.add(entry)
    exchanged_at = _now()
    db.commit()
    entry_id = entry.id

    annotated, reason = _annotate_manifest(db, volume, stem, actor, exchanged_at, result, image_ids, shot_ids)
    _finish_entry(db, entry_id, result, annotated, reason)
    logger.info(f"Exchanged the pages of volume {volume_id}: {result}, manifest line "
                f"{'written' if annotated else 'not written (' + str(reason) + ')'}")
    return {**result, "manifest_annotated": annotated, "manifest_error": reason}


def _dual_sets(db: Session, volume_id: int):
    from app.models.colour_card import ColourCardSet

    return (db.query(ColourCardSet).filter(ColourCardSet.volume_id == volume_id,
                                           ColourCardSet.capture_mode == "dual")
            .order_by(ColourCardSet.id).all())


def _detail(result: dict, manifest: str) -> str:
    return (f"records={result['records']} images={result['images']} "
            f"colour_card_shots={result['colour_card_shots']} manifest_line={manifest}")


def _annotate_manifest(db: Session, volume, stem: Optional[str], actor: Optional[str], exchanged_at: datetime,
                       result: dict, image_ids: List[int], shot_ids: List[int]):
    """Append the role_exchange line to the volume's manifest: (True, None), or (False, the reason)."""
    from capture.manifestHandler import append_role_exchange_record

    if not stem:
        return False, NO_STEM_REASON
    try:
        root = _manifest_root(db, volume)
        append_role_exchange_record(root, {
            "exchanged_at": exchanged_at.replace(tzinfo=timezone.utc).isoformat(),
            "exchanged_by": actor,
            "records": result["records"],
            "images": result["images"],
            "image_ids": image_ids,
            "colour_card_shots": result["colour_card_shots"],
            "colour_card_shot_ids": shot_ids,
        })
    except Exception as exc:  # noqa: BLE001 - the exchange is committed; the failure is reported, not raised
        logger.error(f"Pages of volume {volume.id} exchanged, but its manifest could not be annotated: {exc!r}")
        return False, str(exc)[:300] or exc.__class__.__name__
    return True, None


def _finish_entry(db: Session, entry_id: int, result: dict, annotated: bool, reason: Optional[str]) -> None:
    from app.models.system_log import SystemLog

    try:
        entry = db.get(SystemLog, entry_id)
        if entry is None:
            return
        if annotated:
            entry.detail = _detail(result, "written")
        else:
            entry.level = "WARN"
            entry.detail = _detail(result, f"not_written ({reason})")[:500]
        db.commit()
    except Exception:  # noqa: BLE001 - an entry left pending says so
        logger.exception(f"The activity-log entry {entry_id} of a page exchange could not be completed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
