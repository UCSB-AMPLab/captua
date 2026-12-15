"""This suite pins what the Fisqua outbox does, statement by statement, in a set of scripted passes.

app.core.fisqua_outbox is a state machine over outbox rows; its send
pass, its status poll and its version stop retest each make their database
writes and commits in a fixed order, log fixed lines and make a fixed set
of calls to Fisqua. Each scenario here runs scripted passes against a fake
transport and records, in order:

- every SQL statement the session's engine executes, as SQLAlchemy writes it
  (parameters left out), and every commit and rollback of the session;
- every log record of app.core.fisqua_outbox and app.core.fisqua_decisions;
- every call to the transport, with the references or manifest it names;
- what each pass returned, and the rows' states afterwards.

The record is compared with a stored file under
tests/fixtures/fisqua_outbox_trace/, so a restructuring of the outbox
cannot change any of them. Manifest ids come from a counter and the clock
is fixed. To write the stored files again, run with CAPTUA_WRITE_GOLDEN=1;
a run without it only compares.

    python -m pytest tests/unit/test_fisqua_outbox_trace.py

Version: 0.5.0
"""

import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tests.unit.test_capture_manifest_export import StagedVolume, _as, tenant  # noqa: F401  (tenant is a fixture)
from tests.unit.test_fisqua_outbox import fisqua  # noqa: F401  (fixture)

GOLDEN = Path(__file__).resolve().parent.parent / "fixtures" / "fisqua_outbox_trace"
NOW = datetime(2026, 12, 1, 12, 0, 0)


class Transport:
    """A scripted Fisqua: each call takes the next answer of its kind; an exception is raised.

    `after` is called with the method's name after each call, to change
    the unit's state while the answer is on its way.
    """

    def __init__(self, trace, sends=(), statuses=(), decisions=(), after=None):
        self.trace = trace
        self.sends = list(sends)
        self.statuses = list(statuses)
        self.decisions = list(decisions)
        self.after = after or (lambda method: None)

    def _answer(self, queue):
        from app.core.fisqua_outbox import TransportResult
        answer = queue.pop(0) if queue else TransportResult(outcome="error", error="no answer")
        if isinstance(answer, Exception):
            raise answer
        return answer

    def send_manifest(self, manifest):
        volume = manifest["volumes"][0]
        self.trace.append(["call", "send_manifest", manifest["id"], volume["externalId"],
                           [r["captuaRecordId"] for r in volume["records"]]])
        self.after("send_manifest")
        return self._answer(self.sends)

    def get_status(self, refs):
        self.trace.append(["call", "get_status", list(refs)])
        self.after("get_status")
        return self._answer(self.statuses)

    def get_decisions(self, ref):
        self.trace.append(["call", "get_decisions", ref])
        self.after("get_decisions")
        return self._answer(self.decisions)


class Tracer:
    """Records the session's statements, commits and rollbacks, and the outbox's log lines, while on."""

    def __init__(self, db):
        self.db = db
        self.events = []
        self.on = False

    def __enter__(self):
        from sqlalchemy import event
        self.engine = self.db.get_bind()
        event.listen(self.engine, "before_cursor_execute", self._statement)
        event.listen(self.db, "after_commit", self._commit)
        event.listen(self.db, "after_rollback", self._rollback)
        self.handler = _ListHandler(self)
        self.levels = {}
        for name in ("app.core.fisqua_outbox", "app.core.fisqua_decisions"):
            logger = logging.getLogger(name)
            logger.addHandler(self.handler)
            self.levels[name] = logger.level
            logger.setLevel(logging.DEBUG)
        return self

    def __exit__(self, *exc):
        from sqlalchemy import event
        event.remove(self.engine, "before_cursor_execute", self._statement)
        event.remove(self.db, "after_commit", self._commit)
        event.remove(self.db, "after_rollback", self._rollback)
        for name, level in self.levels.items():
            logging.getLogger(name).removeHandler(self.handler)
            logging.getLogger(name).setLevel(level)
        return False

    def _statement(self, conn, cursor, statement, parameters, context, executemany):
        if self.on:
            self.events.append(["sql", " ".join(statement.split())])

    def _commit(self, session):
        if self.on:
            self.events.append(["commit"])

    def _rollback(self, session):
        if self.on:
            self.events.append(["rollback"])


