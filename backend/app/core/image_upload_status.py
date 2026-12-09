"""What the offsite image upload reports to the rest of the backend: the keys
a record holds offsite (offsite_keys_under_volume, records_stored_offsite),
the counts of a volume's objects and its upload state (volume_upload_state),
and the unit's summary (unit_upload_summary).

Its tests are in backend/tests/unit (test_image_upload.py and the others that import
app.core.image_upload or this module); run them with pytest from backend/.

Version: 0.5.0
"""

import logging
from pathlib import Path
from typing import Iterable, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core import offsite_hold
from app.core.paths import is_raw_suffix
from app.core.image_upload_keys import configured_tenant, ImageUploadMisconfigured, is_enabled, local_file
from app.core.image_upload_schedule import image_upload_scheduler

logger = logging.getLogger("app.core.image_upload")


# ---------------------------------------------------------------------------
# Records whose files are stored offsite
# ---------------------------------------------------------------------------

def _offsite_keys(db: Session, record_id: int) -> list:
    from app.models.offsite_object import OffsiteObject
    from app.models.record import RecordImage

    return [k for (k,) in (db.query(OffsiteObject.object_key)
                           .join(RecordImage, OffsiteObject.record_image_id == RecordImage.id)
                           .filter(RecordImage.record_id == record_id).all())]


def offsite_keys_under_volume(db: Session, record_id: int, stem: Optional[str]) -> bool:
    """Whether every offsite_objects key of the record's images lies under `<tenant>/<stem>/`.

    The way back into a volume for a record that is outside every volume
    with files offsite: its keys then name that volume again. The way back
    leads wherever the keys are: keys all under another volume's stem lead
    into that volume, not the one the record last left, and keys split
    across two or more stems lead into no volume. Keys lead into a volume
    only under the configured tenant; keys under any other prefix (adopted
    keys, or keys under an earlier tenant) lead into no volume. False when
    the volume has no stem, the tenant is unset or not a tenant prefix, or
    the record has no offsite row at all (it needs no way back).
    """
    tenant = configured_tenant_or_none()
    if not stem or tenant is None:
        return False
    keys = _offsite_keys(db, record_id)
    return bool(keys) and all(_key_stem(k, tenant) == stem for k in keys)


def _key_stem(key: str, tenant: str) -> Optional[str]:
    """The stem of a key of the form `<tenant>/<stem>/<rest>`, or None for any other key."""
    head = f"{tenant}/"
    if not key.startswith(head):
        return None
    stem, sep, rest = key[len(head):].partition("/")
    return stem if stem and sep and rest else None


def stranded_offsite_message(db: Session, record_id: int) -> str:
    """The 409 detail for a record outside every volume refused the way back.

    Only a key under the configured tenant, `<tenant>/<stem>/...`, names a
    volume of this unit. With every key under one stem, the detail names it;
    under several, it names them all and says the record can be put into no
    volume. A key under any other prefix (an adopted key, or one under an
    earlier tenant) or without a stem segment names no volume, and nor can
    any key be matched while no valid tenant is configured; the detail then
    says so, in the second case naming CAPTUA_OFFSITE_TENANT.
    """
    tenant = configured_tenant_or_none()
    if tenant is None:
        return ("This record's files are stored offsite, and no valid CAPTUA_OFFSITE_TENANT is set, "
                "so their keys cannot be matched to any volume of this unit. It can be put into a "
                "volume only once CAPTUA_OFFSITE_TENANT is set, and then only into the volume its keys are under.")
    stems = [_key_stem(k, tenant) for k in _offsite_keys(db, record_id)]
    if not stems or None in stems:
        return ("This record's files are stored offsite under keys that name no volume of this unit, "
                "so it can be put into no volume.")
    names = sorted(set(stems))
    if len(names) == 1:
        return (f"This record's files are stored offsite under the volume stem {names[0]}, "
                "so it can be put only into the volume with that stem.")
    return ("This record's files are stored offsite under more than one volume stem "
            f"({', '.join(names)}), so it can be put into no volume.")


def configured_tenant_or_none() -> Optional[str]:
    """configured_tenant, with None for a value that is not a tenant prefix."""
    try:
        return configured_tenant()
    except ImageUploadMisconfigured:
        return None


STORED_OFFSITE_MESSAGE = (
    "This record's files are already stored offsite under this volume, "
    "so it cannot be moved to another volume."
)


