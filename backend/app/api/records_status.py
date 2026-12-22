"""A record row under its lock, and the routes that change a record's status.

The record's loader under SELECT ... FOR UPDATE (_locked_record) and the
reads after the lock (read_after_lock); whether a record may move or be
promoted; the one place a status transition is validated and applied
(_apply_status_change); rejection (reject_locked_record, NEH-208); a page
or opening never captured (mark_missing_page, contract 1.9 §10); and the
serialisation of a record with its current images. app.api.volumes,
app.api.projects, app.api.cameras_capture_records and app.core.fisqua_decisions
import these from here.

Routes: PATCH /{rec_id}/status, POST /bulk-status, POST /{rec_id}/reject,
POST /{rec_id}/missing-page, POST /{rec_id}/close-missing and
GET /{rec_id}/rejections. The handlers are registered on the router in
app.api.records, in the order the application matches them; this module
has no router of its own.

Tests: python -m pytest tests/unit/test_workflow_row_locking.py tests/unit/test_missing_openings.py
tests/unit/test_missing_handover.py tests/unit/test_fisqua_outbox_trace.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException
from typing import List, Optional
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_db_dependency
from datetime import datetime, timezone

from app.models.record import Record, RecordImage, ExifData, RecordRejection
from app.models.user import User
from app.schemas.record import (
	RecordListRead, RecordRead, RecordStatusUpdate, BulkStatusUpdate, STATUS_TRANSITIONS,
	RecordRejectRequest, RecordRejectionRead, MissingPageRequest, CloseMissingRequest,
)
from app.core.record_status import change_record_status
from app.core.volume_stem import locked_volume_query
from app.core.audit import log_event
from app.core import recapture_turn
from app.api.records_access import allow_contributor, allow_read_only, allow_reviewer, logger


def _images_without_raw_exif():
	"""Load a record's images with their EXIF row, leaving the `raw_exif` column unread: a list of records never returns it."""
	return joinedload(Record.images).joinedload(RecordImage.exif_data).defer(ExifData.raw_exif)


def _serialize_record(rec: Record, include_superseded: bool = False, schema: type = RecordRead) -> RecordRead:
	"""`schema`.model_validate(rec), with images narrowed to current-only by default (NEH-208).

	`schema` is RecordRead for one record, RecordListRead for a response with many.
	"""
	data = schema.model_validate(rec)
	if not include_superseded:
		data.images = [img for img in data.images if img.is_current]
	return data


def _volume_of(rec: Optional[Record]) -> List[int]:
	"""The record's volume id as a list for export_jobs.hold_for_file_changes; empty when it has none."""
	return [rec.volume_id] if rec is not None and rec.volume_id is not None else []


def _supersede_current_images(record: Record, role: Optional[str] = None) -> None:
	"""Flip every current image on a record to superseded. Used when a recapture is about to add new current image(s) (NEH-208).

	With `role`, only the current images of that role: a page marked missing
	(mark_missing_page, contract 1.9 §10.4).
	"""
	now = datetime.now(timezone.utc)
	for img in record.images:
		if img.is_current and (role is None or img.role == role):
			img.is_current = False
			img.superseded_at = now


# ==============================================================================
# Status management endpoints
# ==============================================================================

def read_after_lock(db: Session, records, rejections: bool = False) -> None:
	"""Read the images (and with `rejections`, the rejections) of records whose rows this transaction has locked.

	A separate statement, issued once the locks are held, whose rows replace
	whatever the session held for these records. On PostgreSQL under READ
	COMMITTED, a locking statement that waited for another transaction's lock
	re-reads the locked row once it has it, but rows it joins come from the
	snapshot it started with: a retake that waited for another retake's commit
	would see the images from before it, pass its checks on them, and leave
	two sets current. So every path that locks records and decides something
	from their images locks the rows alone and reads the images here.
	"""
	from sqlalchemy.orm.attributes import set_committed_value

	records = list(records)
	ids = [rec.id for rec in records]
	if not ids:
		return
	images = {rec_id: [] for rec_id in ids}
	for img in (db.query(RecordImage).filter(RecordImage.record_id.in_(ids))
	            .order_by(RecordImage.id).populate_existing()):
		images[img.record_id].append(img)
	for rec in records:
		set_committed_value(rec, "images", images[rec.id])
	if rejections:
		found = {rec_id: [] for rec_id in ids}
		for rej in (db.query(RecordRejection).filter(RecordRejection.record_id.in_(ids))
		            .order_by(RecordRejection.rejected_at.desc()).populate_existing()):
			found[rej.record_id].append(rej)
		for rec in records:
			set_committed_value(rec, "rejections", found[rec.id])


