"""The /cameras router: every camera route, registered in the order the application matches them.

main.py includes `router` under /cameras. The handlers live in sibling
modules, by concern:

* app.api.cameras_devices: device listing and set-up, roles, rescan, side,
  capabilities, and the set-up refusals of a capture.
* app.api.cameras_preview: live preview, focus, camera controls and test
  capture.
* app.api.cameras_alignment: the alignment card.
* app.api.cameras_capture: the single and paired captures, the focal length
  notice and capture requests, with app.api.cameras_capture_checks (the
  refusals) and app.api.cameras_capture_records (what a capture writes).
* app.api.cameras_settings: calibration, the unit's exposure, DSLR
  settings, orientation and the stored camera settings.
* app.api.cameras_access: the role checks and the routes' logger.

Each handler is registered here, below, with the path, method, response
model and dependencies it is served with. FastAPI matches routes in the
order they were added, and several paths overlap with a parameter
(/setup and /{id}, /preview/tmp and /preview/{camera_index}), so the order
of the registrations is the order of matching: a new route goes where it
must be matched, not at the end of its module's group.

Tests: python -m pytest tests/unit/test_api.py tests/unit/test_system_pairing.py

Version: 0.5.0
"""

from typing import List

from fastapi import APIRouter, Depends

from app.core import camera_hold, unit_activity
from app.schemas.camera import CameraSettingsRead
from app.api.cameras_devices import (
	CameraRolesResponse,
	CameraSetupResponse,
	DeviceInfo,
	get_camera_capabilities,
	get_camera_setup,
	list_camera_devices,
	rescan_camera_devices,
	set_camera_roles,
	set_camera_side,
)
from app.api.cameras_preview import (
	FocusResponse,
	apply_camera_settings,
	flush_preview_tmp_files,
	get_camera_preview,
	get_focus,
	lock_camera_focus,
	set_focus,
	test_capture,
	unlock_camera_focus,
)
from app.api.cameras_alignment import (
	AlignmentLiveReading,
	AlignmentReading,
	AlignmentStatus,
	check_alignment,
	check_alignment_live,
	get_alignment,
	record_alignment,
)
from app.api.cameras_capture import (
	CaptureResponse,
	FocalLengthDismissResponse,
	FocalLengthNoticeResponse,
	dismiss_focal_length_notice,
	get_capture_request,
	get_focal_length_notice,
	trigger_capture,
	trigger_dual_capture,
)
from app.api.cameras_settings import (
	CalibrationResponse,
	DSLRSettingsResponse,
	WhiteBalanceCalibrationResponse,
	apply_dslr_settings,
	calibrate_camera,
	calibrate_white_balance,
	commit_manual_white_balance,
	create_camera_settings,
	delete_camera_settings,
	get_camera_settings,
	get_dslr_settings,
	get_unit_exposure,
	list_camera_settings,
	set_camera_orientation,
	set_unit_exposure,
	update_camera_settings,
)

# Routes that carry the camera hold count their handler as camera work (app.core.camera_hold).
router = APIRouter(route_class=camera_hold.CameraWorkRoute)

# Routes that take a picture or hold a camera busy carry this, so the
# backend knows a camera is in use (app.core.unit_activity). A route
# dependency rather than a parameter: the routes' signatures stay as they are.
# camera_request marks the request's context as that work, so a camera init
# that never returns inside it can be told apart (NEH-418).
# volume_camera_work refuses the request while another person's quick scan
# holds the cameras, before the handler's first check; the router's route
# class notes the work once the handler is entered, so a quick scan waits
# for it (app.core.camera_hold, NEH-354). A capture also reads its
# client_capture_id first, so a capture already stored is answered again.
_CAMERA_HOLD = Depends(camera_hold.volume_camera_work)
_CAMERA_BUSY = [Depends(unit_activity.tracked), Depends(unit_activity.camera_request), _CAMERA_HOLD]
_CAPTURE_BUSY = [Depends(unit_activity.tracked), Depends(unit_activity.camera_request),
                 Depends(camera_hold.capture_replay), _CAMERA_HOLD]

