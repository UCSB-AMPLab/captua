"""Colour card shots in the offsite image upload (app.core.image_upload): the
work list of shots (colour_card_work), their keys (calibration_key), and the
upload of one shot with its skips and refusals (_process_card).

Its tests are in backend/tests/unit (test_image_upload.py and the others that import
app.core.image_upload or this module); run them with pytest from backend/.

Version: 0.5.0
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core.paths import CALIBRATION_DIR, resolve_within_storage
from app.core.image_upload_keys import listed_object, _pending, REFUSED_ACTION, stable_digests, _stage, upload_file
from app.core.image_upload_rows import _ImageMoved, _log, _now, RunResult

logger = logging.getLogger("app.core.image_upload")


# ---------------------------------------------------------------------------
# Colour card shots (app.core.colour_card)
# ---------------------------------------------------------------------------
#
# Every shot of a taken set in a stemmed volume that is neither testing work
# nor kept on the unit goes to the bucket, after the pages, at
#
#     <tenant>/<stem>/calibration/<file name>                 the shot
#     <tenant>/<stem>/calibration/<file stem>_preview.jpg     a RAW shot's preview
#
# with the rules a page follows: the listing is read before (never
# overwrite; an object with another SHA1 refuses the shot, `remote_differs`)
# and after (verified only from a listing), the bytes are staged as a hard
# link (or a copy), and a file whose sha256 is not the one its row took when
# it was written is refused (`fixity`). The rows are colour_card_objects,
# whose key never changes. Shots are never freed from the card.

def calibration_key(tenant: str, stem: str, file_name: str) -> str:
    return f"{tenant}/{stem}/{CALIBRATION_DIR}/{file_name}"


@dataclass
class CardWork:
    shot_id: int
    kind: str  # "shot" or "preview"

    def ident(self) -> dict:
        return {"colour_card_shot_id": self.shot_id, "kind": self.kind}


def colour_card_work(db: Session) -> list:
    """The colour card objects still to upload: each shot of a taken set, and a RAW shot's preview, in volume and set order."""
    from app.models.volume import Volume
    from app.models.colour_card import ColourCardObject, ColourCardSet, ColourCardShot

    rows = (db.query(ColourCardShot.id, ColourCardShot.preview_path)
            .join(ColourCardSet, ColourCardShot.set_id == ColourCardSet.id)
            .join(Volume, ColourCardSet.volume_id == Volume.id)
            .filter(ColourCardSet.outcome == "taken", Volume.filename_stem.isnot(None),
                    Volume.kept_on_unit.is_(False), Volume.testing.is_(False))
            .order_by(Volume.id, ColourCardSet.number, ColourCardShot.camera_index).all())
    if not rows:
        return []
    done = {(o.shot_id, o.kind) for o in db.query(ColourCardObject)
            .filter(ColourCardObject.shot_id.in_([r[0] for r in rows]))
            if not _pending(o)}
    work = []
    for shot_id, preview_path in rows:
        if (shot_id, "shot") not in done:
            work.append(CardWork(shot_id, "shot"))
        if preview_path and (shot_id, "preview") not in done:
            work.append(CardWork(shot_id, "preview"))
    return work


def _card_state(db: Session, shot_id: int) -> Optional[tuple]:
    """The shot's file, digest and volume as committed now, or None if it is gone."""
    from app.models.volume import Volume
    from app.models.colour_card import ColourCardSet, ColourCardShot

    return (db.query(ColourCardShot.file_path, ColourCardShot.sha256, ColourCardShot.filename,
                     ColourCardShot.preview_path, ColourCardShot.preview_sha256, ColourCardShot.preview_filename,
                     Volume.filename_stem, Volume.kept_on_unit, ColourCardSet.outcome)
            .join(ColourCardSet, ColourCardShot.set_id == ColourCardSet.id)
            .join(Volume, ColourCardSet.volume_id == Volume.id)
            .filter(ColourCardShot.id == shot_id).one_or_none())


def _card_row(db: Session, shot_id: int, kind: str):
    from app.models.colour_card import ColourCardObject

    return (db.query(ColourCardObject)
            .filter(ColourCardObject.shot_id == shot_id, ColourCardObject.kind == kind).one_or_none())


