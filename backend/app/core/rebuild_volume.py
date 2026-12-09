"""Rebuild a volume from paired JPGs captured outside Captua, whose masters are already in the bucket.

    python -m app.core.rebuild_volume <stem> <bundle dir> [--apply]

For volumes digitised before Captua with two cameras, one per page of each
opening: within each delivery, image 2k-1 is the right-hand page and image 2k
the left-hand page of one opening, taken by one press. The masters were
copied server-side into the bucket under contract names, at
`<tenant>/<stem>/captures/<stem>-img_<nnnn>_c<n>.jpg`, and never come to the
card. This command gives an empty volume the records it would have had if
Captua had captured those openings, one dual record per pair, as
app.api.cameras_capture.trigger_dual_capture writes one, a single record for an
image left without a partner, and a dual record with one image for an
opening only one camera photographed, with each master stored offsite and
freed from birth, so the volume can be handed over, reviewed in Fisqua and its rejected
pages retaken from the unit like any other.

The bundle is a directory with

* `plan.json`: `{"stem", "counterAfter", "indexOffset", "records": [...]}`,
  each record with `ordinal` (its position: its sequence), `captureId`,
  `pairId`, `mode` (`dual` or `single`), `capturedAt`, `capturedAtSource`
  and `images`, each image with `volumeOrder`, `filename`, `role` and
  `rotateDeg`. It decides records, names, ids, dates, roles and rotation.
  `indexOffset` K, a whole number from 0 to MAX_CAPTURE_NUMBER, is 0 when
  absent: a record's file name index `<nnnn>` is its ordinal + K. A volume
  rebuilt for the first time has none. A volume whose earlier records were
  deleted to be rebuilt again takes the highest number they used, so the new
  files are numbered after the old ones and no key in the bucket is named
  twice; the records' sequences are still 1 to N. A dual record has one `left` image named
  `<stem>-img_<nnnn>_c0.jpg` (camera 0, the even image) and one `right`
  image named `..._c1.jpg` (camera 1, the odd image), and its filename
  index `<stem>-img_<nnnn>` as its pair id, as capture gives a dual capture
  one (capture.service.dual_capture_image); a single record has one
  `single` image named `..._c0.jpg`, and a null pair id. A dual record may
  also carry `missingSide`, `left` or `right`: the page of the opening
  that was never photographed. It then has exactly one image, the other
  page: the `right` image `_c1` when the left is missing, the `left` image
  `_c0` when the right is missing, with its filename index as its pair id
  as any dual record. The record is written with records.missing_side set,
  which makes it pending (app.core.recapture_turn) until a dual retake
  writes both pages. No other record carries `missingSide`.
* `images.jsonl`: one line per source image, with `volumeOrder`,
  `sourceKey`, `bytes`, `sha256`, `sha1`, `width`, `height`, `format`, the
  EXIF facts and `thumbnail`, a path relative to the bundle to a ready 600px
  thumbnail, made upright (from the pixels rotated by the plan's rotateDeg)
  as app.core.thumbnail makes one, and copied as it is. It decides bytes,
  digests, size and thumbnails. A line may also carry `sourceBucket`, the
  bucket its sourceKey is in, one of SOURCE_BUCKETS; a line without one
  names `zasqua-transition`, so a bundle written before the field existed
  reads as it did.

`rotateDeg` is authoritative: a camera pointing straight down cannot tell
which way is up, so the EXIF Orientation the cameras wrote is close to
random, and each camera has one fixed rotation, verified by eye. It means,
as everywhere in Captua (capture.camera.recorded_rotation), the clockwise
degrees that display the image upright from the pixels as the camera wrote
them. The EXIF Orientation is recorded as provenance only.

The bundle is refused when the two files do not name the same images; when a
volumeOrder, a file name, a capture id, a pair id or an ordinal repeats; when
a dual record does not have exactly one `left` image named `_c0` and one
`right` image named `_c1` for its file name index, or a pair id other than its
filename index (a UUID included); when a dual record's `missingSide` is
neither absent, null, `left` nor `right`, or it misses a side and does not
have exactly one image, on the other side, named for that side's camera;
when a single record carries a `missingSide`, does not have exactly
one `single` image named `_c0`, or has a pair id; when a rotateDeg is not 0, 90, 180 or 270; when the ordinals are not 1
to N; when indexOffset is present and not a whole number from 0 to
MAX_CAPTURE_NUMBER (null included); when a sourceBucket is not one of SOURCE_BUCKETS; or when a sourceKey
repeats. The plan shape of 0.1, one entry per image, is not read: no unit
ran it but the bench.

Nothing is written unless every precondition holds:

* the volume with the stem exists, is in a project, and has no records, no
  images and a capture counter of at most indexOffset: 0 for a volume never
  captured, up to K for one whose earlier records were deleted, the volume
  row kept with its counter. A rerun finds the counter an earlier
  run raised: equal to counterAfter, with records that run made, each
  whole, and nothing else; or above it, when an operator has captured into
  the volume since, and then each record not of the bundle must carry
  numbers above counterAfter (a counter above indexOffset and below
  counterAfter is refused);
* offsite is configured (a remote and a valid tenant);
* a fresh listing of `<tenant>/<stem>/captures/` (a listing: the unit's key
  cannot read) shows every planned key, both files of each pair, with the
  planned SHA1 and size;
* `counterAfter` is at least indexOffset plus the number of records, the
  highest planned file name index;
* no planned master is on the card, no other offsite row holds a planned
  key, no image elsewhere carries a planned capture id, and the volume's
  manifest holds no capture but this bundle's, those numbered above
  counterAfter, and, with an indexOffset, those whose files are all
  numbered from 1 to indexOffset and whose capture id no image on the unit
  carries: the lines of the records the rebuild replaced, which the
  append-only manifest keeps as history.

An applied run holds an flock on `<stem>/metadata/.rebuild.lock` from its
checks to its end, and refuses to start while another run holds it.

With `--apply`, the counter is first raised to counterAfter
(app.core.capture_counter.raise_capture_counter), so a capture into the
volume during the run takes counterAfter + 1 and never a planned number. A
capture that landed between the checks and the raise has taken a planned
number; the counter the raise found then differs from the one the checks
read, and the run stops before any record is written. Then each record, in
ordinal order, is written whole or not at all:

1. its images' thumbnails are copied to `<stem>/thumbnails/<uuid hex>_thumb.jpg`;
2. one capture line is appended to `<stem>/metadata/manifest.jsonl`, of the
   shape capture writes (capture.manifestHandler.CaptureRecord), with the
   record's capture id and pair id, one file per image (its role, path,
   bytes, sha256 and rotation), `cameras: []`, `timestamp_utc` from
   capturedAt and a `provenance` object: `rebuiltFrom`, naming for each
   file the source object (its bucket and key) and its EXIF Orientation,
   `capturedAtSource`, and `missingSide` for a record that misses a side
   (its line lists its one file);
   a rerun does not append a line a capture id already has;
3. in one transaction, the record (dual or single, captured, sequence =
   ordinal, whatever the indexOffset, missing_side as planned), its images (the canonical paths of the absent masters, each
   master freed with the listed size, the shared capture id and pair id,
   each image's role and rotation) and a verified offsite row per image at
   the planned key with the planned SHA1, committed through
   app.core.image_upload_rows._claim, the path adopt-map writes its rows by;
4. after that commit, one line per image in
   `<stem>/metadata/offsite-freed-<UTC>.jsonl`, as mark-freed writes it,
   with `method: "rebuild"`.

A failure before the commit removes the record's thumbnails and rolls the
transaction back; the manifest line stays, as a capture's does, since the
manifest is append-only. Then any record not of the bundle (a capture
taken during the run, whose sequence a later record may have taken too) is
moved after the last record, keeping its order (_resequence_others), and one
system log event, `volume_rebuilt`, records the counts. Each record is left
`captured`: the operator hands the volume over.

A rerun skips each record whose capture id already has images in the
volume, once they agree with the plan and the bundle in every field
_differences compares, writes the freed lines an interruption lost, and
copies a thumbnail again from the bundle if its file is missing.

The operator must not promote (hand over) the volume, nor free or restore
it, until a run reports it complete: its images reach Fisqua, and its freed
state the card, only as the run writes them.

Locks: each record's transaction takes the volume's row (locked_volume_query),
as a capture does before it adds a record, and then, in _claim, the row of
the record it has just inserted. No other transaction can see that record
before the commit, so no other path can hold or wait on its lock, and the
record-before-volume order of paths that lock existing records is not
crossed. No database transaction stays open across the listing or a file copy.

Deleting a volume's records before a rebuild with an indexOffset (not done
here) leaves their offsite rows, each keeping its key with record_image_id
set NULL (offsite_objects' ON DELETE SET NULL), their capture lines in the
manifest, and their offsite-freed lines. None blocks the run when K is at
least the highest number the old records used: their keys then carry numbers
1 to K, and the planned ones K + 1 on.

A rebuilt volume whose pages an administrator has since exchanged
(app.core.page_exchange) holds the other role on every image, missing side
and colour card shot than the plan gives, and its manifest holds a
`role_exchange` line that this command does not read. A run on such a volume
reports each record as differing in its images (`images`, or
`<role>.<field>`) and refuses to treat it as done. The run is not repeated
on a volume after its pages are exchanged.

This module holds the run (rebuild_volume, main), its checks and the writing
of each record. The bundle, its checks, the Planned records and images and
RebuildRefused and RebuildFailed are in rebuild_volume_bundle; what is
already on the unit, and which planned records are done, in
rebuild_volume_state.

Its tests are in backend/tests/unit (test_rebuild_volume.py,
test_rebuild_volume_refusals.py); run them with pytest from backend/.

Version: 0.5.0
"""

