"""The refusals a capture to a volume takes before any camera is touched.

The checks POST /cameras/capture and POST /cameras/capture/dual
(app.api.cameras_capture) run on the request, the volume and the record it
retakes: a missing volume or stem (under the volume's row lock), a retake
out of the operator's hands or of other images, a new volume out of turn,
a project name outside the testing space, the storage reserves, a file
name asking for its resolution, an open focal length notice, and the
retake and insert refusals of each mode, with the volume lock an insert
takes (`lock_volume_records`, which tests patch here).

The capture routes import these by name, so a test that replaces one for a
capture patches app.api.cameras_capture, where the routes read it.

Tests: python -m pytest tests/unit/test_capture_refusal_order.py
tests/unit/test_capture_requires_stem.py
tests/unit/test_dual_capture_lock_and_cameras.py

Version: 0.5.0
"""

from fastapi import HTTPException
from sqlalchemy.orm import Session
from app.models.record import Record
from typing import List, Optional

from app.models.user import User
from app.models.project import Project
from app.models.volume import Volume
from app.core.capture_naming import RESOLUTION_IN_FILENAME_DETAIL
from app.core.volume_stem import RETAKE_STATUS_DETAIL, RETAKE_VOLUME_DETAIL, STEM_REQUIRED_DETAIL, VOLUME_REQUIRED_DETAIL, locked_volume_query
from app.core.record_sequence import VOLUME_CHANGED_MESSAGE, VolumeChangedError, lock_volume_records
from app.core import recapture_turn



RECORD_CHANGED_DETAIL = {
	"code": "record_changed",
	"message": "This record's current images are not the ones the retake names; it was changed elsewhere.",
}


PLACEHOLDER_NEEDS_DUAL_DETAIL = {
	"code": "placeholder_needs_dual",
	"message": "This record is a placeholder for a whole opening; capture it with both cameras.",
}


def _refuse_capture_without_volume_or_stem(db: Session, volume_id: Optional[int], retake_record: Optional[Record]) -> None:
	"""409 when the capture would go into no volume, into one without a filename_stem,
	or, for a request with a record_id, into a volume other than the record's;
	404 when the volume named does not exist.

	Every capture is named after its volume's stem (contract 1.1 §3), so the
	request must name a volume: 0 counts as none, as it does for the capture
	path. A request with a record_id must name the record's own volume: the
	file is written under the volume the request names, while the record and
	the counter raised are its own volume's. Called in each capture endpoint
	before any camera is touched. 409 too while an unfinished adoption's
	journal names the volume (app.core.adopt_journal), or cannot be read:
	its files may be at either of two names until startup recovery decides;
	and 409 `captures_adopted_away` for a volume an adoption closed
	(Volume.captures_adopted_at).
	"""
	if not volume_id:
		raise HTTPException(status_code=409, detail=VOLUME_REQUIRED_DETAIL)
	# Locked, so a PATCH of the stem waits until this capture commits.
	volume = locked_volume_query(db, volume_id).first()
	if volume is None:
		raise HTTPException(status_code=404, detail=f"Volume {volume_id} not found")
	# A testing volume a purge is removing takes no capture (app.core.testing_space).
	from app.core.testing_space_expiry import refuse_volume_being_removed
	refuse_volume_being_removed(volume)
	from app.core import adopt_journal
	if adopt_journal.journal_names_volume(volume_id):
		raise HTTPException(status_code=409, detail={"code": "adoption_unfinished",
		                                             "message": adopt_journal.unfinished_message()})
	# A volume an adoption closed (Volume.captures_adopted_at) exists only to be deleted; read under its lock.
	adopt_journal.refuse_if_adopted_away(db, [volume_id])
	if retake_record is not None:
		if retake_record.volume_id is None:
			raise HTTPException(status_code=409, detail=VOLUME_REQUIRED_DETAIL)
		if retake_record.volume_id != volume_id:
			raise HTTPException(status_code=409, detail=RETAKE_VOLUME_DETAIL)
	if volume.filename_stem is None:
		raise HTTPException(status_code=409, detail=STEM_REQUIRED_DETAIL)


def _refuse_retake_out_of_the_operators_hands(retake_record: Optional[Record]) -> None:
	"""409 for a retake of a record that is neither captured nor rejected.

	A record in review or approved is a reviewer's: a capture with its
	record_id would add a current image beside the one being reviewed, with
	no supersede and no status change. Approved is also the only state
	meaning something may already have left the appliance. Called after the
	volume refusals, before any number is taken or camera touched.
	"""
	if retake_record is not None and retake_record.status not in ("captured", "rejected"):
		raise HTTPException(status_code=409, detail=RETAKE_STATUS_DETAIL)


