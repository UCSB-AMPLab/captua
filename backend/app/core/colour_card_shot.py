"""Taking a colour card shot (NEH-340): one camera's photograph of the card, saved with rollback.

take_shot photographs the colour card with one camera of an open set,
under the volume's row lock and a guard of its own for the camera
(_camera_guard, one shot at a time per camera in this process), and
_save_shot saves it: the new files hashed under their temporary names, the
earlier shot's files set aside under backup names, the new files renamed
into place, the manifest line appended and the row committed, then the
backups removed; a failure before the commit puts the earlier files back.
The rules (names, set numbers, the body, the format) are in the header of
app.core.colour_card, which holds the rest of the requests. This module logs
as app.core.colour_card.

Its tests are in backend/tests/unit (test_colour_card.py,
test_colour_card_disk.py, test_colour_card_body_used.py); run them with
pytest from backend/.

Version: 0.5.0
"""
from __future__ import annotations

import logging
import os
import secrets
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.colour_card import (
    CAMERA_BUSY, CAMERA_BUSY_MESSAGE, CAMERA_NOT_CONNECTED, CAMERA_NOT_CONNECTED_MESSAGE, CAMERA_NOT_IN_SET,
    CAMERA_NOT_IN_SET_MESSAGE, CAPTURE_FAILED, CAPTURE_FAILED_MESSAGE, SET_CLOSED, SET_CLOSED_MESSAGE,
    _held_at_the_shutter, _locked_volume, _now, _refuse_unless_asked, _set_of, _shot_files, read_settings,
    refusal, shot_settings, shot_stem,
)

logger = logging.getLogger("app.core.colour_card")


# One shot at a time per camera in this process; a page capture on the same
# camera waits on the backend's own lock instead.
_camera_guards: Dict[int, threading.Lock] = {}


_camera_guards_mutex = threading.Lock()


def _camera_guard(camera_index: int) -> threading.Lock:
    with _camera_guards_mutex:
        return _camera_guards.setdefault(camera_index, threading.Lock())


def _open_set_entry(db: Session, card_set, camera_index: int) -> dict:
    """The entry of `camera_index` in an open set; a closed set (409) or a camera not in it (422) is rolled back and refused."""
    if card_set.outcome is not None:
        db.rollback()
        raise refusal(409, SET_CLOSED, SET_CLOSED_MESSAGE)
    entry = next((c for c in card_set.cameras or [] if int(c.get("camera_index", -1)) == camera_index), None)
    if entry is None:
        db.rollback()
        raise refusal(422, CAMERA_NOT_IN_SET, CAMERA_NOT_IN_SET_MESSAGE)
    return entry


def _photograph_card(db: Session, camera_config, temp: Path, camera_index: int):
    """The camera's photograph of the card into `temp`: (paths, metadata), as capture.service.colour_card_capture returns them.

    A failure is rolled back and refused: 409 with the code of
    CaptureFormatNotSetError and the camera's index for a camera Captua
    could not set to its stored format, 502 CAPTURE_FAILED for anything
    else. The caller removes what the camera may have written.
    """
    from capture.backends.errors import CaptureFormatNotSetError
    from capture.service import colour_card_capture

    try:
        return colour_card_capture(camera_config, temp)
    except CaptureFormatNotSetError as exc:
        logger.warning(f"Colour card shot refused on camera {camera_index}: {exc} ({exc.reason})")
        db.rollback()
        raise refusal(409, exc.code, str(exc), camera_index=exc.camera_index)
    except Exception as exc:
        logger.exception(f"Colour card shot failed on camera {camera_index}: {exc}")
        db.rollback()
        raise refusal(502, CAPTURE_FAILED, CAPTURE_FAILED_MESSAGE)


