"""Colour card shots in a volume (NEH-340): when they are asked for, taking them, and what a volume holds.

A colour card shot is a photograph of a colour reference card, one per
camera, taken under the light and settings of the volume's pages, so that
the volume's colours can be corrected later. "Calibration" names the camera
and white balance calibration elsewhere (capture/calibration.py); it is
used here only where the Fisqua contract fixes the word (the `calibration/`
folder, the manifest's fields, contract 1.12 §13).

**When the unit asks.** Only while the unit's setting is on
(app.core.unit_mode.colour_card_shots) and never in a testing volume
(enabled). A volume is asked for a set (needed):

- `start`: it has no completed set and no page capture yet;
- `begun_without`: it has no completed set and has page captures (a volume
  begun before the setting was on), once: a set taken or a request skipped
  answers it;
- `settings_changed`: a setting compared for the cameras' driver differs
  from what the latest completed set recorded for that camera (COMPARED).
  Only the settings both sides have are compared. A camera whose settings
  cannot be read makes the answer unknown (None), never true.

**Settings, per driver** (read_settings). What a set records for each
camera, and what is compared:

- gphoto2 (a DSLR over PTP): `iso`, `shutter_speed`, `aperture`,
  `white_balance` and `image_format`, as GET /cameras/dslr/{i}/settings
  reads them from the camera. Compared: `iso`, `shutter_speed`, `aperture`,
  `white_balance`, since a card shot under one white balance does not
  describe pages taken under another. A set recorded before white balance
  was read has none stored, and is not asked again for it. A Canon body on
  automatic exposure or white balance reports "Auto" for these, so a change
  is not seen; a set's answer then names, for each camera, the settings it
  read as automatic (`automatic`, NEH-412), and the step says so without
  refusing the shots. Without reading the
  camera they are unknown, so a stored-only answer for a volume that has a
  set is None.
- chdk (a compact): `zoom_step`, the step the body last confirmed, held by
  the backend (ChdkBackend.held_zoom), and `image_format`, the stored
  capture format. Neither needs the camera. Compared: `zoom_step`. A CHDK
  body's shutter speed and ISO are not read back.
- picamera2 and rpicam-subprocess: nothing; the unit sets their exposure
  automatically and holds no zoom. Nothing is compared, so their sets are
  asked for at the start only.

A shot records more (shot_settings): the camera settings above, read just
before it is taken, with a gphoto2 body's exposure replaced by what the
capture read on the camera just before its shutter, None for a value it
could not read (_held_at_the_shutter); the backend's capture metadata (picamera2's exposure
time, analogue gain, colour gains, colour temperature, lens position); and
the EXIF of the JPEG written (exposure time, f-number, ISO, focal length,
white balance), where the file carries it.

**Status** (status). `present` when the volume has a taken set, no request
was skipped, every shot of its taken sets can be delivered (its files on
disk, no upload of it refused), and every current page image was captured
after the first taken set (its id is above the set's after_image_id); `skipped` when a set
exists otherwise; `none` with no completed set. Image ids give the order
because the unit's clock cannot be relied on after a power cut.

**Files.** A shot is `<stem>-cal_<nn>_c<n>.<ext>` in `<stem>/calibration/`
(`nn`, the set's number, two digits at least), and a RAW master's preview is
`<same stem>_preview.jpg` beside it (app.core.paths.preview_sidecar_of puts
it there, since the folder is not `captures/`). The backend writes under a
temporary name in the same folder, which is renamed to the shot's name once
the photograph is on disk, replacing the camera's earlier shot in the set.
A file already at one of the shot's names that is not the earlier shot's
(no row holds it: a set number given again after a database rollback) is
kept under a backup name (`<name>.old-<hex>`) instead of being replaced.
Each shot appends a `calibration` line to the volume's manifest
(capture.manifestHandler.append_calibration_record).

**Set numbers.** A new set (open_set, skip) is numbered one above the
highest number in the volume's rows, in the names in its `calibration/`
folder (shot_set_number) and in the `set_number` of its manifest's
`calibration` lines. Only a name Captua writes for a shot counts, and only
a number up to SET_NUMBER_MAX, far above any set a volume has and far
below what the set number column holds; any
other file in the folder, and any other `set_number`, is ignored. When a rollback restores a database dump, the rows no
longer name sets whose files and lines stay on the drive; their numbers are
not given again. A folder or manifest that does not exist holds no number
(a new volume has neither). When one exists and cannot be read, or the
projects drive cannot be used, the new set is refused instead of being
numbered from the rows alone.

**The body.** A shot's `hardware_id`, in its row and its manifest line, is
the body that took it: on the gphoto2 and CHDK backends the one the backend
reports under the camera lock (CameraConfig.body_id), the position's id for
a body with no identity; on picamera2 and rpicam-subprocess, whose bodies are
fixed at their positions, the one the set recorded when it was opened, else
the one read when the shot was asked for.

**The format.** A shot is taken only in the format stored for the body
(CameraConfig.stored_format_required). A gphoto2 body that refuses that
format, or whose identity is ambiguous so that it cannot be read, is
refused 409 with the code of CaptureFormatNotSetError and the camera's
index, before the shutter; nothing is kept.

This module holds the rules, the settings, the answers and the requests
but one. Taking and saving a shot (take_shot) is in
app.core.colour_card_shot, and the volume's `calibration` in its Fisqua
manifest (evaluate, manifest_problems, uploadable_counts) in
app.core.colour_card_manifest.

Its tests are in backend/tests/unit (test_colour_card*.py,
test_adopt_colour_card.py, test_unit_exposure.py); run them with pytest
from backend/.

Version: 0.5.0
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.paths import RAW_SIDECAR_SUFFIX, RAW_SUFFIXES

logger = logging.getLogger(__name__)

START, BEGUN_WITHOUT, SETTINGS_CHANGED = "start", "begun_without", "settings_changed"
PRESENT, SKIPPED, NONE = "present", "skipped", "none"
TAKEN = "taken"

# What is compared for "settings changed", per driver (module header).
COMPARED: Dict[str, Tuple[str, ...]] = {
    "gphoto2": ("iso", "shutter_speed", "aperture", "white_balance"),
    "chdk": ("zoom_step",),
}

NOT_ENABLED = "colour_card_not_enabled"
NOT_ENABLED_MESSAGE = "Colour card shots are not asked for in this volume."
STEM_REQUIRED = "stem_required"
STEM_REQUIRED_MESSAGE = "This volume has no file name stem. Give it one before taking colour card shots in it."
SET_NOT_FOUND = "colour_card_set_not_found"
SET_NOT_FOUND_MESSAGE = "This volume has no such set of colour card shots."
SET_CLOSED = "colour_card_set_closed"
SET_CLOSED_MESSAGE = "This set of colour card shots is already finished."
CAMERA_NOT_IN_SET = "colour_card_camera_not_in_set"
CAMERA_NOT_IN_SET_MESSAGE = "This camera takes no shot in this set."
SHOTS_MISSING = "colour_card_shots_missing"
SHOTS_MISSING_MESSAGE = "Every camera must take its shot before the set is finished."
CAMERA_BUSY = "camera_busy"
CAMERA_BUSY_MESSAGE = "This camera is taking another colour card shot."
CAMERA_NOT_CONNECTED = "camera_not_connected"
CAMERA_NOT_CONNECTED_MESSAGE = "This camera is not connected."
CAPTURE_FAILED = "colour_card_capture_failed"
CAPTURE_FAILED_MESSAGE = "The camera did not take the colour card shot."
SHOT_NOT_FOUND = "colour_card_shot_not_found"
SHOT_NOT_FOUND_MESSAGE = "This volume has no such colour card shot."
NO_PREVIEW = "colour_card_no_preview"
NO_PREVIEW_MESSAGE = "This colour card shot has no image a browser can show."
PENDING = "colour_card_pending"
PENDING_MESSAGE = "This volume's colour card shots come before its pages. Take them or skip them, then capture."
FIRST_SET = "colour_card_first_set"
FIRST_SET_MESSAGE = ("This is the volume's first set of colour card shots, so it cannot be discarded. "
                     "Take the shots or skip them.")
FOLDER_UNREADABLE = "colour_card_folder_unreadable"
FOLDER_UNREADABLE_MESSAGE = ("This volume's calibration folder or manifest could not be read, so the next set's number "
                             "is not known. Check the projects drive and try again.")


def refusal(status: int, code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message, **extra})


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# Whether a volume is asked
# ---------------------------------------------------------------------------

def setting_on(db: Session) -> bool:
    from app.core import unit_mode

    return unit_mode.colour_card_shots(db)


def enabled(db: Session, volume, setting: Optional[bool] = None) -> bool:
    """The unit's setting is on and the volume is not testing work."""
    if bool(getattr(volume, "testing", False)):
        return False
    return setting_on(db) if setting is None else bool(setting)


