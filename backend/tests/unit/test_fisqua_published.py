"""Published volumes (contract 1.2 §9.2 and §9.3 as amended 2026-12-21, NEH-517).

`published` is settled, not final: the unit asks about a volume settled at
`published` for its newest sent manifest every hour and once at startup, in
the same batches, call budget and cursor as every other volume, and a new
decisionsId or another state returns it to the ten-minute poll. `refused`
and `superseded` stay final.

The poll records the published manifest (fisqua_status.published_manifest_id),
and the records that manifest lists are protected: no role may delete one,
and no reorder may change their relative order.

    python -m pytest tests/unit/test_fisqua_published.py

Version: 0.5.1
"""

import uuid
from datetime import datetime, timedelta

import httpx
import pytest

from tests.unit.test_capture_manifest_export import TENANT, StagedVolume, _as, tenant, vol  # noqa: F401
from tests.unit.test_fisqua_decisions import Fisqua, _approve, _decide, _refresh, _reject, handed  # noqa: F401
from tests.unit.test_fisqua_http import Server, _ok, _send, _transport
from tests.unit.test_fisqua_outbox import (  # noqa: F401
    FakeTransport, _entry, _handover, _rows, _status, _take_back, fisqua,
)

T0 = datetime(2026, 12, 21, 12, 0, 0)
TICK = timedelta(minutes=10)
HOUR = timedelta(hours=1)


def _poll(db, transport, now):
    from app.core.fisqua_outbox_status import poll_fisqua_status
    return poll_fisqua_status(db, transport=transport, now=now)


def _sent(db, root, n, status=None, prefix="xx-pub"):
    """`n` volumes, each with one delivered manifest; with `status`, Fisqua's word on that manifest."""
    from app.core.fisqua_outbox import _now
    from app.models.fisqua import FisquaOutbox, FisquaStatus
    made = []
    for i in range(1, n + 1):
        v = StagedVolume(db, root, stem=f"{prefix}-{i:03d}", name=f"{prefix}{i}", external_id=f"{prefix}-{i:03d}")
        mid = str(uuid.uuid4())
        db.add(FisquaOutbox(volume_id=v.col.id, manifest_id=mid, stem=v.stem, state="delivered",
                            attempts=1, delivered_at=_now(), created_at=_now()))
        if status is not None:
            db.add(FisquaStatus(volume_id=v.col.id, manifest_id=mid, status=status, status_checked_at=_now()))
        made.append((v.col.external_id, v.col.id, mid))
    db.commit()
    return made


class EchoTransport(FakeTransport):
    """Answers each status call with an entry for every reference asked for, in the state `states` gives it."""

    def __init__(self, states):
        super().__init__()
        self.states = states

    def get_status(self, refs):
        self.polled.append(list(refs))
        return _status(*(_entry(ref, self.states[ref][1], state=self.states[ref][0]) for ref in refs))


def _status_row(db, volume_id):
    from app.models.fisqua import FisquaStatus
    db.expire_all()
    return db.get(FisquaStatus, volume_id)


# ---------------------------------------------------------------------------
# The states
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_published_is_settled_and_only_refused_and_superseded_are_final():
    from app.core import fisqua_contract as fc
    assert fc.FINAL_STATES == ("refused", "superseded")
    assert fc.STATE_PUBLISHED == "published"
    assert fc.STATE_PUBLISHED in fc.STATES and fc.STATE_PUBLISHED not in fc.FINAL_STATES


@pytest.mark.unit
def test_published_volumes_are_asked_about_every_hour_by_default():
    from app.core import config
    assert config.settings.FISQUA_PUBLISHED_POLL_INTERVAL_SECONDS == 3600
    assert config.settings.FISQUA_POLL_INTERVAL_SECONDS == 600


# ---------------------------------------------------------------------------
# Polling published volumes
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_published_volume_is_asked_about_at_startup_then_every_hour(
        client, db_session, override_projects_root, fisqua):
    from app.core.fisqua_outbox_status import volumes_to_poll
    [(ref, cid, mid)] = _sent(db_session, override_projects_root, 1, status="published")
    # Settled, so not among the volumes asked about every ten minutes.
    assert ref not in volumes_to_poll(db_session)

    transport = FakeTransport(statuses=[_status(_entry(ref, mid, state="published"))] * 3)
    assert _poll(db_session, transport, T0)["calls"] == 1  # the first tick after startup
    for n in range(1, 5):
        assert _poll(db_session, transport, T0 + n * TICK)["calls"] == 0
    # Due one tick before the hour, so a late tick never pushes a round much past it.
    assert _poll(db_session, transport, T0 + 5 * TICK)["calls"] == 1
    assert _poll(db_session, transport, T0 + 6 * TICK)["calls"] == 0
    assert transport.polled == [[ref], [ref]]


