"""The /cameras routes for the live preview, focus, camera controls, test capture and the alignment card.

GET /preview/{camera_index} and DELETE /preview/tmp; GET and POST
/focus/{camera_index}, POST and DELETE /focus-lock/{camera_index};
POST /settings/{camera_index} (live controls and zoom);
POST /test-capture/{camera_index}, with its focal length and page layout
headers; and the alignment card (NEH-462): GET /alignment,
POST /alignment-check/{camera_index} and POST /alignment/{camera_index},
which read a test capture, and POST /alignment-live/{camera_index}, which
reads one preview frame with the focal length of the camera's last
photograph of the card, kept in process memory.

The handlers are registered on the router in app.api.cameras, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_alignment_routes.py
tests/unit/test_chdk_focus.py tests/unit/test_preview_stream_config.py
tests/unit/test_testing_space_capture.py

Version: 0.5.0
"""

import threading
import time

from fastapi import Depends, HTTPException, Query, Response
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, StrictInt

from app.models.user import User
from app.api.cameras_access import allow_admin, allow_contributor, allow_read_only, logger
from app.api.cameras_devices import _alignment_evaluation, _get_camera_registry, _not_answering


# The preview route's answer for a camera that is connected but did not
# deliver this frame, as against a 404 for one that is not connected.
# Clients tell it from the 503 for a missing capture system by detail.code.
PREVIEW_FRAME_FAILED_DETAIL = {
	"code": "preview_frame_failed",
	"message": "The camera is connected but did not send a preview frame.",
}


def get_camera_preview(
	camera_index: int,
	resolution: str = Query("medium"),
	current_user: User = Depends(allow_read_only),
):
	"""
	Capture a live preview frame and return it as JPEG.

	Called by the frontend every PREVIEW_INTERVAL_MS milliseconds for the
	live preview view.  The frame rides on the still configuration for
	`resolution`, so it shows the field of view a capture at that resolution
	would record, with no AF cycle and no denoise warmup.

	Returns 422 for an unknown resolution, 503 with detail
	PREVIEW_FRAME_FAILED_DETAIL when the backend reports a connected body
	whose frame failed (PreviewFrameFailedError; the next poll may succeed),
	503 with code camera_not_answering and the camera's index for a camera
	whose init has not returned (CameraNotAnsweringError, NEH-418),
	404 for a camera that is not connected and for every other RuntimeError
	from the capture service (the wrong body at the index included), and 500
	on anything else. The status comes from the exception's class alone: the
	backend is not asked again.
	"""
	from fastapi.responses import Response

	return Response(content=_preview_frame(camera_index, resolution), media_type="image/jpeg")


def _preview_frame(camera_index: int, resolution: str) -> bytes:
	"""One preview frame (capture.service_preview.capture_preview_frame), its failures answered as HTTP errors.

	GET /preview/{camera_index} and POST /alignment-live/{camera_index} take
	their frames through here, so both answer a failure with the same status
	and detail (get_camera_preview lists them).
	"""
	try:
		from capture.service_preview import capture_preview_frame
		from capture.backends.errors import CameraNotAnsweringError, PreviewFrameFailedError
	except ImportError as e:
		raise HTTPException(status_code=503, detail=f"Capture system not available: {e}")

	try:
		return capture_preview_frame(camera_index, resolution)
	except ValueError as e:
		raise HTTPException(status_code=422, detail=str(e))
	except PreviewFrameFailedError as e:
		logger.warning(f"Preview frame failed for connected camera {camera_index}: {e}")
		raise HTTPException(status_code=503, detail=PREVIEW_FRAME_FAILED_DETAIL)
	except CameraNotAnsweringError as e:
		raise _not_answering(e)
	except RuntimeError as e:
		raise HTTPException(status_code=404, detail=str(e))
	except Exception as e:
		logger.exception(f"Preview capture failed for camera {camera_index}: {e}")
		raise HTTPException(status_code=500, detail="Preview capture failed")


