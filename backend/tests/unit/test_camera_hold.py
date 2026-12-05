"""Quick scan, slice 3: the camera hold (app.core.camera_hold, NEH-354).

A unit has one pair of cameras. While one person quick scans, another
person's camera work for a volume is refused with the holder's name, and a
quick scan is refused while another person did camera work in the last
five minutes.

A. Which routes are held: every route counted as camera work, the two
   camera writes that are not counted, the roles save, and the three
   colour card POSTs; never the reads or the live preview.
B. During another person's hold: an administrator, an operator and the
   testing account are refused with the holder and the time; a reviewer
   gets the route's own 403; the holder is never refused, on either of
   their devices.
C. The other way: a quick scan (start or capture) is refused while another
   person holds the cameras, and within five minutes of another person's
   camera work, not after; one's own camera work never refuses one's own
   quick scan; the live preview is not camera work.
D. The end of a hold: after ten minutes idle; when the holder finishes
   (and their next capture takes it again); when an administrator
   releases it, logged. The hold is read from the database, so it holds
   across a restart; the note of camera work does not.
E. A quick-scan-only account holds the cameras, an operator is refused
   with its name, and it finishes; it cannot release a hold.

    python -m pytest tests/unit/test_camera_hold.py

Version: 0.5.0
"""

from datetime import datetime, timedelta

import pytest

import capture.service as capture_service
from app.core import camera_hold
from app.core import quick_scan as qs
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
    ("PUT", "/cameras/roles"),
    ("POST", "/cameras/alignment-check/{camera_index}"), ("POST", "/cameras/alignment/{camera_index}"),
    ("POST", "/collections/{collection_id}/colour-card/sets"),
    ("POST", "/collections/{collection_id}/colour-card/sets/{set_id}/shots"),
    ("POST", "/collections/{collection_id}/colour-card/skip"),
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
    return (path.replace("{camera_index}", "0").replace("{collection_id}", str(volume_id))
                .replace("{set_id}", "1"))


@pytest.fixture
def clock(monkeypatch):
    """camera_hold's clock, moved by `clock.later(minutes=...)`; the sessions keep the real time."""
    class Clock:
        def __init__(self):
            self.offset = timedelta()

        def later(self, **kw):
            self.offset += timedelta(**kw)

    c = Clock()
    real = qs.utcnow
    monkeypatch.setattr(qs, "utcnow", lambda: real() + c.offset)
    monkeypatch.setattr(camera_hold, "_now", lambda: real() + c.offset)
    yield c
    camera_hold._reset_for_tests()


@pytest.fixture
def unit(client, db_session, people, cams, clock, monkeypatch):  # noqa: F811
    """`people` of the quick scan suite, a testing account, and a test capture that fails at the camera (500)."""
    def fail(index, resolution, focus_check=False):
        raise RuntimeError("no camera here")

    monkeypatch.setattr(capture_service, "test_capture_bytes", fail)
    monkeypatch.setattr(capture_service, "capture_preview_frame", lambda index, resolution: b"jpeg")
    from app.models.collection import Collection
    from app.models.project import Project

    people["testing"] = _user(db_session, "pruebas", "testing")
    people["visitor"] = _user(db_session, "vera", "quick_scan")
    project = Project(name="Proyecto")
    db_session.add(project)
    db_session.commit()
    volume = Collection(name="Tomo", project_id=project.id, filename_stem="xx-tomo-1")
    db_session.add(volume)
    db_session.commit()
    people["volume_id"] = volume.id
    people["clock"] = clock
    return people


def _hold(client, people, who="operator"):
    return _start(client, people[who][1])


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
    assert session["hold_until"] == detail["until"]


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
                                     "message": "beto is capturing a volume. Try again in a few minutes."}
    assert db_session.get(qs.QuickScanSession, sid).next_seq == 1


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
    assert resp.json()["finished_at"] is not None and resp.json()["hold_until"] is None
    assert _test_capture(client, unit["plain"][1]).status_code == 500

    unit["clock"].later(minutes=5, seconds=1)
    assert _capture(client, unit["operator"][1], sid).status_code == 200
    _held_by(_test_capture(client, unit["plain"][1]), "ana")
    session = client.get("/quick-scan/session", headers=unit["operator"][1]).json()["session"]
    assert session["finished_at"] is None and session["hold_until"] is not None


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
    assert client.get("/quick-scan/session", headers=unit["operator"][1]).json()["session"]["count"] == 2
    assert _logs(db_session, "quick_scan_hold_released") == [("jefa", "ana", None)]
    assert client.post("/quick-scan/hold/release", headers=unit["admin"][1]).json() == {"released": []}


@pytest.mark.unit
def test_the_hold_holds_across_a_restart_and_the_note_of_camera_work_does_not(client, unit):
    _hold(client, unit)
    camera_hold._reset_for_tests()  # what a restart of the backend clears
    _held_by(_test_capture(client, unit["plain"][1]), "ana")

    client.post("/quick-scan/session/finish", headers=unit["operator"][1])
    assert _test_capture(client, unit["plain"][1]).status_code == 500
    assert client.post("/quick-scan/session", headers=unit["other"][1]).json()["detail"]["code"] == "cameras_in_use"
    camera_hold._reset_for_tests()
    assert client.post("/quick-scan/session", headers=unit["other"][1]).status_code == 201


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
    assert resp.json()["hold_until"] is None
    assert _test_capture(client, unit["plain"][1]).status_code == 500