import argparse
import json
import logging
import os
import re
import shutil
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.catalogue_backup import VerificationUnavailable
from app.core.paths import CAPTURES_DIR, METADATA_DIR, THUMBNAILS_DIR
from app.core.stored_names import DETAIL_VOLUME_ID
from app.core.rebuild_volume_bundle import (
    Planned, RebuildFailed, RebuildRefused, _all_images, _index_offset, load_bundle,
)
from app.core.rebuild_volume_state import _done, _freed_keys, _line_differences, _manifest_captures

logger = logging.getLogger(__name__)

CATEGORY = "system"
REBUILT_ACTION = "volume_rebuilt"
FREED_METHOD = "rebuild"



def _capture_number(stem: str, name) -> Optional[int]:
    """The `<nnnn>` of a file named `<stem>-img_<nnnn>_c<n>.<ext>`, or None."""
    m = re.match(rf"^{re.escape(stem)}-img_(\d+)_c\d+\.[A-Za-z0-9]+$", name or "")
    return int(m.group(1)) if m else None


def _captures_since_raise(stem: str, others: List[dict], counter_after: int, counter: int) -> bool:
    """Whether every record not of this bundle is a capture taken after the run raised the counter.

    Such a record has images, carries no planned capture id, and each of its
    images is named with a number above counterAfter and at most the counter
    now. An operator may capture into the volume while it is rebuilt; since
    the counter is raised before the first record, those captures take
    counterAfter + 1 and on, and a rerun leaves them where they are.
    """
    for o in others:
        if not o["filenames"]:
            return False
        for name in o["filenames"]:
            n = _capture_number(stem, name)
            if n is None or not counter_after < n <= counter:
                return False
    return True


