"""The /records routes for a record's images: the upload, and listing, reading, changing and deleting images.

POST /{rec_id}/images (the streamed upload, capped at MAX_UPLOAD_BYTES as
bytes arrive), GET /{rec_id}/images, GET /images/{img_id},
PATCH /images/{img_id} and DELETE /images/{img_id}.

The handlers are registered on the router in app.api.records, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_upload_refusals.py tests/unit/test_refusals_left_to_the_session.py
tests/unit/test_capture_requires_stem.py tests/unit/test_upload_in_manifest.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException, Query, UploadFile, File
from typing import Optional
from sqlalchemy.orm import Session
from pathlib import Path
import uuid

from app.api.deps import get_db_dependency

from app.models.record import Record, RecordImage
from app.models.user import User
from app.schemas.record import RecordImageRead, RecordImageUpdate
from app.core.config import settings
from app.core.record_status import change_record_status
from app.core.capture_naming import CaptureNameRefused, take_filename_index
from app.core.volume_stem import STEM_REQUIRED_DETAIL, VOLUME_REQUIRED_DETAIL, volume_lacks_stem
from app.core.thumbnail import generate_thumbnail, delete_thumbnail
from app.core.export_jobs import export_jobs
from app.api.records_access import allow_contributor, allow_read_only, logger
from app.api.records_unlink import (
	_delete_response, _derived_files_to_unlink, _image_files_to_unlink, _unlink_after_commit,
)
from app.api.records_status import _locked_record, _volume_of
from app.api.records_crud import LOCKED_STATUSES, _locked_detail


# Streamed uploads are copied in 1 MiB chunks so the size cap is enforced as bytes arrive, even when Content-Length is missing or wrong (e.g. chunked encoding).
_UPLOAD_CHUNK = 1024 * 1024


class _UploadTooLarge(Exception):
	"""Raised when a streamed upload exceeds the configured size cap."""


def _save_upload_capped(src, dst_path: Path, max_bytes: int) -> int:
	"""Copy src to dst_path, aborting if more than max_bytes are read. Returns the number of bytes written. Callers unlink dst_path on failure."""
	total = 0
	with open(dst_path, "wb") as buffer:
		while True:
			chunk = src.read(_UPLOAD_CHUNK)
			if not chunk:
				break
			total += len(chunk)
			if total > max_bytes:
				raise _UploadTooLarge()
			buffer.write(chunk)
	return total


# ==============================================================================
# RecordImage endpoints (individual captures/images)
# ==============================================================================

# The suffix an upload is stored under: the client's, lowercased, when it is
# one of these, otherwise the usual one for the declared content type.
_UPLOAD_SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}


_UPLOAD_DEFAULT_SUFFIX = {"image/jpeg": ".jpg", "image/png": ".png", "image/tiff": ".tif", "image/webp": ".webp"}


def _upload_suffix(file: UploadFile) -> str:
	suffix = Path(file.filename).suffix.lower() if file.filename else ""
	if suffix in _UPLOAD_SUFFIXES:
		return suffix
	return _UPLOAD_DEFAULT_SUFFIX.get(file.content_type, ".jpg")


def _refuse_an_image_for_an_excluded_record(rec: Record) -> None:
	"""409 for an image added to an excluded record, for every role, before anything is written.

	An excluded record (a Fisqua decision, contract 1.6) takes no image, as
	it takes no capture (app.api.cameras): the image would stay out of the
	export, and every later decision on the record would be skipped as
	images_changed.
	"""
	if rec.status == "excluded":
		raise HTTPException(
			status_code=409,
			detail=("Cannot add an image to a record with status 'excluded': "
			        "Fisqua excluded it from the volume."),
		)


def _refuse_an_upload_by_type(file: UploadFile) -> None:
	"""400 for an upload whose declared content type is not one of the image types taken."""
	allowed_types = {"image/jpeg", "image/png", "image/tiff", "image/webp"}
	if file.content_type not in allowed_types:
		raise HTTPException(
			status_code=400,
			detail=f"Invalid file type. Allowed: {', '.join(allowed_types)}"
		)


def _refuse_an_upload_by_declared_size(file: UploadFile, max_bytes: int) -> None:
	"""413 before anything is written when the declared size already exceeds the cap."""
	declared_size = getattr(file, "size", None)
	if declared_size is not None and declared_size > max_bytes:
		raise HTTPException(status_code=413, detail=f"File too large. Maximum size is {max_bytes} bytes")


def _take_upload_index(db: Session, volume_id: int, stem: str, uploads_dir: Path) -> str:
	"""The next number of the volume, for an upload, as a capture takes it; 409, rolled back, when it is refused."""
	try:
		return take_filename_index(db, volume_id, stem, uploads_dir)
	except CaptureNameRefused as refused:
		db.rollback()
		raise HTTPException(status_code=409, detail=refused.detail)


def _save_upload(file: UploadFile, file_path: Path, max_bytes: int) -> int:
	"""Write the upload to *file_path* and return its size; the partial file is unlinked on any failure.

	The cap is enforced while streaming, so a wrong or absent
	Content-Length cannot fill the SD card: 413 over the cap, 500 (logged)
	for any other failure.
	"""
	try:
		return _save_upload_capped(file.file, file_path, max_bytes)
	except _UploadTooLarge:
		file_path.unlink(missing_ok=True)
		raise HTTPException(status_code=413, detail=f"File too large. Maximum size is {max_bytes} bytes")
	except Exception as e:
		file_path.unlink(missing_ok=True)
		logger.exception(f"Failed to save uploaded file: {e}")
		raise HTTPException(status_code=500, detail="Failed to save file")


def _upload_size(file_path: Path) -> tuple:
	"""The upload's (width, height) as PIL reads them; (None, None) when PIL is missing or the image cannot be read."""
	try:
		from PIL import Image
		with Image.open(file_path) as img:
			return img.size
	except Exception:
		return None, None