def _sets(db: Session, volume_id: int) -> list:
    from app.models.colour_card import ColourCardSet

    return (db.query(ColourCardSet).filter(ColourCardSet.volume_id == volume_id)
            .order_by(ColourCardSet.number).all())


def _completed(sets) -> list:
    return [s for s in sets if s.outcome is not None]


def _page_image_ids(db: Session, volume_id: int) -> List[int]:
    """The ids of the volume's current page images, in capture order."""
    from app.models.record import Record, RecordImage

    return [i for (i,) in db.query(RecordImage.id)
            .join(Record, RecordImage.record_id == Record.id)
            .filter(Record.volume_id == volume_id, RecordImage.is_current.is_(True))
            .order_by(RecordImage.id).all()]


def _has_pages(db: Session, volume_id: int) -> bool:
    from app.models.record import Record, RecordImage

    return db.query(RecordImage.id).join(Record, RecordImage.record_id == Record.id).filter(
        Record.volume_id == volume_id).first() is not None


def _status_of(completed, first_page_id: Optional[int], undeliverable=frozenset()) -> str:
    if not completed:
        return NONE
    if any(s.outcome != TAKEN or s.id in undeliverable for s in completed):
        return SKIPPED
    first = min(s.after_image_id or 0 for s in completed)
    if first_page_id is not None and first_page_id <= first:
        return SKIPPED
    return PRESENT


