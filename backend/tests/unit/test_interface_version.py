"""This suite pins the refusal of a write from an interface build other than the backend's own.

A browser tab that loaded the interface before the unit was updated keeps
running the old code against the new backend. Release 0.5.0 renamed API
fields, so a 0.4.0 page misreads the answers it gets and can then send a
write that names the wrong record: a DELETE /records/{id} from a gallery
that kept another volume's list, a missing-page decision from a retakes
page that lost the volumes. Neither request carries an old name, so the
refusal of old names (app.core.old_api_names) does not stop it.

Every request the interface makes carries X-Captua-Interface-Version with
the version of the build that sent it. The backend refuses a request whose
method is not GET, HEAD or OPTIONS unless that header equals its own
version (app.core.interface_version), with 400 and the code
`page_from_earlier_version`, before routing, so before any permission check,
body parsing or handler, and nothing is written. The exemptions are listed
in one place, each with its reason.

The test client sends the backend's version by default (tests/conftest.py);
a test that needs a request without it removes the header from its client.

    python -m pytest tests/unit/test_interface_version.py

Version: 0.5.0
"""

import re

import pytest

from tests.unit.test_record_move_offsite import _setup, admin  # noqa: F401  (fixture)

HEADER = "X-Captua-Interface-Version"
CODE = "page_from_earlier_version"
SAFE = {"GET", "HEAD", "OPTIONS"}


def _own_version():
    from app.core.version import release_version
    return release_version()


def _without_header(client):
    client.headers.pop(HEADER, None)
    return client


def _refused(resp):
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == CODE
    assert "earlier version of Captua" in detail["message"]
    assert "versión anterior de Captua" in detail["message"]


def _not_refused(resp):
    assert not (resp.status_code == 400 and isinstance(resp.json().get("detail"), dict)
                and resp.json()["detail"].get("code") == CODE), resp.text


def _stored(db, rec):
    db.expire_all()
    return db.get(type(rec), rec.id)


# ---------------------------------------------------------------------------
# The two sequences of round 6: writes from a 0.4.0 page that carry no old name
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_delete_by_record_id_from_an_old_page_is_refused_and_deletes_nothing(admin, db_session):
    from app.models.record import Record, RecordImage

    _, _, rec, _ = _setup(db_session, stored=False)
    resp = _without_header(admin).delete(f"/records/{rec.id}")

    _refused(resp)
    db_session.expire_all()
    assert db_session.get(Record, rec.id) is not None
    assert db_session.query(RecordImage).filter(RecordImage.record_id == rec.id).count() == 1


@pytest.mark.unit
def test_a_missing_page_close_from_an_old_page_is_refused_and_records_nothing(admin, db_session):
    from app.models.record import Record

    a, _, _, _ = _setup(db_session, stored=False)
    rec = Record(title="P - Dual capture", status="captured", capture_mode="dual", volume_id=a.id,
                 sequence=9, missing_side="both")
    db_session.add(rec)
    db_session.commit()

    resp = _without_header(admin).post(f"/records/{rec.id}/close-missing", json={"reason": "foliation_skip"})

    _refused(resp)
    stored = _stored(db_session, rec)
    assert (stored.closed_reason, stored.missing_side) == (None, "both")


# ---------------------------------------------------------------------------
# The comparison: exact equality with the backend's own version
# ---------------------------------------------------------------------------

@pytest.mark.unit
@pytest.mark.parametrize("sent", ["0.4.0-not-this", "", " {v}", "{v} ", "{v}.0", "v{v}"])
def test_a_write_from_another_build_is_refused(admin, db_session, sent):
    _, _, rec, _ = _setup(db_session, stored=False)
    value = sent.format(v=_own_version())
    assert value != _own_version()

    resp = admin.patch(f"/records/{rec.id}", json={"title": "folio 2"}, headers={HEADER: value})

    _refused(resp)
    assert _stored(db_session, rec).title == "f1"


