"""The capture routes: POST /cameras/capture and /cameras/capture/dual, the focal length notice and capture requests.

Holds the capture request and response bodies, the two capture handlers,
the check of the cameras' state each capture runs
(`_refuse_a_capture_the_cameras_are_not_ready_for`), the lens warnings
written after a capture (`_flag_lens_warnings`), GET and POST
/focal-length-notice, and GET /capture-requests/{client_capture_id}.

The handlers read the refusals of app.api.cameras_devices and
app.api.cameras_capture_checks and the helpers of
app.api.cameras_capture_records by the names imported here, so a test
that replaces one of them for a capture patches this module.

The handlers are registered on the router in app.api.cameras, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_capture_refusal_order.py
tests/unit/test_capture_client_id.py tests/unit/test_focal_length_warnings.py
tests/unit/test_capture_birth_and_retake.py

Version: 0.5.0
"""

from datetime import datetime
from fastapi import Depends, HTTPException, Path as PathParam, Query
from sqlalchemy.orm import Session
from app.models.record import Record, RecordImage
from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from app.api.deps import get_db_dependency
from app.core.project_names import display_project_name
from app.models.user import User
from app.core import reduced_preview
from app.core.record_status import change_record_status
from app.core import recapture_turn
from app.core import capture_requests
from app.api.cameras_access import allow_contributor, allow_read_only, logger
from app.api.cameras_devices import (
	_not_answering,
	_refuse_a_capture_while_a_lens_reads_af,
	_refuse_a_capture_while_camera_setup_is_needed,
	_refuse_a_capture_with_a_camera_to_adjust,
	_refuse_a_page_before_its_colour_card_shots,
	_setup_confirmed_at,
)
from app.api.cameras_capture_checks import (
	_lock_the_volume_for_an_insert,
	_refuse_a_capture_while_a_focal_length_notice_is_open,
	_refuse_a_dual_retake_of,
	_refuse_a_new_volume_out_of_turn,
	_refuse_a_project_name_outside_the_testing_space,
	_refuse_a_real_capture_below_the_storage_reserve,
	_refuse_a_retake_of_other_images,
	_refuse_a_single_retake_of,
	_refuse_a_testing_capture_below_the_reserve,
	_refuse_an_insert_after_a_record_elsewhere,
	_refuse_an_insert_that_retakes,
	_refuse_capture_without_volume_or_stem,
	_refuse_expected_images_without_a_record,
	_refuse_resolution_in_filename,
	_refuse_retake_out_of_the_operators_hands,
)
from app.api.cameras_capture_records import (
	_add_capture_settings,
	_added,
	_capture_configs,
	_capture_project_id,
	_capture_thumbnail,
	_clear_the_missing_side,
	_commit_capture,
	_first_camera_not_connected,
	_image_size_and_exif,
	_locked_retake_record,
	_new_dual_record_sequence,
	_next_record_sequence,
	_record_turn_events,
	_resolve_capture_target,
	_retaken,
	_take_filename_index,
	create_image_record,
)


# The most image ids a retake may name in expected_image_ids: a record holds
# one current image, or two for a pair; the bound only keeps the body small.
MAX_EXPECTED_IMAGE_IDS = 16


_VALID_ROTATIONS = (0, 90, 180, 270)


def _validate_rotate_deg(v: Optional[int]) -> Optional[int]:
	if v is not None and v not in _VALID_ROTATIONS:
		raise ValueError(f"rotate_deg must be one of {_VALID_ROTATIONS}")
	return v


# A UUID in its canonical 36-character form, in either case.
_CLIENT_CAPTURE_ID_PATTERN = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


def _validate_client_capture_id(v: Optional[str]) -> Optional[str]:
	"""None, or the id in lowercase: one id is one capture whatever case the client sends it in."""
	import re
	if v is None:
		return None
	if not re.fullmatch(_CLIENT_CAPTURE_ID_PATTERN, v):
		raise ValueError("client_capture_id must be a UUID in its canonical 36-character form")
	return v.lower()


