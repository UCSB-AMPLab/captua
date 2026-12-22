"""
This module deals with the Fisqua outbox's send pass (run_fisqua_outbox): the
promotion of a waiting row to ready once its volume is received, the send of
each due row and what each answer makes of it (delivered, refused, failed),
the version stop's retest (_retest_version_stop), and the hand-over again of
the volumes refused for version once a stop clears.

The rows, the transport, the configuration stop, the call budget and the
step lock are app.core.fisqua_outbox's, and this module reads each of them
there. Its log lines carry the logger name app.core.fisqua_outbox, so the
outbox writes under one name whichever module holds the code.

Its tests are in backend/tests/unit (test_fisqua_outbox.py,
test_fisqua_outbox_trace.py, test_fisqua_http.py,
test_version_stop_volume_lock.py); run them with pytest from backend/.

Version: 0.5.0
"""

import logging
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from app.core import fisqua_contract as fc
from app.core import fisqua_outbox, offsite_hold
from app.core.fisqua_outbox import (
    FisquaTransport,
    NullTransport,
    TransportResult,
    _current_stop,
    _end_send,
    _move,
    _naive,
    _note_retest,
    _now,
    _parse_stop_time,
    _rebuild_unsent,
    _redacted,
    _reference_problem,
    _retest_interval,
    _step_lock,
    close_transport,
    retry_delay,
    scrub,
)

logger = logging.getLogger("app.core.fisqua_outbox")


@dataclass
class _Run:
    status: str = "done"
    promoted: int = 0
    not_exportable: int = 0
    delivered: int = 0
    refused: int = 0
    failed: int = 0
    waiting: int = 0

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def _kept_now(db: Session, volume_id: int) -> bool:
    """Whether the volume is kept on the unit, read with its row FOR SHARE in a new transaction (NEH-320).

    Taken just before a waiting row is moved out of waiting_for_upload; the
    move's commit ends the lock. A keep (app.core.kept_volumes.keep, which
    takes the volume FOR NO KEY UPDATE) either committed before this read
    and is seen, or waits for the move's commit and then finds the row moved
    (a manifest on its way, so the keep is refused as already_left_unit).
    One volume row only, taken before the outbox row's update, so it
    cannot close a cycle with the lockers in kept_volumes' "Lock order".
    A volume deleted meanwhile counts as kept: nothing is moved.
    """
    from app.models.volume import Volume

    kept = (db.query(Volume.kept_on_unit).filter(Volume.id == volume_id)
            .with_for_update(read=True).first())
    return kept is None or bool(kept.kept_on_unit)


def _promote(db: Session, row, result: _Run) -> None:
    """Move a waiting row to ready (or refused, when not exportable) once its volume's files are offsite.

    A kept volume's row waits, and so does one an unfinished adoption's
    journal names (app.core.adopt_journal), read under the build's hold. The
    flag is read first without a lock and,
    after the manifest is built and that read transaction ended, again with
    the volume's row FOR SHARE before each move out of waiting_for_upload
    (_kept_now), so a keep committed while the manifest was built leaves
    the row waiting.
    """
    from app.core import capture_manifest
    from app.models.volume import Volume

    volume = db.get(Volume, row.volume_id)
    if volume is None:
        return
    if _waits_for_its_files(db, volume):
        result.waiting += 1
        return
    problem = _reference_problem(volume)
    if problem is not None:
        db.rollback()
        _refuse_not_exportable(db, row, volume, [problem], problem["message"],
                               "reference_code_differs", result)
        return
    try:
        doc = _build_under_hold(db, row, volume)
    except capture_manifest.ManifestRefused as exc:
        db.rollback()
        _refuse_not_exportable(db, row, volume, [p.as_dict() for p in exc.problems], scrub(exc.message),
                               ", ".join(p.rule for p in exc.problems), result)
        return
    if doc is None:
        result.waiting += 1
        return
    db.rollback()  # end the build's read transaction
    if _kept_now(db, row.volume_id):
        db.rollback()
        result.waiting += 1
        return
    sent_ref = (doc.get("volumes") or [{}])[0].get("externalId")
    if _move(db, row.id, "waiting_for_upload", state="ready", manifest=doc,
             reference_code=sent_ref[:255] if isinstance(sent_ref, str) and sent_ref else None):
        result.promoted += 1