def flush_preview_tmp_files(
	current_user: User = Depends(allow_contributor),
):
	"""
	Delete stale preview temp files left in /tmp.

	These files (captua_preview_c*.jpg, or dtk_preview_c*.jpg from an earlier release) are normally removed immediately after each
	preview poll, but can be left behind if the backend process was killed
	unexpectedly.  Call this from the admin settings page to reclaim disk space.

	Returns the number of files deleted.
	"""
	try:
		from capture.service_preview import flush_preview_tmp
	except ImportError as e:
		raise HTTPException(status_code=503, detail=f"Capture system not available: {e}")

	deleted = flush_preview_tmp()
	return {"deleted": deleted, "detail": f"Removed {deleted} stale preview file(s) from /tmp"}


class FocusRequest(BaseModel):
	"""Request body for manual focus endpoint."""
	lens_position: float  # Dioptres: 0 = infinity, 10 ~ 10 cm


class FocusResponse(BaseModel):
	camera_index: int
	lens_position: float


def get_focus(
	camera_index: int,
	current_user: User = Depends(allow_read_only),
):
	"""Return the current lens position (dioptres) for the given camera."""
	try:
		from capture.service_controls import get_focus as _get_focus
	except ImportError as e:
		raise HTTPException(status_code=503, detail=f"Capture system not available: {e}")

	try:
		pos = _get_focus(camera_index)
		return FocusResponse(camera_index=camera_index, lens_position=pos)
	except RuntimeError as e:
		raise HTTPException(status_code=404, detail=str(e))
	except Exception as e:
		logger.exception(f"get_focus failed for camera {camera_index}: {e}")
		raise HTTPException(status_code=500, detail="Failed to get focus")


def set_focus(
	camera_index: int,
	request: FocusRequest,
	current_user: User = Depends(allow_contributor),
):
	"""Set manual lens position (dioptres) on the given camera."""
	try:
		from capture.service_controls import set_focus as _set_focus
	except ImportError as e:
		raise HTTPException(status_code=503, detail=f"Capture system not available: {e}")

	try:
		pos = _set_focus(camera_index, request.lens_position)
		return FocusResponse(camera_index=camera_index, lens_position=pos)
	except RuntimeError as e:
		raise HTTPException(status_code=404, detail=str(e))
	except Exception as e:
		logger.exception(f"set_focus failed for camera {camera_index}: {e}")
		raise HTTPException(status_code=500, detail="Failed to set focus")


def lock_camera_focus(
	camera_index: int,
	current_user: User = Depends(allow_contributor),
):
	"""Autofocus a CHDK camera once and lock the focus there.

	The camera focuses with a half-press of the shutter and locks, and the
	backend reads back the distance it reports and stores it for the body,
	which has it restored each time it enters shooting mode. A zoom move
	afterwards releases the lock and clears the stored distance. Answers
	{"detail": "Focus locked", "focus_distance": <mm>}. A backend without
	focus lock answers 501, a camera that is not connected 404, and a camera
	that did not confirm the lock 502 (a timeout, a wire failure, or no
	distance reported).
	"""
	distance = _run_focus_lock(camera_index, lock=True)
	return {"detail": "Focus locked", "focus_distance": distance}


def unlock_camera_focus(
	camera_index: int,
	current_user: User = Depends(allow_contributor),
):
	"""Release a CHDK camera's focus lock and clear its stored distance.

	The camera then autofocuses on every picture. Answers as the lock route
	does, with {"detail": "Focus unlocked"} on success.
	"""
	_run_focus_lock(camera_index, lock=False)
	return {"detail": "Focus unlocked"}


