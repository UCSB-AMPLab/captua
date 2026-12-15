"""Recording files already removed from the card by hand (NEH-227 follow-up).

mark_freed (python -m app.core.image_upload mark-freed <stem>) marks as
freed each absent file of a volume whose verified object a fresh listing
shows with the row's SHA1, and writes a run manifest and a system log
event. It never deletes. It is refused in offline mode and for a volume
an adoption's journal names.

The rules, and the helpers it shares with the free, are in
app.core.offsite_free. This module logs under app.core.offsite_free.

Its tests are in backend/tests/unit (test_offsite_free*.py,
test_offsite_job_registry.py, test_storage_reserve_and_freeable.py) and
backend/tests/integration (test_pg_offsite_restore_delete.py); run them
with pytest from backend/.

Version: 0.5.0
"""

from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core.offsite_free import FREED_ACTION, _Listed, _Object, _RunManifest, _listing_refusal, _log, _now
from app.core import offsite_free


# ---------------------------------------------------------------------------
# Files removed by hand
# ---------------------------------------------------------------------------

def mark_freed(db: Session, stem: str, *, apply: bool = False) -> dict:
    """Mark as freed each absent file of the volume whose verified object a fresh listing shows with the row's SHA1.

    For units whose files were removed outside Captua. Nothing is deleted
    and nothing in the bucket changes. An absent file the bucket does not
    account for (no verified row, not listed, listed with another SHA1) is
    reported under `unaccounted` and left as it is. The size recorded is the
    listing's. Without `apply` nothing is written.

    Runs in a process of its own, outside the backend's hold, so each file's
    absence is checked again right before its row is written. Raises
    ValueError for an unknown stem and VerificationUnavailable when a
    listing does not answer, and ValueError in offline mode (app.core.unit_mode)
    and for a volume kept on the unit (app.core.kept_volumes).
    """
    volume = _mark_freed_volume(db, stem)
    absent, unaccounted = _absent_files(db, volume)

    listed = offsite_free._listings(o.key for o in absent) if absent else {}
    manifest = _RunManifest(stem, "freed") if apply else None
    marked = []
    for obj in absent:
        problem, entry = _mark_one(db, obj, listed.get(obj.key), manifest)
        if problem is not None:
            unaccounted.append(problem)
        else:
            marked.append(entry)

    report = {"filename_stem": stem, "volume_id": volume.id, "applied": apply,
              "marked": marked, "unaccounted": unaccounted,
              "marked_bytes": sum(m["bytes"] or 0 for m in marked),
              "manifest": str(manifest.path) if manifest and manifest.path else None}
    if apply and (marked or unaccounted):
        _log(db, action=FREED_ACTION, level="WARN" if unaccounted else "INFO", actor=None, stem=stem,
             detail=f"mark-freed: files={len(marked)} bytes={report['marked_bytes']} "
                    f"unaccounted={len(unaccounted)}")
    return report


def _mark_freed_volume(db: Session, stem: str):
    """The volume mark-freed may act on, or ValueError: offline mode, an unknown stem, a kept volume, an unfinished adoption."""
    from app.core import unit_mode
    from app.core.adopt_journal import journal_names_volume
    from app.models.volume import Volume

    if not unit_mode.offsite_on(db):
        raise ValueError("the unit is in offline mode, so mark-freed, which lists the bucket, is refused")
    volume = db.query(Volume).filter(Volume.filename_stem == stem).one_or_none()
    if volume is None:
        raise ValueError(f"no volume has the file name stem {stem!r}")
    if volume.kept_on_unit:
        raise ValueError(f"Captua keeps the volume {stem!r} on the unit, so none of its files is marked freed")
    # An early refusal only: each row is marked under its record's lock, where the journal is read again
    # (_lock_and_recheck).
    if journal_names_volume(volume.id):
        raise ValueError(f"an unfinished adoption names the volume {stem!r}, so none of its files is marked freed; "
                         "restart the backend to finish or undo it")
    return volume


def _absent_files(db: Session, volume) -> tuple:
    """([_Object] of the volume's absent files a verified object accounts for, [unaccounted entry]).

    Each image's master and, for a RAW master, its preview are considered
    unless already freed or on the card. A preview with no offsite row is
    skipped: a RAW master without a preview never had one to free. An
    absent file with no verified object is unaccounted
    (`no_verified_object`). The reads are committed before the listing.
    """
    from app.models.offsite_object import OffsiteObject
    from app.models.record import Record, RecordImage

    rows = (db.query(RecordImage.id, RecordImage.record_id, RecordImage.file_path,
                     RecordImage.master_freed_at, RecordImage.preview_freed_at)
            .join(Record, RecordImage.record_id == Record.id)
            .filter(Record.volume_id == volume.id)
            .order_by(RecordImage.id).all())
    objects = {(r.record_image_id, r.kind): r for r in db.query(OffsiteObject).filter(
        OffsiteObject.record_image_id.in_([r[0] for r in rows] or [-1]))}
    db.commit()

    absent, unaccounted = [], []
    for image_id, record_id, file_path, m_at, p_at in rows:
        for kind, at in (("capture", m_at), ("preview", p_at)):
            if at is not None:
                continue
            obj, problem = _absent_file(image_id, record_id, file_path, kind, objects.get((image_id, kind)))
            if obj is not None:
                absent.append(obj)
            elif problem is not None:
                unaccounted.append(problem)
    return absent, unaccounted


def _absent_file(image_id: int, record_id: int, file_path: str, kind: str, row) -> tuple:
    """(_Object, None) for an absent file its verified `row` accounts for, (None, unaccounted entry), or (None, None) to skip it."""
    from app.core.image_upload_keys import local_file
    from app.core.paths import is_raw_suffix

    if kind == "preview" and not is_raw_suffix(Path(file_path)):
        return None, None
    path = local_file(kind, file_path)
    if path is not None and path.is_file():
        return None, None
    if kind == "preview" and row is None:
        return None, None  # a RAW master without a preview never had one to free
    if row is None or row.verified_at is None:
        return None, {"image_id": image_id, "kind": kind, "path": str(path) if path else file_path,
                      "key": row.object_key if row else None, "reason": "no_verified_object"}
    return _Object(image_id, record_id, kind, file_path, path, row.object_key, row.local_sha1), None


def _mark_one(db: Session, obj: _Object, info: Optional[_Listed], manifest: Optional[_RunManifest]) -> tuple:
    """(unaccounted entry, None), or (None, the marked entry); with a manifest (apply), the row is marked and the line written.

    The listing must show the row's key with its SHA1. On apply, the file's
    absence is checked again right before its row is marked under its
    record's lock (_set_freed); the size recorded is the listing's.
    """
    refusal = _listing_refusal(obj, info)
    if refusal is not None:
        return refusal, None
    entry = obj.entry(bytes=info.size, sha1=obj.sha1)
    if manifest is None:
        return None, entry
    if obj.path is not None and obj.path.exists():
        return obj.entry(reason="file_reappeared"), None
    at = _now()
    if not offsite_free._set_freed(db, obj, at=at, size=info.size if info.size is not None else 0):
        return obj.entry(reason="changed"), None
    entry["freed_at"] = at.isoformat()
    entry["method"] = "mark-freed"
    manifest.write(entry)
    return None, entry