@pytest.mark.unit
def test_a_restart_asks_about_published_volumes_at_its_first_tick(
        client, db_session, override_projects_root, fisqua, monkeypatch):
    from app.core import fisqua_outbox_status
    [(ref, cid, mid)] = _sent(db_session, override_projects_root, 1, status="published")
    transport = FakeTransport(statuses=[_status(_entry(ref, mid, state="published"))] * 2)
    _poll(db_session, transport, T0)
    assert _poll(db_session, transport, T0 + TICK)["calls"] == 0
    # A new process starts with nothing asked.
    monkeypatch.setattr(fisqua_outbox_status, "_published_round_at", None)
    monkeypatch.setattr(fisqua_outbox_status, "_published_owed", None)
    assert _poll(db_session, transport, T0 + 2 * TICK)["calls"] == 1


@pytest.mark.unit
@pytest.mark.parametrize("final", ["refused", "superseded"])
def test_refused_and_superseded_are_never_asked_about_again(
        client, db_session, override_projects_root, fisqua, final):
    _sent(db_session, override_projects_root, 1, status=final)
    transport = FakeTransport()
    for n in range(0, 13):
        assert _poll(db_session, transport, T0 + n * TICK)["calls"] == 0
    assert transport.polled == []


@pytest.mark.unit
def test_published_references_share_the_batches_with_the_others(
        client, db_session, override_projects_root, fisqua):
    published = _sent(db_session, override_projects_root, 2, status="published", prefix="xx-pub")
    running = _sent(db_session, override_projects_root, 2, status="running", prefix="xx-run")
    transport = EchoTransport({r: ("published" if (r, c, m) in published else "running", m)
                               for r, c, m in published + running})
    _poll(db_session, transport, T0)
    assert transport.polled == [sorted(r for r, _, _ in published + running)]
    _poll(db_session, transport, T0 + TICK)
    assert transport.polled[1] == sorted(r for r, _, _ in running)


@pytest.mark.unit
def test_a_published_volume_cut_off_by_the_budget_is_asked_at_the_next_tick(
        client, db_session, override_projects_root, fisqua, monkeypatch):
    """A round of published volumes owes the ones the budget left out, and asks for them at the next tick."""
    from app.core import fisqua_contract, fisqua_outbox
    monkeypatch.setattr(fisqua_contract, "MAX_REFS_PER_CALL", 1)

    class OneCallATick:
        left = 1

        def take(self, reserve=0):
            if self.left <= 0:
                return False
            self.left -= 1
            return True

        def cooling(self):
            return False

        def cool_down(self, seconds):
            pass

    budget = OneCallATick()
    monkeypatch.setattr(fisqua_outbox, "call_budget", budget)
    published = _sent(db_session, override_projects_root, 3, status="published")
    transport = EchoTransport({r: ("published", m) for r, _, m in published})
    for n in range(4):
        budget.left = 1
        _poll(db_session, transport, T0 + n * TICK)
    assert sorted(c[0] for c in transport.polled) == sorted(r for r, _, _ in published)
    assert len(transport.polled) == 3  # each once in the round; the fourth tick owes nothing
    budget.left = 1
    _poll(db_session, transport, T0 + HOUR)
    assert len(transport.polled) == 4


@pytest.mark.unit
def test_a_published_volume_with_a_retake_returns_to_the_ten_minute_poll(client, db_session, handed):
    from app.core.fisqua_outbox_status import volumes_to_poll
    vol, (a, b), row, fake = handed
    fake.status["state"] = "published"
    _poll(db_session, _transport(fake), T0)
    assert vol.stem not in volumes_to_poll(db_session)
    assert _poll(db_session, _transport(fake), T0 + TICK)["calls"] == 0

    _decide(fake, row, [_reject(a)], decisions_id="d-retake")
    assert fake.status["state"] == "retakes_requested"
    result = _poll(db_session, _transport(fake), T0 + HOUR)
    assert result["decisions_applied"] == 1
    assert _refresh(db_session, a).status == "rejected"
    assert vol.stem in volumes_to_poll(db_session)
    assert _poll(db_session, _transport(fake), T0 + HOUR + TICK)["calls"] == 1


@pytest.mark.unit
def test_a_volume_in_review_returns_to_retakes_with_a_new_decisions_set(client, db_session, handed):
    """Contract 1.12 §9.3: review_pending -> retakes_requested with a new decisionsId, on a volume never published."""
    vol, (a, b), row, fake = handed
    _decide(fake, row, [_approve(a), _approve(b)], decisions_id="d-qc")
    assert fake.status["state"] == "review_pending"
    assert _poll(db_session, _transport(fake), T0)["decisions_applied"] == 1
    assert [_refresh(db_session, r).status for r in (a, b)] == ["approved", "approved"]

    _decide(fake, row, [_reject(a), _approve(b)], decisions_id="d-review")
    assert fake.status["state"] == "retakes_requested"
    result = _poll(db_session, _transport(fake), T0 + TICK)
    assert (result["calls"], result["decisions_applied"]) == (1, 1)
    assert [_refresh(db_session, r).status for r in (a, b)] == ["rejected", "approved"]
    status = _status_row(db_session, vol.col.id)
    assert (status.status, status.decisions_id, status.published_manifest_id) == (
        "retakes_requested", "d-review", None)