# app.api.cameras_devices
router.get("/devices", response_model=List[DeviceInfo])(list_camera_devices)
router.get("/setup", response_model=CameraSetupResponse)(get_camera_setup)
router.put("/roles", response_model=CameraRolesResponse, dependencies=[_CAMERA_HOLD])(set_camera_roles)
router.post("/rescan", response_model=List[DeviceInfo], dependencies=_CAMERA_BUSY)(rescan_camera_devices)
router.post("/side/{camera_index}", response_model=List[DeviceInfo], dependencies=[_CAMERA_HOLD])(set_camera_side)
router.get("/capabilities")(get_camera_capabilities)

# app.api.cameras_preview
router.get("/preview/{camera_index}")(get_camera_preview)
router.delete("/preview/tmp")(flush_preview_tmp_files)
router.get("/focus/{camera_index}", response_model=FocusResponse)(get_focus)
router.post("/focus/{camera_index}", response_model=FocusResponse, dependencies=_CAMERA_BUSY)(set_focus)
router.post("/focus-lock/{camera_index}", dependencies=_CAMERA_BUSY)(lock_camera_focus)
router.delete("/focus-lock/{camera_index}", dependencies=[_CAMERA_HOLD])(unlock_camera_focus)
router.post("/settings/{camera_index}", dependencies=_CAMERA_BUSY)(apply_camera_settings)
router.post("/test-capture/{camera_index}", dependencies=_CAMERA_BUSY)(test_capture)

# app.api.cameras_alignment
router.get("/alignment", response_model=AlignmentStatus)(get_alignment)
router.post("/alignment-check/{camera_index}", response_model=AlignmentReading, dependencies=_CAMERA_BUSY)(check_alignment)
router.post("/alignment-live/{camera_index}", response_model=AlignmentLiveReading, dependencies=_CAMERA_BUSY)(check_alignment_live)
router.post("/alignment/{camera_index}", response_model=AlignmentReading, dependencies=_CAMERA_BUSY)(record_alignment)

# app.api.cameras_capture
router.post("/capture", response_model=CaptureResponse, dependencies=_CAPTURE_BUSY)(trigger_capture)
router.post("/capture/dual", response_model=CaptureResponse, dependencies=_CAPTURE_BUSY)(trigger_dual_capture)
router.get("/focal-length-notice", response_model=FocalLengthNoticeResponse)(get_focal_length_notice)
router.post("/focal-length-notice/dismiss", response_model=FocalLengthDismissResponse)(dismiss_focal_length_notice)
router.get("/capture-requests/{client_capture_id}", response_model=None)(get_capture_request)

# app.api.cameras_settings
router.post("/calibrate", response_model=CalibrationResponse, dependencies=_CAMERA_BUSY)(calibrate_camera)
router.post("/calibrate/white-balance", response_model=WhiteBalanceCalibrationResponse, dependencies=_CAMERA_BUSY)(calibrate_white_balance)
router.post("/calibrate/white-balance/manual", response_model=WhiteBalanceCalibrationResponse,
             dependencies=[_CAMERA_HOLD])(commit_manual_white_balance)
router.get("/exposure")(get_unit_exposure)
router.put("/exposure", dependencies=_CAMERA_BUSY)(set_unit_exposure)
router.get("/dslr/{camera_index}/settings", response_model=DSLRSettingsResponse)(get_dslr_settings)
router.put("/dslr/{camera_index}/settings", response_model=DSLRSettingsResponse, dependencies=_CAMERA_BUSY)(apply_dslr_settings)
router.put("/{camera_index}/orientation", response_model=DeviceInfo, dependencies=[_CAMERA_HOLD])(set_camera_orientation)
router.post("/", response_model=CameraSettingsRead, dependencies=[_CAMERA_HOLD])(create_camera_settings)
router.get("/", response_model=List[CameraSettingsRead])(list_camera_settings)
router.get("/{id}", response_model=CameraSettingsRead)(get_camera_settings)
router.put("/settings/{id}", response_model=CameraSettingsRead, dependencies=[_CAMERA_HOLD])(update_camera_settings)
router.delete("/settings/{id}", dependencies=[_CAMERA_HOLD])(delete_camera_settings)