class _ListHandler(logging.Handler):
    def __init__(self, tracer):
        super().__init__(logging.DEBUG)
        self.tracer = tracer

    def emit(self, record):
        if self.tracer.on:
            # The configuration's fingerprint changes with the installed code, which differs between runs.
            message = re.sub(r"fingerprint [0-9a-f]{8}", "fingerprint <fp>", record.getMessage())
            self.tracer.events.append(["log", record.name, record.levelname, message])


@pytest.fixture
def fixed_ids(monkeypatch):
    from app.core import version
    count = iter(range(1, 100_000))
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=next(count), version=4))
    monkeypatch.setattr(version, "system_version", lambda: "0.0.0-trace")


def _result(name, **kw):
    from app.core.fisqua_outbox import TransportResult
    return TransportResult(outcome=name, **kw)


def _handed_over(client, db, root, n, **record):
    """A volume of one captured record, handed over."""
    v = StagedVolume(db, root, stem=f"xx-trace-{n:03d}", external_id=f"xx-trace-{n:03d}", name=f"Tomo {n}")
    v.record(status="captured", **record)
    resp = _as(client, "operator").post(f"/volumes/{v.col.id}/promote")
    assert resp.status_code == 200, resp.text
    return v


def _states(db):
    from app.models.fisqua import FisquaOutbox
    db.expire_all()
    return [[r.id, r.volume_id, r.state, r.refusal, r.attempts,
             r.next_attempt_at.isoformat() if r.next_attempt_at else None, r.last_error]
            for r in db.query(FisquaOutbox).order_by(FisquaOutbox.id)]


def _stop():
    from app.core import config
    from app.core.fisqua_outbox import CONFIG_ERROR_FILE
    path = config.settings.data_dir / CONFIG_ERROR_FILE
    if not path.exists():
        return None
    if path.is_dir():
        return "a directory"
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return "not JSON"
    if isinstance(entry, dict):
        entry.pop("config_fingerprint", None)
    return entry


class Run:
    """Runs passes under the tracer and keeps every step's record."""

    def __init__(self, db, tracer):
        self.db = db
        self.tracer = tracer

    def send(self, transport, now=NOW):
        from app.core.fisqua_outbox_send import run_fisqua_outbox
        return self._step("send", lambda: run_fisqua_outbox(self.db, transport=transport, now=now))

    def poll(self, transport, now=NOW):
        from app.core.fisqua_outbox_status import poll_fisqua_status
        return self._step("poll", lambda: poll_fisqua_status(self.db, transport=transport, now=now))

    def _step(self, kind, call):
        self.tracer.events.append(["step", kind])
        self.tracer.on = True
        try:
            result = call()
        finally:
            self.tracer.on = False
        self.tracer.events.append(["result", result])
        self.tracer.events.append(["rows", _states(self.db)])
        self.tracer.events.append(["stop", _stop()])
        return result


def _transport(tracer, **answers):
    return Transport(tracer.events, **answers)


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------

def s_send_pass(client, db, root, tracer, run):
    """Delivered, refused (with an object missing), failed with Retry-After, not exportable, waiting."""
    _handed_over(client, db, root, 1)
    _handed_over(client, db, root, 2)
    _handed_over(client, db, root, 3)
    _handed_over(client, db, root, 4, record_digest=False)
    _handed_over(client, db, root, 5, upload=False)
    missing = [{"rule": "object_missing", "objectKey": "captua-test/xx-trace-002/captures/x.jpg", "kind": "capture"}]
    run.send(_transport(tracer, sends=[
        _result("delivered", external_id="fq-1", response={"ok": True}, status="received"),
        _result("refused", problems=missing, error="refused", status_code=422, response={"problems": missing}),
        _result("error", error="timeout", retry_after=7200.0),
    ]))
    # Before the failed row is due: nothing to send.
    run.send(_transport(tracer), now=NOW + timedelta(seconds=60))
    # Due: Fisqua refuses the configuration, and the unit stops.
    run.send(_transport(tracer, sends=[_result("config_error", status_code=401, reason="token", error="401")]),
             now=NOW + timedelta(hours=3))
    run.send(_transport(tracer), now=NOW + timedelta(hours=4))
    run.poll(_transport(tracer), now=NOW + timedelta(hours=4))