class CaptureRequest(BaseModel):
	"""Request body for capture endpoint."""
	project_name: str
	camera_index: int = 0
	resolution: str = "medium"  # low, medium, high
	include_resolution_in_filename: bool = False  # true is refused with a 422: the contract fixes the name
	# Clockwise rotation applied post-capture: 0, 90, 180, 270, or None.
	# None (the default) leaves the body's effective orientation from
	# default_camera_config_from_registry in place; an explicit value,
	# including 0, overrides it (NEH-71).
	rotate_deg: Optional[int] = None
	record_id: Optional[int] = None  # Link to existing record, or create new if None
	record_title: Optional[str] = None  # Used if creating new record
	volume_id: Optional[int] = None  # Volume to link the record to
	# The client's id for this capture (app.core.capture_requests): a request
	# repeating it is answered from the saved capture. None captures as always.
	client_capture_id: Optional[str] = None
	# With record_id: the ids of the record's current images the retake
	# replaces; refused with 409 record_changed when they are not (NEH-388).
	expected_image_ids: Optional[List[int]] = Field(default=None, max_length=MAX_EXPECTED_IMAGE_IDS)
	# True takes the capture while a lens reads AF, for this request only
	# (the screen's "Capture anyway"); false is refused 409 lens_on_af (NEH-335).
	allow_lens_af: bool = False
	# True takes the capture into a real volume while a camera's recorded
	# alignment is in the band "adjust", for this request only: an
	# administrator's "Capture anyway". Anyone else sending it is refused 403
	# alignment_override_admin_only (NEH-462).
	allow_misaligned_camera: bool = False

	@field_validator("rotate_deg")
	@classmethod
	def _check_rotate_deg(cls, v: Optional[int]) -> Optional[int]:
		return _validate_rotate_deg(v)

	@field_validator("client_capture_id")
	@classmethod
	def _check_client_capture_id(cls, v: Optional[str]) -> Optional[str]:
		return _validate_client_capture_id(v)


class DualCaptureRequest(BaseModel):
	"""Request body for dual capture endpoint."""
	project_name: str
	resolution: str = "medium"
	include_resolution_in_filename: bool = False  # true is refused with a 422: the contract fixes the name
	stagger_ms: int = 20
	# Clockwise rotation per camera: 0, 90, 180, 270, or None. None leaves the
	# body's effective orientation in place; an explicit value, including 0,
	# overrides it (NEH-71 - see CaptureRequest.rotate_deg).
	rotate_deg_cam0: Optional[int] = None
	rotate_deg_cam1: Optional[int] = None
	record_id: Optional[int] = None  # Link to existing record, or create new if None
	record_title: Optional[str] = None  # Used if creating new record
	sequence: Optional[int] = None  # Page number/order
	left_camera_index: int = 0  # Which camera index maps to the left page (0 or 1)
	volume_id: Optional[int] = None  # Volume to link the record to
	# Insert the new record right after this record of the volume, moving
	# every later record's sequence up one, instead of after the highest
	# (contract 1.9 §10.2). Not with record_id. Sent as afterRecordId.
	after_record_id: Optional[int] = Field(default=None, alias="afterRecordId")
	# As CaptureRequest.client_capture_id.
	client_capture_id: Optional[str] = None
	# With record_id: the ids of the record's current images the retake
	# replaces; refused with 409 record_changed when they are not (NEH-388).
	expected_image_ids: Optional[List[int]] = Field(default=None, max_length=MAX_EXPECTED_IMAGE_IDS)
	# As CaptureRequest.allow_lens_af, for both cameras.
	allow_lens_af: bool = False
	# As CaptureRequest.allow_misaligned_camera, for both cameras.
	allow_misaligned_camera: bool = False

	model_config = ConfigDict(populate_by_name=True)

	@field_validator("rotate_deg_cam0", "rotate_deg_cam1")
	@classmethod
	def _check_rotate_deg(cls, v: Optional[int]) -> Optional[int]:
		return _validate_rotate_deg(v)

	@field_validator("client_capture_id")
	@classmethod
	def _check_client_capture_id(cls, v: Optional[str]) -> Optional[str]:
		return _validate_client_capture_id(v)


class CaptureResponse(BaseModel):
	"""Response from capture endpoints."""
	success: bool
	file_path: Optional[str] = None
	file_paths: Optional[List[str]] = None
	record_id: Optional[int] = None
	image_ids: Optional[List[int]] = None
	timing: Optional[dict] = None
	error: Optional[str] = None
	# The code of a failure the interface names in its own words, beside
	# `error`: focus_lens_not_set when Captua could not set a camera's lens
	# (LensNotSetError, NEH-500), capture_format_not_set or
	# capture_format_body_unknown when it could not set a camera's stored
	# format (CaptureFormatNotSetError, NEH-475), with that camera's index.
	# Null otherwise.
	code: Optional[str] = None
	camera_index: Optional[int] = None
	# True when the answer is a capture saved earlier under the request's
	# client_capture_id, not a new picture (app.core.capture_requests).
	replayed: Optional[bool] = None