def _waits_for_its_files(db: Session, volume) -> bool:
    """Whether the volume's row waits: kept on the unit, or with objects not yet verified in the bucket."""
    from app.core.image_upload_status import volume_upload_state

    if volume.kept_on_unit:
        # Kept on the unit (app.core.kept_volumes): the row waits, whatever the volume's state.
        return True
    state = volume_upload_state(db, volume)
    return state["uploadable"] and not state["received"]


def _build_under_hold(db: Session, row, volume) -> Optional[dict]:
    """The volume's manifest under the row's id, built under export_jobs.hold_for_reading; None when it waits.

    It waits while an adoption holds the volume or its journal names it,
    and while its colour card shots are still being uploaded; each is
    rolled back first. ManifestRefused, for a volume the builder refuses,
    is raised once the hold is let go.
    """
    from app.core import capture_manifest
    from app.core.adopt_journal import journal_names_volume
    from app.core.export_jobs import FilesChanging, export_jobs

    manifest_uuid = uuid.UUID(row.manifest_id)
    try:
        with export_jobs.hold_for_reading([volume.id]):
            # Under the hold an adoption's own hold excludes: while an adoption runs this read is refused
            # (FilesChanging), and one that returned with its journal kept is seen here, so no manifest is
            # built from rows and files its startup recovery has still to finish or undo.
            if journal_names_volume(volume.id):
                db.rollback()
                return None
            return capture_manifest.build_capture_manifest(db, volume, new_id=lambda: manifest_uuid)
    except FilesChanging:
        db.rollback()
        return None
    except capture_manifest.CalibrationWaiting:
        # Its colour card shots are still being uploaded: the evaluation that
        # builds the manifest is the one that holds it (colour_card_manifest.evaluate).
        db.rollback()
        return None


def _refuse_not_exportable(db: Session, row, volume, problems: list, last_error: str, rules: str,
                           result: _Run) -> None:
    """Refuse a waiting row as not_exportable, with `problems`, unless the volume was kept meanwhile (_kept_now)."""
    if _kept_now(db, row.volume_id):
        db.rollback()
        result.waiting += 1
        return
    if _move(db, row.id, "waiting_for_upload", state="refused", refusal="not_exportable",
             problems=problems, last_error=last_error):
        result.not_exportable += 1
        logger.warning("Fisqua manifest %s for volume %s is not exportable: %s",
                       row.manifest_id, volume.id, rules)


def _keep_status(db: Session, volume_id: int, manifest_id: Optional[str], state: Optional[str],
                 entered_at: Optional[datetime], problems: Any, now: datetime, *,
                 published_manifest_id: Optional[str] = None) -> bool:
    """Keep Fisqua's latest word on a volume. Commits. True when its manifest, state or problems changed.

    `published_manifest_id`, when given, is recorded as the manifest Fisqua
    published (fisqua_status.published_manifest_id), in the same commit as
    the state; without it the recorded one is left as it is.
    """
    from app.models.fisqua import FisquaStatus

    status = db.get(FisquaStatus, volume_id)
    changed = status is None or (status.manifest_id, status.status, status.problems) != (manifest_id, state, problems)
    if status is None:
        status = FisquaStatus(volume_id=volume_id, status_checked_at=now)
        db.add(status)
    status.manifest_id = manifest_id
    status.status = state
    status.status_at = _naive(entered_at)
    status.status_checked_at = now
    status.problems = problems
    if published_manifest_id is not None:
        status.published_manifest_id = published_manifest_id
    db.commit()
    return changed


OBJECT_MISSING_ACTION = "fisqua_object_missing"


def _log_object_missing(db: Session, row, problems: Any) -> None:
    """An incident, logged at ERR: Fisqua did not find objects this unit had verified in the bucket (§9.2)."""
    from app.core import audit

    missing = [p for p in problems or [] if isinstance(p, dict) and p.get(fc.F_RULE) == fc.RULE_OBJECT_MISSING]
    if not missing:
        return
    keys = [f"{p.get(fc.F_OBJECT_KEY)} ({p.get(fc.F_KIND)})" for p in missing]
    logger.error("Fisqua found %s object(s) of manifest %s missing from the masters bucket, which this unit "
                 "had verified: %s", len(missing), row.manifest_id, ", ".join(keys))
    audit.log_event(db, level="ERR", category="system", action=OBJECT_MISSING_ACTION, subject=row.stem,
                    detail=scrub(f"manifest {row.manifest_id} missing={len(missing)} keys: " + ", ".join(keys)))


