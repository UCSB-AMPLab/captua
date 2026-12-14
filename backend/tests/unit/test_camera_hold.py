"""Quick scan, slice 3: the camera hold (app.core.camera_hold, NEH-354).

A unit has one pair of cameras. While one person quick scans, another
person's camera work for a volume is refused with the holder's name, and a
quick scan is refused while another person's camera work runs or ended in
the last five minutes.

A. Which routes are held: every route counted as camera work, the camera
   writes that are not counted, the roles, orientation, manual white
   balance and camera-settings rows writes, and the three colour card
   POSTs; never the reads or the live preview.
B. During another person's hold: an administrator, an operator and the
   testing account are refused with the holder and the time; a reviewer
   gets the route's own 403; the holder is never refused, on either of
   their devices.
C. The other way: a quick scan (start or capture) is refused while another
   person holds the cameras, and within five minutes of another person's
   camera work, not after; one's own camera work never refuses one's own
   quick scan; the live preview is not camera work.
D. The end of a hold: after ten minutes without a picture, on the
   monotonic clock; when the holder finishes (and their next capture takes
   it again); when an administrator releases it, logged. A start of the
   backend ends every hold; a step of the wall clock changes nothing; a
   session with no owner holds nothing.
E. A quick-scan-only account holds the cameras, an operator is refused
   with its name, and it finishes; it cannot release a hold.
F. Only picture-taking holds: a deletion, a download or a read renews
   nothing, two sessions never hold at once, and a refused capture neither
   takes the hold nor unfinishes the session.
G. What counts as camera work: only a request its route admitted (a 403 or
   a 422 notes nothing), from when its handler is entered to when it ends,
   for at most ten minutes while it runs.
H. A replay of a stored capture is not camera work, whatever the case of
   its id; a handler that carries the hold must be a plain function.
I. Only a picture takes the hold, not a start; an owner who can no longer
   quick scan (deactivated, made a reviewer, their quick scan switched
   off) holds nothing, and holds again until ten minutes after their last
   picture when switched on or reactivated before then; a quick-scan-only
   account holds with its switch off; the hold's SQL form of who may take
   a picture agrees with the capture route's check for every role and
   switch; a session marked for removal holds nothing, even when the
   removal stops.
J. The table and the running-work list stay whole under threads.
K. Switching quick scan off, a role change to a role that cannot take
   pictures, deactivation and deletion of the account end the person's
   hold in the same request, so the right given back before anyone asks
   for the cameras gives back no hold; a role that can still take pictures
   keeps it; only that person's holds end.

    python -m pytest tests/unit/test_camera_hold.py

Version: 0.5.0
"""

from datetime import datetime, timedelta

import pytest

import capture.service as capture_service
import capture.service_preview as service_preview
from app.core import camera_hold
from app.core import quick_scan as qs, quick_scan_removal
from tests.unit.test_quick_scan import _capture, _start, _user, cams, people  # noqa: F401  (fixtures)

# Every route that drives a camera for a volume, refused during another person's hold.
HELD_ROUTES = {
    ("POST", "/cameras/capture"), ("POST", "/cameras/capture/dual"),
    ("POST", "/cameras/test-capture/{camera_index}"),
    ("POST", "/cameras/focus/{camera_index}"), ("POST", "/cameras/focus-lock/{camera_index}"),
    ("DELETE", "/cameras/focus-lock/{camera_index}"),
    ("POST", "/cameras/settings/{camera_index}"), ("POST", "/cameras/calibrate"),
    ("POST", "/cameras/calibrate/white-balance"), ("PUT", "/cameras/dslr/{camera_index}/settings"),
    ("POST", "/cameras/rescan"), ("PUT", "/cameras/exposure"), ("POST", "/cameras/side/{camera_index}"),
    ("PUT", "/cameras/roles"), ("PUT", "/cameras/{camera_index}/orientation"),
    ("POST", "/cameras/calibrate/white-balance/manual"),
    ("POST", "/cameras/"), ("PUT", "/cameras/settings/{id}"), ("DELETE", "/cameras/settings/{id}"),
    ("POST", "/cameras/alignment-check/{camera_index}"), ("POST", "/cameras/alignment/{camera_index}"),
    ("POST", "/cameras/alignment-live/{camera_index}"),
    ("POST", "/volumes/{volume_id}/colour-card/sets"),
    ("POST", "/volumes/{volume_id}/colour-card/sets/{set_id}/shots"),
    ("POST", "/volumes/{volume_id}/colour-card/skip"),
}


def _held_routes():
    from tests.unit.test_testing_space_access import _dependant, _route_contexts, _walk

    out = set()
    for method, path, context in _route_contexts():
        dependant = _dependant(context)
        if dependant is not None and any(d.call is camera_hold.volume_camera_work for d in _walk(dependant)):
            out.add((method, path))
    return out


