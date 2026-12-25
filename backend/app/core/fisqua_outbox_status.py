"""
This module deals with the Fisqua status poll (poll_fisqua_status): which
volumes are asked for (each volume not settled at every tick, and published
ones every hour and at the first tick after start), the status batches and
the decisions reads within a tick, the cursors that start each tick after the last reference asked for,
the scheduler that runs the poll and the queue sync every ten minutes
(FisquaStatusScheduler), and the outbox's state as the volume page and the
system page show it (volume_fisqua_state, unit_fisqua_summary).

The transport, the configuration stop and the call budget are
app.core.fisqua_outbox's, and this module reads each of them there. Its log
lines carry the logger name app.core.fisqua_outbox, so the outbox writes
under one name whichever module holds the code.

Its tests are in backend/tests/unit (test_fisqua_outbox.py,
test_fisqua_outbox_trace.py, test_fisqua_decisions.py, test_fisqua_http.py,
test_kept_on_unit.py, test_fisqua_published.py); run them with pytest from backend/.

Version: 0.5.0
"""

import logging
import threading
import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core import config, fisqua_outbox, offsite_hold
from app.core import fisqua_contract as fc
from app.core.fisqua_outbox import (
    FisquaTransport,
    NullTransport,
    _move,
    _naive,
    _now,
    _redacted,
    _step_lock,
    close_transport,
    fisqua_environment,
    scrub,
    token_invalid,
)
from app.core.fisqua_outbox_send import _ask, _gated, _keep_status
from app.core.scheduler_control import StoppableWorker

logger = logging.getLogger("app.core.fisqua_outbox")


OUTBOX_LISTED = 20

# The last reference a status batch asked for. The next poll starts after
# it, so when the budget cannot cover every batch in one tick the later
# references are asked for at the next tick instead of never.
_status_cursor: Optional[str] = None
# The same for decisions reads: the reference of the last set read. A set
# that keeps waiting (pending_handover) or failing goes behind the others at
# the next tick instead of taking the decisions calls every tick.
_decisions_cursor: Optional[str] = None
# The round of published volumes (contract §9.3): when it began, and the
# references of the round not asked for yet. None before the first poll of
# the process, so the first tick after the backend starts begins a round.
_published_round_at: Optional[datetime] = None
_published_owed: Optional[set] = None


# ---------------------------------------------------------------------------
# The status poll
# ---------------------------------------------------------------------------

SENT = ("delivered", "failed")


def _parse_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return _naive(datetime.fromisoformat(value.strip().replace("Z", "+00:00")))
    except ValueError:
        return None


def volumes_to_poll(db: Session) -> dict:
    """{reference code: (volume id, manifest id)} for every volume whose newest sent manifest is not settled.

    A row counts as sent once it is delivered, or once an attempt failed:
    Fisqua may have it, and a poll by reference recovers a lost answer. A
    volume with neither a recorded reference code nor a stem cannot be asked
    for. Settled means in a final state (fc.FINAL_STATES), or published
    (fc.STATE_PUBLISHED), for that manifest; published volumes are asked
    about on their own schedule (published_volumes_to_poll). One query,
    selecting only ids and names: the outbox keeps every manifest and answer
    a volume ever had, and none of them is needed to choose what to ask for.
    """
    return _poll_candidates(db, published=False)


def published_volumes_to_poll(db: Session) -> dict:
    """{reference code: (volume id, manifest id)} for every volume published for its newest sent manifest.

    Published is settled, not final (contract §9.3): a Fisqua admin can ask
    for a retake. These volumes are asked about once a round
    (_published_due), not at every tick. A volume with an offered decisions
    set not yet read is not here: volumes_to_poll has it.
    """
    return _poll_candidates(db, published=True)


