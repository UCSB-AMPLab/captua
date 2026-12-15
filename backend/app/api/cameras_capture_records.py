"""What a capture to a volume writes: its target, numbers, camera configuration and image rows.

Used by the capture routes (app.api.cameras_capture): the capture's
project and directory, the record's sequence and its turn events, the file
name's index, the capture format a camera is given (also read by
app.api.projects and app.core.colour_card), the image's size and EXIF, the
CameraSettings and ExifData rows, the thumbnail, the image rows of a pair
(`create_image_record`), the commit, and the retake's locked record.

Tests: python -m pytest tests/unit/test_exif_exposure.py
tests/unit/test_gphoto2_stored_format.py
tests/unit/test_testing_space_capture_format.py
tests/unit/test_workflow_row_locking.py

Version: 0.5.0
"""

from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app.models.record import Record, RecordImage
from typing import List, Optional

from app.models.camera import CameraSettings
from app.models.user import User
from app.models.project import Project
from app.models.volume import Volume
from app.core.thumbnail import generate_thumbnail
from app.core.capture_naming import CaptureNameRefused, take_filename_index
from app.core.paths import is_raw_suffix, preview_sidecar_of
from app.core.storage_ops import resolve_project_name
from app.core.record_sequence import insert_after, next_sequences
from app.core import recapture_turn
from app.core import capture_requests
from app.core.unit_exposure import camera_settings_columns, exif_exposure_columns
from app.api.cameras_access import logger
from app.api.cameras_capture_checks import _stored_capture_project_name


def _next_record_sequence(db: Session, volume_id: int) -> int:
	"""The sequence a new capture's record takes: the one after the highest in its volume, from 1.

	Assigned at capture time so export order never depends on the wall clock,
	which is unreliable on a Pi without an RTC after a power cut. The maximum
	is read under the volume's row lock (next_sequences), which the capture
	already holds from _refuse_capture_without_volume_or_stem and keeps until
	it commits, so two captures, or a capture and a renumber, cannot hand out
	the same value. A retake keeps its record's sequence and does not call
	this.
	"""
	return next_sequences(db, volume_id, 1)[0]


def _record_turn_events(db: Session, record: Record, starts_volume: bool, retook_pending: bool, user: User) -> None:
	"""Add the turn's events to the capture's transaction, just before it commits.

	new_volume_started for a capture that created its volume's first record
	(the turn lock is already held, from _refuse_a_new_volume_out_of_turn);
	recapture_volume_completed for a retake of a pending record that leaves
	its volume with none pending (app.core.recapture_turn), so once for each
	time the volume reaches zero, and never for a status change alone. A retake takes the turn lock here, last of
	its locks, so its event and a new volume's start are written in turn.

	A full rescan not yet promoted writes no recapture_volume_completed: its
	retakes are part of its capture, and its first promotion is what opens
	a turn. Once it carries rescan_volume_completed, its retakes complete it
	as any volume's do.

	A capture into a testing volume writes no event and takes no turn lock:
	the turn is real work's alone (app.core.recapture_turn).
	"""
	if not (starts_volume or retook_pending):
		return
	volume = db.get(Volume, record.volume_id)
	if volume is None or volume.testing:
		return
	if starts_volume:
		recapture_turn.record_event(db, recapture_turn.STARTED_ACTION, volume, user.username)
		return
	recapture_turn.lock_turn(db)
	db.flush()  # the retaken record's new status and images, before the count
	if recapture_turn.volume_pending(db, record.volume_id) == 0 and not (
			recapture_turn.volume_is_full_rescan(volume)
			and not recapture_turn.has_event(db, recapture_turn.RESCAN_COMPLETED_ACTION, volume.id)):
		recapture_turn.record_event(db, recapture_turn.COMPLETED_ACTION, volume, user.username)


