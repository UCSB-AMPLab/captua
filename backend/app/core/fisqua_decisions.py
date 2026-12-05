"""Applying Fisqua's QC decisions to a volume's records (contract 1.2 §9.5, 1.3, 1.6, 1.9 §10.4).

Fisqua decides each opening (each Captua record): approved, rejected for
retake with a reason, (contract 1.6) excluded, not a page of the volume, or
(contract 1.9) missing_page, the opening lacks a page; and may correct an
image's rotation. A set may also carry `requests` (1.9): openings Fisqua
asks the unit to add as placeholders. Fisqua is
authoritative for this second layer, so its decision is applied over a local
one through the undo transitions. The status poll
(app.core.fisqua_outbox.poll_fisqua_status) reads a volume's set when its
`decisionsId` is new, and hands it here.

A set is applied only when its `manifestId` is the volume's current
handover, its newest delivered manifest. A set for an earlier one is stale:
it is noted (fisqua_status.decisions_stale_id, so it is not fetched again)
and not applied. A set whose `decisionsId` was applied already changes
nothing.

Per record, in one transaction, with the records' rows locked in id order
(as every path that locks several records does) and nothing else locked;
when the set carries requests, every record of the volume is locked in id
order and then the volume's row (app.core.record_sequence.lock_volume_records,
the order of every path that rewrites a volume's order), and a decided
record outside the volume is skipped without being locked:

* approved: in_review -> approved; from rejected, rejected -> in_review ->
  approved; approved stays approved.
* rejected: in_review -> rejected with a RecordRejection (the reason, the
  note as its comment, rejected_by `Fisqua: <decidedBy>`), written by
  app.api.records.reject_locked_record, the path POST /records/{id}/reject
  takes; from approved, approved -> in_review -> rejected. A record already
  rejected with the same reason, note and reviewer is left as it is; one
  rejected otherwise goes rejected -> in_review -> rejected, so the
  rejection it carries is Fisqua's. It stays rejected until it is retaken.
  From excluded, excluded -> rejected.
  The rejection keeps `side` (contract 1.3): which image of a pair needs
  retaking, "left", "right" or "both", by the images' roles. Kept only for
  a record whose current images are a pair; on a record with one image it
  is ignored, and a rejection without it, or with any other value, is of the
  whole opening (side None). It does not limit the retake, which captures
  the pair again. A rejection that differs from the record's latest only in
  its side replaces it as any other change does.
* excluded: in_review -> excluded; from approved or rejected, through
  in_review; excluded stays excluded. No rejection is written and no image
  changes, its rotation corrections included. A later approval goes
  excluded -> approved. The decision's note, if any, is kept on the
  status change into excluded (record_status_changes.note); an approval
  keeps none. A note longer than REJECTION_COMMENT_MAX_LENGTH is skipped
  (`note_too_long`), as a rejection's is.
  No route sets or leaves excluded; the moves are in
  app.schemas.record.DECISION_TRANSITIONS, which only this path passes.
* Every transition goes through app.api.records._apply_status_change as a
  reviewer named `Fisqua: <decidedBy>`, so the history row names the
  reviewer and that the decision came from Fisqua.
* missing_page, with `side` "left" or "right": the record is marked as
  missing that side by app.api.records.mark_missing_page, the rule POST
  /records/{id}/missing-page applies: only a dual record (a single one is
  skipped, `missing_page_single_record`; a side other than those two is
  `invalid_side`), whose current image of that side, if any, is superseded.
  One already missing it is unchanged. A record in review or approved
  returns to captured, under the reviewer `Fisqua: <decidedBy>`; it is
  pending until it is captured into or closed. Counted as `missing_pages`.
  A closed record it reopens is listed in the report's `reopened`
  ({recordId, reason, note}, the closing it had), counted, and written to
  the system log as `missing_record_reopened` under that reviewer.
* Rotations: each current image of an approved or rejected record takes the correction
  the set gives it by captureId and role, in quarter-turns clockwise (1-3),
  or none when the set lists none for it. No file is touched.

A set also waits, unapplied and not stale, while a newer handover of the
volume is still on its way (an outbox row after the current one in
waiting_for_upload, ready, sending or failed): the records may already be
what that handover sends.

Skipped and reported, with nothing changed for that record: a record not in
the volume (or an id that is not one), a record that is `captured` (its
volume taken back, or it was retaken, or it was delivered as an open
missing record, which stays captured on the unit: the contract sends
missing_page only for openings with two images, and an open missing record
holds its volume, so Fisqua decides it only once it has been captured into
or closed and handed over again), a record whose current images are not
exactly those the decided manifest listed for it, compared image by image as
capture id, role and object key (`images_changed`: retaken since, or an
image of a pair removed, replaced or given the other role), a decision that is not approved,
rejected or excluded (`invalid_decision`), an exclusion with a reason
(`invalid_reason`), with rotations (`invalid_decision`) or with a note too
long (`note_too_long`), and a rejection that POST /records/{id}/reject would refuse
(checked with the same RecordRejectRequest): a reason not in
app.schemas.record.PREDEFINED_REJECTION_REASONS, `other` with no note, or a
note longer than REJECTION_COMMENT_MAX_LENGTH (`note_too_long`).
An unusable rotation is skipped on its own.

Requests (contract 1.9 §10.4), after the decisions, in the same
transaction: each of kind `missing_opening` makes placeholders after its
`afterRecordId`, wherever that record sits in the volume and whatever its
status, excluded included: `count` of them, or one when it is null, each
carrying the request's `expected`, `note` and `requestId`
(app.core.record_sequence.insert_placeholders), the records after it moved
up. Each is written to the system log as `missing_openings_marked`, with
who asked and when (requestedBy, requestedAt). A request whose `requestId`
a record of the unit already carries has been applied and is skipped
(`already_applied`). Also skipped, each with its reason in the report's
request_skips: a request that is not an object (`invalid_request`), one with
no requestId or one longer than 64 characters (`invalid_request_id`), a kind
other than missing_opening (`invalid_kind`), an afterRecordId that is not a
record of the volume (`not_in_volume`), a count that is not an integer from
1 to 50 (`invalid_count`), and an expected or note longer than 2,000
characters (`text_too_long`). Placeholders made are counted as
`placeholders`. When the set marked a page missing or made a placeholder,
and the volume holds no captured record other than open missing ones and
no record waiting for a retake, it is handed over again in the same
transaction (app.core.fisqua_outbox.hand_over_again_after_missing_change).

What applying did is kept on fisqua_status (decisions_report) for the
volume page, and written to the system log as `fisqua_decisions_applied`.

Version: 0.5.0
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core import fisqua_contract as fc

logger = logging.getLogger(__name__)

APPLIED_ACTION = "fisqua_decisions_applied"
PLACEHOLDERS_ACTION = "missing_openings_marked"
STALE_ACTION = "fisqua_decisions_stale"
ACTOR_PREFIX = "Fisqua"
_ID_LIMIT = 64


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _parse_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed


def _record_id(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _shown_id(value: Any):
    """The record id as the report shows it: the number, or the value as text, cut short."""
    parsed = _record_id(value)
    return parsed if parsed is not None else str(value)[:_ID_LIMIT]


PENDING = ("waiting_for_upload", "ready", "sending", "failed")


def current_manifest_id(db: Session, collection_id: int) -> Optional[str]:
    """The manifest id of the volume's newest delivered outbox row: its current handover."""
    row = _current_row(db, collection_id)
    return row[1] if row is not None else None


