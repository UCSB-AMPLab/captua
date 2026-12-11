"""The /cameras routes that list and set up the cameras, and the set-up refusals of a capture.

Holds the device rows (DeviceInfo, with each body's exposure) and the
routes that list, rescan and name them: GET /devices, GET /setup,
PUT /roles, POST /rescan, POST /side/{camera_index} and GET /capabilities.
It also holds the camera registry (`_get_camera_registry`, which tests
patch here), the set-up report, and the refusals a capture takes from the
cameras' state: set-up needed, a lens reading AF, a camera whose alignment
needs adjusting, a page before its colour card shots. `_not_answering` is
the 503 for a camera whose init has not returned, shared by every camera
route. The quick scan routes (app.api.quick_scan) read the registry and the
set-up refusal from here.

The handlers are registered on the router in app.api.cameras, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_camera_roles_route.py
tests/unit/test_rescan_route.py tests/unit/test_orientation_registry.py
tests/unit/test_capture_refusal_not_answering.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from app.models.record import Record
from typing import List, Literal, Optional
from pydantic import BaseModel, Field, model_validator

from app.core.space_routes import QUICK_SCAN_ROLE
from app.models.user import User
from app.models.volume import Volume
from app.core import unit_exposure
from app.api.cameras_access import allow_admin, allow_contributor, allow_read_only, logger


class DeviceInfo(BaseModel):
	"""Information about a detected camera device."""
	hardware_id: str
	model: str
	index: int
	location: Optional[str] = None
	machine_id: Optional[str] = None
	label: Optional[str] = None
	calibrated: bool = False
	# Calibration data (populated when calibrated=True)
	lens_position: Optional[float] = None
	awb_gains: Optional[List[float]] = None
	# The body's effective clockwise rotation: the saved one, or, when none
	# was ever saved, the default for the body's role: 270 left, 90 right, 90
	# with no role (CameraRegistry.effective_orientation). Never null.
	orientation: int = 90
	# True when an orientation was saved for this body; False when
	# `orientation` is the default.
	orientation_saved: bool = False
	# The default for the body's role, whatever is saved: 270 left, 90 right,
	# 90 with no role (CameraRegistry.default_orientation). Never null.
	default_orientation: int = 90
	# Capabilities
	has_aperture_control: bool = False
	supports_zoom: bool = False  # True when ScalerCrop is available (picamera2 backend)
	# True for a Pi camera whose lens the rpicam-still driver sets through
	# its lens control, so its focus can be calibrated (NEH-500).
	has_lens_control: bool = False
	# Stepped optical zoom (CHDK backend only): how many steps the lens has,
	# and the step the backend last confirmed on the camera. Null until the
	# camera has reported them, and always null on other backends.
	zoom_steps: Optional[int] = None
	zoom_step: Optional[int] = None
	# Seconds the camera's clock differs from the unit's at the last check,
	# negative when the camera is behind. Null when not measured or not a CHDK
	# camera. A live measurement: it is not stored.
	clock_offset_s: Optional[float] = None
	# Which pages this body shoots: "odd", "even", or null when it has no
	# parity (CHDK backend only; the file that carries it lives on the card).
	# Not a side of the table - left and right are the kiosk's swap toggle.
	side: Optional[str] = None
	# Why this body may not capture, in words for the operator: two bodies on
	# one parity, or a body with no identity. Null when it is ready.
	error: Optional[str] = None
	# The USB socket the body is plugged into, as a topology path ("1-1.2"),
	# and the body's serial. Null where the backend cannot tell.
	usb_port: Optional[str] = None
	serial: Optional[str] = None
	# The page this body photographs, "left" or "right", as stored in the
	# camera registry, and whether the operator has confirmed it.
	role: Optional[str] = None
	role_confirmed: bool = False
	usb_port_at_confirmation: Optional[str] = None
	# The role the backend's current placement suggests ("own_txt" for a
	# CHDK card parity, "gphoto2_pin" for a bindings pin). It is shown to the
	# operator and nothing acts on it.
	role_guess: Optional[str] = None
	role_guess_source: Optional[str] = None
	# Focus lock (CHDK backend only). focus_locked is null until the body is
	# in shooting mode, then true while the camera holds a lock it confirmed.
	# focus_distance is the distance in mm the camera reported for that lock.
	# focus_stale is true when the zoom moved after the last lock, and
	# focus_restore_failed when a stored distance was sent on entering
	# shooting mode and the camera did not report it back.
	focus_locked: Optional[bool] = None
	focus_distance: Optional[int] = None
	focus_stale: bool = False
	focus_restore_failed: bool = False
	# The settings the CHDK backend sets on opening (ND filter, flash, JPEG
	# quality, picture size; NEH-365) that the camera refused or read back
	# with another value. Empty when all were set, and on other backends.
	settings_unconfirmed: List[str] = []
	# True when the body's init has not returned for the backend's limit
	# (gphoto2, NEH-418), or has failed with a transport error after the
	# backend's USB resets of it are used up (gphoto2, NEH-499): the camera
	# is not answering, and the operator switches it off and on or restarts
	# the unit.
	not_answering: bool = False
	# The unit's exposure on this camera (NEH-346, app.core.unit_exposure.
	# device_exposure): what Captua sets on this kind of camera, what was read
	# from it, the choices it offers, and what differs from the unit's choice.
	exposure: Optional["DeviceExposure"] = None


class DeviceExposure(BaseModel):
	"""A camera's exposure, as app.core.unit_exposure.device_exposure builds it."""
	settable: List[str] = []
	read: dict = {}
	choices: dict = {}
	unconfirmed: List[str] = []
	differs: List[str] = []
	automatic: List[str] = []