def _run_focus_lock(camera_index: int, lock: bool) -> Optional[int]:
	"""Lock or unlock a CHDK camera's focus, mapping failures to statuses."""
	from app.core.storage_override import StorageUnavailableError

	action = "lock_focus" if lock else "unlock_focus"
	try:
		from capture.service import get_backend
		from capture.service_controls import lock_focus, unlock_focus
		backend = get_backend()
	except Exception as e:
		raise HTTPException(status_code=503, detail=f"Capture system not available: {e}")

	if not backend.get_capabilities().get("focus_lock", False):
		raise HTTPException(
			status_code=501,
			detail=(
				f"the {backend.get_backend_name()} backend has no focus lock; "
				"focus lock applies to CHDK cameras"
			),
		)

	from capture.backends.chdk_errors import FocusFailedError

	try:
		if lock:
			return lock_focus(camera_index)
		unlock_focus(camera_index)
		return None
	except StorageUnavailableError:
		raise
	except FocusFailedError as e:
		logger.error(f"{action} failed for camera {camera_index}: {e}")
		raise HTTPException(status_code=502, detail=str(e))
	except RuntimeError as e:
		raise HTTPException(status_code=404, detail=str(e))
	except Exception as e:
		logger.exception(f"{action} failed for camera {camera_index}: {e}")
		raise HTTPException(status_code=500, detail=f"Failed to {action.replace('_', ' ')}")


class CameraSettingsRequest(BaseModel):
	"""Arbitrary camera controls to apply live (all fields optional)."""
	ae_enable: Optional[bool] = None          # Auto-exposure on/off
	awb_enable: Optional[bool] = None         # Auto white-balance on/off
	exposure_value: Optional[float] = None    # EV compensation (requires ae_enable=True)
	exposure_time_us: Optional[int] = None    # Manual shutter time in microseconds
	analogue_gain: Optional[float] = None     # Manual gain (ISO 100 ~ 1.0)
	colour_gains: Optional[List[float]] = None  # Manual WB as [red_gain, blue_gain]
	zoom_factor: Optional[float] = None       # ScalerCrop digital zoom (1.0 = full sensor)
	zoom_step: Optional[StrictInt] = None     # Stepped optical zoom, 0 = widest (CHDK backend); a bool or a float is refused


def apply_camera_settings(
	camera_index: int,
	request: CameraSettingsRequest,
	current_user: User = Depends(allow_contributor),
):
	"""Apply live camera controls without triggering a capture.

	zoom_step moves a CHDK body's optical zoom to that step and stores it for
	the body, which applies it again each time the body enters record mode.
	A backend without stepped zoom answers 501, a step outside the camera's
	range 422 with the range in the detail, a camera that is not connected
	404, and a camera that did not take the step 502 (a timeout, a wire
	failure, a lens that reports another step, or no zoom steps reported). The response carries the step the camera
	confirmed as "zoom_step".
	"""
	try:
		from capture.service_controls import set_camera_controls
	except ImportError as e:
		raise HTTPException(status_code=503, detail=f"Capture system not available: {e}")

	controls = _picamera2_controls(request)
	if request.zoom_factor is not None:
		_apply_zoom_factor(camera_index, request.zoom_factor)

	# Stepped optical zoom is a CHDK body's own lens, set by step number; it
	# is not the ScalerCrop zoom above.
	applied: dict = {}
	if request.zoom_step is not None:
		applied["zoom_step"] = _apply_zoom_step(camera_index, request.zoom_step)

	if not controls and request.zoom_factor is None:
		if applied:
			return {"detail": "Zoom step applied", **applied}
		return {"detail": "No controls specified"}

	try:
		set_camera_controls(camera_index, controls)
		return {"detail": "Controls applied", "controls": list(controls.keys()), **applied}
	except RuntimeError as e:
		raise HTTPException(status_code=404, detail=str(e))
	except Exception as e:
		logger.exception(f"apply_camera_settings failed for camera {camera_index}: {e}")
		raise HTTPException(status_code=500, detail="Failed to apply camera settings")


