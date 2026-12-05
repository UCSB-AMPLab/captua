"""The work a background export job runs: validate, check disk, stream the bag,
prune old zips. Runs in a worker thread with its own DB session.

Version: 0.5.0
"""

import json
import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path

from app.core import config
from app.core.bag_export import SourceReadError, write_bag_zip
from app.core.export_jobs import ExportError, ExportJob
from app.core.integrity import capture_record_lines, verify_images_against_manifest
from app.core.paths import resolve_within_storage
from app.models.collection import Collection
from app.models.project import Project
from sqlalchemy.orm import joinedload

from app.models.record import Record

logger = logging.getLogger(__name__)

# Keep the most recent N export zips per collection; older ones are pruned so the
# SD does not fill up with archives no one downloads.
EXPORT_KEEP = 3
# Free-space safety margin on top of the estimated bag size.
FREE_SPACE_MARGIN = 100 * 1024 * 1024
# Shape of metadata.json inside an exported bag. Bump it whenever a key is
# added, removed or re-typed, so a receiving institution can tell which shape
# a bag holds. Bags already exported are never rewritten: a bag with no
# schema_version at all predates NEH-259, when the field was introduced
# alongside the removal of object_typology and material.
#
# 2: each image carries rotate_deg, the clockwise degrees (0, 90, 180, 270)
#    that display it upright, or null for an upload or an image captured
#    before the rotation was recorded. A RAW master is bagged as the camera
#    wrote it, so this is where its rotation is.
# 3: `colour_card`, the volume's colour card shots (app.core.colour_card):
#    {"status", "sets": [{"number", "capture_mode", "completed_at", "shots":
#    [{"camera_index", "role", "capture_id", "filename", "sha256",
#    "preview_filename", "preview_sha256", "rotate_deg", "captured_at",
#    "settings"}]}]}, the taken sets only; each shot and its preview are in
#    the bag's `calibration/` folder.
METADATA_SCHEMA_VERSION = 3


def source_organization(project) -> str:
    """The bag's Source-Organization: the project's name, or the software's
    name for a collection with no project."""
    return project.name if project else "Captua"


NOTHING_TO_EXPORT_MESSAGE = "Collection has nothing to export: no record has a current image."


def _closed_without_image(record) -> bool:
    """A missing record closed without capturing that has no current image (contract 1.9 §10.3)."""
    return (getattr(record, "missing_side", None) is not None
            and getattr(record, "closed_reason", None) is not None
            and not any(i.is_current for i in getattr(record, "images", [])))


def exported_records(records) -> list:
    """The records an export bags: every one but those Fisqua excluded and closed placeholders.

    An excluded record (contract 1.6) is not a page of the volume, such as a
    test shot of the rig or a duplicate, so it is skipped: it neither blocks
    the export nor enters the bag. So is a missing record closed without
    capturing that has no current image (contract 1.9 §10.3: it never
    becomes a page); one with an image is bagged once approved, as any
    record. The bag is built from these, and the worker's re-check reads
    them again; workflow_blockers is given the records before this filter,
    so it can tell an operator why a volume of closed placeholders has
    nothing to export.
    """
    return [r for r in records if r.status != "excluded" and not _closed_without_image(r)]