def _poll_candidates(db: Session, *, published: bool) -> dict:
    from sqlalchemy import and_, func, not_, or_

    from app.models.volume import Volume
    from app.models.fisqua import FisquaOutbox, FisquaStatus

    newest = (db.query(FisquaOutbox.volume_id.label("volume_id"),
                       func.max(FisquaOutbox.id).label("row_id"))
              .filter(FisquaOutbox.state.in_(SENT), FisquaOutbox.attempts > 0)
              .group_by(FisquaOutbox.volume_id)
              .subquery())
    # COALESCE, so a status row with no state or no manifest id reads as not
    # settled rather than as NULL, which NOT would also drop.
    # A set offered and neither applied nor seen stale keeps the volume
    # polled whatever its state, so a fetch that failed is tried again.
    offered = FisquaStatus.decisions_offered_id
    unread = and_(offered.isnot(None),
                  offered != func.coalesce(FisquaStatus.decisions_id, ""),
                  offered != func.coalesce(FisquaStatus.decisions_stale_id, ""))
    state = func.coalesce(FisquaStatus.status, "")
    for_newest = func.coalesce(FisquaStatus.manifest_id, "") == FisquaOutbox.manifest_id
    final = and_(state.in_(fc.FINAL_STATES), for_newest, not_(unread))
    settled_published = and_(state == fc.STATE_PUBLISHED, for_newest, not_(unread))
    # The reference the newest sent manifest carried (fisqua_outbox.reference_code),
    # not the volume's code now: a first external_id set after the manifest
    # was sent under the stem would ask Fisqua for a volume it does not
    # know. A row without one falls back to the code as
    # capture_manifest.reference_code gives it.
    ref = func.coalesce(FisquaOutbox.reference_code,
                        func.nullif(func.trim(Volume.external_id), ""), Volume.filename_stem)
    query = (db.query(ref, Volume.id, FisquaOutbox.manifest_id)
             .select_from(newest)
             .join(FisquaOutbox, FisquaOutbox.id == newest.c.row_id)
             .join(Volume, Volume.id == newest.c.volume_id)
             .outerjoin(FisquaStatus, FisquaStatus.volume_id == newest.c.volume_id)
             .filter(ref.isnot(None)))
    if published:
        query = query.filter(FisquaStatus.volume_id.isnot(None), settled_published)
    else:
        query = query.filter(or_(FisquaStatus.volume_id.is_(None), not_(or_(final, settled_published))))
    return {ref: (cid, manifest_id) for ref, cid, manifest_id in query.all()}


def _published_due(now: datetime) -> bool:
    """Whether this tick asks about published volumes; begins a round when one is due.

    A round begins at the first tick of the process, and then at the first
    tick at least FISQUA_PUBLISHED_POLL_INTERVAL_SECONDS less one
    FISQUA_POLL_INTERVAL_SECONDS after the last one began (50 minutes by
    default), or after a clock that went back. Ticks come a little later
    than their interval each time, so a round due on the hour would wait for
    the tick after it; due one tick earlier, a round begins no later than
    about an hour after the last, even when ticks run slow. A round lasts until every published volume it found has been
    asked about and answered (_published_owed): one the call budget left
    out, or whose call failed, is asked about at the next tick, after the
    others under the cursor.
    """
    global _published_round_at, _published_owed
    due_after = (config.settings.FISQUA_PUBLISHED_POLL_INTERVAL_SECONDS
                 - config.settings.FISQUA_POLL_INTERVAL_SECONDS)
    if (_published_round_at is None or now < _published_round_at
            or (now - _published_round_at).total_seconds() >= due_after):
        _published_round_at = now
        _published_owed = None
        return True
    return bool(_published_owed)