def take_shot(db: Session, volume_id: int, set_id: int, camera_index: int, user,
              resolution: str = "high"):
    """Photograph the colour card with one camera of an open set; returns the shot row (module header).

    Under the volume's row lock, held through the shot as a page capture
    holds it, and the backend's lock on the camera. A second shot of the
    camera in the set replaces the first: its file is replaced, its row
    updated with a new capture id.
    """
    from app.api.cameras_capture_records import _put_capture_format
    from app.core import storage_override
    from app.core.paths import CALIBRATION_DIR, PREVIEW_SIDECAR_SUFFIX, is_raw_suffix, preview_sidecar_of, raw_sidecar_of
    from app.models.colour_card import ColourCardShot
    from capture.camera import CameraConfig, recorded_rotation
    from capture.manifestHandler import append_calibration_record
    from capture.project_manager import default_camera_config_from_registry, projects_root, volume_root
    from capture.service import is_camera_connected
    from capture.utils import compute_sha256

    volume = _locked_volume(db, volume_id)
    _refuse_unless_asked(db, volume)
    card_set = _set_of(db, volume_id, set_id)
    entry = _open_set_entry(db, card_set, camera_index)
    guard = _camera_guard(camera_index)
    if not guard.acquire(blocking=False):
        db.rollback()
        raise refusal(409, CAMERA_BUSY, CAMERA_BUSY_MESSAGE)
    written: List[Path] = []
    try:
        if not is_camera_connected(camera_index):
            db.rollback()
            raise refusal(409, CAMERA_NOT_CONNECTED, CAMERA_NOT_CONNECTED_MESSAGE)
        config_dict, hw_id = default_camera_config_from_registry(camera_index, resolution)
        _put_capture_format(db, config_dict, camera_index, volume_id)
        camera_config = CameraConfig(**config_dict)
        camera_config.stored_format_required = True
        root = projects_root()
        folder = volume_root(volume.filename_stem, root) / CALIBRATION_DIR
        try:
            storage_override.refuse_below_storage_reserve(root)
        except HTTPException:
            db.rollback()
            raise
        camera_settings = read_settings(camera_index, read_camera=True)
        final_stem = shot_stem(volume.filename_stem, card_set.number, camera_index)
        temp = folder / f"{final_stem}.part-{secrets.token_hex(4)}.{camera_config.encoding.lstrip('.')}"
        try:
            paths, metadata = _photograph_card(db, camera_config, temp, camera_index)
        except HTTPException:
            written = [temp, preview_sidecar_of(temp), raw_sidecar_of(temp)]
            raise
        camera_settings = _held_at_the_shutter(camera_settings, camera_config)
        master_tmp = paths[0]
        preview_tmp = preview_sidecar_of(master_tmp)
        written = list(paths) + [preview_tmp]
        has_preview = is_raw_suffix(master_tmp) and preview_tmp.is_file()
        master = folder / f"{final_stem}{master_tmp.suffix}"
        preview = folder / f"{final_stem}{PREVIEW_SIDECAR_SUFFIX}"
        moves = [(master_tmp, master)] + [(extra, folder / f"{final_stem}{extra.suffix}") for extra in paths[1:]]
        if has_preview:
            moves.append((preview_tmp, preview))
        shot = (db.query(ColourCardShot)
                .filter(ColourCardShot.set_id == card_set.id, ColourCardShot.camera_index == camera_index)
                .one_or_none())
        try:
            return _save_shot(db, shot, card_set, camera_index, entry, hw_id, user, camera_config, metadata,
                              camera_settings, volume, root, folder, moves, master, preview, has_preview,
                              master_tmp, preview_tmp)
        except HTTPException:
            raise
        except Exception as exc:
            logger.exception(f"Colour card shot on camera {camera_index} was not saved: {exc}")
            raise refusal(502, CAPTURE_FAILED, CAPTURE_FAILED_MESSAGE)
    finally:
        guard.release()
        for leftover in written:
            try:
                Path(leftover).unlink(missing_ok=True)
            except OSError:
                pass


def _backup_name(path: Path) -> Path:
    """`<stem>.old-<8 hex><suffix>` beside `path`: where a shot's earlier file waits while its replacement is saved."""
    return path.with_name(f"{path.stem}.old-{secrets.token_hex(4)}{path.suffix}")


def _set_aside_earlier_files(shot, moves, backups, kept) -> None:
    """Step 2 of _save_shot: rename the earlier shot's files, and any file at a new file's name, to backup names.

    Each (original, backup) pair is added to `backups` as it is made, so a
    failure part way leaves `backups` naming every rename done; a file at a
    new file's name that no row holds is also added to `kept`.
    """
    if shot is not None:
        from app.core.paths import resolve_within_storage
        for raw in _shot_files(shot):
            old = resolve_within_storage(raw) if raw else None
            if old is not None and old.is_file():
                backup = _backup_name(old)
                os.replace(old, backup)
                backups.append((old, backup))
    for _src, dst in moves:
        if dst.is_file():
            backup = _backup_name(dst)
            os.replace(dst, backup)
            backups.append((dst, backup))
            kept.append(backup)
            logger.warning(f"Colour card: {dst.name} was at the name of a shot and no row held it; "
                           f"kept as {backup.name}")


def _shot_hardware_id(camera_config, entry, hw_id):
    """The hardware id a shot records: the body the backend reported, else the set's entry, else the registry's."""
    if getattr(camera_config, "body_reported", False) is True:
        return camera_config.body_id
    return entry.get("hardware_id") or hw_id


def _calibration_files(master, preview, has_preview, sha, preview_sha, rotate) -> list:
    """The `files` of a shot's manifest line: the master, and a RAW master's preview."""
    from app.core.paths import CALIBRATION_DIR, is_raw_suffix

    files = [{"role": "calibration", "relative_path": f"{CALIBRATION_DIR}/{master.name}",
              "bytes": master.stat().st_size, "mimetype": "image/jpeg" if not is_raw_suffix(master)
              else "application/octet-stream", "sha256": sha, "rotate_deg": rotate}]
    if has_preview:
        files.append({"role": "calibration_preview", "relative_path": f"{CALIBRATION_DIR}/{preview.name}",
                      "bytes": preview.stat().st_size, "mimetype": "image/jpeg", "sha256": preview_sha,
                      "rotate_deg": rotate})
    return files