DeviceInfo.model_rebuild()


def _setup_confirmed_at():
	"""When the operator last confirmed which page each camera photographs; None when unknown.

	The focal length warnings (app.core.focal_length) take it as the
	earliest a volume's start can be. A registry that cannot be read is None
	and never fails the capture.
	"""
	registry = _get_camera_registry()
	if registry is None:
		return None
	try:
		return registry.get_confirmed_pair_at()
	except Exception as exc:
		logger.warning(f"Reading when the camera set-up was confirmed failed: {exc!r}")
		return None


def _get_camera_registry():
	"""Get or create camera registry. Handles import errors gracefully."""
	try:
		from capture.camera_registry import CameraRegistry
		return CameraRegistry()
	except ImportError as e:
		logger.warning(f"Camera registry not available: {e}")
		return None
	except Exception as e:
		logger.error(f"Failed to initialize camera registry: {e}")
		return None


# The role fields a registry record may carry; a device row reads them as None
# when the registry is unavailable.
_ROLE_RECORD_KEYS = ("role", "role_confirmed_at", "usb_port_at_confirmation")


def _device_infos(raw_devices, registry) -> List[DeviceInfo]:
	"""Enrich raw backend device dicts with registry calibration data.

	Shared by the enumeration and rescan routes so both return the same
	DeviceInfo shape from the same backend dicts. A registry of None (import or
	init failure) simply means nothing is enriched; enumeration still works.
	"""
	# Function-local, as every capture import in this file is: importing the
	# capture package starts the camera service module.
	from capture.camera_roles import confirmed_role
	from capture.camera_registry import CameraRegistry

	# The unit's exposure, read once for every row (NEH-346).
	chosen, settable = None, ()
	focus_key = "lens_position"
	try:
		chosen = registry.get_exposure() if registry else None
		import capture.service as capture_service
		backend = capture_service._backend
		settable = backend.exposure_keys() if backend is not None else ()
		focus_key = getattr(backend, "focus_calibration_key", "lens_position")
	except Exception as exc:
		logger.warning(f"The unit's exposure could not be read for the device rows: {exc!r}")

	devices = []
	for dev in raw_devices:
		hw_id = dev["hardware_id"]
		idx = dev["index"]

		camera_data = registry.get_camera_by_id(hw_id) if registry else None
		# The same keys CameraRegistry.get_role_record reads, taken from the
		# record already fetched, each None when absent.
		role_record = {key: (camera_data or {}).get(key) for key in _ROLE_RECORD_KEYS}
		calibrated = False
		machine_id = None
		label = None
		lens_position = None
		awb_gains = None
		stored_orientation = None

		if camera_data:
			focus_cal = camera_data.get("calibration", {}).get("focus", {})
			# Calibrated only in the built backend's unit (dioptres or the lens
			# control's raw value; CameraBackend.focus_calibration_key).
			calibrated = bool(focus_cal.get("success")) and focus_cal.get(focus_key) is not None
			machine_id = camera_data.get("machine_id")
			label = camera_data.get("label")
			lens_position = focus_cal.get("lens_position")
			awb_raw = camera_data.get("calibration", {}).get("white_balance", {}).get("awb_gains")
			if awb_raw:
				awb_gains = list(awb_raw)
			stored_orientation = camera_data.get("orientation")

		devices.append(DeviceInfo(
			hardware_id=hw_id,
			model=dev.get("model", "unknown"),
			index=idx,
			location=dev.get("location"),
			machine_id=machine_id,
			label=label,
			calibrated=calibrated,
			lens_position=lens_position,
			awb_gains=awb_gains,
			# Always the effective angle; a malformed stored value reads as
			# the default and counts as not saved.
			orientation=CameraRegistry.effective_orientation(stored_orientation, role_record["role"]),
			orientation_saved=CameraRegistry.is_valid_orientation(stored_orientation),
			default_orientation=CameraRegistry.default_orientation(role_record["role"]),
			has_aperture_control=dev.get("has_aperture_control", False),
			supports_zoom=dev.get("supports_zoom", False),
			has_lens_control=dev.get("has_lens_control", False),
			zoom_steps=dev.get("zoom_steps"),
			zoom_step=dev.get("zoom_step"),
			clock_offset_s=dev.get("clock_offset_s"),
			side=dev.get("side"),
			error=dev.get("error"),
			usb_port=dev.get("usb_port"),
			serial=dev.get("serial"),
			role=role_record["role"],
			role_confirmed=confirmed_role(role_record) is not None,
			usb_port_at_confirmation=role_record["usb_port_at_confirmation"],
			role_guess=dev.get("role_guess"),
			role_guess_source=dev.get("role_guess_source"),
			focus_locked=dev.get("focus_locked"),
			focus_distance=dev.get("focus_distance"),
			focus_stale=dev.get("focus_stale", False),
			focus_restore_failed=dev.get("focus_restore_failed", False),
			not_answering=dev.get("not_answering", False),
			settings_unconfirmed=dev.get("settings_unconfirmed") or [],
			exposure=unit_exposure.device_exposure(dev.get("exposure"), settable, chosen),
		))

	return devices