@pytest.mark.unit
def test_a_write_from_this_build_is_accepted(admin, db_session):
    _, _, rec, _ = _setup(db_session, stored=False)

    resp = _without_header(admin).patch(f"/records/{rec.id}", json={"title": "folio 2"},
                                        headers={HEADER: _own_version()})

    assert resp.status_code == 200, resp.text
    assert _stored(db_session, rec).title == "folio 2"


@pytest.mark.unit
def test_a_read_without_the_header_is_answered(admin, db_session):
    a, _, rec, other = _setup(db_session, stored=False)
    raw = _without_header(admin)

    listed = raw.get("/records/", params={"volume_id": a.id})

    assert listed.status_code == 200, listed.text
    assert {r["id"] for r in listed.json()} == {rec.id, other.id}
    # HEAD and OPTIONS are not refused either; /health declares GET only, so both are 405.
    assert raw.head("/health").status_code == 405
    assert raw.options("/health").status_code == 405


@pytest.mark.unit
def test_an_unauthenticated_old_write_is_refused_as_old_not_as_signed_out(client, db_session):
    resp = _without_header(client).post("/projects/", json={"name": "P"})

    _refused(resp)


@pytest.mark.unit
def test_an_old_write_to_an_address_no_route_has_is_refused_too(client, db_session):
    """The check runs before routing: nothing behind it decides whether it applies."""
    _refused(_without_header(client).post("/no-such-route/", json={}))


@pytest.mark.unit
def test_an_old_upload_is_refused_before_its_body_is_read(admin, db_session, monkeypatch):
    """A multipart body is parsed by FastAPI before any dependency; the check comes before that."""
    import starlette.requests

    _, _, rec, _ = _setup(db_session, stored=False)
    parsed = []
    original = starlette.requests.Request.form

    def spy(self, *args, **kwargs):
        parsed.append(self.url.path)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(starlette.requests.Request, "form", spy)

    resp = _without_header(admin).post(f"/records/{rec.id}/images", params={"role": "single"},
                                       files={"file": ("x.jpg", b"\xff\xd8" + b"0" * 1024, "image/jpeg")})

    _refused(resp)
    assert parsed == []


# ---------------------------------------------------------------------------
# No route escapes: every route that can change something refuses an old write
# ---------------------------------------------------------------------------

def _routes():
    """(method, path template) for every route and method of the application."""
    from fastapi.routing import iter_route_contexts

    from app.main import app
    out = []
    for context in iter_route_contexts(app.routes):
        for method in sorted(context.methods or ()):
            out.append((method, context.path))
    return out


def _filled(path):
    return re.sub(r"\{[^}]+\}", "0" * 32, path)


@pytest.mark.unit
def test_the_application_has_no_mount_and_no_route_outside_the_walk():
    """Every entry of app.routes is a route or an included router; no sub-application is mounted.

    The check is a middleware of the application, so a mount would be covered
    too; this keeps the walk below a complete list of what can be called.
    """
    from fastapi.routing import iter_route_contexts
    from starlette.routing import Host, Mount, Route, WebSocketRoute

    from app.main import app
    assert not [r for r in app.routes if isinstance(r, (Mount, Host, WebSocketRoute))]
    assert {type(r).__name__ for r in app.routes if not isinstance(r, Route)} == {"_IncludedRouter"}
    assert all(isinstance(c.original_route, Route) for c in iter_route_contexts(app.routes))


@pytest.mark.unit
def test_every_route_that_can_change_something_refuses_a_request_without_the_header(client, db_session):
    from app.core.interface_version import EXEMPT

    raw = _without_header(client)
    writes = [(m, p) for m, p in _routes() if m not in SAFE]
    assert len(writes) > 100  # the walk saw the routers, not only the application's own routes

    answered = []
    for method, path in writes:
        if (method, path) in EXEMPT:
            continue
        resp = raw.request(method, _filled(path), json={})
        detail = resp.json().get("detail") if resp.headers.get("content-type", "").startswith(
            "application/json") else None
        if not (resp.status_code == 400 and isinstance(detail, dict) and detail.get("code") == CODE):
            answered.append((method, path, resp.status_code))
    assert answered == []