@pytest.mark.unit
@pytest.mark.parametrize("rule, message", [
    ("published-opening-missing", "The volume is published with pages this handover lacks: record {}"),
    ("published-order-changed", "The volume is published with these openings in another order: record {}"),
])
def test_a_refusal_over_published_openings_is_kept_and_a_corrected_manifest_is_sent(
        client, db_session, vol, fisqua, rule, message):
    """Contract 1.12 §9.2: 422 with either rule is a plain refusal; a corrected manifest goes under a new id."""
    rec = vol.record(status="captured")
    _handover(client, vol.col)
    problem = {"rule": rule, "message": message.format(rec.id), "stem": vol.stem,
               "referenceCode": vol.col.external_id, "captuaRecordIds": [rec.id]}
    _send(db_session, Server(httpx.Response(422, json={"problems": [problem]})))
    [refused] = _rows(db_session, vol.col)
    assert (refused.state, refused.refusal, refused.problems) == ("refused", "fisqua", [problem])
    shown = _as(client, "reviewer").get(f"/volumes/{vol.col.id}/offsite").json()["fisqua"]
    assert shown["config_error"] is None
    assert shown["outbox"][0]["problems"] == [problem]

    _take_back(client, vol.col)
    _handover(client, vol.col)
    _send(db_session, Server(_ok()))
    rows = _rows(db_session, vol.col)
    assert sorted(r.state for r in rows) == ["delivered", "refused"]
    assert len({r.manifest_id for r in rows}) == 2


# ---------------------------------------------------------------------------
# The published manifest
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_poll_records_the_published_manifest_and_keeps_it(
        client, db_session, override_projects_root, fisqua):
    [(ref, cid, mid)] = _sent(db_session, override_projects_root, 1)
    _poll(db_session, FakeTransport(statuses=[_status(_entry(ref, mid, state="review_pending"))]), T0)
    assert _status_row(db_session, cid).published_manifest_id is None
    _poll(db_session, FakeTransport(statuses=[_status(_entry(ref, mid, state="published"))]), T0 + TICK)
    assert _status_row(db_session, cid).published_manifest_id == mid
    # A retake later does not clear it.
    _poll(db_session, FakeTransport(statuses=[_status(_entry(ref, mid, state="retakes_requested"))]), T0 + HOUR)
    st = _status_row(db_session, cid)
    assert st.status == "retakes_requested" and st.published_manifest_id == mid


@pytest.mark.unit
def test_a_later_published_manifest_replaces_the_recorded_one(
        client, db_session, override_projects_root, fisqua):
    from app.core.fisqua_outbox import _now
    from app.models.fisqua import FisquaOutbox
    [(ref, cid, mid)] = _sent(db_session, override_projects_root, 1)
    _poll(db_session, FakeTransport(statuses=[_status(_entry(ref, mid, state="published"))]), T0)
    newer = str(uuid.uuid4())
    db_session.add(FisquaOutbox(volume_id=cid, manifest_id=newer, stem="s", state="delivered", attempts=1,
                                delivered_at=_now(), created_at=_now()))
    db_session.commit()
    # Fisqua still reporting the older manifest as published does not move it.
    _poll(db_session, FakeTransport(statuses=[_status(_entry(ref, mid, state="published"))]), T0 + TICK)
    assert _status_row(db_session, cid).published_manifest_id == mid
    _poll(db_session, FakeTransport(statuses=[_status(_entry(ref, newer, state="published"))]), T0 + 2 * TICK)
    assert _status_row(db_session, cid).published_manifest_id == newer


@pytest.mark.unit
def test_published_for_a_manifest_the_unit_did_not_send_last_is_not_recorded(
        client, db_session, override_projects_root, fisqua):
    [(ref, cid, mid)] = _sent(db_session, override_projects_root, 1)
    _poll(db_session, FakeTransport(statuses=[_status(_entry(ref, "someone-else", state="published"))]), T0)
    assert _status_row(db_session, cid).published_manifest_id is None


@pytest.mark.unit
@pytest.mark.parametrize("state", ["retakes_requested", "registered", "in_capture_qc", "review_pending", "published"])
def test_the_last_published_manifest_is_recorded_in_any_state(
        client, db_session, override_projects_root, fisqua, state):
    """§9.3 publishedManifestId: the unit learns of a publication it never saw as a state."""
    [(ref, cid, mid)] = _sent(db_session, override_projects_root, 1)
    entry = {**_entry(ref, mid, state=state), "publishedManifestId": mid}
    _poll(db_session, FakeTransport(statuses=[_status(entry)]), T0)
    st = _status_row(db_session, cid)
    assert (st.status, st.published_manifest_id) == (state, mid)
    # An answer without the field does not clear it.
    _poll(db_session, FakeTransport(statuses=[_status(_entry(ref, mid, state="in_capture_qc"))]), T0 + HOUR)
    assert _status_row(db_session, cid).published_manifest_id == mid