def _refuse_expected_images_without_a_record(expected_image_ids: Optional[List[int]], record_id: Optional[int]) -> None:
	"""422 for expected_image_ids on a capture that retakes no record: they name what a retake replaces."""
	if expected_image_ids is not None and not record_id:
		raise HTTPException(
			status_code=422,
			detail="expected_image_ids names the images a retake replaces; it needs record_id.",
		)


def _refuse_a_retake_of_other_images(retake_record: Optional[Record], expected_image_ids: Optional[List[int]]) -> None:
	"""409 record_changed for a retake whose expected_image_ids are not the record's current images.

	A retake may name the images it replaces (NEH-388): the screen that sends
	it read them, and another screen's retake can commit between that read
	and this request. Compared as a set, under the record's lock, which every
	path that changes which images are current takes, so the check still holds
	at commit. Called with the other retake refusals, before any number is
	taken or camera touched. Without the field, nothing is compared.
	"""
	if retake_record is None or expected_image_ids is None:
		return
	current = {img.id for img in retake_record.images if img.is_current}
	if current != set(expected_image_ids):
		raise HTTPException(status_code=409, detail=RECORD_CHANGED_DETAIL)


def _refuse_a_new_volume_out_of_turn(db: Session, volume_id: int, retake_record: Optional[Record], user: User) -> bool:
	"""409 for an operator's capture that would start a new volume during the recaptures turn.

	Returns whether the capture starts a new volume: it is not a retake and
	the volume has no record yet, read under the volume's row lock, which
	every path adding a record takes. Only then is the unit's turn lock taken,
	after the record and volume locks, and held until the capture commits, so
	the turn read here is still the turn when its new_volume_started event is
	written and two operators cannot both start a volume on one completion
	(app.core.recapture_turn). An admin may start one in any turn. A full
	rescan is rework, not a new volume: its first capture is never refused,
	takes no turn lock and returns False, so it writes no new_volume_started
	and leaves the turn as it was. Called after the other refusals, before
	any number is taken or camera touched.

	The turn is real work's alone: a capture into a testing volume is never
	refused for it, takes no turn lock and returns False, so it writes no
	new_volume_started either.
	"""
	volume = db.get(Volume, volume_id)
	if volume is not None and volume.testing:
		return False
	if retake_record is not None or not recapture_turn.volume_is_empty(db, volume_id):
		return False
	if recapture_turn.volume_is_full_rescan(volume):
		return False
	recapture_turn.lock_turn(db)
	if user.role != "admin" and recapture_turn.turn(db)["state"] == "recaptures":
		raise HTTPException(status_code=409, detail=recapture_turn.RECAPTURE_TURN_DETAIL)
	return True


def _stored_capture_project_name(project_name: str, user: Optional[User]) -> str:
	"""The stored name of the project a capture body names: the testing account sends a testing project's display name."""
	from app.core.testing_space import TESTING_ROLE, stored_project_name

	return stored_project_name(user is not None and user.role == TESTING_ROLE, project_name)


def _refuse_a_project_name_outside_the_testing_space(db: Session, project_name: str, user: User) -> None:
	"""404 not_found when the testing account's project_name names no testing project.

	The testing account names a testing project by its display name
	(app.core.testing_space._project_name_space); a name that names none,
	a real project's included, is answered as material it does not reach,
	before anything is locked or any camera touched. Every other caller's
	name is left as it was.
	"""
	from app.core import testing_space

	if user.role != testing_space.TESTING_ROLE:
		return
	stored = _stored_capture_project_name(project_name, user)
	if db.query(Project.id).filter(Project.name == stored, Project.testing.is_(True)).first() is None:
		raise HTTPException(status_code=404, detail=testing_space.not_found_detail())


def _refuse_a_testing_capture_below_the_reserve(db: Session, user: User) -> None:
	"""507 testing_reserve for the testing account while free space is below its reserve.

	Its reserve is the larger of the testing reserve and the storage reserve
	(app.core.testing_space.refuse_below_reserve). Called before any camera
	is touched, any number taken or any file written. Every other caller is
	checked by _refuse_a_real_capture_below_the_storage_reserve instead.
	"""
	from app.core import testing_space

	if user.role == testing_space.TESTING_ROLE:
		testing_space.refuse_below_reserve(db)


