"""The /volumes routes for the BagIt export and the copy to a USB drive.

POST /{volume_id}/export, GET /{volume_id}/export/status/{job_id},
POST /{volume_id}/usb-copy, GET /{volume_id}/usb-copy/status/{job_id} and
GET /{volume_id}/export/download.

The handlers are registered on the router in app.api.volumes, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_volumes_order_count_export_detail.py tests/unit/test_testing_space_usb.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.api.deps import get_db_dependency
from app.models.volume import Volume
from app.models.record import Record
from app.models.user import User
from app.core.audit import log_event
from app.core.config import settings
from app.core.export_jobs import ExportAdoptionUnfinished, ExportBlockedError, export_jobs
from app.core.export_service import export_zips, exported_records, run_export, workflow_blockers
from app.api.volumes_access import allow_admin, allow_read_only


# ==============================================================================
# BagIt export
# ==============================================================================

def export_volume_bagit(
    volume_id: int,
    current_user: User = Depends(allow_read_only),
    db: Session = Depends(get_db_dependency)
):
    """
    Start a background BagIt export of this volume and return a job to poll.

    Requires all records to be approved, except those Fisqua excluded, which
    are skipped (app.core.export_service.exported_records). The heavy work (integrity verification and
    streaming the zip straight into the exports dir, with no staging copy) runs in a
    background job, so proxied clients never hit nginx's read timeout; poll
    GET /{volume_id}/export/status/{job_id} for progress.
    """
    volume = db.query(Volume).filter(Volume.id == volume_id).first()
    if not volume:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    # Not a volume an unfinished adoption names (app.core.adopt_journal).
    from app.core.adopt_journal import refuse_if_journaled
    refuse_if_journaled([volume_id])

    records = (
        db.query(Record)
        .filter(Record.volume_id == volume_id)
        .order_by(Record.sequence.nulls_last(), Record.id)
        .all()
    )
    # Handover first, approval second — two different things to tell her. A
    # volume she has not promoted is work in progress, not work that failed
    # review (NEH-260). The predicate lives in export_service beside the worker
    # that re-checks it, so the two cannot drift apart. It is given every
    # record, and leaves out excluded ones and closed placeholders itself.
    blocker = workflow_blockers(records)
    if blocker:
        message, blocking_ids = blocker
        raise HTTPException(
            status_code=422,
            detail={"message": message, "blocking_record_ids": blocking_ids},
        )
    records = exported_records(records)

    image_less = [r.id for r in records if not any(i.is_current for i in r.images)]
    if image_less:
        raise HTTPException(
            status_code=422,
            detail={
                "message": f"Cannot export: {len(image_less)} record(s) have no image: {image_less}",
                "blocking_record_ids": image_less,
            },
        )

    # A master freed from the card is in the bucket, not here, and a bag is
    # built from the card. 409: the volume's state, which a restore changes.
    # `restorable` says whether a restore can bring them back to this unit (restore_available).
    from app.core.offsite_free import FREED_EXPORT_MESSAGE, restore_available
    freed = [i.id for r in records for i in r.images if i.is_current and i.master_freed_at is not None]
    if freed:
        raise HTTPException(
            status_code=409,
            detail={"message": FREED_EXPORT_MESSAGE.format(n=len(freed)), "freed_image_ids": freed,
                    "restorable": restore_available()},
        )

    # One export per volume at a time: a retry returns the running job instead of
    # stacking a second export that doubles disk pressure. Integrity checks and the
    # zip build happen in the job, surfaced via the status endpoint.
    try:
        job = export_jobs.start(volume_id, lambda j: run_export(j, volume_id))
    except ExportAdoptionUnfinished as e:
        raise HTTPException(status_code=409, detail={"code": "adoption_unfinished", "message": str(e)})
    except ExportBlockedError as e:
        raise HTTPException(status_code=409, detail=str(e))
    log_event(db, level="INFO", category="activity", action="export_started",
              actor=current_user.username, subject=volume.name)
    return {
        "job_id": job.id,
        "state": job.state,
        "status_url": f"/volumes/{volume_id}/export/status/{job.id}",
    }


def export_status(
    volume_id: int,
    job_id: str,
    current_user: User = Depends(allow_read_only),
    db: Session = Depends(get_db_dependency),
):
    """Poll the state and progress of a background export job."""
    job = export_jobs.get(job_id)
    if not job or job.volume_id != volume_id:
        raise HTTPException(status_code=404, detail="Export job not found")
    body = job.to_dict()
    if job.state == "done" and job.zip_filename:
        body["download_url"] = f"/volumes/{volume_id}/export/download"
    return body


class UsbCopyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device: str


def start_usb_copy(
    volume_id: int,
    body: UsbCopyRequest,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Copy a testing volume's pictures to a USB drive, in the background; {job_id}. Admin and the testing account.

    `device` is a name as GET /system/testing/usb lists it. The volume must
    be a testing volume: the testing account naming a real volume is
    answered 404 `not_found` (app.api.space), an administrator 409
    `usb_real_volume`. 409 `usb_copy_busy` while another copy runs on the
    unit; 422 `usb_not_eligible` for a device not in the list; 409
    `testing_volume_busy` while a request moves, renames or deletes the
    volume's files; 404 `not_found` for a volume a purge is removing. The
    copy itself (app.core.usb_copy) reports its result in the status.
    """
    from app.core import testing_space, usb_copy, usb_copy_registry

    volume = db.query(Volume).filter(Volume.id == volume_id).first()
    if volume is None:
        raise HTTPException(status_code=404, detail=testing_space.not_found_detail())
    try:
        job = usb_copy_registry.usb_copies.start(db, volume, body.device, current_user.username)
    except usb_copy.UsbRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail())
    return {"job_id": job.id}


def usb_copy_status(
    volume_id: int,
    job_id: str,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """A USB copy's state and progress. Admin and the testing account; 404 unless the job is this volume's.

    {job_id, volume_id, state (queued, running, done, failed), done,
    total (files), bytes_done, bytes_total, error (a code or null),
    message, folder (the new folder's name on the drive,
    `<stem>_<YYYYMMDD-HHMMSS>` in UTC), drive, skipped {not_regular,
    outside, missing}, unmounted (the copy unmounted the drive it
    mounted)}. The registry keeps the 20 most recent finished copies; an
    older one is 404.
    """
    from app.core import usb_copy_registry

    job = usb_copy_registry.usb_copies.get(job_id)
    if job is None or job.volume_id != volume_id:
        raise HTTPException(status_code=404, detail="USB copy not found")
    return job.to_dict()


def download_volume_export(
    volume_id: int,
    current_user: User = Depends(allow_read_only),
    db: Session = Depends(get_db_dependency)
):
    """Download the most recent BagIt export zip for a volume."""
    from pathlib import Path as _Path

    volume = db.query(Volume).filter(Volume.id == volume_id).first()
    if not volume:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")

    # Under either prefix: a zip written by 0.4.x is named collection_<id>_*.
    matches = export_zips(settings.exports_dir, volume_id)
    if not matches:
        raise HTTPException(status_code=404, detail="No export found. Run POST /export first.")

    latest = matches[0]
    return FileResponse(
        path=latest,
        filename=latest.name,
        media_type="application/zip"
    )