def _current_row(db: Session, collection_id: int):
    """(id, manifest id) of the volume's newest delivered outbox row, or None."""
    from app.models.fisqua import FisquaOutbox

    return (db.query(FisquaOutbox.id, FisquaOutbox.manifest_id)
            .filter(FisquaOutbox.collection_id == collection_id, FisquaOutbox.state == "delivered")
            .order_by(FisquaOutbox.id.desc())
            .first())


def _newer_pending(db: Session, collection_id: int, row_id: int) -> bool:
    """Whether a handover after the current one is still on its way: a newer row not yet delivered or ended."""
    from app.models.fisqua import FisquaOutbox

    return db.query(FisquaOutbox.id).filter(
        FisquaOutbox.collection_id == collection_id, FisquaOutbox.id > row_id,
        FisquaOutbox.state.in_(PENDING)).first() is not None


def _listed_captures(db: Session, row_id: int) -> dict:
    """{record id: the images the manifest listed for it}, from the manifest stored on the row.

    Each image as (captureId, role, objectKey). Both images of a dual
    capture share one captureId, so the capture id alone cannot tell a pair
    from what is left of it; the role and the image's own object key can.
    """
    from app.models.fisqua import FisquaOutbox

    manifest = db.query(FisquaOutbox.manifest).filter(FisquaOutbox.id == row_id).scalar() or {}
    listed = {}
    for volume in manifest.get("volumes") or []:
        for record in volume.get("records") or []:
            rid = _record_id(record.get("captuaRecordId"))
            if rid is not None:
                listed[rid] = {(i.get("captureId"), i.get("role"), i.get("objectKey"))
                               for i in record.get("images") or [] if isinstance(i, dict)}
    return listed