def _resolve_capture_target(db: Session, project_name: str, volume_id: Optional[int],
                            user: Optional[User] = None) -> tuple[str, Optional[str], Optional[str]]:
	"""Authoritative (project_name, volume_name, stem) for the on-disk capture path.

	A volume with a file name stem captures into `<stem>/captures/`; one
	without captures into its name-based directory under its project
	(image_output_dir). Both are returned, with the stem None for a volume
	without one; a project-level capture has neither. The project name is
	the stored one; `project_name` is read as `user` sends it
	(_stored_capture_project_name).
	"""
	if volume_id:
		col = db.query(Volume).filter(Volume.id == volume_id).first()
		if not col:
			raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
		resolved = resolve_project_name(db, col)
		if not resolved:
			raise HTTPException(status_code=422, detail=f"Volume {volume_id} is not attached to a project")
		return resolved, col.name, col.filename_stem
	project = db.query(Project).filter(Project.name == _stored_capture_project_name(project_name, user)).first()
	if not project:
		raise HTTPException(status_code=422, detail="project_name does not match a known project")
	return project.name, None, None


def _take_filename_index(db: Session, volume_id: int, stem: str, root) -> str:
	"""The event's `<stem>-img_<nnnn>` (app.core.capture_naming.take_filename_index), or a 409.

	Called once per capture event, after the refusals and before the
	camera is touched. The volume's row is already locked by
	_refuse_capture_without_volume_or_stem, so the counter's raise takes no
	new lock. A refused name (past the 9999 limit, or too many
	numbers already on disk) is rolled back before the 409, so it consumes
	no number; the rollback also releases the record and volume locks,
	which the refused capture no longer needs.
	"""
	from capture.project_manager import image_output_dir

	try:
		return take_filename_index(db, volume_id, stem, image_output_dir("", None, stem, root))
	except CaptureNameRefused as refused:
		db.rollback()
		raise HTTPException(status_code=409, detail=refused.detail)


def _put_stored_image_format(config_dict: dict, camera_index: int) -> None:
	"""Put the capture format the backend stores for this camera into config_dict.

	On CHDK the format is stored per body by the settings route and is a
	choice per capture, so a record capture carries it in its CameraConfig.
	A backend that resolves the stored format itself, under its own camera
	lock and for the body its session holds (resolves_capture_format: the
	gphoto2 DSLR), gets nothing here, so a configuration built before a
	rescan or a settings change cannot carry another body's format or an
	older choice. A body with nothing stored, or with no identity of its
	own, leaves config_dict as it is. Test captures, the focus check and
	the live preview build their own configuration and do not call this. On
	CHDK they capture JPEG. On a DSLR a test capture and the focus check go
	through GPhoto2Backend.capture_image like any capture, so the body's
	stored format is applied to them and the file they produce is checked
	against it; the live preview takes no configuration and sets no format.

	The backend is read as it stands, never constructed, as
	capture.service.camera_model reads it: the format is stored on the
	backend instance, so a backend not yet built holds none.
	"""
	import capture.service as capture_service
	backend = capture_service._backend
	if getattr(type(backend), "resolves_capture_format", False) is True:
		return
	stored = getattr(backend, "capture_image_format", None)
	image_format = stored(camera_index) if callable(stored) else None
	if isinstance(image_format, str):
		config_dict["image_format"] = image_format


def offered_capture_formats() -> Optional[List[str]]:
	"""The capture formats the unit's cameras offer, as GET /cameras/capabilities reports them; None when unreadable.

	Read from the active backend's capabilities (`image_formats`), the list
	the capabilities route returns. An empty list is a backend that offers
	no choice. None when the backend or its capabilities cannot be read.
	"""
	try:
		from capture.service import get_backend
		formats = get_backend().get_capabilities().get("image_formats")
	except Exception as exc:
		logger.warning(f"The camera capabilities could not be read for the capture formats: {exc}")
		return None
	return list(formats or [])


def _testing_capture_format(db: Session, volume_id: Optional[int]) -> Optional[str]:
	"""The capture format of a capture into this volume when it is testing work, else None.

	A testing volume's format is its project's, the project found through
	the volume (app.core.storage_ops.resolve_project, through its parents
	for a sub-volume). A testing project whose format cannot be read, or a
	project that cannot be found, gives JPEG.
	"""
	from app.core import storage_ops
	from app.models.project import DEFAULT_TESTING_CAPTURE_FORMAT
	from capture.backends.base import normalise_image_format

	if not volume_id:
		return None
	volume = db.get(Volume, volume_id)
	if volume is None or not volume.testing:
		return None
	project = storage_ops.resolve_project(db, volume)
	image_format = normalise_image_format(project.capture_format) if project is not None else None
	return image_format or DEFAULT_TESTING_CAPTURE_FORMAT