def _flag_lens_warnings(db: Session, record: Record, images: dict) -> None:
	"""Write the record's focal length, sharpness and page edge warnings, and raise a notice when one is new.

	The checks are app.core.focal_length, app.core.sharpness and
	app.core.page_edges; their warnings share the record's flag and its notice. The capture is never
	failed by them: a check that fails is logged and adds no warning.
	"""
	from app.core import focal_length, page_edges, sharpness

	if record.volume_id is None:
		return
	try:
		db.flush()
	except Exception as exc:
		logger.warning(f"Checking the lenses of record {record.id} failed: {exc!r}")
		return
	since = _setup_confirmed_at()
	warnings, new = [], False
	for check in (focal_length.warnings_of, sharpness.warnings_of, page_edges.warnings_of):
		try:
			found, raised = check(db, record, images, since)
		except Exception as exc:
			logger.warning(f"{check.__module__} on record {record.id} failed: {exc!r}")
			continue
		warnings += found
		new = new or raised
	focal_length.write_flag(record, warnings, new)


def _refuse_a_capture_the_cameras_are_not_ready_for(db: Session, volume_id: Optional[int],
                                                    retake_record: Optional[Record], camera_indices: List[int],
                                                    allow_misaligned_camera: bool, allow_lens_af: bool,
                                                    user: User) -> None:
	"""The capture routes' refusals on the cameras and the volume's state, in this order.

	The cameras' pages not set or the camera list unreadable (409
	camera_setup_needed, or 503 camera_not_answering when a listed camera
	is not answering), the volume's colour card shots due (409
	colour_card_pending), an open focal length notice (409
	focal_length_notice_open), a camera whose recorded alignment needs
	adjusting (409 camera_alignment_adjust, or 403
	alignment_override_admin_only) and a lens on AF (409 lens_on_af). The
	first that refuses answers; the later ones are not run. The bodies are
	listed once, by the set-up refusal, and its rows name the cameras for
	the alignment refusal. Called after the volume and retake refusals,
	before the unit's turn is checked, any number taken or any shutter
	fired.
	"""
	raw_devices = _refuse_a_capture_while_camera_setup_is_needed()
	_refuse_a_page_before_its_colour_card_shots(db, volume_id, retake_record)
	_refuse_a_capture_while_a_focal_length_notice_is_open(db, volume_id, retake_record)
	_refuse_a_capture_with_a_camera_to_adjust(db, volume_id, retake_record, raw_devices,
	                                          camera_indices, allow_misaligned_camera, user)
	_refuse_a_capture_while_a_lens_reads_af(camera_indices, allow_lens_af)


