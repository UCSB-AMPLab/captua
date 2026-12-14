"""The /cameras routes for the alignment card (NEH-462).

GET /alignment; POST /alignment-check/{camera_index} and
POST /alignment/{camera_index}, which read a test capture; and
POST /alignment-live/{camera_index}, which reads one preview frame with
the focal length of the camera's last photograph of the card, kept in
process memory.

The handlers are registered on the router in app.api.cameras, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_alignment_routes.py

Version: 0.5.0
"""

import threading
import time

from fastapi import Depends, HTTPException
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel

from app.models.user import User
from app.api.cameras_access import allow_admin, allow_contributor, allow_read_only, logger
from app.api.cameras_devices import _alignment_evaluation, _get_camera_registry
from app.api.cameras_preview import _preview_frame, _take_test_capture


ALIGNMENT_UNAVAILABLE = "alignment_unavailable"


ALIGNMENT_UNAVAILABLE_MESSAGE = "This unit cannot read the alignment card: OpenCV is not installed in the backend's environment."


ALIGNMENT_ROLE_UNKNOWN = "alignment_role_unknown"


ALIGNMENT_ROLE_UNKNOWN_MESSAGE = "Captua does not know which page this camera photographs. Confirm which camera is which, then check its alignment."


# The resolution of an alignment card picture: the largest preset, so the
# markers' corners are found as finely as the camera allows.
ALIGNMENT_RESOLUTION = "high"


class AlignmentCamera(BaseModel):
	"""One page role's camera and its recorded alignment (capture.camera_alignment.evaluate)."""
	role: Literal["left", "right"]
	hardware_id: Optional[str] = None
	state: Literal["missing", "stale", "recorded"]
	band: Optional[Literal["good", "acceptable", "adjust"]] = None
	# The stored value, as CameraRegistry.set_alignment wrote it: recorded_at,
	# recorded_by, role, pair and readings (capture.alignment_card.summary).
	alignment: Optional[dict] = None
	# Why a stale alignment is stale: "pair" (another pair or role), "card" (another card version).
	stale_reason: Optional[Literal["pair", "card"]] = None


class AlignmentStatus(BaseModel):
	"""The cameras' recorded alignment and whether the set-up step is due."""
	step_due: bool
	cameras: List[AlignmentCamera]
	# False when this unit cannot read the card (no OpenCV).
	available: bool


class AlignmentReading(BaseModel):
	"""One picture of the alignment card, read."""
	camera_index: int
	# The clockwise turn the picture was given before it was read; null when
	# the capture reported none and it was read as delivered.
	rotation_deg: Optional[int] = None
	# capture.alignment_card's result: codes and numbers, no prose.
	result: dict
	# The reduced picture with the card's outline drawn on it, as a base64
	# JPEG; null when the picture could not be decoded.
	overlay_jpeg: Optional[str] = None
	# For the set-up step: what was recorded, or null when the card was not
	# read. Always null for the camera check's reading.
	recorded: Optional[dict] = None
	# The bands' limits (_alignment_limits): {"aim_mm": [good, acceptable],
	# "yaw_deg": [adjust beyond]}; the yaw's limit applies to a photograph only.
	limits: Optional[Dict[str, List[float]]] = None


class AlignmentLiveReading(BaseModel):
	"""One preview frame of the alignment card, read; nothing is recorded."""
	camera_index: int
	# The clockwise turn the frame was given before it was read; null when
	# no rotation is known for the body and the frame was read as delivered.
	rotation_deg: Optional[int] = None
	# capture.alignment_card's result, as for a photograph.
	result: dict
	# The upright frame with the reading drawn on it, as a base64 JPEG; null
	# when the frame could not be decoded.
	frame_jpeg: Optional[str] = None
	# True when the focal length came from a photograph of the card by this
	# camera (_live_focal_px).
	calibrated: bool
	limits: Dict[str, List[float]]