def poll_fisqua_status(db: Session, *, transport: Optional[FisquaTransport] = None,
                       now: Optional[datetime] = None) -> dict:
    """Ask Fisqua for every volume not yet settled, and for published ones when due, in batches; keep each answer. Never raises.

    Answers "held", with no call, while the offsite upload hold exists
    (app.core.offsite_hold), and "off_in_this_mode", with no call, outside
    fisqua mode (app.core.unit_mode). The poll itself is _poll_step, under
    the step lock; a poll that ran to its end, or raised, is logged
    (_log_poll).
    """
    closed = _gated(db, "fisqua status poll")
    if closed is not None:
        return closed
    owned = transport is None
    transport = transport if transport is not None else fisqua_outbox.get_transport()
    try:
        if isinstance(transport, NullTransport):
            return {"status": "no_transport"}
        now = _naive(now) or _now()
        result = {"status": "done", "asked": 0, "calls": 0, "answered": 0, "changed": 0, "recovered": 0,
                  "decisions_fetched": 0, "decisions_applied": 0, "decisions_stale": 0}
        with _step_lock:
            try:
                ended = _poll_step(db, transport, now, result)
                if ended is not None:
                    return {**result, "status": ended}
            except Exception:
                db.rollback()
                logger.exception("The Fisqua status poll raised")
                result["status"] = "error"
        _log_poll(result)
        return result
    finally:
        if owned:
            close_transport(transport)


def _poll_step(db: Session, transport, now: datetime, result: dict) -> Optional[str]:
    """The poll under the step lock: status batches, then decisions reads. The status it ended early with, or None.

    A poll that ends early (a stop, a Retry-After still running, a switch
    out of fisqua mode, a configuration error) answers that status and is
    not logged. Batches start after the reference asked for last
    (_status_cursor) and leave DECISIONS_RESERVED_CALLS of the call budget
    for the decisions reads.
    """
    from app.core import unit_mode

    if fisqua_outbox.config_error() is not None:
        return "config_error"
    # Fisqua asked the unit to wait (Retry-After on a status or
    # decisions answer); sends keep their own per-row backoff.
    if fisqua_outbox.call_budget.cooling():
        return "cooling_down"
    wanted = volumes_to_poll(db)
    if _published_due(now):
        _add_published(db, wanted)
    db.rollback()
    refs = _after_cursor(sorted(wanted), _status_cursor)
    result["asked"] = len(refs)
    # {volume id: (ref, decisionsId)} for each entry offering a set.
    offered = {}
    for start in range(0, len(refs), fc.MAX_REFS_PER_CALL):
        chunk = refs[start:start + fc.MAX_REFS_PER_CALL]
        # A switch out of fisqua mode stops the poll before the next call.
        if not unit_mode.link_on(db):
            db.rollback()
            return unit_mode.OFF_STATUS
        if not fisqua_outbox.call_budget.take(reserve=fc.DECISIONS_RESERVED_CALLS):
            result["status"] = "rate_limited"
            break
        ended = _ask_status(db, transport, chunk, wanted, now, result, offered)
        if ended is not None:
            return ended
    if not unit_mode.link_on(db):
        db.rollback()
        return unit_mode.OFF_STATUS
    if _fetch_decisions(db, transport, offered, now, result) is False:
        return "config_error"
    return None


def _add_published(db: Session, wanted: dict) -> None:
    """Add to `wanted` the published volumes this round still owes; at a round's start, all of them."""
    global _published_owed
    published = published_volumes_to_poll(db)
    if _published_owed is None:
        _published_owed = set(published)
    else:
        _published_owed &= set(published)
    for ref in _published_owed:
        wanted.setdefault(ref, published[ref])


def _after_cursor(refs: list, cursor: Optional[str]) -> list:
    """`refs`, sorted, rotated to start after `cursor`, so the references after it are asked for first."""
    if cursor is None:
        return refs
    from bisect import bisect_right

    at = bisect_right(refs, cursor)
    return refs[at:] + refs[:at]


