"""
What a volume rebuild (app.core.rebuild_volume) finds on the unit before it
writes: the capture lines of the volume's manifest, the freed keys, the
differences between a planned record and the record and capture line that
already hold its capture id, and which planned records are already done
(_done).

Its tests are in backend/tests/unit (test_rebuild_volume.py, test_rebuild_volume_refusals.py);
run them with pytest from backend/.

Version: 0.5.0
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.paths import CAPTURES_DIR, METADATA_DIR, THUMBNAILS_DIR
from app.core.rebuild_volume_bundle import Planned, RebuildRefused, _captured_at


# ---------------------------------------------------------------------------
# What is on the unit
# ---------------------------------------------------------------------------

def _manifest_captures(volume_dir: Path) -> Dict[str, dict]:
    """capture_id -> capture line in the volume's manifest.jsonl (a torn line is skipped)."""
    from app.core.integrity import read_manifest_lines
    from capture.manifestHandler import is_capture_record

    path = volume_dir / METADATA_DIR / "manifest.jsonl"
    if not path.exists():
        return {}
    try:
        lines, _ = read_manifest_lines(path)
    except OSError as exc:
        raise RebuildRefused(f"cannot read {path}: {exc}") from exc
    out = {}
    for line in lines:
        try:
            entry = json.loads(line) if line.strip() else None
        except json.JSONDecodeError:
            continue
        if is_capture_record(entry) and entry.get("capture_id"):
            out.setdefault(entry["capture_id"], entry)
    return out


def _freed_keys(volume_dir: Path) -> set:
    """The keys the volume's offsite-freed-*.jsonl manifests already have a line for."""
    keys = set()
    for path in (volume_dir / METADATA_DIR).glob("offsite-freed-*.jsonl"):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict) and isinstance(entry.get("key"), str):
                keys.add(entry["key"])
    return keys


def _naive_utc(value: Optional[datetime]) -> Optional[datetime]:
    """A DateTime as naive UTC: the column gives naive values back, holding UTC as written."""
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)

def _differences(p: Planned, rec, imgs: list, rows: Dict[tuple, object], line: Optional[dict],
                 keys: Dict[str, str], paths: Dict[str, str]) -> List[str]:
    """The fields in which an earlier run's record, its images, offsite rows and manifest line differ from the plan.

    Empty when the record is whole and is what the plan and the bundle say it
    is: a record is never skipped as done on its capture id alone. An image's
    fields are named after its role (`left.rotate_deg`).
    """
    out = [name for name, ok in (
        ("capture_mode", rec.capture_mode == p.mode),
        ("status", rec.status == "captured"),
        ("sequence", rec.sequence == p.ordinal),
        ("missing_side", rec.missing_side == p.missing_side),
    ) if not ok]
    by_role = {img.role: img for img in imgs}
    if len(imgs) != len(p.images) or set(by_role) != {i.role for i in p.images}:
        return out + ["images"]
    for want in p.images:
        img = by_role[want.role]
        path = paths[want.filename]
        checks = [
            ("filename", img.filename == want.filename),
            ("file_path", img.file_path == path),
            ("capture_id", img.capture_id == p.capture_id),
            ("pair_id", img.pair_id == p.pair_id),
            ("rotate_deg", img.rotate_deg == want.rotate_deg),
            ("created_at", _naive_utc(img.created_at) == _naive_utc(p.captured_at)),
            ("file_size", img.file_size == want.size),
            ("resolution_width", img.resolution_width == want.width),
            ("resolution_height", img.resolution_height == want.height),
            ("master_freed_at", img.master_freed_at is not None),
            ("master_freed_bytes", img.master_freed_bytes == want.size),
            ("thumbnail_path", bool(img.thumbnail_path)
             and Path(img.thumbnail_path).parent == Path(path).parent.parent / THUMBNAILS_DIR),
        ]
        out.extend(f"{want.role}.{name}" for name, ok in checks if not ok)
        row = rows.get((img.id, "capture"))
        if row is None or row.verified_at is None:
            out.append(f"{want.role}.offsite.verified")
        else:
            if row.object_key != keys[want.filename]:
                out.append(f"{want.role}.offsite.key")
            if row.local_sha1 != want.sha1:
                out.append(f"{want.role}.offsite.local_sha1")
    out.extend(_line_differences(p, line))
    return out