def _locked_record(db: Session, rec_id: int, with_images: bool = True):
	"""Load a record with its row locked for the rest of the transaction.

	The record row is the mutex for its own workflow state: status moves and
	changes to which images are current both take it, so a check made under it
	is still true at commit. `of=Record` keeps the lock off the images, which
	arrive through a LEFT OUTER JOIN — PostgreSQL refuses FOR UPDATE on the
	nullable side of one.

	On SQLite, which the test suite runs on, SQLAlchemy emits no FOR UPDATE at
	all, so the tests exercise the surrounding logic and cannot demonstrate the
	locking. That is verified by reading the emitted SQL, not by the suite.
	"""
	rec = _locked_record_query(db, rec_id, with_images).first()
	# The images in a second statement, after the lock (read_after_lock).
	if rec is not None and with_images:
		read_after_lock(db, [rec])
	return rec


def _locked_record_query(db: Session, rec_id: int, with_images: bool = True):
	"""The query _locked_record runs. Split out so a test can compile it
	against the PostgreSQL dialect and read the lock clause off the SQL, which
	is the only way to check it without a server — see
	tests/unit/test_workflow_row_locking.py."""
	# The record row alone, whatever `with_images` says: _locked_record reads
	# the images in a statement of their own, once the lock is held.
	return db.query(Record).filter(Record.id == rec_id).with_for_update(of=Record)


def is_movable(rec: Record) -> bool:
	"""May this record change parents?

	Only while it is still the operator's. Moving a handed-over record out of
	its volume withdraws it from the review it is waiting for, and the
	ruling of 2026-10-17 is that a withdrawal is a per-volume act
	(NEH-260).
	"""
	return rec.status == "captured"


def assert_movable(rec: Record) -> None:
	"""Refuse a parent change on a record that is no longer the operator's.

	Four routes change an existing record's parent: PATCH /records/{id},
	POST /volumes/{id}/move-records, and the two project attach/detach
	routes. The other three call this; move-records checks `is_movable` on
	every record first, so it can refuse all of them at once. A
	parent-changing route without the check would let the rule be bypassed in
	two calls, so every new one has to apply it too.
	"""
	if not is_movable(rec):
		raise HTTPException(
			status_code=409,
			detail=(
				f"Record {rec.id} has status '{rec.status}' and cannot be moved. "
				f"Take its volume back first, which returns the whole handover "
				f"to the operator, then move it."
			)
		)