def _version_refusal(problems: Any) -> bool:
    """Whether a refusal's problems include a rule meaning Fisqua cannot read this software's manifests."""
    return any(isinstance(p, dict) and p.get(fc.F_RULE) in fc.VERSION_RULES for p in problems or [])


def _resend_version_refusals(db: Session) -> int:
    """Hand over again, under a new manifest id, each volume whose newest manifest was refused for version.

    Run only while no stop is recorded, so after the update that cleared it.
    Fisqua replays a stored refusal for the same id, hence the new one. Only
    a volume whose newest outbox row is that refusal, and which has no
    captured record, is handed over again: a newer row means a later
    handover already stands for it, and a captured record means it was taken
    back or is being captured, and its next handover will be sent. Returns
    how many were handed over again.
    """
    again = 0
    for row, _ in _version_refused_volumes(db):
        volume = _lock_version_refused(db, row.volume_id, row.id)
        if volume is None:
            continue
        fisqua_outbox.enqueue_handover(db, volume)
        db.commit()
        again += 1
        logger.info("Volume %s handed to Fisqua again under a new manifest id after a version refusal",
                    row.volume_id)
    return again


def _version_refused_volumes(db: Session) -> list:
    """[(refused row, volume)], oldest row first, for each volume _resend_version_refusals would hand over again."""
    from sqlalchemy import func

    from app.models.volume import Volume
    from app.models.fisqua import FisquaOutbox

    newest = (db.query(FisquaOutbox.volume_id, func.max(FisquaOutbox.id))
              .group_by(FisquaOutbox.volume_id).subquery())
    rows = (db.query(FisquaOutbox)
            .join(newest, FisquaOutbox.id == newest.c[1])
            .filter(FisquaOutbox.state == "refused", FisquaOutbox.refusal == "fisqua")
            .order_by(FisquaOutbox.id).all())
    found = []
    for row in rows:
        if not _version_refusal(row.problems):
            continue
        volume = db.get(Volume, row.volume_id)
        if _holds_captured(db, row.volume_id) or volume is None:
            continue
        found.append((row, volume))
    return found


def _holds_captured(db: Session, volume_id: int) -> bool:
    """Whether the volume holds a captured record other than an open missing one.

    An open missing record (a page or an opening never captured, and not
    closed) stays captured on the unit until it is captured into or closed,
    and the manifest lists it as missing (capture_manifest), so it does not
    hold the volume back. A closed one is promoted like any record, so while
    it is captured it does.
    """
    from app.core.recapture_turn import open_missing_clause
    from app.models.record import Record

    return db.query(Record.id).filter(Record.volume_id == volume_id,
                                      Record.status == "captured",
                                      ~open_missing_clause()).first() is not None


def _lock_version_refused(db: Session, volume_id: int, row_id: int):
    """The volume FOR UPDATE, if row_id is still its newest row and it still qualifies; else None, after a rollback.

    _version_refused_volumes chose the volume without a lock. A handover
    takes the volume's row before its outbox rows
    (app.core.volume_stem.locked_volume_query), and enqueue_handover then
    updates those rows and inserts one whose key takes the volume's row FOR
    KEY SHARE; taken in this order here too, the two cannot deadlock. Under
    the lock the choice is made again: the volume's newest outbox row is
    still that version refusal, and it holds no captured record other than
    open missing ones. A handover or a capture committed since the choice
    stands for the volume instead, so it is skipped.
    """
    from sqlalchemy import func

    from app.core import volume_stem
    from app.models.fisqua import FisquaOutbox

    volume = volume_stem.locked_volume_query(db, volume_id).first()
    newest = None
    if volume is not None:
        newest_id = (db.query(func.max(FisquaOutbox.id))
                     .filter(FisquaOutbox.volume_id == volume_id).scalar())
        newest = (db.query(FisquaOutbox.state, FisquaOutbox.refusal, FisquaOutbox.problems)
                  .filter(FisquaOutbox.id == newest_id).first() if newest_id == row_id else None)
    if (newest is None or newest.state != "refused" or newest.refusal != "fisqua"
            or not _version_refusal(newest.problems) or _holds_captured(db, volume_id)):
        db.rollback()
        return None
    return volume