def status(db: Session, volume) -> str:
    """`present`, `skipped` or `none` (module header)."""
    ids = _page_image_ids(db, volume.id)
    return _status_of(_completed(_sets(db, volume.id)), ids[0] if ids else None, undeliverable_sets(db, volume.id))


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _backend():
    from capture.service import get_backend

    return get_backend()


def read_settings(camera_index: int, *, read_camera: bool) -> Optional[dict]:
    """The camera's settings the driver can give (module header), or None when they cannot be read.

    With `read_camera` false nothing is sent to a camera: a gphoto2 camera's
    exposure is then unknown (None).
    """
    try:
        backend = _backend()
        name = backend.get_backend_name()
        if name == "gphoto2":
            if not read_camera:
                return None
            raw = backend.get_dslr_settings(camera_index)
            return {k: raw.get(k) for k in ("iso", "shutter_speed", "aperture", "white_balance", "image_format")}
        if name == "chdk":
            held = backend.held_zoom(camera_index)
            if held is None:
                return None
            fmt = backend.capture_image_format(camera_index)
            return {"zoom_step": held.get("zoom_step"), "image_format": fmt if isinstance(fmt, str) else "JPEG"}
        return {}
    except Exception as exc:  # a camera that does not answer is unknown, never a failure of the request
        logger.warning(f"Colour card: the settings of camera {camera_index} could not be read: {exc!r}")
        return None


def _held_at_the_shutter(read: Optional[dict], camera_config) -> Optional[dict]:
    """The settings a shot records: those read before it, with the exposure the capture read before its shutter.

    A gphoto2 capture reads the exposure again under the camera lock and
    may set a value back (GPhoto2Backend.capture_image); it leaves what the
    camera then held on the configuration as exposure_held, None for a value
    it could not read. Those replace the values read before the shot. A
    capture that leaves none (nothing chosen for the unit, another driver)
    changes nothing.
    """
    held = getattr(camera_config, "exposure_held", None)
    if not isinstance(held, dict) or not held:
        return read
    return {**(read or {}), **held}


def driver_name() -> Optional[str]:
    try:
        return _backend().get_backend_name()
    except Exception:
        return None


def settings_differ(recorded: Optional[dict], current: Optional[dict], keys: Iterable[str]) -> bool:
    """Whether a compared setting both sides have differs."""
    if not recorded or not current:
        return False
    for key in keys:
        a, b = recorded.get(key), current.get(key)
        if a is not None and b is not None and str(a) != str(b):
            return True
    return False


def needed(db: Session, volume, *, read_cameras: bool, setting: Optional[bool] = None) -> tuple:
    """(needed, reason): True with `start`, `begun_without` or `settings_changed`; False; or None when unknown."""
    if not enabled(db, volume, setting):
        return False, None
    completed = _completed(_sets(db, volume.id))
    if not completed:
        return True, (BEGUN_WITHOUT if _has_pages(db, volume.id) else START)
    latest = completed[-1]
    keys = COMPARED.get(driver_name() or "", ())
    if not keys:
        return False, None
    unknown = False
    for cam in latest.cameras or []:
        current = read_settings(int(cam.get("camera_index", 0)), read_camera=read_cameras)
        if current is None:
            unknown = True
            continue
        if settings_differ(cam.get("settings"), current, keys):
            return True, SETTINGS_CHANGED
    if unknown:
        return None, None
    return False, None


def refuse_page_while_pending(db: Session, volume) -> None:
    """409 colour_card_pending while the volume is asked for a set at its start or once after being begun without one.

    The page capture routes call it for a new page, an insert included, and
    never for a retake. needed() is asked with read_cameras false, so no
    camera is read: `start` and `begun_without` are decided from the
    database alone, `settings_changed` (which CHDK's held zoom step can
    still give) stays a request the capture screen makes, and an unknown
    answer (None, a gphoto2 volume that has a set) refuses nothing. The
    detail carries the reason.
    """
    is_needed, reason = needed(db, volume, read_cameras=False)
    if is_needed and reason in (START, BEGUN_WITHOUT):
        raise refusal(409, PENDING, PENDING_MESSAGE, reason=reason)


def _exif_settings(path: Path) -> dict:
    """Exposure time, f-number, ISO, focal length and white balance from a JPEG's EXIF; empty when it has none."""
    try:
        from PIL import Image

        with Image.open(path) as img:
            exif = img.getexif()
            sub = exif.get_ifd(0x8769) if exif else {}
    except Exception:
        return {}
    names = {33434: "exposure_time", 33437: "f_number", 34855: "iso", 37386: "focal_length", 41987: "white_balance"}
    out = {}
    for tag, name in names.items():
        value = sub.get(tag) if sub else None
        if value is None:
            continue
        if isinstance(value, (tuple, list)):
            value = value[0] if value else None
        try:
            out[name] = float(value) if not isinstance(value, int) else value
        except (TypeError, ValueError):
            out[name] = str(value)
    return out


_METADATA_NAMES = {"ExposureTime": "exposure_time_us", "AnalogueGain": "analogue_gain",
                   "DigitalGain": "digital_gain", "ColourGains": "colour_gains",
                   "ColourTemperature": "colour_temperature", "LensPosition": "lens_position"}