def list_camera_devices(current_user: User = Depends(allow_read_only)):
	"""
	Return available camera devices detected by the active camera backend.

	Returns hardware IDs, models, and calibration status for each camera.
	Works with both picamera2 (IMX519) and gphoto2 (DSLR) backends.
	On non-Pi systems or if camera libraries aren't available, returns empty list.

	A quick-scan-only account (NEH-354) receives each camera's index, its
	confirmed role and whether it answers only (_quick_scan_devices).
	"""
	registry = _get_camera_registry()

	try:
		from capture.service import get_backend
		backend = get_backend()
		raw_devices = backend.list_devices()
	except Exception as e:
		logger.error(f"Failed to list camera devices: {e}")
		return []

	devices = _device_infos(raw_devices, registry)
	if current_user.role == QUICK_SCAN_ROLE:
		return JSONResponse(_quick_scan_devices(devices))
	return devices


def _quick_scan_devices(devices: List["DeviceInfo"]) -> list:
	"""The quick scan screen's camera rows, of named fields only: index, role, role_confirmed, not_answering.

	The screen finds the left and the right camera by their confirmed role;
	no hardware id, serial, port, label, calibration or exposure is sent.
	"""
	return [{"index": d.index, "role": d.role, "role_confirmed": d.role_confirmed,
	         "not_answering": d.not_answering} for d in devices]


# One flat sentence per camera_roles reason code, for the operator.
CAMERA_SETUP_MESSAGES = {
	"identity_missing": "Captua cannot identify this camera and cannot store a role for it.",
	"identity_ambiguous": "Two connected cameras report the same identity, and Captua cannot store a role for either.",
	"role_unconfirmed": "Captua has no confirmed role for this camera.",
	"role_conflict": "Two cameras have the same confirmed role, and the operator must confirm which page each one photographs.",
	"pair_changed": "The connected cameras are not the pair the operator last confirmed, and the operator must confirm their roles again.",
	"port_changed": "This camera is in a different USB socket than when the operator confirmed its role, and the operator must confirm it again.",
}


class CameraSetupReason(BaseModel):
	"""One reason the camera roles need the operator, with the bodies it concerns."""
	code: str
	message: str
	hardware_ids: List[Optional[str]]