def _url(path, volume_id):
    return (path.replace("{camera_index}", "0").replace("{volume_id}", str(volume_id))
                .replace("{set_id}", "1").replace("{id}", "1"))


@pytest.fixture
def clock(monkeypatch):
    """Time passing, `clock.later(minutes=...)`: the monotonic clock and the wall clock move together.
    A step of the wall clock alone, `clock.step(minutes=...)`, as NTP or a battery-less boot gives."""
    import time

    class Clock:
        def __init__(self):
            self.offset = timedelta()
            self.wall = timedelta()

        def later(self, **kw):
            self.offset += timedelta(**kw)

        def step(self, **kw):
            self.wall += timedelta(**kw)

    c = Clock()
    real, start = qs.utcnow, time.monotonic()
    monkeypatch.setattr(qs, "utcnow", lambda: real() + c.offset + c.wall)
    monkeypatch.setattr(camera_hold, "_now", lambda: real() + c.offset + c.wall)
    monkeypatch.setattr(camera_hold, "_monotonic", lambda: start + c.offset.total_seconds())
    yield c
    camera_hold._reset_for_tests()


@pytest.fixture
def unit(client, db_session, people, cams, clock, monkeypatch):  # noqa: F811
    """`people` of the quick scan suite, a testing account, and a test capture that fails at the camera (500)."""
    def fail(index, resolution, focus_check=False):
        raise RuntimeError("no camera here")

    monkeypatch.setattr(capture_service, "test_capture_bytes", fail)
    monkeypatch.setattr(service_preview, "capture_preview_frame", lambda index, resolution: b"jpeg")
    from app.models.volume import Volume
    from app.models.project import Project

    people["testing"] = _user(db_session, "pruebas", "testing")
    people["visitor"] = _user(db_session, "vera", "quick_scan")
    project = Project(name="Proyecto")
    db_session.add(project)
    db_session.commit()
    volume = Volume(name="Tomo", project_id=project.id, filename_stem="xx-tomo-1")
    db_session.add(volume)
    db_session.commit()
    people["volume_id"] = volume.id
    people["clock"] = clock
    return people


def _hold(client, people, who="operator"):
    """A session started and one picture taken in it: the picture takes the hold, the start does not."""
    session = _start(client, people[who][1])
    resp = _capture(client, people[who][1], session["id"])
    assert resp.status_code == 200, resp.text
    return resp.json()["session"]


def _test_capture(client, headers):
    return client.post("/cameras/test-capture/0", headers=headers)


def _held_by(resp, username):
    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "quick_scan_holds_cameras", resp.text
    assert detail["username"] == username
    return detail


def _not_held(resp):
    assert not (resp.status_code == 409 and resp.json()["detail"].get("code") == "quick_scan_holds_cameras"), resp.text


# ---------------------------------------------------------------------------
# A. Which routes are held
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_every_route_that_drives_a_camera_carries_the_hold_and_no_other():
    assert _held_routes() == HELD_ROUTES


@pytest.mark.unit
def test_every_route_counted_as_camera_work_is_held():
    from tests.unit.test_system_pairing import TRACKED_CAMERA_ROUTES

    assert {(method, "/cameras" + path) for method, path in TRACKED_CAMERA_ROUTES} <= HELD_ROUTES


# ---------------------------------------------------------------------------
# B. During another person's hold
# ---------------------------------------------------------------------------

@pytest.mark.unit
@pytest.mark.parametrize("method,path", sorted(HELD_ROUTES))
def test_an_administrator_is_refused_on_every_held_route_with_the_holder_and_the_time(client, unit, method, path):
    session = _hold(client, unit)

    resp = client.request(method, _url(path, unit["volume_id"]), headers=unit["admin"][1], json={})

    detail = _held_by(resp, "ana")
    until = datetime.fromisoformat(detail["until"])
    assert until.tzinfo is not None
    assert abs(until.replace(tzinfo=None) - (qs.utcnow() + timedelta(minutes=10))) < timedelta(seconds=30)
    assert "hold_until" not in session


@pytest.mark.unit
def test_an_operator_and_the_testing_account_are_refused_and_a_reviewer_gets_the_routes_403(client, unit):
    _hold(client, unit)

    _held_by(_test_capture(client, unit["plain"][1]), "ana")
    _held_by(_test_capture(client, unit["testing"][1]), "ana")
    resp = _test_capture(client, unit["reviewer"][1])
    assert resp.status_code == 403, resp.text


@pytest.mark.unit
def test_the_holder_is_not_refused_on_either_of_their_devices(client, unit):
    from app.core.security import create_access_token

    _hold(client, unit)
    phone = {"Authorization": f"Bearer {create_access_token(str(unit['operator'][0].id))}"}

    for headers in (unit["operator"][1], phone):
        resp = _test_capture(client, headers)
        assert resp.status_code == 500, resp.text


