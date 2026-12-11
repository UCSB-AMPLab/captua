"""The queue sync's less travelled branches: each answer it gives when it stops early.

test_fisqua_queue.py covers the users, the poll, applying and the ack
along their usual paths. This file pins the rest, one branch each: the
users' send stopped by the configuration stop, a failed read, the call
budget or an answer that is not a delivery; the send with a mode stopped
before or after its PUT; a queue answer that cannot be applied, an item
without an itemId, a volume whose attributes are not a JSON object, a
database refusal and a project that cannot be had; and the tick stopped
at each of its steps.

    python -m pytest tests/unit/test_fisqua_queue_branches.py

Version: 0.5.0
"""

import json
import logging
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import SQLAlchemyError

from tests.unit.test_capture_manifest_export import tenant  # noqa: F401  (fixture)
from tests.unit.test_fisqua_outbox import fisqua  # noqa: F401  (fixture)
from tests.unit.test_fisqua_queue import (  # noqa: F401  (synced is a fixture)
    LIST_NAME, QueueTransport, _ok_ack, _qitem, _queue, _result, _sync, _user, _volumes, synced,
)
from tests.unit.test_list_import import reports_root  # noqa: F401  (fixture)


def _fresh_operators(monkeypatch):
    from app.core import fisqua_queue
    monkeypatch.setattr(fisqua_queue, "_operators", fisqua_queue._OperatorsState())
    monkeypatch.setattr(fisqua_queue, "_send_failures", 0)


def _send(db, transport):
    from app.core.fisqua_queue import send_operators
    return send_operators(db, transport=transport)


def _send_with_mode(db, transport):
    from app.core.fisqua_queue import send_operators_with_mode
    return send_operators_with_mode(db, "fisqua", transport=transport)


def _config_errors(monkeypatch):
    from app.core import fisqua_outbox
    recorded = []
    monkeypatch.setattr(fisqua_outbox, "record_config_error",
                        lambda status_code, reason, now: recorded.append((status_code, reason)))
    return recorded


# ---------------------------------------------------------------------------
# send_operators
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_send_operators_stops_on_the_configuration_stop_without_a_put(fisqua, db_session, monkeypatch):
    from app.core import fisqua_outbox, fisqua_queue
    _fresh_operators(monkeypatch)
    monkeypatch.setattr(fisqua_outbox, "config_error", lambda: {"status": 401})
    transport = QueueTransport(operators=[_result("delivered")])
    assert _send(db_session, transport) == {"status": "config_error"}
    assert transport.operators_sent == []
    assert fisqua_queue._operators.due is True


@pytest.mark.unit
def test_send_operators_whose_read_fails_is_an_error_and_stays_due(fisqua, db_session, monkeypatch, caplog):
    from app.core import fisqua_queue
    _fresh_operators(monkeypatch)
    fisqua_queue._operators.due = False

    def boom(db, mode=None):
        raise RuntimeError("no table")

    monkeypatch.setattr(fisqua_queue, "operators_body", boom)
    transport = QueueTransport(operators=[_result("delivered")])
    with caplog.at_level(logging.ERROR, logger="app.core.fisqua_queue"):
        assert _send(db_session, transport) == {"status": "error"}
    assert transport.operators_sent == []
    assert fisqua_queue._operators.due is True
    assert any("Reading the unit's users for Fisqua failed; sent at the next tick" in r.getMessage()
               for r in caplog.records)


@pytest.mark.unit
def test_send_operators_without_a_call_left_is_rate_limited_and_stays_due(fisqua, db_session, monkeypatch):
    from app.core import fisqua_outbox, fisqua_queue
    _fresh_operators(monkeypatch)
    fisqua_queue._operators.due = False
    monkeypatch.setattr(fisqua_outbox.call_budget, "take", lambda reserve=0: False)
    transport = QueueTransport(operators=[_result("delivered")])
    assert _send(db_session, transport) == {"status": "rate_limited"}
    assert transport.operators_sent == []
    assert fisqua_queue._operators.due is True