class CameraSetupResponse(BaseModel):
	"""Whether the operator must set or confirm the camera roles, and why."""
	needs_setup: bool
	reasons: List[CameraSetupReason]
	confirmed_pair: Optional[dict] = None


def _setup_report(raw_devices, registry) -> CameraSetupResponse:
	"""Evaluate the stored roles against these device rows, for the operator.

	GET /cameras/setup and PUT /cameras/roles both answer with this. A
	registry of None reads as one with no roles and no confirmed pair.
	"""
	from capture.camera_roles import evaluate_setup

	hardware_ids = [dev.get("hardware_id") for dev in raw_devices if dev.get("hardware_id")]
	records = registry.get_role_records(hardware_ids) if registry else {}
	confirmed_pair = registry.get_confirmed_pair() if registry else None

	result = evaluate_setup(raw_devices, records, confirmed_pair)
	return CameraSetupResponse(
		needs_setup=result["needs_setup"],
		reasons=[
			CameraSetupReason(
				code=reason["code"],
				message=CAMERA_SETUP_MESSAGES[reason["code"]],
				hardware_ids=reason["hardware_ids"],
			)
			for reason in result["reasons"]
		],
		confirmed_pair=confirmed_pair,
	)


def _not_answering_before_setup(raw_devices, report: CameraSetupResponse) -> Optional[int]:
	"""The index of the first listed camera that is not answering, while *report* needs set-up; else None.

	A row marked not_answering (NEH-418, NEH-499) often has no identity, so
	the set-up check names it; camera set-up cannot help with a body that
	cannot be opened. The capture refusal (_refuse_a_capture_while_camera_
	setup_is_needed) and GET /cameras/setup put this camera first. While
	set-up is not needed, the open of that camera answers for it.
	"""
	if not report.needs_setup:
		return None
	return next((dev.get("index") for dev in raw_devices if dev.get("not_answering")), None)


CAMERA_SETUP_NEEDED = "camera_setup_needed"


CAMERA_SETUP_NEEDED_MESSAGE = "The cameras' pages are not set. Confirm which page each camera photographs, then capture."


# The reason a capture's set-up refusal gives when the bodies could not be listed.
CAMERA_LIST_UNREADABLE = "camera_list_unreadable"


CAMERA_LIST_UNREADABLE_MESSAGE = "Captua could not read the camera list to check which page each camera photographs. Reload the camera list, then capture."


def _refuse_a_capture_while_camera_setup_is_needed() -> list:
	"""409 camera_setup_needed while the cameras' pages are not set, or when the camera list cannot be read.

	Returns the device rows it listed, for the alignment refusal
	(_refuse_a_capture_with_a_camera_to_adjust), so the bodies are listed
	once per capture request.

	The check GET /cameras/setup reports (_setup_report), on one listing of
	the backend's bodies: one list_devices call per capture request, beside
	the one default_camera_config_from_registry makes for each camera on
	the gphoto2 and CHDK backends. The detail's `reasons` are the setup
	report's reason codes, or `camera_list_unreadable` when the listing
	fails or the capture system cannot be reached. When set-up is needed
	and a listed camera is not answering (_not_answering_before_setup),
	the refusal is instead the 503 camera_not_answering for that camera,
	in the shape the open path gives (_not_answering). Every page capture,
	retakes and inserts included, is checked; the camera check's test
	captures are not. Called after the volume and retake refusals, before
	the unit's turn lock is taken, any number taken or any camera touched.
	"""
	try:
		from capture.service import get_backend
		raw_devices = get_backend().list_devices()
	except Exception as exc:
		logger.warning(f"Listing cameras for the capture's set-up check failed: {exc!r}")
		raise HTTPException(status_code=409, detail={
			"code": CAMERA_SETUP_NEEDED,
			"message": CAMERA_LIST_UNREADABLE_MESSAGE,
			"reasons": [CAMERA_LIST_UNREADABLE],
		})
	report = _setup_report(raw_devices, _get_camera_registry())
	silent = _not_answering_before_setup(raw_devices, report)
	if silent is not None:
		from capture.backends.errors import CameraNotAnsweringError
		raise _not_answering(CameraNotAnsweringError(silent))
	if report.needs_setup:
		raise HTTPException(status_code=409, detail={
			"code": CAMERA_SETUP_NEEDED,
			"message": CAMERA_SETUP_NEEDED_MESSAGE,
			"reasons": [reason.code for reason in report.reasons],
		})
	return raw_devices


