"""
This module deals with the digitisation queue's tick (sync_fisqua_queue): the
users sent when due, an acknowledgement still owed, the queue asked for,
applied (app.core.fisqua_queue.apply_queue) and acknowledged, and the itemIds
Fisqua answered as unknown. The tick runs under _queue_lock, so two ticks
never apply or acknowledge at once.

The users, the state file and the transport seam are app.core.fisqua_queue's,
and this module reads each of them there. Its log lines carry the logger
name app.core.fisqua_queue, so the queue writes under one name whichever
module holds the code.

Its tests are in backend/tests/unit (test_fisqua_queue.py,
test_fisqua_queue_branches.py); run them with pytest from backend/.

Version: 0.5.0
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core import fisqua_contract as fc
from app.core import fisqua_outbox, fisqua_queue, list_import_files, unit_mode
from app.core.fisqua_outbox import NullTransport, TransportResult
from app.core.fisqua_queue import (
    QUEUE_ACTOR,
    QUEUE_LIST_ID,
    QueueRetry,
    QueueUnreadable,
    _call,
    _gate,
    _note_unsupported,
    apply_queue,
)

logger = logging.getLogger("app.core.fisqua_queue")


# ---------------------------------------------------------------------------
# The tick
# ---------------------------------------------------------------------------

_queue_lock = threading.Lock()


# itemIds Fisqua answered an ack as not knowing: logged once, and left out
# of every later ack this process sends.
_unknown_item_ids: set = set()


def _without_unknown(ack: dict) -> dict:
    """The ack without the items Fisqua said it does not know."""
    if not _unknown_item_ids:
        return ack
    return {**ack,
            fc.F_APPLIED: [a for a in ack[fc.F_APPLIED] if a.get(fc.F_ITEM_ID) not in _unknown_item_ids],
            fc.F_SKIPPED: [k for k in ack[fc.F_SKIPPED] if k.get(fc.F_ITEM_ID) not in _unknown_item_ids]}


def _note_unknown(response: Any) -> None:
    unknown = response.get(fc.F_UNKNOWN) if isinstance(response, dict) else None
    if not isinstance(unknown, list):
        return
    new = [i for i in unknown if isinstance(i, str) and i not in _unknown_item_ids]
    if new:
        _unknown_item_ids.update(new)
        logger.warning("Fisqua does not know %d acknowledged queue item(s): %s; not acknowledged again",
                       len(new), fisqua_outbox.scrub(", ".join(new)))


def _revision_refused(answer: TransportResult) -> bool:
    return answer.outcome == "refused" and any(
        isinstance(p, dict) and p.get(fc.F_RULE) == fc.RULE_REVISION for p in answer.problems or [])


def _post_ack(transport, body: dict, now: datetime) -> str:
    """`acknowledged`, `dropped` (refused: 400, 413 or 422), `config_error`, `off_in_this_mode` or `error`."""
    if not fisqua_outbox.call_budget.take():
        return "error"
    answer = _call(transport, "post_queue_ack", body)
    if answer.outcome == unit_mode.OFF_STATUS:
        return unit_mode.OFF_STATUS
    if answer.outcome == "config_error":
        fisqua_outbox.record_config_error(answer.status_code, answer.reason, now)
        return "config_error"
    if answer.outcome == "refused":
        # A body Fisqua refuses (400, 413, or 422 with any rule, `revision`
        # included) is not made acceptable by being sent again.
        logger.warning("Fisqua refused the ack of queue revision %s (HTTP %s%s): %s; the ack is dropped and "
                       "the queue asked for afresh", fisqua_outbox.scrub(body.get(fc.F_REVISION)),
                       answer.status_code,
                       ", rule revision: malformed or later than Fisqua's" if _revision_refused(answer) else "",
                       fisqua_outbox.scrub(json.dumps(answer.problems, ensure_ascii=False)
                                           if answer.problems else (answer.error or "no problems given")))
        return "dropped"
    if answer.outcome == "unsupported":
        _note_unsupported(answer)
        return "error"
    if answer.outcome != "acknowledged":
        logger.warning("Acknowledging queue revision %s to Fisqua failed (%s); posted again at the next tick",
                       fisqua_outbox.scrub(body.get(fc.F_REVISION)),
                       fisqua_outbox.scrub(answer.error or answer.outcome))
        if answer.retry_after is not None:
            fisqua_outbox.call_budget.cool_down(answer.retry_after)
        return "error"
    _note_unknown(answer.response)
    return "acknowledged"


def _settle_ack(transport, body: dict, now: datetime) -> Optional[dict]:
    """Post an owed ack; None once acknowledged (the revision then kept), else the tick's answer."""
    outcome = _post_ack(transport, body, now)
    if outcome == "config_error":
        return {"status": "config_error"}
    if outcome == unit_mode.OFF_STATUS:
        # Refused for the unit's mode, with nothing sent: the ack stays owed,
        # and is posted at the first tick back in fisqua mode.
        return {"status": unit_mode.OFF_STATUS, "revision": body.get(fc.F_REVISION)}
    if outcome == "dropped":
        try:
            fisqua_queue._write_state({"revision": None, "pendingAck": None})
        except OSError:
            logger.exception("Could not drop the refused queue ack; it is posted again at the next tick")
        return {"status": "ack_dropped", "revision": body.get(fc.F_REVISION)}
    if outcome != "acknowledged":
        return {"status": "ack_failed", "revision": body.get(fc.F_REVISION)}
    try:
        fisqua_queue._write_state({"revision": body.get(fc.F_REVISION), "pendingAck": None})
    except OSError:
        logger.exception("Could not keep the acknowledged queue revision; the queue is asked for whole next")
    return None