def _ask_status(db: Session, transport, chunk: list, wanted: dict, now: datetime, result: dict,
                offered: dict) -> Optional[str]:
    """Ask Fisqua for one batch of references and keep each answer. The status the poll ends with, or None.

    A transient failure marks the poll `error` and goes on to the next
    batch, unless Fisqua sent a Retry-After, which ends the poll
    `cooling_down`.
    """
    global _status_cursor
    result["calls"] += 1
    _status_cursor = chunk[-1]
    answer = _redacted(_ask(lambda: transport.get_status(chunk)))
    if answer.outcome == "off_in_this_mode":
        return "off_in_this_mode"
    if answer.outcome == "config_error":
        fisqua_outbox.record_config_error(answer.status_code, answer.reason, now)
        return "config_error"
    if answer.outcome != "status":
        logger.warning("Asking Fisqua for the status of %s volume(s) failed: %s",
                       len(chunk), scrub(answer.error or answer.outcome))
        if answer.retry_after is not None:
            fisqua_outbox.call_budget.cool_down(answer.retry_after)
            return "cooling_down"
        result["status"] = "error"
        return None
    kept = set()
    for entry in answer.volumes or []:
        if _keep_entry(db, entry, chunk, wanted, now, result, offered):
            kept.add(entry.get(fc.F_REF))
    # Off the round only once an entry for it was kept. A published volume
    # whose call failed (a transport error, a 429 or 5xx, a configuration
    # stop), or which the answer left out, stays owed and is asked for again
    # at the next tick.
    if _published_owed:
        _published_owed.difference_update(kept)
    return None


def _keep_entry(db: Session, entry: dict, chunk: list, wanted: dict, now: datetime, result: dict,
                offered: dict) -> bool:
    """Keep Fisqua's answer for one volume of the batch; note a decisions set it offers; recover a lost answer.

    An entry for a reference not asked for in this batch is ignored. True
    when the entry was kept. The published manifest the entry gives
    (_published_manifest) is recorded (fisqua_status.published_manifest_id)
    in the same commit as the state, and so before the decisions set the
    entry offers is read: a retake never rejects a published record the unit
    does not yet protect.
    """
    ref = entry.get(fc.F_REF)
    if ref not in wanted or ref not in chunk:
        return False
    cid, sent_manifest_id = wanted[ref]
    manifest_id = entry.get(fc.F_MANIFEST_ID)
    manifest_id = manifest_id if isinstance(manifest_id, str) else None
    state = entry.get(fc.F_STATE)
    problems = entry.get(fc.F_PROBLEMS)
    published = _published_manifest(db, cid, entry, sent_manifest_id)
    if _keep_status(db, cid, manifest_id, state if isinstance(state, str) else None,
                    _parse_time(entry.get(fc.F_ENTERED_AT)),
                    problems if problems else None, now, published_manifest_id=published):
        result["changed"] += 1
    result["answered"] += 1
    decisions_id = entry.get(fc.F_DECISIONS_ID)
    if isinstance(decisions_id, str) and decisions_id:
        offered[cid] = (ref, decisions_id)
        _keep_offered(db, cid, decisions_id[:255])
    # Recover a lost answer only when Fisqua accepted the
    # manifest. One it refused is left failed and sent again
    # with the same id: Fisqua replays its stored answer, and
    # the refusal takes the one path every refusal takes
    # (_send), object-missing incident included.
    if manifest_id is not None and state != fc.STATE_REFUSED and _recover_lost_answer(db, cid, manifest_id,
                                                                                      entry, now):
        result["recovered"] += 1
    return True