LENS_ON_AF = "lens_on_af"


LENS_ON_AF_MESSAGE = "A camera's lens is on AF. Set it to MF, or send the capture again allowing AF."


def _refuse_a_capture_while_a_lens_reads_af(camera_indices: List[int], allowed: bool) -> None:
	"""409 lens_on_af while the lens of any of *camera_indices* reads AF, unless the request allows it (NEH-335).

	Each camera the capture would trigger is read live
	(capture.service_controls.lens_reads_af), one after the other. The detail's
	`cameras` are the indices that read AF. A camera that cannot tell
	(None) refuses nothing. `allowed` is the request's allow_lens_af: no
	camera is read and nothing is kept for a later request. Every page
	capture, retakes and inserts included, is checked; the test captures
	are not. Called after the set-up and colour card refusals, before the
	unit's turn lock is taken, any number taken or any shutter fired.
	"""
	if allowed:
		return
	from capture.service_controls import lens_reads_af
	on_af = [i for i in camera_indices if lens_reads_af(i) is True]
	if on_af:
		raise HTTPException(status_code=409, detail={
			"code": LENS_ON_AF,
			"message": LENS_ON_AF_MESSAGE,
			"cameras": on_af,
		})


CAMERA_ALIGNMENT_ADJUST = "camera_alignment_adjust"


CAMERA_ALIGNMENT_ADJUST_MESSAGE = "A camera's recorded alignment needs adjusting. Adjust the camera and check its alignment again in the camera set-up, or ask an administrator to capture anyway."


ALIGNMENT_OVERRIDE_ADMIN_ONLY = "alignment_override_admin_only"


ALIGNMENT_OVERRIDE_ADMIN_ONLY_MESSAGE = "Only an administrator may capture while a camera's alignment needs adjusting."


def _alignment_evaluation(registry):
	"""capture.camera_alignment.evaluate on what the registry holds; a registry of None holds nothing."""
	from capture.camera_alignment import evaluate

	pair = registry.get_confirmed_pair() if registry else None
	bodies = [hw for hw in (pair or {}).values() if hw]
	alignments = {hw: registry.get_alignment(hw) for hw in bodies} if registry else {}
	return evaluate(alignments, pair)


def _refuse_a_capture_with_a_camera_to_adjust(db: Session, volume_id: Optional[int],
                                              retake_record: Optional[Record], raw_devices: list,
                                              camera_indices: List[int], allowed: bool, user: User) -> None:
	"""409 camera_alignment_adjust while a camera the capture would trigger is recorded in the band "adjust" (NEH-462).

	Only a capture into a real volume is checked: a testing volume's is
	never refused. The alignment is the one recorded in the camera set-up
	for the pair confirmed now (capture.camera_alignment); a body with no
	alignment recorded, or one recorded for another pair, refuses nothing:
	the Overview asks an administrator for the step instead. A check from
	the camera check's "Check alignment with the card" is never recorded,
	so it never refuses or allows anything here. The cameras are named by
	index through `raw_devices`, the rows the set-up refusal listed. The
	detail's `cameras` are the indices refused. `allowed` is the request's
	allow_misaligned_camera: from an administrator the capture is taken and
	nothing is kept for a later request; from anyone else it is refused 403
	alignment_override_admin_only. Every page capture, retakes and inserts
	included, is checked; the test captures are not. A registry that cannot
	be read refuses nothing. Called after the focal length refusal, before
	any lens is read, the unit's turn lock taken, any number taken or any
	shutter fired.
	"""
	target_volume_id = volume_id or (retake_record.volume_id if retake_record is not None else None)
	volume = db.get(Volume, target_volume_id) if target_volume_id is not None else None
	if volume is None or volume.testing:
		return
	if allowed:
		if user.role == "admin":
			return
		raise HTTPException(status_code=403, detail={
			"code": ALIGNMENT_OVERRIDE_ADMIN_ONLY,
			"message": ALIGNMENT_OVERRIDE_ADMIN_ONLY_MESSAGE,
		})
	try:
		from capture.camera_alignment import bodies_to_adjust
		to_adjust = set(bodies_to_adjust(_alignment_evaluation(_get_camera_registry())))
	except Exception as exc:
		logger.warning(f"Reading the cameras' recorded alignment for a capture failed: {exc!r}")
		return
	if not to_adjust:
		return
	body_at = {dev.get("index"): dev.get("hardware_id") for dev in raw_devices or []}
	refused = [i for i in camera_indices if body_at.get(i) in to_adjust]
	if refused:
		raise HTTPException(status_code=409, detail={
			"code": CAMERA_ALIGNMENT_ADJUST,
			"message": CAMERA_ALIGNMENT_ADJUST_MESSAGE,
			"cameras": refused,
			"may_override": user.role == "admin",
		})