@pytest.mark.unit
def test_reads_and_the_live_preview_are_not_refused(client, unit):
    _hold(client, unit)
    admin = unit["admin"][1]

    assert client.get("/cameras/preview/0", headers=admin).status_code == 200
    for path in ("/cameras/setup", "/cameras/capabilities"):
        _not_held(client.get(path, headers=admin))


@pytest.mark.unit
def test_a_refused_request_does_not_count_as_camera_work(client, unit):
    _hold(client, unit)
    _held_by(_test_capture(client, unit["plain"][1]), "ana")
    client.post("/quick-scan/session/finish", headers=unit["operator"][1])

    resp = _capture(client, unit["operator"][1], _session_id(client, unit["operator"][1]))

    assert resp.status_code == 200, resp.text


def _session_id(client, headers):
    return client.get("/quick-scan/session", headers=headers).json()["session"]["id"]


# ---------------------------------------------------------------------------
# C. The other way: a quick scan after another person's camera work
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_quick_scan_is_refused_within_five_minutes_of_another_persons_camera_work(client, unit):
    assert _test_capture(client, unit["plain"][1]).status_code == 500

    resp = client.post("/quick-scan/session", headers=unit["operator"][1])
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "cameras_in_use"
    assert resp.json()["detail"]["username"] == "beto"

    unit["clock"].later(minutes=4, seconds=59)
    assert client.post("/quick-scan/session", headers=unit["operator"][1]).status_code == 409
    unit["clock"].later(seconds=2)
    assert client.post("/quick-scan/session", headers=unit["operator"][1]).status_code == 201


@pytest.mark.unit
def test_a_capture_in_a_session_is_refused_after_another_persons_camera_work(client, unit, db_session):
    sid = _hold(client, unit)["id"]
    client.post("/quick-scan/session/finish", headers=unit["operator"][1])
    assert _test_capture(client, unit["plain"][1]).status_code == 500

    resp = _capture(client, unit["operator"][1], sid)

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == {"code": "cameras_in_use", "username": "beto",
                                     "message": "beto is using the cameras. Try again in a few minutes."}
    # Only the picture that took the hold (both cameras: two numbers) has a number.
    assert db_session.get(qs.QuickScanSession, sid).next_seq == 3


@pytest.mark.unit
def test_ones_own_camera_work_never_refuses_ones_own_quick_scan(client, unit):
    assert _test_capture(client, unit["operator"][1]).status_code == 500

    sid = _hold(client, unit)["id"]

    assert _capture(client, unit["operator"][1], sid).status_code == 200


@pytest.mark.unit
def test_watching_the_live_preview_is_not_camera_work(client, unit):
    assert client.get("/cameras/preview/0", headers=unit["plain"][1]).status_code == 200

    _hold(client, unit)


@pytest.mark.unit
def test_a_second_quick_scan_is_refused_while_another_person_holds_the_cameras(client, unit):
    sid = _hold(client, unit)["id"]

    _held_by(client.post("/quick-scan/session", headers=unit["other"][1]), "ana")
    _held_by(client.post("/quick-scan/session", headers=unit["admin"][1]), "ana")
    assert _capture(client, unit["operator"][1], sid).status_code == 200


# ---------------------------------------------------------------------------
# D. The end of a hold
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_hold_ends_after_ten_minutes_idle_and_a_capture_extends_it(client, unit):
    sid = _hold(client, unit)["id"]

    unit["clock"].later(minutes=9, seconds=59)
    _held_by(_test_capture(client, unit["plain"][1]), "ana")
    unit["clock"].later(seconds=2)
    assert _test_capture(client, unit["plain"][1]).status_code == 500

    # The idle hold has lapsed; once the operator's five minutes pass, a capture takes it again.
    unit["clock"].later(minutes=5, seconds=1)
    assert _capture(client, unit["operator"][1], sid).status_code == 200
    _held_by(_test_capture(client, unit["plain"][1]), "ana")


@pytest.mark.unit
def test_finishing_ends_the_hold_and_the_next_capture_takes_it_again(client, unit):
    sid = _hold(client, unit)["id"]

    resp = client.post("/quick-scan/session/finish", headers=unit["operator"][1])
    assert resp.status_code == 200, resp.text
    assert resp.json()["finished_at"] is not None
    assert _test_capture(client, unit["plain"][1]).status_code == 500

    unit["clock"].later(minutes=5, seconds=1)
    assert _capture(client, unit["operator"][1], sid).status_code == 200
    _held_by(_test_capture(client, unit["plain"][1]), "ana")
    session = client.get("/quick-scan/session", headers=unit["operator"][1]).json()["session"]
    assert session["finished_at"] is None


