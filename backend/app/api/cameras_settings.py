"""The /cameras routes for calibration, the unit's exposure, DSLR settings, orientation and stored camera settings.

POST /calibrate, POST /calibrate/white-balance and
POST /calibrate/white-balance/manual; GET and PUT /exposure; GET and PUT
/dslr/{camera_index}/settings; PUT /{camera_index}/orientation; and the
CameraSettings rows: POST /, GET /, GET /{id}, PUT /settings/{id} and
DELETE /settings/{id}.

The handlers are registered on the router in app.api.cameras, in the order
the application matches them; this module has no router of its own. The
paths with a parameter in the first segment come last there.

Tests: python -m pytest tests/unit/test_calibrate_unsupported.py
tests/unit/test_unit_exposure.py tests/unit/test_orientation_route.py
tests/unit/test_chdk_raw_capture.py

Version: 0.5.0
"""

from datetime import datetime, timezone
from fastapi import Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app.models.record import RecordImage
from typing import List, Literal, Optional
from pydantic import BaseModel, Field

from app.api.deps import get_db_dependency
from app.core.testing_space import scope_query, space_query_param
from app.models.camera import CameraSettings
from app.models.user import User
from app.schemas.camera import CameraSettingsCreate, CameraSettingsRead, CameraSettingsUpdate
from app.core.db_errors import integrity_conflict
from app.core import camera_hold
from app.core import unit_activity
from app.core import unit_exposure
from app.api.cameras_access import allow_admin, allow_contributor, allow_read_only, logger
from app.api.cameras_devices import _device_infos, _get_camera_registry


class CalibrationRequest(BaseModel):
	"""Request for camera calibration."""
	camera_index: int = 0
	resolution: str = "high"


class CalibrationResponse(BaseModel):
	"""Response from calibration endpoint."""
	success: bool
	# In dioptres (picamera2); null from the rpicam-still driver.
	lens_position: Optional[float] = None
	# The lens control's raw position (the rpicam-still driver, NEH-500);
	# null from picamera2. Never dioptres.
	focus_absolute: Optional[int] = None
	distance_meters: Optional[float] = None
	af_time: Optional[float] = None
	error: Optional[str] = None
	# Beside `error`, for a failure the interface names in its own words:
	# focus_no_sharp_position, focus_no_lens_control or focus_lens_not_set.
	code: Optional[str] = None


class WhiteBalanceCalibrationRequest(BaseModel):
	"""Request for white balance calibration."""
	camera_index: int = 0
	resolution: str = "high"
	stabilization_frames: int = 30


class WhiteBalanceCalibrationResponse(BaseModel):
	"""Response from white balance calibration endpoint."""
	success: bool
	awb_gains: Optional[List[float]] = None
	colour_temperature: Optional[int] = None
	converged: Optional[bool] = None
	error: Optional[str] = None


class WhiteBalanceManualRequest(BaseModel):
	"""Request to commit manually-sampled AWB gains to the registry."""
	camera_index: int = 0
	awb_gains: List[float]  # [red_gain, blue_gain]


class DSLRSettingsResponse(BaseModel):
	"""Current DSLR camera settings read via PTP.

	image_format is the format a capture takes: on a gphoto2 DSLR what the
	camera holds, on CHDK the stored format or JPEG. stored_image_format is
	the format stored on the unit for the body at the index, null when none
	is stored; on a DSLR a difference between the two shows that the camera
	does not hold the chosen format.
	"""
	white_balance: Optional[str] = None
	iso: Optional[str] = None
	shutter_speed: Optional[str] = None
	aperture: Optional[str] = None
	image_format: Optional[str] = None
	focus_mode: Optional[str] = None
	flash_mode: Optional[str] = None
	stored_image_format: Optional[str] = None


class DSLRSettingsUpdate(BaseModel):
	"""Request body for updating DSLR settings (all fields optional)."""
	iso: Optional[str] = None           # PTP iso value e.g. "400"
	shutter_speed: Optional[str] = None  # PTP shutterspeed e.g. "1/125"
	aperture: Optional[str] = None       # PTP aperture e.g. "5.6"
	image_format: Optional[str] = None   # "JPEG", "RAW", or "RAW+JPEG"


def _takes_camera_settings(caps: dict) -> bool:
	"""True when the settings route serves this backend.

	A DSLR (dslr_settings) takes ISO, shutter speed, aperture and format; a
	backend that reports image_formats without dslr_settings (CHDK) takes
	the capture format alone.
	"""
	return bool(caps.get("dslr_settings") or caps.get("image_formats"))