def _current_images(db: Session, records) -> dict:
    """{record id: its current images as (capture id, role, capture key without the tenant)}.

    The key is the image's offsite capture object's, relative to the tenant
    prefix as the manifest's objectKey is; an image with no offsite object
    has None, which no manifest entry matches.
    """
    from app.models.offsite_object import OffsiteObject

    images = [img for rec in records for img in rec.images if img.is_current]
    keys = {}
    ids = [img.id for img in images]
    for start in range(0, len(ids), 500):
        for image_id, key in (db.query(OffsiteObject.record_image_id, OffsiteObject.object_key)
                              .filter(OffsiteObject.record_image_id.in_(ids[start:start + 500]),
                                      OffsiteObject.kind == "capture")):
            keys[image_id] = key.split("/", 1)[1] if "/" in key else key
    out = {rec.id: set() for rec in records}
    for img in images:
        out[img.record_id].add((img.capture_id, img.role, keys.get(img.id)))
    return out


def _why_not(decision: dict) -> Optional[str]:
    """Why a decision cannot be applied, from its content alone; None when it can.

    Each kind of decision is checked by its own function. A rejection is
    checked by RecordRejectRequest, the request POST /records/{id}/reject
    validates a reviewer's rejection with: the reason one of
    PREDEFINED_REJECTION_REASONS, and `other` with a comment.
    """
    kind = decision.get(fc.F_DECISION)
    if kind == fc.DECISION_MISSING_PAGE:
        return _why_not_missing_page(decision)
    if kind == fc.DECISION_EXCLUDED:
        return _why_not_excluded(decision)
    if kind == fc.DECISION_REJECTED:
        return _why_not_rejected(decision)
    if kind == fc.DECISION_APPROVED:
        return None
    return "invalid_decision"


def _note_too_long(decision: dict) -> bool:
    from app.schemas.record import REJECTION_COMMENT_MAX_LENGTH

    note = decision.get(fc.F_NOTE)
    return isinstance(note, str) and len(note) > REJECTION_COMMENT_MAX_LENGTH


def _why_not_missing_page(decision: dict) -> Optional[str]:
    if decision.get(fc.F_SIDE) not in fc.MISSING_PAGE_SIDES:
        return "invalid_side"
    return "note_too_long" if _note_too_long(decision) else None


def _why_not_excluded(decision: dict) -> Optional[str]:
    # An exclusion carries no reason and no rotations (contract 1.6). Any
    # reason at all is refused; rotations arrive as a list, and an empty
    # one, or none, lists none.
    if decision.get(fc.F_REASON) is not None:
        return "invalid_reason"
    if decision.get(fc.F_ROTATIONS):
        return "invalid_decision"
    return "note_too_long" if _note_too_long(decision) else None


def _why_not_rejected(decision: dict) -> Optional[str]:
    from pydantic import ValidationError

    from app.schemas.record import PREDEFINED_REJECTION_REASONS, RecordRejectRequest

    reason = decision.get(fc.F_REASON)
    if reason not in PREDEFINED_REJECTION_REASONS:
        return "invalid_reason"
    if _note_too_long(decision):
        return "note_too_long"
    note = decision.get(fc.F_NOTE)
    try:
        RecordRejectRequest(predefined_reason=reason, comment=note if isinstance(note, str) else None)
    except ValidationError:
        return "other_without_note" if reason == "other" else "invalid_reason"
    return None


def _note(decision: dict) -> Optional[str]:
    note = decision.get(fc.F_NOTE)
    return note.strip() if isinstance(note, str) and note.strip() else None


def _actor(decision: dict) -> str:
    by = decision.get(fc.F_DECIDED_BY)
    name = by.strip() if isinstance(by, str) and by.strip() else ""
    return (f"{ACTOR_PREFIX}: {name}" if name else ACTOR_PREFIX)[:255]


def _side(rec, decision: dict) -> Optional[str]:
    """The image of a pair a rejection names (contract 1.3), or None for the whole opening.

    Only a record whose current images are a pair, one of each role, keeps
    it; Fisqua gives it only for such an opening, and a receiver ignores it
    on one with a single image.
    """
    side = decision.get(fc.F_SIDE)
    if not isinstance(side, str) or side not in fc.REJECTION_SIDES:
        return None
    roles = sorted(img.role for img in rec.images if img.is_current)
    return side if roles == ["left", "right"] else None


