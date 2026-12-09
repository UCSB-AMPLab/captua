"""A volume's colour card shots in its Fisqua manifest (NEH-340, contract 1.12 §13).

evaluate gives the volume's calibrationStatus and `calibration` entries,
and what they still wait for, from one read of the setting and the sets
(Calibration); app.core.capture_manifest builds the manifest from it.
manifest_problems finds the key and identity problems of those entries
(name_problem, MAX_NAME_BYTES), and uploadable_counts counts the objects a
volume's taken shots have to copy offsite. Whether a shot can be delivered
(_undeliverable_reason, undeliverable_sets) is in app.core.colour_card,
since a volume's status and a set's delivery read it too.

Its tests are in backend/tests/unit (test_colour_card_manifest.py,
test_colour_card_manifest_problems.py, test_colour_card_offsite.py); run
them with pytest from backend/.

Version: 0.5.0
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.colour_card import (
    NONE, PRESENT, SKIPPED, TAKEN, _completed, _objects, _sets, _status_of, _taken_shots, _undeliverable_reason,
    _verified, enabled,
)


def _applies(card_set, completed, page_ids) -> Optional[int]:
    """The first page image id the set's shots apply to: above its after_image_id, at most the next completed set's."""
    later = [s for s in completed if s.number > card_set.number]
    start = card_set.after_image_id or 0
    end = later[0].after_image_id if later else None
    return next((i for i in page_ids if i > start and (end is None or i <= end)), None)


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Calibration:
    """What one evaluation of a volume's shots gives its manifest (evaluate)."""
    status: str                                     # calibrationStatus
    entries: List[dict] = field(default_factory=list)  # the `calibration` entries
    waiting: int = 0                                # objects of carried shots not yet verified offsite
    undeliverable: Dict[int, str] = field(default_factory=dict)  # set id -> file_missing | upload_refused


def evaluate(db: Session, volume, tenant: Optional[str], pages: List[dict]) -> Calibration:
    """The volume's calibrationStatus and `calibration`, and what they still wait for, from one read of the setting and the sets.

    `pages` are the manifest's image entries, each with its image's id under
    `_image_id`. app.core.capture_manifest builds the manifest from this
    result and refuses to build it while `waiting` is above zero
    (CalibrationWaiting), which keeps the volume in the outbox: readiness
    and content come from the same evaluation. Each shot of a taken set
    that applies to a page (its set's window, _applies) is in one of three
    cases:

    1. deliverable and verified offsite (the shot and any preview): carried;
    2. deliverable and not yet verified: not carried, and counted in
       `waiting`, so the manifest is not sent without it;
    3. undeliverable (a file missing on disk, an upload refused): not
       carried and not waited for; its set is in `undeliverable` and the
       volume is `skipped`.

    A shot no page follows is neither carried nor waited for. With the
    unit's setting off, or in a testing volume, nothing is carried or
    waited for, and the volume is `skipped`.

    A limit of this version: a volume sent as `skipped` because a shot
    could not be delivered is not sent again by itself when the shot later
    becomes deliverable; the volume's next handover carries it. GET
    /volumes/{id}/colour-card shows each taken set's `delivery`.
    """
    from app.core import config
    from app.core.capture_manifest import ROTATE_DEGREES

    if not enabled(db, volume):
        return Calibration(SKIPPED)
    completed = _completed(_sets(db, volume.id))
    by_id = {p["_image_id"]: p for p in sorted(pages, key=lambda p: p["_image_id"])}
    pairs = _taken_shots(db, volume.id)
    rows = _objects(db, [shot.id for _s, shot in pairs])
    prefix = f"{tenant}/" if tenant else ""
    result = Calibration(NONE)
    for card_set, shot in pairs:
        reason = _undeliverable_reason(shot, rows)
        if reason is not None:
            result.undeliverable.setdefault(card_set.id, reason)
        first = _applies(card_set, completed, list(by_id))
        if first is None or reason is not None:
            continue
        obj, preview = rows.get((shot.id, "shot")), rows.get((shot.id, "preview"))
        unverified = (0 if _verified(obj) else 1) + (1 if shot.preview_path and not _verified(preview) else 0)
        if unverified:
            result.waiting += unverified
            continue
        entry = {
            "captureId": shot.capture_id,
            "filename": shot.filename,
            "objectKey": obj.object_key[len(prefix):] if obj.object_key.startswith(prefix) else obj.object_key,
            "sha256": shot.sha256,
        }
        if shot.preview_path:
            key = preview.object_key
            entry["previewObjectKey"] = key[len(prefix):] if key.startswith(prefix) else key
            entry["previewSha256"] = shot.preview_sha256
        if config.settings.FISQUA_ROTATE_DEG and shot.rotate_deg in ROTATE_DEGREES:
            entry["rotateDeg"] = int(shot.rotate_deg)
        # `camera` is the camera's name in the file names (`_c<n>`); the body
        # that took the shot goes with its settings, which Fisqua stores as given.
        entry.update({
            "camera": f"c{shot.camera_index}",
            "capturedAt": _iso(shot.captured_at),
            "settings": {**(shot.settings or {}), "body": {"hardwareId": shot.hardware_id, "role": shot.role,
                                                       "cameraIndex": shot.camera_index}},
            "appliesFromCaptureId": by_id[first]["captureId"],
        })
        result.entries.append(entry)
    page_ids = sorted(by_id)
    status_now = _status_of(completed, page_ids[0] if page_ids else None, set(result.undeliverable))
    result.status = PRESENT if status_now == PRESENT else SKIPPED
    return result