def _assert_promotable(rec: Record) -> None:
	"""
	Refuse to let a record leave 'captured' unless the work is there to hand
	over: at least one current image, no current image carrying a
	rejection_id (NEH-260), and not missing and open. A record that misses a
	page or a whole opening (records.missing_side, contract 1.9 §10) and has
	not been closed stays captured on the unit until a dual capture writes
	both pages: PATCH /{id}/status refuses it, and POST /bulk-status and POST
	/volumes/{id}/promote leave it out. One the operator closed without
	capturing (records.closed_reason) is handed over as it is, with no image
	needed: a closed placeholder has none, and the manifest lists it as
	missing and not as a page (app.core.capture_manifest).

	The rejection_id clause is the substantive test. rejection_id is written in
	reject_record below, on the images current at the moment of rejection, and
	a retake supersedes those while the replacements carry none — so a marked
	current image means the rejection has not been answered. The image clause
	closes a vacuous pass: delete every current image and a purely negative
	predicate holds on a record with nothing in it.

	Two limits, stated rather than left to be found. This proves that no marked
	image is still current, not that the work was redone — nothing links a
	replacement image back to the rejection it answers. And rejection_id is
	declared ondelete="SET NULL", so deleting a RecordRejection row would null
	the link on images that are still current and still the rejected bytes. No
	endpoint deletes rejections today; one added later has to account for it.
	"""
	if rec.missing_side is not None and rec.closed_reason is None:
		missing = "both pages" if rec.missing_side == "both" else f"its {rec.missing_side} page"
		raise HTTPException(
			status_code=422,
			detail=(
				f"Record {rec.id} misses {missing}. "
				f"Capture the opening, or close it as not to be captured, before handing it over."
			)
		)
	current = [img for img in rec.images if img.is_current]
	if not current and rec.missing_side is None:
		raise HTTPException(
			status_code=422,
			detail=f"Record {rec.id} has no current image, so there is nothing to hand over."
		)
	marked = sorted(img.id for img in current if img.rejection_id is not None)
	if marked:
		raise HTTPException(
			status_code=422,
			detail=(
				f"Record {rec.id} still carries the rejected image(s) {marked}. "
				f"Retake it before handing it over."
			)
		)


def _apply_status_change(
	db: Session,
	rec: Record,
	new_status: str,
	user: User,
	transitions: Optional[dict] = None,
	note: Optional[str] = None,
) -> None:
	"""
	Validate and apply a status transition on a Record.
	Raises HTTPException on invalid transition or insufficient role.

	`transitions` is the table checked, STATUS_TRANSITIONS unless given. Only
	app.core.fisqua_decisions passes another, DECISION_TRANSITIONS, which adds
	the moves into and out of "excluded" that no route offers, and `note`,
	the exclusion's note, which the history row keeps.

	Every promotion goes through here — PATCH /{id}/status, POST /bulk-status
	and POST /volumes/{id}/promote all call it — so the invariant on
	leaving 'captured' is enforced here rather than at each endpoint.

	Callers must have the record's images loaded AND must hold the record row
	under SELECT ... FOR UPDATE. Validating a snapshot is not enough: the
	check and the write have to be one atomic step, or a second request can
	change what was checked in between. Without the lock, two sequences break
	the invariant (both reproduced): a concurrent reject lands a rejected
	image back on a record this call then promotes, and a concurrent delete
	empties a record this call then promotes. Locking the record row serialises both,
	because every path that moves a record's status or changes which of its
	images are current takes the same lock first.
	"""
	current_status = rec.status
	if current_status == new_status:
		return  # no-op

	allowed_roles = (STATUS_TRANSITIONS if transitions is None else transitions).get((current_status, new_status))
	if allowed_roles is None:
		raise HTTPException(
			status_code=422,
			detail=f"Transition '{current_status}' -> '{new_status}' is not allowed."
		)
	if user.role not in allowed_roles:
		raise HTTPException(
			status_code=403,
			detail=f"Your role '{user.role}' cannot perform the '{current_status}' -> '{new_status}' transition."
		)
	# Role first, then state: the wrong role learns nothing about the record.
	if current_status == "captured":
		_assert_promotable(rec)

	change_record_status(db, rec, new_status, user.username, note)