@pytest.mark.unit
def test_the_last_published_manifest_may_be_an_earlier_one_than_the_current(
        client, db_session, override_projects_root, fisqua):
    from app.core.fisqua_outbox import _now
    from app.models.fisqua import FisquaOutbox
    [(ref, cid, older)] = _sent(db_session, override_projects_root, 1)
    newer = str(uuid.uuid4())
    db_session.add(FisquaOutbox(volume_id=cid, manifest_id=newer, stem="s", state="delivered", attempts=1,
                                delivered_at=_now(), created_at=_now()))
    db_session.commit()
    entry = {**_entry(ref, newer, state="in_capture_qc"), "publishedManifestId": older}
    _poll(db_session, FakeTransport(statuses=[_status(entry)]), T0)
    st = _status_row(db_session, cid)
    assert (st.manifest_id, st.published_manifest_id) == (newer, older)


@pytest.mark.unit
@pytest.mark.parametrize("value", ["unknown-id", "other-volume", "", None, 7, ["x"], {"id": "x"}, "x" * 300, "a\x00b"])
def test_a_published_manifest_the_unit_did_not_send_for_the_volume_is_ignored(
        client, db_session, override_projects_root, fisqua, value):
    [(ref, cid, mid), (_ref2, _cid2, other)] = _sent(db_session, override_projects_root, 2)
    value = other if value == "other-volume" else value
    _poll(db_session, FakeTransport(statuses=[_status(_entry(ref, mid, state="published"))]), T0)
    entry = {**_entry(ref, mid, state="retakes_requested"), "publishedManifestId": value}
    result = _poll(db_session, FakeTransport(statuses=[_status(entry)]), T0 + HOUR)
    assert result["status"] == "done"
    st = _status_row(db_session, cid)
    assert (st.status, st.published_manifest_id) == ("retakes_requested", mid)


@pytest.mark.unit
def test_a_refused_manifest_named_as_published_is_ignored(client, db_session, override_projects_root, fisqua):
    from app.core.fisqua_outbox import _now
    from app.models.fisqua import FisquaOutbox
    [(ref, cid, mid)] = _sent(db_session, override_projects_root, 1)
    refused = str(uuid.uuid4())
    db_session.add(FisquaOutbox(volume_id=cid, manifest_id=refused, stem="s", state="refused", refusal="fisqua",
                                attempts=1, created_at=_now()))
    db_session.commit()
    for named, recorded in ((refused, None), (mid, mid), (refused, mid)):
        entry = {**_entry(ref, mid, state="retakes_requested"), "publishedManifestId": named}
        _poll(db_session, FakeTransport(statuses=[_status(entry)]), T0)
        assert _status_row(db_session, cid).published_manifest_id == recorded


@pytest.mark.unit
def test_a_retake_on_a_publication_the_unit_never_saw_leaves_the_record_protected(client, db_session, handed):
    """Published and reopened between two polls: the rejected record cannot be deleted, and can be captured again."""
    vol, (a, b), row, fake = handed
    _decide(fake, row, [_reject(a), _approve(b)], decisions_id="d-retake")
    fake.status["publishedManifestId"] = row.manifest_id
    assert _poll(db_session, _transport(fake), T0)["decisions_applied"] == 1
    assert _refresh(db_session, a).status == "rejected"
    for role in ("operator", "admin"):
        for rec in (a, b):
            assert _as(client, role).delete(f"/records/{rec.id}").status_code == 409
    from app.core.published_records import published_record_ids
    assert published_record_ids(db_session, vol.col.id) == [a.id, b.id]


# ---------------------------------------------------------------------------
# Protecting published records
# ---------------------------------------------------------------------------

@pytest.fixture
def published(client, db_session, handed):
    """`handed`, with Fisqua reporting the delivered manifest published."""
    vol, recs, row, fake = handed
    fake.status["state"] = "published"
    _poll(db_session, _transport(fake), T0)
    assert _status_row(db_session, vol.col.id).published_manifest_id == row.manifest_id
    return vol, recs, row, fake


def _reorder(client, col, ids, role="admin"):
    return _as(client, role).patch(f"/volumes/{col.id}/records/reorder", json={"ordered_ids": ids})


@pytest.mark.unit
@pytest.mark.parametrize("role", ["admin", "operator"])
def test_no_role_can_delete_a_published_record(client, db_session, published, role):
    from app.core.published_records import PUBLISHED_DELETE_DETAIL
    vol, (a, b), row, fake = published
    resp = _as(client, role).delete(f"/records/{a.id}")
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == PUBLISHED_DELETE_DETAIL
    assert _refresh(db_session, a) is not None