def _apply_one(db: Session, rec, decision: dict) -> str:
    """Move one record to Fisqua's decision. Returns approved, rejected, excluded or unchanged; raises HTTPException if refused."""
    from app.api.records import _apply_status_change, reject_locked_record
    from app.schemas.record import DECISION_TRANSITIONS

    actor = _actor(decision)
    reviewer = SimpleNamespace(role="reviewer", username=actor)
    if decision[fc.F_DECISION] == fc.DECISION_APPROVED:
        if rec.status == "approved":
            return "unchanged"
        if rec.status == "rejected":
            _apply_status_change(db, rec, "in_review", reviewer)
        _apply_status_change(db, rec, "approved", reviewer, DECISION_TRANSITIONS)
        return "approved"

    if decision[fc.F_DECISION] == fc.DECISION_EXCLUDED:
        if rec.status == "excluded":
            return "unchanged"
        if rec.status in ("approved", "rejected"):
            _apply_status_change(db, rec, "in_review", reviewer)
        _apply_status_change(db, rec, "excluded", reviewer, DECISION_TRANSITIONS, note=_note(decision))
        return "excluded"

    reason, note, side = decision[fc.F_REASON], _note(decision), _side(rec, decision)
    if rec.status == "rejected" and rec.rejections:
        latest = max(rec.rejections, key=lambda r: r.id)
        if (latest.predefined_reason, latest.comment, latest.rejected_by, latest.side) == (reason, note, actor, side):
            return "unchanged"
    if rec.status in ("approved", "rejected"):
        _apply_status_change(db, rec, "in_review", reviewer)
    reject_locked_record(db, rec, reason, note, actor, side)
    return "rejected"


def _apply_rotations(rec, decision: dict, report: dict) -> None:
    """Set each current image's rotation correction to the decision's, or clear it; report each one skipped."""
    current = {(img.capture_id, img.role): img for img in rec.images if img.is_current}
    wanted = {}
    rotations = decision.get(fc.F_ROTATIONS) or []
    if not isinstance(rotations, list):
        rotations = []
    for rotation in rotations:
        why = _why_not_rotation(rotation, current)
        if why is not None:
            report["counts"]["rotations_skipped"] += 1
            report["rotation_skips"].append({"captua_record_id": rec.id, "reason": why})
            continue
        wanted[(rotation.get(fc.F_CAPTURE_ID), rotation.get(fc.F_ROLE))] = rotation.get(fc.F_QUARTER_TURNS)
    for key, img in current.items():
        img.rotation_correction_quarter_turns = wanted.get(key)
    report["counts"]["rotations"] += len(wanted)


def _why_not_rotation(rotation: Any, current: dict) -> Optional[str]:
    """Why one rotation cannot be applied to the record's current images, by (capture id, role); None when it can."""
    if not isinstance(rotation, dict):
        return "invalid_quarter_turns"
    turns = rotation.get(fc.F_QUARTER_TURNS)
    if isinstance(turns, bool) or not isinstance(turns, int) or turns not in fc.QUARTER_TURNS:
        return "invalid_quarter_turns"
    role = rotation.get(fc.F_ROLE)
    if role not in fc.ROTATION_ROLES:
        return "invalid_role"
    if (rotation.get(fc.F_CAPTURE_ID), role) not in current:
        return "no_such_image"
    return None


def _lock_records(db: Session, ids: list) -> dict:
    """{id: record} for the records with these ids, with images and rejections, their rows locked in id order."""
    from app.models.record import Record

    from app.api.records import read_after_lock

    if not ids:
        return {}
    records = (db.query(Record)
               .filter(Record.id.in_(ids))
               .order_by(Record.id)
               .with_for_update(of=Record)
               .all())
    # The images and rejections the decisions are checked against, read by
    # statements issued once the locks are held (records.read_after_lock).
    read_after_lock(db, records, rejections=True)
    return {rec.id: rec for rec in records}


def _empty_report() -> dict:
    return {"counts": {"approved": 0, "rejected": 0, "excluded": 0, "unchanged": 0, "skipped": 0,
                       "rotations": 0, "rotations_skipped": 0, "missing_pages": 0, "placeholders": 0,
                       "requests_skipped": 0, "reopened": 0},
            "skipped": [], "rotation_skips": [], "request_skips": [], "reopened": []}


