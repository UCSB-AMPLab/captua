"""Sign-in attempts sent at the same moment cannot exceed the throttle's limits (NEH-431).

The throttle counts an attempt in the same step as it checks the lock
(LoginThrottle.admit), before the password is verified. With four failures
on an account, of two attempts sent together the first is counted as the
fifth and locks the account, and the second is answered 429 without its
password being checked. A correct password then takes its own count back:
the account's count is cleared, and the attempt is withdrawn from the
machine's count, so successful sign-ins never add up towards the machine
limit. POST /auth/password-reset counts the current password the same way.

The route tests hold the first request inside the password check (a
stand-in for verify_password that waits on an event) and send the second
meanwhile. The throttle is process memory, not the database, so the
database the tests run on (SQLite) does not change what they show.

    python -m pytest tests/unit/test_login_throttle_concurrency.py

Version: 0.4.1
"""

import threading

import pytest

from tests.unit.test_login_throttle import FakeClock
from tests.unit.test_testing_space_admin import (
    PASSWORD,
    _bearer,
    _ordinary_user,
    _real_auth,
    _token_for,
    fresh_throttle,  # noqa: F401  (autouse fixture)
    sends,  # noqa: F401  (autouse fixture)
)

WRONG = "fake-wrong-pw"
HOLD = 10  # seconds a held check waits for its release before giving up


# ---------------------------------------------------------------------------
# The throttle alone
# ---------------------------------------------------------------------------

def test_admit_counts_the_attempt_and_the_fifth_locks_the_account():
    from app.core.login_throttle import LoginThrottle
    th = LoginThrottle(clock=FakeClock())
    for _ in range(4):
        th.record_failure("user:alice", "ip:10.0.0.5")
    retry, locked, attempt = th.admit("user:alice", "ip:10.0.0.5")
    assert (retry, locked) == (0, ()) and attempt is not None
    retry, locked, second = th.admit("user:alice", "ip:10.0.0.5")
    assert second is None and locked == ("user:alice",) and retry > 0


def test_a_withdrawn_attempt_is_no_longer_counted():
    from app.core.login_throttle import LoginThrottle
    th = LoginThrottle(clock=FakeClock())
    th.record_failure("user:alice", "ip:10.0.0.5")
    before = {k: list(v["failures"]) for k, v in th._state.items()}
    _, _, attempt = th.admit("user:alice", "ip:10.0.0.5")
    th.withdraw(attempt)
    assert {k: list(v["failures"]) for k, v in th._state.items()} == before


def test_withdrawing_the_attempt_that_locked_a_key_unlocks_it_and_keeps_the_rest():
    from app.core.login_throttle import LoginThrottle
    th = LoginThrottle(clock=FakeClock())
    for _ in range(19):
        th.record_failure("ip:10.0.0.5")
    _, _, attempt = th.admit("user:carla", "ip:10.0.0.5")  # the twentieth locks the machine
    assert th.lockout("ip:10.0.0.5")[1] == ("ip:10.0.0.5",)
    th.withdraw(attempt)
    assert th.lockout("ip:10.0.0.5") == (0, ())
    assert len(th._state["ip:10.0.0.5"]["failures"]) == 19
    th.record_failure("ip:10.0.0.5")
    assert th.lockout("ip:10.0.0.5")[1] == ("ip:10.0.0.5",)