def _claim_card(db: Session, row, item: CardWork, key: str, state: tuple, **fields):
    """Write the shot's object row, only while the shot and its volume are as they were when it was read.

    Every claim, whether or not the object already has a row, takes the
    volume's row FOR SHARE and reads the shot's state again under it
    (_card_state: the shot's file, digest and names, its preview's, the
    volume's stem and kept_on_unit, and the set's outcome). A row that
    exists is no evidence that this check was made: a row that only records
    skips was written before any byte was read. So a keep on the unit
    (kept_volumes.keep, FOR NO KEY UPDATE) and a claim take turns: a keep
    committed first shows in the state and nothing is written
    (_ImageMoved); a claim committed first is the row the keep then refuses
    on (already_left_unit). The page's rule (_claim) is the same for a first
    row; a page's row always holds its digest.
    """
    from app.models.volume import Volume
    from app.models.colour_card import ColourCardSet, ColourCardShot

    volume_id = (db.query(ColourCardSet.volume_id)
                     .join(ColourCardShot, ColourCardShot.set_id == ColourCardSet.id)
                     .filter(ColourCardShot.id == item.shot_id).scalar())
    if volume_id is not None:
        (db.query(Volume.id).filter(Volume.id == volume_id)
         .with_for_update(read=True).one_or_none())
    if volume_id is None or _card_state(db, item.shot_id) != state:
        db.rollback()
        raise _ImageMoved()
    return _card_save(db, row, item, key, **fields)


# Why the uploader last skipped a shot's object, recorded on its row
# (colour_card_objects.last_skip_reason), one code per skip path of
# _process_card that a later run can end the same way. A shot whose file is
# missing is undeliverable already (app.core.colour_card), a key held by
# another object is reported as a conflict, and a shot that changed while
# read (a keep on the unit) is not counted.
CARD_STAGING_FAILED = "staging_failed"            # no hard link and no copy could be made
CARD_FILE_UNSTABLE = "file_unstable"              # its size or time changed while it was hashed
CARD_LISTED_WITHOUT_SHA1 = "listed_without_sha1"  # an object is at the key, listed with no SHA1
CARD_UNVERIFIED = "unverified"                    # uploaded, and the listing after did not show its SHA1
# Consecutive runs skipping an object for one reason before it is refused for
# that reason, so that it holds its volume no more. The page uploader skips a
# page again on every run with no bound, so the bound is this module's own.
SKIP_LIMIT = 10
_CLEAR_SKIPS = {"last_skip_reason": None, "skip_count": 0}


def _note_card_skip(db: Session, row, item: CardWork, key: str, state: tuple, reason: str, result: RunResult,
                    local_sha1: Optional[str] = None) -> None:
    """Count one more run that skipped the object for `reason`; at SKIP_LIMIT refuse it with that reason.

    Another reason than the last starts the count again at 1. A new row is
    written under the claim (_claim_card), so a keep committed meanwhile
    leaves nothing written.
    """
    row = row if row is not None else _card_row(db, item.shot_id, item.kind)
    count = (row.skip_count + 1) if row is not None and row.last_skip_reason == reason else 1
    fields = {"last_skip_reason": reason, "skip_count": count}
    if local_sha1 is not None and (row is None or row.local_sha1 is None):
        fields["local_sha1"] = local_sha1
    if count >= SKIP_LIMIT:
        fields.update(refused_at=_now(), refusal=reason)
    try:
        _claim_card(db, row, item, key, state, **fields)
    except _ImageMoved:
        return
    if count >= SKIP_LIMIT:
        result.refused.append({**item.ident(), "reason": reason, "skipped_runs": count, "key": key})
        logger.error("Refused %s (%s) after %d runs skipped it", key, reason, count)
        _log(db, action=REFUSED_ACTION, level="ERR", subject=key, detail=f"{reason}: skipped {count} runs")


def _card_save(db: Session, row, item: CardWork, key: str, **fields):
    from app.models.colour_card import ColourCardObject

    if row is None:
        row = ColourCardObject(shot_id=item.shot_id, kind=item.kind, object_key=key, **fields)
        db.add(row)
    else:
        for name, value in fields.items():
            setattr(row, name, value)
    db.commit()
    return row