REOPENED_ACTION = "missing_record_reopened"


def _record_reopened(db: Session, rec, closed: tuple, actor: str, report: dict) -> None:
    """Note a closed record that a missing_page decision reopened: in the report and the system log."""
    from app.models.system_log import SystemLog

    reason, note = closed
    report["counts"]["reopened"] += 1
    report["reopened"].append({"recordId": rec.id, "reason": reason, "note": note})
    # In the transaction, not app.core.audit.log_event, which commits at once.
    db.add(SystemLog(
        level="INFO", category="activity", action=REOPENED_ACTION, actor=actor[:150],
        subject=rec.title[:300] if rec.title else None,
        detail=(f"record {rec.id} volume {rec.collection_id} was closed ({reason}) and misses "
                f"{rec.missing_side} again; note: {note}")[:500],
        created_at=datetime.now(timezone.utc),
    ))


MAX_REQUEST_COUNT = 50
MAX_TEXT = 2000
_REQUEST_ID_LIMIT = 64


def _request_why_not(db: Session, req: Any, volume_ids: set) -> Optional[str]:
    """Why a request cannot be applied; None when it can (module header)."""
    from app.models.record import Record

    if not isinstance(req, dict):
        return "invalid_request"
    rid = req.get(fc.F_REQUEST_ID)
    if not isinstance(rid, str) or not rid.strip() or len(rid) > _REQUEST_ID_LIMIT:
        return "invalid_request_id"
    if req.get(fc.F_REQUEST_KIND) != fc.REQUEST_MISSING_OPENING:
        return "invalid_kind"
    if _record_id(req.get(fc.F_AFTER_RECORD_ID)) not in volume_ids:
        return "not_in_volume"
    count = req.get(fc.F_COUNT)
    if count is not None and (isinstance(count, bool) or not isinstance(count, int)
                              or not 1 <= count <= MAX_REQUEST_COUNT):
        return "invalid_count"
    for key in (fc.F_EXPECTED, fc.F_NOTE):
        text = req.get(key)
        if isinstance(text, str) and len(text) > MAX_TEXT:
            return "text_too_long"
    if db.query(Record.id).filter(Record.missing_request_id == rid).first() is not None:
        return "already_applied"
    return None


def _text(req: dict, key: str) -> Optional[str]:
    value = req.get(key)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _apply_request(db: Session, collection, req: dict) -> list:
    """Make one request's placeholders and log them in the caller's transaction; return them."""
    from app.core import record_sequence
    from app.models.system_log import SystemLog

    rid = req[fc.F_REQUEST_ID]
    after = _record_id(req[fc.F_AFTER_RECORD_ID])
    count = req.get(fc.F_COUNT) or 1
    by = _text(req, fc.F_REQUESTED_BY)
    actor = (f"{ACTOR_PREFIX}: {by}" if by else ACTOR_PREFIX)[:255]
    made = record_sequence.insert_placeholders(
        db, collection.id, after, count, expected=_text(req, fc.F_EXPECTED), note=_text(req, fc.F_NOTE),
        request_id=rid, created_by=actor)
    requested_at = req.get(fc.F_REQUESTED_AT)
    # In the transaction, not app.core.audit.log_event, which commits at once.
    db.add(SystemLog(
        level="INFO", category="activity", action=PLACEHOLDERS_ACTION, actor=actor[:150],
        subject=collection.filename_stem[:300] if collection.filename_stem else None,
        detail=(f"volume {collection.id} after {after} count={count} requestId={rid} "
                f"requestedBy={by} requestedAt={requested_at if isinstance(requested_at, str) else None} "
                f"records={[r.id for r in made]}")[:500],
        created_at=datetime.now(timezone.utc),
    ))
    return made