def calibrate_camera(
	request: CalibrationRequest,
	current_user: User = Depends(allow_contributor)
):
	"""
	Run autofocus calibration on a camera to find optimal lens position.
	
	For fixed-distance setups (book scanning), this determines the best
	focus position which is then stored and reused for faster captures.
	"""
	try:
		from capture.camera_registry import CameraRegistry
		from capture.camera import IMG_SIZES
		from capture.service import get_backend
		from capture.backends.errors import FocusCalibrationError, LensNotSetError
	except ImportError as e:
		return CalibrationResponse(success=False, error=f"Calibration system not available: {e}")

	try:
		backend = get_backend()
		if not backend.get_capabilities().get("autofocus_calibration", False):
			raise HTTPException(
				status_code=501,
				detail=f"{backend.get_backend_name()} backend does not support autofocus calibration",
			)

		img_size = IMG_SIZES.get(request.resolution, IMG_SIZES["high"])

		# Route the AF cycle through the backend's own Picamera2 instance.
		# CameraCalibration (capture/calibration.py) opens a separate
		# Picamera2(camera_index) outside the service cache. Two concurrent
		# libcamera handles on the same hardware corrupt both, leaving the service
		# instance in a broken state so the next capture hangs indefinitely.
		#
		# run_autofocus_calibration() acquires the per-camera lock, reuses the cached
		# instance, and leaves the camera stopped-but-not-closed for the next request.
		backend = get_backend()
		result = backend.run_autofocus_calibration(request.camera_index, img_size)

		if result["success"]:
			registry = CameraRegistry()
			hw_id, _ = registry.get_camera_hardware_id(request.camera_index)

			if hw_id:
				registry.register_camera(request.camera_index)
				calibration_data = {
					"camera_index": request.camera_index,
					"calibrated_at": datetime.now(timezone.utc).isoformat(),
					"focus": result,
					"white_balance": {},
					"exposure": {},
				}
				registry.update_calibration(hw_id, calibration_data)
				logger.info(
					f"Saved autofocus calibration for {hw_id}: "
					f"lens_position={result.get('lens_position')} "
					f"focus_absolute={result.get('focus_absolute')}"
				)

		return CalibrationResponse(
			success=result["success"],
			lens_position=result.get("lens_position"),
			focus_absolute=result.get("focus_absolute"),
			distance_meters=result.get("distance_meters"),
			af_time=result.get("af_time"),
		)
	except HTTPException:
		raise
	except (FocusCalibrationError, LensNotSetError) as e:
		logger.warning(f"Autofocus calibration failed: {e} ({getattr(e, 'reason', e.code)})")
		return CalibrationResponse(success=False, error=str(e), code=e.code)
	except Exception as e:
		logger.exception(f"Autofocus calibration failed: {e}")
		return CalibrationResponse(success=False, error=str(e))


def calibrate_white_balance(
	request: WhiteBalanceCalibrationRequest,
	current_user: User = Depends(allow_contributor)
):
	"""
	Calibrate white balance for consistent color reproduction.
	
	For best results, place a neutral gray card or white paper in the frame
	before running calibration. The camera will run AWB until it converges,
	then save the gains for future captures.
	"""
	try:
		from capture.camera_registry import CameraRegistry
		from capture.service import get_backend
	except ImportError as e:
		return WhiteBalanceCalibrationResponse(success=False, error=f"Calibration system not available: {e}")

	try:
		backend = get_backend()
		# The rpicam-still driver calibrates focus but not white balance.
		if (not backend.get_capabilities().get("autofocus_calibration", False)
				or not hasattr(backend, "run_white_balance_calibration")):
			raise HTTPException(
				status_code=501,
				detail=f"{backend.get_backend_name()} backend does not support white balance calibration",
			)

		# Route WB calibration through the backend's cached Picamera2 instance -
		# same reason as autofocus: calibration.py would open a second handle and
		# corrupt the service's cached one.
		backend = get_backend()
		result = backend.run_white_balance_calibration(
			request.camera_index,
			stabilization_frames=request.stabilization_frames,
		)

		if result["success"]:
			registry = CameraRegistry()
			hw_id, _ = registry.get_camera_hardware_id(request.camera_index)

			if hw_id:
				registry.register_camera(request.camera_index)
				# Merge into existing calibration data so focus entry is preserved
				existing = registry.cameras.get("cameras", {}).get(hw_id, {}).get("calibration", {})
				calibration_data = {
					**existing,
					"camera_index": request.camera_index,
					"calibrated_at": datetime.now(timezone.utc).isoformat(),
					"white_balance": result,
				}
				registry.update_calibration(hw_id, calibration_data)
				logger.info(
					f"Saved WB calibration for {hw_id}: gains={result['awb_gains']}"
				)

		return WhiteBalanceCalibrationResponse(
			success=result["success"],
			awb_gains=result.get("awb_gains"),
			colour_temperature=result.get("colour_temperature"),
			converged=result.get("converged"),
		)
	except HTTPException:
		raise
	except Exception as e:
		logger.exception(f"White balance calibration failed: {e}")
		return WhiteBalanceCalibrationResponse(success=False, error=str(e))