def _process_card(db: Session, tenant: str, item: CardWork, result: RunResult) -> None:
    """Upload, record or refuse one colour card object. Raises VerificationUnavailable and UploadFailed."""
    from app.models.colour_card import ColourCardObject

    row = _card_row(db, item.shot_id, item.kind)
    if not _pending(row):
        return
    state = _card_state(db, item.shot_id)
    db.commit()
    if state is None or state.outcome != "taken" or state.filename_stem is None or state.kept_on_unit:
        return
    stored, expected, name = _card_file(item, state)
    path = resolve_within_storage(stored) if stored else None
    if path is None or not path.is_file():
        result.skipped.append({**item.ident(), "reason": "file not found", "path": stored})
        return
    key = row.object_key if row is not None else calibration_key(tenant, state.filename_stem, name)
    staged = _stage(path)
    if staged is None:
        result.skipped.append({**item.ident(), "reason": "file could not be staged", "path": str(path)})
        _note_card_skip(db, row, item, key, state, CARD_STAGING_FAILED, result)
        return
    try:
        digests = stable_digests(staged.path)
        if digests is None:
            result.skipped.append({**item.ident(), "reason": "file changed while it was read", "path": str(path)})
            _note_card_skip(db, row, item, key, state, CARD_FILE_UNSTABLE, result)
            return
        sha1, sha256 = digests
        holder = db.query(ColourCardObject).filter(ColourCardObject.object_key == key).one_or_none()
        if holder is not None and (row is None or holder.id != row.id):
            result.conflicts.append({**item.ident(), "key": key, "held_by_colour_card_shot_id": holder.shot_id})
            logger.error("Colour card shot %s (%s): key %s is already recorded; not uploaded",
                         item.shot_id, item.kind, key)
            return
        if expected and expected != sha256:
            _refuse_card(db, row, item, key, state, sha1, result, "fixity",
                         {"local_path": str(path), "local_sha256": sha256, "shot_sha256": expected, "key": key})
            return
        db.commit()
        _send_card_bytes(db, row, item, key, state, staged, path, sha1, result)
    except _ImageMoved:
        result.skipped.append({**item.ident(), "reason": "shot changed while it was read"})
    finally:
        staged.release()


def _card_file(item: CardWork, state) -> tuple:
    """(stored path, sha256 its row took, file name) of a colour card object: the shot, or its RAW preview."""
    if item.kind == "shot":
        return state.file_path, state.sha256, state.filename
    return state.preview_path, state.preview_sha256, state.preview_filename


def _refuse_card(db: Session, row, item: CardWork, key: str, state: tuple, sha1: str, result: RunResult,
                 reason: str, detail: dict, remote_sha1: Optional[str] = None) -> None:
    """Record a colour card object refused, report it, and log it at ERR, as _refuse does for a page."""
    _claim_card(db, row, item, key, state, local_sha1=sha1, remote_sha1=remote_sha1,
                refused_at=_now(), refusal=reason)
    result.refused.append({**item.ident(), "reason": reason, **detail})
    text = "; ".join(f"{k} {v}" for k, v in detail.items())
    logger.error("Refused %s (%s): %s", key, reason, text)
    _log(db, action=REFUSED_ACTION, level="ERR", subject=key, detail=f"{reason}: {text}")


def _send_card_bytes(db: Session, row, item: CardWork, key: str, state: tuple, staged, path: Path, sha1: str,
                     result: RunResult) -> None:
    """The colour card object's listing before, claim, copy and listing after, as a page's (_process_read)."""
    before = listed_object(key)
    if before.present:
        if before.sha1 is None:
            result.skipped.append({**item.ident(), "reason": "listed with no SHA1", "key": key})
            _note_card_skip(db, row, item, key, state, CARD_LISTED_WITHOUT_SHA1, result, local_sha1=sha1)
            return
        if before.sha1 == sha1:
            _claim_card(db, row, item, key, state, local_sha1=sha1, verified_at=_now(), **_CLEAR_SKIPS)
            result.already_present += 1
            return
        _refuse_card(db, row, item, key, state, sha1, result, "remote_differs",
                     {"local_path": str(path), "local_sha1": sha1, "key": key, "remote_sha1": before.sha1},
                     remote_sha1=before.sha1)
        return
    # The key is claimed, as a committed pending row, before the transfer starts (_claim_card).
    row = _claim_card(db, row, item, key, state, local_sha1=sha1)
    upload_file(staged.path, key)
    row = _card_save(db, row, item, key, uploaded_at=_now())
    after = listed_object(key)
    if after.present and after.sha1 == sha1:
        _card_save(db, row, item, key, verified_at=_now(), **_CLEAR_SKIPS)
        result.uploaded += 1
        return
    result.unverified += 1
    logger.warning("Uploaded %s, but the listing does not show sha1 %s; not verified", key, sha1)
    _note_card_skip(db, row, item, key, state, CARD_UNVERIFIED, result)