def apply_decisions(db: Session, collection_id: int, body: Any, now: Optional[datetime] = None) -> dict:
    """Apply one decisions set to a volume (module header). Commits. Returns what it did.

    Statuses: "applied", "already_applied", "stale" (for another manifest),
    "pending_handover" (a newer handover of the volume is not yet
    delivered; nothing applied, read again next tick), "invalid" (no
    decisionsId or no records list), "error" (rolled back). A set that is
    neither applied already, nor for later (_not_applied_now), is applied
    under the records' locks by _apply_set, and logged (_log_applied).
    """
    from app.models.collection import Collection

    now = now or _now()
    if not isinstance(body, dict) or not isinstance(body.get(fc.F_DECISIONS_ID), str) \
            or not isinstance(body.get(fc.F_RECORDS), list):
        return {"status": "invalid"}
    decisions_id = body[fc.F_DECISIONS_ID][:255]
    status = _status_row(db, collection_id, now)
    if status.decisions_id == decisions_id:
        db.rollback()
        return {"status": "already_applied", "decisions_id": decisions_id}

    collection = db.get(Collection, collection_id)
    stem = collection.filename_stem if collection is not None else None
    current_row = _current_row(db, collection_id)
    not_now = _not_applied_now(db, status, collection_id, stem, decisions_id, body, current_row)
    if not_now is not None:
        return not_now

    decisions = [d for d in body[fc.F_RECORDS] if isinstance(d, dict)]
    requests = body.get(fc.F_REQUESTS)
    the_set = _Set(
        decisions_id=decisions_id, body=body, row_id=current_row[0], manifest_id=current_row[1],
        report=_empty_report(), listed=_listed_captures(db, current_row[0]), decisions=decisions,
        requests=requests if isinstance(requests, list) else [],
        ids=sorted({i for i in (_record_id(d.get(fc.F_CAPTUA_RECORD_ID)) for d in decisions) if i is not None}))
    try:
        waiting = _apply_set(db, collection, collection_id, status, the_set, now)
        if waiting is not None:
            return waiting
    except Exception:
        db.rollback()
        logger.exception("Applying Fisqua decisions %s to volume %s raised", decisions_id, collection_id)
        return {"status": "error", "decisions_id": decisions_id}
    _log_applied(db, stem, decisions_id, collection_id, the_set.report)
    return {"status": "applied", "decisions_id": decisions_id, **the_set.report}


@dataclass
class _Set:
    """One decisions set to apply, against the volume's current delivered manifest (row id and manifest id).

    `listed` is that manifest's images by record (_listed_captures); `ids`
    the record ids the decisions name, sorted; `report` what applying the
    set did, filled as it goes (_empty_report).
    """

    decisions_id: str
    body: dict
    row_id: int
    manifest_id: str
    report: dict
    listed: dict
    decisions: list
    requests: list
    ids: list


def _status_row(db: Session, collection_id: int, now: datetime):
    """The volume's fisqua_status row, added to the session when there is none yet."""
    from app.models.fisqua import FisquaStatus

    status = db.get(FisquaStatus, collection_id)
    if status is None:
        status = FisquaStatus(collection_id=collection_id, status_checked_at=now)
        db.add(status)
    return status


def _not_applied_now(db: Session, status, collection_id: int, stem: Optional[str], decisions_id: str, body: dict,
                     current_row) -> Optional[dict]:
    """What a set not to be applied now answers: pending_handover, or stale (recorded and logged); None otherwise."""
    from app.core import audit

    current = current_row[1] if current_row is not None else None
    if current is not None and body.get(fc.F_MANIFEST_ID) == current \
            and _newer_pending(db, collection_id, current_row[0]):
        # A later handover is on its way: the records may already be what
        # it sends, not what this set decided. Not stale, since that
        # handover may yet be withdrawn or refused; read again next tick.
        db.rollback()
        logger.info("Fisqua decisions %s for volume %s wait: a newer handover is not yet delivered",
                    decisions_id, collection_id)
        return {"status": "pending_handover", "decisions_id": decisions_id}
    if current is None or body.get(fc.F_MANIFEST_ID) != current:
        status.decisions_stale_id = decisions_id
        db.commit()
        logger.info("Fisqua decisions %s for volume %s are for manifest %r, not the current %r; not applied",
                    decisions_id, collection_id, body.get(fc.F_MANIFEST_ID), current)
        audit.log_event(db, level="INFO", category="activity", action=STALE_ACTION, subject=stem,
                        detail=f"volume {collection_id} decisions={decisions_id} for another manifest")
        return {"status": "stale", "decisions_id": decisions_id}
    return None