def _picamera2_controls(request: CameraSettingsRequest) -> dict:
	"""The request's fields under their picamera2 control names, in a fixed order; colour gains only as a pair."""
	controls: dict = {}
	if request.ae_enable is not None:
		controls["AeEnable"] = request.ae_enable
	if request.awb_enable is not None:
		controls["AwbEnable"] = request.awb_enable
	if request.exposure_value is not None:
		controls["ExposureValue"] = float(request.exposure_value)
	if request.exposure_time_us is not None:
		controls["ExposureTime"] = int(request.exposure_time_us)
	if request.analogue_gain is not None:
		controls["AnalogueGain"] = float(request.analogue_gain)
	if request.colour_gains is not None and len(request.colour_gains) == 2:
		controls["ColourGains"] = (float(request.colour_gains[0]), float(request.colour_gains[1]))
	return controls


def _apply_zoom_factor(camera_index: int, zoom_factor: float) -> None:
	"""Apply a digital (ScalerCrop) zoom, which needs the camera's picamera2 instance: 404 for a camera not connected, 500 otherwise.

	The camera's live alignment calibration is cleared first: Captua keeps
	a calibration only for the zoom of the photograph it was taken from.
	"""
	try:
		from capture.service_controls import apply_zoom
		_clear_alignment_calibration(camera_index)
		apply_zoom(camera_index, float(zoom_factor))
	except RuntimeError as e:
		raise HTTPException(status_code=404, detail=str(e))
	except Exception as e:
		logger.exception(f"apply_zoom failed for camera {camera_index}: {e}")
		raise HTTPException(status_code=500, detail="Failed to apply zoom")


def _apply_zoom_step(camera_index: int, step: int) -> int:
	"""Set a stepped optical zoom step and return the step the camera confirmed.

	The camera's live alignment calibration is cleared before the step is
	sent, whether or not the camera confirms it.
	"""
	from app.core.storage_override import StorageUnavailableError

	try:
		from capture.service import get_backend
		from capture.service_controls import apply_zoom_step
		backend = get_backend()
	except Exception as e:
		raise HTTPException(status_code=503, detail=f"Capture system not available: {e}")

	if not backend.get_capabilities().get("zoom_steps", False):
		raise HTTPException(
			status_code=501,
			detail=(
				f"the {backend.get_backend_name()} backend has no stepped optical "
				"zoom; zoom_step applies to CHDK cameras"
			),
		)

	from capture.backends.chdk_errors import ZoomFailedError

	try:
		_clear_alignment_calibration(camera_index)
		return apply_zoom_step(camera_index, step)
	except ValueError as e:
		raise HTTPException(status_code=422, detail=str(e))
	except StorageUnavailableError:
		raise
	except ZoomFailedError as e:
		logger.error(f"apply_zoom_step failed for camera {camera_index}: {e}")
		raise HTTPException(status_code=502, detail=str(e))
	except RuntimeError as e:
		raise HTTPException(status_code=404, detail=str(e))
	except Exception as e:
		logger.exception(f"apply_zoom_step failed for camera {camera_index}: {e}")
		raise HTTPException(status_code=500, detail="Failed to apply zoom step")


def _is_capture_timeout(exc: BaseException) -> bool:
	"""True if exc, or something it was raised from, is a CaptureTimeoutError.

	capture/backends/gphoto2_backend.py wraps a CaptureTimeoutError in a
	plain RuntimeError ("DSLR capture failed: ...") so a stalled DSLR body
	can travel the same failure path as any other capture error, keeping the
	original timeout as __cause__. Catching RuntimeError (or CaptureTimeoutError
	itself, which is a RuntimeError subclass) would therefore either be too
	broad or miss every real DSLR timeout wrapped this way, so this walks a
	few links of the __cause__ / __context__ chain looking for the real class.
	"""
	from capture.backends.gphoto2_backend import CaptureTimeoutError

	current = exc
	for _ in range(5):
		if current is None:
			return False
		if isinstance(current, CaptureTimeoutError):
			return True
		current = current.__cause__ or current.__context__
	return False