def _settle_owed_ack(transport, now: datetime) -> tuple[Optional[str], Optional[dict]]:
    """(the revision to ask the queue under, None), or (None, the tick's answer) while an owed ack stays owed."""
    state = fisqua_queue._read_state()
    revision = state.get("revision") if isinstance(state.get("revision"), str) else None
    pending = state.get("pendingAck")
    if isinstance(pending, dict):
        stopped = _settle_ack(transport, pending, now)
        if stopped is not None:
            return None, stopped
        revision = pending.get(fc.F_REVISION)
    return revision, None


def _queue_not_given(answer: TransportResult, revision: Optional[str], now: datetime, operators: str) -> Optional[dict]:
    """The tick's answer when the GET of the queue brought no queue to apply, else None."""
    if answer.outcome == unit_mode.OFF_STATUS:
        return {"status": unit_mode.OFF_STATUS, "operators": operators}
    if answer.outcome == "config_error":
        fisqua_outbox.record_config_error(answer.status_code, answer.reason, now)
        return {"status": "config_error", "operators": operators}
    if answer.outcome == "not_modified":
        return {"status": "unchanged", "revision": revision, "operators": operators}
    if answer.outcome == "unsupported":
        _note_unsupported(answer)
        return {"status": "unsupported", "operators": operators}
    if answer.outcome != "queue":
        logger.warning("Asking Fisqua for the digitisation queue failed: %s",
                       fisqua_outbox.scrub(answer.error or answer.outcome))
        if answer.retry_after is not None:
            fisqua_outbox.call_budget.cool_down(answer.retry_after)
        return {"status": "error", "operators": operators}
    return None


def _apply_answer(db: Session, body: Any, new_revision: str, now: datetime,
                  operators: str) -> tuple[Optional[tuple], Optional[dict]]:
    """(apply_queue's (ack, report, document), None), or (None, the tick's answer) when it was not applied."""
    try:
        return apply_queue(db, body, new_revision, now), None
    except QueueUnreadable as exc:
        db.rollback()
        logger.warning("Fisqua's digitisation queue revision %s cannot be applied: %s; not acknowledged",
                       fisqua_outbox.scrub(new_revision), fisqua_outbox.scrub(exc))
        return None, {"status": "unreadable", "operators": operators}
    except QueueRetry as exc:
        db.rollback()
        logger.warning("Applying Fisqua's digitisation queue stopped: %s; tried again at the next tick",
                       exc)
        return None, {"status": "error", "operators": operators}