@pytest.mark.unit
def test_every_exemption_names_a_route_of_the_application_and_gives_a_reason():
    from app.core.interface_version import EXEMPT

    routes = set(_routes())
    for (method, path), reason in EXEMPT.items():
        assert method not in SAFE
        assert (method, path) in routes, (method, path)
        assert isinstance(reason, str) and len(reason) > 40
    assert set(EXEMPT) == {("POST", "/auth/login"), ("POST", "/auth/logout")}


# ---------------------------------------------------------------------------
# The exemptions
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_an_old_sign_in_page_still_signs_in(client, test_user):
    """The old page then shows the refusal of its first write, which tells the person to reload."""
    resp = _without_header(client).post("/auth/login", json={"username": "testuser", "password": "testpassword"},
                                        headers={"X-Requested-With": "XMLHttpRequest"})

    assert resp.status_code == 200, resp.text
    assert "set-cookie" in resp.headers


@pytest.mark.unit
def test_an_old_page_still_signs_out(client, test_user):
    """Otherwise the old page clears its own state and leaves the session open on a shared unit."""
    raw = _without_header(client)
    login = raw.post("/auth/login", json={"username": "testuser", "password": "testpassword"},
                     headers={"X-Requested-With": "XMLHttpRequest"})
    assert login.status_code == 200, login.text
    assert raw.get("/users/me").status_code == 200

    out = raw.post("/auth/logout", headers={"X-Requested-With": "XMLHttpRequest"})

    assert out.status_code == 204, out.text
    assert raw.get("/users/me").status_code == 401


# ---------------------------------------------------------------------------
# Cross-origin requests: the preflight allows the header, and a refusal is readable
# ---------------------------------------------------------------------------

USB_COPY = "/quick-scan/sessions/" + "a" * 32 + "/usb-copy"


def _kiosk():
    from fastapi.testclient import TestClient

    from app.main import app
    return TestClient(app, client=("127.0.0.1", 50000), base_url="http://localhost:8000")


@pytest.mark.unit
def test_the_kiosk_preflight_allows_the_header(client, db_session):
    pre = _kiosk().options(USB_COPY, headers={
        "Origin": "http://localhost", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-requested-with,x-captua-interface-version"})

    assert pre.status_code == 200, pre.text
    assert pre.headers["access-control-allow-origin"] == "http://localhost"
    assert "x-captua-interface-version" in pre.headers["access-control-allow-headers"].lower()


@pytest.mark.unit
def test_a_kiosk_post_with_the_header_reaches_the_route(client, db_session):
    resp = _kiosk().post(USB_COPY, json={}, headers={
        "Origin": "http://localhost", "X-Requested-With": "XMLHttpRequest", HEADER: _own_version()})

    _not_refused(resp)
    assert resp.headers["access-control-allow-origin"] == "http://localhost"


@pytest.mark.unit
def test_a_kiosk_post_without_the_header_is_refused_and_the_page_can_read_why(client, db_session):
    kiosk = _without_header(_kiosk())
    resp = kiosk.post(USB_COPY, json={}, headers={"Origin": "http://localhost", "X-Requested-With": "XMLHttpRequest"})

    _refused(resp)
    assert resp.headers["access-control-allow-origin"] == "http://localhost"


@pytest.mark.unit
def test_the_first_run_preflight_allows_the_header(client, db_session):
    pre = _kiosk().options("/auth/register", headers={
        "Origin": "http://localhost", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-captua-interface-version"})

    assert pre.status_code == 200, pre.text
    assert "x-captua-interface-version" in pre.headers["access-control-allow-headers"].lower()


@pytest.mark.unit
def test_the_development_origin_preflight_allows_the_header(client, db_session):
    from app.core.config import settings

    origin = settings.CORS_ORIGINS[0]
    pre = client.options("/records/1", headers={
        "Origin": origin, "Access-Control-Request-Method": "DELETE",
        "Access-Control-Request-Headers": "x-requested-with,x-captua-interface-version"})

    assert pre.status_code == 200, pre.text
    assert "x-captua-interface-version" in pre.headers["access-control-allow-headers"].lower()