@pytest.mark.unit
def test_send_operators_refused_by_the_transports_mode_gate_stays_due(fisqua, db_session, monkeypatch):
    from app.core import fisqua_queue, unit_mode
    _fresh_operators(monkeypatch)
    fisqua_queue._operators.due = False
    transport = QueueTransport(operators=[_result(unit_mode.OFF_STATUS)])
    assert _send(db_session, transport) == {"status": unit_mode.OFF_STATUS}
    assert fisqua_queue._operators.due is True


@pytest.mark.unit
def test_send_operators_answered_with_a_config_error_records_it(fisqua, db_session, monkeypatch):
    from app.core import fisqua_queue
    _fresh_operators(monkeypatch)
    fisqua_queue._operators.due = False
    recorded = _config_errors(monkeypatch)
    transport = QueueTransport(operators=[_result("config_error", status_code=401, reason="token")])
    assert _send(db_session, transport) == {"status": "config_error"}
    assert recorded == [(401, "token")]
    assert fisqua_queue._operators.due is True


@pytest.mark.unit
def test_send_operators_through_no_transport_sends_nothing(fisqua, db_session, monkeypatch):
    from app.core.fisqua_outbox import NullTransport
    _fresh_operators(monkeypatch)
    assert _send(db_session, NullTransport()) == {"status": "no_transport"}


# ---------------------------------------------------------------------------
# send_operators_with_mode
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_send_with_mode_when_fisqua_is_not_configured(db_session):
    transport = QueueTransport(operators=[_result("delivered")])
    assert _send_with_mode(db_session, transport) == (False, "not_configured")
    assert transport.operators_sent == []


@pytest.mark.unit
def test_send_with_mode_under_the_offsite_hold(fisqua, db_session, monkeypatch, tmp_path):
    from app.core import config
    hold = tmp_path / "offsite-hold"
    hold.write_text("")
    monkeypatch.setattr(config.settings, "OFFSITE_HOLD_FILE", str(hold))
    transport = QueueTransport(operators=[_result("delivered")])
    assert _send_with_mode(db_session, transport) == (False, "held")
    assert transport.operators_sent == []


@pytest.mark.unit
def test_send_with_mode_through_no_transport(fisqua, db_session):
    from app.core.fisqua_outbox import NullTransport
    assert _send_with_mode(db_session, NullTransport()) == (False, "not_configured")


@pytest.mark.unit
def test_send_with_mode_on_the_configuration_stop(fisqua, db_session, monkeypatch):
    from app.core import fisqua_outbox
    monkeypatch.setattr(fisqua_outbox, "config_error", lambda: {"status": 401})
    transport = QueueTransport(operators=[_result("delivered")])
    assert _send_with_mode(db_session, transport) == (
        False, "config_error: the link is stopped until its configuration changes")
    assert transport.operators_sent == []


@pytest.mark.unit
def test_send_with_mode_whose_read_fails(fisqua, db_session, monkeypatch):
    from app.core import fisqua_queue

    def boom(db, mode=None):
        raise RuntimeError("no table")

    monkeypatch.setattr(fisqua_queue, "operators_body", boom)
    transport = QueueTransport(operators=[_result("delivered")])
    assert _send_with_mode(db_session, transport) == (False, "error: RuntimeError")
    assert transport.operators_sent == []


@pytest.mark.unit
def test_send_with_mode_with_too_many_operators(fisqua, db_session, monkeypatch):
    from app.core import fisqua_contract as fc
    monkeypatch.setattr(fc, "MAX_OPERATORS", 1)
    _user(db_session, "ana", "operator")
    _user(db_session, "beto", "operator")
    transport = QueueTransport(operators=[_result("delivered")])
    assert _send_with_mode(db_session, transport) == (False, "refused: more than 1 admins and operators")
    assert transport.operators_sent == []


@pytest.mark.unit
def test_send_with_mode_without_a_call_left(fisqua, db_session, monkeypatch):
    from app.core import fisqua_outbox
    monkeypatch.setattr(fisqua_outbox.call_budget, "take", lambda reserve=0: False)
    transport = QueueTransport(operators=[_result("delivered")])
    assert _send_with_mode(db_session, transport) == (False, "rate_limited")
    assert transport.operators_sent == []


