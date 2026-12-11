"""The volumes that can be freed from the card, for the storage page (NEH-227 follow-up).

freeable_volumes reads, from the database only, each volume the free would
accept and what freeing it would give back: its received objects, the bytes
they take on the card now (_measure_on_card), and why a volume is not on
offer (free_on_offer). A volume with an image in the name-based layout
(_old_layout_volume_ids), with records to send (_volume_ids_with_records_to_send)
or with a free or restore job running (offsite_jobs) is listed as not on offer.

The rules of the free itself are in app.core.offsite_free, and the free in
app.core.offsite_freeing. This module logs under app.core.offsite_free.

Its tests are in backend/tests/unit (test_offsite_free*.py,
test_offsite_job_registry.py, test_storage_reserve_and_freeable.py) and
backend/tests/integration (test_pg_offsite_restore_delete.py); run them
with pytest from backend/.

Version: 0.5.0
"""

import os

from sqlalchemy.orm import Session

from app.core import config
from app.core.offsite_free import _to_send_clause, restore_available
from app.core.offsite_free_jobs import offsite_jobs


# ---------------------------------------------------------------------------
# The volumes that can be freed
# ---------------------------------------------------------------------------

def free_on_offer(state: dict) -> bool:
    """Whether freeing is offered for a volume, from its _object_counts state.

    Every object verified offsite (`received`) and some verified file still
    on the card (more verified than freed), and the volume not kept on the
    unit: the rule the volume page offers the free by (offsiteOffer in the
    interface). The free itself checks again (_require_received,
    _require_sent and the rest).
    """
    return bool(state["received"]) and not state["kept_on_unit"] and state["verified"] > state["freed_files"]