def _upload_thumbnail(file_path: Path, thumbnails_dir: Path, client_name: Optional[str]) -> Optional[str]:
	"""The upload's thumbnail; None, logged under the name the client sent, when it cannot be made."""
	try:
		return generate_thumbnail(file_path, thumbnails_dir)
	except Exception as e:
		logger.warning(f"Failed to generate thumbnail for {client_name}: {e}")
		return None


def _commit_upload(db: Session, volume: Path, capture_id: str, relative_path: str, file_size: int,
                   mimetype: Optional[str], file_path: Path, thumbnail_path: Optional[str]) -> None:
	"""Name the upload in its volume's manifest, then commit its row; a 500 that leaves no file without a row.

	The volume's manifest names the file before the row is committed, so
	its number is reserved even if the commit fails or the image is deleted
	later (append_upload_record). When either fails the session is rolled
	back and the saved file and thumbnail are unlinked, since no record will
	reference them; a manifest line already written stays, as the manifest
	is append-only and keeps the number reserved. A file that cannot be
	unlinked is logged at WARNING with its path and left on disk; the
	answer is the 500 either way.
	"""
	try:
		from capture.manifestHandler import append_upload_record
		from capture.utils import compute_sha256
		append_upload_record(
			volume,
			capture_id=capture_id,
			relative_path=relative_path,
			size=file_size,
			mimetype=mimetype,
			sha256=compute_sha256(str(file_path)),
		)
		db.commit()
	except Exception as e:
		db.rollback()
		try:
			file_path.unlink(missing_ok=True)
		except OSError as unlink_error:
			logger.warning(f"Upload not recorded and its file could not be unlinked, left on disk: {file_path}: {unlink_error}")
		try:
			delete_thumbnail(thumbnail_path)
		except OSError as unlink_error:
			logger.warning(f"Upload not recorded and its thumbnail could not be unlinked, left on disk: {thumbnail_path}: {unlink_error}")
		logger.exception(f"Failed to persist image record: {e}")
		raise HTTPException(status_code=500, detail="Failed to save image record")