def shot_settings(camera: Optional[dict], metadata, displayed: Optional[Path]) -> dict:
    """What a shot records (module header): {"driver", "camera", "capture", "exif"}."""
    capture = {}
    if isinstance(metadata, dict):
        for key, name in _METADATA_NAMES.items():
            if key in metadata:
                value = metadata[key]
                capture[name] = list(value) if isinstance(value, (tuple, list)) else value
    return {"driver": driver_name(), "camera": camera, "capture": capture,
            "exif": _exif_settings(displayed) if displayed is not None else {}}


# ---------------------------------------------------------------------------
# Serialised
# ---------------------------------------------------------------------------

def _is_raw_name(name: str) -> bool:
    from app.core.paths import is_raw_suffix

    return is_raw_suffix(Path(name))


def shot_url(volume_id: int, shot_id: int) -> str:
    return f"/volumes/{volume_id}/colour-card/shots/{shot_id}/preview"


def shot_dict(shot, volume_id: int) -> dict:
    return {
        "id": shot.id,
        "camera_index": shot.camera_index,
        "hardware_id": shot.hardware_id,
        "role": shot.role,
        "capture_id": shot.capture_id,
        "filename": shot.filename,
        "sha256": shot.sha256,
        "preview_filename": shot.preview_filename,
        "preview_sha256": shot.preview_sha256,
        # Whether a browser can be shown the shot: a JPEG master, or a RAW
        # master whose preview was extracted when it was taken.
        "preview": bool(shot.preview_path) or not _is_raw_name(shot.filename),
        "rotate_deg": shot.rotate_deg,
        "captured_at": shot.captured_at.isoformat() if shot.captured_at else None,
        "captured_by": shot.captured_by,
        "settings": shot.settings,
        "url": shot_url(volume_id, shot.id),
    }


def delivery(db: Session, card_set) -> tuple:
    """(delivery, delivery_reason) of a taken set; (None, None) for an open or skipped set.

    `sent`: every object verified offsite. `waiting`, with the reason the
    uploader last skipped one of its objects for, or None when none was
    skipped. `undeliverable`, with `file_missing` or `upload_refused` (an
    upload refused, which a skip repeated image_upload_cards.SKIP_LIMIT times
    becomes).
    """
    if card_set.outcome != TAKEN:
        return None, None
    shots = list(card_set.shots)
    rows = _objects(db, [s.id for s in shots])
    for shot in shots:
        reason = _undeliverable_reason(shot, rows)
        if reason is not None:
            return "undeliverable", reason
    verified = all(_verified(rows.get((s.id, "shot"))) and (not s.preview_path or _verified(rows.get((s.id, "preview"))))
                   for s in shots)
    if verified:
        return "sent", None
    # Why it waits, when the uploader skipped an object of it
    # (app.core.image_upload: staging_failed, file_unstable,
    # listed_without_sha1, unverified); None while nothing was tried yet.
    skipped = next((row.last_skip_reason for s in shots for k in ("shot", "preview")
                    for row in [rows.get((s.id, k))] if row is not None and row.last_skip_reason), None)
    return "waiting", skipped


def _unit_exposure() -> Optional[dict]:
    try:
        from capture.camera_registry import CameraRegistry

        return CameraRegistry().get_exposure()
    except Exception as exc:
        logger.warning(f"Colour card: the unit's exposure could not be read: {exc!r}")
        return None


def _cameras_with_automatic(cameras) -> list:
    """The set's cameras, each with `automatic`: the settings it read as automatic when the set opened (NEH-412).

    A setting the unit chose and the camera read back with that value is not
    listed (capture.exposure.automatic_keys). Not stored: computed for the
    answer from the settings the set recorded.
    """
    from capture.exposure import automatic_keys

    cameras = list(cameras or [])
    if not any(isinstance(c, dict) and c.get("settings") for c in cameras):
        return [dict(c, automatic=[]) if isinstance(c, dict) else c for c in cameras]
    chosen = _unit_exposure()
    return [
        dict(c, automatic=automatic_keys(c.get("settings"), chosen)) if isinstance(c, dict) else c
        for c in cameras
    ]


def set_dict(card_set) -> dict:
    from sqlalchemy.orm import object_session

    state, reason = delivery(object_session(card_set), card_set)
    return {
        "id": card_set.id,
        "number": card_set.number,
        "outcome": card_set.outcome,
        "capture_mode": card_set.capture_mode,
        "cameras": _cameras_with_automatic(card_set.cameras),
        "opened_at": card_set.opened_at.isoformat() if card_set.opened_at else None,
        "opened_by": card_set.opened_by,
        "completed_at": card_set.completed_at.isoformat() if card_set.completed_at else None,
        "completed_by": card_set.completed_by,
        "shots": [shot_dict(s, card_set.volume_id) for s in card_set.shots],
        # Whether the taken set's shots are offsite (evaluate's limit: a set
        # that could not be delivered is carried by the volume's next handover).
        "delivery": state,
        "delivery_reason": reason,
    }


