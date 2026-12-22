"""The /records routes that create, list, read, change and delete records.

POST /, GET /, GET /count, GET /to-retake, GET /to-retake/count,
GET /to-retake/summary, GET /{rec_id}, PATCH /{rec_id} (with the refusals
of a move to another volume) and DELETE /{rec_id}.

The handlers are registered on the router in app.api.records, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_record_date_range.py tests/unit/test_delete_unlinks_after_commit.py
tests/unit/test_record_delete_sidecar.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException, Query
from typing import List, Optional
from sqlalchemy.orm import Session, aliased, joinedload
from sqlalchemy.exc import IntegrityError
from pathlib import Path

from app.api.deps import get_db_dependency

from app.models.volume import Volume
from app.models.record import Record, RecordRejection
from app.models.user import User
from app.schemas.record import RecordCreate, RecordListRead, RecordRead, RecordUpdate, RecordToRetake
from app.core.db_errors import integrity_conflict
from app.core.record_sequence import next_sequences
from app.core.volume_stem import locked_volume_query
from app.core.export_jobs import export_jobs
from app.core.testing_space import scope_query, space_query_param
from app.api.records_access import allow_contributor, allow_read_only
from app.api.records_unlink import (
	_delete_response, _derived_files_to_unlink, _image_files_to_unlink, _unlink_after_commit,
)
from app.api.records_status import (
	_images_without_raw_exif, _locked_record, _serialize_record, _volume_of, assert_movable,
)


# ==============================================================================
# Record endpoints (archival documents/objects)
# ==============================================================================

def create_record(
	rec_in: RecordCreate,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""Create a new archival record (document/object like a book, map, document).

	A record created in a volume takes the sequence after the highest there,
	under the volume's row lock (app/core/record_sequence.py); `sequence` in
	the body is not used. A record outside a volume, or naming a volume that
	does not exist, is given no sequence.

	The testing account creates records in its own volumes only
	(app.api.space.enforce_space refuses real ones): a testing record always
	belongs to a testing volume, so one without `volume_id` is 400
	`testing_record_needs_volume`, whatever project it names, and one naming
	a place with no row is 404 `not_found`.
	"""
	from app.core import testing_space, testing_space_expiry
	if current_user.role == testing_space.TESTING_ROLE:
		testing_space_expiry.refuse_record_without_volume(rec_in.volume_id)
		if not testing_space.is_testing(db, project_id=rec_in.project_id, volume_id=rec_in.volume_id):
			raise HTTPException(status_code=404, detail=testing_space.not_found_detail())
	sequence = None
	if rec_in.volume_id is not None:
		sequences = next_sequences(db, rec_in.volume_id, 1)
		if sequences is not None:
			sequence = sequences[0]
		# Not into a volume an adoption closed; read under the row lock next_sequences took.
		from app.core.adopt_journal import refuse_if_adopted_away
		try:
			refuse_if_adopted_away(db, [rec_in.volume_id])
		except HTTPException:
			db.rollback()
			raise
	rec = Record(
		title=rec_in.title,
		description=rec_in.description,
		author=rec_in.author,
		date=rec_in.date,
		custom_attributes=rec_in.custom_attributes,
		project_id=rec_in.project_id,
		volume_id=rec_in.volume_id,
		created_by=rec_in.created_by or current_user.username,
		capture_mode=rec_in.capture_mode,
		sequence=sequence,
	)
	try:
		db.add(rec)
		db.commit()
		db.refresh(rec)
	except IntegrityError as e:
		db.rollback()
		raise integrity_conflict(e)
	
	return RecordRead.model_validate(rec)