@pytest.mark.unit
def test_send_with_mode_answered_with_a_retry_after_cools_down(fisqua, db_session, monkeypatch):
    from app.core import fisqua_outbox, fisqua_queue
    _fresh_operators(monkeypatch)
    fisqua_queue._operators.due = False
    transport = QueueTransport(operators=[_result("error", status_code=429, retry_after=60.0)])
    assert _send_with_mode(db_session, transport) == (False, "error: HTTP 429")
    assert fisqua_outbox.call_budget.cooling()
    assert fisqua_queue._operators.due is True


@pytest.mark.unit
def test_send_with_mode_answered_without_an_error_or_a_status_names_the_outcome(fisqua, db_session, monkeypatch):
    transport = QueueTransport(operators=[_result("error")])
    assert _send_with_mode(db_session, transport) == (False, "error: error")


@pytest.mark.unit
def test_send_with_mode_answered_with_a_config_error_records_it(fisqua, db_session, monkeypatch):
    recorded = _config_errors(monkeypatch)
    transport = QueueTransport(operators=[_result("config_error", status_code=403, reason="scope")])
    assert _send_with_mode(db_session, transport) == (False, "config_error: HTTP 403")
    assert recorded == [(403, "scope")]


# ---------------------------------------------------------------------------
# apply_queue
# ---------------------------------------------------------------------------

def _apply(db, body, revision="r1"):
    from datetime import datetime

    from app.core.fisqua_queue import apply_queue
    return apply_queue(db, body, revision, datetime(2026, 12, 1, 12, 0, 0))


def _body(items, list_name=LIST_NAME, revision="r1"):
    return {"revision": revision, "listName": list_name, "items": items}


@pytest.mark.unit
def test_an_answer_that_is_not_an_object_cannot_be_applied(synced, db_session):
    from app.core.fisqua_queue import QueueUnreadable
    with pytest.raises(QueueUnreadable, match="the answer is not an object"):
        _apply(db_session, ["not", "an", "object"])


@pytest.mark.unit
def test_an_answer_with_a_lone_surrogate_cannot_be_applied(synced, db_session):
    from app.core.fisqua_queue import QueueUnreadable
    with pytest.raises(QueueUnreadable, match="lone surrogate"):
        _apply(db_session, _body([_qitem(title="Tomo \ud800")]))


@pytest.mark.unit
def test_items_without_an_item_id_are_logged_and_left_out_live_or_withdrawn(synced, db_session, caplog):
    live = _qitem("xx-test-901")
    live["itemId"] = ""
    gone = _qitem("xx-test-902", withdrawn=True)
    del gone["itemId"]
    kept = _qitem("xx-test-903")
    with caplog.at_level(logging.WARNING, logger="app.core.fisqua_queue"):
        ack, report, _document = _apply(db_session, _body([live, gone, kept]))
    assert [a["itemId"] for a in ack["applied"]] == [kept["itemId"]]
    assert ack["skipped"] == []
    messages = [r.getMessage() for r in caplog.records]
    assert "Queue revision r1: item 1 has no itemId and cannot be acknowledged; left out" in messages
    assert "Queue revision r1: item 2 has no itemId and cannot be acknowledged; left out" in messages
    assert report["created"] == 1


@pytest.mark.unit
def test_a_volume_whose_attributes_are_not_an_object_keeps_them_and_takes_the_rest(synced, db_session, caplog):
    transport = QueueTransport(queues=[_queue([_qitem()])], acks=[_ok_ack()])
    assert _sync(db_session, transport)["status"] == "applied"
    volume = _volumes(db_session)["xx-test-901"]
    volume.custom_attributes = "[1, 2]"
    db_session.commit()
    with caplog.at_level(logging.WARNING, logger="app.core.fisqua_queue"):
        ack, report, _document = _apply(db_session, _body([_qitem(sequence=4, assignee="ana")], revision="r2"),
                                        revision="r2")
    volume = _volumes(db_session)["xx-test-901"]
    assert volume.custom_attributes == "[1, 2]"
    assert volume.sequence == 4 and volume.assignee_username == "ana"
    assert report["updated"] == 1 and ack["applied"][0]["collectionId"] == volume.id
    assert any(f"volume {volume.id} keeps its custom_attributes, which are not a JSON object" in r.getMessage()
               for r in caplog.records)