def s_off_in_this_mode_and_errors(client, db, root, tracer, run):
    """A send refused for the unit's mode, then a transport that raises."""
    _handed_over(client, db, root, 1)
    _handed_over(client, db, root, 2)
    run.send(_transport(tracer, sends=[_result("off_in_this_mode")]))
    run.send(_transport(tracer, sends=[RuntimeError("boom"), _result("weird")]), now=NOW + timedelta(seconds=1))


def s_version_stop_and_retest(client, db, root, tracer, run):
    """A version refusal stops the unit; retests inside and after the interval; accepted, it clears."""
    from app.core import config
    _handed_over(client, db, root, 1)
    _handed_over(client, db, root, 2)
    version = [{"rule": "version", "message": "unsupported"}]
    run.send(_transport(tracer, sends=[_result("refused", status_code=400, problems=version, error="version")]))
    _handed_over(client, db, root, 3)
    run.send(_transport(tracer), now=NOW + timedelta(seconds=10))
    wait = timedelta(seconds=config.settings.FISQUA_RETRY_MAX_SECONDS + 1)
    run.send(_transport(tracer, sends=[_result("refused", status_code=400, problems=version)]), now=NOW + wait)
    run.send(_transport(tracer, sends=[_result("error", error="down")]), now=NOW + 2 * wait)
    run.send(_transport(tracer, sends=[
        _result("delivered", external_id="fq-r", response={"ok": 1}),
        _result("delivered", external_id="fq-a", response={"ok": 2}),
        _result("delivered", external_id="fq-b", response={"ok": 3}),
    ]), now=NOW + 3 * wait + wait)
    run.poll(_transport(tracer, statuses=[_result("status", volumes=[])]), now=NOW + 5 * wait)


def s_poll(client, db, root, tracer, run):
    """Recovery of a lost answer, decisions offered and applied, stale, failing, and an unknown reference."""
    from app.models.fisqua import FisquaOutbox
    vols = [_handed_over(client, db, root, n) for n in range(1, 6)]
    run.send(_transport(tracer, sends=[
        _result("delivered", external_id="fq-1", response={}),
        _result("error", error="lost"),
        _result("delivered", external_id="fq-3", response={}),
        _result("delivered", external_id="fq-4", response={}),
        _result("delivered", external_id="fq-5", response={}),
    ]))
    rows = {r.volume_id: r for r in db.query(FisquaOutbox)}
    ref = {v.col.id: v.stem for v in vols}
    mid = {cid: r.manifest_id for cid, r in rows.items()}
    c1, c2, c3, c4, c5 = (v.col.id for v in vols)
    rec1 = vols[0].col.records[0].id

    def entry(cid, state="review_pending", **extra):
        return {"ref": ref[cid], "volumeId": f"fq-{cid}", "manifestId": mid[cid], "state": state,
                "enteredAt": "2026-12-01T11:00:00Z", "problems": [], **extra}

    statuses = [_result("status", volumes=[
        entry(c1, decisionsId="d-1", decidedAt="2026-12-01T11:30:00Z"),
        entry(c2, state="received", volumeId=None),
        entry(c3, state="published", decisionsId="d-3"),
        entry(c4, state="refused", problems=[{"rule": "x"}]),
        {"ref": "xx-not-asked", "manifestId": "m", "state": "received"},
        entry(c5, decisionsId="d-5"),
    ])]
    decisions = [
        _result("decisions", response={"decisionsId": "d-1", "decidedAt": "2026-12-01T11:30:00Z",
                                       "manifestId": mid[c1], "records": [
                                           {"captuaRecordId": rec1, "decision": "approved", "decidedBy": "Ana",
                                            "decidedAt": "2026-12-01T11:00:00Z", "rotations": []}]}),
        _result("decisions", response={"decisionsId": "d-3", "decidedAt": "2026-12-01T11:30:00Z",
                                       "manifestId": "another", "records": []}),
        RuntimeError("decisions down"),
    ]
    run.poll(_transport(tracer, statuses=statuses, decisions=decisions))
    # The next tick: the failing set is read first after the cursor; Fisqua asks the unit to wait.
    run.poll(_transport(tracer, statuses=[_result("status", volumes=[entry(c5, decisionsId="d-5")])],
                        decisions=[_result("error", error="busy", retry_after=30.0)]),
             now=NOW + timedelta(minutes=10))
    run.poll(_transport(tracer), now=NOW + timedelta(minutes=11))