@capture_requests.answered_first("single")
def trigger_capture(
	request: CaptureRequest,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""
	Trigger a single image capture on the specified camera.
	
	Creates or links to existing Record, then creates RecordImage with capture manifest linkage.

	A request with a client_capture_id is answered first from the capture
	saved under it, if there is one (capture_requests.answered_first).

	A camera whose init has not returned (CameraNotAnsweringError, NEH-418)
	is answered 503 with code camera_not_answering and the camera's index;
	any other failure of the capture, 200 with success false.
	"""
	# A missing retake record and a capture outside a stemmed volume are
	# refused before any camera is touched. The retaken record is loaded
	# here, locked, as every path that
	# moves a record's status or changes which of its images are current is:
	# the status read here is what the retake writes over and what its
	# history row names as the old status. Lock order, the same on every
	# path that takes both: the record's row here, then the volume's in
	# _refuse_capture_without_volume_or_stem.
	_refuse_resolution_in_filename(request.include_resolution_in_filename)
	_refuse_a_project_name_outside_the_testing_space(db, request.project_name, current_user)
	_refuse_a_testing_capture_below_the_reserve(db, current_user)
	_refuse_expected_images_without_a_record(request.expected_image_ids, request.record_id)
	retake_record = _locked_retake_record(db, request.record_id)
	_refuse_capture_without_volume_or_stem(db, request.volume_id, retake_record)
	_refuse_retake_out_of_the_operators_hands(retake_record)
	_refuse_a_retake_of_other_images(retake_record, request.expected_image_ids)
	_refuse_a_single_retake_of(retake_record)
	_refuse_a_capture_the_cameras_are_not_ready_for(db, request.volume_id, retake_record, [request.camera_index],
	                                                request.allow_misaligned_camera, request.allow_lens_af,
	                                                current_user)
	starts_volume = _refuse_a_new_volume_out_of_turn(db, request.volume_id, retake_record, current_user)
	retook_pending = retake_record is not None and recapture_turn.record_is_pending(retake_record)
	# Every module the capture uses is imported here, the helpers' included,
	# so a capture system that cannot be loaded is answered before any camera
	# is asked.
	try:
		from capture.service import single_capture_image, is_camera_connected, camera_model  # noqa: F401
		from capture.backends.errors import CameraNotAnsweringError, CaptureFormatNotSetError, LensNotSetError
		from capture.project_manager import projects_root
		from capture.camera import CameraConfig, IMG_SIZES, recorded_rotation  # noqa: F401
		from capture.project_manager import default_camera_config_from_registry  # noqa: F401
		from PIL import Image  # noqa: F401
		from PIL.ExifTags import TAGS  # noqa: F401
		from app.models.project import Project  # noqa: F401
		from app.models.record import ExifData  # noqa: F401
	except ImportError as e:
		return CaptureResponse(success=False, error=f"Capture system not available: {e}")
	
	if not is_camera_connected(request.camera_index):
		return CaptureResponse(
			success=False, 
			error=f"Camera {request.camera_index} is not connected"
		)
	
	try:
		# Get camera config from registry (with calibration if available)
		camera_config, = _capture_configs(db, [(request.camera_index, request.rotate_deg)],
		                                  request.resolution, request.volume_id)

		# Resolve the path from volume_id via the DB
		project_name, volume_name, stem = _resolve_capture_target(db, request.project_name, request.volume_id, current_user)

		# Read once: the number is checked against, and the image written
		# under, the same root.
		root = projects_root()
		# One capture event: its number, in the transaction that writes its image.
		filename_index = _take_filename_index(db, request.volume_id, stem, root)
		_refuse_a_real_capture_below_the_storage_reserve(db, current_user, root)

		output_path, capture_id, pair_id = single_capture_image(
			project_name=project_name,
			camera_config=camera_config,
			check_camera=False,  # Already checked
			include_resolution=request.include_resolution_in_filename,
			volume_name=volume_name,
			stem=stem,
			filename_index=filename_index,
			root=root
		)
		
		# Extract image dimensions and EXIF data
		from pathlib import Path
		file_path = Path(output_path)
		file_size = file_path.stat().st_size if file_path.exists() else 0
		resolution_width, resolution_height, exif_dict = _image_size_and_exif(file_path)
		
		effective_project_id = _capture_project_id(db, project_name, request.volume_id)

		# Get or create Record
		is_recapture = retake_record is not None
		if is_recapture:
			# Retake (NEH-208, NEH-260). A captured record can be retaken as well
			# as a rejected one, so an operator can redo a frame she can see is
			# bad instead of waiting for a reviewer to reject it and pick one of
			# six image faults. A record
			# in review or approved was refused at the top: approved is the only
			# state meaning something may already have left the appliance, so
			# the path is reviewer undoes, reviewer rejects, operator retakes.
			# The record can only be redone in the capture mode it was taken
			# with, also checked at the top, before the camera was touched.
			record = _retaken(retake_record)
		else:
			record = _added(db, Record(
				# A record's title is read by callers: the project's display name.
				title=request.record_title or f"{display_project_name(project_name)} - {file_path.stem}",
				description=f"Captured at {request.resolution} resolution",
				project_id=effective_project_id,
				volume_id=request.volume_id,
				sequence=_next_record_sequence(db, request.volume_id),
				created_by=current_user.username,
				capture_mode="single",
			))

		thumbnail_path = _capture_thumbnail(file_path)
		file_format = file_path.suffix.lower().lstrip(".")

		img = RecordImage(
			record_id=record.id,
			filename=file_path.name,
			file_path=str(output_path),
			thumbnail_path=thumbnail_path,
			file_size=file_size,
			format=file_format,
			resolution_width=resolution_width,
			resolution_height=resolution_height,
			capture_id=capture_id,
			pair_id=pair_id,
			role="single",
			uploaded_by=current_user.username,
			rotate_deg=recorded_rotation(camera_config),
		)
		
		db.add(img)
		db.flush()  # Get the ID
		_add_capture_settings(db, img, camera_config, exif_dict, file_path)
		_flag_lens_warnings(db, record, {"single": img})

		if is_recapture:
			# A rejected record returns to captured, as through the
			# prepare-for-retake transition, and reaches review again only
			# when an operator promotes its volume; a captured one stays.
			change_record_status(db, record, "captured", current_user.username)
		_record_turn_events(db, record, starts_volume, retook_pending, current_user)
		capture_requests.store(db, request, "single", current_user, record.id, [img.id])

		stored = _commit_capture(db, request, "single", current_user)
		if stored is not None:
			return CaptureResponse(**stored)
		db.refresh(record)
		db.refresh(img)
		# After the commit, on a background worker: the answer does not wait for it (app.core.reduced_preview).
		reduced_preview.submit([(img.id, img.file_path)])

		logger.info(f"Created record {record.id}, image {img.id}, capture_id={capture_id}")
		
		return CaptureResponse(
			success=True,
			file_path=str(output_path),
			record_id=record.id,
			image_ids=[img.id]
		)
	except HTTPException:
		raise
	except CameraNotAnsweringError as e:
		logger.warning(f"Capture failed: {e}")
		db.rollback()
		raise _not_answering(e)
	except (LensNotSetError, CaptureFormatNotSetError) as e:
		logger.warning(f"Capture failed: {e} ({e.reason})")
		db.rollback()
		return CaptureResponse(success=False, error=str(e), code=e.code, camera_index=e.camera_index)
	except Exception as e:
		logger.exception(f"Capture failed: {e}")
		# DB-only rollback: a file that already has a manifest entry is kept (recoverable via ?orphaned=true), never auto-unlinked
		db.rollback()
		return CaptureResponse(success=False, error=str(e))


@capture_requests.answered_first("dual")
def trigger_dual_capture(
	request: DualCaptureRequest,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""
	Trigger simultaneous capture on both cameras (index 0 and 1).
	
	Used for book scanning where left and right pages are captured together.
	Creates or links to existing Record, then creates two linked RecordImages.

	A client_capture_id is answered first as in trigger_capture, and a
	camera that is not answering is a 503 as there.
	"""
	# A missing retake record and a capture outside a stemmed volume are
	# refused before any camera is touched. The retaken record is loaded
	# here, locked, as every path that
	# moves a record's status or changes which of its images are current is:
	# the status read here is what the retake writes over and what its
	# history row names as the old status. Lock order, the same on every
	# path that takes both: the record's row here, then the volume's in
	# _refuse_capture_without_volume_or_stem.
	_refuse_resolution_in_filename(request.include_resolution_in_filename)
	_refuse_a_project_name_outside_the_testing_space(db, request.project_name, current_user)
	_refuse_a_testing_capture_below_the_reserve(db, current_user)
	_refuse_expected_images_without_a_record(request.expected_image_ids, request.record_id)
	_refuse_an_insert_that_retakes(request.after_record_id, request.record_id)
	retake_record = _locked_retake_record(db, request.record_id)
	_lock_the_volume_for_an_insert(db, request.after_record_id, request.volume_id)
	_refuse_capture_without_volume_or_stem(db, request.volume_id, retake_record)
	_refuse_an_insert_after_a_record_elsewhere(db, request.after_record_id, request.volume_id)
	_refuse_retake_out_of_the_operators_hands(retake_record)
	_refuse_a_retake_of_other_images(retake_record, request.expected_image_ids)
	_refuse_a_dual_retake_of(retake_record)
	_refuse_a_capture_the_cameras_are_not_ready_for(db, request.volume_id, retake_record, [0, 1],
	                                                request.allow_misaligned_camera, request.allow_lens_af,
	                                                current_user)
	starts_volume = _refuse_a_new_volume_out_of_turn(db, request.volume_id, retake_record, current_user)
	retook_pending = retake_record is not None and recapture_turn.record_is_pending(retake_record)
	# Imported here as in trigger_capture.
	try:
		from capture.service import dual_capture_image, is_camera_connected, camera_model  # noqa: F401
		from capture.backends.errors import CameraNotAnsweringError, CaptureFormatNotSetError, LensNotSetError
		from capture.project_manager import projects_root
		from capture.camera import CameraConfig, recorded_rotation  # noqa: F401
		from capture.project_manager import default_camera_config_from_registry  # noqa: F401
		from PIL import Image  # noqa: F401
		from PIL.ExifTags import TAGS  # noqa: F401
		from pathlib import Path  # noqa: F401
		from app.models.project import Project  # noqa: F401
		from app.models.record import ExifData  # noqa: F401
	except ImportError as e:
		return CaptureResponse(success=False, error=f"Capture system not available: {e}")
	
	idx = _first_camera_not_connected([0, 1])
	if idx is not None:
		return CaptureResponse(
			success=False,
			error=f"Camera {idx} is not connected"
		)
	
	try:
		# Get configs from registry with calibration
		cam0_config, cam1_config = _capture_configs(
			db, [(0, request.rotate_deg_cam0), (1, request.rotate_deg_cam1)],
			request.resolution, request.volume_id)

		# Resolve the path from volume_id via the DB
		project_name, volume_name, stem = _resolve_capture_target(db, request.project_name, request.volume_id, current_user)

		# Read once (see trigger_capture).
		root = projects_root()
		# One capture event for the pair: one number, which both images carry
		# and which is their pair id.
		filename_index = _take_filename_index(db, request.volume_id, stem, root)
		_refuse_a_real_capture_below_the_storage_reserve(db, current_user, root)

		# left_camera_index says which physical camera takes the left page;
		# the manifest and the rows record the same roles.
		role0 = "left" if request.left_camera_index == 0 else "right"
		role1 = "right" if request.left_camera_index == 0 else "left"

		path0, path1, capture_id, pair_id = dual_capture_image(
			project_name=project_name,
			cam1_config=cam0_config,
			cam2_config=cam1_config,
			check_camera=False,
			include_resolution=request.include_resolution_in_filename,
			stagger_ms=request.stagger_ms,
			volume_name=volume_name,
			stem=stem,
			filename_index=filename_index,
			root=root,
			roles=[role0, role1]
		)

		effective_project_id = _capture_project_id(db, project_name, request.volume_id)

		# Get or create Record
		is_recapture = retake_record is not None
		if is_recapture:
			# Retake, on the same terms as the single-capture endpoint above
			# (NEH-208, NEH-260). A dual pair can only
			# be redone as a pair, and can't turn a single-mode record into two
			# images; status and mode were checked before the camera was touched.
			record = _retaken(retake_record)
		else:
			record = _added(db, Record(
				title=request.record_title or f"{display_project_name(project_name)} - Dual capture",
				description=f"Dual camera capture at {request.resolution} resolution",
				project_id=effective_project_id,
				volume_id=request.volume_id,
				sequence=_new_dual_record_sequence(db, request.volume_id, request.after_record_id),
				created_by=current_user.username,
				capture_mode="dual",
			))

		img0 = create_image_record(db, record, str(path0), role0, cam0_config, capture_id, pair_id,
		                           request.sequence, current_user)
		img1 = create_image_record(db, record, str(path1), role1, cam1_config, capture_id, pair_id,
		                           request.sequence, current_user)
		_flag_lens_warnings(db, record, {role0: img0, role1: img1})

		if is_recapture:
			# As in trigger_capture: a rejected record returns to captured.
			change_record_status(db, record, "captured", current_user.username)
			_clear_the_missing_side(record)
		_record_turn_events(db, record, starts_volume, retook_pending, current_user)
		capture_requests.store(db, request, "dual", current_user, record.id, [img0.id, img1.id])

		stored = _commit_capture(db, request, "dual", current_user)
		if stored is not None:
			return CaptureResponse(**stored)
		db.refresh(record)
		# After the commit, on a background worker: the answer does not wait for it (app.core.reduced_preview).
		reduced_preview.submit([(img0.id, img0.file_path), (img1.id, img1.file_path)])
		
		logger.info(
			f"Created dual capture: record {record.id}, images [{img0.id}, {img1.id}], "
			f"capture_id={capture_id}, pair_id={pair_id}"
		)
		
		return CaptureResponse(
			success=True,
			file_paths=[str(path0), str(path1)],
			record_id=record.id,
			image_ids=[img0.id, img1.id]
		)
	except HTTPException:
		raise
	except CameraNotAnsweringError as e:
		logger.warning(f"Dual capture failed: {e}")
		db.rollback()
		raise _not_answering(e)
	except (LensNotSetError, CaptureFormatNotSetError) as e:
		logger.warning(f"Dual capture failed: {e} ({e.reason})")
		db.rollback()
		return CaptureResponse(success=False, error=str(e), code=e.code, camera_index=e.camera_index)
	except Exception as e:
		logger.exception(f"Dual capture failed: {e}")
		# DB-only rollback: a file that already has a manifest entry is kept (recoverable via ?orphaned=true), never auto-unlinked
		db.rollback()
		return CaptureResponse(success=False, error=str(e))


class FocalLengthWarning(BaseModel):
	"""One warning of the notice, with roles naming pages: a focal length (app.core.focal_length), a sharpness (app.core.sharpness) or a page at the edge of its photo (app.core.page_edges).

	kind "pair": `left` and `right`, the two images' focal lengths in
	millimetres. kind "volume": `role`, the camera's page ("left", "right"
	or "single"), `start`, its focal length at the start of the volume, and
	`now`. kind "sharpness": `role`, `score`, the picture's sharpness, and
	`baseline`, the median of the camera's earlier pictures in the volume.
	kind "page_edge": `role`, and `edges`, the edges of the photo the page
	reaches: "top", "bottom", "outer" or, for "single", "sides".
	"""
	kind: Literal["pair", "volume", "sharpness", "page_edge"]
	left: Optional[float] = None
	right: Optional[float] = None
	role: Optional[str] = None
	start: Optional[float] = None
	now: Optional[float] = None
	score: Optional[float] = None
	baseline: Optional[float] = None
	edges: Optional[List[str]] = None


class FocalLengthNotice(BaseModel):
	"""A volume's open focal length notice: the record whose capture raised it, and its warnings."""
	record_id: int
	sequence: Optional[int] = None
	warnings: List[FocalLengthWarning]
	raised_at: datetime


class FocalLengthNoticeResponse(BaseModel):
	notice: Optional[FocalLengthNotice] = None


class FocalLengthDismissRequest(BaseModel):
	volume_id: StrictInt


class FocalLengthDismissResponse(BaseModel):
	dismissed: int


def get_focal_length_notice(
	volume_id: int = Query(...),
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency),
):
	"""The volume's open focal length notice, or none (app.core.focal_length).

	While one is open, the volume's page captures are refused with 409
	focal_length_notice_open. The capture screen reads it after each
	capture, on arrival and after that refusal.
	"""
	from app.core import focal_length

	return FocalLengthNoticeResponse(notice=focal_length.open_notice(db, volume_id))