MAX_NAME_BYTES = 200


def name_problem(name) -> Optional[str]:
    """Why `name` is not a shot's file name under contract 1.12 §13 (one path segment of at most 200 bytes), or None."""
    if not isinstance(name, str) or name in ("", ".", ".."):
        return "empty, . or .."
    if "/" in name or "\\" in name:
        return "holds / or \\"
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in name):
        return "holds a control character"
    try:
        size = len(name.encode("utf-8"))
    except UnicodeEncodeError:
        return "holds an unpaired surrogate"
    if size > MAX_NAME_BYTES:
        return f"is {size} bytes long"
    return None


def manifest_problems(stem: str, shots: List[dict], pages: List[dict]) -> Tuple[List[str], List[str]]:
    """(key problems, identity problems) of the volume's `calibration` entries; both empty when the manifest may be written."""
    return _key_problems(stem, shots), _identity_problems(shots, pages)


def _key_problems(stem: str, shots: List[dict]) -> List[str]:
    """manifest_problems' key problems: a shot's name or preview name, or a key outside the volume's calibration folder."""
    keys: List[str] = []
    for shot in shots:
        name = shot.get("filename")
        why = name_problem(name)
        if why is not None:
            keys.append(f"{name!r} {why}")
            continue
        preview_name = f"{Path(name).stem}_preview.jpg"
        why = name_problem(preview_name)
        if why is not None:
            keys.append(f"{preview_name!r} {why}")
        if shot.get("objectKey") != f"{stem}/calibration/{name}":
            keys.append(f"{shot.get('objectKey')} is not {stem}/calibration/{name}")
        if "previewObjectKey" in shot and shot["previewObjectKey"] != f"{stem}/calibration/{preview_name}":
            keys.append(f"{shot['previewObjectKey']} is not {stem}/calibration/{preview_name}")
    return keys


def _identity_problems(shots: List[dict], pages: List[dict]) -> List[str]:
    """manifest_problems' identity problems: a shot's id or key that a page or an earlier shot also has."""
    identity: List[str] = []
    seen: Dict[Tuple[str, str], str] = {}
    for page in pages:
        for field in ("captureId", "objectKey", "previewObjectKey"):
            if page.get(field):
                seen[("id" if field == "captureId" else "key", page[field])] = "a page"
    for shot in shots:
        for field in ("captureId", "objectKey", "previewObjectKey"):
            value = shot.get(field)
            if not value:
                continue
            slot = ("id" if field == "captureId" else "key", value)
            if slot in seen:
                identity.append(f"{field} {value} is also {seen[slot]}'s")
            else:
                seen[slot] = "another shot"
    return identity


def uploadable_counts(db: Session, volume_ids) -> Dict[int, int]:
    """Per volume, how many objects its taken shots have to copy offsite (each shot, and a RAW shot's preview)."""
    from app.models.colour_card import ColourCardSet, ColourCardShot

    ids = list(volume_ids)
    out: Dict[int, int] = {}
    if not ids:
        return out
    for cid, preview in (db.query(ColourCardSet.volume_id, ColourCardShot.preview_path)
                         .join(ColourCardShot, ColourCardShot.set_id == ColourCardSet.id)
                         .filter(ColourCardSet.volume_id.in_(ids), ColourCardSet.outcome == TAKEN)):
        out[cid] = out.get(cid, 0) + (2 if preview else 1)
    return out