def _apply_set(db: Session, collection, collection_id: int, status, the_set: _Set, now: datetime) -> Optional[dict]:
    """Apply the set under the records' locks and commit it; the pending_handover answer when it has to wait.

    The decisions first (_apply_decision), then the requests'
    placeholders, then, when either changed a missing record, the volume's
    new handover, then the set is recorded on the status row.
    """
    records, volume_ids = _take_locks(db, collection_id, status, the_set)
    # Again, under the locks: a promotion may have committed while the
    # locks were awaited. A promotion locks every record of the volume, so
    # it waits for these locks and commits only after this set does; nor
    # can anything else change these records' images, since a retake takes
    # the record lock (app.api.cameras, through records._locked_record). The images
    # check below reads the records as locked, so a decision is never
    # applied to images other than those it decided.
    relocked = _current_row(db, collection_id)
    if relocked is None or relocked[0] != the_set.row_id or _newer_pending(db, collection_id, the_set.row_id):
        db.rollback()
        logger.info("Fisqua decisions %s for volume %s wait: a newer handover came while the "
                    "records were being locked", the_set.decisions_id, collection_id)
        return {"status": "pending_handover", "decisions_id": the_set.decisions_id}
    current_images = _current_images(db, records.values())
    for decision in the_set.decisions:
        _apply_decision(db, decision, records, collection_id, the_set, current_images)
    report = the_set.report
    if the_set.requests:
        db.flush()
        _apply_requests(db, collection, the_set.requests, volume_ids, report)

    if report["counts"]["missing_pages"] or report["counts"]["placeholders"]:
        # After every lock this set takes, as promotion queues its handover (contract 1.9 §10.4).
        from app.core.fisqua_outbox import hand_over_again_after_missing_change
        hand_over_again_after_missing_change(db, collection_id)

    status.decisions_id = the_set.decisions_id
    status.decisions_decided_at = _parse_time(the_set.body.get(fc.F_DECIDED_AT))
    status.decisions_applied_at = now
    status.decisions_manifest_id = the_set.manifest_id
    status.decisions_report = report
    status.decisions_stale_id = None
    db.commit()
    return None


def _take_locks(db: Session, collection_id: int, status, the_set: _Set) -> tuple:
    """({id: record} locked, the volume's record ids) for the set; the volume's ids are empty without requests.

    A set with requests locks the volume's records, then its row, first
    (record_sequence.lock_volume_records), and drops a decided record
    outside it; one with a missing_page decision and no requests takes the
    volume's row after the records it decides.
    """
    volume_ids: set = set()
    ids = the_set.ids
    if the_set.requests:
        # Placeholders rewrite the volume's order: its records, then its
        # row (module header). A decided record outside it is skipped as
        # not_in_volume, so it is not locked after the row.
        from app.core import record_sequence
        _, volume_records = record_sequence.lock_volume_records(db, collection_id)
        if status not in db:
            # A retry inside the locks rolled back, dropping a new status row.
            db.add(status)
        volume_ids = {r.id for r in volume_records}
        ids = [i for i in ids if i in volume_ids]
    records = _lock_records(db, ids)
    if not the_set.requests and any(d.get(fc.F_DECISION) == fc.DECISION_MISSING_PAGE for d in the_set.decisions):
        # The volume's row, FOR UPDATE, before any status change, as
        # recapture_turn.lock_rescan_volumes takes it: a status-history row
        # takes FOR KEY SHARE on it, and the handover check would upgrade
        # that lock. A set with requests holds the row already
        # (lock_volume_records, above), in the same order.
        from app.core import volume_stem
        volume_stem.locked_volume_query(db, collection_id).first()
    return records, volume_ids


def _skip(report: dict, raw: Any, why: str) -> None:
    report["counts"]["skipped"] += 1
    report["skipped"].append({"captua_record_id": _shown_id(raw), "reason": why})


def _apply_decision(db: Session, decision: dict, records: dict, collection_id: int, the_set: _Set,
                    current_images: dict) -> None:
    """Apply one record's decision, its rotations included, or report why it was skipped."""
    report = the_set.report
    raw = decision.get(fc.F_CAPTUA_RECORD_ID)
    rec = records.get(_record_id(raw))
    why = _why_skipped(rec, decision, collection_id, the_set.listed, current_images)
    if why is not None:
        _skip(report, raw, why)
        return
    if decision[fc.F_DECISION] == fc.DECISION_MISSING_PAGE:
        _apply_missing_page(db, rec, decision, raw, report)
        return
    # Every transition _apply_one takes is in DECISION_TRANSITIONS (or,
    # for a rejection, the in_review step before it in
    # STATUS_TRANSITIONS) for a reviewer, from the statuses checked above, so none is refused
    # part-way; the guard is for a table changed later.
    try:
        outcome = _apply_one(db, rec, decision)
    except HTTPException:
        _skip(report, raw, "transition_refused")
        return
    report["counts"][outcome] += 1
    # An exclusion has no rotations, and leaves the images as they are.
    if decision[fc.F_DECISION] != fc.DECISION_EXCLUDED:
        _apply_rotations(rec, decision, report)