def commit_manual_white_balance(
	request: WhiteBalanceManualRequest,
	current_user: User = Depends(allow_contributor)
):
	"""
	Commit manually-sampled AWB gains to the camera registry.

	Called after the user clicks on a neutral area in the live preview.
	No camera capture is performed - the supplied gains are validated and
	saved directly to the registry, the same way as after AWB convergence.
	"""
	if len(request.awb_gains) < 2:
		return WhiteBalanceCalibrationResponse(success=False, error="awb_gains must be [red, blue]")

	gains = [float(request.awb_gains[0]), float(request.awb_gains[1])]
	if not all(0.1 <= g <= 8.0 for g in gains):
		return WhiteBalanceCalibrationResponse(
			success=False,
			error=f"gains out of range [0.1, 8.0]: {gains}"
		)

	try:
		from capture.camera_registry import CameraRegistry

		registry = CameraRegistry()
		hw_id, _ = registry.get_camera_hardware_id(request.camera_index)

		if hw_id:
			registry.register_camera(request.camera_index)
			existing = registry.cameras.get("cameras", {}).get(hw_id, {}).get("calibration", {})
			wb_result = {
				"success": True,
				"awb_gains": gains,
				"colour_temperature": None,
				"converged": True,
				"source": "manual_sample",
			}
			calibration_data = {
				**existing,
				"camera_index": request.camera_index,
				"calibrated_at": datetime.now(timezone.utc).isoformat(),
				"white_balance": wb_result,
			}
			registry.update_calibration(hw_id, calibration_data)
			logger.info(f"Saved manual WB for {hw_id}: gains={gains}")

		return WhiteBalanceCalibrationResponse(success=True, awb_gains=gains)
	except Exception as e:
		logger.exception(f"Manual WB commit failed: {e}")
		return WhiteBalanceCalibrationResponse(success=False, error=str(e))


class ExposureChoice(BaseModel):
	"""PUT /cameras/exposure: the unit's exposure (NEH-346). Null leaves a setting to the camera."""
	white_balance: Optional[str] = Field(default=None, max_length=64)
	iso: Optional[str] = Field(default=None, max_length=64)
	shutter_speed: Optional[str] = Field(default=None, max_length=64)
	aperture: Optional[str] = Field(default=None, max_length=64)


def _exposure_report(refresh=None) -> dict:
	"""The report, from the choices the open cameras offer now when `refresh` is given.

	refresh None reads no camera. False reads each open camera's choices
	again, skipping one in use; True waits for it (the backend's
	refresh_exposure_choices). No camera is opened, and a camera that cannot
	be read keeps the choices it had.
	"""
	from capture.service import get_backend
	try:
		backend = get_backend()
	except Exception as exc:
		logger.warning(f"The camera backend is not available for the exposure report: {exc!r}")
		backend = None
	if backend is not None and refresh is not None:
		try:
			backend.refresh_exposure_choices(wait=refresh)
		except Exception as exc:
			logger.warning(f"The cameras' exposure choices were not read again: {exc!r}")
	return unit_exposure.report(backend, _get_camera_registry())


def get_unit_exposure(
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency),
):
	"""The unit's exposure and each open camera's state (app.core.unit_exposure.report).

	The choices are read again from each open camera that is not in use: a
	body's lists follow its mode dial. The camera work routes' gate decides
	whether the cameras are read at all: not while a restart is pending,
	nor while another person's quick scan holds the cameras; the report
	then gives the choices as last read. Nothing else is sent to a camera.
	"""
	if camera_hold.holder(db, current_user) is not None:
		return _exposure_report()
	try:
		unit_activity.enter(unit_activity.CAMERA)
	except unit_activity.Refused:
		return _exposure_report()
	try:
		return _exposure_report(refresh=False)
	finally:
		unit_activity.leave(unit_activity.CAMERA)