async def add_image_to_record(
	rec_id: int,
	file: UploadFile = File(...),
	capture_id: Optional[str] = None,
	pair_id: Optional[str] = None,
	sequence: Optional[int] = None,
	role: Optional[str] = None,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""
	Upload and attach an image to an existing record.
	This is used when adding captures to a multi-page document.
	"""
	# Lock order, the same on every path that takes both: the record's row,
	# then its volume's. The record is locked here, and the stem check below
	# locks the volume. Read unlocked, the record would still be locked later,
	# by the image insert's foreign-key check (FOR KEY SHARE), after the
	# volume: the opposite order to a retake, and the two deadlock on
	# PostgreSQL.
	# The testing account writes no file while free space is below its
	# reserve, the larger of the testing and storage reserves
	# (app.core.testing_space). Every other caller is checked against the
	# storage reserve last, just before the file is written (below).
	from app.core import storage_override, testing_space, testing_space_expiry
	if current_user.role == testing_space.TESTING_ROLE:
		testing_space.refuse_below_reserve(db)
	rec = _locked_record(db, rec_id, with_images=False)
	if not rec:
		raise HTTPException(status_code=404, detail="Record not found")
	# Not to a record Fisqua has published, for every role (app.core.published_records).
	from app.core.published_records import PUBLISHED_UPLOAD_DETAIL, is_published
	if is_published(db, rec):
		raise HTTPException(status_code=409, detail=PUBLISHED_UPLOAD_DETAIL)
	# Not into a volume an unfinished adoption names, nor one an adoption closed (app.core.adopt_journal).
	from app.core.adopt_journal import refuse_if_adopted_away, refuse_if_journaled
	refuse_if_journaled([rec.volume_id])
	refuse_if_adopted_away(db, [rec.volume_id])
	_refuse_an_image_for_an_excluded_record(rec)
	# An upload is a capture event for the record's volume, refused on the
	# same terms as a capture, before anything is written.
	if rec.volume_id is None:
		raise HTTPException(status_code=409, detail=VOLUME_REQUIRED_DETAIL)
	if volume_lacks_stem(db, rec.volume_id):
		raise HTTPException(status_code=409, detail=STEM_REQUIRED_DETAIL)
	# A testing volume a purge is removing takes no upload.
	testing_space_expiry.refuse_volume_being_removed(rec.volume)
	_refuse_an_upload_by_type(file)

	# The record's volume has a stem (refused above otherwise), so the upload
	# goes to `<stem>/captures/` and its thumbnail to `<stem>/thumbnails/`, as
	# a capture does.
	from capture.project_manager import ensure_volume_dirs
	from app.core.paths import CAPTURES_DIR, THUMBNAILS_DIR

	max_bytes = settings.MAX_UPLOAD_BYTES
	_refuse_an_upload_by_declared_size(file, max_bytes)

	stem = rec.volume.filename_stem
	volume = ensure_volume_dirs(stem)
	uploads_dir = volume / CAPTURES_DIR
	thumbnails_dir = volume / THUMBNAILS_DIR

	# An upload is one capture event for the record's volume: it takes the
	# next number, in the transaction that writes its image, and is named
	# as a single capture is, `<stem>-img_<nnnn>_c0.<ext>` (contract 1.1,
	# section 3), with the same refusals. The name the client sent is logged, not kept.
	filename_index = _take_upload_index(db, rec.volume_id, stem, uploads_dir)
	stored_filename = f"{filename_index}_c0{_upload_suffix(file)}"
	file_path = uploads_dir / stored_filename
	logger.info(f"Upload into record {rec_id}: the client's file {file.filename!r} is stored as {stored_filename}")
	# Every image needs a sha256 the fixity index can find (the capture
	# manifest export and Fisqua refuse an image without one), and the index
	# keys the upload record by capture id, so an upload the client sent
	# without one is given its own.
	if not capture_id:
		capture_id = str(uuid.uuid4())

	# The last refusal before the file is written, measured on the folder it is
	# written to: free space below the space
	# Captua keeps for its own work (app.core.storage_override), for every
	# caller but the testing account. The number taken is rolled back.
	if current_user.role != testing_space.TESTING_ROLE:
		try:
			storage_override.refuse_below_storage_reserve(uploads_dir)
		except HTTPException:
			db.rollback()
			raise

	file_size = _save_upload(file, file_path, max_bytes)
	file_format = file_path.suffix.lstrip(".")
	resolution_width, resolution_height = _upload_size(file_path)
	thumbnail_path = _upload_thumbnail(file_path, thumbnails_dir, file.filename)

	img = RecordImage(
		record_id=rec_id,
		filename=stored_filename,
		file_path=str(file_path),
		thumbnail_path=thumbnail_path,
		file_size=file_size,
		format=file_format,
		resolution_width=resolution_width,
		resolution_height=resolution_height,
		capture_id=capture_id,
		pair_id=pair_id,
		sequence=sequence,
		role=role,
		uploaded_by=current_user.username,
	)
	
	db.add(img)
	_commit_upload(db, volume, capture_id, f"{CAPTURES_DIR}/{stored_filename}", file_size, file.content_type,
	               file_path, thumbnail_path)
	db.refresh(img)
	# Made after the commit on a background worker, so the upload is not slowed (app.core.reduced_preview).
	from app.core import reduced_preview
	reduced_preview.submit([(img.id, img.file_path)])

	return RecordImageRead.model_validate(img)


def list_record_images(
	rec_id: int,
	include_superseded: bool = Query(default=False, description="Include images superseded by a recapture (NEH-208)"),
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""Get all images for a specific record, ordered by sequence. Superseded (rejected-and-replaced) images are excluded by default."""
	rec = db.query(Record).filter(Record.id == rec_id).first()
	if not rec:
		raise HTTPException(status_code=404, detail="Record not found")

	query = db.query(RecordImage).filter(RecordImage.record_id == rec_id)
	if not include_superseded:
		query = query.filter(RecordImage.is_current.is_(True))
	images = query.order_by(RecordImage.sequence.nullslast(), RecordImage.created_at).all()

	return [RecordImageRead.model_validate(img) for img in images]


def get_image(
	img_id: int,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""Get details about a specific image."""
	img = db.query(RecordImage).filter(RecordImage.id == img_id).first()
	if not img:
		raise HTTPException(status_code=404, detail="Image not found")
	return RecordImageRead.model_validate(img)


def update_image(
	img_id: int,
	payload: RecordImageUpdate,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""Update image metadata (sequence, role, etc.)."""
	img = db.query(RecordImage).filter(RecordImage.id == img_id).first()
	if not img:
		raise HTTPException(status_code=404, detail="Image not found")

	changes = payload.model_dump(exclude_unset=True)
	if "role" in changes and changes["role"] != img.role:
		# A role is the page Fisqua reads. While the volume is in review, or
		# has a manifest that can still be sent, it is not changed, as an
		# exchange of the volume's pages is not (app.core.page_exchange). The
		# record is locked first, as every route that reads its status does.
		from app.core import page_exchange
		from app.core.published_records import PUBLISHED_ROLE_DETAIL, is_published
		rec = _locked_record(db, img.record_id, with_images=False)
		# Not on a record Fisqua has published, for every role (app.core.published_records).
		if rec is not None and is_published(db, rec):
			db.rollback()
			raise HTTPException(status_code=409, detail=PUBLISHED_ROLE_DETAIL)
		if rec is not None and (rec.status == "in_review" or (
				rec.volume_id is not None and page_exchange.volume_in_review(db, rec.volume_id))):
			db.rollback()
			raise HTTPException(status_code=409, detail={"code": page_exchange.IN_REVIEW,
			                                             "message": page_exchange.IN_REVIEW_MESSAGE})

	# Explicit whitelist: file paths and other fields stay server-managed
	mutable_fields = {"sequence", "role"}
	for field, value in changes.items():
		if field in mutable_fields:
			setattr(img, field, value)
	
	db.add(img)
	db.commit()
	db.refresh(img)
	return RecordImageRead.model_validate(img)


def delete_image(
	img_id: int,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""Delete a specific image from a record."""
	img = db.query(RecordImage).filter(RecordImage.id == img_id).first()
	if not img:
		raise HTTPException(status_code=404, detail="Image not found")

	# The same lock delete_record carries, for the same reason (NEH-260).
	# Until both guards say the same thing, emptying a record is a way around
	# a locked record. 'rejected' stays unlocked by design, so an emptied
	# rejected record is still reachable — which is why the promotion
	# invariant also insists on at least one current image.
	#
	# The row is locked, not just read. Unlinking a master is not something a
	# transaction can take back. Without the lock, a promotion and approval
	# can commit between this check and the unlink, and the unlink then
	# removes the file of an approved record on the strength of a status that
	# has already changed (reproduced). The lock also stops this delete
	# emptying a
	# record that another request is promoting (see _apply_status_change).
	# The files are chosen under this lock and unlinked only once the commit
	# that removes the row has succeeded (NEH-262).
	rec = _locked_record(db, img.record_id, with_images=False)
	# Not in a volume an unfinished adoption names (app.core.adopt_journal).
	from app.core.adopt_journal import refuse_if_journaled
	refuse_if_journaled([rec.volume_id] if rec is not None else [])
	# Read the image again now the record is locked: a move that relocated
	# its file and committed between the first read and the lock would
	# otherwise leave the old paths in the list below.
	img = (
		db.query(RecordImage)
		.filter(RecordImage.id == img_id)
		.populate_existing()
		.first()
	)
	if not img:
		raise HTTPException(status_code=404, detail="Image not found")
	# An image of a record Fisqua has published, for every role, admins
	# included (app.core.published_records). A retake supersedes images and
	# does not come through here.
	from app.core.published_records import PUBLISHED_IMAGE_DELETE_DETAIL, is_published
	if rec and is_published(db, rec):
		raise HTTPException(status_code=409, detail=PUBLISHED_IMAGE_DELETE_DETAIL)
	if rec and rec.status in LOCKED_STATUSES and current_user.role != "admin":
		raise HTTPException(
			status_code=409,
			detail=_locked_detail("an image from a record", rec.status)
		)

	# Collect the file, its preview sidecar and the thumbnail; only paths inside
	# storage are collected. The record's other images survive this delete, and one of
	# them may be a master of the same frame in another format, sharing this
	# master's stem and therefore its `_preview.jpg` — so they are passed in and
	# the sidecar is kept if any of them still names it. Superseded images count:
	# their rows still point at files on the card (NEH-208).
	siblings = [
		other.file_path
		for other in db.query(RecordImage).filter(
			RecordImage.record_id == img.record_id,
			RecordImage.id != img.id,
		)
	]
	files_to_unlink = _image_files_to_unlink(img.file_path, img.thumbnail_path, siblings, db)
	files_to_unlink.extend(_derived_files_to_unlink(img))
	# The testing account's images are testing work: their files go only
	# where the testing space's removal would take them (app.core.testing_space).
	from app.core import testing_space, testing_space_files
	if current_user.role == testing_space.TESTING_ROLE:
		files_to_unlink = testing_space_files.testing_unlinks(db, files_to_unlink)

	# An export of the record's volume reads this file if it is current;
	# refused while one runs, and held from before the delete until the file
	# is unlinked. A superseded image is not read by an export, so it is not
	# held, unless a USB copy holds the volume (app.core.usb_copy): the copy
	# chose its files when it started, and a retake since then supersedes
	# images it is still reading. No check of the storage root here: a
	# delete creates nothing.
	held = _volume_of(rec)
	with export_jobs.hold_for_file_changes(
			held if img.is_current or export_jobs.copying(held) else []):
		record_id = img.record_id
		db.delete(img)

		# An emptied approved record goes back to the queue, in the same
		# transaction and under the same row lock as the delete that emptied it.
		# A second read-and-write after the commit could act on a status that
		# had already moved, which this guard exists to prevent. Counting the
		# siblings rather than reading rec.images keeps the answer independent of when the delete is flushed.
		remaining_current = (
			db.query(RecordImage)
			.filter(
				RecordImage.record_id == record_id,
				RecordImage.is_current.is_(True),
				RecordImage.id != img_id,
			)
			.count()
		)
		if rec and rec.status == "approved" and remaining_current == 0:
			change_record_status(db, rec, "in_review", current_user.username)
			db.add(rec)

		db.commit()
		not_removed = _unlink_after_commit(files_to_unlink)
	return _delete_response("Image deleted", not_removed)
