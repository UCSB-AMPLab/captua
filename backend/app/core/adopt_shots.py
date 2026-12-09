"""The colour card shots in the plan for adopting captures (NEH-387).

The source's colour card sets move to the target with their numbers, and
each shot is planned as an image is (app.core.adopt_captures, whose header
gives the rules): ShotRename holds one shot's names before and after, and
_plan_shots builds them, checks each shot's name, folder, files on disk and
colour_card_objects rows, and adds its files to what the plan owns.
_check_shot_collisions refuses a new shot name or key already taken.

Its tests are in backend/tests/unit (test_adopt_captures_plan.py,
test_adopt_colour_card.py, test_adopt_no_shots_unchanged.py); run them with
pytest from backend/.

Version: 0.5.0
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from sqlalchemy.orm import Session

from app.core.adopt_files import _on_disk, _outside_folder, _resolved, _size, _swap_prefix

if TYPE_CHECKING:
    from app.core.adopt_captures import AdoptPlan


@dataclass
class ShotRename:
    """One source colour card shot's names before and after; a path is None where the shot has no such file.

    The path attributes are named as ImageRename's, so outside_storage and
    the apply step read both alike; a shot has no thumbnail.
    """
    shot_id: int
    set_id: int
    camera_index: int
    capture_id: str
    old_name: str
    new_name: str
    old_path: Path
    new_path: Path
    old_preview_path: Optional[Path] = None
    new_preview_path: Optional[Path] = None
    old_raw_buffer_path: Optional[Path] = None
    new_raw_buffer_path: Optional[Path] = None
    old_thumbnail_path: Optional[Path] = None
    new_thumbnail_path: Optional[Path] = None
    sha256: Optional[str] = None
    old_keys: dict = field(default_factory=dict)   # kind (`shot`, `preview`) -> the colour_card_objects key
    new_keys: dict = field(default_factory=dict)   # kind -> the key the upload would write


def _shot_name(stem: str) -> "re.Pattern":
    """`<stem>-cal_<nn>_c<n>.<ext>`, with the set number, the camera and the suffix as groups."""
    return re.compile(r"^" + re.escape(stem) + r"-cal_(\d{2,})_c(\d+)(\.[A-Za-z0-9]+)$")


def _plan_shots(db: Session, plan: AdoptPlan, source, src_root: Path, tgt_root: Path, tenant, listings, owned) -> None:
    """Plan the source's colour card sets and shots (module header); adds their files to `owned`."""
    from app.core.paths import CALIBRATION_DIR
    from app.models.colour_card import ColourCardSet

    sets = db.query(ColourCardSet).filter(ColourCardSet.volume_id == source.id).order_by(ColourCardSet.id).all()
    plan.card_set_ids = [s.id for s in sets]
    if not sets:
        return
    shots, rows = _read_shots(db, source)
    folders = (src_root / CALIBRATION_DIR, tgt_root / CALIBRATION_DIR)
    pattern = _shot_name(source.filename_stem)
    for shot in shots:
        _plan_shot(plan, shot, rows, folders, pattern, tenant, listings, owned)


def _read_shots(db: Session, source) -> tuple:
    """(the source's shots by set number and camera, their colour_card_objects rows by (shot id, kind))."""
    from app.models.colour_card import ColourCardObject, ColourCardSet, ColourCardShot

    shots = (db.query(ColourCardShot).join(ColourCardSet, ColourCardShot.set_id == ColourCardSet.id)
             .filter(ColourCardSet.volume_id == source.id)
             .order_by(ColourCardSet.number, ColourCardShot.camera_index).all())
    rows = {}
    ids = [shot.id for shot in shots]
    for start in range(0, len(ids), 500):
        for row in db.query(ColourCardObject).filter(ColourCardObject.shot_id.in_(ids[start:start + 500])):
            rows[(row.shot_id, row.kind)] = row
    return shots, rows