@pytest.mark.unit
def test_finishing_without_a_session_is_not_found(client, unit):
    resp = client.post("/quick-scan/session/finish", headers=unit["operator"][1])

    assert resp.status_code == 404, resp.text


@pytest.mark.unit
def test_an_administrator_releases_the_hold_and_the_pictures_stay(client, unit, db_session):
    from tests.unit.test_quick_scan import _logs

    sid = _hold(client, unit)["id"]
    assert _capture(client, unit["operator"][1], sid).status_code == 200

    assert client.post("/quick-scan/hold/release", headers=unit["plain"][1]).status_code == 403
    resp = client.post("/quick-scan/hold/release", headers=unit["admin"][1])

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"released": ["ana"]}
    assert _test_capture(client, unit["admin"][1]).status_code == 500
    assert _test_capture(client, unit["plain"][1]).status_code == 500
    assert client.get("/quick-scan/session", headers=unit["operator"][1]).json()["session"]["count"] == 4
    assert _logs(db_session, "quick_scan_hold_released") == [("jefa", "ana", None)]
    assert client.post("/quick-scan/hold/release", headers=unit["admin"][1]).json() == {"released": []}


@pytest.mark.unit
def test_a_hold_does_not_survive_a_start_of_the_backend_and_the_next_picture_takes_it_again(client, unit):
    sid = _hold(client, unit)["id"]
    _held_by(_test_capture(client, unit["plain"][1]), "ana")

    camera_hold._reset_for_tests()  # what a start of the backend leaves: an empty table
    assert _test_capture(client, unit["plain"][1]).status_code == 500
    unit["clock"].later(minutes=5, seconds=1)
    assert _capture(client, unit["operator"][1], sid).status_code == 200
    _held_by(_test_capture(client, unit["plain"][1]), "ana")


@pytest.mark.unit
@pytest.mark.parametrize("minutes", [-60, -30, 11, 60])
def test_a_step_of_the_wall_clock_in_either_direction_changes_nothing(client, unit, minutes):
    """A unit with no battery clock boots up to an hour behind and NTP then steps it."""
    sid = _hold(client, unit)["id"]
    unit["clock"].step(minutes=minutes)

    _held_by(_test_capture(client, unit["plain"][1]), "ana")
    unit["clock"].later(minutes=10, seconds=1)
    assert _test_capture(client, unit["plain"][1]).status_code == 500
    # A capture after the step takes the hold again, for 10 minutes on the monotonic clock.
    unit["clock"].later(minutes=5, seconds=1)
    assert _capture(client, unit["operator"][1], sid).status_code == 200
    unit["clock"].step(minutes=-minutes)
    unit["clock"].later(minutes=9, seconds=50)
    _held_by(_test_capture(client, unit["plain"][1]), "ana")


@pytest.mark.unit
def test_a_session_with_no_owner_holds_nothing(client, unit, db_session):
    sid = _hold(client, unit, who="other")["id"]
    db_session.query(qs.QuickScanSession).filter_by(id=sid).update({"owner_id": None})
    db_session.commit()

    assert _test_capture(client, unit["plain"][1]).status_code == 500
    assert camera_hold.holder(db_session) is None


@pytest.mark.unit
def test_the_note_of_camera_work_is_empty_after_a_start_of_the_backend(client, unit):
    _hold(client, unit)
    client.post("/quick-scan/session/finish", headers=unit["operator"][1])
    assert _test_capture(client, unit["plain"][1]).status_code == 500
    assert client.post("/quick-scan/session", headers=unit["other"][1]).json()["detail"]["code"] == "cameras_in_use"
    camera_hold._reset_for_tests()
    assert client.post("/quick-scan/session", headers=unit["other"][1]).status_code == 201


# ---------------------------------------------------------------------------
# F. Only picture-taking holds (round 2)
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_deleting_a_picture_after_the_hold_lapsed_refuses_nobody(client, unit):
    sid = _start(client, unit["operator"][1])["id"]
    assert _capture(client, unit["operator"][1], sid).status_code == 200
    unit["clock"].later(minutes=11)
    assert _test_capture(client, unit["plain"][1]).status_code == 500

    resp = client.delete(f"/quick-scan/sessions/{sid}/images/1", headers=unit["operator"][1])
    assert resp.status_code == 200, resp.text

    assert _test_capture(client, unit["plain"][1]).status_code == 500