@pytest.mark.unit
def test_a_published_record_stays_protected_after_a_take_back(client, db_session, published):
    from app.core.published_records import PUBLISHED_DELETE_DETAIL
    from tests.unit.test_fisqua_outbox import _take_back
    vol, (a, b), row, fake = published
    _take_back(client, vol.col)
    assert _refresh(db_session, a).status == "captured"
    resp = _as(client, "operator").delete(f"/records/{a.id}")
    assert resp.status_code == 409 and resp.json()["detail"] == PUBLISHED_DELETE_DETAIL


@pytest.mark.unit
def test_a_record_added_after_publication_can_be_deleted(client, db_session, published):
    vol, (a, b), row, fake = published
    c = vol.record(status="captured")
    resp = _as(client, "operator").delete(f"/records/{c.id}")
    assert resp.status_code == 200, resp.text


@pytest.mark.unit
def test_records_of_a_volume_never_published_are_deleted_as_before(client, db_session, handed):
    vol, (a, b), row, fake = handed
    fake.status["state"] = "review_pending"
    _poll(db_session, _transport(fake), T0)
    resp = _as(client, "admin").delete(f"/records/{a.id}")
    assert resp.status_code == 200, resp.text


@pytest.mark.unit
def test_a_reorder_that_swaps_published_records_is_refused(client, db_session, published):
    from app.core.published_records import PUBLISHED_REORDER_DETAIL
    vol, (a, b), row, fake = published
    resp = _reorder(client, vol.col, [b.id, a.id])
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == PUBLISHED_REORDER_DETAIL
    assert [_refresh(db_session, r).sequence for r in (a, b)] == [1, 2]


@pytest.mark.unit
def test_a_new_record_can_go_anywhere_between_published_ones(client, db_session, published):
    from app.core.published_records import PUBLISHED_REORDER_DETAIL
    vol, (a, b), row, fake = published
    c = vol.record(status="captured")
    for order in ([c.id, a.id, b.id], [a.id, c.id, b.id], [a.id, b.id, c.id]):
        resp = _reorder(client, vol.col, order)
        assert resp.status_code == 200, (order, resp.text)
        assert [_refresh(db_session, r).sequence for r in (a, c, b)] == [order.index(x) + 1
                                                                       for x in (a.id, c.id, b.id)]
    resp = _reorder(client, vol.col, [b.id, c.id, a.id])
    assert resp.status_code == 409 and resp.json()["detail"] == PUBLISHED_REORDER_DETAIL


@pytest.mark.unit
def test_a_volume_never_published_is_reordered_as_before(client, db_session, handed):
    vol, (a, b), row, fake = handed
    resp = _reorder(client, vol.col, [b.id, a.id])
    assert resp.status_code == 200, resp.text


@pytest.mark.unit
def test_published_record_ids_come_from_the_published_manifest(client, db_session, published):
    from app.core.published_records import published_record_ids
    vol, (a, b), row, fake = published
    assert published_record_ids(db_session, vol.col.id) == [a.id, b.id]
    assert [r["captuaRecordId"] for r in row.manifest["volumes"][0]["records"]] == [a.id, b.id]


@pytest.mark.unit
def test_the_relative_order_check():
    from app.core.published_records import keeps_published_order
    assert keeps_published_order([1, 2, 3], [1, 9, 2, 8, 3])
    assert keeps_published_order([1, 2, 3], [9, 1, 2, 3])
    assert not keeps_published_order([1, 2, 3], [2, 1, 3])
    assert not keeps_published_order([1, 2, 3], [1, 3, 9, 2])
    # A published id absent from the volume does not count.
    assert keeps_published_order([1, 2, 3], [1, 3])
    assert keeps_published_order([], [5, 4])


# ---------------------------------------------------------------------------
# Round 2: moves, image deletes, transient failures, drift
# ---------------------------------------------------------------------------

def _other_volume(db, root):
    return StagedVolume(db, root, stem="xx-other-001", name="Other", external_id="xx-other-001")


@pytest.mark.unit
@pytest.mark.parametrize("role", ["admin", "operator"])
def test_no_role_can_move_a_published_record_to_another_volume(
        client, db_session, published, override_projects_root, role):
    from app.core.published_records import PUBLISHED_MOVE_DETAIL
    vol, (a, b), row, fake = published
    other = _other_volume(db_session, override_projects_root)
    resp = _as(client, role).patch(f"/records/{a.id}", json={"volume_id": other.col.id})
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == PUBLISHED_MOVE_DETAIL
    assert _refresh(db_session, a).volume_id == vol.col.id