def _put_capture_format(db: Session, config_dict: dict, camera_index: int, volume_id: Optional[int]) -> None:
	"""Put the format a record capture takes into config_dict.

	The order of precedence: for a capture into a testing volume, its
	project's capture format (_testing_capture_format), put as the
	capture's explicit format on every backend; otherwise the format the
	backend stores for the body, where the route puts one
	(_put_stored_image_format); otherwise nothing, and the backend decides
	(on a gphoto2 DSLR, the format stored for the body its session holds).
	A testing capture's format is the capture's alone: nothing is stored
	for the body. On a gphoto2 DSLR it is written to the camera only when
	the session holds a stored format for the body; the next capture without
	an explicit format then sets the stored format again, since a format is
	written whenever it differs from the one the session last set, and the
	produced-file check compares the file with the explicit format. When the
	session holds none, the explicit format is not written and the capture
	is taken in the format the camera holds, unchecked
	(GPhoto2Backend.capture_image).
	"""
	testing_format = _testing_capture_format(db, volume_id)
	if testing_format is not None:
		config_dict["image_format"] = testing_format
		return
	_put_stored_image_format(config_dict, camera_index)


# A binary EXIF value longer than this is recorded by its length, not its
# content, so that a Canon CR2's MakerNote and XMLPacket stay out of the
# text of raw_exif while the tags are still listed in it.
# Short binary values, such as ExifVersion, are recorded as they are.
EXIF_BINARY_MAX_BYTES = 64


def _exif_text(value) -> str:
	"""An EXIF value as raw_exif records it: its text, or `<binary, N bytes>` for a binary value longer than EXIF_BINARY_MAX_BYTES."""
	if isinstance(value, (bytes, bytearray)) and len(value) > EXIF_BINARY_MAX_BYTES:
		return f"<binary, {len(value)} bytes>"
	return str(value)


def _image_size_and_exif(master):
	"""The size and EXIF to record for a captured master: (width, height, exif_dict).

	Read with PIL from the master itself, except for a `.dng`, which is read
	from its `_preview.jpg` (preview_sidecar_of). PIL opens a DNG as a TIFF
	and reports its first directory, which in a CHDK DNG is the 128x96
	thumbnail; the preview is the camera's JPEG of the same exposure, with
	its full size and EXIF. A `.cr2` is read from the master: PIL reports a
	CR2's real size, while its preview is extracted from the CR2 and may
	carry no EXIF. PIL opens a CR2 as a TIFF, which has no _getexif, so its
	EXIF is read with getexif(): the tags of its first directory and of its
	Exif sub-IFD, merged as _getexif merges them for a JPEG. Each value is
	recorded as text by _exif_text, a long binary value by its length. When the file
	cannot be read, a DNG's preview included, nothing is recorded:
	(None, None, {}).
	"""
	from pathlib import Path
	from PIL import Image
	from PIL.ExifTags import IFD, TAGS

	master = Path(master)
	source = preview_sidecar_of(master) if master.suffix.lower() == ".dng" else master
	exif_dict = {}
	try:
		with Image.open(source) as img:
			width, height = img.size
			try:
				if hasattr(img, "_getexif"):
					exif_data = img._getexif()
				else:
					exif = img.getexif()
					exif_data = {**exif, **exif.get_ifd(IFD.Exif)}
				if exif_data:
					for tag_id, value in exif_data.items():
						exif_dict[TAGS.get(tag_id, tag_id)] = _exif_text(value)
			except Exception:
				pass  # No EXIF data or error reading
	except Exception as e:
		logger.warning(f"Could not extract image metadata for {master.name} from {source.name}: {e}")
		return None, None, {}
	return width, height, exif_dict


def _store_focal_length(cs, exif_row, master) -> None:
	"""Put the master's EXIF focal length on its CameraSettings, and on its ExifData row when it has one."""
	from app.core.focal_length import read_focal_length

	focal = read_focal_length(master)
	cs.focal_length = focal
	if exif_row is not None and focal is not None:
		exif_row.focal_length = f"{focal:g}"


def _store_sharpness(img: RecordImage, master) -> None:
	"""Put the picture's sharpness score on its image (app.core.sharpness); None, logged, when it cannot be measured."""
	from app.core import sharpness

	try:
		img.sharpness = sharpness.score_image(master)
	except Exception as exc:
		logger.warning(f"Scoring the sharpness of image {img.id} failed: {exc!r}")
		img.sharpness = None