def dismiss_focal_length_notice(
	request: FocalLengthDismissRequest,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency),
):
	"""Dismiss the volume's open focal length notices, as the operator who may capture (app.core.focal_length).

	The records keep their warnings: the flag stays, and only the hold on
	the next capture ends. Dismissing with none open dismisses nothing.
	"""
	from app.core import focal_length

	dismissed = focal_length.dismiss(db, request.volume_id, current_user.username)
	db.commit()
	return FocalLengthDismissResponse(dismissed=dismissed)


def get_capture_request(
	client_capture_id: str = PathParam(..., pattern="^" + _CLIENT_CAPTURE_ID_PATTERN + "$"),
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency),
):
	"""The state of a client_capture_id in the caller's space.

	200 with the capture saved under it, as a repeated request is answered,
	and `in_progress` false; 200 `{"in_progress": true}` while a request
	with it is running; 410 `capture_no_longer_stored` when a capture was
	saved under it and its record or an image has been deleted since; 404
	when no capture was saved under it in the caller's space, after which
	the id is closed (app.core.capture_requests). A malformed id is a 422.
	"""
	from app.core.testing_space import not_found_detail

	state = capture_requests.lookup(db, client_capture_id.lower(), capture_requests.space_of(current_user))
	if state is None:
		raise HTTPException(status_code=404, detail=not_found_detail())
	if state["in_progress"]:
		return state
	return {**CaptureResponse(**{k: v for k, v in state.items() if k != "in_progress"}).model_dump(),
			"in_progress": False}