def _retest_candidates(db: Session, retest_row: Optional[int]) -> list:
    """What a version stop's retest may send, in the order it tries them: [(kind, row id, volume or None)].

    First the row the last retest sent, if its answer was lost or it failed
    in transit (`failed` or `ready`): it is sent again under its id, as any
    retry is. Then, oldest row first, a `ready` row never attempted (built
    under the stopped software, and only by a retest), a `waiting_for_upload`
    row, and a volume whose newest manifest was refused for version
    (_version_refused_volumes), which would be handed over again under a new
    id. A `failed` row of another send is left for after the stop: it may
    hold a manifest built by older software.
    """
    from app.models.fisqua import FisquaOutbox

    first = []
    if retest_row is not None:
        state = db.query(FisquaOutbox.state).filter(FisquaOutbox.id == retest_row).scalar()
        if state in ("ready", "failed"):
            first.append(("send", retest_row, None))
    rest = [("send" if state == "ready" else "build", row_id, None)
            for row_id, state in (db.query(FisquaOutbox.id, FisquaOutbox.state)
                                  .filter(((FisquaOutbox.state == "ready") & (FisquaOutbox.attempts == 0))
                                          | (FisquaOutbox.state == "waiting_for_upload"))
                                  .all())
            if row_id != retest_row]
    rest.extend(("hand_over", row.id, volume) for row, volume in _version_refused_volumes(db))
    return first + sorted(rest, key=lambda item: item[1])


def _retest_read(state: Optional[str], problems: Any) -> bool:
    """Whether a retest row's outcome shows Fisqua read its manifest: accepted, or refused for something else."""
    return state == "delivered" or (state == "refused" and not _version_refusal(problems))


def _retest_cleared(fingerprint: str, manifest_id: str, state: str, result: "_Run") -> bool:
    """Remove the version stop after a retest Fisqua read, and say so in the journal. False if it was not removed."""
    if not fisqua_outbox._clear_version_stop(fingerprint):
        return False
    if state == "delivered":
        logger.info("Fisqua version stop retest: manifest %s accepted; the stop is cleared and sending "
                    "resumes", manifest_id)
    else:
        logger.info("Fisqua version stop retest: manifest %s refused for its content, not its version; "
                    "the stop is cleared and sending resumes", manifest_id)
    result.status = "done"
    return True


def _retest_version_stop(db: Session, transport, clock: Callable[[], datetime], result: "_Run",
                         stopping: Callable[[], bool]) -> bool:
    """Send one manifest while a version stop holds, once every _retest_interval. True when the stop cleared.

    Due CAPTUA_FISQUA_RETRY_MAX seconds after the stop was recorded or last
    retested, whichever is later. The manifest is the one a normal send
    would make: the first of _retest_candidates that is, or can now be,
    built (_promote) is claimed and sent by _send, after a call from the
    shared call_budget, under the step lock the pass holds. Its answer:

    * accepted, or refused for anything but version, envelope or shape
      (Fisqua read it): the stop is removed, and the pass goes on as after
      an update, handing over again the volumes refused for version;
    * refused for version, envelope or shape: _send records the stop again
      with this time, so the next retest is an interval later;
    * a transient failure: the stop holds; its row is sent again, under
      the same id, at the next retest;
    * a configuration error (token, not_found, redirect): _send records it
      in place of the version stop, as for any send.

    A retest whose answer was recorded on its row but whose stop was not
    then removed (the process ended between the two) is settled from the
    row first, with no call. A row that failed in transit waits for its own
    next_attempt_at too, so a Retry-After longer than the interval holds.
    With nothing to send, no call left in the budget, or a shutdown under
    way (`stopping`), nothing is sent and the time of the last retest is
    left as it was.
    """
    stop = _current_stop()
    if stop is None or stop.get("reason") != fc.VERSION_REASON or isinstance(transport, NullTransport):
        return False
    now = _naive(clock())
    fingerprint = stop["config_fingerprint"]
    retest_row = stop.get("retest_row")
    last = _last_retest(db, retest_row)
    if last is not None and _retest_read(last.state, last.problems):
        return _retest_cleared(fingerprint, last.manifest_id, last.state, result)
    if not _retest_due(stop, last, now) or stopping():
        return False
    row = _first_sendable(db, retest_row, result)
    if row is None or stopping():
        db.rollback()
        return False
    if not fisqua_outbox.call_budget.take():
        db.rollback()
        return False

    manifest_id, volume_id = row.manifest_id, row.volume_id
    logger.info("Fisqua version stop retest: sending manifest %s of volume %s", manifest_id, volume_id)
    _note_retest(fingerprint, now, row.id)
    _send(db, row, transport, clock, result)
    return _retest_answered(db, row.id, fingerprint, manifest_id, result)