def _capture_configs(db: Session, cameras: list, resolution, volume_id: Optional[int]) -> list:
	"""The CameraConfig of each (camera_index, rotate_deg) in *cameras*, in their order, for a capture into volume_id.

	Each starts from the registry's configuration for its camera, with its
	calibration (default_camera_config_from_registry), every camera's read
	before any is changed. NEH-71: an explicit rotate_deg, including 0, is
	applied as given. Omitted (None), the body's effective orientation
	applies: on a backend that identifies bodies at capture, that of the
	body that takes the picture, read under the camera lock
	(rotation_from_body, NEH-404); on any other, the one the registry
	resolved. The capture format is then put on each (_put_capture_format),
	and each is marked stored_format_required: a page is taken only in the
	format stored for its body (NEH-475).
	"""
	from capture.camera import CameraConfig
	from capture.project_manager import default_camera_config_from_registry

	config_dicts = [default_camera_config_from_registry(index, resolution)[0] for index, _ in cameras]
	for config_dict, (_, rotate_deg) in zip(config_dicts, cameras):
		if rotate_deg is not None:
			config_dict["rotate_deg"] = rotate_deg
	for config_dict, (index, _) in zip(config_dicts, cameras):
		_put_capture_format(db, config_dict, index, volume_id)
	configs = [CameraConfig(**config_dict) for config_dict in config_dicts]
	for config, (_, rotate_deg) in zip(configs, cameras):
		config.rotation_from_body = rotate_deg is None
		config.stored_format_required = True
	return configs


def _capture_project_id(db: Session, project_name: str, volume_id: Optional[int]) -> Optional[int]:
	"""The project_id a new capture's record takes: its project's, by the resolved name, or none in a volume.

	The resolved project name is the one the files were written under, so
	the record matches the on-disk tree. A record has a project_id or a
	volume_id, not both (a database constraint): in a volume the
	project is implicit through it. The project is read in both cases.
	"""
	project = db.query(Project).filter(Project.name == project_name).first()
	project_id = project.id if project else None
	return None if volume_id else project_id


def _retaken(record: Record) -> Record:
	"""The record a capture retakes, loaded and locked before the camera was touched, with its current images superseded."""
	from app.api.records_status import _supersede_current_images
	_supersede_current_images(record)
	return record


def _added(db: Session, record: Record) -> Record:
	"""A new capture's record, added and flushed so it has its id."""
	db.add(record)
	db.flush()
	return record


def _new_dual_record_sequence(db: Session, volume_id: int, after_record_id: Optional[int]) -> int:
	"""A new dual record's sequence: after a given record (contract 1.9 §10.2), under the locks taken first; otherwise after the highest."""
	if after_record_id is not None:
		return insert_after(db, volume_id, after_record_id, 1)[0]
	return _next_record_sequence(db, volume_id)


def _capture_thumbnail(file_path) -> Optional[str]:
	"""The thumbnail of a captured master, in the thumbnails directory beside its images; None, logged, when it cannot be made.

	For a RAW master, the _preview.jpg sidecar the backend extracted is
	used when it exists.
	"""
	try:
		thumbnails_dir = file_path.parent.parent / "thumbnails"
		thumb_source = file_path
		if is_raw_suffix(file_path):
			preview = preview_sidecar_of(file_path)
			if preview.exists():
				thumb_source = preview
		return generate_thumbnail(thumb_source, thumbnails_dir)
	except Exception as e:
		logger.warning(f"Failed to generate thumbnail for {file_path.name}: {e}")
		return None