@pytest.mark.unit
def test_a_published_record_cannot_be_moved_after_a_take_back(
        client, db_session, published, override_projects_root):
    """A take-back makes the record the operator's again; the published refusal still comes first."""
    from app.core.published_records import PUBLISHED_MOVE_DETAIL
    from tests.unit.test_fisqua_outbox import _take_back
    vol, (a, b), row, fake = published
    _take_back(client, vol.col)
    other = _other_volume(db_session, override_projects_root)
    resp = _as(client, "operator").patch(f"/records/{a.id}", json={"volume_id": other.col.id})
    assert resp.status_code == 409 and resp.json()["detail"] == PUBLISHED_MOVE_DETAIL
    # Nor out of every volume, into its project.
    resp = _as(client, "operator").post(f"/projects/{vol.project.id}/add_record/{a.id}")
    assert resp.status_code == 409 and resp.json()["detail"] == PUBLISHED_MOVE_DETAIL
    assert _refresh(db_session, a).volume_id == vol.col.id


@pytest.mark.unit
def test_a_published_placeholder_cannot_be_moved_out(client, db_session, published, override_projects_root):
    """A placeholder has no image in the bucket, so only the published refusal holds it in its volume."""
    from app.core.published_records import PUBLISHED_MOVE_DETAIL
    from app.models.fisqua import FisquaOutbox
    vol, (a, b), row, fake = published
    c = vol.record(status="captured", layout=(), upload=False)
    # The published manifest lists the placeholder, as one handed over with the volume would be.
    stored = db_session.get(FisquaOutbox, row.id)
    manifest = json_copy(stored.manifest)
    manifest["volumes"][0]["records"].append({"captuaRecordId": c.id, "sequence": 3, "images": []})
    stored.manifest = manifest
    db_session.commit()
    other = _other_volume(db_session, override_projects_root)
    resp = _as(client, "operator").patch(f"/records/{c.id}", json={"volume_id": other.col.id})
    assert resp.status_code == 409 and resp.json()["detail"] == PUBLISHED_MOVE_DETAIL


def json_copy(value):
    import json
    return json.loads(json.dumps(value))


@pytest.mark.unit
def test_move_records_is_refused_whole_and_names_the_published_records(
        client, db_session, published, override_projects_root):
    from app.core.published_records import PUBLISHED_MOVE_DETAIL
    vol, (a, b), row, fake = published
    vol.record(status="captured")
    other = _other_volume(db_session, override_projects_root)
    resp = _as(client, "admin").post(f"/volumes/{vol.col.id}/move-records?target_volume_id={other.col.id}")
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == {"message": PUBLISHED_MOVE_DETAIL, "blocking_record_ids": [a.id, b.id]}
    assert {_refresh(db_session, r).volume_id for r in (a, b)} == {vol.col.id}


@pytest.mark.unit
def test_a_record_added_after_publication_moves_as_before(client, db_session, published, override_projects_root):
    vol, (a, b), row, fake = published
    c = vol.record(status="captured", upload=False)
    other = _other_volume(db_session, override_projects_root)
    resp = _as(client, "operator").patch(f"/records/{c.id}", json={"volume_id": other.col.id})
    assert resp.status_code == 200, resp.text


@pytest.mark.unit
@pytest.mark.parametrize("role", ["admin", "operator"])
def test_no_role_can_delete_an_image_of_a_published_record(client, db_session, published, role):
    from app.core.published_records import PUBLISHED_IMAGE_DELETE_DETAIL
    vol, (a, b), row, fake = published
    img = a.images[0]
    resp = _as(client, role).delete(f"/records/images/{img.id}")
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == PUBLISHED_IMAGE_DELETE_DETAIL
    assert len(_refresh(db_session, a).images) == 2


@pytest.mark.unit
def test_an_image_of_a_record_added_after_publication_can_be_deleted(client, db_session, published):
    vol, (a, b), row, fake = published
    c = vol.record(status="captured", upload=False)
    resp = _as(client, "operator").delete(f"/records/images/{c.images[0].id}")
    assert resp.status_code == 200, resp.text


@pytest.mark.unit
@pytest.mark.parametrize("failure", ["error", "retry_after", "server"])
def test_a_published_volume_whose_call_failed_is_asked_again_at_the_next_tick(
        client, db_session, override_projects_root, fisqua, failure):
    from app.core.fisqua_outbox import TransportResult
    [(ref, cid, mid)] = _sent(db_session, override_projects_root, 1, status="published")
    failed = {"error": TransportResult(outcome="error", error="timeout"),
              "retry_after": TransportResult(outcome="error", error="429", status_code=429, retry_after=0.0),
              "server": TransportResult(outcome="error", error="503", status_code=503)}[failure]
    transport = FakeTransport(statuses=[failed, _status(_entry(ref, mid, state="published"))])
    _poll(db_session, transport, T0)
    assert _poll(db_session, transport, T0 + TICK)["calls"] == 1
    assert _poll(db_session, transport, T0 + 2 * TICK)["calls"] == 0
    assert transport.polled == [[ref], [ref]]