def _last_retest(db: Session, retest_row: Optional[int]):
    """The manifest id, state, problems and next attempt of the row the last retest sent, or None."""
    from app.models.fisqua import FisquaOutbox

    if retest_row is None:
        return None
    last = (db.query(FisquaOutbox.manifest_id, FisquaOutbox.state, FisquaOutbox.problems,
                     FisquaOutbox.next_attempt_at)
            .filter(FisquaOutbox.id == retest_row).first())
    db.rollback()
    return last


def _retest_due(stop: dict, last, now: datetime) -> bool:
    """Whether a retest is due: an interval after the stop or the last retest, and after a failed row's next attempt."""
    since = [t for t in (_parse_stop_time(stop.get("at")), _parse_stop_time(stop.get("retest_at")))
             if t is not None]
    if since and now < max(since) + _retest_interval():
        return False
    return not (last is not None and last.state == "failed" and last.next_attempt_at is not None
                and _naive(last.next_attempt_at) > now)


def _first_sendable(db: Session, retest_row: Optional[int], result: "_Run"):
    """The first of _retest_candidates that is, or can now be, built and sent (`ready` or `failed`); None if none."""
    from app.models.fisqua import FisquaOutbox

    for kind, row_id, volume in _retest_candidates(db, retest_row):
        row_id = _built_candidate(db, kind, row_id, volume, result)
        if row_id is None:
            continue
        db.expire_all()
        candidate = db.get(FisquaOutbox, row_id)
        if candidate is not None and candidate.state in ("ready", "failed"):
            return candidate
        db.rollback()
    return None


def _built_candidate(db: Session, kind: str, row_id: int, volume, result: "_Run") -> Optional[int]:
    """The candidate's row once handed over again and built, as _retest_candidates names it; None to skip it.

    A `hand_over` volume is handed over again under a new row (when it
    still qualifies under its lock, _lock_version_refused), which is then
    built as a `build` row is: promoted (_promote) if it is still waiting.
    """
    from app.models.fisqua import FisquaOutbox

    if kind == "hand_over":
        volume = _lock_version_refused(db, volume.id, row_id)
        if volume is None:
            return None
        new = fisqua_outbox.enqueue_handover(db, volume)
        db.commit()
        if new is None:
            return None
        row_id, kind = new.id, "build"
    if kind == "build":
        waiting = db.get(FisquaOutbox, row_id)
        if waiting is None or waiting.state != "waiting_for_upload":
            db.rollback()
            return None
        _promote(db, waiting, result)
    return row_id


def _retest_answered(db: Session, row_id: int, fingerprint: str, manifest_id: str, result: "_Run") -> bool:
    """Settle the version stop from the retest row's answer, and say so in the journal. True when it cleared."""
    from app.models.fisqua import FisquaOutbox

    state, problems = (db.query(FisquaOutbox.state, FisquaOutbox.problems)
                       .filter(FisquaOutbox.id == row_id).one())
    db.rollback()
    after = _current_stop()
    wait = int(_retest_interval().total_seconds())

    if after is not None and after.get("reason") != fc.VERSION_REASON:
        logger.info("Fisqua version stop retest: manifest %s was answered with a configuration error (%s); "
                    "that stop replaces the version stop", manifest_id, after.get("reason"))
        return False
    if _retest_read(state, problems):
        return _retest_cleared(fingerprint, manifest_id, state, result)
    if state == "refused":
        logger.info("Fisqua version stop retest: manifest %s refused again for version; the stop holds and "
                    "the next retest is in %s s", manifest_id, wait)
        return False
    logger.info("Fisqua version stop retest: sending manifest %s failed; the stop holds and the next retest "
                "is in %s s", manifest_id, wait)
    return False