def _add_capture_settings(db: Session, img: RecordImage, camera_config, exif_dict: dict, file_path) -> None:
	"""Add a captured image's CameraSettings, and its ExifData when the master has EXIF, with the focal length on both.

	The picture's sharpness score is put on the image (app.core.sharpness).

	The camera model is read from the backend's cached state for the camera
	that took the image; None when it holds none (NEH-329), and it never
	fails the capture. The exposure is the unit's the capture was taken
	with (NEH-346), or the one the camera held at the shutter; a shutter
	speed or aperture that leaves null is taken from the master's EXIF
	(exif_dict), where a camera that chose it itself records it (NEH-503).
	A setting Captua could not read stays named in the capture's
	exposure_unread, which this row does not hold.
	"""
	from capture.service import camera_model
	from app.models.record import ExifData

	columns = camera_settings_columns(camera_config)
	for key, value in exif_exposure_columns(exif_dict).items():
		if columns[key] is None:
			columns[key] = value
	cs = CameraSettings(
		record_image_id=img.id,
		camera_model=camera_model(camera_config.camera_index),
		focal_length=None,
		**columns,
	)
	db.add(cs)
	ex = None
	if exif_dict:
		ex = ExifData(
			record_image_id=img.id,
			raw_exif=str(exif_dict),
		)
		db.add(ex)
	_store_focal_length(cs, ex, file_path)
	_store_sharpness(img, file_path)


def create_image_record(db: Session, record: Record, file_path_str: str, role: str, camera_config,
                        capture_id, pair_id, sequence: Optional[int], user: User) -> RecordImage:
	"""Add one image of a dual capture to its record, with its thumbnail, camera settings and EXIF.

	Both images of the pair share the capture event's capture_id and
	pair_id. camera_config is the configuration of the camera that took
	this image, whichever page it is.
	"""
	from pathlib import Path
	from capture.camera import recorded_rotation

	file_path = Path(file_path_str)
	file_size = file_path.stat().st_size if file_path.exists() else 0
	resolution_width, resolution_height, exif_dict = _image_size_and_exif(file_path)
	thumbnail_path = _capture_thumbnail(file_path)
	file_format = file_path.suffix.lower().lstrip(".")

	img = RecordImage(
		record_id=record.id,
		filename=file_path.name,
		file_path=str(file_path_str),
		thumbnail_path=thumbnail_path,
		file_size=file_size,
		format=file_format,
		resolution_width=resolution_width,
		resolution_height=resolution_height,
		capture_id=capture_id,
		pair_id=pair_id,
		sequence=sequence,
		role=role,
		uploaded_by=user.username,
		rotate_deg=recorded_rotation(camera_config),
	)
	db.add(img)
	db.flush()
	_add_capture_settings(db, img, camera_config, exif_dict, file_path)
	return img


def _first_camera_not_connected(camera_indices: List[int]) -> Optional[int]:
	"""The first of *camera_indices* that is not connected, asked in their order and no further; None when all are."""
	from capture.service import is_camera_connected
	return next((idx for idx in camera_indices if not is_camera_connected(idx)), None)


def _clear_the_missing_side(record: Record) -> None:
	"""Make a retaken missing record an ordinary dual record.

	A missing record (contract 1.9 §10: a page or a whole opening never
	captured, a placeholder included) has both pages now: any lone image is
	superseded, it keeps its sequence, and it is an ordinary dual record,
	sent with its volume's next handover. What it was expected to hold and
	its closing go with its missing side; the Fisqua request it came from
	stays, so the manifest still names it (app.core.capture_manifest).
	"""
	record.missing_side = None
	record.missing_expected = None
	record.missing_note = None
	record.closed_reason = None
	record.closed_note = None


def _commit_capture(db: Session, request, kind: str, user: User) -> Optional[dict]:
	"""Commit a capture; None when it committed.

	The unique constraint on (client_capture_id, space) is the backstop for
	a row committed by something the in-process claim does not see. When the
	commit fails on it, the capture is rolled back (its files and manifest
	line stay, as for any failed capture) and the request is answered from
	the row that holds the id, or refused 409 when that row is not the
	request's (app.core.capture_requests.answer_again). Any other IntegrityError
	is raised to the handler, as before.
	"""
	try:
		db.commit()
		return None
	except IntegrityError:
		db.rollback()
		stored = capture_requests.answer_again(db, request, kind, user)
		if stored is None:
			raise
		logger.warning(f"client_capture_id {request.client_capture_id} was saved by another request; answering its capture")
		return stored


def _locked_retake_record(db: Session, record_id: Optional[int]):
	"""The record a capture retakes, loaded with its row locked; None for a capture of a new record.

	A record_id that names no record is refused 404.
	"""
	if not record_id:
		return None
	from app.api.records_status import _locked_record
	retake_record = _locked_record(db, record_id)
	if not retake_record:
		raise HTTPException(status_code=404, detail=f"Record {record_id} not found")
	return retake_record