@pytest.mark.unit
def test_two_sessions_never_hold_at_once(client, unit, db_session):
    sid_a = _start(client, unit["operator"][1])["id"]
    assert _capture(client, unit["operator"][1], sid_a).status_code == 200
    unit["clock"].later(minutes=16)
    sid_o = _start(client, unit["other"][1])["id"]
    assert _capture(client, unit["other"][1], sid_o).status_code == 200

    for path in (f"/quick-scan/sessions/{sid_a}/images/1", f"/quick-scan/sessions/{sid_a}/download"):
        client.request("DELETE" if "images" in path else "GET", path, headers=unit["operator"][1])
    client.get("/quick-scan/session", headers=unit["operator"][1])

    assert _capture(client, unit["other"][1], sid_o).status_code == 200
    db_session.expire_all()
    assert camera_hold.holder(db_session).owner_username == "otto"
    assert camera_hold.holder(db_session, unit["other"][0]) is None


@pytest.mark.unit
def test_a_refused_capture_neither_takes_the_hold_nor_unfinishes_the_session(client, unit, db_session, monkeypatch):
    import app.api.quick_scan as qsapi

    sid = _start(client, unit["operator"][1])["id"]
    assert client.post("/quick-scan/session/finish", headers=unit["operator"][1]).status_code == 200
    unit["clock"].later(minutes=11)
    monkeypatch.setattr(qsapi, "_active_root", lambda: "/elsewhere")

    resp = _capture(client, unit["operator"][1], sid)

    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "quick_scan_root_changed", resp.text
    assert _test_capture(client, unit["plain"][1]).status_code == 500
    db_session.expire_all()
    assert db_session.get(qs.QuickScanSession, sid).finished_at is not None


# ---------------------------------------------------------------------------
# G. What counts as camera work (round 2)
# ---------------------------------------------------------------------------

def _bad_url(path, volume_id):
    return (path.replace("{camera_index}", "abc").replace("{volume_id}", str(volume_id))
                .replace("{set_id}", "abc").replace("{id}", "abc"))


@pytest.mark.unit
@pytest.mark.parametrize("method,path", sorted(HELD_ROUTES))
def test_a_forbidden_or_invalid_request_to_a_held_route_notes_no_camera_work(client, unit, method, path):
    for headers, url in ((unit["reviewer"][1], _url(path, unit["volume_id"])),
                         (unit["plain"][1], _bad_url(path, unit["volume_id"]))):
        camera_hold._reset_for_tests()
        resp = client.request(method, url, headers={**headers, "Content-Type": "application/json"},
                              content=b"{not json")
        if resp.status_code in (401, 403, 422):
            assert camera_hold.other_camera_work(unit["operator"][0]) is None, (method, url, resp.status_code)


@pytest.mark.unit
def test_every_held_route_notes_camera_work_when_its_handler_is_entered():
    from tests.unit.test_testing_space_access import _dependant, _route_contexts

    for method, path, context in _route_contexts():
        if (method, path) in HELD_ROUTES:
            assert getattr(_dependant(context).call, "_camera_work", False), (method, path)


@pytest.mark.unit
def test_an_admitted_request_notes_camera_work(client, unit):
    assert _test_capture(client, unit["plain"][1]).status_code == 500

    assert camera_hold.other_camera_work(unit["operator"][0]) == "beto"


@pytest.mark.unit
def test_a_quick_scan_is_refused_while_another_persons_camera_work_runs_up_to_ten_minutes(client, unit, monkeypatch):
    seen = []

    def slow(index, resolution, focus_check=False):
        unit["clock"].later(minutes=9, seconds=59)
        seen.append(camera_hold.other_camera_work(unit["operator"][0]))
        # A request that never returns must not refuse quick scans until a restart.
        unit["clock"].later(seconds=2)
        seen.append(camera_hold.other_camera_work(unit["operator"][0]))
        raise RuntimeError("no camera here")

    monkeypatch.setattr(capture_service, "test_capture_bytes", slow)
    assert _test_capture(client, unit["plain"][1]).status_code == 500

    assert seen == ["beto", None]
    # Its end is noted: five minutes from then.
    assert camera_hold.other_camera_work(unit["operator"][0]) == "beto"
    unit["clock"].later(minutes=5, seconds=1)
    assert camera_hold.other_camera_work(unit["operator"][0]) is None


@pytest.mark.unit
def test_finishing_removing_and_releasing_take_the_session_out_of_the_table(client, unit):
    sid = _hold(client, unit)["id"]
    assert set(camera_hold._holds) == {sid}
    client.post("/quick-scan/session/finish", headers=unit["operator"][1])
    assert camera_hold._holds == {}

    unit["clock"].later(minutes=5, seconds=1)
    assert _capture(client, unit["operator"][1], sid).status_code == 200
    assert client.post("/quick-scan/hold/release", headers=unit["admin"][1]).status_code == 200
    assert camera_hold._holds == {}

    assert _capture(client, unit["operator"][1], sid).status_code == 200
    assert client.post(f"/quick-scan/sessions/{sid}/discard", headers=unit["operator"][1]).status_code == 200
    assert camera_hold._holds == {}