def _refuse_a_real_capture_below_the_storage_reserve(db: Session, user: User, root) -> None:
	"""507 storage_reserve for every caller but the testing account while free space is below the storage reserve.

	The last refusal of a capture: called after every other check and after
	the event's number is taken, immediately before the camera is triggered,
	on `root`, the projects root the capture retained for its files,
	so a request refused for anything else is answered as before. The
	number taken is rolled back with the transaction
	(app.core.storage_override.refuse_below_storage_reserve).
	"""
	from app.core import storage_override, testing_space

	if user.role == testing_space.TESTING_ROLE:
		return
	try:
		storage_override.refuse_below_storage_reserve(root)
	except HTTPException:
		db.rollback()
		raise


def _refuse_resolution_in_filename(include_resolution_in_filename: bool) -> None:
	"""422 for a capture asking for its resolution in the file name, which would break the contract name."""
	if include_resolution_in_filename:
		raise HTTPException(status_code=422, detail=RESOLUTION_IN_FILENAME_DETAIL)


def _refuse_a_capture_while_a_focal_length_notice_is_open(db: Session, volume_id: Optional[int],
                                                           retake_record: Optional[Record]) -> None:
	"""409 focal_length_notice_open while a focal length notice of the volume is not dismissed.

	Every page capture, retakes and inserts included, is checked; the test
	captures are not. Called after the colour card refusal, before the lens
	is read or any number taken.
	"""
	from app.core import focal_length

	target_volume_id = volume_id or (retake_record.volume_id if retake_record is not None else None)
	focal_length.refuse_capture_while_open(db, target_volume_id)


def _refuse_a_single_retake_of(retake_record: Optional[Record]) -> None:
	"""A single capture's refusals of the record it retakes: 409 for a placeholder, 422 for a record of another mode.

	The placeholder is refused first. Called after the retake refusals,
	before the cameras are checked.
	"""
	if retake_record is None:
		return
	# A placeholder (contract 1.9 §10) is a whole opening: only a dual capture fills it.
	if retake_record.missing_side == "both":
		raise HTTPException(status_code=409, detail=PLACEHOLDER_NEEDS_DUAL_DETAIL)
	# A retake is redone only in the mode the record was captured in.
	if retake_record.capture_mode != "single":
		raise HTTPException(
			status_code=422,
			detail=f"Record {retake_record.id} was captured in '{retake_record.capture_mode}' mode; use the dual-capture endpoint to recapture it."
		)


def _refuse_a_dual_retake_of(retake_record: Optional[Record]) -> None:
	"""422 for a dual capture that retakes a record captured in another mode: a retake is redone only in its record's mode."""
	if retake_record is not None and retake_record.capture_mode != "dual":
		raise HTTPException(
			status_code=422,
			detail=f"Record {retake_record.id} was captured in '{retake_record.capture_mode}' mode; use the single-capture endpoint to recapture it."
		)


def _refuse_an_insert_that_retakes(after_record_id: Optional[int], record_id: Optional[int]) -> None:
	"""422 for a dual capture that names both afterRecordId and record_id: one inserts a new record, the other recaptures one."""
	if after_record_id is not None and record_id:
		raise HTTPException(
			status_code=422,
			detail="afterRecordId inserts a new record; it cannot be combined with record_id, which recaptures one.",
		)


def _lock_the_volume_for_an_insert(db: Session, after_record_id: Optional[int], volume_id: Optional[int]) -> None:
	"""Lock the volume's records for an insert; 409 when records keep being added meanwhile.

	Inserting rewrites the volume's order, so the volume's records are
	locked and then its row (app.core.record_sequence), in the place a
	retake takes its record's lock: before the volume's row, which
	_refuse_capture_without_volume_or_stem takes next. A capture that
	inserts nothing, or names no volume, locks nothing here.
	"""
	if after_record_id is None or not volume_id:
		return
	try:
		lock_volume_records(db, volume_id)
	except VolumeChangedError:
		db.rollback()
		raise HTTPException(status_code=409, detail=VOLUME_CHANGED_MESSAGE)


def _refuse_an_insert_after_a_record_elsewhere(db: Session, after_record_id: Optional[int],
                                               volume_id: Optional[int]) -> None:
	"""404 for an afterRecordId that names no record, 422 for one in another volume; called after the volume refusals."""
	if after_record_id is None:
		return
	after = db.get(Record, after_record_id)
	if after is None:
		raise HTTPException(status_code=404, detail=f"Record {after_record_id} not found")
	if after.volume_id != volume_id:
		raise HTTPException(
			status_code=422,
			detail=f"Record {after_record_id} is not in volume {volume_id}.",
		)