def set_unit_exposure(body: ExposureChoice, current_user: User = Depends(allow_admin)):
	"""Store the unit's exposure, then set it on the cameras the backend holds open.

	Every value must be one of the choices all the open cameras offer for
	that setting (422 exposure_choice_refused); while no open camera has
	given its choices, any value is refused with 409
	exposure_choices_unknown. A setting this kind of camera does not take
	from the unit is stored as null. A camera that does not take a value
	does not fail the request: its row and the report say so. The values
	are checked against the choices read again from each open camera now.
	"""
	report = _exposure_report(refresh=True)
	values = {k: v for k, v in body.model_dump().items() if k in report["settable"]}
	if any(v is not None for v in values.values()) and not report["choices"]:
		raise HTTPException(status_code=409, detail={
			"code": unit_exposure.NO_CHOICES, "message": unit_exposure.NO_CHOICES_MESSAGE})
	refused = unit_exposure.refused_values(values, report["choices"])
	if refused:
		raise HTTPException(status_code=422, detail={
			"code": unit_exposure.CHOICE_REFUSED, "message": unit_exposure.CHOICE_REFUSED_MESSAGE,
			"settings": refused})
	registry = _get_camera_registry()
	if registry is None:
		raise HTTPException(status_code=503, detail="The camera registry is not available.")
	try:
		registry.set_exposure(values, current_user.username)
	except ValueError as exc:
		raise HTTPException(status_code=422, detail=str(exc))
	try:
		from capture.service import get_backend
		get_backend().settle_unit_exposure()
	except Exception as exc:
		logger.warning(f"The unit's exposure was stored but not set on the open cameras: {exc!r}")
	return _exposure_report()


def get_dslr_settings(
	camera_index: int,
	current_user: User = Depends(allow_read_only),
):
	"""
	Read current DSLR settings (ISO, shutter speed, aperture, format) from the
	PTP session for the given camera.

	Returns HTTP 501 when the active backend does not support DSLR settings
	(e.g. picamera2 or subprocess).
	"""
	from capture.service import get_backend
	backend = get_backend()
	caps = backend.get_capabilities()
	if not _takes_camera_settings(caps):
		raise HTTPException(
			status_code=501,
			detail="Active camera backend does not support DSLR settings.",
		)
	try:
		raw = backend.get_dslr_settings(camera_index)
		return DSLRSettingsResponse(**raw)
	except RuntimeError as e:
		raise HTTPException(status_code=502, detail=str(e))


def apply_dslr_settings(
	camera_index: int,
	request: DSLRSettingsUpdate,
	current_user: User = Depends(allow_contributor),
):
	"""
	Apply DSLR settings (ISO, shutter speed, aperture, image format) to the
	given camera via PTP.  Only fields present in the request body are applied;
	omitted fields are left at their current camera value. On a gphoto2 DSLR
	a 200 for an image format means one of two things. For a body the unit
	identifies, the camera holds the format and it is stored for the body.
	For a body it cannot identify (no serial, or one another body answers
	to), the camera holds the format and nothing is stored, which the
	response shows with stored_image_format null. In every other outcome the
	camera is set back to the format it held before the request and the
	answer is 502, whose detail says whether it was set back
	(GPhoto2Backend.apply_dslr_settings).

	Returns HTTP 501 when the active backend does not support DSLR settings.
	"""
	from capture.service import get_backend
	backend = get_backend()
	caps = backend.get_capabilities()
	if not _takes_camera_settings(caps):
		raise HTTPException(
			status_code=501,
			detail="Active camera backend does not support DSLR settings.",
		)
	from capture.backends.base import IMAGE_FORMATS, normalise_image_format
	settings = request.model_dump(exclude_none=True)
	offered = caps.get("image_formats") or IMAGE_FORMATS
	if request.image_format is not None:
		# The old name RAW is taken as RAW+JPEG (capture.backends.base).
		image_format = normalise_image_format(request.image_format)
		if image_format is None or image_format not in offered:
			raise HTTPException(
				status_code=422,
				detail=f"image_format must be one of {', '.join(offered)}; got {request.image_format!r}",
			)
		settings["image_format"] = image_format
	if not caps.get("dslr_settings"):
		others = sorted(name for name in settings if name != "image_format")
		if others:
			raise HTTPException(
				status_code=422,
				detail=f"This camera takes only image_format here, not {', '.join(others)}",
			)
	try:
		updated = backend.apply_dslr_settings(camera_index, settings)
		return DSLRSettingsResponse(**updated)
	except RuntimeError as e:
		raise HTTPException(status_code=502, detail=str(e))