def volume_answer(db: Session, volume, *, read_cameras: bool) -> dict:
    """The GET /volumes/{id}/colour-card body."""
    if bool(getattr(volume, "testing", False)):
        return {"enabled": False, "needed": False, "reason": None, "status": NONE, "sets": []}
    on = enabled(db, volume)
    is_needed, reason = needed(db, volume, read_cameras=read_cameras) if on else (False, None)
    return {"enabled": on, "needed": is_needed, "reason": reason, "status": status(db, volume),
            "sets": [set_dict(s) for s in _sets(db, volume.id)]}


def summaries(db: Session, volumes) -> Dict[int, dict]:
    """The `colour_card` object of each volume in a list or detail answer, from the database alone.

    A fixed number of queries whatever the number of volumes, and no file is
    looked at: the status is from the rows (sets taken and skipped, pages
    before the first set), so it can read `present` for a volume whose shot
    file has since gone missing. GET /volumes/{id}/colour-card, the
    manifest and integrity look at the files and report it.
    """
    from app.models.colour_card import ColourCardSet
    from app.models.record import Record, RecordImage

    volumes = list(volumes)
    setting = setting_on(db)
    out: Dict[int, dict] = {}
    asked = [v.id for v in volumes if enabled(db, v, setting)]
    for v in volumes:
        out[v.id] = {"enabled": False}
    if not asked:
        return out
    sets: Dict[int, list] = {}
    for s in (db.query(ColourCardSet).filter(ColourCardSet.volume_id.in_(asked),
                                             ColourCardSet.outcome.isnot(None))
              .order_by(ColourCardSet.number)):
        sets.setdefault(s.volume_id, []).append(s)
    firsts = dict(db.query(Record.volume_id, func.min(RecordImage.id))
                  .join(RecordImage, RecordImage.record_id == Record.id)
                  .filter(Record.volume_id.in_(asked), RecordImage.is_current.is_(True))
                  .group_by(Record.volume_id).all())
    for cid in asked:
        completed = sets.get(cid, [])
        out[cid] = {"enabled": True, "status": _status_of(completed, firsts.get(cid)),
                    "sets": sum(1 for s in completed if s.outcome == TAKEN)}
    return out


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------

def _locked_volume(db: Session, volume_id: int):
    """The volume's row, locked; 409 `adoption_unfinished` while an adoption's journal names it.

    Every change to a volume's sets and shots (open_set, skip, complete,
    take_shot) starts here, so none runs on a volume whose shots an
    unfinished adoption may be moving (app.core.adopt_journal). The journal
    is read again once the lock is held, in the transaction the change
    commits in: a request that waited for the lock while an adoption held it
    sees the journal the adoption left. The read before the lock only
    refuses early. A volume an adoption closed (Volume.captures_adopted_at)
    is refused `captures_adopted_away`, read under the same lock: its next
    set would be number 1 again, under a file name whose old key a retired
    row holds, and it exists only to be deleted.
    """
    from app.core import volume_stem
    from app.core.adopt_journal import refuse_if_adopted_away, refuse_if_journaled

    refuse_if_journaled([volume_id])
    volume = volume_stem.locked_volume_query(db, volume_id).first()
    if volume is None:
        raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
    try:
        refuse_if_journaled([volume_id])
    except HTTPException:
        db.rollback()
        raise
    try:
        refuse_if_adopted_away(db, [volume_id])
    except HTTPException:
        db.rollback()
        raise
    return volume


def _refuse_unless_asked(db: Session, volume) -> None:
    if not enabled(db, volume):
        db.rollback()
        raise refusal(409, NOT_ENABLED, NOT_ENABLED_MESSAGE)
    if volume.filename_stem is None:
        db.rollback()
        raise refusal(409, STEM_REQUIRED, STEM_REQUIRED_MESSAGE)


def _capture_mode(db: Session, volume, requested: Optional[str]) -> str:
    """The set's mode: the one asked for, else the volume's latest record's, else dual when camera 1 is connected."""
    if requested in ("single", "dual"):
        return requested
    from app.models.record import Record

    latest = (db.query(Record.capture_mode).filter(Record.volume_id == volume.id)
              .order_by(Record.id.desc()).first())
    if latest is not None and latest[0] in ("single", "dual"):
        return latest[0]
    try:
        from capture.service import is_camera_connected

        return "dual" if is_camera_connected(1) else "single"
    except Exception:
        return "single"


def _camera_identity(camera_index: int, capture_mode: str) -> tuple:
    """(hardware_id, role) of the camera at the index, from the camera registry; role `single` in a single set."""
    hw_id, role = None, None
    try:
        from capture.camera_registry import CameraRegistry

        hw_id, data = CameraRegistry().get_camera_by_index(camera_index)
        role = (data or {}).get("role")
    except Exception as exc:
        logger.warning(f"Colour card: camera {camera_index}'s identity could not be read: {exc!r}")
    if capture_mode == "single":
        role = "single"
    return hw_id, role if role in ("left", "right", "single") else None


def _cameras(capture_mode: str, camera_index: Optional[int]) -> List[int]:
    if capture_mode == "dual":
        return [0, 1]
    return [camera_index if camera_index is not None else 0]


def _camera_entries(capture_mode: str, camera_index: Optional[int]) -> List[dict]:
    entries = []
    for index in _cameras(capture_mode, camera_index):
        hw_id, role = _camera_identity(index, capture_mode)
        entries.append({"camera_index": index, "hardware_id": hw_id, "role": role,
                        "settings": read_settings(index, read_camera=True)})
    return entries