# ---------------------------------------------------------------------------
# H. A replay is not camera work; held handlers are plain functions (round 3)
# ---------------------------------------------------------------------------

def _store_row(db, cid, space="real"):
    from app.models.capture_request import StoredCaptureRequest
    db.add(StoredCaptureRequest(client_capture_id=cid, space=space, kind="dual", volume_id=None,
                                record_id=None, image_ids=[], request_fingerprint="0" * 64))
    db.commit()


@pytest.mark.unit
def test_a_replay_during_a_hold_is_not_camera_work_and_the_holders_next_picture_is_taken(client, unit, db_session):
    import uuid

    sid = _hold(client, unit)["id"]
    cid = str(uuid.uuid4())
    _store_row(db_session, cid)

    resp = client.post("/cameras/capture/dual", headers=unit["plain"][1],
                       json={"volume_id": unit["volume_id"], "project_name": "Proyecto",
                             "client_capture_id": cid})

    assert resp.json()["detail"]["code"] != "quick_scan_holds_cameras", resp.text
    assert camera_hold.other_camera_work(unit["operator"][0]) is None
    assert _capture(client, unit["operator"][1], sid).status_code == 200


@pytest.mark.unit
def test_an_upper_case_id_of_a_stored_capture_is_a_replay_too(client, unit, db_session):
    import uuid

    _hold(client, unit)
    cid = str(uuid.uuid4())
    _store_row(db_session, cid)

    resp = client.post("/cameras/capture/dual", headers=unit["plain"][1],
                       json={"volume_id": unit["volume_id"], "project_name": "Proyecto",
                             "client_capture_id": cid.upper()})

    assert resp.json()["detail"]["code"] != "quick_scan_holds_cameras", resp.text
    assert camera_hold.other_camera_work(unit["operator"][0]) is None


@pytest.mark.unit
def test_a_held_handler_must_be_a_plain_function():
    from fastapi import APIRouter, Depends

    router = APIRouter(route_class=camera_hold.CameraWorkRoute)

    async def coroutine_handler(current_user=None):
        return None

    with pytest.raises(TypeError, match="plain function"):
        router.add_api_route("/x", coroutine_handler, methods=["POST"],
                             dependencies=[Depends(camera_hold.volume_camera_work)])


# ---------------------------------------------------------------------------
# E. A quick-scan-only account
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_quick_scan_only_account_holds_the_cameras_and_finishes(client, unit):
    visitor = unit["visitor"][1]
    sid = _hold(client, unit, who="visitor")["id"]
    assert _capture(client, visitor, sid).status_code == 200

    _held_by(_test_capture(client, unit["plain"][1]), "vera")
    _held_by(client.post("/quick-scan/session", headers=unit["operator"][1]), "vera")
    assert client.post("/quick-scan/hold/release", headers=visitor).status_code == 403

    resp = client.post("/quick-scan/session/finish", headers=visitor)
    assert resp.status_code == 200, resp.text
    assert resp.json()["finished_at"] is not None
    assert _test_capture(client, unit["plain"][1]).status_code == 500


# ---------------------------------------------------------------------------
# I. Who and what can hold (round 4)
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_starting_a_session_takes_no_hold(client, unit):
    _start(client, unit["operator"][1])

    assert _test_capture(client, unit["plain"][1]).status_code == 500
    assert camera_hold._holds == {}


@pytest.mark.unit
def test_a_start_is_still_refused_while_another_person_holds_or_worked_lately(client, unit):
    _hold(client, unit)
    _held_by(client.post("/quick-scan/session", headers=unit["other"][1]), "ana")


@pytest.mark.unit
def test_a_person_stopped_by_the_camera_set_up_holds_nothing_and_the_operator_who_fixes_it_is_admitted(
        client, unit, monkeypatch):
    from fastapi import HTTPException
    import app.api.cameras_devices as cameras_api

    def needed():
        raise HTTPException(status_code=409, detail={"code": "camera_setup_needed", "message": "set up"})

    monkeypatch.setattr(cameras_api, "_refuse_a_capture_while_camera_setup_is_needed", needed)
    visitor = unit["visitor"][1]
    sid = _start(client, visitor)["id"]
    resp = _capture(client, visitor, sid)
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "camera_setup_needed", resp.text

    resp = client.post("/cameras/rescan", headers=unit["plain"][1])
    _not_held(resp)
    assert camera_hold._holds == {}


@pytest.mark.unit
@pytest.mark.parametrize("change", [{"is_active": False}, {"role": "reviewer"}])
def test_an_owner_who_can_no_longer_quick_scan_holds_nothing(client, unit, db_session, change):
    _hold(client, unit, who="other")
    _held_by(_test_capture(client, unit["plain"][1]), "otto")
    user = unit["other"][0]
    for field, value in change.items():
        setattr(user, field, value)
    db_session.commit()

    assert _test_capture(client, unit["plain"][1]).status_code == 500