def _apply_and_acknowledge(db: Session, transport, answer: TransportResult, revision: Optional[str],
                           now: datetime, operators: str) -> dict:
    """Apply the queue Fisqua answered, store it for Cola, keep its ack and post it: the tick's answer."""
    body = answer.response
    new_revision = body.get(fc.F_REVISION) if isinstance(body, dict) else None
    if not isinstance(new_revision, str) or not new_revision:
        new_revision = answer.etag
    if not new_revision:
        logger.warning("Fisqua's digitisation queue came without a revision; not applied")
        return {"status": "unreadable", "operators": operators}
    applied, stopped = _apply_answer(db, body, new_revision, now, operators)
    if stopped is not None:
        return stopped
    ack, report, document = applied

    try:
        list_import_files.store_queue_list(QUEUE_LIST_ID, document, report)
    except OSError:
        logger.exception("Could not store queue revision %s for Cola; not acknowledged, applied again "
                         "at the next tick", fisqua_outbox.scrub(new_revision))
        return {"status": "store_failed", "operators": operators}
    from app.core.audit import log_event

    log_event(db, level="INFO", category="activity", action="fisqua_queue_applied",
              actor=QUEUE_ACTOR, subject=report["listName"],
              detail=(f"revision {new_revision}: {report['created']} created, {report['updated']} "
                      f"updated, {report['hidden']} hidden, {report['skipped']} skipped")[:2000])
    ack = _without_unknown(ack)
    try:
        fisqua_queue._write_state({"revision": revision, "pendingAck": ack})
    except OSError:
        # Posted without being kept, a lost answer could not be
        # retried with the same body. Applying is idempotent: the
        # next tick asks under the old revision, applies again and
        # tries to keep the ack again.
        logger.exception("Could not keep the ack of queue revision %s, so it is not posted; applied "
                         "again at the next tick", fisqua_outbox.scrub(new_revision))
        return {"status": "ack_not_kept", "operators": operators}
    stopped = _settle_ack(transport, ack, now)
    if stopped is not None:
        return {**stopped, "operators": operators}
    return {"status": "applied", "revision": new_revision, "created": report["created"],
            "updated": report["updated"], "hidden": report["hidden"], "skipped": report["skipped"],
            "operators": operators}


def _sync_tick(db: Session, transport, now: datetime) -> dict:
    """The tick's steps, under _queue_lock: the users, an owed ack, then the queue."""
    if fisqua_outbox.config_error() is not None:
        return {"status": "config_error"}
    operators = fisqua_queue.send_operators(db, transport=transport, now=now, only_if_due=True)["status"]
    if operators == "config_error":
        return {"status": "config_error", "operators": operators}
    if fisqua_outbox.call_budget.cooling():
        return {"status": "cooling_down", "operators": operators}

    revision, stopped = _settle_owed_ack(transport, now)
    if stopped is not None:
        return {**stopped, "operators": operators}

    # A switch out of fisqua mode during the tick stops it before the queue is asked for.
    if not unit_mode.link_on(db):
        db.rollback()
        return {**unit_mode.off(db), "operators": operators}
    if not fisqua_outbox.call_budget.take(reserve=fc.DECISIONS_RESERVED_CALLS):
        return {"status": "rate_limited", "operators": operators}
    answer = _call(transport, "get_queue", revision)
    stopped = _queue_not_given(answer, revision, now, operators)
    if stopped is not None:
        return stopped
    return _apply_and_acknowledge(db, transport, answer, revision, now, operators)


def sync_fisqua_queue(db: Session, *, transport=None, now: Optional[datetime] = None) -> dict:
    """One tick: send the users when due, then poll, apply and acknowledge the queue. Never raises."""
    gated = _gate(db)
    if gated is not None:
        return gated
    owned = transport is None
    transport = transport if transport is not None else fisqua_queue.get_transport()
    try:
        if isinstance(transport, NullTransport):
            return {"status": "no_transport"}
        now = fisqua_outbox._naive(now) or fisqua_outbox._now()
        with _queue_lock:
            try:
                return _sync_tick(db, transport, now)
            except Exception:
                db.rollback()
                logger.exception("The Fisqua queue sync raised")
                return {"status": "error"}
    finally:
        if owned:
            fisqua_outbox.close_transport(transport)