def workflow_blockers(records) -> tuple[str, list[int]] | None:
    """Why a collection's workflow state forbids an export, or None.

    One definition with two callers, deliberately: the request-time gate in
    app/api/collections.py and _do_export below. They are separated by however
    long the export queue is, and the worker reloads the records, so a check
    at request time alone would let a collection taken back in the gap export
    anyway, with the bag's metadata describing the work as `captured` (NEH-260).

    Handover is reported before approval because they are different things to
    tell an operator: a collection she has not handed over is work in progress,
    not work that failed review.

    An empty collection is reported here too, so the worker does not bag a
    collection whose last record was deleted after the request and write
    `"records": []` into the metadata.

    Given every record of the collection; it leaves out excluded ones itself
    (contract 1.6), so a collection of excluded records only has no records
    to export. A missing record closed without capturing that has no current
    image (contract 1.9 §10.3) blocks neither check: it never becomes a page. A
    collection left with no record holding a current image has nothing to
    export (NOTHING_TO_EXPORT_MESSAGE), reported after the handover and
    approval checks.
    """
    records = [r for r in records if r.status != "excluded"]
    if not records:
        return ("Collection has no records to export.", [])
    # A missing record closed without capturing, with no current image,
    # never becomes a page (contract 1.9 §10.3), so it waits for no review
    # (exported_records leaves it out already). One with an image needs
    # approval like any record.
    records = [r for r in records if not _closed_without_image(r)]
    not_handed_over = [r.id for r in records if r.status == "captured"]
    if not_handed_over:
        return (
            f"Cannot export: {len(not_handed_over)} record(s) have not been handed over for review yet: {not_handed_over}",
            not_handed_over,
        )
    non_approved = [r.id for r in records if r.status != "approved"]
    if non_approved:
        return (
            f"Cannot export: {len(non_approved)} record(s) are not approved yet: {non_approved}",
            non_approved,
        )
    if not any(i.is_current for r in records for i in getattr(r, "images", [])):
        return (NOTHING_TO_EXPORT_MESSAGE, [])
    return None


def run_export(job: ExportJob, collection_id: int) -> None:
    from app.core.db import SessionLocal
    db = SessionLocal()
    try:
        _do_export(db, job, collection_id)
    finally:
        db.close()


def _do_export(db, job: ExportJob, collection_id: int) -> None:
    collection = db.query(Collection).filter(Collection.id == collection_id).first()
    if not collection:
        raise ExportError(f"Collection {collection_id} not found")

    # Statuses and images are read in one statement, so the gate below and the
    # payload built further down see the same instant. Loading the images lazily
    # per record afterwards would let a retake land in between: the record's
    # cached status would still say `approved` while its image query returned
    # the replacement, and the bag would label a new unreviewed image as approved.
    records = (
        db.query(Record)
        .options(joinedload(Record.images))
        .filter(Record.collection_id == collection_id)
        .order_by(Record.sequence.nulls_last(), Record.id)
        .all()
    )
    # Re-checked here, not just at request time. Nothing is built before this.
    blocker = workflow_blockers(records)
    records = exported_records(records)
    if blocker:
        message, blocking_ids = blocker
        raise ExportError(message, detail={"blocking_record_ids": blocking_ids})
    # What the gate passed on, kept so it can be checked again once the payload
    # is planned: an export is a statement about a state, and if that state
    # moved while the bag was being assembled the bag is not about anything.
    gated_state = _record_states(records)

    project = db.query(Project).filter(Project.id == collection.project_id).first() if collection.project_id else None

    exports_dir = config.settings.exports_dir
    exports_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bag_name = f"collection_{collection_id}_{timestamp}"

    _refuse_freed_masters(records)
    to_copy = _plan_payload(records)

    # The volume's colour card shots, beside the records in `calibration/`.
    card_files, card_sets = _colour_card_payload(db, collection)

    # From here to the end of the write, a planned source can be moved,
    # renamed or deleted (the routes that do it hold the collection against
    # exports, but a file can still go by other means: a drive pulled, a file
    # removed by hand), or fail to read (EIO from a drive that is going).
    # Either is reported as an ExportError naming the record, with the path in
    # the log only; see _source_error.
    try:
        _fixity_gate([img for _, _, img in to_copy])
        _refuse_low_disk(exports_dir, to_copy, card_files)
        _refuse_a_changed_collection(db, collection_id, gated_state)

        blobs = _bag_blobs(db, collection, project, records, timestamp, card_sets)
        payload_files = [(resolved, rel) for rel, resolved, _ in to_copy] + card_files
        bag_info = {
            "Source-Organization": source_organization(project),
            "External-Description": collection.description or collection.name,
            "Bagging-Date": timestamp[:8],
            "External-Identifier": f"collection-{collection_id}",
            "Bag-Count": "1 of 1",
            "Record-Count": str(len(records)),
        }

        # Write the zip straight into the exports dir, atomically via a .part file so a
        # crash mid-write never leaves a truncated zip that download would serve.
        job.set_progress(0, len(payload_files) + len(blobs))
        zip_path = exports_dir / f"{bag_name}.zip"
        part_path = exports_dir / f"{bag_name}.zip.part"
        try:
            write_bag_zip(part_path, bag_name, bag_info, payload_files, blobs,
                          progress_cb=job.set_progress)
            part_path.replace(zip_path)
        except Exception:
            part_path.unlink(missing_ok=True)
            raise
    except SourceReadError as e:
        raise _source_error(collection_id, to_copy, e.source_path, e.error) from e
    except OSError as e:
        if e.filename is None or not any(str(r) == str(e.filename) for _, r, _ in to_copy):
            raise
        raise _source_error(collection_id, to_copy, Path(e.filename), e) from e

    job.zip_filename = zip_path.name
    _prune_exports(exports_dir, collection_id)
    logger.info(f"BagIt export created: {zip_path} ({zip_path.stat().st_size} bytes)")