def s_poll_failures(client, db, root, tracer, run):
    """A status call that raises, one refused for the mode, and one with a configuration error."""
    _handed_over(client, db, root, 1)
    run.send(_transport(tracer, sends=[_result("delivered", external_id="fq-1", response={})]))
    run.poll(_transport(tracer, statuses=[RuntimeError("status down")]))
    run.poll(_transport(tracer, statuses=[_result("off_in_this_mode")]))
    run.poll(_transport(tracer, statuses=[_result("status", volumes=[
        {"ref": "xx-trace-001", "manifestId": None, "state": "received", "decisionsId": "d-9"}])],
        decisions=[_result("off_in_this_mode")]))
    run.poll(_transport(tracer, statuses=[_result("status", volumes=[])],
                        decisions=[_result("config_error", status_code=403, reason="token")]))
    run.poll(_transport(tracer, statuses=[_result("status", volumes=[
        {"ref": "xx-trace-001", "manifestId": None, "state": "received", "decisionsId": "d-9"}])],
        decisions=[_result("config_error", status_code=403, reason="token")]))
    run.send(_transport(tracer))


def _mode_switch(monkeypatch):
    """unit_mode.link_on answering False once `switch` has been set: a switch out of fisqua mode mid-pass."""
    from app.core import unit_mode
    real = unit_mode.link_on
    state = {"off": False}
    monkeypatch.setattr(unit_mode, "link_on", lambda db: real(db) and not state["off"])
    return state


def s_mode_switch_mid_pass(client, db, root, tracer, run, monkeypatch):
    """A switch out of fisqua mode during a send, a status call and a decisions read."""
    from app.models.fisqua import FisquaOutbox
    switch = _mode_switch(monkeypatch)
    vols = [_handed_over(client, db, root, n) for n in range(1, 4)]

    def off_after(method):
        def after(called):
            if called == method:
                switch["off"] = True
        return after

    run.send(_transport(tracer, sends=[_result("delivered", external_id="fq-1", response={})] * 3,
                        after=off_after("send_manifest")))
    switch["off"] = False
    run.send(_transport(tracer, sends=[_result("delivered", external_id="fq-2", response={})] * 3))
    mid = {r.volume_id: r.manifest_id for r in db.query(FisquaOutbox)}
    entries = [{"ref": v.stem, "manifestId": mid[v.col.id], "state": "review_pending",
                "decisionsId": f"d-{v.col.id}"} for v in vols]
    run.poll(_transport(tracer, statuses=[_result("status", volumes=entries)], after=off_after("get_status")))
    switch["off"] = False
    run.poll(_transport(tracer, statuses=[_result("status", volumes=entries)],
                        decisions=[_result("no_decisions")] * 3, after=off_after("get_decisions")))
    switch["off"] = False
    run.poll(_transport(tracer, statuses=[_result("status", volumes=entries)],
                        decisions=[_result("no_decisions")] * 3))


def s_promotion_races(client, db, root, tracer, run, monkeypatch):
    """A keep or a take-back committed while a manifest is built, for each way out of the build."""
    import sqlalchemy as sa

    from app.core import capture_manifest
    from app.core import image_upload_status
    from app.models.fisqua import FisquaOutbox
    kept = _handed_over(client, db, root, 1)
    refused_kept = _handed_over(client, db, root, 2, record_digest=False)
    moved = _handed_over(client, db, root, 3)
    refused_moved = _handed_over(client, db, root, 4, record_digest=False)
    differs = _handed_over(client, db, root, 5)
    differs_moved = _handed_over(client, db, root, 6)
    for v in (differs, differs_moved):
        db.execute(sa.text("UPDATE volumes SET external_id = :v WHERE id = :id"),
                   {"v": f"xx-other-{v.col.id}", "id": v.col.id})
    db.commit()
    real_build = capture_manifest.build_capture_manifest
    real_state = image_upload_status.volume_upload_state

    def change(volume_id):
        if volume_id in (kept.col.id, refused_kept.col.id, differs.col.id):
            db.execute(sa.text("UPDATE volumes SET kept_on_unit = 1 WHERE id = :id"), {"id": volume_id})
        else:
            db.execute(sa.update(FisquaOutbox).where(FisquaOutbox.volume_id == volume_id)
                       .values(state="withdrawn"))
        db.commit()

    def build(db_, volume, **kw):
        try:
            return real_build(db_, volume, **kw)
        finally:
            change(volume.id)

    def upload_state(db_, volume):
        state = real_state(db_, volume)
        if volume.id in (differs.col.id, differs_moved.col.id):
            change(volume.id)
        return state

    monkeypatch.setattr(capture_manifest, "build_capture_manifest", build)
    monkeypatch.setattr(image_upload_status, "volume_upload_state", upload_state)
    run.send(_transport(tracer))