def _published_manifest(db: Session, volume_id: int, entry: dict, sent_manifest_id: str) -> Optional[str]:
    """The manifest the entry says Fisqua published last, or None when it gives none the unit sent for the volume.

    `publishedManifestId` (contract §9.3) in any state, so a volume
    published and reopened between two polls is known as published; an id
    the unit did not send for the volume, or that Fisqua refused, is ignored. Otherwise `published`
    for the volume's newest sent manifest, as a Fisqua older than the field
    answers.
    """
    from app.models.fisqua import FisquaOutbox

    named = entry.get(fc.F_PUBLISHED_MANIFEST_ID)
    if _is_uuid(named):
        sent = (db.query(FisquaOutbox.id)
                .filter(FisquaOutbox.volume_id == volume_id, FisquaOutbox.manifest_id == named,
                        FisquaOutbox.attempts > 0, FisquaOutbox.state != "refused")
                .first())
        if sent is not None:
            return named
        logger.warning("Fisqua names a published manifest of volume %s that this unit did not deliver; ignored",
                       volume_id)
    if entry.get(fc.F_STATE) == fc.STATE_PUBLISHED and entry.get(fc.F_MANIFEST_ID) == sent_manifest_id:
        return sent_manifest_id
    return None


def _is_uuid(value: Any) -> bool:
    """Whether `value` is a manifest id as the unit writes them: a UUID in its 36-character form."""
    if not isinstance(value, str) or len(value) != 36:
        return False
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _recover_lost_answer(db: Session, volume_id: int, manifest_id: str, entry: dict, now: datetime) -> bool:
    """Mark delivered the volume's `failed` row Fisqua's answer names by its manifest id. True if there was one."""
    from app.models.fisqua import FisquaOutbox

    lost = (db.query(FisquaOutbox.id)
            .filter(FisquaOutbox.volume_id == volume_id,
                    FisquaOutbox.manifest_id == manifest_id,
                    FisquaOutbox.state == "failed")
            .scalar())
    db.rollback()
    fisqua_volume_id = entry.get(fc.F_VOLUME_ID)
    return lost is not None and _move(
        db, lost, "failed", state="delivered", delivered_at=now,
        response=entry, last_error=None, next_attempt_at=None,
        external_id=str(fisqua_volume_id) if fisqua_volume_id not in (None, "") else None)


def _log_poll(result: dict) -> None:
    """One line for the journal for a poll that asked Fisqua anything."""
    if not result.get("calls"):
        return
    logger.log(logging.INFO if result["status"] in ("done", "rate_limited") else logging.WARNING,
               "Fisqua status poll %s: asked=%s calls=%s answered=%s changed=%s recovered=%s "
               "decisions_fetched=%s decisions_applied=%s decisions_stale=%s",
               result["status"], result["asked"], result["calls"], result["answered"], result["changed"],
               result["recovered"], result["decisions_fetched"], result["decisions_applied"],
               result["decisions_stale"])


def _keep_offered(db: Session, volume_id: int, decisions_id: str) -> None:
    from app.models.fisqua import FisquaStatus

    status = db.get(FisquaStatus, volume_id)
    if status is not None and status.decisions_offered_id != decisions_id:
        status.decisions_offered_id = decisions_id
        db.commit()


def _fetch_decisions(db: Session, transport, offered: dict, now: datetime, result: dict) -> bool:
    """Read and apply each offered decisions set not applied or seen stale already (§9.5).

    Each read takes a call from the shared call_budget; when it is spent,
    the rest are read at a later tick. Reads start after the reference read
    last (_decisions_cursor), so no volume's set is starved by others that
    keep waiting or failing. A switch out of fisqua mode stops the reads
    before the next one. False when Fisqua refused the unit's
    configuration, and the poll is to stop.
    """
    from app.core import unit_mode

    order = sorted(offered.items(), key=lambda item: item[1][0])
    if _decisions_cursor is not None:
        from bisect import bisect_right

        at = bisect_right([ref for _cid, (ref, _d) in order], _decisions_cursor)
        order = order[at:] + order[:at]
    for cid, (ref, decisions_id) in order:
        if not unit_mode.link_on(db):
            db.rollback()
            result["status"] = unit_mode.OFF_STATUS
            break
        if _decisions_seen(db, cid, decisions_id):
            continue
        if not fisqua_outbox.call_budget.take():
            result["status"] = "rate_limited"
            break
        step = _read_decisions(db, transport, cid, ref, now, result)
        if step == "config_error":
            return False
        if step == "stop":
            break
    return True


