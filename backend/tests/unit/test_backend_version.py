"""This suite pins the backend's statement of its own version on every answer.

The backend refuses a write from an interface build other than its own
(app.core.interface_version). The reverse case is a page of a later build
left open while the unit is rolled back: the earlier backend answers the
later page's reads in its own terms, and the page would show and act on
them. So every answer the backend gives carries X-Captua-Backend-Version,
the release the process started with, and the interface uses nothing from a
successful answer whose header is absent or different
(frontend/src/lib/backend-version.ts). A 0.4.0 backend sends no such header,
so a 0.5.0 page uses nothing it answers.

The header is on every kind of answer: a route's own answer, a 404, the
version refusal, a 500 for an error a handler raised, a streamed download
and a CORS preflight. Cross-origin pages (the kiosk's quick scan screen and
the first-run page ask the backend's loopback address) can read it, because
every CORS path exposes it. The version is read when the process starts,
not at the first request.

    python -m pytest tests/unit/test_backend_version.py

Version: 0.5.0
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.unit.test_quick_scan import (  # noqa: F401  (fixtures)
    _capture, _start, cams, people,
)

BACKEND_HEADER = "X-Captua-Backend-Version"
INTERFACE_HEADER = "X-Captua-Interface-Version"


def _own_version():
    from app.core.interface_version import own_version
    return own_version()


def _stated(resp):
    assert resp.headers.get(BACKEND_HEADER) == _own_version(), (resp.status_code, dict(resp.headers))


@pytest.mark.unit
def test_one_module_owns_both_names():
    from app.core.interface_version import BACKEND_HEADER as backend, HEADER as interface

    assert (interface, backend) == (INTERFACE_HEADER, BACKEND_HEADER)


# ---------------------------------------------------------------------------
# Every kind of answer
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_successful_answer_states_the_version(client, db_session):
    resp = client.get("/health")

    assert resp.status_code == 200
    _stated(resp)


@pytest.mark.unit
def test_a_404_states_the_version(client, db_session):
    resp = client.get("/no-such-address")

    assert resp.status_code == 404
    _stated(resp)


@pytest.mark.unit
def test_the_version_refusal_states_the_version(client, db_session):
    client.headers.pop(INTERFACE_HEADER, None)
    resp = client.post("/projects/", json={"name": "P"}, headers={"X-Requested-With": "XMLHttpRequest"})

    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "page_from_earlier_version"
    _stated(resp)


@pytest.mark.unit
def test_a_sign_in_answer_states_the_version(client, test_user):
    resp = client.post("/auth/login", json={"username": "testuser", "password": "testpassword"},
                       headers={"X-Requested-With": "XMLHttpRequest"})

    assert resp.status_code == 200, resp.text
    _stated(resp)


@pytest.mark.unit
def test_an_error_a_handler_raised_states_the_version(db_session):
    from fastapi.testclient import TestClient

    from app.api.deps import get_db_dependency
    from app.main import app

    def broken():
        raise RuntimeError("the database went away")
        yield  # pragma: no cover

    app.dependency_overrides[get_db_dependency] = broken
    try:
        resp = TestClient(app, raise_server_exceptions=False).get("/projects/")
    finally:
        app.dependency_overrides.pop(get_db_dependency, None)

    assert resp.status_code == 500
    _stated(resp)


@pytest.mark.unit
def test_a_streamed_download_states_the_version(client, db_session, people, cams, override_projects_root):
    owner = people["operator"][1]
    sid = _start(client, owner)["id"]
    assert _capture(client, owner, sid).status_code == 200

    resp = client.get(f"/quick-scan/sessions/{sid}/admin/download", headers=people["admin"][1])

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/zip"
    _stated(resp)


@pytest.mark.unit
def test_a_preflight_states_the_version(client, db_session):
    from app.core.config import settings

    pre = client.options("/records/1", headers={
        "Origin": settings.CORS_ORIGINS[0], "Access-Control-Request-Method": "DELETE",
        "Access-Control-Request-Headers": "x-requested-with,x-captua-interface-version"})

    assert pre.status_code == 200, pre.text
    _stated(pre)


# ---------------------------------------------------------------------------
# A cross-origin page can read the header on every CORS path
# ---------------------------------------------------------------------------

def _exposed(resp):
    exposed = {h.strip().lower() for h in resp.headers.get("access-control-expose-headers", "").split(",")}
    assert BACKEND_HEADER.lower() in exposed, dict(resp.headers)
    _stated(resp)


def _loopback():
    from fastapi.testclient import TestClient

    from app.main import app
    return TestClient(app, client=("127.0.0.1", 50000), base_url="http://localhost:8000")


@pytest.mark.unit
def test_the_deployments_origins_can_read_the_header(client, db_session):
    from app.core.config import settings

    resp = client.get("/health", headers={"Origin": settings.CORS_ORIGINS[0]})

    assert resp.headers["access-control-allow-origin"] == settings.CORS_ORIGINS[0]
    _exposed(resp)


@pytest.mark.unit
def test_the_kiosk_page_can_read_the_header(client, db_session):
    resp = _loopback().get("/quick-scan/usb-drives", headers={"Origin": "http://localhost"})

    assert resp.headers["access-control-allow-origin"] == "http://localhost"
    _exposed(resp)


@pytest.mark.unit
def test_the_first_run_page_can_read_the_header(client, db_session):
    resp = _loopback().get("/auth/setup/status", headers={"Origin": "http://localhost"})

    assert resp.status_code == 200, resp.text
    assert resp.headers["access-control-allow-origin"] == "http://localhost"
    _exposed(resp)


# ---------------------------------------------------------------------------
# The version is read when the process starts
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_change_of_the_version_source_after_start_changes_nothing(client, db_session, monkeypatch):
    from app.core import config

    started_with = _own_version()
    monkeypatch.setattr(config.settings, "app_version", started_with + "-changed")

    read = client.get("/health")
    write = client.post("/projects/", json={"name": "P"},
                        headers={"X-Requested-With": "XMLHttpRequest", INTERFACE_HEADER: started_with})

    assert read.headers[BACKEND_HEADER] == started_with
    assert write.status_code != 400, write.text
    assert write.headers[BACKEND_HEADER] == started_with


@pytest.mark.unit
def test_the_version_file_is_read_before_the_first_request(tmp_path):
    """A process whose VERSION changes before it has answered anything keeps the release it started with."""
    real_backend = Path(__file__).resolve().parents[2]
    backend = tmp_path / "backend"
    backend.mkdir()
    (tmp_path / "VERSION").write_text("7.7.7\n")
    script = (
        "import app.core.interface_version as iv\n"
        "open('../VERSION', 'w').write('8.8.8\\n')\n"
        "print(iv.own_version())\n"
    )
    env = {k: v for k, v in os.environ.items() if k not in ("APP_VERSION", "CAPTUA_APP_VERSION", "DTK_APP_VERSION")}
    env["PYTHONPATH"] = str(real_backend)
    out = subprocess.run([sys.executable, "-c", script], cwd=backend, env=env,
                         capture_output=True, text=True, timeout=120)

    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().splitlines()[-1] == "7.7.7"