def _record_states(records) -> dict:
    """{record id: (status, sequence, sorted ids of its current images)}: the state an export is a statement about."""
    return {rec.id: (rec.status, rec.sequence,
                     tuple(sorted(i.id for i in rec.images if i.is_current)))
            for rec in records}


def _refuse_freed_masters(records) -> None:
    """Refuse an export with a current image whose master has been freed.

    Re-checked in the worker, as the workflow gate is: a free can follow
    the request. A freed master is stored offsite, not missing.
    """
    freed = [i.id for rec in records for i in rec.images if i.is_current and i.master_freed_at is not None]
    if freed:
        from app.core.offsite_free import FREED_EXPORT_MESSAGE, restore_available
        # `restorable`: whether a restore can bring the masters back to this unit.
        raise ExportError(FREED_EXPORT_MESSAGE.format(n=len(freed)),
                          detail={"reason": "freed_files", "freed_image_ids": freed,
                                  "restorable": restore_available()})


def _plan_payload(records) -> list:
    """[(path under data/, resolved source, image)] of every current image, refusing on any missing file.

    Each image gets a unique name in its record's directory, so the payload
    cannot disagree with metadata.json: its role, or its role and id when
    another image of the record already has that name.
    """
    to_copy = []   # (rel_under_data, resolved_src, img)
    missing = []
    used_names: dict = {}
    for idx, rec in enumerate(records):
        rec_dir_name = _record_dir_name(idx, rec)
        for img in sorted([i for i in rec.images if i.is_current], key=lambda i: (i.role or "z", i.id)):
            resolved = resolve_within_storage(img.file_path) if img.file_path else None
            if resolved is None or not resolved.exists():
                missing.append({"record_id": rec.id, "record_image_id": img.id, "file_path": img.file_path})
                continue
            dest_name = _unique_payload_name(img, resolved, used_names.setdefault(rec_dir_name, set()))
            to_copy.append((f"{rec_dir_name}/{dest_name}", resolved, img))

    if missing:
        raise ExportError(
            f"{len(missing)} image file(s) missing from disk.",
            detail={"reason": "missing_files", "missing_image_ids": [m["record_image_id"] for m in missing], "missing": missing},
        )
    return to_copy


def _record_dir_name(idx: int, rec) -> str:
    """`<position, from 0001>_<title>` of a record's directory in the bag: the title's other characters become `_`, cut at 60."""
    seq_label = f"{idx + 1:04d}"
    safe_title = "".join(c if c.isalnum() or c in "-_ " else "_" for c in (rec.title or "record"))[:60]
    return f"{seq_label}_{safe_title}"


def _unique_payload_name(img, resolved: Path, seen: set) -> str:
    """The image's name in its record's directory, added to `seen`: its role, or its role and id when the role's name is taken."""
    role_prefix = img.role or f"img_{img.id}"
    dest_name = f"{role_prefix}{resolved.suffix}"
    if dest_name in seen:
        dest_name = f"{role_prefix}_{img.id}{resolved.suffix}"
    seen.add(dest_name)
    return dest_name