def _capture_ids_held(db: Session, capture_ids: List[str]) -> set:
    """The capture ids of `capture_ids` that an image on the unit, in any volume, still carries."""
    from app.models.record import RecordImage

    held = set()
    for start in range(0, len(capture_ids), 500):
        held |= {cid for (cid,) in db.query(RecordImage.capture_id).filter(
            RecordImage.capture_id.in_(capture_ids[start:start + 500]))}
    db.commit()
    return held


def _resequence_others(db: Session, volume_id: int, planned: List[Planned]) -> List[dict]:
    """Move the volume's records not of this bundle after its last record, keeping their order.

    A capture taken during the run took the sequence after the highest
    then in the volume, which a record rebuilt later in the run may also take
    (each record's sequence is its ordinal). Fisqua refuses a volume in
    which two records share a sequence, and a capture taken after the
    rebuilt records belongs after them. Only sequences change; no file is
    renamed, as in a renumber (app.core.record_sequence). The records are
    locked in id order, then the volume's row, through
    record_sequence.lock_volume_records, as every path that rewrites a
    volume's order does. Records already after the last rebuilt record, in
    distinct sequences, are left as they are.
    """
    from app.core.record_sequence import VolumeChangedError, lock_volume_records
    from app.models.record import RecordImage

    ids = {p.capture_id for p in planned}
    last = max(p.ordinal for p in planned)
    try:
        # The records in id order, then the volume's row, with the set read
        # again under the row: no record can join the volume until the commit.
        _, records = lock_volume_records(db, volume_id)
    except VolumeChangedError as exc:
        db.rollback()
        raise RebuildFailed("records kept being added to the volume while its order was being fixed; every "
                            "record is written, and a rerun of the same command fixes the order") from exc
    record_ids = [r.id for r in records]
    ours = set()
    for start in range(0, len(record_ids), 500):
        ours |= {rid for (rid,) in db.query(RecordImage.record_id).filter(
            RecordImage.record_id.in_(record_ids[start:start + 500]), RecordImage.capture_id.in_(ids))}
    others = [r for r in records if r.id not in ours]  # in listing order
    sequences = [r.sequence for r in others]
    if all(s is not None and s > last for s in sequences) and len(set(sequences)) == len(sequences):
        db.commit()
        return []
    moved = []
    for n, rec in enumerate(others, start=last + 1):
        if rec.sequence != n:
            moved.append({"record_id": rec.id, "from": rec.sequence, "to": n})
            rec.sequence = n
    db.commit()
    return moved


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def _fsync_dir(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _recopy_thumbnail(src: Path, dest: Path) -> None:
    """Copy a bundle thumbnail to the name its row already gives, flushed to disk."""
    part = dest.with_name(dest.name + ".part")
    try:
        shutil.copyfile(src, part)
        with open(part, "rb") as fh:
            os.fsync(fh.fileno())
        os.replace(part, dest)
        _fsync_dir(dest.parent)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def _copy_thumbnail(src: Path, dest_dir: Path) -> Path:
    """Copy a bundle thumbnail to `dest_dir/<uuid4 hex>_thumb.jpg`, flushed to disk, as generate_thumbnail names one."""
    dest = dest_dir / f"{uuid.uuid4().hex}_thumb.jpg"
    try:
        shutil.copyfile(src, dest)
        with open(dest, "rb") as fh:
            os.fsync(fh.fileno())
        _fsync_dir(dest_dir)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return dest

def _capture_line(p: Planned, project_name: str) -> str:
    """The record's capture line: capture's own record shape, one file per image, no camera, the sources named."""
    from capture.manifestHandler import CaptureFile, CaptureRecord

    record = CaptureRecord(
        capture_id=p.capture_id,
        project_name=project_name,
        pair_id=p.pair_id,
        timestamp_utc=p.captured_at.isoformat(),
        files=[CaptureFile(role=img.role, relative_path=f"{CAPTURES_DIR}/{img.filename}", bytes=img.size,
                           mimetype="image/jpeg", sha256=img.sha256, rotate_deg=img.rotate_deg)
               for img in p.images],
        cameras=[],
    ).to_dict()
    record["provenance"] = {
        "rebuiltFrom": [{"role": img.role, "bucket": img.source_bucket, "key": img.source_key,
                         "exifOrientation": img.exif_orientation} for img in p.images],
        "capturedAtSource": p.captured_at_source,
    }
    if p.missing_side is not None:
        record["provenance"]["missingSide"] = p.missing_side
    return json.dumps(record, ensure_ascii=False)



def _freed_entry(image_id: int, record_id: int, file_path: str, key: str, sha1: str, size: int,
                 at: datetime) -> dict:
    """The freed manifest line, in mark-freed's shape (offsite_free._Object.entry), with method `rebuild`."""
    from app.core.offsite_free import _Object

    obj = _Object(image_id, record_id, "capture", file_path, Path(file_path), key, sha1)
    entry = obj.entry(bytes=size, sha1=sha1)
    # A DateTime column gives a naive value back (SQLite, and Postgres's
    # timestamp without time zone); it holds UTC, as written.
    entry["freed_at"] = (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).isoformat()
    entry["method"] = FREED_METHOD
    return entry


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

def _offsite_tenant() -> str:
    from app.core import config
    from app.core.image_upload_keys import ImageUploadMisconfigured, configured_tenant

    if not config.settings.OFFSITE_REMOTE.strip():
        raise RebuildRefused("offsite is not configured on this unit: CAPTUA_OFFSITE_REMOTE is empty")
    try:
        tenant = configured_tenant()
    except ImageUploadMisconfigured as exc:
        raise RebuildRefused(f"offsite is misconfigured: {exc}") from exc
    if tenant is None:
        raise RebuildRefused("offsite is not configured on this unit: CAPTUA_OFFSITE_TENANT is empty")
    return tenant

def _listing_problems(planned: List[Planned], keys: Dict[str, str]) -> tuple:
    """({key: listed size}, [problems]) from one fresh listing of every planned key, both files of each pair."""
    from app.core.offsite_free import _listings

    try:
        listed = _listings(keys[img.filename] for _, img in _all_images(planned))
    except VerificationUnavailable as exc:
        raise RebuildRefused(f"the bucket listing did not answer, so nothing was written: {exc}") from exc
    sizes, problems = {}, []
    for p, img in _all_images(planned):
        key = keys[img.filename]
        info = listed.get(key)
        base = {"ordinal": p.ordinal, "volumeOrder": img.volume_order, "key": key}
        if info is None or not info.present:
            problems.append({**base, "reason": "not_in_bucket"})
        elif info.sha1 is None:
            problems.append({**base, "reason": "listed_without_sha1"})
        elif info.sha1 != img.sha1:
            problems.append({**base, "reason": "bucket_sha1_differs", "listed_sha1": info.sha1,
                             "expected_sha1": img.sha1})
        elif info.size is None:
            problems.append({**base, "reason": "listed_without_size"})
        elif info.size != img.size:
            problems.append({**base, "reason": "bucket_size_differs", "listed_bytes": info.size,
                             "expected_bytes": img.size})
        else:
            sizes[key] = info.size
    return sizes, problems



LOCK_NAME = ".rebuild.lock"


class _volume_lock:
    """An exclusive flock on `<stem>/metadata/.rebuild.lock` for a whole applied run, or RebuildRefused.

    Two runs on one volume would each pass the checks against the other's
    partial work. The lock is advisory and per volume; the kernel releases
    it when the process ends, however it ends. The file is removed when the
    run ends; one a killed run left stays in `metadata/` until the next run
    takes and removes it.
    """

    def __init__(self, volume_dir: Path, stem: str):
        self.path = volume_dir / METADATA_DIR / LOCK_NAME
        self.stem = stem
        self.fd = None

    def __enter__(self):
        import fcntl

        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(5):
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                raise RebuildRefused(f"another rebuild of volume {self.stem!r} is running "
                                     f"(it holds {self.path}); wait for it to finish")
            try:
                same = os.fstat(fd).st_ino == os.stat(self.path).st_ino
            except FileNotFoundError:
                same = False
            if same:  # not a file an ending run removed after this one opened it
                self.fd = fd
                return self
            os.close(fd)
        raise RebuildRefused(f"could not take the rebuild lock {self.path}")

    def __exit__(self, *exc):
        try:
            self.path.unlink(missing_ok=True)
        finally:
            os.close(self.fd)
        return False


def rebuild_volume(db: Session, stem: str, bundle_dir: str, *, apply: bool = False) -> dict:
    """Rebuild the empty volume `stem` from the bundle (module header). Raises RebuildRefused, RebuildFailed."""
    from app.core.storage_ops import resolve_project
    from app.models.volume import Volume
    from capture.project_manager import projects_root, volume_root

    stem = (stem or "").strip()
    volume = db.query(Volume).filter(Volume.filename_stem == stem).one_or_none() if stem else None
    if volume is None:
        db.rollback()
        raise RebuildRefused(f"no volume has the file name stem {stem!r}")
    from app.core.adopt_journal import journal_names_volume

    if journal_names_volume(volume.id):
        db.rollback()
        raise RebuildRefused(f"an unfinished adoption names the volume {stem!r}; restart the backend to finish "
                             "or undo it first")
    db.commit()
    counter_after, planned = load_bundle(bundle_dir, stem)
    offset = _index_offset(planned)
    if counter_after < offset + len(planned):
        if offset:
            raise RebuildRefused(f"plan.json's counterAfter {counter_after} is below its indexOffset {offset} "
                                 f"plus its number of records {len(planned)}, its highest file name index")
        raise RebuildRefused(f"plan.json's counterAfter {counter_after} is below its number of records "
                             f"{len(planned)}, its highest ordinal")
    tenant = _offsite_tenant()

    volume = db.get(Volume, volume.id)
    if volume is None or volume.filename_stem != stem:
        db.rollback()
        raise RebuildRefused(f"no volume has the file name stem {stem!r}")
    project = resolve_project(db, volume)
    if project is None:
        db.rollback()
        raise RebuildRefused(f"volume {stem!r} is not in a project, and a capture names its project")
    volume_id, project_name = volume.id, project.name
    db.commit()

    from app.core.storage_override import StorageUnavailableError

    try:
        root = projects_root()
    except StorageUnavailableError as exc:
        raise RebuildRefused(str(exc)) from exc
    volume_dir = volume_root(stem, root)
    args = dict(stem=stem, bundle_dir=bundle_dir, counter_after=counter_after, planned=planned, tenant=tenant,
                volume_id=volume_id, project_name=project_name, root=root, volume_dir=volume_dir)
    if not apply:
        return _run(db, apply=False, **args)
    with _volume_lock(volume_dir, stem):
        return _run(db, apply=True, **args)

def _run(db: Session, *, apply: bool, stem: str, bundle_dir: str, counter_after: int, planned: List[Planned],
         tenant: str, volume_id: int, project_name: str, root: Path, volume_dir: Path) -> dict:
    """The checks on the unit, then (with `apply`) the writes; under _volume_lock when applied."""
    from app.core.image_upload_keys import capture_key
    from app.models.volume import Volume

    # Read again here: an applied run reads it under the volume's lock file.
    counter_before = db.query(Volume.capture_counter).filter(Volume.id == volume_id).scalar()
    db.commit()
    keys = {img.filename: capture_key(tenant, stem, img.filename) for _, img in _all_images(planned)}
    paths = {img.filename: str(volume_dir / CAPTURES_DIR / img.filename) for _, img in _all_images(planned)}

    # The counter is raised to counterAfter before the first record, so it is
    # at most the indexOffset (0 without one) before any run, counterAfter
    # after one, or above it by the captures an operator has taken into the
    # volume since. counterAfter is above the offset (rebuild_volume).
    offset = _index_offset(planned)
    in_manifest = _manifest_captures(volume_dir)
    done, others, differ = _done(db, volume_id, planned, keys, paths, in_manifest)
    if differ:
        raise RebuildRefused(f"{len(differ)} record(s) an earlier run wrote differ from the plan and the bundle; "
                             "a record is never skipped as done unless it agrees with them", differ)
    _check_counter(stem, counter_before, counter_after, offset, done, others)

    todo = [p for p in planned if p.capture_id not in done]
    todo_images = _all_images(todo)
    _check_not_on_card(todo_images, paths)
    _check_not_recorded(db, todo, todo_images, keys)
    _check_manifest_lines(db, stem, planned, in_manifest, done, counter_before, counter_after, offset)

    sizes, problems = _listing_problems(planned, keys)
    if problems:
        raise RebuildRefused(f"the bucket does not hold {len(problems)} planned object(s) as planned", problems)

    report = {"filename_stem": stem, "volume_id": volume_id, "bundle": str(bundle_dir),
              "applied": apply, "records": len(planned), "images": len(_all_images(planned)),
              "index_offset": offset,
              "created": [], "skipped": [],
              "counter_before": counter_before, "counter_after": max(counter_before, counter_after),
              "freed_bytes": sum(sizes[keys[img.filename]] for _, img in todo_images), "manifest": None,
              "resequenced": [], "thumbnails_recopied": [
                  d["thumbnail_path"] for p in planned if p.capture_id in done
                  for d in done[p.capture_id]["images"].values() if d["thumbnail_missing"]]}
    for p in planned:
        if p.capture_id in done:
            report["skipped"].append({"ordinal": p.ordinal, "mode": p.mode, "capture_id": p.capture_id,
                                      "record_id": done[p.capture_id]["record_id"]})
    if not apply:
        report["created"] = [{"ordinal": p.ordinal, "mode": p.mode, "capture_id": p.capture_id,
                              "pair_id": p.pair_id, "missing_side": p.missing_side, "files": _files(p, keys)}
                             for p in todo]
        return report

    _apply(db, report, stem=stem, counter_before=counter_before, counter_after=counter_after, planned=planned,
           todo=todo, done=done, volume_id=volume_id, project_name=project_name, root=root, volume_dir=volume_dir,
           keys=keys, paths=paths, sizes=sizes, in_manifest=in_manifest)
    return report


def _files(p: Planned, keys: Dict[str, str]) -> List[dict]:
    """The files of a planned record, as the report lists them."""
    return [{"volume_order": img.volume_order, "filename": img.filename, "role": img.role,
             "key": keys[img.filename], "bytes": img.size} for img in p.images]


def _check_counter(stem: str, counter_before: int, counter_after: int, offset: int, done: dict,
                   others: list) -> None:
    """Refuse a counter no run of this bundle can have left, and records this bundle did not make."""
    if counter_before <= offset:
        if others or done:
            reason = "records_with_counter_0" if counter_before == 0 else "records_with_counter_within_offset"
            raise RebuildRefused(f"volume {stem!r} already has records this bundle did not make",
                                 others or [{"reason": reason, "records": len(done)}])
    elif counter_before == counter_after:
        if others:
            raise RebuildRefused(f"volume {stem!r} already has records this bundle did not make", others)
    elif counter_before > counter_after:
        # Captures taken since the raise; the manifest check below holds
        # every unplanned capture line to a number above counterAfter too.
        if others and not _captures_since_raise(stem, others, counter_after, counter_before):
            raise RebuildRefused(f"volume {stem!r} already has records this bundle did not make", others)
    else:
        first = ("a volume that has never captured" if not offset
                 else f"an emptied volume whose counter is at most its indexOffset {offset}")
        raise RebuildRefused(f"the capture counter of volume {stem!r} is {counter_before}; a rebuild needs "
                             f"{first}, or one an earlier run raised to {counter_after}", others)


def _check_not_on_card(todo_images: List[tuple], paths: Dict[str, str]) -> None:
    on_card = [{"ordinal": p.ordinal, "volumeOrder": img.volume_order, "path": paths[img.filename],
                "reason": "master_on_card"} for p, img in todo_images if Path(paths[img.filename]).exists()]
    if on_card:
        raise RebuildRefused("a planned master is already on the card", on_card)


def _check_not_recorded(db: Session, todo: List[Planned], todo_images: List[tuple], keys: Dict[str, str]) -> None:
    """Refuse a planned key an offsite row holds, or a planned capture id an image on the unit carries."""
    from app.models.offsite_object import OffsiteObject
    from app.models.record import RecordImage

    held = {}
    todo_keys = [keys[img.filename] for _, img in todo_images]
    for start in range(0, len(todo_keys), 500):
        for row in db.query(OffsiteObject).filter(OffsiteObject.object_key.in_(todo_keys[start:start + 500])):
            held[row.object_key] = row.record_image_id
    used = {}
    todo_ids = [p.capture_id for p in todo]
    for start in range(0, len(todo_ids), 500):
        for image_id, cid in (db.query(RecordImage.id, RecordImage.capture_id)
                              .filter(RecordImage.capture_id.in_(todo_ids[start:start + 500]))):
            used[cid] = image_id
    db.commit()
    taken = ([{"ordinal": p.ordinal, "volumeOrder": img.volume_order, "key": keys[img.filename],
               "reason": "key_already_held", "held_by_image_id": held[keys[img.filename]]}
              for p, img in todo_images if keys[img.filename] in held]
             + [{"ordinal": p.ordinal, "capture_id": p.capture_id, "reason": "capture_id_in_use",
                 "image_id": used[p.capture_id]} for p in todo if p.capture_id in used])
    if taken:
        raise RebuildRefused("a planned key or capture id is already recorded on this unit", taken)


def _check_manifest_lines(db: Session, stem: str, planned: List[Planned], in_manifest: Dict[str, dict], done: dict,
                          counter_before: int, counter_after: int, offset: int) -> None:
    """Refuse a manifest line this bundle does not plan, and a planned line a failed commit left otherwise."""
    by_id = {p.capture_id: p for p in planned}
    held_ids = _capture_ids_held(db, [cid for cid in in_manifest if cid not in by_id]) if offset else set()
    stray = []
    for cid, entry in in_manifest.items():
        p = by_id.get(cid)
        if p is None:
            if not _unplanned_line_kept(stem, cid, entry, counter_before, counter_after, offset, held_ids):
                stray.append({"capture_id": cid, "reason": "manifest_capture_not_planned"})
        elif cid not in done and _line_differences(p, entry):
            # A line a failed commit left: the append-only manifest keeps it, so it must be the plan's.
            stray.append({"capture_id": cid, "ordinal": p.ordinal, "reason": "manifest_line_differs",
                          "fields": _line_differences(p, entry)})
    if stray:
        raise RebuildRefused(f"the manifest of volume {stem!r} holds captures this bundle does not plan", stray)


def _unplanned_line_kept(stem: str, cid: str, entry: dict, counter_before: int, counter_after: int, offset: int,
                         held_ids: set) -> bool:
    """Whether a manifest line of a capture the bundle does not plan may stay.

    A capture taken after an earlier run raised the counter (or one whose
    commit failed) carries a number above counterAfter. With an indexOffset,
    a line numbered at most the offset belongs to a record the rebuild
    replaces, deleted before it; the manifest is append-only and keeps it as
    history, once no image on the unit carries its capture id.
    """
    files = entry.get("files") or []
    numbers = [_capture_number(stem, Path(str(f.get("relative_path", ""))).name)
               for f in files if isinstance(f, dict)]
    numbered = bool(numbers) and all(n is not None for n in numbers)
    since_raise = counter_before >= counter_after and numbered and all(n > counter_after for n in numbers)
    replaced = (offset > 0 and numbered and all(1 <= n <= offset for n in numbers)
                and cid not in held_ids)
    return since_raise or replaced


def _apply(db: Session, report: dict, *, stem: str, counter_before: int, counter_after: int, planned: List[Planned],
           todo: List[Planned], done: dict, volume_id: int, project_name: str, root: Path, volume_dir: Path,
           keys: Dict[str, str], paths: Dict[str, str], sizes: Dict[str, int], in_manifest: Dict[str, dict]) -> None:
    """The writes of an applied run, into `report`: the counter's raise, then each record whole."""
    from app.core import audit
    from app.core.adopt_journal import journal_names_volume
    from app.core.offsite_free import _RunManifest
    from app.models.volume import Volume
    from capture.project_manager import ensure_volume_dirs

    # Again, just before the first change (the counter's raise): the check in rebuild_volume is as old as the
    # bundle's loading and the checks above, and an adoption that ran meanwhile may have kept its journal.
    if journal_names_volume(volume_id):
        db.rollback()
        raise RebuildRefused(f"an unfinished adoption names the volume {stem!r}; restart the backend to finish "
                             "or undo it first")

    _raise_counter(db, stem, counter_before, counter_after)
    _check_not_on_card(_all_images(todo), paths)
    ensure_volume_dirs(stem, root)
    report["thumbnails_recopied"] = []
    for p, img in _all_images(planned):
        d = done[p.capture_id]["images"][img.filename] if p.capture_id in done else None
        if d is not None and d["thumbnail_missing"]:
            _recopy_thumbnail(img.thumbnail, Path(d["thumbnail_path"]))
            report["thumbnails_recopied"].append(d["thumbnail_path"])
    freed_manifest = _RunManifest(stem, "freed", directory=volume_dir / METADATA_DIR)
    _write_lost_freed_lines(freed_manifest, planned, done, keys, volume_dir)

    for p in todo:
        created = _write_record(db, p, volume_id=volume_id, stem=stem, project_name=project_name,
                                keys=keys, paths=paths, sizes=sizes, volume_dir=volume_dir,
                                in_manifest=in_manifest)
        for img, image_id in zip(p.images, created["image_ids"]):
            freed_manifest.write(_freed_entry(image_id, created["record_id"], paths[img.filename],
                                              keys[img.filename], img.sha1, sizes[keys[img.filename]],
                                              created["freed_at"]))
        report["created"].append({"ordinal": p.ordinal, "mode": p.mode, "capture_id": p.capture_id,
                                  "pair_id": p.pair_id, "missing_side": p.missing_side, "files": _files(p, keys),
                                  "record_id": created["record_id"], "image_ids": created["image_ids"]})
    report["manifest"] = str(freed_manifest.path) if freed_manifest.path else None
    report["resequenced"] = _resequence_others(db, volume_id, planned)
    db.expire_all()
    report["counter_after"] = db.get(Volume, volume_id).capture_counter
    db.commit()
    audit.log_event(db, level="INFO", category=CATEGORY, action=REBUILT_ACTION, actor=None, subject=stem,
                    detail=(f"{DETAIL_VOLUME_ID}{volume_id} records={len(planned)} images={report['images']} "
                            f"created={len(report['created'])} skipped={len(report['skipped'])} "
                            f"freed_bytes={report['freed_bytes']} resequenced={len(report['resequenced'])} "
                            f"counter={counter_before}->{report['counter_after']}"))


def _raise_counter(db: Session, stem: str, counter_before: int, counter_after: int) -> None:
    """Raise the counter to counterAfter before the first record; refuse when a capture moved it meanwhile.

    Before the first record, so that a capture into the volume during the
    run takes counterAfter + 1 and never a planned number. A capture that
    landed between the checks and this raise took a planned number: the
    counter it left is not the one read above, and the run stops before
    any record is written. Only the raise itself is then committed, and
    the counter never decreases.
    """
    from app.core import capture_counter

    if counter_after > counter_before:
        raised = capture_counter.raise_capture_counter(db, stem, counter_after, apply=True)
        if raised["counter_before"] != counter_before:
            raise RebuildRefused(
                f"the capture counter of volume {stem!r} changed from {counter_before} to "
                f"{raised['counter_before']} while the run was being checked: a capture was taken into the "
                f"volume, under a number the bundle plans. No record was written; the counter is now "
                f"{counter_after}. Resolve that capture before running the command again.",
                [{"reason": "counter_changed", "read": counter_before, "found": raised["counter_before"]}])


def _write_lost_freed_lines(freed_manifest, planned: List[Planned], done: dict, keys: Dict[str, str],
                            volume_dir: Path) -> None:
    """Write the freed line of every done record's image whose line an earlier run lost."""
    already_freed = _freed_keys(volume_dir)
    for p, img in _all_images(planned):
        if p.capture_id in done and keys[img.filename] not in already_freed:
            d = done[p.capture_id]["images"][img.filename]
            freed_manifest.write(_freed_entry(d["image_id"], done[p.capture_id]["record_id"], d["file_path"],
                                              keys[img.filename], img.sha1, d["freed_bytes"], d["freed_at"]))


def _write_record(db: Session, p: Planned, *, volume_id: int, stem: str, project_name: str,
                  keys: Dict[str, str], paths: Dict[str, str], sizes: Dict[str, int], volume_dir: Path,
                  in_manifest: Dict[str, dict]) -> dict:
    """Write one record whole: its thumbnails, its manifest line, then its rows in one commit (module header)."""
    from app.core import image_upload_keys, image_upload_rows
    from app.core.volume_stem import locked_volume_query
    from app.models.offsite_object import OffsiteObject
    from app.models.record import Record, RecordImage
    from capture.manifestHandler import append_manifest_lines

    thumbs: List[Path] = []
    committed = False
    try:
        for img in p.images:
            thumbs.append(_copy_thumbnail(img.thumbnail, volume_dir / THUMBNAILS_DIR))
        if p.capture_id not in in_manifest:
            line = _capture_line(p, project_name)
            append_manifest_lines(volume_dir, [line])
            in_manifest[p.capture_id] = json.loads(line)

        volume = locked_volume_query(db, volume_id).first()
        if volume is None or volume.filename_stem != stem:
            db.rollback()
            raise RebuildFailed(f"volume {stem!r} changed while it was rebuilt; nothing more was written")
        at = datetime.now(timezone.utc)
        record = Record(
            # capture's own defaults for a capture without a title (app.api.cameras
            # trigger_capture and trigger_dual_capture)
            title=(f"{project_name} - Dual capture" if p.mode == "dual"
                   else f"{project_name} - {Path(p.images[0].filename).stem}"),
            volume_id=volume_id,
            sequence=p.ordinal,
            capture_mode=p.mode,
            missing_side=p.missing_side,
            created_at=p.captured_at,
        )
        db.add(record)
        db.flush()
        images = []
        for img, thumb in zip(p.images, thumbs):
            image = RecordImage(
                record_id=record.id,
                filename=img.filename,
                file_path=paths[img.filename],
                thumbnail_path=str(thumb),
                file_size=img.size,
                format=Path(img.filename).suffix.lower().lstrip("."),
                resolution_width=img.width,
                resolution_height=img.height,
                capture_id=p.capture_id,
                pair_id=p.pair_id,
                role=img.role,
                rotate_deg=img.rotate_deg,
                created_at=p.captured_at,
                master_freed_at=at,
                master_freed_bytes=sizes[keys[img.filename]],
            )
            db.add(image)
            db.flush()
            images.append(image)
        # Every image's offsite row but the last's is added here, and the
        # last's through _claim, which locks the record's row, reads that
        # image's state again under it and commits the whole record. The
        # state it compares names the record's volume, which every image of
        # the record shares.
        for img, image in zip(p.images[:-1], images[:-1]):
            db.add(OffsiteObject(record_image_id=image.id, kind="capture", object_key=keys[img.filename],
                                 local_sha1=img.sha1, verified_at=at))
        last, last_image = p.images[-1], images[-1]
        state = image_upload_rows._image_state(db, last_image.id)
        try:
            image_upload_rows._claim(db, None, image_upload_keys.Work(last_image.id, "capture", stem,
                                                            paths[last.filename]),
                                keys[last.filename], state, local_sha1=last.sha1, verified_at=at)
            committed = True
        except image_upload_rows._ImageMoved as exc:
            raise RebuildFailed(f"the record {p.ordinal} ({', '.join(i.filename for i in p.images)}) changed "
                                "while it was written; it was rolled back") from exc
        result = {"record_id": record.id, "image_ids": [i.id for i in images], "freed_at": at}
    except BaseException:
        db.rollback()
        if not committed:  # once committed, the rows name the thumbnails
            for thumb in thumbs:
                thumb.unlink(missing_ok=True)
        raise
    return result


# ---------------------------------------------------------------------------
# Operator command
# ---------------------------------------------------------------------------

def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.core.rebuild_volume",
        description="Rebuild an empty volume from paired JPGs whose masters are already in the bucket "
                    "(uploads and deletes nothing).",
    )
    parser.add_argument("stem", help="the volume's file name stem")
    parser.add_argument("bundle", help="the bundle directory (plan.json, images.jsonl, thumbnails)")
    parser.add_argument("--apply", action="store_true",
                        help="write the records; without it, only report what would be written")
    args = parser.parse_args(argv)

    from app.core.db import SessionLocal, init_db

    # As in app.core.image_upload.main: nothing has imported app.main, which
    # is what registers the models for the backend.
    init_db()
    db = SessionLocal()
    try:
        report = rebuild_volume(db, args.stem, args.bundle, apply=args.apply)
    except IntegrityError as exc:
        db.rollback()
        print(f"error: the database refused a record's rows, which were rolled back: {exc.orig}",
              file=sys.stderr)
        return 2
    except (RebuildRefused, RebuildFailed) as exc:
        print(f"error: {exc}", file=sys.stderr)
        problems = getattr(exc, "problems", None)
        if problems:
            print(json.dumps(problems, indent=2, default=str), file=sys.stderr)
        return 2
    finally:
        db.close()
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