@pytest.mark.unit
def test_a_database_refusal_skips_a_live_item_and_a_withdrawn_one(synced, db_session, monkeypatch, caplog):
    from app.core import fisqua_queue

    def refuse(db, code, stem):
        raise SQLAlchemyError("refused")

    monkeypatch.setattr(fisqua_queue, "_kept_volume_for", refuse)
    live, gone = _qitem("xx-test-901"), _qitem("xx-test-902", withdrawn=True)
    with caplog.at_level(logging.ERROR, logger="app.core.fisqua_queue"):
        ack, report, _document = _apply(db_session, _body([live, gone]))
    assert ack["applied"] == []
    assert ack["skipped"] == [{"itemId": live["itemId"], "reason": "refused_by_database"},
                              {"itemId": gone["itemId"], "reason": "refused_by_database"}]
    messages = [r.getMessage() for r in caplog.records]
    assert "Queue revision r1: updating the volume of item 1 failed" in messages
    assert "Queue revision r1: hiding the volume of item 2 failed" in messages
    assert report["skipped"] == 2


@pytest.mark.unit
def test_a_project_lock_that_cannot_be_taken_stops_the_apply(synced, db_session, monkeypatch):
    from app.core import list_import, unit_mode
    from app.core.fisqua_queue import QueueRetry

    def busy(db, actor):
        raise list_import.ProjectLockUnavailable("the lock is busy")

    monkeypatch.setattr(unit_mode, "default_project", busy)
    with pytest.raises(QueueRetry, match="the lock is busy"):
        _apply(db_session, _body([_qitem()]))
    assert _volumes(db_session) == {}


@pytest.mark.unit
def test_a_project_that_cannot_be_created_skips_every_new_item(synced, db_session, monkeypatch, caplog):
    from app.core import list_import_checks, unit_mode
    calls = []

    def refused(db, actor):
        calls.append(actor)
        raise list_import_checks.ListRefused("no name")

    monkeypatch.setattr(unit_mode, "default_project", refused)
    a, b = _qitem("xx-test-901"), _qitem("xx-test-902")
    with caplog.at_level(logging.WARNING, logger="app.core.fisqua_queue"):
        ack, report, _document = _apply(db_session, _body([a, b]))
    assert ack["skipped"] == [{"itemId": a["itemId"], "reason": "list_name_refused"},
                              {"itemId": b["itemId"], "reason": "list_name_refused"}]
    assert len(calls) == 1
    assert any(f"Queue revision r1: the project {LIST_NAME!r} cannot be created: no name" == r.getMessage()
               for r in caplog.records)
    assert report["created"] == 0


@pytest.mark.unit
def test_with_projects_shown_and_nothing_created_the_report_names_the_lists_project(synced, db_session,
                                                                                    monkeypatch):
    from app.core import unit_mode
    from app.models.project import Project
    project = Project(name=LIST_NAME)
    db_session.add(project)
    db_session.commit()
    monkeypatch.setattr(unit_mode, "current", lambda db: SimpleNamespace(projects_shown=True))
    gone = _qitem("xx-test-950", withdrawn=True)
    ack, report, document = _apply(db_session, _body([gone]))
    assert ack["skipped"] == [{"itemId": gone["itemId"], "reason": "withdrawn_not_on_unit"}]
    assert report["projectId"] == project.id and report["projectName"] == LIST_NAME
    assert document["list"] == {"name": LIST_NAME}


# ---------------------------------------------------------------------------
# sync_fisqua_queue
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_tick_through_no_transport(synced, db_session):
    from app.core.fisqua_outbox import NullTransport
    assert _sync(db_session, NullTransport()) == {"status": "no_transport"}