def _open_set(db: Session, volume_id: int):
    from app.models.colour_card import ColourCardSet

    return (db.query(ColourCardSet).filter(ColourCardSet.volume_id == volume_id,
                                           ColourCardSet.outcome.is_(None))
            .order_by(ColourCardSet.number.desc()).first())


def _numbers_on_disk(stem: str) -> List[int]:
    """Set numbers in the names of the volume's `calibration/` folder and in its manifest's `calibration` lines.

    A folder or manifest that does not exist gives none. One that exists
    and cannot be read raises OSError; a projects drive that cannot be used
    raises StorageUnavailableError (capture.project_manager.projects_root).
    """
    import json

    from app.core.paths import CALIBRATION_DIR
    from capture.manifestHandler import CALIBRATION_RECORD_TYPE
    from capture.project_manager import projects_root, volume_root

    root = volume_root(stem, projects_root())
    numbers: List[int] = []
    try:
        with os.scandir(root / CALIBRATION_DIR) as entries:
            for entry in entries:
                number = shot_set_number(stem, entry.name)
                if number is not None:
                    numbers.append(number)
    except FileNotFoundError:
        pass
    try:
        with open(root / "metadata" / "manifest.jsonl", "rb") as manifest:
            for raw in manifest:
                if CALIBRATION_RECORD_TYPE.encode() not in raw:
                    continue
                try:
                    line = json.loads(raw)
                except ValueError:
                    continue
                if not (isinstance(line, dict) and line.get("record_type") == CALIBRATION_RECORD_TYPE):
                    continue
                number = line.get("set_number")
                if type(number) is int and 0 <= number <= SET_NUMBER_MAX:
                    numbers.append(number)
    except FileNotFoundError:
        pass
    return numbers


def _next_number(db: Session, volume) -> int:
    """One above every set number of the volume's rows, its calibration folder and its manifest (module header).

    Refuses 503 `colour_card_folder_unreadable` when the folder or the
    manifest exists and cannot be read; the rollback of the caller's
    transaction releases the volume's lock.
    """
    from app.models.colour_card import ColourCardSet
    from app.core.storage_override import StorageUnavailableError

    top = db.query(func.max(ColourCardSet.number)).filter(ColourCardSet.volume_id == volume.id).scalar()
    try:
        on_disk = _numbers_on_disk(volume.filename_stem)
    except StorageUnavailableError:
        db.rollback()
        raise
    except OSError as exc:
        db.rollback()
        logger.error(f"Colour card: volume {volume.id}'s calibration folder or manifest could not be read: {exc}")
        raise refusal(503, FOLDER_UNREADABLE, FOLDER_UNREADABLE_MESSAGE)
    return max([top or 0, *on_disk]) + 1


def _last_image_id(db: Session) -> int:
    from app.models.record import RecordImage

    return db.query(func.max(RecordImage.id)).scalar() or 0


def open_set(db: Session, volume_id: int, user, capture_mode: Optional[str] = None,
             camera_index: Optional[int] = None):
    """The volume's open set, or a new one recording the cameras' current settings; committed."""
    from app.models.colour_card import ColourCardSet

    volume = _locked_volume(db, volume_id)
    _refuse_unless_asked(db, volume)
    existing = _open_set(db, volume_id)
    if existing is not None:
        db.commit()
        return existing
    mode = _capture_mode(db, volume, capture_mode)
    card_set = ColourCardSet(volume_id=volume_id, number=_next_number(db, volume),
                             capture_mode=mode, cameras=_camera_entries(mode, camera_index),
                             opened_at=_now(), opened_by=user.username)
    db.add(card_set)
    db.commit()
    db.refresh(card_set)
    logger.info(f"Colour card: set {card_set.number} opened in volume {volume_id} ({mode})")
    return card_set


def _remove_files(paths: Iterable[Optional[str]]) -> None:
    from app.core.paths import resolve_within_storage

    for raw in paths:
        p = resolve_within_storage(raw) if raw else None
        if p is None:
            continue
        try:
            p.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(f"Colour card: could not remove {p}: {exc}")


def _shot_files(shot) -> list:
    from app.core.paths import raw_sidecar_of

    files = [shot.file_path, shot.preview_path]
    if shot.file_path and not shot.file_path.lower().endswith(".raw"):
        files.append(str(raw_sidecar_of(Path(shot.file_path))))
    return files


def skip(db: Session, volume_id: int, user, capture_mode: Optional[str] = None,
         camera_index: Optional[int] = None):
    """Record a skipped request: the open set, its shots removed, or a new set with the current settings; committed."""
    from app.models.colour_card import ColourCardSet

    volume = _locked_volume(db, volume_id)
    _refuse_unless_asked(db, volume)
    card_set = _open_set(db, volume_id)
    removed = []
    if card_set is None:
        mode = _capture_mode(db, volume, capture_mode)
        card_set = ColourCardSet(volume_id=volume_id, number=_next_number(db, volume),
                                 capture_mode=mode, cameras=_camera_entries(mode, camera_index),
                                 opened_at=_now(), opened_by=user.username)
        db.add(card_set)
    else:
        for shot in list(card_set.shots):
            removed.extend(_shot_files(shot))
            card_set.shots.remove(shot)
    card_set.outcome = "skipped"
    card_set.completed_at = _now()
    card_set.completed_by = user.username
    card_set.after_image_id = _last_image_id(db)
    db.commit()
    db.refresh(card_set)
    _remove_files(removed)
    logger.info(f"Colour card: set {card_set.number} skipped in volume {volume_id} by {user.username}")
    return card_set


