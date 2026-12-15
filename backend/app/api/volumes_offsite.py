"""The /volumes routes that keep a volume on the unit, adopt captures into a volume, and free or restore it.

POST /{volume_id}/release-from-unit and /keep-on-unit (NEH-320); GET and
POST /{source_id}/adopt-into/{target_id} (NEH-387); and GET and POST
/{volume_id}/offsite/free, POST /{volume_id}/offsite/restore and
GET /{volume_id}/offsite/jobs/{job_id} (app.core.offsite_free).

The handlers are registered on the router in app.api.volumes, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_kept_on_unit.py tests/unit/test_adopt_apply_routes.py
tests/unit/test_offsite_free_routes.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from typing import Optional
from sqlalchemy.orm import Session

from app.api.deps import get_db_dependency
from app.models.user import User
from app.schemas.volume import AdoptRequest
from app.api.volumes_access import allow_admin, allow_contributor
from app.api.volumes_create import _check_codes_with_fisqua
from app.api.volumes_read import _offsite_state


# ==============================================================================
# Keeping a volume on the unit, and releasing it (NEH-320, app.core.kept_volumes)
# ==============================================================================

def release_volume_from_unit(
    volume_id: int,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Release a volume Captua keeps on the unit, and every kept volume inside it, in any mode; admin only.

    Returns the volume's offsite state. From then on their images are
    copied offsite and, in fisqua mode, their manifests sent like any other
    volume's. Logged as one `volume_released_from_unit` entry for the
    volume, naming how many were released with it. A volume not kept is a
    409 (`not_kept_on_unit`); one whose parent volume is kept is a 409
    (`kept_parent`), since a volume inside a kept volume is kept; volumes
    inside it that changed during the request are a 409
    (`kept_volumes_changed`). In fisqua mode the stem and external_id of
    each volume it releases are first checked with Fisqua (contract 1.8, as
    POST /volumes/), and any refusal answers Fisqua's status and detail
    with every volume still kept; offline and backup mode make no call.
    Locks and their order: kept_volumes.release.
    """
    from app.core import kept_volumes, unit_mode

    def fisqua_check(stem, external_id):
        _check_codes_with_fisqua(db, [stem, external_id])

    def check_for(mode):
        return fisqua_check if mode == unit_mode.FISQUA else None

    # The mode read here decides the check; release() reads it again under the
    # settings row's lock and starts again with the right check if it changed.
    observed = unit_mode.mode(db)
    try:
        volume = kept_volumes.release(db, volume_id, current_user.username,
                                          mode=observed, check_for=check_for)
    except kept_volumes.KeepRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail())
    if volume is None:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    return _offsite_state(db, volume)