@pytest.mark.unit
def test_the_tick_on_the_configuration_stop_asks_for_nothing(synced, db_session, monkeypatch):
    from app.core import fisqua_outbox
    monkeypatch.setattr(fisqua_outbox, "config_error", lambda: {"status": 401})
    transport = QueueTransport(queues=[_queue([_qitem()])])
    assert _sync(db_session, transport) == {"status": "config_error"}
    assert transport.queue_asked == []


@pytest.mark.unit
def test_the_tick_stops_when_the_users_send_meets_a_config_error(fisqua, reports_root, db_session, monkeypatch):
    _fresh_operators(monkeypatch)
    _config_errors(monkeypatch)
    transport = QueueTransport(operators=[_result("config_error", status_code=401)],
                               queues=[_queue([_qitem()])])
    assert _sync(db_session, transport) == {"status": "config_error", "operators": "config_error"}
    assert transport.queue_asked == []


@pytest.mark.unit
def test_the_tick_stops_when_the_mode_changes_before_the_queue_is_asked_for(synced, db_session, monkeypatch):
    from app.core import fisqua_queue, unit_mode
    read = []
    real_read, real_link_on = fisqua_queue._read_state, unit_mode.link_on

    def read_state():
        read.append(True)
        return real_read()

    monkeypatch.setattr(fisqua_queue, "_read_state", read_state)
    monkeypatch.setattr(unit_mode, "link_on", lambda db: False if read else real_link_on(db))
    transport = QueueTransport(queues=[_queue([_qitem()])])
    result = _sync(db_session, transport)
    assert result["status"] == unit_mode.OFF_STATUS and result["operators"] == "not_due"
    assert set(result) == {"status", "mode", "operators"}
    assert transport.queue_asked == []


@pytest.mark.unit
def test_the_tick_without_a_call_left_is_rate_limited(synced, db_session, monkeypatch):
    from app.core import fisqua_outbox
    reserves = []

    def take(reserve=0):
        reserves.append(reserve)
        return False

    monkeypatch.setattr(fisqua_outbox.call_budget, "take", take)
    transport = QueueTransport(queues=[_queue([_qitem()])])
    assert _sync(db_session, transport) == {"status": "rate_limited", "operators": "not_due"}
    assert transport.queue_asked == []
    from app.core import fisqua_contract as fc
    assert reserves == [fc.DECISIONS_RESERVED_CALLS]


@pytest.mark.unit
def test_the_tick_refused_by_the_transports_mode_gate(synced, db_session):
    from app.core import unit_mode
    transport = QueueTransport(queues=[_result(unit_mode.OFF_STATUS)])
    assert _sync(db_session, transport) == {"status": unit_mode.OFF_STATUS, "operators": "not_due"}


@pytest.mark.unit
def test_the_tick_answered_with_a_config_error_records_it(synced, db_session, monkeypatch):
    recorded = _config_errors(monkeypatch)
    transport = QueueTransport(queues=[_result("config_error", status_code=401, reason="token")])
    assert _sync(db_session, transport) == {"status": "config_error", "operators": "not_due"}
    assert recorded == [(401, "token")]


@pytest.mark.unit
def test_the_tick_answered_with_a_retry_after_cools_down(synced, db_session, caplog):
    from app.core import fisqua_outbox
    transport = QueueTransport(queues=[_result("error", status_code=429, retry_after=60.0, error="HTTP 429")])
    with caplog.at_level(logging.WARNING, logger="app.core.fisqua_queue"):
        assert _sync(db_session, transport) == {"status": "error", "operators": "not_due"}
    assert fisqua_outbox.call_budget.cooling()
    assert "Asking Fisqua for the digitisation queue failed: HTTP 429" in [r.getMessage() for r in caplog.records]