def _set_of(db: Session, volume_id: int, set_id: int):
    from app.models.colour_card import ColourCardSet

    card_set = db.get(ColourCardSet, set_id)
    if card_set is None or card_set.volume_id != volume_id:
        db.rollback()
        raise refusal(404, SET_NOT_FOUND, SET_NOT_FOUND_MESSAGE)
    return card_set


def complete(db: Session, volume_id: int, set_id: int, user):
    """Mark the set taken; refused unless every camera of its mode has a shot. Committed."""
    volume = _locked_volume(db, volume_id)
    _refuse_unless_asked(db, volume)
    card_set = _set_of(db, volume_id, set_id)
    if card_set.outcome is not None:
        db.rollback()
        raise refusal(409, SET_CLOSED, SET_CLOSED_MESSAGE)
    have = {s.camera_index for s in card_set.shots}
    wanted = [int(c["camera_index"]) for c in card_set.cameras or []]
    missing = [i for i in wanted if i not in have]
    if missing:
        db.rollback()
        raise refusal(409, SHOTS_MISSING, SHOTS_MISSING_MESSAGE, missing_camera_indexes=missing)
    card_set.outcome = TAKEN
    card_set.completed_at = _now()
    card_set.completed_by = user.username
    card_set.after_image_id = _last_image_id(db)
    db.commit()
    db.refresh(card_set)
    logger.info(f"Colour card: set {card_set.number} taken in volume {volume_id}")
    return card_set


def discard(db: Session, volume_id: int, set_id: int, user) -> dict:
    """Delete an open set that follows a closed one, with its shots and their files; committed.

    The operator cancels a later attempt at a volume's shots with it
    (NEH-515): no outcome is recorded, and the volume's earlier sets stay as
    they were. Refused 404 `colour_card_set_not_found` for a set of another
    volume, 409 `colour_card_set_closed` for a set taken or skipped, and 409
    `colour_card_first_set` while no earlier set of the volume is closed, so
    the volume's first request is answered only by its shots or a skip. The
    set's number is not given again when its shots left names or manifest
    lines (module header).
    """
    from app.models.colour_card import ColourCardSet

    volume = _locked_volume(db, volume_id)
    _refuse_unless_asked(db, volume)
    card_set = _set_of(db, volume_id, set_id)
    if card_set.outcome is not None:
        db.rollback()
        raise refusal(409, SET_CLOSED, SET_CLOSED_MESSAGE)
    earlier = (db.query(ColourCardSet.id)
               .filter(ColourCardSet.volume_id == volume_id, ColourCardSet.number < card_set.number,
                       ColourCardSet.outcome.isnot(None))
               .first())
    if earlier is None:
        db.rollback()
        raise refusal(409, FIRST_SET, FIRST_SET_MESSAGE)
    number = card_set.number
    removed = [f for shot in card_set.shots for f in _shot_files(shot)]
    db.delete(card_set)
    db.commit()
    _remove_files(removed)
    logger.info(f"Colour card: set {number} discarded in volume {volume_id} by {user.username}")
    return {"id": set_id, "number": number, "discarded": True}


# A shot's name: `<stem>{SHOT_MARK}<nn>{CAMERA_MARK}<n>`, then its suffix (module header).
SHOT_MARK, CAMERA_MARK = "-cal_", "_c"


def shot_stem(stem: str, number: int, camera_index: int) -> str:
    return f"{stem}{SHOT_MARK}{number:02d}{CAMERA_MARK}{camera_index}"


# The highest set number counted from a name or a manifest line. A volume
# has a handful of sets; a higher number in a name is not a set Captua made.
# The bound is far below the INTEGER column of colour_card_sets.number, so a
# name cannot bring the numbers the rows then continue from near its end.
SET_NUMBER_MAX = 9999

# What follows a shot_stem in the names take_shot and _save_shot write: a
# master's or an extra file's suffix (the capture encodings of CameraConfig,
# a RAW suffix, a raw sidecar's `.raw`), `_preview.jpg`, a backup name's
# `.old-<hex>` before either, or a temporary name's `.part-<hex>` before
# either (the backend may change the temporary master's suffix).
_SHOT_SUFFIX = "|".join(sorted({"jpg", "jpeg", "png", "bmp", "rgb", "yuv420", RAW_SIDECAR_SUFFIX.lstrip(".")}
                               | {suffix.lstrip(".") for suffix in RAW_SUFFIXES}))
_HEX = "[0-9a-f]{8}"
_SHOT_TAIL = re.compile(
    rf"(?:\.part-{_HEX})?(?:_preview(?:\.old-{_HEX})?\.jpg|(?:\.old-{_HEX})?\.(?i:{_SHOT_SUFFIX}))")