def s_unreadable_stop_files(client, db, root, tracer, run, monkeypatch):
    """A stop file that is not JSON, one that is not an object, and a directory in its place."""
    from app.core import config
    from app.core.fisqua_outbox import CONFIG_ERROR_FILE
    _handed_over(client, db, root, 1)
    path = config.settings.data_dir / CONFIG_ERROR_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    run.send(_transport(tracer, sends=[_result("error", error="down")]))
    tracer.events.append(["stop file", path.exists()])
    path.write_text('["a list"]', encoding="utf-8")
    run.send(_transport(tracer, sends=[_result("error", error="down")]), now=NOW + timedelta(hours=1))
    tracer.events.append(["stop file", path.exists()])
    path.write_text('{"rebuild_unsent": true}', encoding="utf-8")
    run.send(_transport(tracer, sends=[_result("error", error="down")]), now=NOW + timedelta(hours=2))
    tracer.events.append(["stop file", path.exists()])
    path.unlink(missing_ok=True)
    path.mkdir()
    run.send(_transport(tracer, sends=[_result("error", error="down")]), now=NOW + timedelta(hours=3))
    tracer.events.append(["stop file", path.is_dir()])


def s_passes_that_raise(client, db, root, tracer, run, monkeypatch):
    """A send pass and a poll that raise inside their step."""
    from app.core import fisqua_decisions
    from app.core import image_upload_status
    _handed_over(client, db, root, 1)

    def boom(*args, **kwargs):
        raise RuntimeError("raised in the step")

    with monkeypatch.context() as m:
        m.setattr(image_upload_status, "volume_upload_state", boom)
        run.send(_transport(tracer))
    run.send(_transport(tracer, sends=[_result("delivered", external_id="fq-1", response={})]))
    from app.models.fisqua import FisquaOutbox
    mid = db.query(FisquaOutbox.manifest_id).scalar()
    with monkeypatch.context() as m:
        m.setattr(fisqua_decisions, "apply_decisions", boom)
        run.poll(_transport(tracer, statuses=[_result("status", volumes=[
            {"ref": "xx-trace-001", "manifestId": mid, "state": "review_pending", "decisionsId": "d-1"}])],
            decisions=[_result("decisions", response={})]))


def s_retest_skips_what_it_cannot_send(client, db, root, tracer, run, monkeypatch):
    """Under a version stop, a retest passes over a volume not yet received to the next one; none with no transport."""
    from app.core import config
    from app.core.fisqua_outbox import NullTransport
    _handed_over(client, db, root, 1, upload=False)
    _handed_over(client, db, root, 2)
    version = [{"rule": "version", "message": "unsupported"}]
    run.send(_transport(tracer, sends=[_result("refused", status_code=400, problems=version)]))
    wait = timedelta(seconds=config.settings.FISQUA_RETRY_MAX_SECONDS + 1)
    tracer.events.append(["step", "send with no transport"])
    tracer.on = True
    from app.core.fisqua_outbox_send import run_fisqua_outbox
    tracer.events.append(["result", run_fisqua_outbox(db, transport=NullTransport(), now=NOW + wait)])
    tracer.on = False
    run.send(_transport(tracer, sends=[_result("delivered", external_id="fq-2", response={})] * 3),
             now=NOW + wait)