def _why_skipped(rec, decision: dict, collection_id: int, listed: dict, current_images: dict) -> Optional[str]:
    """Why a decision is skipped before it is applied: not the volume's, not applicable, captured, or retaken."""
    if rec is None or rec.collection_id != collection_id:
        return "not_in_volume"
    why = _why_not(decision)
    if why is not None:
        return why
    if rec.status == "captured":
        return "captured"
    # The decision is about the images Fisqua was sent, image by
    # image. A record retaken since, or one that lost, gained or
    # swapped an image of its pair, has others, and the decision is
    # not theirs.
    if rec.id not in listed or current_images[rec.id] != listed[rec.id]:
        return "images_changed"
    return None


def _apply_missing_page(db: Session, rec, decision: dict, raw: Any, report: dict) -> None:
    """Mark the page a missing_page decision names, reopening a closed record; or report why it was skipped."""
    from app.api.records import mark_missing_page, missing_page_refusal

    refusal = missing_page_refusal(rec, decision[fc.F_SIDE])
    if refusal is not None:
        _skip(report, raw, refusal)
        return
    closed = (rec.closed_reason, rec.closed_note) \
        if rec.missing_side not in (decision[fc.F_SIDE], "both") else (None, None)
    changed = mark_missing_page(db, rec, decision[fc.F_SIDE], _note(decision), _actor(decision))
    report["counts"]["missing_pages" if changed else "unchanged"] += 1
    if closed[0] is not None:
        _record_reopened(db, rec, closed, _actor(decision), report)


def _apply_requests(db: Session, collection, requests: list, volume_ids: set, report: dict) -> None:
    """Make each applicable request's placeholders (_apply_request); report each one skipped."""
    for req in requests:
        why = _request_why_not(db, req, volume_ids)
        if why is not None:
            raw_id = req.get(fc.F_REQUEST_ID) if isinstance(req, dict) else None
            report["counts"]["requests_skipped"] += 1
            report["request_skips"].append({
                "request_id": raw_id[:_REQUEST_ID_LIMIT] if isinstance(raw_id, str) else None,
                "reason": why})
            continue
        report["counts"]["placeholders"] += len(_apply_request(db, collection, req))


def _log_applied(db: Session, stem: Optional[str], decisions_id: str, collection_id: int, report: dict) -> None:
    """One line for the journal and one entry in the system log for a set applied, with its counts."""
    from app.core import audit

    c = report["counts"]
    logger.info("Fisqua decisions %s applied to volume %s: approved=%s rejected=%s excluded=%s unchanged=%s "
                "skipped=%s rotations=%s rotations_skipped=%s missing_pages=%s placeholders=%s "
                "requests_skipped=%s reopened=%s", decisions_id, collection_id, c["approved"],
                c["rejected"], c["excluded"], c["unchanged"], c["skipped"], c["rotations"], c["rotations_skipped"],
                c["missing_pages"], c["placeholders"], c["requests_skipped"], c["reopened"])
    audit.log_event(db, level="INFO", category="activity", action=APPLIED_ACTION, subject=stem,
                    detail=(f"volume {collection_id} decisions={decisions_id} approved={c['approved']} "
                            f"rejected={c['rejected']} excluded={c['excluded']} unchanged={c['unchanged']} "
                            f"skipped={c['skipped']} "
                            f"rotations={c['rotations']} rotations_skipped={c['rotations_skipped']} "
                            f"missing_pages={c['missing_pages']} placeholders={c['placeholders']} "
                            f"requests_skipped={c['requests_skipped']} reopened={c['reopened']}"))


def decisions_state(status) -> Optional[dict]:
    """The `decisions` object of the volume's fisqua state, or None when no set has been seen."""
    if status is None or (status.decisions_id is None and status.decisions_stale_id is None):
        return None
    report = status.decisions_report or {}
    return {
        "decisions_id": status.decisions_id,
        "decided_at": status.decisions_decided_at,
        "applied_at": status.decisions_applied_at,
        "manifest_id": status.decisions_manifest_id,
        "counts": report.get("counts"),
        "skipped": report.get("skipped", []),
        "rotation_skips": report.get("rotation_skips", []),
        "request_skips": report.get("request_skips", []),
        "reopened": report.get("reopened", []),
        # The last set Fisqua offered was for another manifest, and was not applied.
        "stale": status.decisions_stale_id is not None,
    }