def _refuse_low_disk(exports_dir: Path, to_copy: list, card_files: list) -> None:
    """Refuse to start if the exports filesystem can't hold the archive.

    The colour card shots and their previews go into the archive too.
    """
    total_src = (sum(resolved.stat().st_size for _, resolved, _ in to_copy)
                 + sum(source.stat().st_size for source, _rel in card_files))
    free = shutil.disk_usage(exports_dir).free
    if free < total_src + FREE_SPACE_MARGIN:
        raise ExportError(
            "Not enough free space on the exports filesystem to build this archive.",
            detail={"reason": "low_disk", "needed_bytes": total_src + FREE_SPACE_MARGIN, "free_bytes": free},
        )


def _refuse_a_changed_collection(db, collection_id: int, gated_state: dict) -> None:
    """Refuse when the records' state is no longer the one the gate passed on.

    The payload is planned; nothing has been written yet. The bag is a
    statement about the state the gate passed on. A reviewer undoing an
    approval, or an operator retaking a record, in the time it took to
    resolve the files leaves a bag that claims a review that no longer
    stands, and so does a reorder or renumber, which would leave the record
    directories numbered in the old order beside a metadata.json carrying
    the new sequences. populate_existing() because a plain re-query returns
    the instances already in the identity map without refreshing their
    columns, which would compare the snapshot against itself.
    """
    rechecked = (
        db.query(Record)
        .options(joinedload(Record.images))
        .filter(Record.collection_id == collection_id)
        .populate_existing()
        .all()
    )
    # A record excluded since the gate leaves this set, so the states differ.
    now_state = _record_states(exported_records(rechecked))
    if now_state != gated_state:
        moved = sorted(
            set(gated_state) ^ set(now_state)
            | {rid for rid in set(gated_state) & set(now_state)
               if gated_state[rid] != now_state[rid]}
        )
        raise ExportError(
            "Cannot export: the collection changed while the archive was being "
            f"assembled ({len(moved)} record(s) affected). Try again.",
            detail={"blocking_record_ids": moved},
        )


def _bag_blobs(db, collection, project, records, timestamp: str, card_sets: list) -> list:
    """[(bytes, name)] of the bag's generated files: metadata.json, and the filtered manifest when there is one."""
    metadata_payload = _metadata_payload(collection, project, records, timestamp)
    from app.core import colour_card
    metadata_payload["colour_card"] = {"status": colour_card.status(db, collection), "sets": card_sets}
    blobs = [(json.dumps(metadata_payload, indent=2, ensure_ascii=False).encode("utf-8"), "metadata.json")]
    manifest_blob = _filtered_manifest_blob(db, collection, records)
    if manifest_blob:
        blobs.append((manifest_blob, "metadata/manifest.jsonl"))
    return blobs


def _colour_card_payload(db, collection) -> tuple:
    """([(source, `calibration/<name>`)], sets for metadata.json) of the volume's taken colour card shots.

    Each shot and its RAW preview must be on disk with the sha256 its row took
    when it was written; otherwise the export is refused, as for a page.
    """
    from app.core import colour_card
    from app.core.paths import CALIBRATION_DIR

    files, sets, missing, mismatched = [], {}, [], []
    for card_set, shot in colour_card._taken_shots(db, collection.id):
        entry = sets.setdefault(card_set.id, {
            "number": card_set.number, "capture_mode": card_set.capture_mode,
            "completed_at": card_set.completed_at.isoformat() if card_set.completed_at else None, "shots": []})
        entry["shots"].append(_colour_card_shot_entry(shot))
        for stored, name, sha in ((shot.file_path, shot.filename, shot.sha256),
                                  (shot.preview_path, shot.preview_filename, shot.preview_sha256)):
            if not stored:
                continue
            problem, resolved = _check_colour_card_file(stored, sha)
            if problem == "missing":
                missing.append(shot.id)
            elif problem == "mismatched":
                mismatched.append(shot.id)
            else:
                files.append((resolved, f"{CALIBRATION_DIR}/{name}"))
    if missing:
        raise ExportError(f"{len(set(missing))} colour card shot(s) are missing from disk.",
                          detail={"reason": "missing_colour_card_files",
                                  "missing_colour_card_shot_ids": sorted(set(missing))})
    if mismatched:
        raise ExportError(f"{len(set(mismatched))} colour card shot(s) fail their checksum (possible corruption).",
                          detail={"reason": "checksum_mismatch",
                                  "mismatched_colour_card_shot_ids": sorted(set(mismatched))})
    return files, list(sets.values())