def records_stored_offsite(db: Session, record_ids: Iterable[int]) -> list:
    """The ids, sorted, of those records with an image that has an offsite_objects row, its own or retired.

    Any row of the image counts, verified, pending or refused: each holds a
    key under the volume's stem that never changes, so such a record stays
    in its volume. So does a row an adoption retired from the image
    (retired_image_id, app.core.offsite_retired): until the upload under
    the new key verifies, the image's bytes are offsite only under that
    key, and once it does, the image has a row of its own again.
    """
    from app.models.offsite_object import OffsiteObject
    from app.models.record import RecordImage

    ids = list(record_ids)
    if not ids:
        return []
    rows = (db.query(RecordImage.record_id)
            .join(OffsiteObject, or_(OffsiteObject.record_image_id == RecordImage.id,
                                     OffsiteObject.retired_image_id == RecordImage.id))
            .filter(RecordImage.record_id.in_(ids))
            .distinct()
            .all())
    return sorted(r for (r,) in rows)


# ---------------------------------------------------------------------------
# The received indicator, derived
# ---------------------------------------------------------------------------

def _object_counts(db: Session, volume_ids: Optional[Iterable[int]] = None, *,
                   real_released_only: bool = False, probe_previews: bool = True) -> dict:
    """Per stemmed volume: total, verified, pending, refused, last verification, refusals, freed.

    A volume's uploadable objects are each image's capture, and, for a RAW
    master, its preview when the preview has a row or its file is on disk.
    `freed_files` and `freed_bytes` count the objects whose local file was
    freed from the card (app.core.offsite_free); they are counted among the
    verified too, since freeing needs a verified object. `kept_on_unit` is
    the volume's flag (app.core.kept_volumes); its counts are what they are,
    and callers decide what a kept volume's pending means.

    With `real_released_only`, testing volumes and volumes kept on the unit
    are left out of every query, so none of their files is looked for.

    With `probe_previews` false no file is looked for: a current RAW image
    whose preview has no row counts its preview as one more object still to
    upload, so its volume is not received; a RAW image that is not current
    and has no preview row counts no preview. This is the database-only
    reading of the list of volumes that can be freed (offsite_freeable.freeable_volumes).
    """
    q, objects, stemmed = _object_count_queries(db, volume_ids, real_released_only)
    images = q.all()

    rows = {(row.record_image_id, row.kind): row for row in objects}

    out = {cid: {"total": 0, "verified": 0, "refused": 0, "last_verified_at": None, "refusals": [],
                 "freed_files": 0, "freed_bytes": 0, "kept_on_unit": bool(kept)}
           for cid, kept in stemmed.all()}
    for image_id, file_path, cid, master_freed, preview_freed, is_current in images:
        state = out[cid]
        for freed_bytes in (master_freed, preview_freed):
            if freed_bytes is not None:
                state["freed_files"] += 1
                state["freed_bytes"] += freed_bytes
        for kind in _uploadable_kinds(image_id, file_path, is_current, rows, probe_previews):
            _count_object(state, image_id, kind, rows.get((image_id, kind)))
    for state in out.values():
        state["pending"] = state["total"] - state["verified"] - state["refused"]
        # A volume with nothing to upload has received nothing.
        state["received"] = state["total"] > 0 and state["verified"] == state["total"]
    return out


def _object_count_queries(db: Session, volume_ids: Optional[Iterable[int]], real_released_only: bool) -> tuple:
    """(images, offsite rows, stemmed volumes): the three queries of _object_counts, built and not yet run."""
    from app.models.volume import Volume
    from app.models.offsite_object import OffsiteObject
    from app.models.record import Record, RecordImage

    q = (db.query(RecordImage.id, RecordImage.file_path, Volume.id,
                  RecordImage.master_freed_bytes, RecordImage.preview_freed_bytes, RecordImage.is_current)
         .join(Record, RecordImage.record_id == Record.id)
         .join(Volume, Record.volume_id == Volume.id)
         .filter(Volume.filename_stem.isnot(None)))
    # The offsite rows of those same images, in one query joined the same way,
    # so the number of queries does not grow with the unit's images.
    objects = (db.query(OffsiteObject)
               .join(RecordImage, OffsiteObject.record_image_id == RecordImage.id)
               .join(Record, RecordImage.record_id == Record.id)
               .join(Volume, Record.volume_id == Volume.id)
               .filter(Volume.filename_stem.isnot(None)))
    stemmed = db.query(Volume.id, Volume.kept_on_unit).filter(Volume.filename_stem.isnot(None))
    if volume_ids is not None:
        ids = list(volume_ids)
        q = q.filter(Volume.id.in_(ids))
        objects = objects.filter(Volume.id.in_(ids))
        stemmed = stemmed.filter(Volume.id.in_(ids))
    if real_released_only:
        real = (Volume.testing.is_(False), Volume.kept_on_unit.is_(False))
        q, objects, stemmed = q.filter(*real), objects.filter(*real), stemmed.filter(*real)
    return q, objects, stemmed