def _decisions_seen(db: Session, volume_id: int, decisions_id: str) -> bool:
    """Whether the set was applied, or seen stale, already."""
    from app.models.fisqua import FisquaStatus

    status = db.get(FisquaStatus, volume_id)
    seen = (status.decisions_id, status.decisions_stale_id) if status is not None else (None, None)
    db.rollback()
    return decisions_id in seen


def _read_decisions(db: Session, transport, volume_id: int, ref: str, now: datetime, result: dict) -> str:
    """Read one volume's decisions set and apply it (app.core.fisqua_decisions.apply_decisions).

    What the reads do next: `next` to go on, `stop` to stop them (a switch
    out of fisqua mode, or a Retry-After), `config_error` when Fisqua
    refused the unit's configuration.
    """
    global _decisions_cursor
    from app.core.fisqua_decisions import apply_decisions

    result["decisions_fetched"] += 1
    _decisions_cursor = ref
    answer = _redacted(_ask(lambda: transport.get_decisions(ref)))
    if answer.outcome == "off_in_this_mode":
        result["status"] = "off_in_this_mode"
        return "stop"
    if answer.outcome == "config_error":
        fisqua_outbox.record_config_error(answer.status_code, answer.reason, now)
        return "config_error"
    if answer.outcome == "no_decisions":
        # Status offered a set the read does not show yet. The offer stays
        # unread, so the volume is polled and the set read again next tick.
        logger.info("Fisqua has no decisions to give for volume %s yet; read again at the next poll", volume_id)
        return "next"
    if answer.outcome != "decisions":
        logger.warning("Reading Fisqua's decisions for volume %s failed: %s",
                       volume_id, scrub(answer.error or answer.outcome))
        if answer.retry_after is not None:
            fisqua_outbox.call_budget.cool_down(answer.retry_after)
            result["status"] = "cooling_down"
            return "stop"
        result["status"] = "error"
        return "next"
    applied = apply_decisions(db, volume_id, answer.response, now)
    if applied["status"] == "applied":
        result["decisions_applied"] += 1
    elif applied["status"] == "stale":
        result["decisions_stale"] += 1
    return "next"


class FisquaStatusScheduler(StoppableWorker):
    """Polls Fisqua every FISQUA_POLL_INTERVAL_SECONDS (ten minutes), in a thread of its own.

    A tick's status poll with no volume to ask for makes no call, so it
    asks only while some sent volume is not settled, or when a round of
    published volumes is due (hourly, and at the first tick after start). Each tick then runs the
    digitisation queue's sync (app.core.fisqua_queue), which asks for the
    queue every tick; the unit's users are sent when the thread starts.
    """

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last_result: Optional[dict] = None
        self.last_queue_result: Optional[dict] = None

    def start(self) -> bool:
        if not fisqua_outbox.fisqua_configured():
            logger.info("Fisqua is not configured; no status poll started")
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="fisqua-status", daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        # A worker still alive is kept, so worker_alive() and wait_stopped()
        # never report a live thread as gone.
        if thread is not None and not thread.is_alive() and self._thread is thread:
            self._thread = None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _loop(self) -> None:
        # The unit's users go to Fisqua at start (contract 1.7), before the
        # first poll; a failure is retried at the next tick.
        self.send_operators_at_start()
        if self._stop.wait(config.settings.OFFSITE_BACKUP_DELAY_SECONDS):
            return
        while True:
            self.tick()
            if self._stop.wait(config.settings.FISQUA_POLL_INTERVAL_SECONDS):
                return

    def send_operators_at_start(self) -> None:
        from app.core.db import SessionLocal
        from app.core.fisqua_queue import send_operators

        db = SessionLocal()
        try:
            send_operators(db)
        except Exception:
            logger.exception("Sending the unit's users to Fisqua at start raised")
        finally:
            db.close()

    def tick(self) -> Optional[dict]:
        from app.core.db import SessionLocal
        from app.core.fisqua_queue_sync import sync_fisqua_queue

        db = SessionLocal()
        try:
            self.last_result = poll_fisqua_status(db)
        except Exception:
            logger.exception("Scheduled Fisqua status poll raised")
            self.last_result = None
        try:
            # The digitisation queue, with the status poll (contract 1.7).
            self.last_queue_result = sync_fisqua_queue(db)
        except Exception:
            db.rollback()
            logger.exception("Scheduled Fisqua queue sync raised")
            self.last_queue_result = None
        finally:
            db.close()
        return self.last_result