def list_records(
	skip: int = Query(default=0, ge=0),
	limit: int = Query(default=100, ge=1, le=1000),
	project_id: Optional[int] = Query(default=None, description="Filter by project ID"),
	volume_id: Optional[int] = Query(default=None, description="Filter by volume ID"),
	orphaned: Optional[bool] = Query(default=None, description="If true, return only records with no project or volume"),
	space: Optional[str] = space_query_param(),
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""List the records of the caller's space (app.core.testing_space.scope_query), with optional filtering."""
	query = scope_query(db.query(Record).options(_images_without_raw_exif()), Record, current_user, space)
	
	if project_id is not None:
		query = query.filter(Record.project_id == project_id)
	if volume_id is not None:
		query = query.filter(Record.volume_id == volume_id)
	if orphaned is True:
		query = query.filter(Record.project_id == None, Record.volume_id == None)
	
	# Deterministic order: without an ORDER BY, Postgres returns heap order,
	# which shifts when rows are updated (NEH-159). Also required for stable
	# skip/limit pagination.
	#
	# Within a volume, listing order must match export order (see
	# export_volume_bagit in volumes.py, which orders by
	# sequence.nulls_last(), id) and must reflect operator reordering, which
	# writes `sequence`. The id tiebreaker keeps the order total and
	# pagination stable (still NEH-159-safe). Project-wide listings (no
	# volume_id filter) keep pure id order, since per-volume
	# sequences would interleave meaninglessly across volumes.
	if volume_id is not None:
		query = query.order_by(Record.sequence.nulls_last(), Record.id)
	else:
		query = query.order_by(Record.id)
	recs = query.offset(skip).limit(limit).all()
	return [_serialize_record(r, schema=RecordListRead) for r in recs]


def count_records(
	project_id: Optional[int] = Query(default=None, description="Filter by project ID"),
	volume_id: Optional[int] = Query(default=None, description="Filter by volume ID"),
	space: Optional[str] = space_query_param(),
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""Return the number of records of the caller's space matching the given filters."""
	query = scope_query(db.query(Record), Record, current_user, space)
	if project_id is not None:
		query = query.filter(Record.project_id == project_id)
	if volume_id is not None:
		query = query.filter(Record.volume_id == volume_id)
	return {"count": query.count()}


def _to_retake_query(db: Session):
	"""The pending records, each with its volume, its latest rejection and why it is pending, in one query.

	Pending is app.core.recapture_turn's one definition: rejected, prepared
	for retake, or missing and open. The latest rejection is the one with the
	newest rejected_at (the highest id on a tie), found by a correlated
	subquery in the join, so the rows come from one statement whatever their
	number. Both joins are outer: a record in no volume, or pending with no
	RecordRejection row (a missing side has none), is still waiting.
	"""
	from app.core import recapture_turn

	other = aliased(RecordRejection)
	latest = (
		db.query(other.id)
		.filter(other.record_id == Record.id)
		.order_by(other.rejected_at.desc(), other.id.desc())
		.limit(1)
		.correlate(Record)
		.scalar_subquery()
	)
	return (
		db.query(Record, Volume, RecordRejection, recapture_turn.pending_reason_clause().label("pending_reason"))
		.outerjoin(Volume, Volume.id == Record.volume_id)
		.outerjoin(RecordRejection, RecordRejection.id == latest)
		.filter(recapture_turn.pending_clause())
	)


def list_records_to_retake(
	space: Optional[str] = space_query_param(),
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""Every pending record, across all volumes, in volume order and then in the volume's order.

	Pending as app.core.recapture_turn defines it: rejected, prepared for
	retake, or missing and open (a page or a whole opening never captured,
	and not closed; contract 1.9 §10). Each row has the record, its volume's
	project id, name and stem, its latest rejection's reason code, comment,
	author, time and side (rejectionSide, the image of a pair Fisqua
	rejected, contract 1.3; None for the whole opening), why it is pending (pendingReason), the side it misses
	(missingSide), and for a missing record what it should hold, the note on
	it and the Fisqua request it came from (missingExpected, missingNote,
	requestId). A record with no rejection row, as a missing one has none,
	has None for the rejection's fields.

	Ordered by volume, its stem (a volume without one after every stemmed
	volume), name and id, so a record in no volume comes last; then by the
	record's sequence (one without last) and id, so an operator works
	through a volume in its own order. GET /to-retake/count counts the same
	set. Only the records of the caller's space are listed
	(app.core.testing_space.scope_query).
	"""
	rows = (
		scope_query(_to_retake_query(db), Record, current_user, space)
		.order_by(
			Volume.filename_stem.asc().nulls_last(),
			Volume.name.asc().nulls_last(),
			Volume.id.asc().nulls_last(),
			Record.sequence.asc().nulls_last(),
			Record.id,
		)
		.all()
	)
	return [
		RecordToRetake(
			recordId=rec.id,
			title=rec.title,
			sequence=rec.sequence,
			volumeId=rec.volume_id,
			projectId=col.project_id if col else None,
			name=col.name if col else None,
			filenameStem=col.filename_stem if col else None,
			reason=rej.predefined_reason if rej else None,
			comment=rej.comment if rej else None,
			rejectedBy=rej.rejected_by if rej else None,
			rejectedAt=rej.rejected_at if rej else None,
			rejectionSide=rej.side if rej else None,
			pendingReason=reason,
			missingSide=rec.missing_side,
			missingExpected=rec.missing_expected,
			missingNote=rec.missing_note,
			requestId=rec.missing_request_id,
		)
		for rec, col, rej, reason in rows
	]


def count_records_to_retake(
	space: Optional[str] = space_query_param(),
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""How many records GET /records/to-retake lists, for the side menu's badge: the same pending set, in the caller's space."""
	return {"count": _pending_in_space(db, current_user, space)}


def _pending_in_space(db: Session, user: User, space: Optional[str]) -> int:
	"""recapture_turn.pending_records, counted over the caller's space only."""
	from sqlalchemy import func
	from app.core import recapture_turn
	query = db.query(func.count(Record.id)).filter(recapture_turn.pending_clause())
	return scope_query(query, Record, user, space).scalar() or 0


def summarise_records_to_retake(
	space: Optional[str] = space_query_param(),
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""The retakes by volume, and the unit's recapture turn (app.core.recapture_turn).

	pendingRecords is the unit's pending records: rejected, prepared for
	retake with the rejected image still current, or missing a side. Each volume with a pending
	record is listed, most pending first, then by name: `pending` is its
	pending records, `total` its records with at least one rejection whatever
	their state now except excluded, `excluded` its records now excluded by
	a Fisqua decision (contract 1.6), which are never pending, pendingRecordIds every pending record of the volume by
	sequence (a record with none last) then id, firstPendingRecordId the
	first of them, and missingSideRecordIds those of them that miss a side,
	in the same order. A record that misses a side has no rejection, so it
	counts in `pending` and not in `total`. projectId is the project that owns the volume, through its
	parents for a nested one.

	The volumes come from one statement: every record in a volume that is
	pending, was ever rejected or is excluded, with its volume, in the order
	of the list. A volume with exclusions and nothing pending is not listed.
	Counts, list and first record are taken from the same rows, so a retake
	committed while the summary is read cannot make them disagree, and a
	volume left with no pending record is not listed. The same statement
	runs on PostgreSQL and SQLite, with no array aggregate.

	The volumes and pendingRecords are the caller's space's
	(app.core.testing_space.scope_query). The turn is the unit's real
	work's, read over every pending record of real work, as the capture
	routes read it, whatever the caller's space: no testing record counts
	for it and no testing volume is named by it (app.core.recapture_turn).
	"""
	from sqlalchemy import or_
	from app.core import recapture_turn
	from app.core.storage_ops import resolve_project

	is_pending = recapture_turn.pending_clause()
	ever_rejected = db.query(RecordRejection.record_id).filter(RecordRejection.record_id == Record.id).exists()
	query = (
		db.query(Volume.id, Volume.name, Volume.filename_stem,
		         Record.id, is_pending.label("is_pending"), ever_rejected.label("ever_rejected"),
		         Record.status, recapture_turn.pending_reason_clause().label("pending_reason"))
		.join(Record, Record.volume_id == Volume.id)
		.filter(or_(is_pending, ever_rejected, Record.status == "excluded"))
	)
	rows = (
		scope_query(query, Record, current_user, space)
		.order_by(Volume.id, Record.sequence.asc().nulls_last(), Record.id)
		.all()
	)
	by_volume: dict = {}
	for volume_id, name, stem, record_id, pending, rejected, status, reason in rows:
		vol = by_volume.setdefault(volume_id, {"name": name, "stem": stem, "ids": [], "missing": [],
		                                           "total": 0, "excluded": 0})
		if pending:
			vol["ids"].append(record_id)
			if reason == recapture_turn.MISSING_SIDE:
				vol["missing"].append(record_id)
		if status == "excluded":
			vol["excluded"] += 1
		elif rejected:
			vol["total"] += 1
	volumes = []
	for volume_id, vol in by_volume.items():
		if not vol["ids"]:
			continue
		project = resolve_project(db, db.get(Volume, volume_id))
		volumes.append({
			"volumeId": volume_id,
			"projectId": project.id if project else None,
			"name": vol["name"],
			"filenameStem": vol["stem"],
			"pending": len(vol["ids"]),
			"total": vol["total"],
			"excluded": vol["excluded"],
			"firstPendingRecordId": vol["ids"][0],
			"pendingRecordIds": vol["ids"],
			"missingSideRecordIds": vol["missing"],
		})
	volumes.sort(key=lambda v: (-v["pending"], v["name"]))
	from sqlalchemy import case, func, not_
	from app.core.testing_space import lists_testing, testing_clause
	in_space = testing_clause(Record)
	if not lists_testing(current_user, space):
		in_space = not_(in_space)
	# One statement: the unit's pending records of real work, which decide
	# the turn, and those of the caller's space, which pendingRecords gives.
	real = recapture_turn.real_work_clause()
	unit_pending, space_pending = (
		db.query(func.coalesce(func.sum(case((real, 1), else_=0)), 0),
		         func.coalesce(func.sum(case((in_space, 1), else_=0)), 0))
		.filter(recapture_turn.pending_clause())
		.one()
	)
	return {
		"pendingRecords": int(space_pending or 0),
		"volumes": volumes,
		"turn": recapture_turn.turn(db, int(unit_pending or 0)),
	}


def get_record(
	rec_id: int,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""Get a specific record with all its images."""
	rec = db.query(Record).options(joinedload(Record.images)).filter(Record.id == rec_id).first()
	if not rec:
		raise HTTPException(status_code=404, detail="Record not found")
	return _serialize_record(rec)


def update_record(
	rec_id: int,
	payload: RecordUpdate,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""Update a record's descriptive metadata, and its parent while it is still
	the operator's.

	The row is locked because the decision below reads the status (NEH-260).
	"""
	rec = _locked_record(db, rec_id, with_images=False)
	if not rec:
		raise HTTPException(status_code=404, detail="Record not found")

	data = payload.model_dump(exclude_unset=True)
	_one_parent(data)
	# A testing record always belongs to a testing volume: the testing
	# account moves it between its volumes, never out of them.
	from app.core import testing_space as _testing_space, testing_space_expiry
	if current_user.role == _testing_space.TESTING_ROLE and ("project_id" in data or "volume_id" in data):
		testing_space_expiry.refuse_record_without_volume(data.get("volume_id", rec.volume_id))
	_refuse_a_record_move(db, rec, data)
	_take_a_sequence_in_the_new_volume(db, rec, data)

	for field, value in data.items():
		setattr(rec, field, value)

	db.add(rec)
	try:
		db.commit()
	except IntegrityError as e:
		db.rollback()
		raise integrity_conflict(e)
	db.refresh(rec)
	return _serialize_record(rec)


def _one_parent(data: dict) -> None:
	"""A record has at most one parent: 400 for a body setting both; setting one clears the other in *data*."""
	set_project = data.get("project_id") is not None
	set_volume = data.get("volume_id") is not None
	if set_project and set_volume:
		raise HTTPException(status_code=400, detail="A record cannot belong to both a project and a volume")
	if set_project:
		data["volume_id"] = None
	elif set_volume:
		data["project_id"] = None


def _refuse_a_record_move(db: Session, rec: Record, data: dict) -> None:
	"""update_record's refusals of a change of parent; a body that names the record's own parent, or none, is no move.

	Moving a record between volumes is a withdrawal once it has been
	handed over, and the handover is a per-volume act by ruling
	(NEH-260): take the volume back, move what you like, promote it
	again. Without this check the whole-volume rule would be reachable
	one record at a time — move it out, take the volume it landed in
	back, move it home — and the record would come back as the operator's
	while its siblings stay in the queue, in three ordinary calls with no
	race. Only a move is refused: retitling or redating a record under
	review is ordinary cataloguing work and stays open to whoever may edit
	it.

	A record Fisqua has published is refused first, for every role, when the
	move takes it out of its volume (PUBLISHED_MOVE_DETAIL).

	Then, in this order: neither out of nor into a volume an unfinished
	adoption names, since its recovery decides by where the records are
	(app.core.adopt_journal); not between testing and real work
	(app.core.testing_space); not between a volume Captua keeps on the unit
	and one it does not, nor out of or into a kept one from outside every
	volume (NEH-320); and not out of the volume its offsite images are
	under (_refuse_moving_offsite_images).
	"""
	if "project_id" not in data and "volume_id" not in data:
		return
	new_parent = (data.get("project_id", rec.project_id),
	              data.get("volume_id", rec.volume_id))
	if new_parent == (rec.project_id, rec.volume_id):
		return
	# Out of a volume that holds it published, for every role: every later
	# manifest of the volume must still hold it (app.core.published_records).
	if new_parent[1] != rec.volume_id:
		from app.core.published_records import refuse_published_move
		refuse_published_move(db, rec)
	assert_movable(rec)
	from app.core.adopt_journal import refuse_if_journaled
	refuse_if_journaled([rec.volume_id, new_parent[1]])
	from app.core import kept_volumes, testing_space
	try:
		testing_space.refuse_cross_space(db, (rec.project_id, rec.volume_id), new_parent)
		kept_volumes.refuse_kept_move(db, rec.volume_id, new_parent[1])
	except kept_volumes.KeepRefused as exc:
		db.rollback()
		raise HTTPException(status_code=exc.status, detail=exc.detail())
	if new_parent[1] != rec.volume_id:
		_refuse_moving_offsite_images(db, rec, new_parent[1])


def _refuse_moving_offsite_images(db: Session, rec: Record, new_volume_id: Optional[int]) -> None:
	"""409 for a move of a record whose images are in the bucket, unless it goes back into the volume its keys are under.

	Their keys are under the volume's stem and never change, so such a
	record stays in its volume. A record with such images that is outside
	every volume (one taken out before add_record checked this) may go back
	only into the volume all its keys are under, `<tenant>/<stem>/`. That
	volume's row is locked after the record's, as on every path that takes
	both, so its stem cannot change before the commit; next_sequences takes
	the same row again.
	"""
	from app.core.image_upload_status import (
		STORED_OFFSITE_MESSAGE, offsite_keys_under_volume, records_stored_offsite,
		stranded_offsite_message)
	if not records_stored_offsite(db, [rec.id]):
		return
	if rec.volume_id is not None or new_volume_id is None:
		raise HTTPException(status_code=409, detail=STORED_OFFSITE_MESSAGE)
	target = locked_volume_query(db, new_volume_id).first()
	if target is None or not offsite_keys_under_volume(db, rec.id, target.filename_stem):
		raise HTTPException(status_code=409, detail=stranded_offsite_message(db, rec.id))


def _take_a_sequence_in_the_new_volume(db: Session, rec: Record, data: dict) -> None:
	"""Give a record moved into another volume the sequence after the highest there, in *data*.

	No two records of that volume then share one. The volume's row is
	locked after the record's (app/core/record_sequence.py), and a volume
	an adoption closed is refused, read under that lock. None is assigned
	for a volume id that matches no volume.
	"""
	new_volume = data.get("volume_id")
	if new_volume is None or new_volume == rec.volume_id:
		return
	sequences = next_sequences(db, new_volume, 1)
	if sequences is not None:
		data["sequence"] = sequences[0]
	from app.core.adopt_journal import refuse_if_adopted_away
	try:
		refuse_if_adopted_away(db, [new_volume])
	except HTTPException:
		db.rollback()
		raise


# Statuses whose records, and their images, only an admin may delete.
LOCKED_STATUSES = ("in_review", "approved", "excluded")


def _locked_detail(what: str, status: str) -> str:
	if status == "excluded":
		return (f"Cannot delete {what} with status 'excluded': Fisqua excluded it from the volume, "
		        "and only an admin can delete it.")
	return f"Cannot delete {what} with status '{status}'. Move it to 'rejected' first."


def delete_record(
	rec_id: int,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""Delete a record and all its associated images (CASCADE).

	Refused with 409 for a record Fisqua has published, whatever the role
	(app.core.published_records), and for a locked status unless the user is
	an admin (LOCKED_STATUSES).
	"""
	rec = _locked_record(db, rec_id, with_images=False)
	if not rec:
		raise HTTPException(status_code=404, detail="Record not found")
	# Not in a volume an unfinished adoption names (app.core.adopt_journal).
	from app.core.adopt_journal import refuse_if_journaled
	refuse_if_journaled([rec.volume_id])

	# A record Fisqua has published, for every role, admins included: every
	# later manifest of its volume must still hold it (contract §9.2).
	from app.core.published_records import PUBLISHED_DELETE_DETAIL, is_published
	if is_published(db, rec):
		raise HTTPException(status_code=409, detail=PUBLISHED_DELETE_DETAIL)

	# Locked records (in_review, approved) cannot be deleted; reviewer/admin must move them to rejected first.
	# An excluded one (a Fisqua decision, contract 1.6) is locked too: its masters stay where they are.
	if rec.status in LOCKED_STATUSES and current_user.role != "admin":
		raise HTTPException(
			status_code=409,
			detail=_locked_detail("a record", rec.status)
		)
	
	# Count images before delete/commit; rec.images is unusable once the row is expired
	image_count = len(rec.images)

	# Collect the image files, their preview sidecars and thumbnails while the
	# row lock is held; only paths inside storage are collected. They are
	# unlinked after the commit, so a failed commit leaves every file in place
	# (NEH-262). No sibling check here, unlike the single-image delete: every
	# image of the record is going, so no surviving row can still need a
	# sidecar two of these masters share.
	files_to_unlink: List[Path] = []
	for img in rec.images:
		files_to_unlink.extend(_image_files_to_unlink(img.file_path, img.thumbnail_path, db=db))
		files_to_unlink.extend(_derived_files_to_unlink(img))
	# The testing account's records are testing work: their files go only
	# where the testing space's removal would take them (app.core.testing_space).
	from app.core import testing_space, testing_space_files
	if current_user.role == testing_space.TESTING_ROLE:
		files_to_unlink = testing_space_files.testing_unlinks(db, files_to_unlink)

	# An export of the record's volume reads these files; refused while one
	# runs. No check of the storage root here: a delete creates nothing.
	with export_jobs.hold_for_file_changes(_volume_of(rec)):
		db.delete(rec)
		db.commit()
		not_removed = _unlink_after_commit(files_to_unlink)
	return _delete_response(f"Record {rec_id} and {image_count} images deleted", not_removed)