def _uploadable_kinds(image_id: int, file_path: str, is_current: bool, rows: dict, probe_previews: bool) -> list:
    """The kinds of an image's uploadable objects: its capture, and a RAW master's preview (_object_counts).

    The preview counts when it has a row; otherwise, without
    `probe_previews`, when the image is current, and with it, when its file
    is on disk.
    """
    kinds = ["capture"]
    if not is_raw_suffix(Path(file_path)):
        return kinds
    if (image_id, "preview") in rows:
        kinds.append("preview")
    elif not probe_previews:
        if is_current:
            kinds.append("preview")
    else:
        sidecar = local_file("preview", file_path)
        if sidecar is not None and sidecar.is_file():
            kinds.append("preview")
    return kinds


def _count_object(state: dict, image_id: int, kind: str, row) -> None:
    """Count one uploadable object in its volume's `state`: total, and verified or refused by its row."""
    state["total"] += 1
    if row is None:
        return
    if row.verified_at is not None:
        state["verified"] += 1
        if state["last_verified_at"] is None or row.verified_at > state["last_verified_at"]:
            state["last_verified_at"] = row.verified_at
    elif row.refused_at is not None:
        state["refused"] += 1
        state["refusals"].append({"image_id": image_id, "kind": kind, "reason": row.refusal,
                                  "key": row.object_key,
                                  "local_sha1": row.local_sha1, "remote_sha1": row.remote_sha1,
                                  "refused_at": row.refused_at})


def volume_upload_state(db: Session, volume) -> dict:
    """The received indicator of one volume, with the unit's upload hold (`held`, `hold_file`).

    `kept_on_unit` is true while Captua keeps the volume on the unit
    (NEH-320, app.core.kept_volumes); such a volume has nothing pending
    (`pending` 0), and `total` is the count of files Captua would copy.
    """
    kept = bool(volume.kept_on_unit)
    base = {"volume_id": volume.id, "filename_stem": volume.filename_stem,
            "uploadable": volume.filename_stem is not None, **offsite_hold.hold_state()}
    if volume.filename_stem is None:
        return {**base, "total": 0, "verified": 0, "pending": 0, "refused": 0,
                "last_verified_at": None, "received": False, "refusals": [],
                "freed_files": 0, "freed_bytes": 0, "kept_on_unit": kept}
    state = {**base, **_object_counts(db, [volume.id])[volume.id], "kept_on_unit": kept}
    if kept:
        state["pending"] = 0
    return state


def unit_upload_summary(db: Session) -> dict:
    """Totals over every stemmed volume, for the system panel, with the upload hold (`held`, `hold_file`).

    `enabled` is the configuration's answer (is_enabled) and `mode_allows`
    the unit mode's (unit_mode.offsite_on: backup and fisqua), so a unit
    configured for the copy but in offline mode answers enabled true and
    mode_allows false, and uploads nothing (NEH-319).

    The volumes Captua keeps on the unit (NEH-320, app.core.kept_volumes)
    are left out of every count and total, pending included: `kept_volumes`
    counts them (with or without a stem) and `kept_files` the files Captua
    would copy of them. Testing volumes (app.core.testing_space), kept for
    good, are in neither.

    `running` is true while the schedule runs a pass
    (ImageUploadScheduler.run_in_progress).
    """
    from app.models.volume import Volume
    from app.core import unit_mode

    try:
        tenant = configured_tenant()
        misconfigured = None
    except ImageUploadMisconfigured as exc:
        tenant, misconfigured = None, str(exc)
    counted = _object_counts(db)
    per_volume = {cid: s for cid, s in counted.items() if not s["kept_on_unit"]}
    testing = {cid for (cid,) in db.query(Volume.id).filter(Volume.testing.is_(True))}
    kept_files = sum(s["total"] for cid, s in counted.items() if s["kept_on_unit"] and cid not in testing)
    kept_volumes = (db.query(func.count(Volume.id))
                    .filter(Volume.kept_on_unit.is_(True), Volume.testing.is_(False))
                    .scalar() or 0)
    last = [s["last_verified_at"] for s in per_volume.values() if s["last_verified_at"]]
    return {
        "enabled": is_enabled(),
        "mode_allows": unit_mode.offsite_on(db),
        "tenant": tenant,
        "misconfigured": misconfigured,
        "volumes": len(per_volume),
        "volumes_received": sum(1 for s in per_volume.values() if s["received"]),
        "total": sum(s["total"] for s in per_volume.values()),
        "verified": sum(s["verified"] for s in per_volume.values()),
        "pending": sum(s["pending"] for s in per_volume.values()),
        "refused": sum(s["refused"] for s in per_volume.values()),
        "freed_files": sum(s["freed_files"] for s in per_volume.values()),
        "freed_bytes": sum(s["freed_bytes"] for s in per_volume.values()),
        "last_verified_at": max(last) if last else None,
        "kept_volumes": kept_volumes,
        "kept_files": kept_files,
        "last_run": image_upload_scheduler.last_result,
        # Whether the schedule is running a pass now (POST /system/offsite/upload-run).
        "running": image_upload_scheduler.run_in_progress(),
        **offsite_hold.hold_state(),
    }