def s_early_returns(client, db, root, tracer, run, monkeypatch):
    """A poll with no transport, and a pass and a poll with Fisqua not configured."""
    from pydantic import SecretStr

    from app.core import config
    from app.core.fisqua_outbox import NullTransport
    from app.core.fisqua_outbox_status import poll_fisqua_status
    _handed_over(client, db, root, 1)
    run.send(_transport(tracer, sends=[_result("delivered", external_id="fq-1", response={})]))
    tracer.events.append(["step", "poll with no transport"])
    tracer.on = True
    tracer.events.append(["result", poll_fisqua_status(db, transport=NullTransport(), now=NOW)])
    tracer.on = False
    monkeypatch.setattr(config.settings, "FISQUA_TOKEN", SecretStr(""))
    run.send(_transport(tracer))
    run.poll(_transport(tracer))

def _decisions_volume(client, db, root):
    """A volume of three pairs, a dual record with only its left image and a single record, delivered."""
    v = StagedVolume(db, root, stem="xx-trace-001", external_id="xx-trace-001", name="Tomo 1")
    recs = [v.record(status="captured", sequence=n) for n in (1, 2, 3)]
    lone = v.record(status="captured", sequence=4, layout=("left",))
    lone.capture_mode = "dual"
    single = v.record(status="captured", sequence=5, layout=("single",))
    db.commit()
    resp = _as(client, "operator").post(f"/volumes/{v.col.id}/promote")
    assert resp.status_code == 200, resp.text
    return v, (*recs, lone, single)


def _decision(rec_id, decision, **extra):
    return {"captuaRecordId": rec_id, "decision": decision, "decidedBy": " Ana Gómez ",
            "decidedAt": "2026-12-01T11:00:00Z", **extra}


def s_decisions(client, db, root, tracer, run, monkeypatch):
    """Two decisions sets with every kind of decision, request and skip, then one Fisqua repeats."""
    from app.models.fisqua import FisquaOutbox
    v, (a, b, c, lone, single) = _decisions_volume(client, db, root)
    run.send(_transport(tracer, sends=[_result("delivered", external_id="fq-1", response={})]))
    mid = db.query(FisquaOutbox.manifest_id).scalar()
    left_a = next(i for i in a.images if i.role == "left")
    first = {"decisionsId": "d-1", "decidedAt": "2026-12-01T11:30:00Z", "manifestId": mid, "records": [
        _decision(a.id, "approved", rotations=[
            {"captureId": left_a.capture_id, "role": "left", "quarterTurns": 1},
            {"captureId": left_a.capture_id, "role": "middle", "quarterTurns": 1},
            {"captureId": "nope", "role": "left", "quarterTurns": 2},
            {"captureId": left_a.capture_id, "role": "left", "quarterTurns": True},
            "not a rotation"]),
        _decision(b.id, "rejected", reason="blur", note=" movida ", side="left"),
        _decision(c.id, "excluded", note="duplicado"),
        _decision(lone.id, "missing_page", side="right", note="arrancada"),
        _decision(single.id, "approved", rotations="not a list"),
        _decision(single.id, "excluded", reason="blur"),
        _decision(single.id, "maybe"),
        _decision(str(b.id), "rejected", reason="other"),
        _decision(b.id, "rejected", reason="nonsense"),
        _decision(lone.id, "missing_page", side="right", note="x" * 3000),
        _decision(99999, "approved"),
        _decision(None, "approved"),
        "not a decision",
    ], "requests": [
        {"requestId": "r-1", "kind": "missing_opening", "afterRecordId": a.id, "count": 2,
         "expected": " f. 12r ", "note": "falta", "requestedBy": "Ana", "requestedAt": "2026-12-01T11:20:00Z"},
        {"requestId": "r-2", "kind": "missing_page", "afterRecordId": a.id},
        {"requestId": "r-3", "kind": "missing_opening", "afterRecordId": 99999},
        {"requestId": "r-4", "kind": "missing_opening", "afterRecordId": a.id, "count": 0},
        "not a request",
    ]}
    entry = {"ref": v.stem, "manifestId": mid, "state": "review_pending", "decisionsId": "d-1"}
    run.poll(_transport(tracer, statuses=[_result("status", volumes=[entry])],
                        decisions=[_result("decisions", response=first)]))
    tracer.events.append(["report", _report(db, v.col.id)])
    second = {"decisionsId": "d-2", "decidedAt": "2026-12-01T12:30:00Z", "manifestId": mid, "records": [
        _decision(a.id, "rejected", reason="glare", note="reflejo"),
        _decision(b.id, "rejected", reason="blur", note="movida", side="left"),
        _decision(c.id, "approved"),
        _decision(single.id, "approved"),
    ]}
    entry = {**entry, "decisionsId": "d-2"}
    run.poll(_transport(tracer, statuses=[_result("status", volumes=[entry])],
                        decisions=[_result("decisions", response=second)]), now=NOW + timedelta(minutes=10))
    tracer.events.append(["report", _report(db, v.col.id)])
    run.poll(_transport(tracer, statuses=[_result("status", volumes=[entry])],
                        decisions=[_result("decisions", response=second)]), now=NOW + timedelta(minutes=20))