fisqua_status_scheduler = FisquaStatusScheduler()


# ---------------------------------------------------------------------------
# The volume page
# ---------------------------------------------------------------------------

_OUTBOX_FIELDS = ("manifest_id", "stem", "state", "created_at", "attempts", "next_attempt_at",
                  "last_attempt_at", "last_error", "refusal", "problems", "response",
                  "external_id", "delivered_at")


def volume_fisqua_state(db: Session, volume_id: int) -> Optional[dict]:
    """The `fisqua` object of the volume's offsite state, or None when Fisqua is not configured.

    `held` and `hold_file` are the offsite upload hold's (app.core.offsite_hold),
    under which nothing is sent or polled. `environment` is `production` or
    `staging`. `config_error` is the
    unit-level stop (time, HTTP status, reason `token`, `not_found`,
    `redirect` or `version`, configuration fingerprint, time of the last
    retest of a version stop) while it holds, else None. `outbox` lists the volume's
    manifests newest first (at most OUTBOX_LISTED), without the manifest
    itself; `status` is Fisqua's latest word on the volume, or None, with its
    problems whatever the state.
    """
    from app.models.fisqua import FisquaOutbox, FisquaStatus

    if not fisqua_outbox.fisqua_configured():
        return None
    rows = (db.query(FisquaOutbox).filter(FisquaOutbox.volume_id == volume_id)
            .order_by(FisquaOutbox.id.desc()).limit(OUTBOX_LISTED).all())
    from app.core.fisqua_decisions import decisions_state

    status = db.get(FisquaStatus, volume_id)
    return {
        "environment": fisqua_environment(),
        "config_error": fisqua_outbox.config_error(),
        **offsite_hold.hold_state(),
        "outbox": [{name: getattr(row, name) for name in _OUTBOX_FIELDS} for row in rows],
        "status": None if status is None else {
            "status": status.status, "status_at": status.status_at,
            "status_checked_at": status.status_checked_at, "problems": status.problems,
            "manifest_id": status.manifest_id,
        },
        # Fisqua's QC decisions, as last applied (app.core.fisqua_decisions), or None.
        "decisions": decisions_state(status),
    }


def unit_fisqua_summary(db: Session) -> dict:
    """The unit-level Fisqua state for the system panel: configured, environment, configuration error, last runs.

    `configured` is the configuration's answer (fisqua_configured) and
    `mode_allows` the unit mode's (unit_mode.link_on: fisqua mode only), so a
    unit configured for Fisqua but in offline or backup mode answers
    configured true and mode_allows false, and calls Fisqua for nothing
    (NEH-319). `db` is the caller's session; none is opened here.
    """
    from app.core import unit_mode
    from app.core.image_upload_schedule import image_upload_scheduler

    configured = fisqua_outbox.fisqua_configured()
    return {
        "configured": configured,
        "mode_allows": unit_mode.link_on(db),
        # A token is set but is not of the contract's shape; its value is never shown.
        "token_invalid": token_invalid(),
        "environment": fisqua_environment() if configured else None,
        "config_error": fisqua_outbox.config_error() if configured else None,
        **offsite_hold.hold_state(),
        "last_send": image_upload_scheduler.last_fisqua_result,
        "last_poll": fisqua_status_scheduler.last_result,
    }