def _send(db: Session, row, transport, clock: Callable[[], datetime], result: _Run) -> bool:
    """Send one row. False when sending is to stop.

    Sending stops when Fisqua refuses the unit's configuration, or refuses the
    manifest for version, or the transport refuses it for the unit's mode.

    Times are read from `clock` when each thing happens: the attempt when the
    row is claimed, and every deadline from when the answer came, so a long
    send or a long pass neither shortens the backoff nor breaks a Retry-After.
    """
    from app.models.fisqua import FisquaOutbox

    attempts = row.attempts + 1
    if not _move(db, row.id, ("ready", "failed"), state="sending", attempts=attempts,
                 last_attempt_at=clock(), next_attempt_at=None):
        return True
    manifest = db.query(FisquaOutbox.manifest).filter(FisquaOutbox.id == row.id).scalar()
    answer = _ask(lambda: transport.send_manifest(manifest))
    now = _naive(clock())
    answer = _redacted(answer)

    if answer.outcome == "delivered":
        _record_delivered(db, row, answer, now, result)
        return True
    if answer.outcome == "off_in_this_mode":
        # The transport refused it for the unit's mode, and sent nothing: it
        # goes back to ready, without an attempt counted, and is sent once
        # the unit is back in fisqua mode.
        _end_send(db, row.id, state="ready", attempts=attempts - 1)
        result.status = "off_in_this_mode"
        return False
    if answer.outcome == "config_error":
        # Not this manifest's fault: it goes back to ready, to be sent as it
        # is once the configuration is changed.
        _end_send(db, row.id, state="ready", attempts=attempts - 1,
                  last_error=scrub(answer.error or "Fisqua refused this unit's configuration"))
        fisqua_outbox.record_config_error(answer.status_code, answer.reason, now)
        result.status = "config_error"
        return False
    if answer.outcome == "refused":
        return _record_refused(db, row, answer, now, result)
    _record_failed(db, row, answer, attempts, now, result)
    return True


def _ask(call: Callable[[], TransportResult]) -> TransportResult:
    """The transport's answer to `call`, or an `error` result naming what it raised."""
    try:
        return call()
    except Exception as exc:  # the transport is not trusted to classify every failure
        return TransportResult(outcome="error", error=f"{type(exc).__name__}: {exc}")


def _record_delivered(db: Session, row, answer: TransportResult, now: datetime, result: _Run) -> None:
    """A row Fisqua accepted: delivered, with Fisqua's word on the volume kept, unless it is no longer sending.

    The pass counts the delivery only when the row was moved to delivered.
    """
    if _move(db, row.id, "sending", state="delivered", delivered_at=now, response=answer.response,
             external_id=answer.external_id, last_error=None, cancel_requested=None):
        _keep_status(db, row.volume_id, row.manifest_id, answer.status, None, None, now)
        logger.info("Fisqua accepted manifest %s of volume %s: %s",
                    row.manifest_id, row.volume_id, answer.status or "no state given")
        result.delivered += 1


def _record_refused(db: Session, row, answer: TransportResult, now: datetime, result: _Run) -> bool:
    """A row Fisqua refused: refused for good. False when the refusal was for version, which stops the unit.

    The refusal is counted and logged, with its object-missing incident,
    only when the row was moved from sending to refused. A refusal for
    version stops the unit even when the row was no longer sending: it says
    that Fisqua cannot read the manifests this unit writes, which is true of
    the unit whatever became of the row.
    """
    if _move(db, row.id, "sending", state="refused", refusal="fisqua", response=answer.response,
             problems=answer.problems, last_error=scrub(answer.error) if answer.error else None,
             cancel_requested=None):
        result.refused += 1
        logger.warning("Fisqua refused manifest %s of volume %s", row.manifest_id, row.volume_id)
        _log_object_missing(db, row, answer.problems)
    if answer.status_code == 400 and _version_refusal(answer.problems):
        # Fisqua cannot read what this software writes: final for this
        # manifest, as the contract has it, and a stop for the unit, so
        # later handovers wait for an update instead of each being sent
        # and refused (_rebuild_unsent rebuilds those already built).
        fisqua_outbox.record_config_error(400, fc.VERSION_REASON, now)
        _rebuild_unsent(db)
        result.status = "config_error"
        return False
    return True