@pytest.mark.unit
def test_a_published_volume_left_by_a_configuration_stop_is_still_owed(
        client, db_session, override_projects_root, fisqua, monkeypatch):
    from app.core import fisqua_outbox_status
    from app.core.fisqua_outbox import TransportResult
    [(ref, cid, mid)] = _sent(db_session, override_projects_root, 1, status="published")
    transport = FakeTransport(statuses=[TransportResult(outcome="config_error", status_code=401, reason="token")])
    _poll(db_session, transport, T0)
    assert ref in fisqua_outbox_status._published_owed


@pytest.mark.unit
def test_a_round_begins_one_tick_before_the_hour(client, db_session, override_projects_root, fisqua):
    """Ticks drift a little later each time; a round due within one tick of the hour begins at that tick."""
    [(ref, cid, mid)] = _sent(db_session, override_projects_root, 1, status="published")
    transport = FakeTransport(statuses=[_status(_entry(ref, mid, state="published"))] * 3)
    _poll(db_session, transport, T0)
    assert _poll(db_session, transport, T0 + timedelta(minutes=49, seconds=59))["calls"] == 0
    assert _poll(db_session, transport, T0 + timedelta(minutes=50))["calls"] == 1


@pytest.mark.unit
def test_a_published_reference_the_answer_left_out_stays_owed(
        client, db_session, override_projects_root, fisqua):
    from app.core import fisqua_outbox_status
    [(r1, c1, m1), (r2, c2, m2)] = _sent(db_session, override_projects_root, 2, status="published")
    transport = FakeTransport(statuses=[_status(_entry(r1, m1, state="published")),
                                        _status(_entry(r2, m2, state="published"))])
    _poll(db_session, transport, T0)
    assert fisqua_outbox_status._published_owed == {r2}
    _poll(db_session, transport, T0 + TICK)
    assert transport.polled == [sorted([r1, r2]), [r2]]
    assert not fisqua_outbox_status._published_owed


@pytest.mark.unit
def test_an_entry_for_a_reference_not_asked_for_does_not_pay_off_the_round(
        client, db_session, override_projects_root, fisqua):
    from app.core import fisqua_outbox_status
    [(ref, cid, mid)] = _sent(db_session, override_projects_root, 1, status="published")
    transport = FakeTransport(statuses=[_status(_entry("xx-someone-else", mid, state="published"))])
    _poll(db_session, transport, T0)
    assert fisqua_outbox_status._published_owed == {ref}


@pytest.mark.unit
@pytest.mark.parametrize("failing", [1, 2])
def test_published_and_its_manifest_are_written_in_one_commit(
        client, db_session, override_projects_root, fisqua, monkeypatch, failing):
    """A commit that fails while the answer is kept leaves both the status and the manifest as they were, or both written."""
    [(ref, cid, mid)] = _sent(db_session, override_projects_root, 1, status="running")
    commit = db_session.commit
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == failing:
            raise RuntimeError("disk full")
        return commit()
    monkeypatch.setattr(db_session, "commit", flaky)
    transport = FakeTransport(statuses=[_status(dict(_entry(ref, mid, state="published"), decisionsId="d-1"))])
    _poll(db_session, transport, T0)
    monkeypatch.setattr(db_session, "commit", commit)
    db_session.rollback()
    st = _status_row(db_session, cid)
    assert (st.status == "published") == (st.published_manifest_id == mid), (st.status, st.published_manifest_id)


# ---------------------------------------------------------------------------
# Round 4: page roles, uploads and page exchange on published records
# ---------------------------------------------------------------------------

def _jpeg_bytes():
    from tests.unit.test_upload_in_manifest import _jpeg
    return _jpeg()


@pytest.mark.unit
@pytest.mark.parametrize("role", ["admin", "operator"])
def test_no_role_can_change_the_page_of_an_image_of_a_published_record(client, db_session, published, role):
    from app.core.published_records import PUBLISHED_ROLE_DETAIL
    from tests.unit.test_fisqua_outbox import _take_back
    vol, (a, b), row, fake = published
    img = next(i for i in a.images if i.role == "left")
    # In review: the published refusal comes before the in-review one.
    resp = _as(client, role).patch(f"/records/images/{img.id}", json={"role": "right"})
    assert resp.status_code == 409 and resp.json()["detail"] == PUBLISHED_ROLE_DETAIL, resp.text
    _take_back(client, vol.col)
    resp = _as(client, role).patch(f"/records/images/{img.id}", json={"role": "right"})
    assert resp.status_code == 409 and resp.json()["detail"] == PUBLISHED_ROLE_DETAIL, resp.text
    db_session.expire_all()
    assert {i.role for i in _refresh(db_session, a).images} == {"left", "right"}


