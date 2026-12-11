"""Quick scan, slice 5: quick-scan-only accounts (role `quick_scan`).

An administrator creates one, or changes an account into one, from the
Users page. The account takes quick-scan pictures and collects them; the
role is the capability, so the account's quick scan switch is neither
needed nor offered. Which routes it reaches is in
tests/unit/test_testing_space_access.py, section H.

A. The role: given at creation and by a role change, the switch cleared and
   refused for it, and changed back by an administrator.
B. Fisqua: the account is in no operators list, and a role change to or
   from it sends the list, as every role change does; the switch sends
   nothing.
C. The session: sign-in, the session check, renewal, its own password and
   sign-out work for it, and a role change applies from the next request.
D. Quick scan: it starts a session and takes, reads, downloads and collects
   pictures with its switch off.

    python -m pytest tests/unit/test_quick_scan_account.py

Version: 0.5.0
"""

import pytest

from tests.unit.test_quick_scan import _capture, _start, _user, cams  # noqa: F401  (fixture)


@pytest.fixture
def sent(monkeypatch):
    """Each send of the operators list to Fisqua that a route asks for, counted."""
    from app.api import auth
    calls = []
    monkeypatch.setattr(auth, "notify_operators_changed", lambda: calls.append(1))
    return calls


@pytest.fixture
def staff(client, db_session):
    return {
        "admin": _user(db_session, "jefa", "admin"),
        "operator": _user(db_session, "ana", "operator", quick_scan=True),
        "visitor": _user(db_session, "vera", "quick_scan"),
    }


def _role(client, staff, user_id, role):
    return client.patch(f"/auth/users/{user_id}/role", headers=staff["admin"][1], json={"role": role})


# ---------------------------------------------------------------------------
# A. The role
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_role_is_a_valid_role():
    from app.schemas.user import VALID_ROLES, UserCreate, UserRoleUpdate
    assert "quick_scan" in VALID_ROLES
    assert UserRoleUpdate(role="quick_scan").role == "quick_scan"
    assert UserCreate(username="v", password="12345678", role="quick_scan").role == "quick_scan"
    with pytest.raises(Exception):
        UserRoleUpdate(role="testing")


@pytest.mark.unit
def test_an_administrator_creates_a_quick_scan_only_account(client, db_session, staff, sent):
    """As the Users page does: register (a reviewer), then the role."""
    resp = client.post("/auth/register", headers=staff["admin"][1],
                       json={"username": "visita", "password": "12345678", "role": "quick_scan"})
    assert resp.status_code == 200, resp.text
    resp = _role(client, staff, resp.json()["id"], "quick_scan")
    assert resp.status_code == 200, resp.text
    assert resp.json()["role"] == "quick_scan" and resp.json()["quick_scan"] is False


@pytest.mark.unit
def test_an_operator_changed_into_one_loses_the_switch_and_back_again_does_not_get_it(client, db_session, staff,
                                                                                      sent):
    ana, _ = staff["operator"]
    resp = _role(client, staff, ana.id, "quick_scan")
    assert resp.status_code == 200, resp.text
    assert resp.json()["role"] == "quick_scan" and resp.json()["quick_scan"] is False
    resp = _role(client, staff, ana.id, "operator")
    assert resp.status_code == 200, resp.text
    assert resp.json()["role"] == "operator" and resp.json()["quick_scan"] is False
    from app.models.system_log import SystemLog
    db_session.expire_all()
    details = [r.detail for r in db_session.query(SystemLog).filter(SystemLog.action == "user_role_changed")]
    assert details == ["operator -> quick_scan", "quick_scan -> operator"]


@pytest.mark.unit
def test_the_switch_is_refused_for_the_account(client, db_session, staff):
    vera, _ = staff["visitor"]
    resp = client.patch(f"/auth/users/{vera.id}/quick-scan", headers=staff["admin"][1], json={"enabled": True})
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "quick_scan_not_for_role"
    db_session.refresh(vera)
    assert vera.quick_scan is False


@pytest.mark.unit
def test_the_account_manages_no_users(client, staff):
    vera, h = staff["visitor"]
    ana, _ = staff["operator"]
    assert client.get("/auth/users", headers=h).status_code == 403
    assert client.patch(f"/auth/users/{ana.id}/role", headers=h, json={"role": "quick_scan"}).status_code == 403
    assert client.post("/auth/register", headers=h,
                       json={"username": "otra", "password": "12345678"}).status_code == 403


@pytest.mark.unit
def test_the_account_reaches_nobody_elses_quick_scans(client, staff):
    """The administrator's view of everyone's sessions is refused (test_testing_space_access, section H)."""
    vera, h = staff["visitor"]
    sid = "a" * 32
    assert client.get("/quick-scan/sessions", headers=h).status_code == 403
    assert client.get(f"/quick-scan/sessions/{sid}/admin", headers=h).status_code == 403
    assert client.get(f"/quick-scan/sessions/{sid}/admin/images/1/file", headers=h).status_code == 403
    assert client.get(f"/quick-scan/sessions/{sid}/admin/images/1/thumbnail", headers=h).status_code == 403
    assert client.get(f"/quick-scan/sessions/{sid}/admin/download", headers=h).status_code == 403
    assert client.delete(f"/quick-scan/sessions/{sid}/admin", headers=h).status_code == 403


# ---------------------------------------------------------------------------
# B. Fisqua
# ---------------------------------------------------------------------------

def _operators(db):
    from app.core import fisqua_contract as fc
    from app.core.fisqua_queue import operators_body
    db.expire_all()
    return [o[fc.F_USERNAME] for o in operators_body(db, mode="fisqua")[fc.F_OPERATORS]]