def freeable_volumes(db: Session) -> dict:
    """Every real volume freeing is on offer for, with the files and bytes freeing would remove, largest first.

    Which volumes are listed is read from the database only, in a fixed
    number of statements whatever the unit holds. Each is read once for the
    whole unit, and the sets are applied in Python. No statement is
    correlated per volume in the aggregate; the volumes with records to
    send are read in one statement for the unit, whose test per record
    (_to_send_clause) is itself a correlated EXISTS on the record's images:

    * image_upload_status._object_counts, the rule (free_on_offer), on the real
      volumes not kept on the unit only, so no file of a testing or kept
      volume is looked for (three statements of its own);
    * _old_layout_volume_ids, the volumes with any image whose stored path is
      under the projects root but outside `<stem>/`, the name-based layout
      _require_own_folder refuses, compared as stored strings against the
      projects root as configured and as resolved. A path that reaches the
      root only through a symlink is not caught here; the free still
      refuses it;
    * _volume_ids_with_records_to_send, the volumes the free refuses for a
      record that sending to review would send (_to_send_clause,
      _require_sent). They are left out of `volumes` and of `total`;
      `volumes_with_unsent_records` counts the volumes the list would
      otherwise hold that were left out for this reason. An open missing
      record, a record prepared for a retake and a record with no image do
      not hold a volume back;
    * one aggregate over the verified objects still on the card, per volume.

    Testing volumes and volumes kept on the unit are never listed.

    The sizes are read in part from the card. A master's bytes are its
    `record_images.file_size`, stored when it was captured or uploaded. No
    column holds a RAW preview's size, so each preview of a listed volume
    still on the card, and each master of one whose size was not stored,
    is measured with one stat of its file, found by the path rule the free
    reads it by (image_upload_keys.local_file). Those objects are read in one
    more query, for all the listed volumes together, and only when some
    volume is listed; nothing is hashed or read. A file that is not there
    or cannot be stat'ed is counted in `files` and in `unmeasured_files` and
    adds nothing to `bytes`, so `bytes` can still fall short of what the
    dry run measures; the list is returned either way. Volumes are sorted
    by their bytes as measured.

    Which volumes are listed is the conservative, database-only reading: no
    file is looked for to decide it. A volume with a current RAW image whose
    preview has no offsite row is taken as still uploading and left out
    (_object_counts with `probe_previews` false), although
    the volume page, which looks for the preview file, may still offer to
    free it.

    Colour card shots (app.core.colour_card) are never freed and never
    counted here: they have their own objects (colour_card_objects), which
    no query of this module reads.

    `mode_allows` is false in offline mode, where freeing is refused
    (`off_in_this_mode`). `restorable` is restore_available(), once for the
    unit. `jobs` lists the free jobs queued or running on the unit
    (`volume_id`, `job_id`, `state`), from offsite_jobs; restore jobs are
    not listed, and no result is carried.
    """
    from sqlalchemy import and_, case, func, or_
    from sqlalchemy.orm import aliased

    from app.core import unit_mode
    from app.core.image_upload_status import _object_counts
    from app.models.volume import Volume
    from app.models.offsite_object import OffsiteObject
    from app.models.record import Record, RecordImage

    offered = {cid for cid, state in _object_counts(db, real_released_only=True, probe_previews=False).items()
               if free_on_offer(state)}
    old_layout = _old_layout_volume_ids(db)
    to_send = _volume_ids_with_records_to_send(db)
    img = aliased(RecordImage)
    on_card = or_(and_(OffsiteObject.kind == "capture", img.master_freed_at.is_(None)),
                  and_(OffsiteObject.kind == "preview", img.preview_freed_at.is_(None)))
    master = OffsiteObject.kind == "capture"
    rows = (db.query(Volume.id, Volume.project_id, Volume.name, Volume.filename_stem,
                     func.count(OffsiteObject.id),
                     func.coalesce(func.sum(case((master, func.coalesce(img.file_size, 0)), else_=0)), 0),
                     func.coalesce(func.sum(case((or_(~master, img.file_size.is_(None)), 1), else_=0)), 0))
            .join(Record, Record.volume_id == Volume.id)
            .join(img, img.record_id == Record.id)
            .join(OffsiteObject, OffsiteObject.record_image_id == img.id)
            .filter(Volume.filename_stem.isnot(None), Volume.testing.is_(False),
                    Volume.kept_on_unit.is_(False), OffsiteObject.verified_at.isnot(None), on_card)
            .group_by(Volume.id, Volume.project_id, Volume.name, Volume.filename_stem)
            .all())
    mode_allows = unit_mode.offsite_on(db)
    db.commit()
    on_offer = [row for row in rows if row[0] in offered and row[4] and row[0] not in old_layout]
    volumes = [{"volume_id": cid, "project_id": project_id, "name": name, "filename_stem": stem,
                "files": int(files), "bytes": int(size), "unmeasured_files": int(unmeasured)}
               for cid, project_id, name, stem, files, size, unmeasured in on_offer if cid not in to_send]
    _measure_on_card(db, volumes)
    volumes.sort(key=lambda v: (-v["bytes"], -v["files"], v["name"], v["volume_id"]))
    return {
        "volumes": volumes,
        "total": {"volumes": len(volumes), "files": sum(v["files"] for v in volumes),
                  "bytes": sum(v["bytes"] for v in volumes),
                  "unmeasured_files": sum(v["unmeasured_files"] for v in volumes)},
        "volumes_with_unsent_records": len(on_offer) - len(volumes),
        "mode_allows": mode_allows,
        "restorable": restore_available(),
        "jobs": offsite_jobs.active("free"),
    }


