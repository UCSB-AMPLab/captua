"""What POST /auth/register answers on each of its paths.

The first account is an administrator made without a session; when
another process creates the first account between the count and the row
lock, the request is handled as a later account. A later account needs a
current administrator's token: none is 401 "Not authenticated", an
unreadable one or one whose version has been raised is 401 "Invalid or
expired token", and a token of someone who is not an administrator is 403.
The log line names `bootstrap` for the first account and the
administrator for a later one.

    python -m pytest tests/unit/test_register_branches.py

Version: 0.5.0
"""

import pytest


def _make_user(db_session, username, role, token_version=0):
    from app.core.security import hash_password
    from app.models.user import User
    u = User(username=username, hashed_password=hash_password("fake-pw-1"), role=role, is_active=True,
             token_version=token_version)
    db_session.add(u)
    db_session.commit()
    db_session.refresh(u)
    return u


def _bearer(user, version=0):
    from app.core.security import create_access_token
    return {"Authorization": f"Bearer {create_access_token(subject=str(user.id), version=version)}"}


def _created_logs(db_session):
    from app.models.system_log import SystemLog
    db_session.expire_all()
    return [(r.actor, r.subject) for r in db_session.query(SystemLog).filter(SystemLog.action == "user_created")]


def test_the_first_account_is_an_admin_logged_as_bootstrap(client, db_session):
    resp = client.post("/auth/register", json={"username": "primera", "password": "fake-pw-12"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["role"] == "admin"
    assert _created_logs(db_session) == [("bootstrap", "primera")]


def test_a_later_account_is_a_reviewer_logged_with_the_admin(client, db_session):
    admin = _make_user(db_session, "jefa", "admin")
    resp = client.post("/auth/register", json={"username": "nueva", "password": "fake-pw-12"},
                       headers=_bearer(admin))
    assert resp.status_code == 200, resp.text
    assert resp.json()["role"] == "reviewer"
    assert _created_logs(db_session) == [("jefa", "nueva")]


def test_a_later_account_without_a_session_is_401(client, db_session):
    _make_user(db_session, "jefa", "admin")
    resp = client.post("/auth/register", json={"username": "nueva", "password": "fake-pw-12"})
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Not authenticated"


def test_an_unreadable_token_is_401(client, db_session):
    _make_user(db_session, "jefa", "admin")
    resp = client.post("/auth/register", json={"username": "nueva", "password": "fake-pw-12"},
                       headers={"Authorization": "Bearer not-a-token"})
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Invalid or expired token"


def test_a_token_of_an_older_version_is_401(client, db_session):
    admin = _make_user(db_session, "jefa", "admin", token_version=2)
    resp = client.post("/auth/register", json={"username": "nueva", "password": "fake-pw-12"},
                       headers=_bearer(admin, version=1))
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Invalid or expired token"


def test_a_reviewers_token_is_403(client, db_session):
    _make_user(db_session, "jefa", "admin")
    reviewer = _make_user(db_session, "revisora", "reviewer")
    resp = client.post("/auth/register", json={"username": "nueva", "password": "fake-pw-12"},
                       headers=_bearer(reviewer))
    assert resp.status_code == 403
    assert resp.json()["detail"] == "Only admins can register new users"


def test_a_token_of_a_user_who_is_gone_is_403(client, db_session):
    _make_user(db_session, "jefa", "admin")
    ghost = _make_user(db_session, "fantasma", "admin")
    ghost_header = _bearer(ghost)
    db_session.delete(ghost)
    db_session.commit()
    resp = client.post("/auth/register", json={"username": "nueva", "password": "fake-pw-12"},
                       headers=ghost_header)
    assert resp.status_code == 403
    assert resp.json()["detail"] == "Only admins can register new users"


@pytest.mark.parametrize("with_token", [False, True])
def test_a_first_account_made_meanwhile_turns_the_request_into_a_later_one(client, db_session, monkeypatch,
                                                                           with_token):
    from app.core import unit_mode
    real_lock = unit_mode.lock_for_first_account
    made = {}

    def lock_after_another_first_account(db):
        from app.core.security import hash_password
        from app.models.user import User
        other = User(username="otra", hashed_password=hash_password("fake-pw-1"), role="admin", is_active=True,
                     token_version=0)
        db.add(other)
        db.commit()
        made["admin"] = other.id
        real_lock(db)

    monkeypatch.setattr(unit_mode, "lock_for_first_account", lock_after_another_first_account)

    if with_token:
        from app.core.security import create_access_token

        # The token names the account the other process is about to create (id 1 in an empty table).
        headers = {"Authorization": f"Bearer {create_access_token(subject='1', version=0)}"}
    else:
        headers = {}
    resp = client.post("/auth/register", json={"username": "nueva", "password": "fake-pw-12"}, headers=headers)
    assert made["admin"] == 1
    if with_token:
        assert resp.status_code == 200, resp.text
        assert resp.json()["role"] == "reviewer"
        assert _created_logs(db_session) == [("otra", "nueva")]
    else:
        assert resp.status_code == 401
        assert resp.json()["detail"] == "Not authenticated"