def _colour_card_shot_entry(shot) -> dict:
    """A colour card shot as metadata.json lists it."""
    return {
        "camera_index": shot.camera_index, "role": shot.role, "capture_id": shot.capture_id,
        "filename": shot.filename, "sha256": shot.sha256, "preview_filename": shot.preview_filename,
        "preview_sha256": shot.preview_sha256, "rotate_deg": shot.rotate_deg,
        "captured_at": shot.captured_at.isoformat() if shot.captured_at else None, "settings": shot.settings}


def _check_colour_card_file(stored: str, sha) -> tuple:
    """("missing", None), ("mismatched", None) or (None, resolved path) for one stored colour card file.

    Missing when it is outside the storage roots or not a file; mismatched
    when its row has a sha256 and the bytes on disk differ from it.
    """
    import hashlib

    resolved = resolve_within_storage(stored)
    if resolved is None or not resolved.is_file():
        return "missing", None
    h = hashlib.sha256()
    with open(resolved, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    if sha and h.hexdigest() != sha:
        return "mismatched", None
    return None, resolved


def _fixity_gate(images) -> None:
    """Refuse to bag bytes that no longer match their capture-time sha256, or that cannot be checked.

    Raises ExportError with reason "checksum_mismatch" when a file's bytes
    differ from its capture record's, and otherwise with reason
    "checksum_unresolved" when a captured image (its capture id has a
    capture record in some manifest) has no checksum that can be resolved,
    naming each such image's id, capture id and stored path. Images with no
    capture record (uploads) pass unchecked.
    """
    found = verify_images_against_manifest(images)
    mismatches = [m for m in found if m["reason"] == "mismatch"]
    unresolved = [m for m in found if m["reason"] == "unresolved"]
    if mismatches:
        raise ExportError(
            f"{len(mismatches)} file(s) fail their capture-time checksum (possible corruption).",
            detail={"reason": "checksum_mismatch", "mismatched_image_ids": [m["record_image_id"] for m in mismatches], "mismatches": mismatches},
        )
    if unresolved:
        ids = [m["record_image_id"] for m in unresolved]
        raise ExportError(
            f"{len(unresolved)} captured file(s) have no capture-time checksum that can be found, "
            f"so their fixity cannot be checked: image(s) {', '.join(str(i) for i in ids)}.",
            detail={"reason": "checksum_unresolved", "unresolved_image_ids": ids,
                    "unresolved": [{"record_image_id": m["record_image_id"], "capture_id": m["capture_id"],
                                    "file_path": m["file_path"]} for m in unresolved]},
        )


def _source_error(collection_id: int, to_copy, source: Path, error: OSError) -> ExportError:
    """The ExportError for a planned source that is gone or could not be read.

    A missing file is the collection changing under the export, reported as
    the status re-check reports it. Any other error reading it is reported as
    unreadable files, which on this appliance most often means the storage
    drive. The path and the OS error go to the log.
    """
    record_ids = sorted({img.record_id for _, resolved, img in to_copy if str(resolved) == str(source)})
    if isinstance(error, FileNotFoundError):
        logger.warning(f"Export of collection {collection_id}: source file gone before it was read: {source}")
        return ExportError(
            "Cannot export: the collection changed while the archive was being "
            f"assembled ({len(record_ids)} record(s) affected). Try again.",
            detail={"blocking_record_ids": record_ids},
        )
    logger.error(f"Export of collection {collection_id}: source file could not be read: {source}: {error}")
    return ExportError(
        "Cannot export: some image files could not be read. Check the storage drive, then try again.",
        detail={"reason": "read_error", "blocking_record_ids": record_ids},
    )


def _metadata_payload(collection, project, records, timestamp) -> dict:
    return {
        "schema_version": METADATA_SCHEMA_VERSION,
        "exported_at": timestamp,
        "collection": {
            "id": collection.id,
            "name": collection.name,
            "description": collection.description,
            "collection_type": collection.collection_type,
            "archival_metadata": collection.archival_metadata,
            "created_by": collection.created_by,
            "created_at": collection.created_at.isoformat() if collection.created_at else None,
        },
        "project": {"id": project.id, "name": project.name} if project else None,
        "records": [
            {
                "id": r.id, "sequence": r.sequence, "title": r.title, "description": r.description,
                "author": r.author, "date": r.date, "status": r.status,
                # capture_mode is the only record of whether an item was shot
                # as one image or as an L+R pair, and a receiving institution
                # needs that to read the images (NEH-259).
                "capture_mode": r.capture_mode, "created_by": r.created_by,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "images": [
                    {
                        "id": img.id, "filename": img.filename, "role": img.role, "sequence": img.sequence,
                        "format": img.format, "resolution_width": img.resolution_width,
                        "resolution_height": img.resolution_height, "file_size": img.file_size,
                        "rotate_deg": img.rotate_deg,
                    }
                    for img in r.images if img.is_current
                ],
            }
            for r in records
        ],
    }


def _filtered_manifest_blob(db, collection, records):
    """The capture records of this collection's current images, from every capture manifest of its space.

    The records are found the way the fixity gate finds checksums
    (app.core.integrity): in any manifest under the active projects root,
    the project's or the volume's own, so a volume migrated into its stem
    layout, whose earlier captures are recorded in its project's manifest
    and later ones in `<stem>/metadata/manifest.jsonl`, has all of them in
    its bag. A capture whose record in the volume's own manifest names only
    files under the volume takes that record (an adopted volume's copies:
    integrity.capture_record_lines). Relocation records are the appliance's
    own bookkeeping of files renamed after capture; the bag names its files
    itself, so only the capture records go into it.
    """
    capture_ids = {img.capture_id for rec in records for img in rec.images if img.is_current and img.capture_id}
    if not capture_ids:
        return None
    # Only the manifests of the volume's own space are read
    # (app.core.testing_space.manifest_space), whatever capture ids its
    # images carry: a real volume's bag never holds a testing capture's line.
    from app.core.testing_space import manifest_filter
    projects_dir = config.settings.projects_dir.resolve()
    own = projects_dir / collection.filename_stem if collection.filename_stem else None
    kept = capture_record_lines(projects_dir, capture_ids, volume_root=own,
                                include=manifest_filter(db, bool(collection.testing), projects_dir))
    return ("\n".join(kept) + "\n").encode("utf-8") if kept else None


def exports_of(exports_dir: Path, collection_id: int, created_at) -> list:
    """The collection's export zips, newest first: those named for its id and made no earlier than it was created.

    A zip's name carries the collection's id and the time it was made
    (`collection_<id>_<YYYYmmddTHHMMSSZ>.zip`). A database restored from an
    earlier dump gives the ids taken since to the next collections, and the
    exports directory keeps the zips of the earlier collection under that id;
    one made before this collection was created is not its export. The time
    in the name has whole seconds, so the creation time is compared to the
    second.
    """
    created = created_at if created_at.tzinfo is not None else created_at.replace(tzinfo=timezone.utc)
    created = created.astimezone(timezone.utc).replace(microsecond=0)
    prefix = f"collection_{int(collection_id)}_"
    out = []
    for path in exports_dir.glob(f"{prefix}*.zip"):
        try:
            made = datetime.strptime(path.name[len(prefix):-len(".zip")], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if made >= created:
            out.append(path)
    return sorted(out, reverse=True)


def _prune_exports(exports_dir: Path, collection_id: int, keep: int = EXPORT_KEEP) -> None:
    """Keep the newest `keep` zips for this collection; delete older zips and any
    stale .part files left by an interrupted export."""
    for part in exports_dir.glob(f"collection_{collection_id}_*.zip.part"):
        part.unlink(missing_ok=True)
    zips = sorted(exports_dir.glob(f"collection_{collection_id}_*.zip"), reverse=True)
    for old in zips[keep:]:
        try:
            old.unlink()
        except OSError:
            logger.warning(f"Could not prune old export {old}")