def _line_differences(p: Planned, line: Optional[dict]) -> List[str]:
    """The fields in which a record's capture line differs from the plan and the bundle.

    Its pair id; each file entry (path, sha256, bytes, rotation), named
    after its role; its timestamp_utc against capturedAt in UTC; and its
    provenance (capturedAtSource, and each file's rebuiltFrom bucket,
    sourceKey and EXIF Orientation, and its missingSide), each named on its own.
    """
    if line is None:
        return ["manifest.missing"]
    files = line.get("files")
    if (not isinstance(files, list) or len(files) != len(p.images) or not all(isinstance(f, dict) for f in files)
            or {f.get("role") for f in files} != {i.role for i in p.images}):
        return ["manifest.files"]
    by_role = {f["role"]: f for f in files}
    checks = [("manifest.pair_id", line.get("pair_id") == p.pair_id)]
    for want in p.images:
        f = by_role[want.role]
        checks += [
            (f"manifest.{want.role}.relative_path", f.get("relative_path") == f"{CAPTURES_DIR}/{want.filename}"),
            (f"manifest.{want.role}.sha256", f.get("sha256") == want.sha256),
            (f"manifest.{want.role}.bytes", f.get("bytes") == want.size),
            (f"manifest.{want.role}.rotate_deg", f.get("rotate_deg") == want.rotate_deg),
        ]
    # The line is reused, never appended again, so its time and its
    # sources must be the plan's and the bundle's too.
    checks.append(("manifest.timestamp_utc", _captured_at(line.get("timestamp_utc")) == p.captured_at))
    provenance = line.get("provenance") if isinstance(line.get("provenance"), dict) else {}
    checks.append(("manifest.provenance.capturedAtSource",
                   "capturedAtSource" in provenance and provenance["capturedAtSource"] == p.captured_at_source))
    checks.append(("manifest.provenance.missingSide", provenance.get("missingSide") == p.missing_side))
    sources = provenance.get("rebuiltFrom")
    sources = {s.get("role"): s for s in sources if isinstance(s, dict)} if isinstance(sources, list) else {}
    for want in p.images:
        s = sources.get(want.role, {})
        checks += [
            (f"manifest.provenance.{want.role}.bucket", s.get("bucket") == want.source_bucket),
            (f"manifest.provenance.{want.role}.key", s.get("key") == want.source_key),
            (f"manifest.provenance.{want.role}.exifOrientation",
             "exifOrientation" in s and s["exifOrientation"] == want.exif_orientation),
        ]
    return [name for name, ok in checks if not ok]


def _done(db: Session, volume_id: int, planned: List[Planned], keys: Dict[str, str],
          paths: Dict[str, str], in_manifest: Dict[str, dict]) -> tuple:
    """({capture_id: done record facts}, [other records], [differing records]) for the volume's records.

    A record whose images carry a planned capture id is an earlier run's,
    and is done only when it is whole and agrees with the plan and the
    bundle in every field _differences compares; otherwise it is listed,
    naming the fields, for the caller to refuse. A missing thumbnail file is
    not a difference: the applied run copies it again from the bundle. Every
    record whose images carry no planned capture id is returned among the
    others, with its images' names, for the caller to judge
    (_captures_since_raise).
    """
    from app.models.offsite_object import OffsiteObject
    from app.models.record import Record, RecordImage

    by_id = {p.capture_id: p for p in planned}
    records = db.query(Record).filter(Record.volume_id == volume_id).order_by(Record.id).all()
    images = (db.query(RecordImage).join(Record, RecordImage.record_id == Record.id)
              .filter(Record.volume_id == volume_id).all())
    by_record: Dict[int, list] = {}
    for img in images:
        by_record.setdefault(img.record_id, []).append(img)
    rows = {}
    for start in range(0, len(images), 500):
        chunk = [i.id for i in images[start:start + 500]]
        for row in db.query(OffsiteObject).filter(OffsiteObject.record_image_id.in_(chunk)):
            rows[(row.record_image_id, row.kind)] = row

    done, others, differ = {}, [], []
    for rec in records:
        imgs = by_record.get(rec.id, [])
        mine = [i for i in imgs if i.capture_id in by_id]
        if not mine:
            others.append({"record_id": rec.id, "reason": "not_this_bundles_work",
                           "images": [i.id for i in imgs], "filenames": [i.filename for i in imgs]})
            continue
        p = by_id[mine[0].capture_id]
        fields = _differences(p, rec, imgs, rows, in_manifest.get(p.capture_id), keys, paths)
        if p.capture_id in done:
            fields = ["capture_id_repeated"] + fields
        if fields:
            differ.append({"record_id": rec.id, "image_ids": sorted(i.id for i in imgs),
                           "capture_id": p.capture_id, "ordinal": p.ordinal, "reason": "differs_from_plan",
                           "fields": fields})
            continue
        done[p.capture_id] = {"record_id": rec.id, "images": {
            img.filename: {"image_id": img.id, "file_path": img.file_path, "freed_at": img.master_freed_at,
                           "freed_bytes": img.master_freed_bytes, "thumbnail_path": img.thumbnail_path,
                           "thumbnail_missing": not Path(img.thumbnail_path).is_file()}
            for img in imgs}}
    db.commit()
    return done, others, differ