def _plan_shot(plan: AdoptPlan, shot, rows: dict, folders: tuple, pattern, tenant, listings, owned) -> None:
    """Check one shot as an image is checked, add its files to `owned`, and plan its ShotRename."""
    from app.core import image_upload_cards
    from app.core.colour_card import _shot_files
    from app.core.paths import raw_sidecar_of

    src_folder, tgt_folder = folders
    master = Path(shot.file_path)
    preview = Path(shot.preview_path) if shot.preview_path else None
    listed = [listings.find(Path(p)) for p in _shot_files(shot) if p]
    for p in listed:
        if p is not None:
            owned.add(_resolved(p))
    _check_shot(plan, shot, rows, master, preview, src_folder)

    m = pattern.match(shot.filename or "")
    if m is None or master.name != shot.filename:
        plan.refuse("source_name_not_contract", {"shot_id": shot.id, "filename": shot.filename})
        return
    number, camera, suffix = m.group(1), m.group(2), m.group(3)
    new_name = f"{plan.target_stem}-cal_{number}_c{camera}{suffix}"
    new_master = tgt_folder / new_name
    r = ShotRename(shot_id=shot.id, set_id=shot.set_id, camera_index=shot.camera_index,
                   capture_id=shot.capture_id, old_name=shot.filename, new_name=new_name,
                   old_path=master, new_path=new_master, sha256=shot.sha256,
                   old_keys={kind: row.object_key for (sid, kind), row in sorted(rows.items())
                             if sid == shot.id})
    if preview is not None:
        if preview.name != shot.preview_filename or preview.name != f"{master.stem}_preview.jpg":
            plan.refuse("source_name_not_contract", {"shot_id": shot.id, "filename": shot.preview_filename})
        r.old_preview_path = preview
        r.new_preview_path = tgt_folder / f"{new_master.stem}_preview.jpg"
    buffer = listings.find(raw_sidecar_of(master)) if not master.name.lower().endswith(".raw") else None
    if buffer is not None:
        r.old_raw_buffer_path = buffer
        r.new_raw_buffer_path = raw_sidecar_of(new_master).with_name(
            _swap_prefix(buffer.name, master.stem, new_master.stem))
    if tenant is not None:
        r.new_keys["shot"] = image_upload_cards.calibration_key(tenant, plan.target_stem, new_name)
        if r.new_preview_path is not None:
            r.new_keys["preview"] = image_upload_cards.calibration_key(tenant, plan.target_stem,
                                                                 r.new_preview_path.name)
    plan.shot_bytes += sum(_size(p) for p in (master, preview, buffer))
    plan.shot_renames.append(r)


def _check_shot(plan: AdoptPlan, shot, rows: dict, master: Path, preview: Optional[Path], src_folder: Path) -> None:
    """Refuse a shot's file outside the source's `calibration/` or missing, and an unverified row."""
    for p in (master, preview):
        if p is not None and _outside_folder(p, src_folder):
            plan.refuse("source_file_outside_own_folder", {"shot_id": shot.id, "path": str(p)})
    if not _on_disk(master):
        plan.refuse("source_file_missing", {"shot_id": shot.id, "kind": "colour_card_shot",
                                            "path": shot.file_path})
    if preview is not None and not _on_disk(preview):
        plan.refuse("source_file_missing", {"shot_id": shot.id, "kind": "colour_card_preview",
                                            "path": shot.preview_path})
    for kind in ("shot", "preview") if preview is not None else ("shot",):
        row = rows.get((shot.id, kind))
        if row is None or row.verified_at is None:
            plan.refuse("source_not_verified_offsite", {"shot_id": shot.id, "kind": kind})


def _check_shot_collisions(db: Session, plan: AdoptPlan) -> None:
    """Refuse every new shot name or key already taken: a file there, a shot row holding the path, or a key."""
    if not plan.shot_renames:
        return
    paths = [str(p) for r in plan.shot_renames for p in (r.new_path, r.new_preview_path, r.new_raw_buffer_path) if p]
    keys = [k for r in plan.shot_renames for k in r.new_keys.values()]
    held_paths = _held_shot_paths(db, paths)
    held_keys = _held_shot_keys(db, keys)
    for r in plan.shot_renames:
        for p in (r.new_path, r.new_preview_path, r.new_raw_buffer_path):
            if p is None:
                continue
            if os.path.lexists(p):
                plan.refuse("new_name_collides", {"shot_id": r.shot_id, "with": "file", "path": str(p)})
            if str(p) in held_paths:
                plan.refuse("new_name_collides", {"shot_id": r.shot_id, "with": "colour_card_shot",
                                                  "colour_card_shot_id": held_paths[str(p)]})
        for key in r.new_keys.values():
            if key in held_keys:
                plan.refuse("new_name_collides", {"shot_id": r.shot_id, "with": "offsite_key", "key": key})


def _held_shot_paths(db: Session, paths: list) -> dict:
    """{path: shot id} of the colour_card_shots rows whose master or preview is one of `paths`."""
    from app.models.colour_card import ColourCardShot

    held_paths = {}
    for start in range(0, len(paths), 500):
        chunk = paths[start:start + 500]
        for shot_id, fp, pp in (db.query(ColourCardShot.id, ColourCardShot.file_path, ColourCardShot.preview_path)
                                .filter(ColourCardShot.file_path.in_(chunk) | ColourCardShot.preview_path.in_(chunk))):
            for p in (fp, pp):
                if p:
                    held_paths.setdefault(p, shot_id)
    return held_paths


def _held_shot_keys(db: Session, keys: list) -> set:
    """The keys of `keys` a colour_card_objects or offsite_objects row already holds."""
    from app.models.colour_card import ColourCardObject
    from app.models.offsite_object import OffsiteObject

    held_keys = set()
    for start in range(0, len(keys), 500):
        chunk = keys[start:start + 500]
        held_keys.update(k for (k,) in db.query(ColourCardObject.object_key)
                         .filter(ColourCardObject.object_key.in_(chunk)))
        held_keys.update(k for (k,) in db.query(OffsiteObject.object_key).filter(OffsiteObject.object_key.in_(chunk)))
    return held_keys