@pytest.mark.unit
def test_operators_body_leaves_the_account_out(db_session, staff):
    assert _operators(db_session) == ["ana", "jefa"]


@pytest.mark.unit
def test_a_role_change_to_or_from_it_sends_the_list(client, db_session, staff, sent):
    ana, _ = staff["operator"]
    assert _role(client, staff, ana.id, "quick_scan").status_code == 200
    assert sent == [1]
    assert _operators(db_session) == ["jefa"]
    vera, _ = staff["visitor"]
    assert _role(client, staff, vera.id, "operator").status_code == 200
    assert sent == [1, 1]
    assert _operators(db_session) == ["jefa", "vera"]


@pytest.mark.unit
def test_the_switch_sends_nothing(client, db_session, staff, sent):
    ana, _ = staff["operator"]
    resp = client.patch(f"/auth/users/{ana.id}/quick-scan", headers=staff["admin"][1], json={"enabled": False})
    assert resp.status_code == 200
    assert sent == []


# ---------------------------------------------------------------------------
# C. The session
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_account_signs_in_renews_changes_its_password_and_signs_out(client, db_session, staff):
    from app.core.security import hash_password
    vera, _ = staff["visitor"]
    vera.hashed_password = hash_password("vieja-123")
    db_session.commit()
    login = client.post("/auth/login", json={"username": "vera", "password": "vieja-123"})
    assert login.status_code == 200, login.text
    h = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("/users/me", headers=h).json()["role"] == "quick_scan"
    renewed = client.post("/auth/refresh", headers=h)
    assert renewed.status_code == 200, renewed.text
    h = {"Authorization": f"Bearer {renewed.json()['access_token']}"}
    changed = client.post("/auth/password-reset", headers=h,
                          json={"old_password": "vieja-123", "new_password": "nueva-123"})
    assert changed.status_code == 200, changed.text
    login = client.post("/auth/login", json={"username": "vera", "password": "nueva-123"})
    assert login.status_code == 200, login.text
    h = {"Authorization": f"Bearer {login.json()['access_token']}", "X-Requested-With": "x"}
    assert client.post("/auth/logout", headers=h).status_code == 204
    assert client.get("/users/me", headers=h).status_code == 401


@pytest.mark.unit
def test_a_role_change_applies_from_the_next_request(client, db_session, staff, cams):
    """The role is read from the database on every request: no new sign-in is needed, and none is forced."""
    ana, h = staff["operator"]
    assert client.get("/projects/", headers=h).status_code == 200
    assert _role(client, staff, ana.id, "quick_scan").status_code == 200
    assert client.get("/projects/", headers=h).status_code == 403
    assert client.get("/users/me", headers=h).json()["role"] == "quick_scan"
    assert client.get("/quick-scan/session", headers=h).status_code == 200
    assert _role(client, staff, ana.id, "operator").status_code == 200
    assert client.get("/projects/", headers=h).status_code == 200


@pytest.mark.unit
def test_an_open_session_stays_its_owners_through_a_role_change(client, db_session, staff, cams):
    """An operator's pictures taken before the change are still theirs to collect afterwards."""
    ana, h = staff["operator"]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    assert _role(client, staff, ana.id, "quick_scan").status_code == 200
    session = client.get("/quick-scan/session", headers=h).json()["session"]
    assert session["id"] == sid and session["count"] == 2


@pytest.mark.unit
def test_the_account_has_no_power_control(client, staff, monkeypatch):
    from app.core import system_helper
    monkeypatch.setattr(system_helper, "run", lambda *a, **k: pytest.fail("the unit was asked to power off"),
                        raising=False)
    resp = client.post("/system/power", headers=staff["visitor"][1], json={"action": "reboot"})
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# D. Quick scan with the switch off
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_account_takes_and_collects_pictures_with_its_switch_off(client, db_session, staff, cams):
    vera, h = staff["visitor"]
    assert vera.quick_scan is False
    sid = _start(client, h)["id"]
    resp = _capture(client, h, sid)
    assert resp.status_code == 200, resp.text
    assert client.get(f"/quick-scan/sessions/{sid}/images/1/thumbnail", headers=h).status_code == 200
    assert client.get(f"/quick-scan/sessions/{sid}/images/1/file", headers=h).status_code == 200
    zipped = client.get(f"/quick-scan/sessions/{sid}/download", headers=h)
    assert zipped.status_code == 200
    collected = client.post(f"/quick-scan/sessions/{sid}/collected", headers=h)
    assert collected.status_code == 200, collected.text
    assert client.get("/quick-scan/session", headers=h).json() == {"session": None}


@pytest.mark.unit
def test_another_persons_session_is_not_found_for_the_account(client, db_session, staff, cams):
    sid = _start(client, staff["operator"][1])["id"]
    h = staff["visitor"][1]
    assert client.get(f"/quick-scan/sessions/{sid}/images/1/file", headers=h).status_code == 404
    assert client.post(f"/quick-scan/sessions/{sid}/discard", headers=h).status_code == 404


# ---------------------------------------------------------------------------
# E. Lists of people who work on volumes
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_account_is_not_made_a_project_member(client, db_session, staff):
    from app.models.project import Project
    from app.models.project_member import ProjectMember
    project = Project(name="Rionegro")
    db_session.add(project)
    db_session.commit()
    vera, _ = staff["visitor"]
    resp = client.post(f"/projects/{project.id}/members", headers=staff["admin"][1],
                       json={"user_id": vera.id, "role": "operator"})
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "quick_scan_account"
    assert db_session.query(ProjectMember).count() == 0