class OrientationRequest(BaseModel):
	"""Request body for setting a camera body's saved rotation (NEH-71)."""
	orientation: Literal[0, 90, 180, 270]
	# Hardware id the client resolved for this index (from GET /devices or
	# POST /rescan). Checked against the index's current identity so a
	# rescan racing this request can't save the value onto the wrong body.
	hardware_id: str


def set_camera_orientation(
	camera_index: int,
	request: OrientationRequest,
	current_user: User = Depends(allow_contributor),
):
	"""
	Persist the clockwise rotation to apply for the camera body at this index.

	Saved to the registry keyed by hardware id (NEH-71), not by index, so it
	survives reopening the app and rebooting the Pi - unlike the per-capture
	rotate_deg fields, which are never persisted. Hardware ids are stable
	across re-enumeration (NEH-129) while indices are not.

	The request body carries the hardware id the client resolved for this
	index. A rescan can put a different body on the same index between that
	read and this write; if the index's current identity does not match the
	one in the request, this returns 409 instead of silently saving the new
	value under someone else's body. The client should reload the
	device list and try again.
	"""
	try:
		from capture.camera_registry import CameraRegistry
		from capture.service import get_backend
	except ImportError as e:
		raise HTTPException(status_code=503, detail=f"Capture system not available: {e}")

	registry = CameraRegistry()
	hw_id, info = registry.get_camera_hardware_id(camera_index)

	if hw_id is None:
		raise HTTPException(status_code=404, detail=f"Camera {camera_index} is not connected")

	if hw_id != request.hardware_id:
		raise HTTPException(
			status_code=409,
			detail=(
				f"Camera {camera_index} is now {hw_id}, not {request.hardware_id}; "
				"reload the device list and try again"
			),
		)

	if registry.get_camera_by_id(hw_id) is None:
		# A body that was never calibrated must still be able to hold an
		# orientation. Register it under the identity just checked above -
		# never re-resolve it, per the same guard as the 409 check.
		registry.register_resolved(hw_id, info, camera_index)

	registry.update_orientation(hw_id, request.orientation)

	try:
		backend = get_backend()
		raw_devices = backend.list_devices()
	except Exception as exc:
		logger.exception(f"Camera enumeration failed after orientation update: {exc}")
		raise HTTPException(status_code=503, detail=f"Camera enumeration failed: {exc}")

	for device_info in _device_infos(raw_devices, registry):
		if device_info.index == camera_index:
			return device_info

	raise HTTPException(status_code=404, detail=f"Camera {camera_index} is not connected")


def create_camera_settings(
	payload: CameraSettingsCreate,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	if not db.query(RecordImage).filter(RecordImage.id == payload.record_image_id).first():
		raise HTTPException(status_code=404, detail="Record not found")

	try:
		cs = CameraSettings(**payload.dict())
		db.add(cs)
		db.commit()
		db.refresh(cs)
	except IntegrityError as e:
		db.rollback()
		raise integrity_conflict(e)
	return CameraSettingsRead.model_validate(cs)


def list_camera_settings(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=1000),
    space: Optional[str] = space_query_param(),
    current_user: User = Depends(allow_read_only),
    db: Session = Depends(get_db_dependency)
):
	"""The camera settings rows of the images of the caller's space (app.core.testing_space.scope_query)."""
	items = scope_query(db.query(CameraSettings), CameraSettings, current_user, space).offset(skip).limit(limit).all()
	return [CameraSettingsRead.model_validate(i) for i in items]


def get_camera_settings(
	id: int,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	cs = db.query(CameraSettings).filter(CameraSettings.id == id).first()
	if not cs:
		raise HTTPException(status_code=404, detail="Camera settings not found")
	return CameraSettingsRead.model_validate(cs)


def update_camera_settings(
	id: int,
	payload: CameraSettingsUpdate,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""Update camera settings by ID."""
	cs = db.query(CameraSettings).filter(CameraSettings.id == id).first()
	if not cs:
		raise HTTPException(status_code=404, detail="Camera settings not found")
	
	for field, value in payload.model_dump(exclude_unset=True).items():
		setattr(cs, field, value)
	
	db.add(cs)
	db.commit()
	db.refresh(cs)
	return CameraSettingsRead.model_validate(cs)


def delete_camera_settings(
	id: int,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""Delete camera settings by ID."""
	cs = db.query(CameraSettings).filter(CameraSettings.id == id).first()
	if not cs:
		raise HTTPException(status_code=404, detail="Camera settings not found")
	
	db.delete(cs)
	db.commit()
	return {"detail": "Camera settings deleted"}