def keep_volume_on_unit(
    volume_id: int,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Keep an existing volume on the unit, and every volume inside it, in any mode; admin only.

    Returns the volume's offsite state. Captua then copies none of their
    images offsite and sends none of their manifests; their unsent outbox
    rows wait. Logged as one `volume_kept_on_unit` entry for the volume,
    naming how many were kept with it. Refused as a whole with a 409 when
    the volume is already kept (`already_kept_on_unit`), when anything of
    it or of any volume inside it has left the unit (`already_left_unit`):
    a file uploaded or verified offsite, or a manifest sent or being sent;
    and when the volumes inside it changed during the request
    (`kept_volumes_changed`). Locks and their order: kept_volumes.keep.
    """
    from app.core import kept_volumes

    try:
        volume = kept_volumes.keep(db, volume_id, current_user.username)
    except kept_volumes.KeepRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail())
    if volume is None:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    return _offsite_state(db, volume)


# ==============================================================================
# Adopting a hand-made volume's captures into the volume Fisqua assigned (NEH-387)
# ==============================================================================
#
# GET is the dry run (the plan; it changes nothing and calls no bucket);
# POST applies it, synchronously: the renames are on one card, and the
# bucket is only listed, never written, so it ends within a request.

def _rename_body(r) -> dict:
    def text(path):
        return str(path) if path is not None else None

    return {
        "image_id": r.image_id, "record_id": r.record_id, "is_current": r.is_current, "number": r.number,
        "old_name": r.old_name, "new_name": r.new_name, "old_path": str(r.old_path), "new_path": str(r.new_path),
        "old_preview_path": text(r.old_preview_path), "new_preview_path": text(r.new_preview_path),
        "old_raw_buffer_path": text(r.old_raw_buffer_path), "new_raw_buffer_path": text(r.new_raw_buffer_path),
        "old_thumbnail_path": text(r.old_thumbnail_path), "new_thumbnail_path": text(r.new_thumbnail_path),
        "old_pair_id": r.old_pair_id, "new_pair_id": r.new_pair_id, "capture_id": r.capture_id,
        "old_keys": dict(r.old_keys), "new_keys": dict(r.new_keys),
    }


def _shot_rename_body(r) -> dict:
    def text(path):
        return str(path) if path is not None else None

    return {
        "shot_id": r.shot_id, "set_id": r.set_id, "camera_index": r.camera_index,
        "old_name": r.old_name, "new_name": r.new_name, "old_path": str(r.old_path), "new_path": str(r.new_path),
        "old_preview_path": text(r.old_preview_path), "new_preview_path": text(r.new_preview_path),
        "old_raw_buffer_path": text(r.old_raw_buffer_path), "new_raw_buffer_path": text(r.new_raw_buffer_path),
        "old_keys": dict(r.old_keys), "new_keys": dict(r.new_keys),
    }


def plan_adopt_into(
    source_id: int,
    target_id: int,
    limit: int = Query(50, ge=1, le=1000, description="How many renames to list"),
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Dry run of adopting the source volume's captures into the target; admin only.

    The plan (app.core.adopt_captures.plan_adopt_captures): every refusal
    with its details, the counts, the first `limit` renames and whether
    more were left out, the colour card sets that move and every shot's
    renames, the entries no source image or shot owns, the missing
    thumbnails and both projects. A volume that does not exist is a
    refusal in the plan, not a 404. Changes nothing.
    """
    from app.core.adopt_captures import plan_adopt_captures

    plan = plan_adopt_captures(db, source_id, target_id)
    db.rollback()  # no transaction stays open from the reads
    return {
        "source_id": plan.source_id, "target_id": plan.target_id, "may_adopt": plan.may_adopt,
        "refusals": plan.refusals, "details": jsonable_encoder(plan.details),
        "source_stem": plan.source_stem, "target_stem": plan.target_stem,
        "source_project_id": plan.source_project_id, "target_project_id": plan.target_project_id,
        "project_changes": plan.project_changes, "records": plan.records,
        "images_current": plan.images_current, "images_superseded": plan.images_superseded,
        "bytes": plan.bytes, "counter_before": plan.counter_before, "counter_after": plan.counter_after,
        "renames_count": len(plan.renames), "renames_truncated": len(plan.renames) > limit,
        "renames": [_rename_body(r) for r in plan.renames[:limit]],
        "uncovered": plan.uncovered, "thumbnails_missing": plan.thumbnails_missing,
        "capture_lines": plan.capture_lines, "unaccounted_capture_lines": plan.unaccounted_capture_lines,
        "colour_card_set_ids": plan.card_set_ids, "shot_bytes": plan.shot_bytes,
        "shot_renames": [_shot_rename_body(r) for r in plan.shot_renames],
    }


def adopt_into(
    source_id: int,
    target_id: int,
    body: Optional[AdoptRequest] = None,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Adopt the source volume's captures into the target (app.core.adopt_apply); admin only.

    Returns what it did. 409 with `codes` and `details` when the plan
    refuses, when the bucket holds objects under the target's stem, when an
    offsite row of the source is not verified, and when an export of either
    volume is queued or running or its files are being read for upload or
    for a USB copy (`volume_held`); 404 `not_found` for a testing volume
    (app.core.space_routes); 503 when the bucket cannot be listed; 500 when it
    stopped after it began to rename, with `restored` saying whether every
    file is back where it was.

    With `client_request_id` (app.core.adoption_requests): a repeat of an id
    whose request ended answers that request's status and body again, and
    one recorded for other volumes 409 `client_request_id_in_use`; an id a
    lookup closed is refused with 409 `adoption_abandoned` and never adopts;
    409
    `adoption_in_progress` with `request_id` while it runs, and 409
    `adoption_interrupted` with its `state` when it never answered. GET
    /system/adoption/requests/{id} answers its outcome.
    """
    from app.core import adoption_requests
    from app.core.adopt_apply import AdoptFailed, AdoptRefused, adopt_captures

    request_id = body.client_request_id if body is not None else None
    if request_id is not None:
        replay = adoption_requests.stored(db, request_id, source_id, target_id)
        if replay is not None:
            return _replayed(replay)
    try:
        return adopt_captures(db, source_id, target_id, actor=current_user.username, request_id=request_id)
    except adoption_requests.AlreadyRecorded:
        replay = adoption_requests.stored(db, request_id, source_id, target_id)
        if replay is None:  # the row cannot go away: nothing removes one
            raise
        return _replayed(replay)
    except AdoptRefused as exc:
        raise HTTPException(status_code=exc.status_code, detail=jsonable_encoder(exc.as_detail()))
    except AdoptFailed as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.as_detail())


def _replayed(replay: dict):
    """The recorded answer of an adoption request: its body for a 200, the same HTTPException otherwise."""
    if replay["status"] == 200:
        return replay["body"]
    raise HTTPException(status_code=replay["status"], detail=replay["body"])


# ==============================================================================
# Freeing a received volume from the card, and restoring it (app.core.offsite_free)
# ==============================================================================
#
# Under /{id}/offsite, beside the received indicator they depend on. The dry
# run, the free and a free job's status are the admin's and the operator's;
# restore and a restore job's status are the admin's. GET of
# /offsite/free is the dry run (it lists the bucket and changes nothing);
# POST runs the free. Both POSTs answer 202 with a job to poll, as the export
# does, because hashing a volume's masters outlasts the proxy's read timeout;
# what can be refused at once is refused before the job starts, with 409.

def _offsite_refused(exc) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.as_detail(),
                         headers=getattr(exc, "headers", None))


def plan_free_volume(
    volume_id: int,
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency),
):
    """Dry run: which masters and previews freeing would remove, their count and bytes, and what it would refuse and why."""
    from app.core.offsite_free import FreeRefused, plan_free

    try:
        return plan_free(db, volume_id)
    except FreeRefused as exc:
        raise _offsite_refused(exc)


def _job_body(volume_id: int, job) -> dict:
    return {"job_id": job.id, "state": job.state, "action": job.action,
            "status_url": f"/volumes/{volume_id}/offsite/jobs/{job.id}"}


def free_volume(
    volume_id: int,
    current_user: User = Depends(allow_contributor),
    db: Session = Depends(get_db_dependency),
):
    """Free the volume's masters and RAW previews from the card; thumbnails stay. Admin and operator.

    Refused with 409 when the volume has no stem, when not every one of its
    objects is verified in the bucket, when it holds a record that sending
    to review would send (`captured` and not pending; an open missing record
    and a record prepared for a retake do not count; the detail's `code` is
    `records_not_sent`, with `records_to_send`), while an export of it is
    queued or running or its files are being read for upload, when the bucket
    cannot be listed, while the offsite upload hold file exists
    (app.core.offsite_hold; the detail carries `hold_file`), and in offline
    mode (app.core.unit_mode; the detail's `code` is `off_in_this_mode`). Each file is freed only when its local SHA1 and the
    bucket listing's both equal its offsite row's; the job's result lists
    the files freed and those refused.
    """
    from app.core.offsite_free import FreeRefused
    from app.core.offsite_free_jobs import start_free

    try:
        job = start_free(db, volume_id, current_user.username)
    except FreeRefused as exc:
        raise _offsite_refused(exc)
    return _job_body(volume_id, job)


def restore_volume(
    volume_id: int,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Copy the volume's freed files back from the bucket, each checked against its SHA1 before it is put in place. Admin only.

    Refused with 409 when the volume has no stem, when no read remote is
    configured (CAPTUA_OFFSITE_READ_REMOTE), and while an export of it is
    queued or running or its files are being read for upload. Allowed in
    offline mode: it reads from the bucket and sends nothing out.
    """
    from app.core.offsite_free import FreeRefused
    from app.core.offsite_free_jobs import start_restore

    try:
        job = start_restore(db, volume_id, current_user.username)
    except FreeRefused as exc:
        raise _offsite_refused(exc)
    return _job_body(volume_id, job)


RESTORE_JOB_ADMIN_ONLY = "Only an administrator can read a restore job."


def offsite_job_status(
    volume_id: int,
    job_id: str,
    current_user: User = Depends(allow_contributor),
):
    """The state of a free or restore job, with its result once done.

    Admin and operator for a free job; a restore job, which only an admin
    starts, is the admin's alone: an operator is answered 403 for it, with
    nothing of the job.
    """
    from app.core.offsite_free_jobs import offsite_jobs

    job = offsite_jobs.get(job_id)
    if job is None or job.volume_id != volume_id:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.action == "restore" and current_user.role != "admin":
        raise HTTPException(status_code=403, detail=RESTORE_JOB_ADMIN_ONLY)
    return job.to_dict()