def test_many_threads_at_once_are_admitted_no_more_than_the_limit():
    from app.core.login_throttle import LoginThrottle
    th = LoginThrottle()
    start = threading.Barrier(40)
    admitted = []

    def one():
        start.wait()
        admitted.append(th.admit("user:alice", "ip:10.0.0.5")[2] is not None)

    threads = [threading.Thread(target=one) for _ in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert admitted.count(True) == 5


# ---------------------------------------------------------------------------
# Two requests, the first held inside its password check
# ---------------------------------------------------------------------------

class HeldCheck:
    """A verify_password that holds each call until the test releases it, in order."""

    def __init__(self, real):
        self.real = real
        self.lock = threading.Lock()
        self.calls = []  # one (entered, release) pair of events per call

    def __call__(self, password, hashed):
        entered, release = threading.Event(), threading.Event()
        with self.lock:
            self.calls.append((entered, release))
        entered.set()
        release.wait(HOLD)
        return self.real(password, hashed)

    def release_all(self):
        with self.lock:
            calls = list(self.calls)
        for _, release in calls:
            release.set()


def _in_thread(fn):
    out = {}
    thread = threading.Thread(target=lambda: out.setdefault("resp", fn()))
    thread.start()
    return thread, out


def _hold_checks(monkeypatch):
    from app.api import auth as auth_mod
    held = HeldCheck(auth_mod.verify_password)
    monkeypatch.setattr(auth_mod, "verify_password", held)
    return held


def _first_is_held(held):
    deadline = threading.Event()
    for _ in range(HOLD * 20):
        if held.calls and held.calls[0][0].is_set():
            return
        deadline.wait(0.05)
    pytest.fail("the first request never reached the password check")


@pytest.mark.unit
def test_two_sign_ins_sent_together_after_four_failures_check_one_password(client, db_session, monkeypatch):
    from app.api import auth as auth_mod
    _ordinary_user(db_session)
    _real_auth()
    for _ in range(4):
        assert client.post("/auth/login", json={"username": "ana", "password": WRONG}).status_code == 401

    held = _hold_checks(monkeypatch)
    first, first_out = _in_thread(
        lambda: client.post("/auth/login", json={"username": "ana", "password": WRONG}))
    try:
        _first_is_held(held)
        second, second_out = _in_thread(
            lambda: client.post("/auth/login", json={"username": "ana", "password": WRONG}))
        second.join(3)
        checked_while_held = len(held.calls)
    finally:
        held.release_all()
        first.join(HOLD)
    second.join(HOLD)

    assert checked_while_held == 1, "the second request reached the password check"
    assert first_out["resp"].status_code == 401
    assert second_out["resp"].status_code == 429
    assert second_out["resp"].json()["detail"]["code"] == "account_locked"
    assert auth_mod.login_throttle.lockout("user:ana")[1] == ("user:ana",)


@pytest.mark.unit
def test_the_held_fifth_attempt_with_the_right_password_signs_in_and_clears_the_count(
        client, db_session, monkeypatch):
    from app.api import auth as auth_mod
    _ordinary_user(db_session)
    _real_auth()
    for _ in range(4):
        assert client.post("/auth/login", json={"username": "ana", "password": WRONG}).status_code == 401
    machine_before = len(auth_mod.login_throttle._state["ip:testclient"]["failures"])

    held = _hold_checks(monkeypatch)
    first, first_out = _in_thread(
        lambda: client.post("/auth/login", json={"username": "ana", "password": PASSWORD}))
    try:
        _first_is_held(held)
        assert client.post("/auth/login", json={"username": "ana", "password": PASSWORD}).status_code == 429
    finally:
        held.release_all()
        first.join(HOLD)

    assert first_out["resp"].status_code == 200
    assert "user:ana" not in auth_mod.login_throttle._state
    assert len(auth_mod.login_throttle._state["ip:testclient"]["failures"]) == machine_before


@pytest.mark.unit
def test_successful_sign_ins_do_not_count_towards_the_machine_limit(client, db_session):
    from app.api import auth as auth_mod
    _ordinary_user(db_session)
    _real_auth()
    for _ in range(25):
        assert client.post("/auth/login", json={"username": "ana", "password": PASSWORD}).status_code == 200
    assert auth_mod.login_throttle.lockout("ip:testclient") == (0, ())
    assert not auth_mod.login_throttle._state.get("ip:testclient", {}).get("failures")


@pytest.mark.unit
def test_two_password_changes_sent_together_after_four_failures_check_one_password(
        client, db_session, monkeypatch):
    _ordinary_user(db_session)
    token = _token_for(client, "ana", PASSWORD)

    def change():
        _real_auth()
        return client.post("/auth/password-reset", headers=_bearer(token),
                           json={"old_password": WRONG, "new_password": "fake-new-pw-431"})

    client.cookies.clear()
    for _ in range(4):
        assert change().status_code == 401

    held = _hold_checks(monkeypatch)
    first, first_out = _in_thread(change)
    try:
        _first_is_held(held)
        second, second_out = _in_thread(change)
        second.join(3)
        checked_while_held = len(held.calls)
    finally:
        held.release_all()
        first.join(HOLD)
    second.join(HOLD)

    assert checked_while_held == 1, "the second request reached the password check"
    assert first_out["resp"].status_code == 401
    assert second_out["resp"].status_code == 429
