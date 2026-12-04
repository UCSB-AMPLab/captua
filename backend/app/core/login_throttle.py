"""In-memory login throttle for the single-process appliance.

Deliberately in-memory, not DB-backed: writing a row per failed login would hammer
the SD card, and the backend runs as one uvicorn process, so
process-local state is shared across all requests. State resets on restart, which
is acceptable — an attacker can't restart the service, and a restart only clears
lockouts, it never grants access.

Keys are `user:<name>` for an account and `ip:<address>` for a machine, the
client address the request came from; the caller passes both, so brute force is
bounded whether it targets one account from many machines or many accounts from
one machine. Each kind has its own limit: an account locks after 5 failures, a
machine after 20, both within the same sliding window and for the same lockout
time. The kiosk's browser is one machine for every operator who signs in at it,
so its limit is set above any one account's: one operator's wrong passwords
lock that operator's account long before they lock the station for the others.

A sign-in is admitted and counted in one step (admit), under the same lock,
before its password is verified: requests sent at the same moment are
counted one after the other, so they cannot together make more attempts than
a limit allows. The attempt that reaches a limit locks the key at once. An
attempt that turns out not to be a failure (a correct password) is withdrawn
from the counts (withdraw), and a lock it set is undone.

Version: 0.5.0
"""

import math
import time
from dataclasses import dataclass, field
from threading import Lock
from typing import Callable, Optional


@dataclass
class Attempt:
    """An attempt admit() counted: its time, its keys, and for each key it locked,
    the lock's end and the failures counted before it."""
    at: float
    keys: tuple
    locked: dict = field(default_factory=dict)


ACCOUNT_MAX_FAILURES = 5
MACHINE_MAX_FAILURES = 20
ACCOUNT_PREFIX = "user"
MACHINE_PREFIX = "ip"


class LoginThrottle:
    def __init__(
        self,
        account_max_failures: int = ACCOUNT_MAX_FAILURES,
        machine_max_failures: int = MACHINE_MAX_FAILURES,
        lockout_seconds: int = 300,
        window_seconds: int = 900,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._max = {ACCOUNT_PREFIX: account_max_failures, MACHINE_PREFIX: machine_max_failures}
        self._lockout = lockout_seconds
        self._window = window_seconds
        self._clock = clock
        self._lock = Lock()
        self._state: dict[str, dict] = {}

    def _limit(self, key: str) -> int:
        """The failures that lock `key`, by its kind; a key of no known kind is a ValueError."""
        kind, sep, _ = key.partition(":")
        if not sep or kind not in self._max:
            raise ValueError(f"not a login throttle key: {key!r}")
        return self._max[kind]

    def lockout(self, *keys: str) -> tuple[int, tuple[str, ...]]:
        """Seconds until every given key is free (0 if none is locked), and the
        locked keys in the order given, read together under one lock."""
        now = self._clock()
        remaining = 0
        locked = []
        with self._lock:
            for key in keys:
                st = self._state.get(key)
                if st and st["locked_until"] > now:
                    remaining = max(remaining, math.ceil(st["locked_until"] - now))
                    locked.append(key)
        return remaining, tuple(locked)

    def retry_after(self, *keys: str) -> int:
        """Seconds until every given key is free, or 0 if none are locked."""
        return self.lockout(*keys)[0]

    def record_failure(self, *keys: str) -> None:
        """Count a failed attempt against each key; lock the key once it reaches
        its kind's limit within the sliding window."""
        limits = [self._limit(key) for key in keys]
        now = self._clock()
        with self._lock:
            for key, limit in zip(keys, limits):
                st = self._state.setdefault(key, {"failures": [], "locked_until": 0.0})
                st["failures"] = [t for t in st["failures"] if t > now - self._window]
                st["failures"].append(now)
                if len(st["failures"]) >= limit:
                    st["locked_until"] = now + self._lockout
                    st["failures"] = []

    def admit(self, *keys: str) -> tuple[int, tuple[str, ...], Optional[Attempt]]:
        """Check the keys and count the attempt against each, in one step.

        While any key is locked nothing is counted: the answer is the wait
        and the locked keys, as lockout() gives them, and no attempt. Otherwise
        the attempt is counted as a failure against every key, a key that
        reaches its kind's limit is locked, and the answer is (0, (), the
        attempt). A wrong password then needs nothing more; a correct one is
        withdrawn (withdraw) or its keys cleared (reset).
        """
        limits = [self._limit(key) for key in keys]
        now = self._clock()
        with self._lock:
            remaining, locked = 0, []
            for key in keys:
                st = self._state.get(key)
                if st and st["locked_until"] > now:
                    remaining = max(remaining, math.ceil(st["locked_until"] - now))
                    locked.append(key)
            if locked:
                return remaining, tuple(locked), None
            attempt = Attempt(at=now, keys=tuple(keys))
            for key, limit in zip(keys, limits):
                st = self._state.setdefault(key, {"failures": [], "locked_until": 0.0})
                st["failures"] = [t for t in st["failures"] if t > now - self._window]
                st["failures"].append(now)
                if len(st["failures"]) >= limit:
                    st["locked_until"] = now + self._lockout
                    attempt.locked[key] = (st["locked_until"], st["failures"])
                    st["failures"] = []
            return 0, (), attempt

    def withdraw(self, attempt: Attempt) -> None:
        """Take an admitted attempt back out of the counts of its keys.

        A lock the attempt set, and still in place, is undone, and the
        failures counted before it are restored; a key cleared since (reset)
        is left cleared.
        """
        with self._lock:
            for key in attempt.keys:
                st = self._state.get(key)
                if st is None:
                    continue
                set_lock = attempt.locked.get(key)
                if set_lock is not None and st["locked_until"] == set_lock[0]:
                    earlier = list(set_lock[1])
                    earlier.remove(attempt.at)
                    st["locked_until"] = 0.0
                    st["failures"] = earlier + st["failures"]
                elif attempt.at in st["failures"]:
                    st["failures"].remove(attempt.at)

    def reset(self, *keys: str) -> None:
        """Clear all state for the given keys (called on a successful login)."""
        with self._lock:
            for key in keys:
                self._state.pop(key, None)


# Module-level singleton shared across requests in the single backend process.
login_throttle = LoginThrottle()