@pytest.mark.unit
def test_an_owner_whose_quick_scan_is_switched_off_holds_nothing(client, unit, db_session):
    """NEH-493: an administrator switches quick scan off for the holder mid-scan."""
    sid = _hold(client, unit, who="other")["id"]
    _held_by(_test_capture(client, unit["plain"][1]), "otto")
    resp = client.patch(f"/auth/users/{unit['other'][0].id}/quick-scan", headers=unit["admin"][1],
                        json={"enabled": False})
    assert resp.status_code == 200, resp.text

    assert _capture(client, unit["other"][1], sid).status_code == 403
    assert camera_hold.holder(db_session, unit["plain"][0]) is None
    assert camera_hold.holder(db_session) is None
    _start(client, unit["operator"][1])
    assert _test_capture(client, unit["plain"][1]).status_code == 500
    # Nobody held the cameras, so a release releases nobody and leaves the session unfinished.
    assert client.post("/quick-scan/hold/release", headers=unit["admin"][1]).json()["released"] == []
    db_session.expire_all()
    assert db_session.get(qs.QuickScanSession, sid).finished_at is None


@pytest.mark.unit
@pytest.mark.parametrize("off, on", [({"quick_scan": False}, {"quick_scan": True}),
                                     ({"is_active": False}, {"is_active": True})])
def test_a_hold_found_without_its_right_does_not_come_back(client, unit, db_session, off, on):
    """Another person's capture that finds the owner unable to quick scan takes the entry out of the table.
    Switched on again (or reactivated) before ten minutes have passed since their last picture, the owner holds
    nothing until their next picture. Otherwise that other person, who may have started a quick scan of their
    own in between, and the owner would each be refused by the other's hold."""
    _hold(client, unit, who="other")
    user = unit["other"][0]

    def change(values):
        for field, value in values.items():
            setattr(user, field, value)
        db_session.commit()

    change(off)
    unit["clock"].later(minutes=4)
    assert _test_capture(client, unit["plain"][1]).status_code == 500
    change(on)
    assert _test_capture(client, unit["plain"][1]).status_code == 500


@pytest.mark.unit
def test_a_quick_scan_only_account_still_holds(client, unit):
    # Its switch is off: its role is the capability, and the switch is not read for it.
    assert unit["visitor"][0].quick_scan is False
    _hold(client, unit, who="visitor")
    _held_by(_test_capture(client, unit["plain"][1]), "vera")


CAPTURE_ROUTE = ("POST", "/quick-scan/sessions/{session_id}/capture")


@pytest.mark.unit
@pytest.mark.parametrize("role", ["admin", "operator", "reviewer", "testing", "quick_scan"])
@pytest.mark.parametrize("switch", [True, False])
def test_the_holds_sql_form_of_who_may_take_a_picture_agrees_with_the_capture_routes_check(db_session, role,
                                                                                           switch):
    """camera_hold.may_take_pictures() is the SQL form of the capture route's role check (allow_quick_scan)."""
    from app.api.quick_scan import allow_quick_scan
    from app.models.user import User

    user = User(username=f"u-{role}-{switch}", hashed_password="x", role=role, is_active=True, quick_scan=switch)
    db_session.add(user)
    db_session.commit()

    in_sql = (db_session.query(User.id).filter(User.id == user.id, camera_hold.may_take_pictures())
                .first() is not None)
    assert in_sql == allow_quick_scan.admits(user, CAPTURE_ROUTE)


@pytest.mark.unit
def test_the_agreement_test_covers_every_role():
    import re
    from app.models.user import USER_ROLE_CHECK

    assert set(re.findall(r"'(\w+)'", USER_ROLE_CHECK)) == {"admin", "operator", "reviewer", "testing", "quick_scan"}


@pytest.mark.unit
def test_a_session_marked_removing_holds_nothing_even_if_the_removal_stops_part_way(client, unit, db_session,
                                                                                    monkeypatch):
    sid = _hold(client, unit, who="other")["id"]

    def fail(*args, **kwargs):
        raise OSError("the drive went away")

    monkeypatch.setattr(quick_scan_removal, "_remove_files", fail)
    resp = client.post(f"/quick-scan/sessions/{sid}/discard", headers=unit["other"][1])
    assert resp.status_code >= 400, resp.text
    assert sid not in camera_hold._holds
    # The session is open again at the next start; until its next picture it holds nothing.
    db_session.query(qs.QuickScanSession).filter_by(id=sid).update({"state": "open"})
    db_session.commit()
    assert _test_capture(client, unit["plain"][1]).status_code == 500