def _focal_length_header(image_bytes: bytes) -> Optional[str]:
	"""The EXIF FocalLength of a JPEG in millimetres, as "27" or "27.5".

	None when the tag is absent, zero, not a finite number, or the EXIF (or
	the image) cannot be read: the header is a hint for the Refocus dialog,
	never a reason to fail the capture.
	"""
	import io
	import math

	try:
		from PIL import Image

		with Image.open(io.BytesIO(image_bytes)) as img:
			exif = img.getexif()
			# FocalLength (0x920A) lives in the Exif sub-IFD (0x8769).
			value = exif.get_ifd(0x8769).get(0x920A)
			if value is None:
				value = exif.get(0x920A)
		if value is None:
			return None
		millimetres = float(value)
	except Exception:
		return None
	if not math.isfinite(millimetres) or millimetres <= 0:
		return None
	return f"{round(millimetres, 2):g}"


def _round_fractions(value):
	"""The value with every float rounded to 4 decimals, for a compact header."""
	if isinstance(value, float):
		return round(value, 4)
	if isinstance(value, dict):
		return {key: _round_fractions(item) for key, item in value.items()}
	if isinstance(value, (list, tuple)):
		return [_round_fractions(item) for item in value]
	return value


def _page_layout_header(
	image_bytes: bytes, camera_index: int, rotation: Optional[int], page_side: str
) -> Optional[str]:
	"""The page layout of a test capture as compact JSON, for X-Page-Layout (NEH-343).

	`rotation` is the one the test capture applied (test_capture_bytes'
	rotate_deg): on the gphoto2 and CHDK backends that of the body that took
	the picture, reported under the camera lock, otherwise the camera's
	effective orientation (the saved angle, or the default for the body's
	role; CameraRegistry.effective_orientation). The capture path records it
	only in the EXIF Orientation tag, so the pixels are as the sensor
	delivered them. None when anything fails, a rotation that was not
	reported included: the header is a guide for the camera check screen,
	never a reason to fail the capture, so the failure is logged as a
	warning and the header left out.
	"""
	import json

	try:
		from capture import page_layout

		if rotation is None:
			raise ValueError("the test capture reported no rotation")
		result = page_layout.analyse_page(image_bytes, rotation_deg=rotation, page_side=page_side)
		# allow_nan=False: NaN and Infinity are not JSON, and JSON.parse refuses them.
		return json.dumps(_round_fractions(result), separators=(",", ":"), allow_nan=False)
	except Exception as exc:
		logger.warning(
			"Page layout analysis failed for test capture on camera %s: %s: %s",
			camera_index, type(exc).__name__, exc,
		)
		return None


def _take_test_capture(camera_index: int, resolution: str, focus_check: bool = False):
	"""A test capture (capture.service.test_capture_bytes), its failures answered as HTTP errors.

	A camera that is not connected is a 404, checked before the service is
	called; a camera that is not answering a 503 camera_not_answering
	(NEH-418); a capture that timed out a 504; any other failure a 500.
	POST /cameras/test-capture/{camera_index} and the alignment card's
	routes take their pictures through here.
	"""
	from capture.service import test_capture_bytes, is_camera_connected
	from capture.backends.errors import CameraNotAnsweringError

	if not is_camera_connected(camera_index):
		raise HTTPException(status_code=404, detail=f"Camera {camera_index} is not connected")

	try:
		return test_capture_bytes(camera_index, resolution, focus_check=focus_check)
	except CameraNotAnsweringError as e:
		raise _not_answering(e)
	except RuntimeError as e:
		if _is_capture_timeout(e):
			raise HTTPException(status_code=504, detail=str(e))
		raise HTTPException(status_code=500, detail=str(e))
	except HTTPException:
		raise
	except Exception:
		logger.exception("Test capture failed")
		raise HTTPException(status_code=500, detail="Test capture failed")