def _refuse_a_page_before_its_colour_card_shots(db: Session, volume_id: int, retake_record: Optional[Record]) -> None:
	"""409 colour_card_pending for a new page while the volume's colour card shots are due (app.core.colour_card).

	A retake is never refused. Called after the volume refusals, with the
	volume's row locked, before any number is taken or camera touched.
	"""
	if retake_record is not None:
		return
	from app.core import colour_card
	colour_card.refuse_page_while_pending(db, db.get(Volume, volume_id))


def get_camera_setup(current_user: User = Depends(allow_read_only)):
	"""
	Report whether the operator must set or confirm the camera roles.

	A camera's role is the page it photographs, "left" or "right", stored in
	the camera registry per body. This route compares the stored roles and
	the pair last confirmed together with the bodies the backend lists now,
	through capture.camera_roles.evaluate_setup. It reports only: nothing
	here, and nothing in capture, acts on the result.

	A backend that cannot list its devices is a 503, because an empty list
	would report that no setup is needed.

	While set-up would be needed and a listed camera is not answering
	(_not_answering_before_setup), the report is needs_setup false with no
	reasons: a capture is then refused 503 camera_not_answering for that
	camera, and the interface does not open the camera step for a body
	that cannot be opened.

	A quick-scan-only account (NEH-354) receives `needs_setup` only: its
	screen says that the cameras are not set up, and names no body.
	"""
	try:
		from capture.service import get_backend
		raw_devices = get_backend().list_devices()
	except Exception as exc:
		logger.exception(f"Listing cameras for the setup check failed: {exc}")
		raise HTTPException(status_code=503, detail=f"Camera listing failed: {exc}")

	report = _setup_report(raw_devices, _get_camera_registry())
	if _not_answering_before_setup(raw_devices, report) is not None:
		# A capture is refused 503 camera_not_answering for that camera
		# instead, and the interface tells the operator to switch it off and
		# on; it does not offer the camera step.
		report = CameraSetupResponse(needs_setup=False, reasons=[], confirmed_pair=report.confirmed_pair)
	if current_user.role == QUICK_SCAN_ROLE:
		return JSONResponse({"needs_setup": report.needs_setup})
	return report


# The catalogued refusals of PUT /cameras/roles, each a flat sentence that
# says who must do what.
CAMERA_ROLES_REFUSALS = {
	"camera_not_connected": "A camera in the request is not connected, and the operator must reload the camera list and choose the cameras again.",
	"camera_identity_unusable": "Captua cannot identify a camera in the request, and the operator must give it an identity before setting its role.",
}


def _roles_refusal(code: str) -> HTTPException:
	return HTTPException(status_code=409, detail={"code": code, "message": CAMERA_ROLES_REFUSALS[code]})


class RoleBody(BaseModel):
	"""One body named in a roles request, by the hardware id the client listed."""
	hardware_id: str = Field(min_length=1)


class CameraRolesRequest(BaseModel):
	"""Request body for PUT /cameras/roles: the body for each page (NEH-342)."""
	left: RoleBody
	right: RoleBody

	@model_validator(mode="after")
	def _two_bodies(self):
		if self.left.hardware_id == self.right.hardware_id:
			raise ValueError("left and right must be two different cameras")
		return self


class CameraRolesResponse(BaseModel):
	"""The device rows and the setup report after a roles write."""
	devices: List[DeviceInfo]
	setup: CameraSetupResponse