def _record_failed(db: Session, row, answer: TransportResult, attempts: int, now: datetime, result: _Run) -> None:
    """A row whose send failed in transit: failed, to be tried again after retry_delay or Fisqua's Retry-After."""
    error = scrub(answer.error or f"unexpected outcome {answer.outcome!r}")
    wait = retry_delay(attempts)
    if answer.retry_after is not None:
        wait = max(wait, timedelta(seconds=answer.retry_after))
    ended = _end_send(db, row.id, state="failed", last_error=error, response=answer.response,
                      next_attempt_at=now + wait)
    if ended == "failed":
        result.failed += 1
        logger.warning("Sending manifest %s of volume %s to Fisqua failed (attempt %s): %s",
                       row.manifest_id, row.volume_id, attempts, error)
    else:
        logger.info("Sending manifest %s of volume %s to Fisqua failed after it was %s; not retried",
                    row.manifest_id, row.volume_id, ended)


def run_fisqua_outbox(db: Session, *, transport: Optional[FisquaTransport] = None,
                      now: Optional[datetime] = None, stop: Optional[threading.Event] = None,
                      clock: Optional[Callable[[], datetime]] = None) -> dict:
    """One pass: recover, promote, send. Never raises; the caller gets counts and a status.

    Statuses: "rate_limited" (the shared call_budget was spent: the rest is
    sent at a later pass), "disabled" (Fisqua not configured), "off_in_this_mode" (the
    unit is not in fisqua mode, app.core.unit_mode: nothing is promoted or sent), "held" (the offsite upload
    hold exists, app.core.offsite_hold: nothing is promoted or sent, and no
    call is made), "no_transport" (rows are promoted, nothing is sent), "config_error" (Fisqua refused the
    configuration: rows are promoted, nothing is sent until it changes), "done",
    "stopped", "error". The pass itself is _send_pass, under the step lock;
    a pass that ran to its end, or raised, is logged (_log_pass).
    """
    # Promotion is gated by the hold too: while the hold exists the one-time
    # commands are still completing the objects' state, and a volume can read
    # as received, or not exportable, on what they have not yet written.
    closed = _gated(db, "fisqua outbox")
    if closed is not None:
        return closed
    owned = transport is None
    transport = transport if transport is not None else fisqua_outbox.get_transport()
    try:
        clock = _pass_clock(now, clock)
        now = _naive(clock())
        result = _Run()
        stopping = _stopping(db, stop, result)
        with _step_lock:
            try:
                if not _send_pass(db, transport, clock, now, result, stopping):
                    return result.as_dict()
            except Exception:
                db.rollback()
                logger.exception("The Fisqua outbox step raised")
                result.status = "error"
        _log_pass(result)
        return result.as_dict()
    finally:
        if owned:
            close_transport(transport)


def _gated(db: Session, hold_name: str) -> Optional[dict]:
    """What a send pass or a poll answers, with no call, when it cannot run; None when it can.

    `disabled` when Fisqua is not configured; the unit mode's answer outside
    fisqua mode (app.core.unit_mode), where the link makes no call and the
    rows stay as they are; `held` while the offsite upload hold exists
    (app.core.offsite_hold), which names the pass `hold_name`.
    """
    if not fisqua_outbox.fisqua_configured():
        return {"status": "disabled"}
    from app.core import unit_mode

    if not unit_mode.link_on(db):
        return unit_mode.off(db)
    if offsite_hold.held(hold_name):
        return {"status": "held", "hold_file": str(offsite_hold.hold_file())}
    return None


def _pass_clock(now: Optional[datetime], clock: Optional[Callable[[], datetime]]) -> Callable[[], datetime]:
    """`clock`, else one that always answers `now`, else _now."""
    if clock is not None:
        return clock
    fixed = _naive(now)
    return (lambda: fixed) if fixed is not None else _now


def _stopping(db: Session, stop: Optional[threading.Event], result: _Run) -> Callable[[], bool]:
    """Whether the pass is to stop before its next row: a shutdown (`stop`), or a switch out of fisqua mode.

    The status it sets says which: `stopped`, or the unit mode's.
    """
    from app.core import unit_mode

    def stopping() -> bool:
        if stop is not None and stop.is_set():
            result.status = "stopped"
            return True
        # A switch out of fisqua mode stops the pass before the next row.
        if not unit_mode.link_on(db):
            result.status = unit_mode.OFF_STATUS
            return True
        return False

    return stopping