@pytest.mark.unit
def test_a_sequence_edit_of_an_image_of_a_published_record_stays_allowed(client, db_session, published):
    vol, (a, b), row, fake = published
    img = next(i for i in a.images if i.role == "left")
    resp = _as(client, "admin").patch(f"/records/images/{img.id}", json={"sequence": 7, "role": "left"})
    assert resp.status_code == 200, resp.text


@pytest.mark.unit
@pytest.mark.parametrize("role", ["admin", "operator"])
def test_no_role_can_upload_an_image_to_a_published_record(client, db_session, published, role):
    from app.core.published_records import PUBLISHED_UPLOAD_DETAIL
    from tests.unit.test_fisqua_outbox import _take_back
    vol, (a, b), row, fake = published
    _take_back(client, vol.col)
    for side in (None, "left", "right"):
        params = {} if side is None else {"role": side}
        resp = _as(client, role).post(f"/records/{a.id}/images", params=params,
                                      files={"file": ("p.jpg", _jpeg_bytes(), "image/jpeg")})
        assert resp.status_code == 409 and resp.json()["detail"] == PUBLISHED_UPLOAD_DETAIL, resp.text
    assert len(_refresh(db_session, a).images) == 2


@pytest.mark.unit
def test_an_upload_to_a_record_added_after_publication_is_not_refused_as_published(client, db_session, published):
    from app.core.published_records import PUBLISHED_UPLOAD_DETAIL
    vol, (a, b), row, fake = published
    c = vol.record(status="captured", upload=False)
    resp = _as(client, "operator").post(f"/records/{c.id}/images",
                                        files={"file": ("p.jpg", _jpeg_bytes(), "image/jpeg")})
    assert resp.json().get("detail") != PUBLISHED_UPLOAD_DETAIL, resp.text


@pytest.mark.unit
def test_the_pages_of_a_published_volume_cannot_be_exchanged(client, db_session, published):
    from app.core.published_records import PUBLISHED_EXCHANGE_CODE, PUBLISHED_EXCHANGE_MESSAGE
    from tests.unit.test_fisqua_outbox import _take_back
    vol, (a, b), row, fake = published
    expected = {"code": PUBLISHED_EXCHANGE_CODE, "message": PUBLISHED_EXCHANGE_MESSAGE}
    # In review: the published refusal comes first.
    resp = _as(client, "admin").post(f"/volumes/{vol.col.id}/exchange-pages")
    assert resp.status_code == 409 and resp.json()["detail"] == expected, resp.text
    _take_back(client, vol.col)
    plan = _as(client, "admin").get(f"/volumes/{vol.col.id}/exchange-pages")
    assert plan.status_code == 200 and plan.json()["refusal"] == expected, plan.text
    resp = _as(client, "admin").post(f"/volumes/{vol.col.id}/exchange-pages")
    assert resp.status_code == 409 and resp.json()["detail"] == expected, resp.text
    db_session.expire_all()
    left = next(i for i in _refresh(db_session, a).images if i.capture_id and i.role == "left")
    assert left is not None


@pytest.mark.unit
def test_a_volume_never_published_is_exchanged_as_before(client, db_session, handed):
    from tests.unit.test_fisqua_outbox import _take_back
    vol, (a, b), row, fake = handed
    _take_back(client, vol.col)
    plan = _as(client, "admin").get(f"/volumes/{vol.col.id}/exchange-pages")
    assert plan.status_code == 200 and plan.json()["refusal"] is None, plan.text


# ---------------------------------------------------------------------------
# Round 5: marking a page missing on a published record
# ---------------------------------------------------------------------------

@pytest.mark.unit
@pytest.mark.parametrize("role", ["admin", "operator"])
def test_no_role_can_mark_a_page_of_a_published_record_missing(client, db_session, published, role):
    from app.core.published_records import PUBLISHED_MISSING_PAGE_DETAIL
    from tests.unit.test_fisqua_outbox import _take_back
    vol, (a, b), row, fake = published
    for step in ("in review", "taken back"):
        if step == "taken back":
            _take_back(client, vol.col)
        resp = _as(client, role).post(f"/records/{a.id}/missing-page", json={"side": "left"})
        assert resp.status_code == 409 and resp.json()["detail"] == PUBLISHED_MISSING_PAGE_DETAIL, (step, resp.text)
    rec = _refresh(db_session, a)
    assert rec.missing_side is None
    assert sorted(i.role for i in rec.images if i.is_current) == ["left", "right"]


@pytest.mark.unit
def test_a_page_of_a_record_added_after_publication_can_be_marked_missing(client, db_session, published):
    vol, (a, b), row, fake = published
    c = vol.record(status="captured", upload=False)
    resp = _as(client, "operator").post(f"/records/{c.id}/missing-page", json={"side": "left"})
    assert resp.status_code == 200, resp.text
    assert _refresh(db_session, c).missing_side == "left"
