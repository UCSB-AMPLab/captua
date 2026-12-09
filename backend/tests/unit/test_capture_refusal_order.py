"""The order in which the capture routes run their refusals, and what is marked while they run.

POST /cameras/capture and POST /cameras/capture/dual refuse a page through
a chain of checks, each a helper app.api.cameras_capture calls, before any number
is taken or shutter fired. When two checks would both refuse, the one
earlier in the chain answers and the later one is not run. This suite pins
that chain: the helpers are replaced by recorders that call the real
helper, or raise a refusal of their own when the test names them, so the
order of the calls, which refusal answers, and which helpers were never
reached are seen for every kind of capture (single, dual, insert and the
two retakes). Each recorder also notes whether the request was counted as
camera work (app.core.unit_activity) and marked as a camera request when
the helper ran: the route dependencies mark both before the first check.

Before the chain, a route dependency refuses the capture while another
person's quick scan holds the cameras (app.core.camera_hold, NEH-354): no
helper of the chain runs then, so no camera is read. A capture already
stored under its client_capture_id is answered again even then.

What each refusal answers (status, code and detail) is pinned by the
suites of the refusals themselves; the unit and the fake camera are those
of test_capture_refusals_set_up.py and test_capture_refusal_lens_af.py.

    python -m pytest tests/unit/test_capture_refusal_order.py

Version: 0.5.0
"""

import pytest
from fastapi import HTTPException

from app.api import cameras_capture, cameras_capture_checks
from app.core import unit_activity
from tests.unit.test_capture_refusal_lens_af import KINDS, _send, lens  # noqa: F401  (fixture)
from tests.unit.test_capture_refusals_set_up import _counts, _single_record
from tests.unit.test_testing_space_capture import (  # noqa: F401  (fixtures)
    backend, lookups, unit,
)


# Every refusal helper the capture routes call, in the order they call them,
# before the camera is touched; the last two run after the camera config is
# read, inside the capture's try block.
CHAIN = [
    "_refuse_resolution_in_filename",
    "_refuse_a_project_name_outside_the_testing_space",
    "_refuse_a_testing_capture_below_the_reserve",
    "_refuse_expected_images_without_a_record",
    "_refuse_capture_without_volume_or_stem",
    "_refuse_retake_out_of_the_operators_hands",
    "_refuse_a_retake_of_other_images",
    "_refuse_a_capture_while_camera_setup_is_needed",
    "_refuse_a_page_before_its_colour_card_shots",
    "_refuse_a_capture_while_a_focal_length_notice_is_open",
    "_refuse_a_capture_with_a_camera_to_adjust",
    "_refuse_a_capture_while_a_lens_reads_af",
    "_refuse_a_new_volume_out_of_turn",
    "_take_filename_index",
    "_refuse_a_real_capture_below_the_storage_reserve",
]

# The five checks on the cameras and the volume's state, then the turn.
CAMERA_CHECKS = CHAIN[7:13]
ADJACENT = list(zip(CAMERA_CHECKS, CAMERA_CHECKS[1:]))


@pytest.fixture
def chain(lens, monkeypatch):
    """Recorders in place of every helper in CHAIN; `refuse` names those that refuse."""
    calls = []
    refuse = set()

    def recorder(name, real):
        def run(*args, **kwargs):
            calls.append((name, unit_activity.in_camera_request(), unit_activity.in_progress(unit_activity.CAMERA)))
            if name in refuse:
                raise HTTPException(status_code=409, detail={"code": name, "message": name})
            return real(*args, **kwargs)
        return run

    for name in CHAIN:
        monkeypatch.setattr(cameras_capture, name, recorder(name, getattr(cameras_capture, name)))
    lens.calls = calls
    lens.refuse = refuse
    return lens


def _names(unit):
    return [name for name, _, _ in unit.calls]


@pytest.mark.unit
@pytest.mark.parametrize("kind", KINDS)
def test_a_capture_runs_every_check_in_order_while_marked_as_camera_work(chain, kind):
    single_id = _single_record(chain, chain.real_volume.id)
    chain.calls.clear()

    resp = _send(chain, kind, single_id)

    assert resp.status_code == 200, resp.text
    assert resp.json()["success"] is True, resp.text
    assert _names(chain) == CHAIN
    assert all(marked and counted for _, marked, counted in chain.calls)


@pytest.mark.unit
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("first,second", ADJACENT)
def test_of_two_adjacent_checks_that_would_refuse_the_earlier_answers(chain, kind, first, second):
    single_id = _single_record(chain, chain.real_volume.id)
    chain.calls.clear()
    chain.refuse.update({first, second})
    shots, counts = list(chain.backend.requested), _counts(chain)

    resp = _send(chain, kind, single_id)

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == first
    names = _names(chain)
    assert names == CHAIN[:CHAIN.index(first) + 1]
    assert second not in names
    assert all(marked and counted for _, marked, counted in chain.calls)
    assert chain.backend.requested == shots
    assert _counts(chain) == counts


