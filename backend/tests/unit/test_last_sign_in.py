"""Each user's last successful sign-in (NEH-226).

POST /auth/login writes users.last_login_at when the sign-in succeeds, and
only then: a wrong password, or the right password of an inactive account,
leaves it as it was. The users list (GET /auth/users) and a user's read
return it, null for an account that has never signed in.

    python -m pytest tests/unit/test_last_sign_in.py

Version: 0.4.1
"""

from datetime import datetime

import pytest

from tests.unit.test_offsite_free import _as

PASSWORD = "fake-right-pw"


def _user(db, username, active=True):
    from app.core.security import hash_password
    from app.models.user import User

    user = User(username=username, hashed_password=hash_password(PASSWORD), role="operator", is_active=active)
    db.add(user)
    db.commit()
    return user


def _listed(client):
    _as("admin")
    return {u["username"]: u for u in client.get("/auth/users").json()}


@pytest.mark.unit
def test_a_successful_sign_in_is_recorded_and_listed(client, db_session):
    _user(db_session, "ana")
    _user(db_session, "beto")
    before = datetime.utcnow()

    assert client.post("/auth/login", json={"username": "ana", "password": PASSWORD}).status_code == 200

    listed = _listed(client)
    at = datetime.fromisoformat(listed["ana"]["last_login_at"].replace("Z", "+00:00")).replace(tzinfo=None)
    assert before.replace(microsecond=0) <= at <= datetime.utcnow()
    assert listed["beto"]["last_login_at"] is None


@pytest.mark.unit
def test_a_refused_sign_in_changes_nothing(client, db_session):
    from app.models.user import User

    _user(db_session, "ana")
    _user(db_session, "ines", active=False)

    assert client.post("/auth/login", json={"username": "ana", "password": "fake-wrong-pw"}).status_code == 401
    assert client.post("/auth/login", json={"username": "ines", "password": PASSWORD}).status_code == 403

    db_session.expire_all()
    assert [u.last_login_at for u in db_session.query(User).order_by(User.username)] == [None, None]


@pytest.mark.unit
def test_a_users_read_carries_it(client, db_session):
    user = _user(db_session, "ana")
    client.post("/auth/login", json={"username": "ana", "password": PASSWORD})
    _as("admin")

    assert client.get(f"/auth/users/{user.id}").json()["last_login_at"] is not None