def _old_layout_volume_ids(db: Session) -> set:
    """The volumes with any image under the projects root but outside `<root>/<stem>/`, read once for the unit.

    The name-based layout as image_in_old_layout reads it, from the stored
    path: an image is in its volume's own folder when its stored path starts
    with `<root>/<stem>/` for the root as configured or as resolved, and its
    volume is in the set when the path is under the projects root (either
    spelling) and in its own folder under neither. Only records in a volume
    are read; a volume with no stem never matches (its own folder is NULL).
    """
    from sqlalchemy import func, literal, or_

    from app.models.volume import Volume
    from app.models.record import Record, RecordImage

    path = RecordImage.file_path
    roots = {str(config.settings.projects_dir).rstrip("/"), str(config.settings.projects_dir.resolve()).rstrip("/")}
    in_root, in_own = [], []
    for root in sorted(roots):
        in_root.append(func.substr(path, 1, len(root) + 1) == root + "/")
        own = literal(root + "/").concat(Volume.filename_stem).concat("/")
        in_own.append(func.substr(path, 1, func.length(own)) == own)
    rows = (db.query(Record.volume_id).distinct()
            .join(RecordImage, RecordImage.record_id == Record.id)
            .join(Volume, Volume.id == Record.volume_id)
            .filter(or_(*in_root), ~or_(*in_own))
            .all())
    db.commit()
    return {cid for (cid,) in rows if cid is not None}


def _volume_ids_with_records_to_send(db: Session) -> set:
    """The volumes holding a record that sending to review would send (_to_send_clause), read once for the unit."""
    from app.models.record import Record

    rows = (db.query(Record.volume_id).distinct()
            .filter(Record.volume_id.isnot(None), _to_send_clause(Record))
            .all())
    db.commit()
    return {cid for (cid,) in rows}


def _measure_on_card(db: Session, volumes: list) -> None:
    """Add to each listed volume the bytes of its unmeasured objects still on the card, measured with a stat.

    The unmeasured objects are the verified ones still on the card that are
    a preview, or a master with no stored `file_size`: the ones the
    aggregate counted in `unmeasured_files`. One query reads them for every
    listed volume; each file is found by image_upload_keys.local_file, the path
    rule the free reads it by, against the storage roots read once for the
    call (so the storage override file is read once, not once per file), and
    stat'ed. A file that is not there, is not
    a regular file, or cannot be stat'ed stays unmeasured.

    The objects are read in a statement of their own, after the aggregate's
    transaction, so a row can change in between: a restore that clears a
    preview's freed state makes it a candidate here although the aggregate
    did not count it. Reading them in the aggregate's statement would mean
    one row per object for the whole unit, and PostgreSQL's default
    isolation gives each statement its own snapshot. So the result is
    bounded instead: a volume has at most as many files measured as the
    aggregate counted in its `unmeasured_files`, which therefore never goes
    below zero. Within that bound, a file the aggregate did not count can
    still be measured in place of one it did; then `bytes` is off by the
    difference of their sizes until the list is read again.
    """
    import stat as stat_module

    from sqlalchemy import and_, or_

    from app.core.image_upload_keys import local_file
    from app.core.paths import storage_roots
    from app.models.offsite_object import OffsiteObject
    from app.models.record import Record, RecordImage

    if not volumes:
        return
    by_id = {v["volume_id"]: v for v in volumes}
    master = OffsiteObject.kind == "capture"
    rows = (db.query(Record.volume_id, OffsiteObject.kind, RecordImage.file_path)
            .join(RecordImage, RecordImage.record_id == Record.id)
            .join(OffsiteObject, OffsiteObject.record_image_id == RecordImage.id)
            .filter(Record.volume_id.in_(list(by_id)), OffsiteObject.verified_at.isnot(None),
                    or_(and_(master, RecordImage.master_freed_at.is_(None), RecordImage.file_size.is_(None)),
                        and_(~master, RecordImage.preview_freed_at.is_(None))))
            .all())
    db.commit()
    roots = storage_roots()
    for volume_id, kind, file_path in rows:
        volume = by_id[volume_id]
        if volume["unmeasured_files"] <= 0:
            continue  # more candidates than the aggregate counted: a row changed between the two reads
        path = local_file(kind, file_path, roots)
        if path is None:
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        if not stat_module.S_ISREG(st.st_mode):
            continue
        volume["bytes"] += st.st_size
        volume["unmeasured_files"] -= 1