@pytest.mark.unit
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("name", CHAIN[:13])
def test_a_refusal_stops_the_chain_where_it_is_raised(chain, kind, name):
    single_id = _single_record(chain, chain.real_volume.id)
    chain.calls.clear()
    chain.refuse.add(name)

    resp = _send(chain, kind, single_id)

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == name
    assert _names(chain) == CHAIN[:CHAIN.index(name) + 1]


# ---------------------------------------------------------------------------
# The checks written in the handlers, between the helpers
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_dual_insert_that_also_names_a_record_is_refused_before_the_record_is_looked_up(chain):
    resp = _send(chain, "dual", after_record_id=chain.real_record_id, record_id=999999)

    assert resp.status_code == 422, resp.text
    assert "afterRecordId" in resp.json()["detail"]
    assert _names(chain) == CHAIN[:4]


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["single", "dual"])
def test_a_missing_retake_record_is_refused_before_the_volume_is_checked(chain, kind):
    resp = _send(chain, kind, record_id=999999)

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Record 999999 not found"
    assert _names(chain) == CHAIN[:4]


@pytest.mark.unit
def test_a_missing_record_to_insert_after_is_refused_after_the_volume_and_before_the_retake_checks(chain):
    resp = _send(chain, "dual", after_record_id=999999)

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Record 999999 not found"
    assert _names(chain) == CHAIN[:5]


@pytest.mark.unit
def test_a_single_retake_of_a_dual_record_is_refused_after_the_retake_checks_and_before_the_cameras(chain):
    resp = chain.post(
        "operator", "/cameras/capture",
        {"project_name": chain.real_project.name, "volume_id": chain.real_volume.id,
         "camera_index": 0, "record_id": chain.real_record_id})

    assert resp.status_code == 422, resp.text
    assert "use the dual-capture endpoint" in resp.json()["detail"]
    assert _names(chain) == CHAIN[:7]


@pytest.mark.unit
def test_a_dual_retake_of_a_single_record_is_refused_after_the_retake_checks_and_before_the_cameras(chain):
    single_id = _single_record(chain, chain.real_volume.id)
    chain.calls.clear()

    resp = chain.post(
        "operator", "/cameras/capture/dual",
        {"project_name": chain.real_project.name, "volume_id": chain.real_volume.id, "record_id": single_id})

    assert resp.status_code == 422, resp.text
    assert "use the single-capture endpoint" in resp.json()["detail"]
    assert _names(chain) == CHAIN[:7]


@pytest.mark.unit
def test_a_single_retake_of_a_placeholder_is_refused_before_its_mode_is_compared(chain):
    from app.models.record import Record

    record = chain.db.get(Record, chain.real_record_id)
    record.missing_side = "both"
    chain.db.commit()

    resp = chain.post("operator", "/cameras/capture", {
        "project_name": chain.real_project.name, "volume_id": chain.real_volume.id,
        "camera_index": 0, "record_id": chain.real_record_id})

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == cameras_capture_checks.PLACEHOLDER_NEEDS_DUAL_DETAIL
    assert _names(chain) == CHAIN[:7]


# ---------------------------------------------------------------------------
# The camera hold, before the chain
# ---------------------------------------------------------------------------

def _another_persons_hold(unit):
    from app.core.quick_scan import utcnow
    from app.models.quick_scan import QuickScanSession

    now = utcnow()
    # A holder can take quick scan pictures: an administrator needs the switch on (NEH-493).
    unit.users["admin"].quick_scan = True
    session = QuickScanSession(id="a" * 32, owner_id=unit.users["admin"].id, owner_username="u-admin",
                               root=str(unit.root), started_at=now, last_activity_at=now, state="open")
    unit.db.add(session)
    unit.db.commit()
    from app.core import camera_hold
    camera_hold.take(unit.db, session)


@pytest.mark.unit
@pytest.mark.parametrize("kind", KINDS)
def test_another_persons_hold_refuses_before_the_first_check(chain, kind):
    single_id = _single_record(chain, chain.real_volume.id)
    chain.calls.clear()
    _another_persons_hold(chain)
    shots, counts = list(chain.backend.requested), _counts(chain)

    resp = _send(chain, kind, single_id)

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "quick_scan_holds_cameras"
    assert resp.json()["detail"]["username"] == "u-admin"
    assert _names(chain) == []
    assert chain.backend.requested == shots
    assert _counts(chain) == counts
    assert not unit_activity.in_progress(unit_activity.CAMERA)


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["single", "dual"])
def test_a_capture_already_stored_is_answered_again_during_another_persons_hold(chain, kind):
    import uuid

    cid = str(uuid.uuid4())
    first = _send(chain, kind, client_capture_id=cid)
    assert first.status_code == 200, first.text
    _another_persons_hold(chain)
    shots = list(chain.backend.requested)

    again = _send(chain, kind, client_capture_id=cid)

    assert again.status_code == 200, again.text
    assert again.json()["record_id"] == first.json()["record_id"]
    assert chain.backend.requested == shots
    # A new id is still refused.
    refused = _send(chain, kind, client_capture_id=str(uuid.uuid4()))
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "quick_scan_holds_cameras"