@pytest.mark.unit
def test_a_queue_without_a_revision_or_an_etag_is_unreadable(synced, db_session, caplog):
    body = {"listName": LIST_NAME, "items": [_qitem()]}
    transport = QueueTransport(queues=[_result("queue", response=body)])
    with caplog.at_level(logging.WARNING, logger="app.core.fisqua_queue"):
        assert _sync(db_session, transport) == {"status": "unreadable", "operators": "not_due"}
    assert _volumes(db_session) == {}
    assert "Fisqua's digitisation queue came without a revision; not applied" in [
        r.getMessage() for r in caplog.records]


@pytest.mark.unit
def test_a_queue_that_cannot_be_applied_is_unreadable_and_not_acknowledged(synced, db_session, caplog):
    transport = QueueTransport(queues=[_result("queue", response={"revision": "r1", "listName": LIST_NAME,
                                                                  "items": "nope"})])
    with caplog.at_level(logging.WARNING, logger="app.core.fisqua_queue"):
        assert _sync(db_session, transport) == {"status": "unreadable", "operators": "not_due"}
    assert transport.acks_sent == []
    assert any("Fisqua's digitisation queue revision r1 cannot be applied" in r.getMessage()
               for r in caplog.records)


@pytest.mark.unit
def test_a_queue_stopped_by_the_project_lock_is_an_error(synced, db_session, monkeypatch, caplog):
    from app.core import list_import, unit_mode

    def busy(db, actor):
        raise list_import.ProjectLockUnavailable("the lock is busy")

    monkeypatch.setattr(unit_mode, "default_project", busy)
    transport = QueueTransport(queues=[_queue([_qitem()])])
    with caplog.at_level(logging.WARNING, logger="app.core.fisqua_queue"):
        assert _sync(db_session, transport) == {"status": "error", "operators": "not_due"}
    assert transport.acks_sent == []
    assert ("Applying Fisqua's digitisation queue stopped: the lock is busy; tried again at the next tick"
            in [r.getMessage() for r in caplog.records])


@pytest.mark.unit
def test_a_queue_that_cannot_be_stored_for_cola_is_not_acknowledged(synced, db_session, monkeypatch):
    from app.core import list_import_files

    def cannot(list_id, document, report):
        raise OSError("disk full")

    monkeypatch.setattr(list_import_files, "store_queue_list", cannot)
    transport = QueueTransport(queues=[_queue([_qitem()])], acks=[_ok_ack()])
    assert _sync(db_session, transport) == {"status": "store_failed", "operators": "not_due"}
    assert transport.acks_sent == []


@pytest.mark.unit
def test_anything_the_tick_raises_is_an_error(synced, db_session, monkeypatch):
    from app.core import fisqua_queue

    def boom():
        raise RuntimeError("state")

    monkeypatch.setattr(fisqua_queue, "_read_state", boom)
    transport = QueueTransport(queues=[_queue([_qitem()])])
    assert _sync(db_session, transport) == {"status": "error"}


@pytest.mark.unit
def test_the_applied_answer_and_the_audit_entry(synced, db_session):
    from app.models.system_log import SystemLog
    a, b = _qitem("xx-test-901"), _qitem("xx-test-902", title=None)
    transport = QueueTransport(queues=[_queue([a, b], "r9")], acks=[_ok_ack()])
    assert _sync(db_session, transport) == {"status": "applied", "revision": "r9", "created": 1, "updated": 0,
                                            "hidden": 0, "skipped": 1, "operators": "not_due"}
    entry = db_session.query(SystemLog).filter(SystemLog.action == "fisqua_queue_applied").one()
    assert entry.detail == "revision r9: 1 created, 0 updated, 0 hidden, 1 skipped"
    assert entry.subject == LIST_NAME
    assert json.loads(json.dumps(transport.acks_sent[0]))["revision"] == "r9"


# --- the queue answer's ETag (NEH-505) --------------------------------------------------------------------------------------

def test_the_redacted_answer_keeps_its_etag(fisqua):
    """The tick reads the revision from the ETag when the body has none, after the answer is redacted."""
    from app.core.fisqua_outbox import TransportResult, _redacted

    answer = _redacted(TransportResult(outcome="queue", response={"items": []}, etag="rev-7"))

    assert answer.etag == "rev-7"