def _alignment_limits() -> Dict[str, List[float]]:
	"""The bands' limits from capture.alignment_card: [good, acceptable] for the aim (mm), and for the yaw
	(degrees) the limit beyond which a photograph's yaw is to adjust."""
	from capture import alignment_card

	return {
		"aim_mm": [alignment_card.AIM_GOOD_MM, alignment_card.AIM_ACCEPTABLE_MM],
		"yaw_deg": [alignment_card.YAW_ADJUST_DEG],
	}


# The live reading's process memory, per camera index, guarded by
# _live_lock because the routes run in a thread pool:
# - _live_calibrations: from the last photograph of the card read with a
#   known focal length (_store_alignment_calibration), {"focal_px", "width",
#   "height", "hardware_id"} of the upright picture. Cleared when the
#   camera's zoom is changed through Captua and when another body is listed
#   at the index.
# - _live_roles: (time listed, device row, page role), kept LIVE_ROLE_TTL_S
#   seconds. Listing the cameras talks to every body on the gphoto2 and CHDK
#   backends, which a poll once a second must not do each time.
LIVE_ROLE_TTL_S = 10.0
# A frame is read with the photograph's focal length only when its aspect
# ratio is within this fraction of the photograph's.
LIVE_ASPECT_TOLERANCE = 0.02
_live_lock = threading.Lock()
_live_calibrations: dict = {}
_live_roles: dict = {}


def _now() -> float:
	return time.monotonic()


def forget_alignment_live_state() -> None:
	"""Clear every camera's live calibration and listed page role."""
	with _live_lock:
		_live_calibrations.clear()
		_live_roles.clear()


def _clear_alignment_calibration(camera_index: int) -> None:
	with _live_lock:
		_live_calibrations.pop(camera_index, None)


def _store_alignment_calibration(camera_index: int, result: dict, hardware_id: Optional[str]) -> None:
	"""Keep a photograph's focal length for the camera's live readings, when the card was read with a known one.

	A reading whose focal length was assumed (focal_assumed true), or that
	carries no focal length or size, leaves the stored calibration as it is.
	"""
	if not result.get("read") or result.get("focal_assumed") is not False:
		return
	focal, width, height = result.get("focal_px"), result.get("width_px"), result.get("height_px")
	if not focal or not width or not height:
		return
	with _live_lock:
		_live_calibrations[camera_index] = {
			"focal_px": float(focal), "width": int(width), "height": int(height),
			"hardware_id": hardware_id,
		}


def _live_calibration(camera_index: int, hardware_id: Optional[str]) -> Optional[dict]:
	"""The camera's stored calibration; None, and the calibration cleared, when another body is listed at the index."""
	with _live_lock:
		stored = _live_calibrations.get(camera_index)
		if stored is None:
			return None
		if stored["hardware_id"] and hardware_id and stored["hardware_id"] != hardware_id:
			del _live_calibrations[camera_index]
			return None
		return dict(stored)


def _live_focal_px(calibration: Optional[dict], width: Optional[int], height: Optional[int]) -> Optional[float]:
	"""The focal length in pixels for an upright frame of this size, scaled by width from the calibration.

	None without a calibration, without the frame's size, or when the
	frame's aspect ratio differs from the photograph's by more than
	LIVE_ASPECT_TOLERANCE.
	"""
	if calibration is None or not width or not height:
		return None
	photo_aspect = calibration["width"] / float(calibration["height"])
	if abs((width / float(height)) / photo_aspect - 1.0) > LIVE_ASPECT_TOLERANCE:
		return None
	return calibration["focal_px"] * (width / float(calibration["width"]))


def _live_page_role(camera_index: int):
	"""The camera's device row and page role (_camera_page_role), listed at most once in LIVE_ROLE_TTL_S seconds.

	A listing that fails is not kept, so the next call lists again.
	"""
	now = _now()
	with _live_lock:
		kept = _live_roles.get(camera_index)
		if kept is not None and now - kept[0] < LIVE_ROLE_TTL_S:
			return kept[1], kept[2]
	row, _registry, _pair, role = _camera_page_role(camera_index)
	with _live_lock:
		_live_roles[camera_index] = (now, row, role)
	return row, role