def set_camera_roles(
	request: CameraRolesRequest,
	current_user: User = Depends(allow_contributor),
):
	"""
	Store which page each of two connected cameras photographs (NEH-342).

	The operator names the body for the left page and the body for the right
	page by hardware id. Both must be among the bodies the backend lists
	now, each with an identity of its own: a body that is not listed is a
	409 camera_not_connected, and a provisional body, a body with the
	per-index placeholder id or a body whose identity another body shares
	is a 409 camera_identity_unusable. A body the registry does not know is
	registered first, as the orientation route registers one.

	CameraRegistry.set_roles then writes both roles and the pair in one
	replace of cameras.json, with each body's USB socket, the backend's name
	and the operator's username. Two bodies that hold each other's roles
	exchange them in one request. A registry that cannot be written raises
	StorageUnavailableError, which the app answers with 503.

	The answer is the device rows and the setup report, read from the
	registry after the write, for the rows listed before it. A stored role
	sets only the default orientation of a body with none saved
	(CameraRegistry.effective_orientation); indexes, pins, card files and
	capture placement do not read it.
	"""
	try:
		from capture.camera_registry import CameraRegistry
		from capture.camera_roles import has_identity
		from capture.service import get_backend
	except ImportError as e:
		raise HTTPException(status_code=503, detail=f"Capture system not available: {e}")

	try:
		backend = get_backend()
		raw_devices = backend.list_devices()
	except Exception as exc:
		logger.exception(f"Listing cameras for the roles write failed: {exc}")
		raise HTTPException(status_code=503, detail=f"Camera listing failed: {exc}")

	chosen = {"left": request.left.hardware_id, "right": request.right.hardware_id}
	rows = {}
	for role, hw_id in chosen.items():
		matches = [dev for dev in raw_devices if dev.get("hardware_id") == hw_id]
		if not matches:
			raise _roles_refusal("camera_not_connected")
		if len(matches) > 1 or not has_identity(matches[0]) or matches[0].get("identity_ambiguous"):
			raise _roles_refusal("camera_identity_unusable")
		rows[role] = matches[0]

	registry = CameraRegistry()
	for row in rows.values():
		if registry.get_camera_by_id(row["hardware_id"]) is None:
			# Registered under the identity checked above, with the info the
			# backend reports for it, as the orientation route does.
			info = {
				"model": row.get("model"),
				"serial": row.get("serial"),
				"location": row.get("location"),
			}
			registry.register_resolved(row["hardware_id"], info, row["index"])

	registry.set_roles(
		chosen["left"],
		chosen["right"],
		ports={role: row.get("usb_port") for role, row in rows.items()},
		backend=backend.get_backend_name(),
		confirmed_by=current_user.username,
	)

	return CameraRolesResponse(
		devices=_device_infos(raw_devices, registry),
		setup=_setup_report(raw_devices, registry),
	)


def rescan_camera_devices(current_user: User = Depends(allow_contributor)):
	"""
	Re-detect the attached cameras and drop any stale device sessions.

	The operator's recovery lever when a DSLR drops off USB or re-enumerates
	onto a different port mid-session: the backend rebuilds its port map and
	closes the sessions that no longer match it, so the next capture opens
	against the hardware as it actually is. Returns the same DeviceInfo list as
	GET /devices.

	This mutates backend state, so it sits behind allow_contributor rather than
	allow_read_only. A backend failure is a 503 rather than an empty list: an
	empty list reads as "no cameras attached" and would hide the failure from
	the operator who just asked for a rescan.
	"""
	registry = _get_camera_registry()

	try:
		from capture.service import get_backend
		backend = get_backend()
		raw_devices = backend.rescan()
	except Exception as exc:
		logger.exception(f"Camera rescan failed: {exc}")
		raise HTTPException(status_code=503, detail=f"Camera rescan failed: {exc}")

	return _device_infos(raw_devices, registry)


class SideRequest(BaseModel):
	"""Request body for assigning a CHDK body's page parity (NEH-231)."""
	side: Literal["odd", "even"]