def s_decisions_that_cannot_apply(client, db, root, tracer, run, monkeypatch):
    """Sets with no id, a transition refused part-way, a set that raises, and one for a volume with no status."""
    from fastapi import HTTPException

    from app.api import records_status
    from app.core.fisqua_decisions import apply_decisions
    from app.models.fisqua import FisquaOutbox
    v, (a, b, c, lone, single) = _decisions_volume(client, db, root)
    run.send(_transport(tracer, sends=[_result("delivered", external_id="fq-1", response={})]))
    mid = db.query(FisquaOutbox.manifest_id).scalar()

    def apply(body, now=NOW):
        tracer.events.append(["step", "apply"])
        tracer.on = True
        try:
            tracer.events.append(["result", apply_decisions(db, v.col.id, body, now)])
        finally:
            tracer.on = False

    apply("not a body")
    apply({"decisionsId": 5, "records": []})
    apply({"decisionsId": "d-0", "records": {}})
    apply({"decisionsId": "d-0", "manifestId": "another", "records": []})
    real = records_status._apply_status_change

    def refuse_approvals(db_, rec, status, *args, **kwargs):
        if status == "approved":
            raise HTTPException(status_code=409, detail="refused")
        return real(db_, rec, status, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(records_status, "_apply_status_change", refuse_approvals)
        apply({"decisionsId": "d-1", "manifestId": mid, "records": [_decision(a.id, "approved"),
                                                                     _decision(b.id, "excluded")]})
    with monkeypatch.context() as m:
        m.setattr(records_status, "reject_locked_record",
                  lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("raised while rejecting")))
        apply({"decisionsId": "d-2", "manifestId": mid, "records": [_decision(c.id, "rejected", reason="blur")]})
    apply({"decisionsId": "d-1", "manifestId": mid, "records": []})
    tracer.events.append(["report", _report(db, v.col.id)])


def _report(db, volume_id):
    from app.models.fisqua import FisquaStatus
    from app.models.record import Record
    db.expire_all()
    status = db.get(FisquaStatus, volume_id)
    records = [[r.id, r.status, r.sequence, r.missing_side, r.missing_request_id,
                [[i.role, i.rotation_correction_quarter_turns] for i in sorted(r.images, key=lambda i: i.id)
                 if i.is_current],
                [[j.predefined_reason, j.comment, j.rejected_by, j.side] for j in sorted(r.rejections,
                                                                                         key=lambda j: j.id)]]
               for r in db.query(Record).filter(Record.volume_id == volume_id).order_by(Record.id)]
    return {"decisions_id": status.decisions_id if status else None,
            "stale_id": status.decisions_stale_id if status else None,
            "report": status.decisions_report if status else None, "records": records}


SCENARIOS = {name[2:]: fn for name, fn in globals().items() if name.startswith("s_") and callable(fn)}


@pytest.mark.unit
@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_the_outbox_trace_is_the_stored_one(client, db_session, override_projects_root, fisqua, fixed_ids,
                                            monkeypatch, name):
    import inspect
    scenario = SCENARIOS[name]
    extra = {"monkeypatch": monkeypatch} if "monkeypatch" in inspect.signature(scenario).parameters else {}
    with Tracer(db_session) as tracer:
        scenario(client, db_session, override_projects_root, tracer, Run(db_session, tracer), **extra)
    got = "\n".join(json.dumps(e, ensure_ascii=False, default=str) for e in tracer.events) + "\n"
    path = GOLDEN / f"{name}.jsonl"
    if os.environ.get("CAPTUA_WRITE_GOLDEN") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(got, encoding="utf-8")
    assert got == path.read_text(encoding="utf-8")