def _preview_rotation(camera_index: int, row: dict) -> Optional[int]:
	"""The clockwise rotation a test capture by the body at camera_index is given; None when it cannot be read.

	On a backend that identifies bodies at capture (gphoto2, CHDK), a
	capture is turned by project_manager.body_rotation of the body that
	took it (capture.service_files._capture_with_body_rotation); the body
	at the index is the device row's. On any other backend, a capture is
	turned by the effective orientation of the registry's body at the index
	(project_manager.default_camera_config_from_registry). Both read
	CameraRegistry.effective_orientation. The registry is read on every
	call, so a rotation saved during an adjustment applies at the next
	frame.
	"""
	try:
		from capture.camera_registry import CameraRegistry
		from capture.service import get_backend

		# The class, not the instance, as _capture_with_body_rotation reads it.
		if getattr(type(get_backend()), "identifies_bodies_at_capture", False) is True:
			from capture.project_manager import body_rotation
			rotation = body_rotation(row.get("hardware_id"))
		else:
			_hw_id, data = CameraRegistry().get_camera_by_index(camera_index)
			data = data or {}
			rotation = CameraRegistry.effective_orientation(data.get("orientation"), data.get("role"))
	except Exception as exc:
		logger.warning(f"The rotation of camera {camera_index}'s preview could not be read: {exc!r}")
		return None
	return rotation if rotation in (0, 90, 180, 270) else None


def _jpeg_size(image_bytes: bytes):
	"""A JPEG's (width, height) as stored, from its header; (None, None) when it cannot be read."""
	import io

	try:
		from PIL import Image

		with Image.open(io.BytesIO(image_bytes)) as img:
			return img.size
	except Exception:
		return None, None


def _read_card(camera_index: int, image_bytes: bytes, rotation: Optional[int], expect_card, **options):
	"""Read the card in a JPEG turned by rotation: (result, overlay JPEG or None), failures answered as HTTP errors.

	503 alignment_unavailable when OpenCV cannot be imported, 500 for any
	other failure of the reader.
	"""
	from capture import alignment_card

	try:
		result, gray = alignment_card.read_jpeg(
			image_bytes, rotation_deg=rotation or 0, expect_card=expect_card, **options,
		)
		overlay = alignment_card.overlay_jpeg(gray, result) if gray is not None else None
	except alignment_card.AlignmentUnavailable:
		raise HTTPException(status_code=503, detail={
			"code": ALIGNMENT_UNAVAILABLE,
			"message": ALIGNMENT_UNAVAILABLE_MESSAGE,
		})
	except Exception:
		logger.exception(f"Reading the alignment card in camera {camera_index}'s picture failed")
		raise HTTPException(status_code=500, detail="Reading the alignment card failed")
	return result, overlay


def _b64(data: Optional[bytes]) -> Optional[str]:
	import base64

	return base64.b64encode(data).decode("ascii") if data is not None else None


def live_reading(
	camera_index: int, frame: bytes, rotation: Optional[int], expect_card, calibration: Optional[dict]
) -> AlignmentLiveReading:
	"""Read the card in one preview frame turned by rotation, with the calibration's focal length when it applies.

	The frame's size comes from its JPEG header, turned as the frame is.
	With a calibration that applies (_live_focal_px), the card is read with
	that focal length and the reading is calibrated; otherwise the reader
	takes the focal length as it does for a picture without EXIF, and says
	so in focal_assumed. The frame's yaw is not judged (judge_yaw false):
	result.yaw_band is None and result.band is the aim's.
	"""
	width, height = _jpeg_size(frame)
	if rotation in (90, 270):
		width, height = height, width
	focal_px = _live_focal_px(calibration, width, height)
	options = {"judge_yaw": False}
	if focal_px is not None:
		options["focal_px"] = focal_px
	result, overlay = _read_card(camera_index, frame, rotation, expect_card, **options)
	return AlignmentLiveReading(
		camera_index=camera_index,
		rotation_deg=rotation,
		result=result,
		frame_jpeg=_b64(overlay),
		calibrated=focal_px is not None,
		limits=_alignment_limits(),
	)