# ---------------------------------------------------------------------------
# J. The table and the running-work list under threads (round 4)
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_table_and_the_running_work_stay_whole_under_concurrent_writers_and_readers(monkeypatch):
    """Writers take and forget holds and begin and end work while readers look; without the lock a reader
    meets a dictionary changed during its iteration, or an end loses a begin."""
    import threading
    import types

    monkeypatch.setattr(camera_hold, "_confirmed", lambda db, sid, owner: None)
    camera_hold._reset_for_tests()
    errors, stop = [], threading.Event()
    me = types.SimpleNamespace(id=-1, username="r", role="operator")

    def writer(n):
        try:
            i = 0
            while not stop.is_set():
                session = types.SimpleNamespace(id=f"s{n}-{i % 50}", owner_id=1000 + n, owner_username="w",
                                                finished_at=None)
                camera_hold.take(None, session)
                camera_hold.forget(f"s{n}-{(i + 25) % 50}")
                user = types.SimpleNamespace(id=2000 + (i % 3), username="w", role="operator")
                began = camera_hold.begin_camera_work(user)
                camera_hold.end_camera_work(user, began)
                i += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))

    def reader():
        try:
            while not stop.is_set():
                camera_hold.holder(None, me)
                camera_hold.other_camera_work(me)
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))

    threads = ([threading.Thread(target=writer, args=(n,)) for n in range(4)]
               + [threading.Thread(target=reader) for _ in range(2)])
    for t in threads:
        t.start()
    stop.wait(2)
    stop.set()
    for t in threads:
        t.join()

    assert errors == []
    assert camera_hold._running == {}
    camera_hold._reset_for_tests()


# ---------------------------------------------------------------------------
# K. A route that takes away the right to take a picture ends the hold (NEH-493)
# ---------------------------------------------------------------------------

def _patch_user(client, unit, path, **kw):
    resp = client.patch(f"/auth/users/{unit['other'][0].id}/{path}", headers=unit["admin"][1], **kw)
    assert resp.status_code == 200, resp.text


@pytest.mark.unit
def test_quick_scan_switched_off_and_on_before_anyone_asks_leaves_no_hold(client, unit):
    """The holder's quick scan is switched off and on again before anyone asks for the cameras: the other
    person's capture within ten minutes of the holder's picture is not refused."""
    sid = _hold(client, unit, who="other")["id"]
    _patch_user(client, unit, "quick-scan", json={"enabled": False})
    assert sid not in camera_hold._holds
    _patch_user(client, unit, "quick-scan", json={"enabled": True})
    unit["clock"].later(minutes=2)

    assert _test_capture(client, unit["plain"][1]).status_code == 500


@pytest.mark.unit
def test_a_role_change_to_a_reviewer_ends_the_hold(client, unit):
    sid = _hold(client, unit, who="other")["id"]
    _patch_user(client, unit, "role", json={"role": "reviewer"})
    assert sid not in camera_hold._holds
    _patch_user(client, unit, "role", json={"role": "operator"})
    _patch_user(client, unit, "quick-scan", json={"enabled": True})

    assert _test_capture(client, unit["plain"][1]).status_code == 500


@pytest.mark.unit
@pytest.mark.parametrize("role", ["admin", "quick_scan"])
def test_a_role_change_to_a_role_that_takes_pictures_keeps_the_hold(client, unit, role):
    sid = _hold(client, unit, who="other")["id"]
    _patch_user(client, unit, "role", json={"role": role})
    assert sid in camera_hold._holds

    _held_by(_test_capture(client, unit["plain"][1]), "otto")


@pytest.mark.unit
def test_deactivation_ends_the_hold(client, unit):
    sid = _hold(client, unit, who="other")["id"]
    _patch_user(client, unit, "active", params={"is_active": False})
    assert sid not in camera_hold._holds
    _patch_user(client, unit, "active", params={"is_active": True})

    assert _test_capture(client, unit["plain"][1]).status_code == 500


@pytest.mark.unit
def test_deleting_the_account_ends_the_hold(client, unit):
    sid = _hold(client, unit, who="other")["id"]
    resp = client.delete(f"/auth/users/{unit['other'][0].id}", headers=unit["admin"][1])
    assert resp.status_code == 200, resp.text

    assert sid not in camera_hold._holds
    assert _test_capture(client, unit["plain"][1]).status_code == 500


@pytest.mark.unit
def test_taking_away_one_persons_right_leaves_another_persons_hold():
    import types

    camera_hold._reset_for_tests()
    for sid, owner in (("a", 1), ("b", 2), ("c", 1)):
        camera_hold.take(None, types.SimpleNamespace(id=sid, owner_id=owner, owner_username=f"u{owner}",
                                                     finished_at=None))
    camera_hold.forget_owner(1)

    assert set(camera_hold._holds) == {"b"}
    camera_hold._reset_for_tests()
