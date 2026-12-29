"""The focal length of each capture, and the warnings drawn from it when a camera's zoom moves.

On a unit whose lenses are zoomed by hand, the zoom ring can be turned during
a session without anyone noticing, for instance when a lens cap is put on or
taken off. Each page capture's focal length is read from its EXIF
(read_focal_length) and stored with the image, in camera_settings.
focal_length, in millimetres. A camera that reports none (a Pi camera, a
compact under CHDK that writes no tag) has none, and no warning is ever
drawn from a missing value.

Two warnings, by the cameras' roles (record_images.role, the page each
camera takes: "left", "right", or "single" in single-camera mode):

  pair    the two images of a dual capture were taken at focal lengths that
          differ by TOLERANCE_MM or more;
  volume  a camera's focal length differs by TOLERANCE_MM or more from its
          value at the start of the volume: the first capture of that role
          in the volume, after the operator last confirmed which page each
          camera photographs (PUT /cameras/roles, whose time the camera
          registry keeps as the confirmed pair's `confirmed_at`). A capture
          made before that time is not a start. Captures with no focal
          length are passed over.

The lens reports whole millimetres, so a difference of 1 mm is never a
warning: in the captures of one unit, 1,436 pairs differed by 1 mm with the
framing unchanged.

What a capture's warnings hold is stored on its record
(records.focal_length_warnings, a list, or null), the record's flag, with
the sharpness warning of app.core.sharpness, which shares the notice, and is
rewritten by every capture into the record, a retake included. A warning
also raises a notice (records.focal_length_notice_at) that the operator
must dismiss before the volume's next capture: the capture routes refuse
one with 409 focal_length_notice_open while a notice of the volume is open
(refuse_capture_while_open). A notice is raised only when a warning is new:
when the capture before it, of the same camera in the same volume, did not
have it, or when a camera named in it has moved by TOLERANCE_MM or more
since that capture. So one dismissal covers a camera until its focal length
changes again, and a volume captured throughout at two zoom settings is
interrupted once. Records captured before the focal length was stored have
none, and no flag.

Version: 0.5.2
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

TOLERANCE_MM = 2.0

PAIR = "pair"
VOLUME = "volume"

NOTICE_OPEN = "focal_length_notice_open"
NOTICE_OPEN_MESSAGE = (
	"A camera's focal length changed during the volume, a picture is less sharp than the "
	"camera's earlier ones, or a page reaches the edge of its photo. Dismiss the notice on the capture screen, then capture."
)

# EXIF tags: the Exif sub-IFD and FocalLength within it.
_EXIF_IFD = 0x8769
_FOCAL_LENGTH = 0x920A


def _now() -> datetime:
	return datetime.now(timezone.utc).replace(tzinfo=None)


def _naive_utc(value: Optional[datetime]) -> Optional[datetime]:
	if value is None or value.tzinfo is None:
		return value
	return value.astimezone(timezone.utc).replace(tzinfo=None)


def read_focal_length(master) -> Optional[float]:
	"""The EXIF FocalLength of a captured master, in millimetres; None when it has none.

	Read with PIL from the same file _image_size_and_exif reads: the master
	itself, or a `.dng`'s `_preview.jpg`. A CR2 is a TIFF file, which PIL
	opens without decoding the raw data; its FocalLength is in the Exif
	sub-IFD, which getexif() reads for a TIFF as for a JPEG. A value that is
	absent, zero, not finite, or unreadable is None, and never fails the
	capture.
	"""
	from PIL import Image

	from app.core.paths import preview_sidecar_of

	master = Path(master)
	source = preview_sidecar_of(master) if master.suffix.lower() == ".dng" else master
	try:
		with Image.open(source) as img:
			exif = img.getexif()
			value = exif.get_ifd(_EXIF_IFD).get(_FOCAL_LENGTH)
			if value is None:
				value = exif.get(_FOCAL_LENGTH)
		if value is None:
			return None
		millimetres = float(value)
	except Exception:
		return None
	if not math.isfinite(millimetres) or millimetres <= 0:
		return None
	return round(millimetres, 2)


def _differ(a: Optional[float], b: Optional[float]) -> bool:
	return a is not None and b is not None and abs(a - b) >= TOLERANCE_MM


def _mm(value: float):
	"""A whole number of millimetres as an int, for the stored warning."""
	return int(value) if float(value).is_integer() else value


def _earlier_focal_lengths(db: Session, volume_id: int, role: str, exclude_ids: Iterable[int],
                           since: Optional[datetime]) -> List[float]:
	"""The focal lengths of the volume's earlier captures by this role, oldest first.

	Every image counts, a superseded one included: it was a capture. Images
	with no focal length are passed over, and so is anything captured before
	`since`.
	"""
	from app.models.camera import CameraSettings
	from app.models.record import Record, RecordImage

	query = (
		db.query(CameraSettings.focal_length)
		.join(RecordImage, RecordImage.id == CameraSettings.record_image_id)
		.join(Record, Record.id == RecordImage.record_id)
		.filter(
			Record.volume_id == volume_id,
			RecordImage.role == role,
			CameraSettings.focal_length.isnot(None),
		)
	)
	excluded = [i for i in exclude_ids if i is not None]
	if excluded:
		query = query.filter(RecordImage.id.notin_(excluded))
	if since is not None:
		query = query.filter(RecordImage.created_at >= since)
	return [row[0] for row in query.order_by(RecordImage.created_at, RecordImage.id).all()]


def evaluate(db: Session, record, images: Dict[str, object], setup_confirmed_at: Optional[datetime]) -> List[dict]:
	"""Write the record's flag, and raise a notice when a warning is new; the warnings.

	A record in no volume is left as it is. The capture routes write the
	focal length and sharpness warnings together, with warnings_of and
	write_flag.
	"""
	if record.volume_id is None:
		return []
	warnings, new = warnings_of(db, record, images, setup_confirmed_at)
	write_flag(record, warnings, new)
	return warnings


def warnings_of(db: Session, record, images: Dict[str, object],
                setup_confirmed_at: Optional[datetime]) -> Tuple[List[dict], bool]:
	"""The capture's focal length warnings, and whether one of them is new.

	`images` maps each role of this capture to its new RecordImage, already
	flushed with its CameraSettings. `setup_confirmed_at` is when the
	operator last confirmed the cameras' pages (None when it is not known),
	the earliest a volume's start can be. A record in no volume has none.
	"""
	from app.models.camera import CameraSettings

	if record.volume_id is None:
		return [], False
	since = _naive_utc(setup_confirmed_at)
	new_ids = [getattr(img, "id", None) for img in images.values()]

	focal: Dict[str, Optional[float]] = {}
	start: Dict[str, Optional[float]] = {}
	previous: Dict[str, Optional[float]] = {}
	for role, img in images.items():
		cs = db.query(CameraSettings).filter(CameraSettings.record_image_id == img.id).first()
		focal[role] = cs.focal_length if cs is not None else None
		earlier = _earlier_focal_lengths(db, record.volume_id, role, new_ids, since)
		start[role] = earlier[0] if earlier else None
		previous[role] = earlier[-1] if earlier else None

	warnings: List[dict] = []
	new = False

	if "left" in focal and "right" in focal and _differ(focal["left"], focal["right"]):
		warnings.append({"kind": PAIR, "left": _mm(focal["left"]), "right": _mm(focal["right"])})
		had = _differ(previous["left"], previous["right"])
		moved = _differ(focal["left"], previous["left"]) or _differ(focal["right"], previous["right"])
		new = new or not had or moved

	for role in ("left", "right", "single"):
		if role not in focal or not _differ(focal[role], start[role]):
			continue
		warnings.append({"kind": VOLUME, "role": role, "start": _mm(start[role]), "now": _mm(focal[role])})
		had = _differ(previous[role], start[role])
		moved = _differ(focal[role], previous[role])
		new = new or not had or moved

	return warnings, new


def write_flag(record, warnings: List[dict], new: bool) -> None:
	"""Write a capture's warnings as the record's flag, and raise a notice when one is new; a dismissal is cleared."""
	record.focal_length_warnings = warnings or None
	record.focal_length_notice_at = _now() if new else None
	record.focal_length_dismissed_at = None
	record.focal_length_dismissed_by = None


def _open_query(db: Session, volume_id: int):
	from app.models.record import Record

	return db.query(Record).filter(
		Record.volume_id == volume_id,
		Record.focal_length_notice_at.isnot(None),
		Record.focal_length_dismissed_at.is_(None),
	)


def open_notice(db: Session, volume_id: int) -> Optional[dict]:
	"""The volume's open notice, the newest if there are more: its record and warnings; None when none is open."""
	from app.models.record import Record

	record = _open_query(db, volume_id).order_by(Record.focal_length_notice_at.desc(), Record.id.desc()).first()
	if record is None:
		return None
	return {
		"record_id": record.id,
		"sequence": record.sequence,
		"warnings": list(record.focal_length_warnings or []),
		"raised_at": record.focal_length_notice_at,
	}


def dismiss(db: Session, volume_id: int, username: Optional[str]) -> int:
	"""Dismiss every open notice of the volume, recording who and when; how many there were. The caller commits."""
	now = _now()
	records = _open_query(db, volume_id).all()
	for record in records:
		record.focal_length_dismissed_at = now
		record.focal_length_dismissed_by = username
	return len(records)


def refuse_capture_while_open(db: Session, volume_id: Optional[int]) -> None:
	"""409 focal_length_notice_open while a notice of the volume is open.

	Every page capture into the volume is refused, retakes and inserts
	included; the camera check's test captures are not.
	"""
	if not volume_id:
		return
	if _open_query(db, volume_id).first() is not None:
		raise HTTPException(status_code=409, detail={"code": NOTICE_OPEN, "message": NOTICE_OPEN_MESSAGE})