def _alignment_status(registry) -> AlignmentStatus:
	from capture.alignment_card import available

	evaluation = _alignment_evaluation(registry)
	return AlignmentStatus(
		step_due=evaluation["step_due"],
		cameras=[AlignmentCamera(**camera) for camera in evaluation["cameras"].values()],
		available=available(),
	)


def _refuse_alignment_unavailable() -> None:
	"""503 alignment_unavailable when OpenCV cannot be imported; checked before any camera is touched."""
	from capture.alignment_card import available

	if not available():
		raise HTTPException(status_code=503, detail={
			"code": ALIGNMENT_UNAVAILABLE,
			"message": ALIGNMENT_UNAVAILABLE_MESSAGE,
		})


def _camera_page_role(camera_index: int):
	"""The camera's listed row, the registry, the pair confirmed now and the page role the camera holds in it.

	The role is None when the camera is listed but has no identity, an
	ambiguous one, or is not in the pair. Raises 503 when the capture system
	or the camera listing is not available, 404 when the camera is not
	listed.
	"""
	try:
		from capture.camera_registry import CameraRegistry
		from capture.camera_roles import has_identity
		from capture.service import get_backend
	except ImportError as e:
		raise HTTPException(status_code=503, detail=f"Capture system not available: {e}")

	try:
		raw_devices = get_backend().list_devices()
	except Exception as exc:
		logger.exception(f"Listing cameras for the alignment card failed: {exc}")
		raise HTTPException(status_code=503, detail=f"Camera listing failed: {exc}")
	rows = [dev for dev in raw_devices if dev.get("index") == camera_index]
	if not rows:
		raise HTTPException(status_code=404, detail=f"Camera {camera_index} is not connected")
	row = rows[0]
	registry = CameraRegistry()
	pair = registry.get_confirmed_pair()
	role = None
	if pair is not None and has_identity(row) and not row.get("identity_ambiguous"):
		role = next((r for r, hw in pair.items() if hw == row.get("hardware_id")), None)
	return row, registry, pair, role


def _read_alignment_card(camera_index: int, role: Optional[str], hardware_id: Optional[str] = None) -> AlignmentReading:
	"""Take a test capture with the camera and read the alignment card in it.

	The camera reads only its own card when its page role is known
	(capture.alignment_card.CARD_FOR_ROLE: the even/verso page's camera the
	right camera's card, the odd/recto page's camera the left camera's
	card), and either card when it is not. The picture is turned upright by
	the rotation the capture applied, as the page layout check does
	(capture.page_layout); a capture that reported none is read as
	delivered. The overlay is a reduced JPEG of that upright picture with
	the card's outline, gutter side and front end drawn on it. A 6000 x 4000
	JPEG is read in under a second on a Raspberry Pi 5. A card read with a
	known focal length calibrates the camera's live readings
	(_store_alignment_calibration), kept with hardware_id, the body listed
	at the index.
	"""
	from capture import alignment_card

	taken = _take_test_capture(camera_index, ALIGNMENT_RESOLUTION)
	image_bytes = taken[0]
	rotation = getattr(taken, "rotate_deg", None)
	if rotation not in (0, 90, 180, 270):
		rotation = None
	result, overlay = _read_card(
		camera_index, image_bytes, rotation,
		alignment_card.CARD_FOR_ROLE.get(role) if role else None,
	)
	_store_alignment_calibration(camera_index, result, hardware_id)
	return AlignmentReading(
		camera_index=camera_index,
		rotation_deg=rotation,
		result=result,
		overlay_jpeg=_b64(overlay),
		limits=_alignment_limits(),
	)


def get_alignment(current_user: User = Depends(allow_read_only)):
	"""
	The cameras' alignment as recorded in the camera set-up, and whether the step is due (NEH-462).

	For each page role, the body of the pair confirmed now and the alignment
	recorded for it: `missing` (never recorded), `stale` (recorded with
	another pair) or `recorded`, with its band. `step_due` is true while
	either is not recorded. Read from the camera registry only: no camera is
	touched, and a unit without OpenCV answers too, with `available` false.
	"""
	return _alignment_status(_get_camera_registry())