def shot_set_number(stem: str, name: str) -> Optional[int]:
    """The set number in `name` when it is a name Captua writes for a shot of `stem`; else None.

    The name must be a shot_stem of `stem` exactly (the number and camera
    read from it, put back through shot_stem, give the same characters),
    followed by one of the tails Captua writes (_SHOT_TAIL): a suffix,
    `_preview.jpg`, or a temporary or backup name's `.part-<hex>` or
    `.old-<hex>`, so every file a shot leaves keeps its number. Any other
    file in the folder (a note, a copy under another name) is ignored, and
    so is a number above SET_NUMBER_MAX.
    """
    head = f"{stem}{SHOT_MARK}"
    if not name.startswith(head):
        return None
    digits, mark, rest = name[len(head):].partition(CAMERA_MARK)
    if not mark or not (digits.isascii() and digits.isdigit()):
        return None
    camera = rest[:len(rest) - len(rest.lstrip("0123456789"))]
    if not camera:
        return None
    number = int(digits)
    end = len(head) + len(digits) + len(mark) + len(camera)
    if name[:end] != shot_stem(stem, number, int(camera)):
        return None
    if number > SET_NUMBER_MAX or not _SHOT_TAIL.fullmatch(name[end:]):
        return None
    return number


def shot_of(db: Session, volume_id: int, shot_id: int):
    from app.models.colour_card import ColourCardSet, ColourCardShot

    shot = db.get(ColourCardShot, shot_id)
    if shot is None:
        raise refusal(404, SHOT_NOT_FOUND, SHOT_NOT_FOUND_MESSAGE)
    card_set = db.get(ColourCardSet, shot.set_id)
    if card_set is None or card_set.volume_id != volume_id:
        raise refusal(404, SHOT_NOT_FOUND, SHOT_NOT_FOUND_MESSAGE)
    return shot


# ---------------------------------------------------------------------------
# A volume's shots on disk
# ---------------------------------------------------------------------------

def volume_shots(db: Session, volume_id: int) -> list:
    """Every shot of the volume, in set and camera order."""
    from app.models.colour_card import ColourCardSet, ColourCardShot

    return (db.query(ColourCardShot).join(ColourCardSet, ColourCardShot.set_id == ColourCardSet.id)
            .filter(ColourCardSet.volume_id == volume_id)
            .order_by(ColourCardSet.number, ColourCardShot.camera_index).all())


def shot_file_paths(db: Session, volume_id: int) -> List[Path]:
    """The resolved paths of every file of the volume's shots (master, preview, raw buffer), as stored."""
    from app.core.paths import resolve_within_storage

    out = []
    for shot in volume_shots(db, volume_id):
        for raw in _shot_files(shot):
            p = resolve_within_storage(raw) if raw else None
            if p is not None:
                out.append(p)
    return out


def remove_volume_shots(db: Session, volume_id: int) -> list:
    """Delete the volume's sets and shots (in the caller's transaction); return the files to remove after it commits."""
    files: list = []
    for card_set in _sets(db, volume_id):
        for shot in card_set.shots:
            files.extend(_shot_files(shot))
        db.delete(card_set)
    return files


remove_files = _remove_files


# ---------------------------------------------------------------------------
# Offsite and the Fisqua manifest (contract 1.12 §13)
# ---------------------------------------------------------------------------

def _taken_shots(db: Session, volume_id: int) -> list:
    """(set, shot) for every shot of a taken set, in set and camera order."""
    from app.models.colour_card import ColourCardSet, ColourCardShot

    return (db.query(ColourCardSet, ColourCardShot)
            .join(ColourCardShot, ColourCardShot.set_id == ColourCardSet.id)
            .filter(ColourCardSet.volume_id == volume_id, ColourCardSet.outcome == TAKEN)
            .order_by(ColourCardSet.number, ColourCardShot.camera_index).all())


def _objects(db: Session, shot_ids) -> dict:
    from app.models.colour_card import ColourCardObject

    ids = list(shot_ids)
    if not ids:
        return {}
    return {(o.shot_id, o.kind): o for o in db.query(ColourCardObject).filter(ColourCardObject.shot_id.in_(ids))}


def _verified(row) -> bool:
    return row is not None and row.verified_at is not None


def undeliverable_sets(db: Session, volume_id: int) -> set:
    """The ids of the volume's taken sets with a shot that cannot be delivered (_undeliverable_reason)."""
    pairs = _taken_shots(db, volume_id)
    rows = _objects(db, [shot.id for _s, shot in pairs])
    return {s.id for s, shot in pairs if _undeliverable_reason(shot, rows) is not None}


def _undeliverable_reason(shot, rows) -> Optional[str]:
    """`file_missing` or `upload_refused` for a shot that cannot reach Fisqua, else None.

    Its files on disk are its master and any preview; an upload refused is a
    refusal of either object, for fixity or because another object holds the
    key, neither of which is retried.
    """
    from app.core.paths import resolve_within_storage

    for raw in (shot.file_path, shot.preview_path):
        if raw:
            p = resolve_within_storage(raw)
            if p is None or not p.is_file():
                return "file_missing"
    for kind in ("shot", "preview"):
        row = rows.get((shot.id, kind))
        if row is not None and row.refused_at is not None:
            return "upload_refused"
    return None