def set_camera_side(
	camera_index: int,
	request: SideRequest,
	current_user: User = Depends(allow_admin),
):
	"""
	Write which pages the body at this index shoots onto its own card.

	ODD or EVEN is a page parity, not a side of the table: which of the two
	the operator sees on the left is the kiosk's swap toggle, so a
	right-to-left volume needs nothing from here. The mapping is fixed - EVEN
	is camera 0, ODD is camera 1 - so assigning a parity usually moves the
	body to the other index, and the response is the re-enumerated device
	list rather than one row.

	Admin-only: it rewrites a body's identity on the card, minting an id for
	a body that has none, which is what lets a compact with no readable USB
	serial capture at all.

	Only the CHDK backend has cards to write, so another backend is a 501. A
	parity another connected body already shoots is a 409, because assigning
	it would leave two bodies shooting the same pages.

	Two connected bodies therefore cannot exchange parities in one step, and
	there is no order of requests that does it: each is refused by the other.
	The procedure is to take one body out of the picture first - disconnect
	it, POST /cameras/rescan so the appliance stops counting it, assign the
	parity to the body that is still connected, then reconnect the first body,
	rescan again and assign it the parity it should have. Both cards are
	written, and the pair comes back with one ODD and one EVEN.
	"""
	try:
		from capture.service import get_backend
	except ImportError as e:
		raise HTTPException(status_code=503, detail=f"Capture system not available: {e}")

	try:
		backend = get_backend()
	except Exception as exc:
		logger.exception(f"Camera backend unavailable: {exc}")
		raise HTTPException(status_code=503, detail=f"Camera backend unavailable: {exc}")

	name = backend.get_backend_name()
	if name != "chdk" or not hasattr(backend, "assign_side"):
		raise HTTPException(
			status_code=501,
			detail=(
				f"the {name} backend has no page parity to assign; it is "
				"written on a CHDK camera's own card"
			),
		)

	from capture.backends.chdk_errors import SideConflictError

	registry = _get_camera_registry()
	try:
		raw_devices = backend.assign_side(camera_index, request.side)
	except SideConflictError as exc:
		raise HTTPException(status_code=409, detail=str(exc))
	except ValueError as exc:
		raise HTTPException(status_code=422, detail=str(exc))
	except RuntimeError as exc:
		if "not connected" in str(exc):
			raise HTTPException(status_code=404, detail=str(exc))
		logger.exception(f"Assigning a page parity to camera {camera_index} failed: {exc}")
		raise HTTPException(status_code=502, detail=str(exc))

	return _device_infos(raw_devices, registry)


def get_camera_capabilities(current_user: User = Depends(allow_read_only)):
	"""
	Return the capability flags of the active camera backend.

	The frontend uses these flags to show/hide controls that are only
	available for specific backends (e.g. focus slider for picamera2,
	ISO/shutter/aperture dropdowns for gphoto2 DSLRs).

	Beside the flags, which kind of camera the unit drives and what is
	connected (app.core.camera_kind.report): `configured`, the kind in
	effect; `source`, why (`stored`, `environment`, `detected`,
	`last_used`, `default`); `connected`, the cameras of each kind found
	now, without claiming any; `detected`, the one kind connected, or null
	for none or for more than one (`mixed`); `mismatch`, true when cameras
	of another kind are connected and none of the kind in effect.

	Example response:
	    {
	        "backend": "gphoto2",
	        "live_preview": true,
	        "continuous_preview": false,
	        "focus_control": false,
	        "live_controls": false,
	        "zoom": false,
	        "zoom_steps": false,
	        "focus_lock": false,
	        "autofocus_calibration": false,
	        "dslr_settings": true,
	        "configured": "gphoto2",
	        "source": "detected",
	        "detected": "gphoto2",
	        "connected": {"picamera2": 0, "gphoto2": 2, "chdk": 0},
	        "mixed": false,
	        "mismatch": false
	    }
	"""
	try:
		from capture.service import get_backend
		from app.core import camera_kind
		backend = get_backend()
		caps = backend.get_capabilities()
		if current_user.role == QUICK_SCAN_ROLE:
			# A quick-scan-only account (NEH-354): whether its panes poll a
			# continuous preview, and nothing of the cameras or their kind.
			return {"continuous_preview": caps.get("continuous_preview", True) is not False}
		return {"backend": backend.get_backend_name(), **caps, **camera_kind.report(backend)}
	except HTTPException:
		raise
	except Exception as e:
		logger.error(f"Failed to get capabilities: {e}")
		raise HTTPException(status_code=503, detail=f"Capture system not available: {e}")


def _not_answering(exc) -> HTTPException:
	"""The 503 for a camera whose init has not returned (CameraNotAnsweringError, NEH-418).

	The detail names the camera by index; the interface names it by the
	page it photographs.
	"""
	return HTTPException(status_code=503, detail={
		"code": "camera_not_answering",
		"camera_index": exc.camera_index,
		"message": str(exc),
	})