def _send_pass(db: Session, transport, clock: Callable[[], datetime], now: datetime, result: _Run,
               stopping: Callable[[], bool]) -> bool:
    """The pass under the step lock: recover, settle the stops, promote, send. False when it ended early.

    A pass that ends early (stopped, a stop that holds, no transport, a
    switch out of fisqua mode) is not logged.
    """
    from app.models.fisqua import FisquaOutbox

    _recover_interrupted(db, now)
    # Read the stop first: an update that cleared a version stop
    # leaves its retest row to be built again.
    fisqua_outbox.config_error()
    fisqua_outbox._rebuild_stale_retest(db)
    if not _stops_settled(db, transport, clock, result, stopping):
        return False
    for row in (db.query(FisquaOutbox).filter(FisquaOutbox.state == "waiting_for_upload")
                .order_by(FisquaOutbox.id).all()):
        if stopping():
            return False
        _promote(db, row, result)
    if isinstance(transport, NullTransport):
        result.status = "no_transport"
        return False
    if fisqua_outbox.config_error() is not None:
        result.status = "config_error"
        return False
    return _send_due(db, transport, clock, now, result, stopping)


def _recover_interrupted(db: Session, now: datetime) -> None:
    """Make every row left `sending` by a run that did not finish `failed`, due now.

    Only the send step sends, and one at a time, so a row found `sending`
    was left by a run that did not finish. Fisqua may or may not have it;
    it is sent again with the same manifest id, and Fisqua answers a
    repeated id with its original answer.
    """
    from app.models.fisqua import FisquaOutbox

    for (row_id,) in db.query(FisquaOutbox.id).filter(FisquaOutbox.state == "sending").all():
        _end_send(db, row_id, state="failed", next_attempt_at=now, last_error="interrupted while sending")


def _stops_settled(db: Session, transport, clock: Callable[[], datetime], result: _Run,
                   stopping: Callable[[], bool]) -> bool:
    """Whether the pass may go on past the unit's stop. False while a version stop holds.

    Under a version stop nothing is built under the software Fisqua could
    not read, but the one manifest of a retest, once an interval
    (_retest_version_stop); one that clears the stop lets the pass go on.
    With no stop left, the volumes refused for version are handed over again
    (_resend_version_refusals). The unit's stop is not `stop`: that is the
    caller's shutdown event, which `stopping` reads.
    """
    unit_stop = fisqua_outbox.config_error()
    if unit_stop is not None and unit_stop.get("reason") == fc.VERSION_REASON:
        if not _retest_version_stop(db, transport, clock, result, stopping):
            if result.status not in ("stopped", "off_in_this_mode"):
                result.status = "config_error"
            return False
        unit_stop = None
    if unit_stop is None:
        _resend_version_refusals(db)
    return True


def _send_due(db: Session, transport, clock: Callable[[], datetime], now: datetime, result: _Run,
              stopping: Callable[[], bool]) -> bool:
    """Send each `ready` row and each `failed` row now due, oldest first. False when the pass was stopped.

    At most MAX_SENDS_PER_PASS (the contract's calls a minute), each after a
    call from the shared call_budget; the rest are sent on the next pass.
    """
    from app.models.fisqua import FisquaOutbox

    due = (db.query(FisquaOutbox)
           .filter((FisquaOutbox.state == "ready")
                   | ((FisquaOutbox.state == "failed") & (FisquaOutbox.next_attempt_at <= now)))
           .order_by(FisquaOutbox.id).limit(fc.MAX_SENDS_PER_PASS).all())
    for row in due:
        if stopping():
            return False
        if not fisqua_outbox.call_budget.take():
            result.status = "rate_limited"
            break
        if not _send(db, row, transport, clock, result):
            break
    return True


def _log_pass(result: "_Run") -> None:
    """One line for the journal for a send pass that built, refused, sent or failed anything."""
    if not (result.promoted or result.not_exportable or result.delivered or result.refused or result.failed):
        return
    quiet = result.status in ("done", "stopped", "rate_limited") and not (result.refused or result.failed)
    logger.log(logging.INFO if quiet else logging.WARNING,
               "Fisqua outbox pass %s: promoted=%s not_exportable=%s delivered=%s refused=%s failed=%s waiting=%s",
               result.status, result.promoted, result.not_exportable, result.delivered, result.refused,
               result.failed, result.waiting)