def update_record_status(
	rec_id: int,
	payload: RecordStatusUpdate,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""
	Change the QA status of a record.

	Valid transitions and required roles:
	- captured  > in_review : operator, admin  (promotion, NEH-260)
	- in_review > approved  : reviewer, admin
	- approved  > in_review : reviewer, admin  (undo a mistaken approve, NEH-209)
	- rejected  > in_review : reviewer, admin  (undo a mistaken reject, NEH-209)
	- rejected  > captured  : operator, admin  (prepare for retake, NEH-260)

	Promotion is per record here, but the act an operator performs is per
	volume: POST /volumes/{id}/promote applies it across a
	volume's captured records, and its inverse takes a handover back.
	Leaving 'captured' also requires a current image carrying no rejection_id
	— see _assert_promotable.

	Formal rejection is not reachable through this endpoint — use POST
	/{rec_id}/reject, which requires a mandatory predefined_reason (NEH-208).
	A retake only happens via the capture endpoints in app/api/cameras_capture.py: it
	supersedes the current images, leaves a captured record captured, and
	returns a rejected one to captured, writing the same rejected > captured
	history row as the prepare-for-retake transition. The record reaches
	review again only when an operator promotes its volume. The undo transitions above are plain
	status resets with no new image, no reason and no rejection record; the
	change itself is dated in record_status_changes, like every other.

	A change that leaves a full rescan with no captured record sends it to
	review, as POST /volumes/{id}/promote does, and opens the recapture
	turn the first time (recapture_turn.award_rescan_turns, which takes the
	volume's row and then the turn lock, after this record's lock).
	"""
	rec = _locked_record(db, rec_id)
	if not rec:
		raise HTTPException(status_code=404, detail="Record not found")

	from app.core.recapture_turn import award_rescan_turns, lock_rescan_volumes
	rescans = lock_rescan_volumes(db, [rec.volume_id])
	_apply_status_change(db, rec, payload.status, current_user)
	award_rescan_turns(db, rescans, current_user.username)

	db.commit()
	db.refresh(rec)
	return _serialize_record(rec)


def bulk_update_status(
	payload: BulkStatusUpdate,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""
	Change the QA status of multiple records at once.
	Records where the transition is not valid are skipped and reported in the response.

	Returns the updated records.

	Each full rescan the call leaves with no captured record is sent to
	review, as in PATCH /{rec_id}/status (recapture_turn.award_rescan_turns):
	after every record lock, the rescans' volume rows in id order, then the
	turn lock once.
	"""
	# Locked for the same reason the single-record path is, and ordered by id
	# so two bulk calls over overlapping sets take the rows in the same order
	# and cannot deadlock against each other.
	records = (
		db.query(Record)
		.filter(Record.id.in_(payload.record_ids))
		.order_by(Record.id)
		.with_for_update(of=Record)
		.all()
	)
	if not records:
		raise HTTPException(status_code=404, detail="No matching records found")
	# The images, which _apply_status_change checks, read after the locks.
	read_after_lock(db, records)

	skipped: list[int] = []
	updated: list[Record] = []

	from app.core.recapture_turn import award_rescan_turns, lock_rescan_volumes
	rescans = lock_rescan_volumes(db, [rec.volume_id for rec in records])

	for rec in records:
		try:
			_apply_status_change(db, rec, payload.status, current_user)
		except HTTPException:
			skipped.append(rec.id)
			continue
		updated.append(rec)

	award_rescan_turns(db, rescans, current_user.username)
	db.commit()
	for rec in updated:
		db.refresh(rec)

	if skipped:
		logger.info(f"bulk-status: skipped {len(skipped)} records (invalid transition or insufficient role): {skipped}")

	return [_serialize_record(r, schema=RecordListRead) for r in updated]


# ==============================================================================
# Rejection endpoints (NEH-208)
# ==============================================================================

def reject_locked_record(db: Session, rec: Record, reason: str, comment: Optional[str], actor: Optional[str],
						 side: Optional[str] = None) -> RecordRejection:
	"""Reject an in_review record: a RecordRejection, its id on every current image, and the status change.

	The one place a rejection is written, for POST /{rec_id}/reject and for
	Fisqua's decisions (app.core.fisqua_decisions). The caller holds the
	record row lock with its images loaded, has checked that the record is
	in_review and the reason is one of PREDEFINED_REJECTION_REASONS, and
	commits. `side` is the image of a pair a Fisqua rejection names
	(contract 1.3), checked by the caller; None for the whole opening, as a
	local rejection always is.
	"""
	current_images = [img for img in rec.images if img.is_current]

	rejection = RecordRejection(
		record_id=rec.id,
		predefined_reason=reason,
		comment=comment,
		side=side,
		rejected_by=actor,
	)
	db.add(rejection)
	db.flush()  # assign rejection.id before linking images

	for img in current_images:
		img.rejection_id = rejection.id

	change_record_status(db, rec, "rejected", actor)
	return rejection


def reject_record(
	rec_id: int,
	payload: RecordRejectRequest,
	current_user: User = Depends(allow_reviewer),
	db: Session = Depends(get_db_dependency)
):
	"""
	Reject a record's current capture with a mandatory predefined reason.
	The comment is optional, except for the reason 'other', which is refused
	with 422 unless the comment says what is wrong.

	Flags every current image as part of this rejection's audit trail (for a
	dual-mode record that's both L and R — a dual-camera pair can only ever be
	redone together, never one side alone) and moves the record to
	'rejected'. Rejected images are never deleted or overwritten; they stay
	queryable via GET /{rec_id}/rejections after a recapture supersedes them.
	"""
	# Locked: this writes rejection_id onto the current images and moves the
	# status, both of which the promotion invariant reads (NEH-260).
	rec = _locked_record(db, rec_id)
	if not rec:
		raise HTTPException(status_code=404, detail="Record not found")
	if rec.status != "in_review":
		raise HTTPException(
			status_code=422,
			detail=f"Cannot reject a record with status '{rec.status}'. Only 'in_review' records can be rejected."
		)

	reject_locked_record(db, rec, payload.predefined_reason, payload.comment, current_user.username)

	db.commit()
	db.refresh(rec)
	return _serialize_record(rec)


# ==============================================================================
# Pages and openings never captured (contract 1.9 §10)
# ==============================================================================

MISSING_PAGE_SINGLE_RECORD = "missing_page_single_record"


def missing_page_refusal(rec: Record, side: str) -> Optional[str]:
	"""Why `side` cannot be marked missing on the record, as a code; None when it can.

	The one place the rule lives, for POST /{rec_id}/missing-page and for
	Fisqua's `missing_page` decision. Only a dual record can miss a page; a
	single one is refused (missing_page_single_record). A dual record with a
	current image of that side can be marked: mark_missing_page supersedes
	the image (contract 1.9 §10.4, confirmed by Fisqua).
	"""
	if rec.capture_mode != "dual":
		return MISSING_PAGE_SINGLE_RECORD
	return None


def mark_missing_page(db: Session, rec: Record, side: str, note: Optional[str], actor: Optional[str]) -> bool:
	"""Mark `side` missing on a locked record that missing_page_refusal passed; return whether anything changed.

	The one place a page is marked missing, for POST /{rec_id}/missing-page
	and for Fisqua's `missing_page` decision (app.core.fisqua_decisions). A
	record already missing that side, or both, keeps its side and its images.
	Otherwise a current image of that side is superseded, as a retake
	supersedes (_supersede_current_images): its file stays on the unit and in
	the bucket, and it drops out of the manifest. The record then misses that
	side, or both when no current image is left (it already missed the
	other, or it had none), whichever side was named. A side added to a
	closed record reopens it: its closed_reason and closed_note are cleared,
	so it is pending again. A
	note, when given, is kept as records.missing_note. A record in review or
	approved returns to captured, written to its status history under
	`actor`, so an operator can capture into it (app.api.cameras refuses a
	capture into a record a reviewer holds); a rejected one stays rejected.
	The record is then pending until it is captured into or closed
	(app.core.recapture_turn). The caller commits.
	"""
	changed = False
	if rec.missing_side not in (side, "both"):
		_supersede_current_images(rec, role=side)
		left = any(img.is_current for img in rec.images)
		rec.missing_side = side if rec.missing_side is None and left else "both"
		if rec.missing_side == "both":
			# A whole opening missing keeps no image, even one left on the side
			# already recorded as missing (the manifest refuses that,
			# missing_side_contradicted).
			_supersede_current_images(rec)
		# A side added to a closed record reopens it: it is pending again.
		rec.closed_reason = None
		rec.closed_note = None
		changed = True
		if note is not None and note.strip():
			rec.missing_note = note.strip()
	if rec.status in ("in_review", "approved") and rec.missing_side is not None and rec.closed_reason is None:
		change_record_status(db, rec, "captured", actor)
		changed = True
	return changed


def mark_record_missing_page(
	rec_id: int,
	payload: MissingPageRequest,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""Mark a page of a dual record as never captured (contract 1.9 §10.1).

	Body: {"side": "left" | "right", "note": optional, at most 2,000
	characters}. Applies only to a dual record: a single one answers 409 with
	code missing_page_single_record, and nothing changes. A current image of
	that side is superseded (mark_missing_page). A record already missing
	that side is answered as it is. A record in review or approved returns
	to captured (mark_missing_page). The record is then pending, listed in GET
	/to-retake, until a dual capture into it or POST /{rec_id}/close-missing.
	A volume handed over before is handed over again when nothing else holds
	it (app.core.fisqua_outbox.hand_over_again_after_missing_change).
	The record's row is locked, as every path that reads which of its images
	are current and changes its state takes it.
	"""
	rec = _locked_record(db, rec_id)
	if not rec:
		raise HTTPException(status_code=404, detail="Record not found")
	# Not on a record Fisqua has published, for every role: marking a side
	# missing supersedes a published page (app.core.published_records).
	# Fisqua's own missing_page decision does not come through here.
	from app.core.published_records import PUBLISHED_MISSING_PAGE_DETAIL, is_published
	if is_published(db, rec):
		raise HTTPException(status_code=409, detail=PUBLISHED_MISSING_PAGE_DETAIL)
	# The volume's row, FOR UPDATE, before any status change: a status-history
	# row takes FOR KEY SHARE on it (its volume_id foreign key), and the
	# handover check below would then upgrade that lock, which deadlocks two
	# such requests on PostgreSQL. As recapture_turn.lock_rescan_volumes does.
	if rec.volume_id is not None:
		locked_volume_query(db, rec.volume_id).first()
	refusal = missing_page_refusal(rec, payload.side)
	if refusal is not None:
		raise HTTPException(status_code=409, detail={
			"code": refusal,
			"message": f"Record {rec.id} was captured in '{rec.capture_mode}' mode; only a dual opening can miss a page.",
		})
	reopened = rec.closed_reason if rec.missing_side not in (payload.side, "both") else None
	changed = mark_missing_page(db, rec, payload.side, payload.note, current_user.username)
	queued = None
	if changed:
		from app.core.fisqua_outbox import hand_over_again_after_missing_change
		queued = hand_over_again_after_missing_change(db, rec.volume_id)
	db.commit()
	db.refresh(rec)
	if queued is not None:
		from app.core.image_upload_schedule import image_upload_scheduler
		image_upload_scheduler.wake()
	if changed:
		log_event(db, level="INFO", category="activity", action="missing_page_marked",
		          actor=current_user.username, subject=rec.title,
		          detail=(f"record {rec.id} side={payload.side} missing_side={rec.missing_side}"
		                  + (f" reopened={reopened}" if reopened else "")))
	return _serialize_record(rec)


def close_missing_record(
	rec_id: int,
	payload: CloseMissingRequest,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""Close a missing record without capturing it (contract 1.9 §10.1).

	Body: {"reason": "foliation_skip" | "leaf_missing_from_volume" |
	"captured_elsewhere" | "other", "note": optional, at most 2,000
	characters, and required for "other"}. Only a record that misses a page
	or a whole opening (records.missing_side) and is not closed yet: 409 with
	code not_missing or already_closed otherwise. The record keeps its
	missing side, stays in its volume, is no longer pending
	(app.core.recapture_turn) and is promoted with its volume like a captured
	record; its volume's manifest lists it as missing with its reason. A dual
	capture into it later clears the closing. There is no route to reopen
	one. Writes `missing_record_closed` to the system log.

	Closing a pending record that leaves its volume with none pending
	completes the volume's recaptures, as a retake does: it writes
	recapture_volume_completed in the same transaction (app.core.recapture_turn),
	taking the record's row, then the volume's, then the turn lock, the order
	of the capture path. A full rescan not yet promoted writes none, as for a
	retake. Closing a record that was not pending, or one in a volume that
	still has pending records, writes nothing.

	In a volume handed over before, a closed captured record goes to review
	(captured -> in_review, through _apply_status_change, as promotion
	sends it), and the volume is handed over again when nothing else holds
	it (app.core.fisqua_outbox.hand_over_again_after_missing_change). A
	record waiting for a retake (rejected, or captured with its rejected image
	still current; app.core.recapture_turn.retake_clause) is closed and keeps
	its status, and is still pending. In a volume never
	handed over the status is left alone; the next promotion sends it.
	"""
	rec = _locked_record(db, rec_id)
	if not rec:
		raise HTTPException(status_code=404, detail="Record not found")
	if rec.missing_side is None:
		raise HTTPException(status_code=409, detail={
			"code": "not_missing",
			"message": f"Record {rec.id} is not missing a page, so there is nothing to close.",
		})
	if rec.closed_reason is not None:
		raise HTTPException(status_code=409, detail={
			"code": "already_closed",
			"message": f"Record {rec.id} was already closed ({rec.closed_reason}).",
		})
	was_pending = recapture_turn.record_is_pending(rec)
	rec.closed_reason = payload.reason
	rec.closed_note = payload.note.strip() if payload.note and payload.note.strip() else None
	# The turn is real work's alone: closing a testing record takes no turn
	# lock and completes nothing (app.core.recapture_turn).
	from app.core.testing_space import is_testing
	if was_pending and rec.volume_id is not None and not is_testing(db, volume_id=rec.volume_id):
		# As a retake that leaves its volume with nothing pending
		# (app.api.cameras_capture_records._record_turn_events): the record's row, then the
		# volume's, then the turn, and the event in this transaction.
		volume = locked_volume_query(db, rec.volume_id).first()
		recapture_turn.lock_turn(db)
		db.flush()
		if volume is not None and recapture_turn.volume_pending(db, volume.id) == 0 and not (
				recapture_turn.volume_is_full_rescan(volume)
				and not recapture_turn.has_event(db, recapture_turn.RESCAN_COMPLETED_ACTION, volume.id)):
			recapture_turn.record_event(db, recapture_turn.COMPLETED_ACTION, volume, current_user.username)
	from app.core.fisqua_outbox import hand_over_again_after_missing_change, handed_over_before
	if rec.status == "captured" and handed_over_before(db, rec.volume_id) and not any(
			img.is_current and img.rejection_id is not None for img in rec.images):
		# Its volume was handed over before: the closed record goes to review
		# now, as promotion would send it, so the volume can be handed over
		# again (contract 1.9 §10.3: one with an image needs capture QC).
		rescans = recapture_turn.lock_rescan_volumes(db, [rec.volume_id])
		_apply_status_change(db, rec, "in_review", current_user)
		recapture_turn.award_rescan_turns(db, rescans, current_user.username)
	queued = hand_over_again_after_missing_change(db, rec.volume_id)
	db.commit()
	if queued is not None:
		from app.core.image_upload_schedule import image_upload_scheduler
		image_upload_scheduler.wake()
	db.refresh(rec)
	log_event(db, level="INFO", category="activity", action="missing_record_closed",
	          actor=current_user.username, subject=rec.title,
	          detail=(f"record {rec.id} volume {rec.volume_id} missing_side={rec.missing_side} "
	                  f"reason={rec.closed_reason}"))
	return _serialize_record(rec)


def list_record_rejections(
	rec_id: int,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""List a record's rejection history, newest first, each with the image(s) it flagged."""
	rec = db.query(Record).filter(Record.id == rec_id).first()
	if not rec:
		raise HTTPException(status_code=404, detail="Record not found")

	rejections = (
		db.query(RecordRejection)
		.options(joinedload(RecordRejection.images))
		.filter(RecordRejection.record_id == rec_id)
		.order_by(RecordRejection.rejected_at.desc(), RecordRejection.id.desc())
		.all()
	)
	return [RecordRejectionRead.model_validate(r) for r in rejections]