def _put_earlier_files_back(placed, backups) -> None:
    """Undo steps 2 and 3 of a failed _save_shot: remove the new files placed, rename the backups back."""
    for dst in placed:
        try:
            dst.unlink(missing_ok=True)
        except OSError:
            pass
    for old, backup in backups:
        try:
            os.replace(backup, old)
        except OSError as exc:
            logger.error(f"Colour card: the earlier shot {old} could not be put back from {backup}: {exc}")


def _remove_backups(backups, kept) -> None:
    """Step 5 of _save_shot: remove the earlier shot's backups; a kept file stays under its backup name."""
    for _old, backup in backups:
        if backup in kept:
            continue
        try:
            backup.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(f"Colour card: could not remove {backup}: {exc}")


def _save_shot(db, shot, card_set, camera_index, entry, hw_id, user, camera_config, metadata, camera_settings,
               volume, root, folder, moves, master, preview, has_preview, master_tmp, preview_tmp):
    """Save a shot written under its temporary names; the camera's earlier shot is removed only once this one is committed.

    The order, so that a failure at any step leaves the earlier shot's row
    and files as they were:

    1. the new files are hashed under their temporary names;
    2. each file of the earlier shot is renamed to a backup name
       (`<name>.old-<hex>`) in the same folder, and so is any other file
       still at one of the new files' names, which no row holds (module
       header) and which is kept;
    3. the new files are renamed to the shot's names;
    4. the shot's manifest line is appended and the row updated (new
       capture id, names, digests) in one transaction, which is committed;
    5. the backups of the earlier shot are removed; a kept file stays under
       its backup name, where integrity reports it as an orphan file.

    A failure in 1 to 4 rolls the row back, removes the new files placed in
    3, renames the backups back and removes the temporary files. The line of
    a failed commit stays in the append-only manifest, naming a capture id
    no row has; such a line makes no file known (app.core.integrity).

    Between 3 and the commit the row still holds the earlier shot's digest
    while the new file is at its path. A crash in that window leaves the new
    bytes at the path, the earlier row and the earlier bytes in the backup:
    integrity reports the shot's digest mismatch (colour_card_mismatches)
    and the backup as an orphan file. A crash between 2 and 3 leaves no file
    at the row's path, reported as a missing shot file, with the backup as
    an orphan.
    """
    from app.models.colour_card import ColourCardShot
    from capture.camera import recorded_rotation
    from capture.manifestHandler import append_calibration_record
    from capture.project_manager import volume_root
    from capture.utils import compute_sha256

    sha = compute_sha256(str(master_tmp))
    preview_sha = compute_sha256(str(preview_tmp)) if has_preview else None
    backups: List[Tuple[Path, Path]] = []
    kept: List[Path] = []
    placed: List[Path] = []
    try:
        _set_aside_earlier_files(shot, moves, backups, kept)
        for src, dst in moves:
            os.replace(src, dst)
            placed.append(dst)
        rotate = recorded_rotation(camera_config)
        capture_id = str(uuid.uuid4())
        settings = shot_settings(camera_settings, metadata, preview if has_preview else master)
        role = entry.get("role")
        hw_identity = _shot_hardware_id(camera_config, entry, hw_id)
        files = _calibration_files(master, preview, has_preview, sha, preview_sha, rotate)
        fields = dict(hardware_id=hw_identity, role=role, capture_id=capture_id, filename=master.name,
                      file_path=str(master), file_size=master.stat().st_size, sha256=sha,
                      preview_filename=preview.name if has_preview else None,
                      preview_path=str(preview) if has_preview else None,
                      preview_sha256=preview_sha, rotate_deg=rotate, captured_at=_now(),
                      captured_by=user.username, settings=settings)
        if shot is None:
            shot = ColourCardShot(set_id=card_set.id, camera_index=camera_index, **fields)
            db.add(shot)
        else:
            for name, value in fields.items():
                setattr(shot, name, value)
        append_calibration_record(volume_root(volume.filename_stem, root), {
            "capture_id": capture_id,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "set_number": card_set.number,
            "camera_index": camera_index,
            "hardware_id": hw_identity,
            "role": role,
            "files": files,
            "cameras": [{"camera_index": camera_index, "config": camera_config.to_dict(),
                         "camera_controls_metadata": metadata if isinstance(metadata, dict) else None}],
            "settings": settings,
        })
        db.commit()
    except Exception:
        db.rollback()
        _put_earlier_files_back(placed, backups)
        raise
    _remove_backups(backups, kept)
    db.refresh(shot)
    logger.info(f"Colour card: shot {master.name} taken in volume {volume.id}, capture_id={shot.capture_id}")
    return shot