def check_alignment(camera_index: int, current_user: User = Depends(allow_contributor)):
	"""
	The camera check's "Check alignment with the card": take a test capture and read the card (NEH-462).

	Anyone who may take the camera check's test captures may read the card.
	Nothing is recorded and nothing in the set-up changes, so this reading
	never refuses or allows a capture. The camera reads only its own card
	when its page is known from the pair confirmed now, either card
	otherwise; a picture of only the other camera's card is read false with
	the reason wrong_card. 503 alignment_unavailable when this
	unit cannot read the card, before the camera is touched; the test
	capture's own errors as POST /cameras/test-capture/{camera_index}
	answers them. A picture in which the card is not found is answered 200
	with result.read false and its reason.
	"""
	_refuse_alignment_unavailable()
	row, _registry, _pair, role = _camera_page_role(camera_index)
	return _read_alignment_card(camera_index, role, row.get("hardware_id"))


def check_alignment_live(camera_index: int, current_user: User = Depends(allow_contributor)):
	"""
	The live reading of the alignment card: the card read in one preview frame, for an interface that polls it.

	Anyone who may take the camera check's test captures may read it.
	Nothing is recorded; the photograph routes stay the reading that counts.
	The camera reads its own card when its page is known, either card
	otherwise, as check_alignment does; its device row and page role are
	listed at most once in LIVE_ROLE_TTL_S seconds. One preview frame is
	taken at the "high" resolution and turned by the rotation a test
	capture by the body at the index is given (_preview_rotation); no
	backend delivers its preview frames turned. Preview frames carry no
	usable EXIF, so the focal length is the one of the camera's last
	photograph of the card read with a known focal length, scaled by the
	frame's width, while the frame has that photograph's aspect ratio
	(`calibrated` true); otherwise the reader assumes or solves one and
	says so in result.focal_assumed.

	503 alignment_unavailable when this unit cannot read the card, before
	the camera is touched; a failed preview frame answered as GET
	/cameras/preview/{camera_index} answers it (_preview_frame); 500 for a
	failed read. A frame in which the card is not found is answered 200
	with result.read false and its reason.
	"""
	from capture import alignment_card

	_refuse_alignment_unavailable()
	row, role = _live_page_role(camera_index)
	frame = _preview_frame(camera_index, ALIGNMENT_RESOLUTION)
	rotation = _preview_rotation(camera_index, row)
	hardware_id = row.get("hardware_id")
	return live_reading(
		camera_index, frame, rotation,
		alignment_card.CARD_FOR_ROLE.get(role) if role else None,
		_live_calibration(camera_index, hardware_id),
	)


def record_alignment(camera_index: int, current_user: User = Depends(allow_admin)):
	"""
	The camera set-up's alignment step: take a test capture, read the card and record the reading (NEH-462).

	An administrator's. The camera must hold a page role in the pair
	confirmed now: the body at camera_index (by the backend's device list)
	is looked up in the registry's confirmed pair, and a camera that is not
	listed, has no identity or is not in the pair is a 409
	alignment_role_unknown, before the camera is touched. The camera reads
	only its own card (_read_alignment_card). When the card is read, the
	readings (capture.alignment_card.summary) are recorded on the
	body's registry record with the time, the administrator's username, the
	role and the pair (CameraRegistry.set_alignment), replacing the one
	before, whatever the band; when it is not, nothing is recorded. The
	answer is the reading and what was recorded. A registry that cannot be
	written raises StorageUnavailableError, which the app answers with 503.
	"""
	_refuse_alignment_unavailable()
	from capture import alignment_card

	row, registry, pair, role = _camera_page_role(camera_index)
	if role is None:
		raise HTTPException(status_code=409, detail={
			"code": ALIGNMENT_ROLE_UNKNOWN,
			"message": ALIGNMENT_ROLE_UNKNOWN_MESSAGE,
		})

	reading = _read_alignment_card(camera_index, role, row.get("hardware_id"))
	if reading.result.get("read"):
		reading.recorded = registry.set_alignment(
			row["hardware_id"],
			alignment_card.summary(reading.result),
			role=role,
			pair=pair,
			recorded_by=current_user.username,
		)
	return reading