def test_capture(
	camera_index: int,
	resolution: str = Query("medium"),
	focus_check: bool = Query(False),
	layout: bool = Query(False),
	page_side: Optional[Literal["left", "right"]] = Query(None),
	current_user: User = Depends(allow_contributor),
):
	"""
	Take a real still capture - shutter, autofocus, the full backend path -
	and return it inline as a JPEG, never stored (dashboard "Probar camaras"
	button; NEH-166, option (a)).

	Uses the literal-first path (/test-capture/{camera_index}, not
	/{camera_index}/test-capture) to match this router's existing convention
	for POST routes that take a camera_index (/focus/{camera_index},
	/settings/{camera_index}), and to keep it unambiguous against any future
	/{camera_index}-shaped route.

	Checks the camera is connected before calling the service, mirroring
	trigger_capture, rather than sniffing the RuntimeError message for
	"not connected" after the fact.

	A camera whose init has not returned (CameraNotAnsweringError,
	NEH-418) is a 503 with code camera_not_answering and the camera's index.

	focus_check=true is the Refocus dialog's picture, taken with the lenses
	on autofocus (NEH-339). On the gphoto2 backend the capture then gets one
	trigger attempt and _FOCUS_CHECK_DEADLINE_S (20 s) from the trigger to
	the file instead of the normal retry and deadline policy, and a body
	that does not deliver in that time - a busy trigger included - is a 504.
	Every other backend accepts the flag and ignores it.

	On success the response carries X-Capture-Seconds, X-Capture-Bytes and,
	when the JPEG's EXIF has a usable FocalLength, X-Focal-Length in
	millimetres ("27", "27.5"); it is left out otherwise.

	layout=true with page_side ("left" or "right": which page of the open
	book this camera photographs) adds X-Page-Layout, the result of
	capture.page_layout.analyse_page on the returned picture as compact JSON
	with fractions rounded to 4 decimals (NEH-343). layout=true without
	page_side is a 422, refused before the camera is touched. The analysis
	only reads the JPEG, so it works on every camera backend; when it fails
	the header is left out and the capture is returned as usual. This route
	is a plain def, so FastAPI runs it, the analysis included, in its
	threadpool rather than on the event loop.
	"""
	from capture.camera import IMG_SIZES

	if resolution not in IMG_SIZES:
		raise HTTPException(status_code=422, detail=f"Invalid resolution: {resolution}")
	if layout and page_side is None:
		raise HTTPException(status_code=422, detail="layout=true needs page_side=left or page_side=right")

	taken = _take_test_capture(camera_index, resolution, focus_check=focus_check)
	image_bytes, elapsed_time = taken

	headers = {
		"X-Capture-Seconds": f"{elapsed_time:.3f}",
		"X-Capture-Bytes": str(len(image_bytes)),
	}
	focal_length = _focal_length_header(image_bytes)
	if focal_length is not None:
		headers["X-Focal-Length"] = focal_length
	if layout:
		page_layout = _page_layout_header(
			image_bytes, camera_index, getattr(taken, "rotate_deg", None), page_side
		)
		if page_layout is not None:
			headers["X-Page-Layout"] = page_layout

	return Response(
		content=image_bytes,
		media_type="image/jpeg",
		headers=headers,
	)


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
	# The bands' limits (_alignment_limits): {"yaw_deg": [good, acceptable],
	# "position_mm": [good, acceptable]}.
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
	"""The bands' limits from capture.alignment_card: [good, acceptable] for yaw (degrees) and position (mm)."""
	from capture import alignment_card

	return {
		"yaw_deg": [alignment_card.YAW_GOOD, alignment_card.YAW_ACCEPTABLE],
		"position_mm": [alignment_card.POSITION_GOOD_MM, alignment_card.POSITION_ACCEPTABLE_MM],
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
	so in focal_assumed.
	"""
	width, height = _jpeg_size(frame)
	if rotation in (90, 270):
		width, height = height, width
	focal_px = _live_focal_px(calibration, width, height)
	options = {"focal_px": focal_px} if focal_px is not None else {}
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
